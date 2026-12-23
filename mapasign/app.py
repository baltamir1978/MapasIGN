import datetime
import json
import os
import sys
import threading

import cairo  # noqa: F401  (lo necesita append_cairo)
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from . import APP_ID, VERSION, almacen, buscar, geo, hoja
from .capas import ATRIBUCION, ESTILOS
from .mapa import Mapa

DATOS = os.path.join(GLib.get_user_data_dir(), "mapas-ign")
AJUSTES = os.path.join(GLib.get_user_config_dir(), "mapas-ign.json")
DETALLES = ["Automático", "Más nítido, letra pequeña", "Más simple, letra grande"]
VALOR_DETALLE = [0, 1, -1]


def tam(b):
    for u in ("B", "KB", "MB", "GB"):
        if b < 1024 or u == "GB":
            return (f"{b:.1f} {u}" if u == "GB" or u == "MB" and b < 10 else f"{b:.0f} {u}").replace(".", ",")
        b /= 1024


def fila(titulo, opciones, elegido=0):
    f = Adw.ComboRow(title=titulo, model=Gtk.StringList.new(opciones))
    f.set_selected(elegido)
    return f


class Ventana(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Mapas IGN", default_width=1180, default_height=760)
        self.set_size_request(360, 400)
        self.alm = almacen.Almacen(os.path.join(DATOS, "teselas.db"))
        self.aj = self._leer_ajustes()
        self.cancelar = None
        self.busqueda = 0
        self.mapa = Mapa(self.alm)
        self.hoja = hoja.Hoja(0, 0)

        # Cabecera
        cab = Adw.HeaderBar()
        self.b_panel = Gtk.ToggleButton(icon_name="sidebar-show-symbolic", tooltip_text="Panel (F9)", active=True)
        cab.pack_start(self.b_panel)
        self.entrada = Gtk.SearchEntry(placeholder_text="Pueblo, monte, calle o coordenadas", width_chars=34)
        self.entrada.connect("activate", self._buscar)
        cab.set_title_widget(self.entrada)
        menu = Gio.Menu()
        menu.append("Trabajar sin conexión", "win.sinred")
        menu.append("Acerca de Mapas IGN", "win.acerca")
        cab.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu, tooltip_text="Menú", primary=True))
        self.pop = Gtk.Popover(has_arrow=True, width_request=380)
        self.pop.set_parent(self.entrada)
        self.pop.connect("closed", lambda *a: self.mapa.grab_focus())
        self.lista = Gtk.ListBox(css_classes=["navigation-sidebar"])
        self.lista.connect("row-activated", self._elige_sitio)
        self.pop.set_child(Gtk.ScrolledWindow(child=self.lista, propagate_natural_height=True, max_content_height=420,
                                              hscrollbar_policy=Gtk.PolicyType.NEVER))

        # Mapa con sus botones
        capa = Gtk.Overlay(child=self.mapa)
        self.estilos = Adw.ToggleGroup(halign=Gtk.Align.CENTER, valign=Gtk.Align.START, margin_top=10, css_classes=["osd"])
        for e in ESTILOS.values():
            self.estilos.add(Adw.Toggle(name=e.clave, label=e.titulo))
        capa.add_overlay(self.estilos)
        zoom = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, halign=Gtk.Align.END, valign=Gtk.Align.END,
                       margin_end=12, margin_bottom=40)
        for ic, d, tip in (("zoom-in-symbolic", 1, "Acercar (+)"), ("zoom-out-symbolic", -1, "Alejar (−)")):
            b = Gtk.Button(icon_name=ic, css_classes=["osd", "circular"], tooltip_text=tip)
            b.connect("clicked", lambda _, d=d: self.mapa.poner_zoom(self.mapa.zoom + d))
            zoom.append(b)
        capa.add_overlay(zoom)
        self.estado = Gtk.Label(halign=Gtk.Align.START, valign=Gtk.Align.END, margin_start=8, margin_bottom=8,
                                css_classes=["osd", "caption", "estado"], ellipsize=3)
        capa.add_overlay(self.estado)
        capa.add_overlay(Gtk.Label(label="© Instituto Geográfico Nacional", halign=Gtk.Align.END, valign=Gtk.Align.END,
                                   margin_end=8, margin_bottom=8, css_classes=["osd", "caption", "estado"]))

        # Panel
        self.pila = Adw.ViewStack()
        self.pila.add_titled_with_icon(self._panel_imprimir(), "imprimir", "Imprimir", "printer-symbolic")
        self.pila.add_titled_with_icon(self._panel_guardados(), "guardados", "Guardados", "folder-download-symbolic")
        lado = Adw.ToolbarView(content=self.pila)
        lado.add_top_bar(Adw.HeaderBar(title_widget=Adw.ViewSwitcher(stack=self.pila, policy=Adw.ViewSwitcherPolicy.WIDE),
                                       show_end_title_buttons=False, show_start_title_buttons=False))
        self.avisos = Adw.ToastOverlay(child=capa)
        dentro = Adw.ToolbarView(content=self.avisos)
        dentro.add_top_bar(cab)
        self.barra = Gtk.Box(spacing=10, margin_start=12, margin_end=12, margin_top=6, margin_bottom=6)
        self.prog = Gtk.ProgressBar(hexpand=True, valign=Gtk.Align.CENTER, show_text=True)
        self.barra.append(self.prog)
        b = Gtk.Button(label="Cancelar")
        b.connect("clicked", lambda *a: self.cancelar and self.cancelar.set())
        self.barra.append(b)
        self.barra.set_visible(False)
        dentro.add_bottom_bar(self.barra)
        split = Adw.OverlaySplitView(sidebar=lado, content=dentro, min_sidebar_width=330, max_sidebar_width=360)
        split.bind_property("show-sidebar", self.b_panel, "active", 3)      # en los dos sentidos, igualados al crear
        self.set_content(split)
        bp = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 820sp"))
        bp.add_setter(split, "collapsed", True)
        self.add_breakpoint(bp)

        # Acciones
        for n, f, t in (("acerca", self._acerca, None), ("pdf", self._pdf, "<Control>s"), ("imprimir", self._imprimir, "<Control>p"),
                        ("buscar", lambda *a: self.entrada.grab_focus(), "<Control>f"),
                        ("panel", lambda *a: self.b_panel.set_active(not self.b_panel.get_active()), "F9")):
            a = Gio.SimpleAction.new(n)
            a.connect("activate", f)
            self.add_action(a)
            if t:
                app.set_accels_for_action(f"win.{n}", [t])
        a = Gio.SimpleAction.new_stateful("sinred", None, GLib.Variant("b", False))
        a.connect("change-state", self._sin_red)
        self.add_action(a)

        # Estado inicial
        z = self.aj.get("vista", [43.2, -4.81, 13])
        self.mapa.ir(*z)
        self.estilos.connect("notify::active-name", lambda *a: self._estilo())
        self.estilos.set_active_name(self.aj.get("estilo") if self.aj.get("estilo") in ESTILOS else "topo")
        self._estilo()
        self.mapa.connect("movido", lambda *a: self._donde(*self.mapa.centro()))
        self.mapa.connect("cursor", lambda m, la, lo: self._donde(la, lo))
        self.pila.connect("notify::visible-child-name", lambda *a: self._cambia_panel())
        self._cambia_hoja(encuadra=False)
        self._llenar_guardados()
        self._cambia_panel()
        self._donde(*self.mapa.centro())
        self.connect("close-request", self._cerrar)

    # --- ajustes ---
    def _leer_ajustes(self):
        try:
            with open(AJUSTES) as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def _cerrar(self, *a):
        self.aj.update(vista=[*self.mapa.centro(), self.mapa.zoom], estilo=self.mapa.estilo.clave,
                       papel=self.f_papel.get_selected(), orienta=self.f_orienta.get_selected(),
                       escala=self.f_escala.get_selected(), cuadricula=self.f_cuad.get_active())
        os.makedirs(os.path.dirname(AJUSTES), exist_ok=True)
        with open(AJUSTES, "w") as f:
            json.dump(self.aj, f)
        if self.cancelar:
            self.cancelar.set()
        self.mapa.ex.shutdown(wait=False, cancel_futures=True)
        self.pop.unparent()
        return False

    def aviso(self, t):
        self.avisos.add_toast(Adw.Toast(title=GLib.markup_escape_text(t), timeout=5))

    def _acerca(self, *a):
        Adw.AboutDialog(application_name="Mapas IGN", application_icon=APP_ID, version=VERSION, developer_name="Bruno Altamirano",
                        comments="Ver, guardar e imprimir a escala los mapas del IGN.\n\nMapas: " + ATRIBUCION +
                        "\nBúsqueda: Photon (© colaboradores de OpenStreetMap) y CartoCiudad (IGN)").present(self)

    def _sin_red(self, a, v):
        a.set_state(v)
        self.mapa.red = not v.get_boolean()
        self.mapa.reintentar()

    # --- mapa ---
    def _estilo(self):
        k = self.estilos.get_active_name()
        if k:
            self.mapa.poner_estilo(k)
            self._detalle()

    def _donde(self, lat, lon):
        h, e, n = geo.a_utm(lat, lon)
        self.estado.set_label(f"{lat:.5f}, {lon:.5f}   ·   UTM {h}N {e:.0f} {n:.0f}   ·   zoom {self.mapa.zoom:.1f}")

    def _buscar(self, *a):
        q = self.entrada.get_text().strip()
        if not q:
            return
        self.busqueda += 1
        n = self.busqueda
        lat, lon = self.mapa.centro()

        def hilo():
            try:
                r, e = buscar.buscar(q, lat, lon), None
            except Exception as x:
                r, e = [], x
            GLib.idle_add(llega, r, e)

        def llega(r, e):
            if n != self.busqueda:
                return
            if e:
                self.aviso("No se ha podido buscar: ¿hay conexión? Las coordenadas funcionan sin red")
            elif not r:
                self.aviso("No se ha encontrado nada")
            else:
                self.lista.remove_all()
                for s in r:
                    f = Adw.ActionRow(title=GLib.markup_escape_text(s[0]), subtitle=GLib.markup_escape_text(s[1]), activatable=True)
                    f.sitio = s
                    self.lista.append(f)
                self.pop.popup()
        threading.Thread(target=hilo, daemon=True).start()

    def _elige_sitio(self, l, f):
        nombre, _, lat, lon = f.sitio
        self.pop.popdown()
        self.mapa.marca = (lat, lon, nombre)
        self.mapa.ir(lat, lon, max(self.mapa.zoom, 14))

    # --- imprimir ---
    def _panel_imprimir(self):
        p = Adw.PreferencesPage()
        g = Adw.PreferencesGroup(title="Hoja", description="Mueve el mapa para colocar lo que quieras dentro del recuadro rojo.")
        self.f_titulo = Adw.EntryRow(title="Título (opcional)")
        self.f_papel = fila("Papel", list(hoja.PAPELES), min(1, self.aj.get("papel", 0)))
        self.f_orienta = fila("Orientación", ["Vertical", "Apaisado"], min(1, self.aj.get("orienta", 0)))
        self.f_escala = fila("Escala", [f"1:{hoja.miles(e)}" for e in hoja.ESCALAS], min(len(hoja.ESCALAS) - 1, self.aj.get("escala", 3)))
        self.f_cuad = Adw.SwitchRow(title="Cuadrícula UTM", subtitle="Para dar y buscar coordenadas con el mapa en la mano",
                                    active=self.aj.get("cuadricula", True))
        self.f_det = fila("Detalle", DETALLES)
        for f in (self.f_titulo, self.f_papel, self.f_orienta, self.f_escala, self.f_det, self.f_cuad):
            g.add(f)
        p.add(g)
        g = Adw.PreferencesGroup(title="Mural de varias hojas", description="Se solapan 1 cm para pegarlas.")
        self.f_cols = Adw.SpinRow.new_with_range(1, 6, 1)
        self.f_cols.set_title("Hojas a lo ancho")
        self.f_filas = Adw.SpinRow.new_with_range(1, 6, 1)
        self.f_filas.set_title("Hojas a lo alto")
        g.add(self.f_cols)
        g.add(self.f_filas)
        p.add(g)
        for f in (self.f_papel, self.f_orienta, self.f_escala):
            f.connect("notify::selected", lambda *a: self._cambia_hoja())
        for f in (self.f_cols, self.f_filas):
            f.connect("notify::value", lambda *a: self._cambia_hoja())
        self.f_cuad.connect("notify::active", lambda *a: self._cambia_hoja(False))
        self.f_det.connect("notify::selected", lambda *a: self._cambia_hoja(False))
        g = Adw.PreferencesGroup()
        self.resumen = Gtk.Label(wrap=True, xalign=0, css_classes=["dim-label", "caption"], margin_bottom=10)
        g.add(self.resumen)
        caja = Gtk.Box(spacing=10, homogeneous=True)
        self.b_pdf = Gtk.Button(label="Guardar PDF…", action_name="win.pdf", css_classes=["pill"])
        self.b_imp = Gtk.Button(label="Imprimir…", action_name="win.imprimir", css_classes=["pill", "suggested-action"])
        caja.append(self.b_pdf)
        caja.append(self.b_imp)
        g.add(caja)
        p.add(g)
        return p

    def _cambia_hoja(self, encuadra=True):
        h = self.hoja
        h.papel = list(hoja.PAPELES)[self.f_papel.get_selected()]
        h.apaisado = self.f_orienta.get_selected() == 1
        h.escala = hoja.ESCALAS[self.f_escala.get_selected()]
        h.columnas, h.filas = int(self.f_cols.get_value()), int(self.f_filas.get_value())
        h.cuadricula = self.f_cuad.get_active()
        h.detalle = VALOR_DETALLE[self.f_det.get_selected()]
        h.lat, h.lon = self.mapa.centro()
        self._detalle()
        if encuadra:
            self._encuadra()
        self.mapa.queue_draw()

    def _encuadra(self):
        ps = self.hoja.paginas()
        self.mapa.encuadrar(*ps[0][:2], *ps[-1][2:])

    def _detalle(self):
        h = self.hoja
        h.lat, h.lon = self.mapa.centro()
        w, a = h.mapa_mm
        W = (h.columnas * w - (h.columnas - 1) * hoja.SOLAPE) * h.escala / 1e6
        A = (h.filas * a - (h.filas - 1) * hoja.SOLAPE) * h.escala / 1e6
        c = self.mapa.estilo.capas[0]
        ppp = h.ppp(h.zoom(c))
        t = f"{W:.1f} × {A:.1f} km de terreno, {self.mapa.estilo.titulo.lower()} a {ppp:.0f} ppp".replace(".", ",")
        if h.columnas * h.filas > 1:
            t += f", en {h.columnas * h.filas} hojas {h.papel}"
        if ppp < 110:
            t += ". Poca resolución para esta escala: saldrá algo borroso"
        self.resumen.set_label(t + ".")

    def _cambia_panel(self):
        imp = self.pila.get_visible_child_name() == "imprimir"
        self.mapa.hoja = self.hoja if imp else None
        self._zonas()
        if imp:
            GLib.idle_add(self._encuadra)

    def _ocupada(self, si, texto=""):
        self.barra.set_visible(si)
        self.prog.set_fraction(0)
        self.prog.set_text(texto)
        for n in ("pdf", "imprimir"):
            self.lookup_action(n).set_enabled(not si)
        self.b_guardar.set_sensitive(not si)
        if not si:
            self.cancelar = None

    def _avance(self, texto):
        ultimo = [0]

        def f(hechas, total):
            t = GLib.get_monotonic_time()
            if t - ultimo[0] > 100_000 or hechas == total:
                ultimo[0] = t
                GLib.idle_add(lambda: (self.prog.set_fraction(hechas / max(1, total)),
                                       self.prog.set_text(f"{texto}: {hoja.miles(hechas)} de {hoja.miles(total)}")) and False)
        return f

    def _componer(self, luego):
        """Prepara las páginas en un hilo y llama a luego(hoja, estilo, jpegs)."""
        if self.cancelar:
            return
        import copy
        h = copy.copy(self.hoja)
        h.lat, h.lon = self.mapa.centro()
        h.titulo = self.f_titulo.get_text()
        e = self.mapa.estilo
        ps = h.paginas()
        self.cancelar = cancel = threading.Event()
        self._ocupada(True, "Preparando…")

        def hilo():
            js, faltan, error = [], 0, None
            try:
                for i, r in enumerate(ps, 1):
                    j, f = hoja.imagen(self.alm, e, h, r, self._avance(f"Hoja {i} de {len(ps)}, teselas"), cancel)
                    if cancel.is_set():
                        break
                    js.append(j)
                    faltan += f
            except Exception as x:
                error = x
            GLib.idle_add(fin, js, faltan, error)

        def fin(js, faltan, error):
            parado = cancel.is_set()
            self._ocupada(False)
            if error:
                self.aviso(f"No se ha podido preparar el mapa: {error}")
            elif not parado:
                if faltan:
                    d = Adw.AlertDialog(heading="Falta parte del mapa", body=f"No se han podido bajar {hoja.miles(faltan)} teselas: esas zonas "
                                        "saldrán borrosas o en blanco. Puede ser la conexión o que el IGN no cubra esa zona.")
                    d.add_response("no", "Cancelar")
                    d.add_response("si", "Seguir")
                    d.connect("response", lambda _, r: r == "si" and luego(h, e, js))
                    d.present(self)
                else:
                    luego(h, e, js)
        threading.Thread(target=hilo, daemon=True).start()

    def _pdf(self, *a):
        def luego(h, e, js):
            nombre = (h.titulo.strip() or f"Mapa {e.titulo.lower()}").replace("/", "-")
            d = Gtk.FileDialog(title="Guardar PDF", initial_name=f"{nombre} 1-{h.escala} {h.papel}.pdf")

            def elegido(d, r):
                try:
                    ruta = d.save_finish(r).get_path()
                except GLib.Error:
                    return
                try:
                    hoja.a_pdf(ruta, h, e, js)
                except Exception as x:
                    return self.aviso(f"No se ha podido guardar: {x}")
                t = Adw.Toast(title="PDF guardado. Al imprimirlo, elige «tamaño real» (100 %)", button_label="Abrir", timeout=8)
                t.connect("button-clicked", lambda *a: Gtk.FileLauncher.new(Gio.File.new_for_path(ruta)).launch(self, None, None))
                self.avisos.add_toast(t)
            d.save(self, None, elegido)
        self._componer(luego)

    def _imprimir(self, *a):
        def luego(h, e, js):
            op = Gtk.PrintOperation(job_name=h.titulo or "Mapa IGN", n_pages=len(js), use_full_page=True, unit=Gtk.Unit.POINTS,
                                    embed_page_setup=False)
            ps = Gtk.PageSetup()
            ps.set_paper_size(Gtk.PaperSize.new("iso_" + h.papel.lower()))
            ps.set_orientation(Gtk.PageOrientation.LANDSCAPE if h.apaisado else Gtk.PageOrientation.PORTRAIT)
            op.set_default_page_setup(ps)
            vivas = []                      # GTK llama a show_page después de draw-page: ver hoja.dibujar

            def pagina(op, c, i):
                vivas.append(hoja.dibujar(c.get_cairo_context(), h, e, i, js[i]))
                del vivas[:-2]
            op.connect("draw-page", pagina)
            try:
                if op.run(Gtk.PrintOperationAction.PRINT_DIALOG, self) == Gtk.PrintOperationResult.APPLY:
                    self.aviso("Enviado a la impresora")
            except GLib.Error as x:
                self.aviso(f"No se ha podido imprimir: {x.message}")
        self._componer(luego)

    # --- guardados ---
    def _panel_guardados(self):
        p = Adw.PreferencesPage()
        g = Adw.PreferencesGroup(description="Coloca en pantalla la zona que quieras tener sin conexión y guárdala.")
        self.b_guardar = Gtk.Button(label="Guardar esta zona…", css_classes=["pill", "suggested-action"], halign=Gtk.Align.CENTER)
        self.b_guardar.connect("clicked", self._guardar)
        g.add(self.b_guardar)
        p.add(g)
        self.g_mapas = Adw.PreferencesGroup(title="Mapas guardados")
        p.add(self.g_mapas)
        self.filas_mapas = []
        return p

    def _llenar_guardados(self):
        for f in self.filas_mapas:
            self.g_mapas.remove(f)
        self.filas_mapas = []
        for m in self.alm.mapas():
            fecha = datetime.date.fromtimestamp(m["fecha"]).strftime("%d-%m-%Y")
            n = ESTILOS[m["estilo"]].titulo
            f = Adw.ActionRow(title=GLib.markup_escape_text(m["nombre"]), activatable=True,
                              subtitle=f"{n}, hasta zoom {m['zmax']}, {fecha}" + ("" if m["completo"] else "\nIncompleto: pulsa ↻ para seguir"))
            f.connect("activated", lambda _, m=m: self._ver(m))
            for ic, tip, fn in (("view-refresh-symbolic", "Volver a bajarlo para actualizarlo" if m["completo"] else "Seguir bajando", self._renovar),
                                ("user-trash-symbolic", "Borrar", self._borrar)):
                b = Gtk.Button(icon_name=ic, tooltip_text=tip, valign=Gtk.Align.CENTER, css_classes=["flat"])
                b.connect("clicked", lambda _, m=m, fn=fn: fn(m))
                f.add_suffix(b)
            self.g_mapas.add(f)
            self.filas_mapas.append(f)
        if not self.filas_mapas:
            f = Adw.ActionRow(title="Todavía no hay ninguno")
            self.g_mapas.add(f)
            self.filas_mapas.append(f)
        self.g_mapas.set_description(f"Ocupado en disco: {tam(self.alm.ocupado())}, con lo que se ha ido viendo.")
        self._zonas()

    def _zonas(self):
        ver = self.pila.get_visible_child_name() == "guardados"
        self.mapa.zonas = [(m["caja"], m["nombre"]) for m in self.alm.mapas()] if ver else []
        self.mapa.queue_draw()

    def _ver(self, m):
        self.estilos.set_active_name(m["estilo"])
        self.mapa.encuadrar(*geo.a_mundo(m["lat1"], m["lon0"]), *geo.a_mundo(m["lat0"], m["lon1"]))

    def _guardar(self, *a):
        caja = self.mapa.caja()
        e = self.mapa.estilo
        d = Adw.AlertDialog(heading="Guardar esta zona")
        g = Adw.PreferencesGroup()
        nombre = Adw.EntryRow(title="Nombre", text=self.mapa.marca[2] if self.mapa.marca else "")
        g.add(nombre)
        capas = {}
        for k, x in ESTILOS.items():
            capas[k] = Adw.SwitchRow(title=x.titulo, active=x is e)
            g.add(capas[k])
        det = Adw.SpinRow.new_with_range(12, 19, 1)
        det.set_title("Detalle (zoom máximo)")
        det.set_subtitle("16 basta para andar; 17-18, para ver casas")
        det.set_value(16)
        g.add(det)
        d.set_extra_child(g)
        d.add_response("no", "Cancelar")
        d.add_response("si", "Guardar")
        d.set_response_appearance("si", Adw.ResponseAppearance.SUGGESTED)
        d.set_default_response("si")

        def elegidas():
            return list(dict.fromkeys(c.clave for k, f in capas.items() if f.get_active() for c in ESTILOS[k].capas))

        def cuenta(*a):
            _, n, b = almacen.plan(caja, elegidas(), int(det.get_value()))
            t = f"{hoja.miles(n)} teselas, unos {tam(b)}"
            if n > almacen.TOPE:
                t += f". Demasiado (tope {hoja.miles(almacen.TOPE)}): acerca el mapa o baja el detalle"
            d.set_body(t)
            d.set_response_enabled("si", 0 < n <= almacen.TOPE and bool(nombre.get_text().strip()))
        for f in capas.values():
            f.connect("notify::active", cuenta)
        det.connect("notify::value", cuenta)
        nombre.connect("changed", cuenta)
        cuenta()

        def responde(_, r):
            if r != "si":
                return
            est = e.clave if capas[e.clave].get_active() else next(k for k, f in capas.items() if f.get_active())
            i = self.alm.apuntar(nombre.get_text().strip(), elegidas(), est, caja, int(det.get_value()))
            self._llenar_guardados()
            self._bajar(next(m for m in self.alm.mapas() if m["id"] == i))
        d.connect("response", responde)
        d.present(self)

    def _renovar(self, m):
        self._bajar(m, renovar=bool(m["completo"]))

    def _bajar(self, m, renovar=False):
        if self.cancelar:
            return self.aviso("Espera a que acabe lo que está en marcha")
        self.cancelar = cancel = threading.Event()
        self._ocupada(True, "Empezando…")

        def hilo():
            try:
                r = self.alm.descargar(m, self._avance(m["nombre"]), cancel, renovar)
            except Exception as x:
                print("descarga", x)
                r = -1
            GLib.idle_add(fin, r)

        def fin(r):
            self._ocupada(False)
            self._llenar_guardados()
            self.aviso(f"«{m['nombre']}» ya está guardado" if r == 0 else
                       f"«{m['nombre']}» ha quedado incompleto: pulsa ↻ para seguir donde estaba")
        threading.Thread(target=hilo, daemon=True).start()

    def _borrar(self, m):
        if self.cancelar:
            return self.aviso("Espera a que acabe lo que está en marcha")
        d = Adw.AlertDialog(heading=f"¿Borrar «{m['nombre']}»?", body="Se quita del disco. Para volver a tenerlo hará falta conexión.")
        d.add_response("no", "Cancelar")
        d.add_response("si", "Borrar")
        d.set_response_appearance("si", Adw.ResponseAppearance.DESTRUCTIVE)

        def responde(_, r):
            if r == "si":
                self.alm.borrar(m["id"])
                self.mapa.texturas.clear()
                self._llenar_guardados()
        d.connect("response", responde)
        d.present(self)


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID)

    def do_startup(self):
        Adw.Application.do_startup(self)
        css = Gtk.CssProvider()
        css.load_from_string(".estado { padding: 3px 8px; border-radius: 6px; }")
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, 600)

    def do_activate(self):
        v = self.get_active_window() or Ventana(self)
        v.present()


def main():
    GLib.set_prgname(APP_ID)
    return App().run(sys.argv)
