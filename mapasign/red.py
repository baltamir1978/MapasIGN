"""Peticiones HTTP sólo con la biblioteca de Python. Cada hilo guarda abierta su conexión con cada servidor,
como hacía requests.Session: con miles de teselas, no repetir el saludo TLS se nota."""
import http.client
import json
import ssl
import threading
import urllib.parse

from . import VERSION

CAB = {"User-Agent": f"MapasIGN/{VERSION} (Linux)", "Accept-Encoding": "identity"}
_hilo = threading.local()
_ssl = ssl.create_default_context()


class ErrorRed(Exception):
    pass


def _conexion(host, timeout):
    cs = getattr(_hilo, "c", None)
    if cs is None:
        cs = _hilo.c = {}
    c = cs.get(host)
    if c is None:
        c = cs[host] = http.client.HTTPSConnection(host, timeout=timeout, context=_ssl)
    c.timeout = timeout
    if c.sock is not None:
        c.sock.settimeout(timeout)
    return c


def _cerrar(host):
    c = getattr(_hilo, "c", {}).pop(host, None)
    if c:
        c.close()


def get(url, params=None, timeout=25):
    """(estado, tipo de contenido, bytes). Lanza ErrorRed si no hay respuesta."""
    u = urllib.parse.urlsplit(url)
    ruta = u.path or "/"
    q = "&".join(x for x in (u.query, urllib.parse.urlencode(params or {})) if x)
    if q:
        ruta += "?" + q
    for intento in (0, 1):              # una conexión vieja que el servidor ha cerrado: otra vez, con una nueva
        try:
            c = _conexion(u.netloc, timeout)
            c.request("GET", ruta, headers=CAB)
            r = c.getresponse()
            datos = r.read()
            if r.getheader("connection", "").lower() == "close":
                _cerrar(u.netloc)
            return r.status, r.getheader("content-type", ""), datos
        except (OSError, http.client.HTTPException) as e:
            _cerrar(u.netloc)
            if intento or isinstance(e, TimeoutError):
                raise ErrorRed(str(e) or type(e).__name__) from e


def get_json(url, params=None, timeout=12):
    estado, _, datos = get(url, params, timeout)
    if estado != 200:
        raise ErrorRed(f"El servidor contestó {estado}")
    try:
        return json.loads(datos)
    except ValueError as e:
        raise ErrorRed("Respuesta que no se entiende") from e
