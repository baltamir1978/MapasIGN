import copy
import datetime
import json
import os
import sys
import threading
import time

from PyQt6.QtCore import QObject, QPoint, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QAction, QDesktopServices, QIcon, QKeySequence, QPainter, QPalette, QShortcut
from PyQt6.QtPrintSupport import QPrintDialog, QPrinter
from PyQt6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                             QFormLayout, QFrame, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                             QListWidgetItem, QMainWindow, QMenu, QMessageBox, QProgressBar, QPushButton, QScrollArea,
                             QSpinBox, QSplitter, QTabWidget, QToolButton, QVBoxLayout, QWidget)

from . import APP_ID, VERSION, almacen, buscar, geo, hoja
from .capas import ATRIBUCION, ESTILOS
from .mapa import Mapa


def _xdg(var, defecto):
    return os.environ.get(var) or os.path.expanduser(defecto)


DATOS = os.path.join(_xdg("XDG_DATA_HOME", "~/.local/share"), "mapas-ign")
AJUSTES = os.path.join(_xdg("XDG_CONFIG_HOME", "~/.config"), "mapas-ign.json")
DETALLES = ["Automático", "Más nítido, letra pequeña", "Más simple, letra grande"]
VALOR_DETALLE = [0, 1, -1]
OSD = "background: rgba(30, 30, 30, 0.78); color: white; border-radius: 6px;"


def tam(b):
    for u in ("B", "KB", "MB", "GB"):
        if b < 1024 or u == "GB":
            return (f"{b:.1f} {u}" if u == "GB" or u == "MB" and b < 10 else f"{b:.0f} {u}").replace(".", ",")
        b /= 1024


def icono(*nombres):
    for n in nombres:
        if QIcon.hasThemeIcon(n):
            return QIcon.fromTheme(n)
    return QIcon()


def formulario(caja):
    f = QFormLayout(caja)
    f.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    return f


def combo(opciones, elegido=0):
    c = QComboBox()
    c.addItems(opciones)
    c.setCurrentIndex(elegido)
    return c


def nota(texto):
    l = QLabel(texto)
    l.setWordWrap(True)
    l.setForegroundRole(QPalette.ColorRole.PlaceholderText)    # gris, como texto secundario (sin desactivarla)
    return l


class Puente(QObject):
    """Los hilos no pueden tocar la ventana: le pasan funciones que se ejecutan en el suyo."""
    hecho = pyqtSignal(object)

    def __init__(self):
        super().__init__()
        self.hecho.connect(lambda f: f())

    def luego(self, f, *a):
        self.hecho.emit(lambda: f(*a))


