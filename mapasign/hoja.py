"""La hoja impresa: qué trozo de terreno cabe en el papel a una escala y cómo se dibuja (cairo, en mm)."""
import concurrent.futures as cf
import datetime
import io
import math
from dataclasses import dataclass

import cairo
from PIL import Image

from . import geo
from .capas import ATRIBUCION, TOPO

PAPELES = {"A4": (210.0, 297.0), "A3": (297.0, 420.0)}
ESCALAS = (5000, 10000, 15000, 25000, 50000, 100000, 200000, 500000, 1000000)
CUADRICULA = {5000: 200, 10000: 500, 15000: 500, 25000: 1000, 50000: 1000, 100000: 5000, 200000: 10000,
              500000: 20000, 1000000: 50000}
MARGEN = 7.0
PIE = 13.0
SOLAPE = 10.0
PT = 72 / 25.4


def miles(n):
    return f"{n:,}".replace(",", ".")


@dataclass
class Hoja:
    lat: float
    lon: float
    escala: int = 25000
    papel: str = "A4"
    apaisado: bool = False
    columnas: int = 1
    filas: int = 1
    cuadricula: bool = True
    detalle: int = 0
    titulo: str = ""

    @property
    def tam(self):
        a, b = PAPELES[self.papel]
        return (b, a) if self.apaisado else (a, b)

    @property
    def mapa_mm(self):
        w, h = self.tam
        return w - 2 * MARGEN, h - 2 * MARGEN - PIE

    @property
    def mundo_por_mm(self):
        return self.escala / 1000 / geo.metros_por_mundo(self.lat)

    def paginas(self):
        """Rectángulo en mundo (x0, y0, x1, y1) de cada página, por filas."""
        w, h = self.mapa_mm
        k = self.mundo_por_mm
        W = self.columnas * w - (self.columnas - 1) * SOLAPE
        H = self.filas * h - (self.filas - 1) * SOLAPE
        cx, cy = geo.a_mundo(self.lat, self.lon)
        x0, y0 = cx - W * k / 2, cy - H * k / 2
        return [(x0 + c * (w - SOLAPE) * k, y0 + f * (h - SOLAPE) * k,
                 x0 + (c * (w - SOLAPE) + w) * k, y0 + (f * (h - SOLAPE) + h) * k)
                for f in range(self.filas) for c in range(self.columnas)]

    def zoom(self, capa):
        """El nivel cuya cartografía se lee bien a esta escala: el primero que da ppp de sobra. Más no es
        mejor (los rótulos encogen a la mitad con cada nivel), menos en la ortofoto."""
        ppp_min = 240 if capa.clave == "pnoa" else 149
        z = 6
        while z < capa.zmax and self.ppp(z) < ppp_min:
            z += 1
        # El MTN25 es el mismo dibujo en 15 y 16: mejor el doble de puntos.
        if capa is TOPO and z == 15:
            z = 16
        return max(6, min(capa.zmax, z + self.detalle))

    def ppp(self, z):
        return self.escala * 0.0254 / geo.metros_por_pixel(self.lat, z)


def imagen(almacen, estilo, hoja, rect, avance=None, cancelar=None):
    """Compone el mapa de una página. Devuelve (JPEG, teselas que han faltado)."""
    faltan = 0
    zs = [hoja.zoom(c) for c in estilo.capas]
    zf = max(zs)
    n = 2 ** zf * 256
    px = [v * n for v in rect]
    W, H = round(px[2] - px[0]), round(px[3] - px[1])
    lienzo = Image.new("RGB", (W, H), "white")
    trabajos = []
    for i, (c, z) in enumerate(zip(estilo.capas, zs)):
        t = 2 ** z
        x0, y0, x1, y1 = (math.floor(v * t) for v in rect)
        trabajos += [(i, c, z, x, y) for y in range(max(0, y0), min(t - 1, y1) + 1)
                     for x in range(max(0, x0), min(t - 1, x1) + 1)]

    def traer(t):
        if cancelar is not None and cancelar.is_set():
            return t, None, 0
        _, c, z, x, y = t
        d = almacen.tesela(c, z, x, y)
        if d:
            return t, d, 0
        # Sin red: lo que haya guardado de un nivel más lejano, ampliado.
        for k in range(1, 5):
            d = almacen.leer(c, z - k, x >> k, y >> k)
            if d:
                return t, d, k
        return t, None, 0

    with cf.ThreadPoolExecutor(6) as ex:
        for hechas, (t, d, k) in enumerate(ex.map(traer, trabajos), 1):   # map conserva el orden: rótulos al final
            if avance:
                avance(hechas, len(trabajos))
            _, c, z, x, y = t
            if d is None or k:
                faltan += 1
            if d is None:
                continue
            im = Image.open(io.BytesIO(d))
            if k:
                l = 256 >> k
                a, b = (x & ((1 << k) - 1)) * l, (y & ((1 << k) - 1)) * l
                im = im.convert("RGBA").crop((a, b, a + l, b + l)).resize((256, 256), Image.BICUBIC)
            f = 2 ** (zf - z)
            if f > 1:
                im = im.convert("RGBA").resize((256 * f, 256 * f), Image.LANCZOS)
            pos = (round(x * 256 * f - px[0]), round(y * 256 * f - px[1]))
            if c.formato == "png":
                im = im.convert("RGBA")
                lienzo.paste(im, pos, im)
            else:
                lienzo.paste(im.convert("RGB"), pos)
    b = io.BytesIO()
    lienzo.save(b, "JPEG", quality=90, subsampling=0)
    return b.getvalue(), faltan


