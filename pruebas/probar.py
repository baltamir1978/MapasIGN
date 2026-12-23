"""Pruebas sin red ni pantalla: python3 pruebas/probar.py"""
import io, math, os, re, sys, tempfile, threading
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")      # el PDF necesita las letras de Qt, no una pantalla
from PIL import Image
from PyQt6.QtGui import QGuiApplication
app = QGuiApplication([])
from mapasign import almacen, buscar, geo, hoja
from mapasign.capas import CAPAS, ESTILOS, TOPO

# UTM: ida y vuelta, y el meridiano central
for lat, lon in ((43.2, -4.81), (28.3, -16.6), (43.7, -7.9), (42.3, 3.2)):
    h, e, n = geo.a_utm(lat, lon)
    la, lo = geo.de_utm(h, e, n)
    assert abs(la - lat) < 1e-8 and abs(lo - lon) < 1e-8, (la, lo)
assert abs(geo.a_utm(40, -3)[1] - 500000) < 1e-6
assert abs(geo.a_utm(0, -3)[2]) < 1e-6
# Torre CN / ejemplo clásico de Wikipedia: 43°38'33.24"N 79°23'13.7"W = 17N 630084 4833438
_, e, n = geo.a_utm(43.6425667, -79.3871389)
assert abs(e - 630084) < 2 and abs(n - 4833438) < 2, (e, n)

# La escala del papel: 1 km de cuadrícula a 1:25.000 son 40 mm (k0 y elipsoide: menos del 0,5 %)
for lat in (28.3, 36.0, 40.0, 43.5):
    H = hoja.Hoja(lat, -4.0 if lat > 30 else -16.6, 25000)
    hu, e, n = geo.a_utm(H.lat, H.lon)
    for de, dn in ((1000, 0), (0, 1000)):
        a, b = geo.a_mundo(*geo.de_utm(hu, e, n)), geo.a_mundo(*geo.de_utm(hu, e + de, n + dn))
        mm = math.hypot(a[0] - b[0], a[1] - b[1]) / H.mundo_por_mm
        assert abs(mm - 40) < 0.2, (lat, mm)

# Varias hojas: solape de 10 mm y centro donde toca
H = hoja.Hoja(43.2, -4.8, 25000, "A3", True, 2, 2)
p = H.paginas()
assert abs((p[0][2] - p[1][0]) / H.mundo_por_mm - hoja.SOLAPE) < 1e-6
cx, cy = geo.a_mundo(43.2, -4.8)
assert abs((p[0][0] + p[3][2]) / 2 - cx) < 1e-12 and abs((p[0][1] + p[3][3]) / 2 - cy) < 1e-12
assert [hoja.Hoja(43.2, -4.8, s).zoom(TOPO) for s in (10000, 25000, 50000, 100000)] == [17, 16, 14, 13]

with tempfile.TemporaryDirectory() as d:
    A = almacen.Almacen(d + "/t.db")
    b = io.BytesIO(); Image.new("RGB", (256, 256), "green").save(b, "JPEG"); verde = b.getvalue()
    pedidas = []
    def bajar(c, z, x, y):
        pedidas.append((c.clave, z, x, y))
        with A.cerrojo, A.db:
            A.db.execute("insert or replace into teselas values(?,?,?,?,0,?)", (c.clave, z, x, y, verde))
        return verde
    A.bajar = bajar
    caja = (43.15, -4.85, 43.25, -4.75)
    caja2 = (43.15, -4.80, 43.25, -4.70)
    ids = [A.apuntar(nom, ["topo"], "topo", c, 14) for nom, c in (("uno", caja), ("dos", caja2))]
    for m in A.mapas():
        assert A.descargar(m, lambda *a: None, threading.Event()) == 0
    n1 = almacen.plan(caja, ["topo"], 14)[1]
    assert len(set(pedidas)) == len(pedidas) and all(m["completo"] for m in A.mapas())
    A.borrar(ids[0])                 # lo compartido con «dos» se queda
    q = A.db.execute("select count(*) from teselas").fetchone()[0]
    assert q == almacen.plan(caja2, ["topo"], 14)[1], q
    # Sin red: se amplía lo guardado y se cuenta como que falta
    def nada(*a): raise almacen.SinRed("x")
    A.bajar = nada
    H = hoja.Hoja(43.2, -4.75, 50000, titulo="Prueba", detalle=1)
    j, faltan = hoja.imagen(A, ESTILOS["topo"], H, H.paginas()[0])
    assert faltan > 0 and Image.open(io.BytesIO(j)).getpixel((900, 900))[1] > 100
    hoja.a_pdf(d + "/x.pdf", H, ESTILOS["topo"], [j])
    assert os.path.getsize(d + "/x.pdf") > 5000

# Mural de hojas grandes (con cairo, en la 0.1.0, esto cerraba la app): una página por hoja
with tempfile.TemporaryDirectory() as d:
    js = []
    for i in range(6):
        b = io.BytesIO(); Image.effect_noise((3300, 2200), 60 + i).convert("RGB").save(b, "JPEG"); js.append(b.getvalue())
    hoja.a_pdf(d + "/m.pdf", hoja.Hoja(43.2, -4.8, 50000, "A4", True, 3, 2), ESTILOS["topo"], js)
    with open(d + "/m.pdf", "rb") as f:
        pdf = f.read()
    assert len(re.findall(rb"/Type\s*/Page\b", pdf)) == 6
    assert len(pdf) > sum(map(len, js)) / 2

assert buscar.coordenadas("43.2, -4.81") == (43.2, -4.81)
assert abs(buscar.coordenadas("30T 353000 4784900")[0] - 43.2) < 0.1
assert buscar.coordenadas("alonso cano 56") is None
print("Todo bien")
