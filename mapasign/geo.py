"""Proyecciones: Web Mercator (normalizado a 0..1, y hacia el sur) y UTM (serie de Krüger)."""
import math

A = 6378137.0
F = 1 / 298.257222101
E2 = F * (2 - F)
CIRC = 2 * math.pi * A          # metros de mercator en todo el ancho del mundo
LAT_MAX = 85.0511


def a_mundo(lat, lon):
    lat = max(-LAT_MAX, min(LAT_MAX, lat))
    s = math.asinh(math.tan(math.radians(lat)))
    return (lon + 180) / 360, (1 - s / math.pi) / 2


def de_mundo(x, y):
    return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y)))), x * 360 - 180


def metros_por_mundo(lat):
    """Metros reales sobre el terreno por unidad de mundo a esa latitud (media de los dos ejes)."""
    s2 = math.sin(math.radians(lat)) ** 2
    n = 1 / math.sqrt(1 - E2 * s2)
    m = (1 - E2) / (1 - E2 * s2) ** 1.5
    return CIRC * math.cos(math.radians(lat)) * math.sqrt(n * m)


def metros_por_pixel(lat, z):
    return metros_por_mundo(lat) / (256 * 2 ** z)


_n = F / (2 - F)
_A = A / (1 + _n) * (1 + _n**2 / 4 + _n**4 / 64)
_al = (_n / 2 - 2 * _n**2 / 3 + 5 * _n**3 / 16, 13 * _n**2 / 48 - 3 * _n**3 / 5, 61 * _n**3 / 240)
_be = (_n / 2 - 2 * _n**2 / 3 + 37 * _n**3 / 96, _n**2 / 48 + _n**3 / 15, 17 * _n**3 / 480)
_de = (2 * _n - 2 * _n**2 / 3 - 2 * _n**3, 7 * _n**2 / 3 - 8 * _n**3 / 5, 56 * _n**3 / 15)
K0 = 0.9996


def huso_de(lon):
    return max(1, min(60, int((lon + 180) // 6) + 1))


def a_utm(lat, lon, huso=None):
    huso = huso or huso_de(lon)
    fi = math.radians(lat)
    la = math.radians(lon - (huso * 6 - 183))
    c = 2 * math.sqrt(_n) / (1 + _n)
    t = math.sinh(math.atanh(math.sin(fi)) - c * math.atanh(c * math.sin(fi)))
    xi = math.atan2(t, math.cos(la))
    et = math.atanh(math.sin(la) / math.sqrt(1 + t * t))
    x = et + sum(a * math.cos(2 * j * xi) * math.sinh(2 * j * et) for j, a in enumerate(_al, 1))
    y = xi + sum(a * math.sin(2 * j * xi) * math.cosh(2 * j * et) for j, a in enumerate(_al, 1))
    return huso, 500000 + K0 * _A * x, K0 * _A * y + (10000000 if lat < 0 else 0)


def de_utm(huso, e, n):
    """Sólo hemisferio norte (España)."""
    xi, et = n / (K0 * _A), (e - 500000) / (K0 * _A)
    x = xi - sum(b * math.sin(2 * j * xi) * math.cosh(2 * j * et) for j, b in enumerate(_be, 1))
    y = et - sum(b * math.cos(2 * j * xi) * math.sinh(2 * j * et) for j, b in enumerate(_be, 1))
    ch = math.asin(math.sin(x) / math.cosh(y))
    lat = ch + sum(d * math.sin(2 * j * ch) for j, d in enumerate(_de, 1))
    return math.degrees(lat), huso * 6 - 183 + math.degrees(math.atan2(math.sinh(y), math.cos(x)))
