"""Teselas guardadas (SQLite) y su descarga. Todo lo que se ve se queda en el disco, sin tope; los mapas
guardados son zonas con nombre cuyas teselas se bajan enteras."""
import concurrent.futures as cf
import math
import os
import sqlite3
import threading
import time

import requests

from . import VERSION, geo
from .capas import CAPAS

TOPE = 100_000                  # teselas por mapa guardado: el IGN es un servicio público
ZMIN = 6


class SinRed(Exception):
    pass


def rango(caja, z):
    """caja = (lat_min, lon_min, lat_max, lon_max) -> x0, y0, x1, y1 (incluidos)."""
    n = 2 ** z
    x0, y0 = geo.a_mundo(caja[2], caja[1])
    x1, y1 = geo.a_mundo(caja[0], caja[3])
    f = lambda v: max(0, min(n - 1, math.floor(v * n)))
    return f(x0), f(y0), f(x1), f(y1)


def plan(caja, claves, zmax):
    """(capa, z, rango) de cada nivel, el nº de teselas y los bytes estimados."""
    niveles, n, b = [], 0, 0
    for k in claves:
        c = CAPAS[k]
        for z in range(ZMIN, min(zmax, c.zmax) + 1):
            r = rango(caja, z)
            t = (r[2] - r[0] + 1) * (r[3] - r[1] + 1)
            niveles.append((c, z, r))
            n += t
            b += t * c.kb * 1024
    return niveles, n, b


class Almacen:
    def __init__(self, ruta):
        os.makedirs(os.path.dirname(ruta), exist_ok=True)
        self.ruta = ruta
        self.db = sqlite3.connect(ruta, check_same_thread=False)
        self.cerrojo = threading.Lock()
        self.local = threading.local()
        self.db.executescript("""
            pragma journal_mode=wal; pragma synchronous=normal;
            create table if not exists teselas(capa text, z int, x int, y int, fecha int, datos blob,
                primary key(capa, z, x, y)) without rowid;
            create table if not exists mapas(id integer primary key, nombre text, capas text, estilo text,
                lat0 real, lon0 real, lat1 real, lon1 real, zmax int, fecha int, completo int);
        """)

    # --- teselas ---
    def leer(self, capa, z, x, y):
        with self.cerrojo:
            f = self.db.execute("select datos from teselas where capa=? and z=? and x=? and y=?",
                                (capa.clave, z, x, y)).fetchone()
        return f[0] if f else None

    def bajar(self, capa, z, x, y):
        if not hasattr(self.local, "s"):
            self.local.s = requests.Session()
            self.local.s.headers["User-Agent"] = f"MapasIGN/{VERSION} (Linux)"
        try:
            r = self.local.s.get(capa.url(z, x, y), timeout=(8, 25))
        except requests.RequestException as e:
            raise SinRed(str(e)) from e
        # El IGN contesta a veces 200 con un XML de error: no se guarda.
        if r.status_code != 200 or not r.headers.get("content-type", "").startswith("image/") or not r.content:
            raise SinRed(f"El IGN contestó {r.status_code}")
        with self.cerrojo, self.db:
            self.db.execute("insert or replace into teselas values(?,?,?,?,?,?)",
                            (capa.clave, z, x, y, int(time.time()), r.content))
        return r.content

    def tesela(self, capa, z, x, y, red=True):
        """Lo guardado o, si no está, del IGN. None si no se puede."""
        d = self.leer(capa, z, x, y)
        if d is None and red:
            try:
                d = self.bajar(capa, z, x, y)
            except SinRed:
                return None
        return d

    # --- mapas guardados ---
    def mapas(self):
        cols = "id nombre capas estilo lat0 lon0 lat1 lon1 zmax fecha completo".split()
        with self.cerrojo:
            fs = self.db.execute(f"select {','.join(cols)} from mapas order by nombre collate nocase").fetchall()
        out = [dict(zip(cols, f)) for f in fs]
        for m in out:
            m["capas"] = m["capas"].split(",")
            m["caja"] = (m["lat0"], m["lon0"], m["lat1"], m["lon1"])
        return out

    def apuntar(self, nombre, claves, estilo, caja, zmax):
        with self.cerrojo, self.db:
            return self.db.execute(
                "insert into mapas(nombre,capas,estilo,lat0,lon0,lat1,lon1,zmax,fecha,completo) values(?,?,?,?,?,?,?,?,?,0)",
                (nombre, ",".join(claves), estilo, *caja, zmax, int(time.time()))).lastrowid

    def descargar(self, mapa, avance, cancelar, renovar=False):
        """Baja lo que falte (o todo, al renovar). Bloquea. Devuelve cuántas teselas han fallado."""
        niveles, total, _ = plan(mapa["caja"], mapa["capas"], mapa["zmax"])
        desde = int(time.time())
        hechas = fallos = seguidos = 0

        def una(c, z, x, y):
            if cancelar.is_set():
                return None
            if not renovar and self.leer(c, z, x, y) is not None:
                return True
            for i in range(3):
                try:
                    self.bajar(c, z, x, y)
                    return True
                except SinRed:
                    if cancelar.wait(1 + 2 * i):
                        return None
            return False

        todas = ((c, z, x, y) for c, z, r in niveles for x in range(r[0], r[2] + 1) for y in range(r[1], r[3] + 1))
        with cf.ThreadPoolExecutor(6) as ex:
            cola = set()
            for t in todas:
                if cancelar.is_set():
                    break
                cola.add(ex.submit(una, *t))
                if len(cola) >= 60:
                    ya, cola = cf.wait(cola, return_when=cf.FIRST_COMPLETED)
                    for f in ya:
                        ok = f.result()
                        hechas += 1
                        fallos += ok is False
                        seguidos = 0 if ok else seguidos + 1
                    if seguidos > 30:           # se ha ido la red: no insistir con miles
                        cancelar.set()
                    avance(hechas, total)
            for f in cf.as_completed(cola):
                fallos += f.result() is False
                hechas += 1
                avance(hechas, total)
        bien = not cancelar.is_set() and not fallos
        with self.cerrojo, self.db:
            if bien:
                self.db.execute("update mapas set completo=1, fecha=? where id=?", (desde, mapa["id"]))
        return 0 if bien else max(1, fallos)

    def borrar(self, id_):
        """Quita el mapa y sus teselas, salvo las que comparte con otro mapa guardado."""
        ms = self.mapas()
        m = next(x for x in ms if x["id"] == id_)
        otros = [o for o in ms if o["id"] != id_]
        with self.cerrojo, self.db:
            for c, z, r in plan(m["caja"], m["capas"], m["zmax"])[0]:
                sql = "delete from teselas where capa=? and z=? and x between ? and ? and y between ? and ?"
                p = [c.clave, z, r[0], r[2], r[1], r[3]]
                for o in otros:
                    if c.clave in o["capas"] and z <= o["zmax"]:
                        q = rango(o["caja"], z)
                        sql += " and not (x between ? and ? and y between ? and ?)"
                        p += [q[0], q[2], q[1], q[3]]
                self.db.execute(sql, p)
            self.db.execute("delete from mapas where id=?", (id_,))

    def ocupado(self):
        return sum(os.path.getsize(self.ruta + s) for s in ("", "-wal") if os.path.exists(self.ruta + s))