class Aviso(QFrame):
    """Aviso que se va solo, abajo en el centro del mapa, con un botón si hace falta."""

    def __init__(self, padre):
        super().__init__(padre)
        self.setStyleSheet("Aviso { background: rgba(30, 30, 30, 0.9); border-radius: 8px; }"
                           "QLabel { color: white; } QPushButton { color: white; background: rgba(255,255,255,0.15);"
                           " border: none; border-radius: 4px; padding: 4px 10px; }")
        c = QHBoxLayout(self)
        c.setContentsMargins(14, 8, 10, 8)
        self.texto = QLabel()
        self.texto.setWordWrap(True)
        self.texto.setTextFormat(Qt.TextFormat.PlainText)
        self.boton = QPushButton()
        self.boton.clicked.connect(self._pulsa)
        c.addWidget(self.texto, 1)
        c.addWidget(self.boton)
        self.accion = None
        self.reloj = QTimer(self, singleShot=True, timeout=self.hide)
        self.hide()

    def mostrar(self, texto, boton=None, accion=None, segundos=5):
        self.texto.setText(texto)
        self.accion = accion
        self.boton.setVisible(bool(boton))
        self.boton.setText(boton or "")
        self.colocar()
        self.show()
        self.raise_()
        self.reloj.start(segundos * 1000)

    def colocar(self):
        p = self.parentWidget()
        w = min(560, p.width() - 40)
        self.setFixedWidth(w)
        self.adjustSize()
        self.move((p.width() - w) // 2, p.height() - self.height() - 44)

    def _pulsa(self):
        self.hide()
        if self.accion:
            self.accion()


class Lienzo(QWidget):
    """El mapa con sus botones encima."""

    def __init__(self, mapa):
        super().__init__()
        self.mapa = mapa
        mapa.setParent(self)
        self.estilos = QFrame(self)
        self.estilos.setStyleSheet("QFrame { background: rgba(30,30,30,0.78); border-radius: 8px; }"
                                   "QToolButton { color: white; border: none; border-radius: 6px; padding: 5px 12px; }"
                                   "QToolButton:checked { background: rgba(255,255,255,0.25); }"
                                   "QToolButton:hover:!checked { background: rgba(255,255,255,0.1); }")
        c = QHBoxLayout(self.estilos)
        c.setContentsMargins(4, 4, 4, 4)
        c.setSpacing(2)
        self.grupo = QButtonGroup(self)
        self.botones = {}
        for e in ESTILOS.values():
            b = QToolButton(text=e.titulo, checkable=True)
            self.grupo.addButton(b)
            self.botones[e.clave] = b
            c.addWidget(b)
        self.zoom = []
        for d, tip, txt in ((1, "Acercar (+)", "+"), (-1, "Alejar (−)", "−")):
            b = QToolButton(self, text=txt, toolTip=tip)   # texto blanco: los iconos del tema salen oscuros sobre el fondo
            b.setFixedSize(36, 36)
            b.setStyleSheet("QToolButton { background: rgba(30,30,30,0.78); border-radius: 18px; border: none;"
                            " color: white; font-size: 16pt; }"
                            "QToolButton:hover { background: rgba(60,60,60,0.9); }")
            b.clicked.connect(lambda _, d=d: mapa.poner_zoom(mapa.zoom + d))
            self.zoom.append(b)
        self.estado = QLabel(self)
        self.atrib = QLabel("© Instituto Geográfico Nacional", self)
        for l in (self.estado, self.atrib):
            l.setStyleSheet(OSD + "padding: 3px 8px; font-size: 9pt;")
        self.aviso = Aviso(self)

    def resizeEvent(self, e):
        w, h = self.width(), self.height()
        self.mapa.setGeometry(0, 0, w, h)
        self.estilos.adjustSize()
        self.estilos.move((w - self.estilos.width()) // 2, 10)
        for i, b in enumerate(reversed(self.zoom)):
            b.move(w - 12 - b.width(), h - 40 - b.height() - i * (b.height() + 6))
        self.atrib.adjustSize()
        self.atrib.move(w - self.atrib.width() - 8, h - self.atrib.height() - 8)
        self.estado.setMaximumWidth(max(50, w - self.atrib.width() - 30))
        self.estado.adjustSize()
        self.estado.move(8, h - self.estado.height() - 8)
        if self.aviso.isVisible():
            self.aviso.colocar()

    def poner_estado(self, t):
        self.estado.setText(t)
        self.estado.adjustSize()
        self.estado.move(8, self.height() - self.estado.height() - 8)


class Ventana(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Mapas IGN")
        self.resize(1180, 760)
        self.setMinimumSize(360, 400)
        self.alm = almacen.Almacen(os.path.join(DATOS, "teselas.db"))
        self.aj = self._leer_ajustes()
        self.cancelar = None
        self.busqueda = 0
        self.puente = Puente()
        self.mapa = Mapa(self.alm)
        self.hoja = hoja.Hoja(0, 0)

        # Barra de arriba: panel, búsqueda y menú
        arriba = QWidget()
        c = QHBoxLayout(arriba)
        c.setContentsMargins(8, 6, 8, 6)
        self.b_panel = QToolButton(icon=icono("sidebar-show", "view-split-left-right", "view-sidebar"),
                                   toolTip="Panel (F9)", checkable=True, checked=True, autoRaise=True)
        if self.b_panel.icon().isNull():
            self.b_panel.setText("Panel")
        self.b_panel.toggled.connect(lambda si: self.panel.setVisible(si))
        c.addWidget(self.b_panel)
        c.addStretch(1)
        self.entrada = QLineEdit(placeholderText="Pueblo, monte, calle o coordenadas", clearButtonEnabled=True)
        self.entrada.addAction(icono("edit-find", "search"), QLineEdit.ActionPosition.LeadingPosition)
        self.entrada.setMinimumWidth(200)
        self.entrada.setMaximumWidth(420)
        self.entrada.returnPressed.connect(self._buscar)
        c.addWidget(self.entrada, 3)
        c.addStretch(1)
        menu = QMenu(self)
        self.a_sinred = QAction("Trabajar sin conexión", self, checkable=True)
        self.a_sinred.toggled.connect(self._sin_red)
        menu.addAction(self.a_sinred)
        menu.addAction("Acerca de Mapas IGN", self._acerca)
        b = QToolButton(icon=icono("application-menu", "open-menu", "open-menu-symbolic"), toolTip="Menú", autoRaise=True,
                        popupMode=QToolButton.ToolButtonPopupMode.InstantPopup)
        if b.icon().isNull():
            b.setText("☰")
        b.setMenu(menu)
        c.addWidget(b)

        # Resultados de la búsqueda, en una lista que se abre bajo la entrada
        self.lista = QListWidget(self)
        self.lista.setWindowFlags(Qt.WindowType.Popup)
        self.lista.setMinimumWidth(380)
        self.lista.itemActivated.connect(self._elige_sitio)
        self.lista.itemClicked.connect(self._elige_sitio)

        # Mapa, panel y barra de progreso
        self.lienzo = Lienzo(self.mapa)
        self.panel = QTabWidget()
        self.panel.setDocumentMode(True)
        self.panel.addTab(self._desplazable(self._panel_imprimir()), icono("document-print"), "Imprimir")
        self.panel.addTab(self._desplazable(self._panel_guardados()), icono("folder-download", "document-save"), "Guardados")
        self.panel.setMinimumWidth(320)
        self.panel.setMaximumWidth(400)
        div = QSplitter()
        div.addWidget(self.panel)
        div.addWidget(self.lienzo)
        div.setStretchFactor(1, 1)
        div.setCollapsible(1, False)
        div.setSizes([340, 840])
        self.barra = QWidget()
        c = QHBoxLayout(self.barra)
        c.setContentsMargins(12, 4, 12, 6)
        self.prog = QProgressBar(textVisible=True)
        c.addWidget(self.prog, 1)
        b = QPushButton("Cancelar")
        b.clicked.connect(lambda: self.cancelar and self.cancelar.set())
        c.addWidget(b)
        self.barra.hide()
        todo = QWidget()
        c = QVBoxLayout(todo)
        c.setContentsMargins(0, 0, 0, 0)
        c.setSpacing(0)
        c.addWidget(arriba)
        c.addWidget(div, 1)
        c.addWidget(self.barra)
        self.setCentralWidget(todo)

        # Atajos
        for tecla, f in (("Ctrl+S", self._pdf), ("Ctrl+P", self._imprimir), ("Ctrl+F", self._foco_busqueda),
                         ("F9", self.b_panel.toggle)):
            QShortcut(QKeySequence(tecla), self, f)

        # Estado inicial
        self.mapa.ir(*self.aj.get("vista", [43.2, -4.81, 13]))
        est = self.aj.get("estilo") if self.aj.get("estilo") in ESTILOS else "topo"
        self.lienzo.botones[est].setChecked(True)
        self._estilo(est)
        for k, b in self.lienzo.botones.items():
            b.clicked.connect(lambda _, k=k: self._estilo(k))
        self.mapa.movido.connect(lambda: self._donde(*self.mapa.centro()))
        self.mapa.cursor.connect(self._donde)
        self.panel.currentChanged.connect(lambda _: self._cambia_panel())
        self._cambia_hoja(encuadra=False)
        self._llenar_guardados()
        self._cambia_panel()
        self._donde(*self.mapa.centro())
        self.mapa.setFocus()

    def _desplazable(self, w):
        s = QScrollArea(widgetResizable=True, frameShape=QFrame.Shape.NoFrame)
        s.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        s.setWidget(w)
        return s

    # --- ajustes ---
    def _leer_ajustes(self):
        try:
            with open(AJUSTES) as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def closeEvent(self, e):
        self.aj.update(vista=[*self.mapa.centro(), self.mapa.zoom], estilo=self.mapa.estilo.clave,
                       papel=self.f_papel.currentIndex(), orienta=self.f_orienta.currentIndex(),
                       escala=self.f_escala.currentIndex(), cuadricula=self.f_cuad.isChecked())
        os.makedirs(os.path.dirname(AJUSTES), exist_ok=True)
        with open(AJUSTES, "w") as f:
            json.dump(self.aj, f)
        if self.cancelar:
            self.cancelar.set()
        self.mapa.ex.shutdown(wait=False, cancel_futures=True)
        e.accept()

    def aviso(self, t, boton=None, accion=None, segundos=5):
        self.lienzo.aviso.mostrar(t, boton, accion, segundos)

    def _acerca(self):
        QMessageBox.about(self, "Acerca de Mapas IGN",
                          f"<h3>Mapas IGN {VERSION}</h3><p>Ver, guardar e imprimir a escala los mapas del IGN.</p>"
                          f"<p>Mapas: {ATRIBUCION}<br>Búsqueda: Photon (© colaboradores de OpenStreetMap) y CartoCiudad (IGN)</p>"
                          "<p>Bruno Altamirano · Licencia MIT</p>")

    def _sin_red(self, si):
        self.mapa.red = not si
        self.mapa.reintentar()

    # --- mapa ---
    def _estilo(self, k):
        self.mapa.poner_estilo(k)
        self._detalle()

    def _donde(self, lat, lon):
        h, e, n = geo.a_utm(lat, lon)
        self.lienzo.poner_estado(f"{lat:.5f}, {lon:.5f}   ·   UTM {h}N {e:.0f} {n:.0f}   ·   zoom {self.mapa.zoom:.1f}")

    def _foco_busqueda(self):
        self.entrada.setFocus()
        self.entrada.selectAll()

    def _buscar(self):
        q = self.entrada.text().strip()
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
            self.puente.luego(llega, r, e)

        def llega(r, e):
            if n != self.busqueda:
                return
            if e:
                self.aviso("No se ha podido buscar: ¿hay conexión? Las coordenadas funcionan sin red")
            elif not r:
                self.aviso("No se ha encontrado nada")
            else:
                self.lista.clear()
                for s in r:
                    i = QListWidgetItem(s[0] + (f"\n{s[1]}" if s[1] else ""))
                    i.setData(Qt.ItemDataRole.UserRole, s)
                    self.lista.addItem(i)
                self.lista.setCurrentRow(0)
                w = max(380, self.entrada.width())
                alto = min(420, sum(self.lista.sizeHintForRow(i) for i in range(self.lista.count())) + 8)
                self.lista.resize(w, alto)
                self.lista.move(self.entrada.mapToGlobal(QPoint(0, self.entrada.height() + 2)))
                self.lista.show()
                self.lista.setFocus()
        threading.Thread(target=hilo, daemon=True).start()

    def _elige_sitio(self, i):
        nombre, _, lat, lon = i.data(Qt.ItemDataRole.UserRole)
        self.lista.hide()
        self.mapa.marca = (lat, lon, nombre)
        self.mapa.ir(lat, lon, max(self.mapa.zoom, 14))
        self.mapa.setFocus()

    # --- imprimir ---
    def _panel_imprimir(self):
        p = QWidget()
        c = QVBoxLayout(p)
        g = QGroupBox("Hoja")
        f = formulario(g)
        f.addRow(nota("Mueve el mapa para colocar lo que quieras dentro del recuadro rojo."))
        self.f_titulo = QLineEdit(placeholderText="Opcional")
        self.f_papel = combo(list(hoja.PAPELES), min(1, self.aj.get("papel", 0)))
        self.f_orienta = combo(["Vertical", "Apaisado"], min(1, self.aj.get("orienta", 0)))
        self.f_escala = combo([f"1:{hoja.miles(e)}" for e in hoja.ESCALAS], min(len(hoja.ESCALAS) - 1, self.aj.get("escala", 3)))
        self.f_det = combo(DETALLES)
        self.f_cuad = QCheckBox("Cuadrícula UTM", checked=self.aj.get("cuadricula", True),
                                toolTip="Para dar y buscar coordenadas con el mapa en la mano")
        for t, w in (("Título", self.f_titulo), ("Papel", self.f_papel), ("Orientación", self.f_orienta),
                     ("Escala", self.f_escala), ("Detalle", self.f_det)):
            f.addRow(t, w)
        f.addRow(self.f_cuad)
        c.addWidget(g)
        g = QGroupBox("Mural de varias hojas")
        f = formulario(g)
        f.addRow(nota("Se solapan 1 cm para pegarlas."))
        self.f_cols = QSpinBox(minimum=1, maximum=6)
        self.f_filas = QSpinBox(minimum=1, maximum=6)
        f.addRow("Hojas a lo ancho", self.f_cols)
        f.addRow("Hojas a lo alto", self.f_filas)
        c.addWidget(g)
        for w in (self.f_papel, self.f_orienta, self.f_escala):
            w.currentIndexChanged.connect(lambda _: self._cambia_hoja())
        for w in (self.f_cols, self.f_filas):
            w.valueChanged.connect(lambda _: self._cambia_hoja())
        self.f_cuad.toggled.connect(lambda _: self._cambia_hoja(False))
        self.f_det.currentIndexChanged.connect(lambda _: self._cambia_hoja(False))
        self.resumen = nota("")
        c.addWidget(self.resumen)
        b = QHBoxLayout()
        self.b_pdf = QPushButton(icono("document-save"), "Guardar PDF…")
        self.b_pdf.clicked.connect(self._pdf)
        self.b_imp = QPushButton(icono("document-print"), "Imprimir…", default=True)
        self.b_imp.clicked.connect(self._imprimir)
        b.addWidget(self.b_pdf)
        b.addWidget(self.b_imp)
        c.addLayout(b)
        c.addStretch(1)
        return p

    def _cambia_hoja(self, encuadra=True):
        h = self.hoja
        h.papel = list(hoja.PAPELES)[self.f_papel.currentIndex()]
        h.apaisado = self.f_orienta.currentIndex() == 1
        h.escala = hoja.ESCALAS[self.f_escala.currentIndex()]
        h.columnas, h.filas = self.f_cols.value(), self.f_filas.value()
        h.cuadricula = self.f_cuad.isChecked()
        h.detalle = VALOR_DETALLE[self.f_det.currentIndex()]
        h.lat, h.lon = self.mapa.centro()
        self._detalle()
        if encuadra:
            self._encuadra()
        self.mapa.update()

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
        self.resumen.setText(t + ".")

    def _cambia_panel(self):
        imp = self.panel.currentIndex() == 0
        self.mapa.hoja = self.hoja if imp else None
        self._zonas()
        if imp:
            QTimer.singleShot(0, self._encuadra)

    def _ocupada(self, si, texto=""):
        self.barra.setVisible(si)
        self.prog.setValue(0)
        self.prog.setFormat(texto)
        for b in (self.b_pdf, self.b_imp, self.b_guardar):
            b.setEnabled(not si)
        if not si:
            self.cancelar = None

    def _avance(self, texto):
        ultimo = [0.0]

        def f(hechas, total):
            t = time.monotonic()
            if t - ultimo[0] > 0.1 or hechas == total:
                ultimo[0] = t
                self.puente.luego(lambda: (self.prog.setMaximum(max(1, total)), self.prog.setValue(hechas),
                                           self.prog.setFormat(f"{texto}: {hoja.miles(hechas)} de {hoja.miles(total)}")))
        return f

    def _componer(self, luego):
        """Prepara las páginas en un hilo y llama a luego(hoja, estilo, jpegs)."""
        if self.cancelar:
            return
        h = copy.copy(self.hoja)
        h.lat, h.lon = self.mapa.centro()
        h.titulo = self.f_titulo.text()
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
            self.puente.luego(fin, js, faltan, error)

        def fin(js, faltan, error):
            parado = cancel.is_set()
            self._ocupada(False)
            if error:
                self.aviso(f"No se ha podido preparar el mapa: {error}")
            elif not parado:
                if faltan:
                    r = QMessageBox.warning(self, "Falta parte del mapa",
                                            f"No se han podido bajar {hoja.miles(faltan)} teselas: esas zonas saldrán borrosas o "
                                            "en blanco. Puede ser la conexión o que el IGN no cubra esa zona.",
                                            QMessageBox.StandardButton.Cancel | QMessageBox.StandardButton.Ok,
                                            QMessageBox.StandardButton.Ok)
                    if r == QMessageBox.StandardButton.Ok:
                        luego(h, e, js)
                else:
                    luego(h, e, js)
        threading.Thread(target=hilo, daemon=True).start()

    def _pdf(self):
        def luego(h, e, js):
            nombre = (h.titulo.strip() or f"Mapa {e.titulo.lower()}").replace("/", "-")
            carpeta = self.aj.get("carpeta_pdf") or os.path.expanduser("~")
            ruta, _ = QFileDialog.getSaveFileName(self, "Guardar PDF", os.path.join(carpeta, f"{nombre} 1-{h.escala} {h.papel}.pdf"),
                                                  "PDF (*.pdf)")
            if not ruta:
                return
            if not ruta.lower().endswith(".pdf"):
                ruta += ".pdf"
            self.aj["carpeta_pdf"] = os.path.dirname(ruta)
            try:
                hoja.a_pdf(ruta, h, e, js)
            except Exception as x:
                return self.aviso(f"No se ha podido guardar: {x}")
            self.aviso("PDF guardado. Al imprimirlo, elige «tamaño real» (100 %)", "Abrir",
                       lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(ruta)), 8)
        self._componer(luego)

    def _imprimir(self):
        def luego(h, e, js):
            pr = QPrinter(QPrinter.PrinterMode.HighResolution)
            pr.setDocName(h.titulo or "Mapa IGN")
            pr.setFullPage(True)            # las medidas de la hoja van desde el borde del papel
            pr.setPageLayout(hoja.disposicion(h))
            d = QPrintDialog(pr, self)
            d.setOption(QPrintDialog.PrintDialogOption.PrintPageRange, False)
            if d.exec() != QDialog.DialogCode.Accepted:
                return
            pedido = hoja.disposicion(h).pageSize().id()
            p = None
            try:
                p = QPainter()
                if not p.begin(pr):
                    return self.aviso("No se ha podido imprimir: la impresora no responde")
                hoja.pintar(pr, p, h, e, js, pr.newPage)
            except Exception as x:
                return self.aviso(f"No se ha podido imprimir: {x}")
            finally:
                if p is not None and p.isActive():
                    p.end()
            if pr.pageLayout().pageSize().id() != pedido:
                self.aviso(f"Enviado, pero en otro papel que {h.papel}: la escala no será la de la hoja", segundos=8)
            else:
                self.aviso("Enviado a la impresora")
        self._componer(luego)

    # --- guardados ---
    def _panel_guardados(self):
        p = QWidget()
        c = QVBoxLayout(p)
        c.addWidget(nota("Coloca en pantalla la zona que quieras tener sin conexión y guárdala."))
        self.b_guardar = QPushButton(icono("document-save", "folder-download"), "Guardar esta zona…", default=True)
        self.b_guardar.clicked.connect(self._guardar)
        c.addWidget(self.b_guardar)
        g = QGroupBox("Mapas guardados")
        v = QVBoxLayout(g)
        self.l_mapas = QListWidget()
        self.l_mapas.setFrameShape(QFrame.Shape.NoFrame)
        self.l_mapas.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.l_mapas.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.l_mapas.itemClicked.connect(lambda i: (m := i.data(Qt.ItemDataRole.UserRole)) and self._ver(m))
        v.addWidget(self.l_mapas)
        self.ocupado = nota("")
        v.addWidget(self.ocupado)
        c.addWidget(g, 1)
        return p

    def _fila_mapa(self, m):
        fecha = datetime.date.fromtimestamp(m["fecha"]).strftime("%d-%m-%Y")
        w = QWidget()
        c = QHBoxLayout(w)
        c.setContentsMargins(6, 4, 2, 4)
        textos = QVBoxLayout()
        textos.setSpacing(0)
        t = QLabel(m["nombre"])
        t.setTextFormat(Qt.TextFormat.PlainText)
        t.setWordWrap(True)
        textos.addWidget(t)
        textos.addWidget(nota(f"{ESTILOS[m['estilo']].titulo}, hasta zoom {m['zmax']}, {fecha}"
                              + ("" if m["completo"] else "\nIncompleto: pulsa ↻ para seguir")))
        c.addLayout(textos, 1)
        for ic, tip, fn in ((("view-refresh",), "Volver a bajarlo para actualizarlo" if m["completo"] else "Seguir bajando", self._renovar),
                            (("edit-delete", "user-trash"), "Borrar", self._borrar)):
            b = QToolButton(icon=icono(*ic), toolTip=tip, autoRaise=True)
            b.clicked.connect(lambda _, fn=fn: fn(m))
            c.addWidget(b)
        return w

    def _llenar_guardados(self):
        self.l_mapas.clear()
        ms = self.alm.mapas()
        for m in ms:
            i = QListWidgetItem()
            i.setData(Qt.ItemDataRole.UserRole, m)
            w = self._fila_mapa(m)
            i.setSizeHint(w.sizeHint())
            self.l_mapas.addItem(i)
            self.l_mapas.setItemWidget(i, w)
        if not ms:
            i = QListWidgetItem("Todavía no hay ninguno")
            i.setFlags(Qt.ItemFlag.NoItemFlags)
            self.l_mapas.addItem(i)
        self.ocupado.setText(f"Ocupado en disco: {tam(self.alm.ocupado())}, con lo que se ha ido viendo.")
        self._zonas()

    def _zonas(self):
        ver = self.panel.currentIndex() == 1
        self.mapa.zonas = [(m["caja"], m["nombre"]) for m in self.alm.mapas()] if ver else []
        self.mapa.update()

    def _ver(self, m):
        self.lienzo.botones[m["estilo"]].setChecked(True)
        self._estilo(m["estilo"])
        self.mapa.encuadrar(*geo.a_mundo(m["lat1"], m["lon0"]), *geo.a_mundo(m["lat0"], m["lon1"]))

    def _guardar(self):
        caja = self.mapa.caja()
        e = self.mapa.estilo
        d = QDialog(self, windowTitle="Guardar esta zona")
        f = formulario(d)
        nombre = QLineEdit(self.mapa.marca[2] if self.mapa.marca else "")
        f.addRow("Nombre", nombre)
        capas = {}
        for i, (k, x) in enumerate(ESTILOS.items()):
            capas[k] = QCheckBox(x.titulo, checked=x is e)
            f.addRow("" if i else "Capas", capas[k])
        det = QSpinBox(minimum=12, maximum=19, value=16)
        f.addRow("Detalle (zoom máximo)", det)
        f.addRow(nota("16 basta para andar; 17-18, para ver casas."))
        cuenta_l = QLabel()
        cuenta_l.setWordWrap(True)
        f.addRow(cuenta_l)
        botones = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        botones.button(QDialogButtonBox.StandardButton.Save).setText("Guardar")
        botones.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        botones.accepted.connect(d.accept)
        botones.rejected.connect(d.reject)
        f.addRow(botones)

        def elegidas():
            return list(dict.fromkeys(c.clave for k, w in capas.items() if w.isChecked() for c in ESTILOS[k].capas))

        def cuenta(*a):
            _, n, b = almacen.plan(caja, elegidas(), det.value())
            t = f"{hoja.miles(n)} teselas, unos {tam(b)}"
            if n > almacen.TOPE:
                t += f". Demasiado (tope {hoja.miles(almacen.TOPE)}): acerca el mapa o baja el detalle"
            cuenta_l.setText(t)
            botones.button(QDialogButtonBox.StandardButton.Save).setEnabled(0 < n <= almacen.TOPE and bool(nombre.text().strip()))
        for w in capas.values():
            w.toggled.connect(cuenta)
        det.valueChanged.connect(cuenta)
        nombre.textChanged.connect(cuenta)
        cuenta()
        nombre.setFocus()
        if d.exec() != QDialog.DialogCode.Accepted:
            return
        est = e.clave if capas[e.clave].isChecked() else next(k for k, w in capas.items() if w.isChecked())
        i = self.alm.apuntar(nombre.text().strip(), elegidas(), est, caja, det.value())
        self._llenar_guardados()
        self._bajar(next(m for m in self.alm.mapas() if m["id"] == i))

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
            self.puente.luego(fin, r)

        def fin(r):
            self._ocupada(False)
            self._llenar_guardados()
            self.aviso(f"«{m['nombre']}» ya está guardado" if r == 0 else
                       f"«{m['nombre']}» ha quedado incompleto: pulsa ↻ para seguir donde estaba")
        threading.Thread(target=hilo, daemon=True).start()

    def _borrar(self, m):
        if self.cancelar:
            return self.aviso("Espera a que acabe lo que está en marcha")
        q = QMessageBox(QMessageBox.Icon.Question, f"¿Borrar «{m['nombre']}»?",
                        "Se quita del disco. Para volver a tenerlo hará falta conexión.", parent=self)
        si = q.addButton("Borrar", QMessageBox.ButtonRole.DestructiveRole)
        q.addButton("Cancelar", QMessageBox.ButtonRole.RejectRole)
        q.exec()
        if q.clickedButton() is si:
            self.alm.borrar(m["id"])
            self.mapa.texturas.clear()
            self._llenar_guardados()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Mapas IGN")
    app.setDesktopFileName(APP_ID)
    app.setWindowIcon(QIcon.fromTheme(APP_ID))
    v = Ventana()
    v.show()
    return app.exec()
