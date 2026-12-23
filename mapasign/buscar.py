"""Buscar sitios como GpsDroid: Photon (OpenStreetMap) y, si hay un número de portal, CartoCiudad (IGN).
También entiende coordenadas: «43.2, -4.81» o «30 353000 4784900» (UTM)."""
import re

import requests

from . import VERSION, geo

CAB = {"User-Agent": f"MapasIGN/{VERSION} (Linux)"}


def coordenadas(q):
    q = q.strip()
    m = re.fullmatch(r"(-?\d{1,2}(?:[.]\d+)?)\s*[,; ]\s*(-?\d{1,3}(?:[.]\d+)?)", q)
    if m and "." in q:
        lat, lon = float(m[1]), float(m[2])
        if abs(lat) <= 85 and abs(lon) <= 180:
            return lat, lon
    m = re.fullmatch(r"(\d{2})\s*[A-Za-z]?\s+(\d{6})(?:[.,]\d+)?\s*[,; ]\s*(\d{7})(?:[.,]\d+)?", q)
    if m and 27 <= int(m[1]) <= 31:
        return geo.de_utm(int(m[1]), float(m[2]), float(m[3]))
    return None


def photon(js):
    out = []
    for f in js.get("features", []):
        p, c = f.get("properties", {}), f.get("geometry", {}).get("coordinates", [])
        if len(c) < 2:
            continue
        calle = " ".join(x for x in (p.get("street"), p.get("housenumber")) if x)
        pueblo = next((p[k] for k in ("city", "town", "village", "locality", "county") if p.get(k)), "")
        nombre = p.get("name") or calle or pueblo
        if not nombre:
            continue
        det = ", ".join(dict.fromkeys(x for x in (calle, pueblo, p.get("state")) if x and x != nombre))
        if not any(o[0] == nombre and abs(o[2] - c[1]) + abs(o[3] - c[0]) < 1e-3 for o in out):
            out.append((nombre, det, c[1], c[0]))
    return out


def buscar(q, lat, lon):
    """Lista de (nombre, detalle, lat, lon). Lanza requests.RequestException sin red."""
    c = coordenadas(q)
    if c:
        return [(f"{c[0]:.5f}, {c[1]:.5f}", "Coordenadas", *c)]
    portales = []
    m = re.search(r"(?:^|[\s,])(\d+)[a-zA-Z]?(?:$|[\s,])", q)
    if m:
        try:
            r = requests.get("https://www.cartociudad.es/geocoder/api/geocoder/candidates",
                             params={"q": q, "limit": 20}, headers=CAB, timeout=12).json()
            for o in r:
                if o.get("type") == "portal" and o.get("portalNumber") == int(m[1]) and o.get("lat"):
                    portales.append((o.get("address", "").rsplit(",", 1)[0].title(),
                                     ", ".join(x for x in (o.get("muni"), o.get("province")) if x), o["lat"], o["lng"]))
            portales.sort(key=lambda o: (o[2] - lat) ** 2 + (o[3] - lon) ** 2)
        except (requests.RequestException, ValueError, TypeError, AttributeError):
            pass
    r = requests.get("https://photon.komoot.io/api/", params={"q": q, "limit": 12, "lat": f"{lat:.2f}", "lon": f"{lon:.2f}"},
                     headers=CAB, timeout=12)
    r.raise_for_status()
    return (portales + photon(r.json()))[:14]
