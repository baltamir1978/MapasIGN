"""El mapa en pantalla: un widget propio (GtkSnapshot) que pinta las teselas del almacén y, encima, la hoja
que se va a imprimir o las zonas guardadas."""
import collections
import concurrent.futures as cf
import math

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, GLib, GObject, Graphene, Gsk, Gtk

from . import geo
from .capas import ESTILOS


def rgba(s):
    c = Gdk.RGBA()
    c.parse(s)
    return c


def rect(x, y, w, h):
    return Graphene.Rect().init(x, y, w, h)


class Mapa(Gtk.Widget):
    __gsignals__ = {"movido": (GObject.SignalFlags.RUN_LAST, None, ()),
                    "cursor": (GObject.SignalFlags.RUN_LAST, None, (float, float))}

    def __init__(self, almacen):
        super().__init__(hexpand=True, vexpand=True, focusable=True, overflow=Gtk.Overflow.HIDDEN)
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
        self.set_cursor(Gdk.Cursor.new_from_name("grab"))

        g = Gtk.GestureDrag()
        g.connect("drag-begin", self._coge)
        g.connect("drag-update", self._arrastra)
        self.add_controller(g)
        s = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL)
        s.connect("scroll", self._rueda)
        self.add_controller(s)
        z = Gtk.GestureZoom()
        z.connect("begin", lambda *a: setattr(self, "z0", self.zoom))
        z.connect("scale-changed", lambda g, e: self.poner_zoom(self.z0 + math.log2(max(e, 0.01)), self.raton))
        self.add_controller(z)
        m = Gtk.EventControllerMotion()
        m.connect("motion", self._mueve)
        self.add_controller(m)
        c = Gtk.GestureClick()
        c.connect("pressed", self._clic)
        self.add_controller(c)
        k = Gtk.EventControllerKey()
        k.connect("key-pressed", self._tecla)
        self.add_controller(k)

    # --- geometría ---
    @property
    def esc(self):
        return 256 * 2 ** self.zoom

    def a_pantalla(self, wx, wy):
        return (wx - self.x) * self.esc + self.get_width() / 2, (wy - self.y) * self.esc + self.get_height() / 2

    def de_pantalla(self, px, py):
        return self.x + (px - self.get_width() / 2) / self.esc, self.y + (py - self.get_height() / 2) / self.esc

    def centro(self):
        return geo.de_mundo(self.x, self.y)

    def caja(self):
        lat1, lon0 = geo.de_mundo(*self.de_pantalla(0, 0))
        lat0, lon1 = geo.de_mundo(*self.de_pantalla(self.get_width(), self.get_height()))
        return lat0, lon0, lat1, lon1

    def ir(self, lat, lon, zoom=None):
        self.x, self.y = geo.a_mundo(lat, lon)
        if zoom is not None:
            self.zoom = max(5, min(self.estilo.zmax + 1, zoom))
        self._cambia()

    def encuadrar(self, x0, y0, x1, y1):
        """Rectángulo en mundo."""
        w, h = max(self.get_width(), 200), max(self.get_height(), 200)
        self.x, self.y = (x0 + x1) / 2, (y0 + y1) / 2
        self.zoom = max(5, min(self.estilo.zmax + 1, math.log2(min(w / (x1 - x0), h / (y1 - y0)) * 0.92 / 256)))
        self._cambia()

    def poner_zoom(self, z, ancla=None):
        ax, ay = ancla or (self.get_width() / 2, self.get_height() / 2)
        wx, wy = self.de_pantalla(ax, ay)
        self.zoom = max(5, min(self.estilo.zmax + 1, z))
        self.x = wx - (ax - self.get_width() / 2) / self.esc
        self.y = wy - (ay - self.get_height() / 2) / self.esc
        self._cambia()

    def poner_estilo(self, clave):
        self.estilo = ESTILOS[clave]
        self.poner_zoom(self.zoom)

    def _cambia(self):
        self.x, self.y = min(1, max(0, self.x)), min(1, max(0, self.y))
        self.queue_draw()
        self.emit("movido")

    # --- gestos ---
    def _coge(self, g, x, y):
        self.grab_focus()
        self.c0 = (self.x, self.y)

    def _arrastra(self, g, dx, dy):
        self.x, self.y = self.c0[0] - dx / self.esc, self.c0[1] - dy / self.esc
        self._cambia()

    def _rueda(self, c, dx, dy):
        fino = c.get_unit() == Gdk.ScrollUnit.SURFACE
        self.poner_zoom(self.zoom - dy * (0.01 if fino else 0.5), self.raton)
        return True

    def _mueve(self, c, x, y):
        self.raton = (x, y)
        self.emit("cursor", *geo.de_mundo(*self.de_pantalla(x, y)))

    def _clic(self, g, n, x, y):
        if n == 2:
            self.poner_zoom(self.zoom + 1, (x, y))

    def _tecla(self, c, k, cod, mods):
        d = 80 / self.esc
        if k in (Gdk.KEY_plus, Gdk.KEY_KP_Add, Gdk.KEY_equal):
            self.poner_zoom(self.zoom + 0.5)
        elif k in (Gdk.KEY_minus, Gdk.KEY_KP_Subtract):
            self.poner_zoom(self.zoom - 0.5)
        elif k in (Gdk.KEY_Left, Gdk.KEY_Right, Gdk.KEY_Up, Gdk.KEY_Down):
            self.x += {Gdk.KEY_Left: -d, Gdk.KEY_Right: d}.get(k, 0)
            self.y += {Gdk.KEY_Up: -d, Gdk.KEY_Down: d}.get(k, 0)
            self._cambia()
        else:
            return False
        return True

    # --- teselas ---
    def _textura(self, t):
        x = self.texturas.get(t)
        if x is not None:
            self.texturas.move_to_end(t)
        return x

    def _pide(self, t):
        self.quiero.add(t)
        if t in self.pedidas or self.fallidas.get(t, 0) > GLib.get_monotonic_time():
            return
        self.pedidas[t] = True
        self.ex.submit(self._trae, t)

    def _trae(self, t):
        tex = None
        vista = t in self.quiero             # si ya no está en pantalla, ni se pide
        if vista:
            try:
                d = self.almacen.tesela(*t, red=self.red)
                if d:
                    tex = Gdk.Texture.new_from_bytes(GLib.Bytes.new(d))
            except Exception as e:           # una tesela rota no puede parar el hilo
                print("tesela", t[0].clave, *t[1:], e)
        GLib.idle_add(self._llega, t, tex, vista)

    def _llega(self, t, tex, vista):
        self.pedidas.pop(t, None)
        if tex:
            self.texturas[t] = tex
            while len(self.texturas) > 700:
                self.texturas.popitem(last=False)
        elif vista:
            self.fallidas[t] = GLib.get_monotonic_time() + 15_000_000
        self.queue_draw()
        return False

    def reintentar(self):
        self.fallidas.clear()
        self.queue_draw()

    def do_snapshot(self, sn):
        w, h = self.get_width(), self.get_height()
        if not w or not h:
            return
        sn.append_color(rgba("#e8e6e1"), rect(0, 0, w, h))
        self.quiero = set()
        for c in self.estilo.capas:
            self._capa(sn, c, w, h)
        cr = None
        if self.hoja or self.zonas or self.marca:
            cr = sn.append_cairo(rect(0, 0, w, h))
        if self.zonas:
            self._zonas(cr)
        if self.hoja:
            self._hoja(cr, w, h)
        if self.marca:
            x, y = self.a_pantalla(*geo.a_mundo(*self.marca[:2]))
            cr.arc(x, y, 7, 0, 7)
            cr.set_source_rgb(0.85, 0.1, 0.1)
            cr.fill_preserve()
            cr.set_source_rgb(1, 1, 1)
            cr.set_line_width(2.5)
            cr.stroke()

    def _capa(self, sn, c, w, h):
        z = max(5, min(c.zmax, round(self.zoom + math.log2(max(1, self.get_scale_factor())))))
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
                    sn.append_scaled_texture(tex, Gsk.ScalingFilter.LINEAR, rect(a, b, a2 - a, b2 - b))
                    continue
                self._pide(t)
                for k in range(1, 6):        # mientras llega (o sin red), la de un nivel más lejano
                    p = self._textura((c, z - k, x >> k, y >> k))
                    if p is None and k <= 4 and t in self.fallidas and z - k >= 5:
                        self._pide((c, z - k, x >> k, y >> k))
                    if p:
                        f = 1 << k
                        T, U = a2 - a, b2 - b
                        sn.push_clip(rect(a, b, T, U))
                        sn.append_scaled_texture(p, Gsk.ScalingFilter.LINEAR,
                                                 rect(a - (x % f) * T, b - (y % f) * U, T * f, U * f))
                        sn.pop()
                        break

    def _zonas(self, cr):
        for caja, nombre in self.zonas:
            x0, y0 = self.a_pantalla(*geo.a_mundo(caja[2], caja[1]))
            x1, y1 = self.a_pantalla(*geo.a_mundo(caja[0], caja[3]))
            cr.rectangle(x0, y0, x1 - x0, y1 - y0)
            cr.set_source_rgba(0.1, 0.4, 0.85, 0.08)
            cr.fill_preserve()
            cr.set_source_rgb(0.1, 0.4, 0.85)
            cr.set_line_width(2)
            cr.stroke()
            cr.set_font_size(13)
            cr.move_to(x0 + 6, y0 + 17)
            cr.text_path(nombre)
            cr.set_source_rgb(1, 1, 1)
            cr.set_line_width(4)
            cr.stroke()
            cr.set_source_rgb(0.1, 0.4, 0.85)
            cr.move_to(x0 + 6, y0 + 17)
            cr.show_text(nombre)

    def _hoja(self, cr, w, h):
        H = self.hoja
        H.lat, H.lon = self.centro()
        ps = [(*self.a_pantalla(p[0], p[1]), *self.a_pantalla(p[2], p[3])) for p in H.paginas()]
        x0, y0 = ps[0][:2]
        x1, y1 = ps[-1][2:]
        cr.set_fill_rule(1)
        cr.rectangle(0, 0, w, h)
        cr.rectangle(x0, y0, x1 - x0, y1 - y0)
        cr.set_source_rgba(0, 0, 0, 0.35)
        cr.fill()
        for i, p in enumerate(ps):
            cr.rectangle(p[0], p[1], p[2] - p[0], p[3] - p[1])
            cr.set_source_rgb(0.85, 0.1, 0.1)
            cr.set_line_width(2 if len(ps) == 1 else 1.5)
            cr.stroke()
