"""El mapa en pantalla: un widget propio (QPainter) que pinta las teselas del almacén y, encima, la hoja
que se va a imprimir o las zonas guardadas."""
import collections
import concurrent.futures as cf
import math
import time

from PyQt6.QtCore import QEvent, QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import QWidget

from . import geo
from .capas import ESTILOS


class Mapa(QWidget):
    movido = pyqtSignal()
    cursor = pyqtSignal(float, float)
    _llegada = pyqtSignal(object, object, bool)   # desde los hilos de las teselas al de la ventana

    def __init__(self, almacen):
        super().__init__()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setMinimumSize(200, 200)
        self.almacen = almacen
        self.estilo = ESTILOS["topo"]
        self.x, self.y = geo.a_mundo(43.2, -4.81)
        self.zoom = 13.0
        self.hoja = None
        self.zonas = []                      # (caja, nombre)
        self.marca = None                    # (lat, lon, nombre)
        self.red = True
        self.texturas = collections.OrderedDict()
        self.pedidas = {}
        self.fallidas = {}
        self.quiero = set()
        self.ex = cf.ThreadPoolExecutor(6)
        self.raton = (0, 0)
        self.c0 = None
        self._llegada.connect(self._llega)

    # --- geometría ---
    @property
    def esc(self):
        return 256 * 2 ** self.zoom

    def a_pantalla(self, wx, wy):
        return (wx - self.x) * self.esc + self.width() / 2, (wy - self.y) * self.esc + self.height() / 2

    def de_pantalla(self, px, py):
        return self.x + (px - self.width() / 2) / self.esc, self.y + (py - self.height() / 2) / self.esc

    def centro(self):
        return geo.de_mundo(self.x, self.y)

    def caja(self):
        lat1, lon0 = geo.de_mundo(*self.de_pantalla(0, 0))
        lat0, lon1 = geo.de_mundo(*self.de_pantalla(self.width(), self.height()))
        return lat0, lon0, lat1, lon1

    def ir(self, lat, lon, zoom=None):
        self.x, self.y = geo.a_mundo(lat, lon)
        if zoom is not None:
            self.zoom = max(5, min(self.estilo.zmax + 1, zoom))
        self._cambia()

    def encuadrar(self, x0, y0, x1, y1):
        """Rectángulo en mundo."""
        w, h = max(self.width(), 200), max(self.height(), 200)
        self.x, self.y = (x0 + x1) / 2, (y0 + y1) / 2
        self.zoom = max(5, min(self.estilo.zmax + 1, math.log2(min(w / (x1 - x0), h / (y1 - y0)) * 0.92 / 256)))
        self._cambia()

    def poner_zoom(self, z, ancla=None):
        ax, ay = ancla or (self.width() / 2, self.height() / 2)
        wx, wy = self.de_pantalla(ax, ay)
        self.zoom = max(5, min(self.estilo.zmax + 1, z))
        self.x = wx - (ax - self.width() / 2) / self.esc
        self.y = wy - (ay - self.height() / 2) / self.esc
        self._cambia()

    def poner_estilo(self, clave):
        self.estilo = ESTILOS[clave]
        self.poner_zoom(self.zoom)

    def _cambia(self):
        self.x, self.y = min(1, max(0, self.x)), min(1, max(0, self.y))
        self.update()
        self.movido.emit()

    # --- ratón, rueda, panel táctil y teclado ---
    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.setFocus()
            self.c0 = (e.position().x(), e.position().y(), self.x, self.y)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, e):
        p = e.position()
        self.raton = (p.x(), p.y())
        if self.c0 and e.buttons() & Qt.MouseButton.LeftButton:
            px, py, x, y = self.c0
            self.x, self.y = x - (p.x() - px) / self.esc, y - (p.y() - py) / self.esc
            self._cambia()
        self.cursor.emit(*geo.de_mundo(*self.de_pantalla(p.x(), p.y())))

    def mouseReleaseEvent(self, e):
        self.c0 = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.poner_zoom(self.zoom + 1, (e.position().x(), e.position().y()))

    def wheelEvent(self, e):
        p = e.position()
        if not e.pixelDelta().isNull():          # panel táctil: poco a poco
            dz = e.pixelDelta().y() * 0.01
        else:                                    # rueda: medio nivel por golpe
            dz = e.angleDelta().y() / 120 * 0.5
        self.poner_zoom(self.zoom + dz, (p.x(), p.y()))
        e.accept()

    def event(self, e):
        if e.type() == QEvent.Type.NativeGesture and e.gestureType() == Qt.NativeGestureType.ZoomNativeGesture:
            p = e.position()
            self.poner_zoom(self.zoom + math.log2(max(0.01, 1 + e.value())), (p.x(), p.y()))
            return True
        return super().event(e)

    def keyPressEvent(self, e):
        k = e.key()
        d = 80 / self.esc
        if k in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
            self.poner_zoom(self.zoom + 0.5)
        elif k == Qt.Key.Key_Minus:
            self.poner_zoom(self.zoom - 0.5)
        elif k in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down):
            self.x += {Qt.Key.Key_Left: -d, Qt.Key.Key_Right: d}.get(k, 0)
            self.y += {Qt.Key.Key_Up: -d, Qt.Key.Key_Down: d}.get(k, 0)
            self._cambia()
        else:
            super().keyPressEvent(e)

    # --- teselas ---
    def _textura(self, t):
        x = self.texturas.get(t)
        if x is not None:
            self.texturas.move_to_end(t)
        return x

    def _pide(self, t):
        self.quiero.add(t)
        if t in self.pedidas or self.fallidas.get(t, 0) > time.monotonic():
            return
        self.pedidas[t] = True
        self.ex.submit(self._trae, t)

    def _trae(self, t):
        im = None
        vista = t in self.quiero             # si ya no está en pantalla, ni se pide
        if vista:
            try:
                d = self.almacen.tesela(*t, red=self.red)
                if d:
                    im = QImage.fromData(d)  # QImage se puede hacer fuera del hilo de la ventana; QPixmap no
                    if im.isNull():
                        im = None
            except Exception as e:           # una tesela rota no puede parar el hilo
                print("tesela", t[0].clave, *t[1:], e)
        try:
            self._llegada.emit(t, im, vista)
        except RuntimeError:                 # la ventana ya se ha cerrado
            pass

    def _llega(self, t, im, vista):
        self.pedidas.pop(t, None)
        if im is not None:
            self.texturas[t] = QPixmap.fromImage(im)
            while len(self.texturas) > 700:
                self.texturas.popitem(last=False)
        elif vista:
            self.fallidas[t] = time.monotonic() + 15
        self.update()

    def reintentar(self):
        self.fallidas.clear()
        self.update()

    def paintEvent(self, e):
        w, h = self.width(), self.height()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.fillRect(0, 0, w, h, QColor("#e8e6e1"))
        self.quiero = set()
        for c in self.estilo.capas:
            self._capa(p, c, w, h)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.zonas:
            self._zonas(p)
        if self.hoja:
            self._hoja(p, w, h)
        if self.marca:
            x, y = self.a_pantalla(*geo.a_mundo(*self.marca[:2]))
            p.setPen(QPen(QColor("white"), 2.5))
            p.setBrush(QColor(217, 26, 26))
            p.drawEllipse(QPointF(x, y), 7, 7)
        p.end()

    def _capa(self, p, c, w, h):
        z = max(5, min(c.zmax, round(self.zoom + math.log2(max(1, self.devicePixelRatioF())))))
        n = 2 ** z
        x0, y0 = self.de_pantalla(0, 0)
        x1, y1 = self.de_pantalla(w, h)
        for y in range(max(0, math.floor(y0 * n)), min(n - 1, math.floor(y1 * n)) + 1):
            for x in range(max(0, math.floor(x0 * n)), min(n - 1, math.floor(x1 * n)) + 1):
                a, b = self.a_pantalla(x / n, y / n)
                a2, b2 = self.a_pantalla((x + 1) / n, (y + 1) / n)
                a, b, a2, b2 = round(a), round(b), round(a2), round(b2)
                t = (c, z, x, y)
                tex = self._textura(t)
                if tex:
                    p.drawPixmap(QRectF(a, b, a2 - a, b2 - b), tex, QRectF(tex.rect()))
                    continue
                self._pide(t)
                for k in range(1, 6):        # mientras llega (o sin red), la de un nivel más lejano
                    q = self._textura((c, z - k, x >> k, y >> k))
                    if q is None and k <= 4 and t in self.fallidas and z - k >= 5:
                        self._pide((c, z - k, x >> k, y >> k))
                    if q:
                        f = 1 << k
                        l = q.width() / f
                        p.drawPixmap(QRectF(a, b, a2 - a, b2 - b), q, QRectF((x % f) * l, (y % f) * l, l, l))
                        break

    def _zonas(self, p):
        f = QFont(self.font())
        f.setPixelSize(13)
        azul = QColor(26, 102, 217)
        for caja, nombre in self.zonas:
            x0, y0 = self.a_pantalla(*geo.a_mundo(caja[2], caja[1]))
            x1, y1 = self.a_pantalla(*geo.a_mundo(caja[0], caja[3]))
            p.setPen(QPen(azul, 2))
            p.setBrush(QColor(26, 102, 217, 20))
            p.drawRect(QRectF(x0, y0, x1 - x0, y1 - y0))
            t = QPainterPath()
            t.addText(x0 + 6, y0 + 17, f, nombre)
            p.strokePath(t, QPen(QColor("white"), 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.fillPath(t, azul)

    def _hoja(self, p, w, h):
        H = self.hoja
        H.lat, H.lon = self.centro()
        ps = [(*self.a_pantalla(q[0], q[1]), *self.a_pantalla(q[2], q[3])) for q in H.paginas()]
        x0, y0 = ps[0][:2]
        x1, y1 = ps[-1][2:]
        fuera = QPainterPath()
        fuera.setFillRule(Qt.FillRule.OddEvenFill)
        fuera.addRect(QRectF(0, 0, w, h))
        fuera.addRect(QRectF(x0, y0, x1 - x0, y1 - y0))
        p.fillPath(fuera, QColor(0, 0, 0, 89))
        p.setPen(QPen(QColor(217, 26, 26), 2 if len(ps) == 1 else 1.5))
        p.setBrush(Qt.BrushStyle.NoBrush)
        for q in ps:
            p.drawRect(QRectF(q[0], q[1], q[2] - q[0], q[3] - q[1]))