def _texto(cr, x, y, s, tam, negrita=False, ancla=0.0, halo=False):
    cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD if negrita else cairo.FONT_WEIGHT_NORMAL)
    cr.set_font_size(tam)
    x -= cr.text_extents(s).x_advance * ancla
    if halo:
        cr.move_to(x, y)
        cr.text_path(s)
        cr.set_source_rgb(1, 1, 1)
        cr.set_line_width(tam * 0.35)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        cr.stroke()
    cr.set_source_rgb(0, 0, 0)
    cr.move_to(x, y)
    cr.show_text(s)


def _corta(cr, s, tam, ancho):
    cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    cr.set_font_size(tam)
    if cr.text_extents(s).x_advance <= ancho:
        return s
    while s and cr.text_extents(s + "…").x_advance > ancho:
        s = s[:-1]
    return s + "…"


def lineas_utm(hoja, rect):
    """Líneas de la cuadrícula: (es_vertical, km, [(mundo_x, mundo_y)…])."""
    huso = geo.huso_de(hoja.lon)
    paso = CUADRICULA.get(hoja.escala, 1000)
    borde = [geo.a_utm(*geo.de_mundo(rect[0] + (rect[2] - rect[0]) * i / 8, rect[1] + (rect[3] - rect[1]) * j / 8), huso)[1:]
             for i in range(9) for j in range(9) if i in (0, 8) or j in (0, 8)]
    e0, e1 = min(b[0] for b in borde), max(b[0] for b in borde)
    n0, n1 = min(b[1] for b in borde), max(b[1] for b in borde)
    for e in range(math.ceil(e0 / paso) * paso, int(e1) + 1, paso):
        yield True, e, [geo.a_mundo(*geo.de_utm(huso, e, n0 + (n1 - n0) * i / 16)) for i in range(17)]
    for n in range(math.ceil(n0 / paso) * paso, int(n1) + 1, paso):
        yield False, n, [geo.a_mundo(*geo.de_utm(huso, e0 + (e1 - e0) * i / 16, n)) for i in range(17)]


def _km(m):
    return str(m // 1000) if m % 1000 == 0 else f"{m / 1000:.1f}".replace(".", ",")


def dibujar(cr, hoja, estilo, indice, jpeg):
    """Dibuja una página; cr en puntos, origen en la esquina del papel. Devuelve la imagen: quien llama tiene
    que guardarla hasta después de show_page, porque cairo no copia el JPEG incrustado y lo lee entonces (si se
    libera antes, la app se cierra de golpe)."""
    w, h = hoja.mapa_mm
    rect = hoja.paginas()[indice]
    cr.save()
    cr.scale(PT, PT)
    # Mapa. Con el JPEG como dato MIME, el PDF lo lleva tal cual, sin recomprimir.
    im = Image.open(io.BytesIO(jpeg)).convert("RGBA")
    sup = cairo.ImageSurface(cairo.FORMAT_RGB24, *im.size)
    sup.get_data()[:] = im.tobytes("raw", "BGRa")
    sup.mark_dirty()
    sup.set_mime_data(cairo.MIME_TYPE_JPEG, jpeg)
    cr.save()
    cr.rectangle(MARGEN, MARGEN, w, h)
    cr.clip()
    cr.translate(MARGEN, MARGEN)
    cr.scale(w / im.width, h / im.height)
    cr.set_source_surface(sup, 0, 0)
    cr.get_source().set_filter(cairo.FILTER_GOOD)
    cr.paint()
    cr.restore()

    if hoja.cuadricula:
        cr.save()
        cr.rectangle(MARGEN, MARGEN, w, h)
        cr.clip()
        mm = lambda p: (MARGEN + (p[0] - rect[0]) / (rect[2] - rect[0]) * w, MARGEN + (p[1] - rect[1]) / (rect[3] - rect[1]) * h)
        rotulos = []
        for vertical, v, pts in lineas_utm(hoja, rect):
            pts = [mm(p) for p in pts]
            cr.move_to(*pts[0])
            for p in pts[1:]:
                cr.line_to(*p)
            foto = estilo.clave in ("pnoa", "hibrido")
            cr.set_source_rgba(*((1, 1, 1, 0.75) if foto else (0.1, 0.2, 0.6, 0.6)))
            cr.set_line_width(0.15)
            cr.stroke()
            eje, otro = (1, 0) if vertical else (0, 1)
            for borde, dentro in ((MARGEN, 3.2 if vertical else 1), (MARGEN + (h if vertical else w), -1.2 if vertical else -1)):
                for a, b in zip(pts, pts[1:]):
                    if min(a[eje], b[eje]) <= borde <= max(a[eje], b[eje]) and a[eje] != b[eje]:
                        q = a[otro] + (b[otro] - a[otro]) * (borde - a[eje]) / (b[eje] - a[eje])
                        rotulos.append((q, borde + dentro, _km(v), 0.5) if vertical
                                       else (borde + dentro, q - 0.6, _km(v), 0.0 if dentro > 0 else 1.0))
                        break
        for x, y, s, ancla in rotulos:
            if MARGEN + 4 < y < MARGEN + h - 4 or ancla == 0.5 and MARGEN + 9 < x < MARGEN + w - 9:
                _texto(cr, x, y, s, 2.6, True, ancla, halo=True)
        cr.restore()

    cr.set_source_rgb(0, 0, 0)
    cr.set_line_width(0.3)
    cr.rectangle(MARGEN, MARGEN, w, h)
    cr.stroke()

    # Pie: título y escala a la izquierda; barra de escala; datos a la derecha.
    y = MARGEN + h
    n = hoja.columnas * hoja.filas
    pagina = f"  ·  Hoja {indice // hoja.columnas + 1}-{indice % hoja.columnas + 1} (fila-columna) de {hoja.filas}×{hoja.columnas}" if n > 1 else ""
    titulo = hoja.titulo.strip() or estilo.titulo
    _texto(cr, MARGEN, y + 5, _corta(cr, titulo, 3.8, w * 0.4), 3.8, True)
    _texto(cr, MARGEN, y + 9, f"Escala 1:{miles(hoja.escala)}{pagina}", 2.6)
    _texto(cr, MARGEN, y + 12.3, ATRIBUCION, 1.9)

    paso = max(p for p in (50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000, 50000) if p * 3000 / hoja.escala <= w * 0.24)
    t = paso * 1000 / hoja.escala
    bx, by = MARGEN + w * 0.43, y + 5
    for i in range(3):
        cr.rectangle(bx + i * t, by, t, 1.3)
        cr.set_source_rgb(*((0, 0, 0) if i % 2 == 0 else (1, 1, 1)))
        cr.fill_preserve()
        cr.set_source_rgb(0, 0, 0)
        cr.set_line_width(0.15)
        cr.stroke()
    for i in range(4):
        v = i * paso
        s = (f"{v} m" if i == 3 else str(v)) if paso < 1000 else (f"{v // 1000} km" if i == 3 else str(v // 1000))
        _texto(cr, bx + i * t, by - 0.8, s, 2.2, ancla=0.5)

    clat, clon = geo.de_mundo((rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2)
    huso, e, no = geo.a_utm(clat, clon, geo.huso_de(hoja.lon))
    dato = "REGCAN95" if huso <= 28 else "ETRS89"
    der = MARGEN + w - 7
    _texto(cr, der, y + 3.6, f"Centro {clat:.5f}, {clon:.5f}", 2.1, ancla=1)
    _texto(cr, der, y + 6.5, f"UTM {huso}N  {e:.0f}  {no:.0f}  ({dato} ≈ WGS84)", 2.1, ancla=1)
    if hoja.cuadricula:
        p = CUADRICULA.get(hoja.escala, 1000)
        _texto(cr, der, y + 9.4, f"Cuadrícula UTM cada {f'{p // 1000} km' if p >= 1000 else f'{p} m'} (rótulos en km)", 2.1, ancla=1)
    _texto(cr, der, y + 12.3, datetime.date.today().strftime("Impreso el %d-%m-%Y"), 2.1, ancla=1)

    nx = MARGEN + w - 2.5
    cr.move_to(nx, y + 2)
    cr.line_to(nx + 1.8, y + 8)
    cr.line_to(nx, y + 6.8)
    cr.line_to(nx - 1.8, y + 8)
    cr.close_path()
    cr.fill()
    _texto(cr, nx, y + 11.5, "N", 3, True, ancla=0.5)
    cr.restore()
    return sup


def a_pdf(ruta, hoja, estilo, jpegs):
    w, h = hoja.tam
    s = cairo.PDFSurface(ruta, w * PT, h * PT)
    s.set_metadata(cairo.PDF_METADATA_TITLE, hoja.titulo or f"{estilo.titulo} 1:{miles(hoja.escala)}")
    cr = cairo.Context(s)
    for i, j in enumerate(jpegs):
        viva = dibujar(cr, hoja, estilo, i, j)
        cr.show_page()
        del viva
    s.finish()
