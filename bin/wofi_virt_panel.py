"""Panel de control de wofi-virt: ventana Qt 6 (con el estilo, los colores y los íconos de
KDE Plasma) con tres pestañas:

  VM        las VMs a la izquierda y, para la elegida, sus acciones, qué abrir por defecto,
            el SSH (usuario, IP y clave), los snapshots y el inicio automático
  Config    las opciones globales del config, con Predeterminados / Restablecer / Aplicar
  Acerca de versión, autor, componentes y licencia, como el «Acerca de» de KDE

La ventana solo muestra y confirma: cada acción la corre `wofi-virt --do <acción> <vm>`
en segundo plano, así un SSH que espera a que arranque la VM no la congela, y los
errores llegan como notificación, igual que desde el menú.
"""
import os
import platform
import subprocess
import sys
import threading

import PySide6
from PySide6.QtCore import QObject, QPointF, QRectF, QSize, Qt, QTimer, QUrl, Signal, qVersion
from PySide6.QtGui import (QColor, QDesktopServices, QFont, QGuiApplication, QIcon, QPainter,
                           QPen, QPixmap, QPolygonF)
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialogButtonBox,
                               QFileDialog, QFormLayout, QFrame, QGridLayout, QGroupBox,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMainWindow, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QSpinBox,
                               QSplitter, QTabWidget, QTextBrowser, QToolBar, QVBoxLayout,
                               QWidget)

STATE = {"running": "corriendo", "paused": "pausada", "off": "apagada"}
# En una pantalla de este tamaño o menor (lógico, ya con la escala), el panel va maximizado
SMALL_SCREEN = (1920, 1080)
CHROME = 130  # barra de herramientas + pestañas, antes de mostrarse (después se mide)
REFRESH_MS = 5000
DHCP = "(dhcp)"

# Botones de energía al lado de «Abrir»: solo ícono, con tooltip y color (estado → botones)
START = "#1e8449"  # verde: iniciar / reanudar
_OFF = ("Apagar (ACPI)", "power", "shutdown", "#c0392b")
_REBOOT = ("Reiniciar", "reboot", "reboot", "#d35400")
_KILL = ("Forzar apagado (como desenchufarla)", "kill", "destroy", "#7b241c")
POWER_BUTTONS = {
    "running": (_OFF, _REBOOT, ("Pausar", "pause", "suspend", "#b7950b"), _KILL),
    "paused": (("Reanudar", "play", "resume", START), _KILL),
}


def glyph(kind, size=24):
    """Ícono blanco dibujado a mano (los del tema son de color y no se leen sobre el fondo)."""
    pm = QPixmap(size * 2, size * 2)  # al doble, para que se vea nítido en pantallas con escala
    pm.setDevicePixelRatio(2)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    s = size
    pen = QPen(Qt.white, s * 0.11, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    box = QRectF(s * 0.2, s * 0.2, s * 0.6, s * 0.6)
    if kind == "power":  # ⏻: círculo abierto arriba, con la raya
        p.drawArc(box, 60 * 16, -300 * 16)
        p.drawLine(QPointF(s / 2, s * 0.12), QPointF(s / 2, s * 0.48))
    elif kind == "reboot":  # flecha circular
        p.drawArc(box, 90 * 16, -300 * 16)
        p.setPen(Qt.NoPen)
        p.setBrush(Qt.white)
        p.drawPolygon(QPolygonF([QPointF(s * 0.5, s * 0.06), QPointF(s * 0.5, s * 0.34),
                                 QPointF(s * 0.7, s * 0.2)]))
    elif kind == "pause":
        p.setPen(Qt.NoPen)
        p.setBrush(Qt.white)
        p.drawRoundedRect(QRectF(s * 0.26, s * 0.2, s * 0.17, s * 0.6), 1.5, 1.5)
        p.drawRoundedRect(QRectF(s * 0.57, s * 0.2, s * 0.17, s * 0.6), 1.5, 1.5)
    elif kind == "play":
        p.setPen(Qt.NoPen)
        p.setBrush(Qt.white)
        p.drawPolygon(QPolygonF([QPointF(s * 0.3, s * 0.18), QPointF(s * 0.3, s * 0.82),
                                 QPointF(s * 0.82, s * 0.5)]))
    elif kind == "kill":  # stop: corta en seco
        p.setPen(Qt.NoPen)
        p.setBrush(Qt.white)
        p.drawRoundedRect(QRectF(s * 0.24, s * 0.24, s * 0.52, s * 0.52), 2, 2)
    p.end()
    return QIcon(pm)


def power_style(color):
    """Botón cuadrado relleno con el color de la acción (más claro al pasar el mouse)."""
    c = QColor(color)
    return (f"QPushButton {{ background: {c.name()}; border: 1px solid {c.darker(140).name()};"
            f" border-radius: 6px; }}"
            f" QPushButton:hover {{ background: {c.lighter(125).name()}; }}"
            f" QPushButton:pressed {{ background: {c.darker(120).name()}; }}")  # sufijo de la IP automática en el campo IP


class Bridge(QObject):
    """Devuelve al hilo de la interfaz el resultado de un trabajo en segundo plano."""
    done = Signal(object, object)


def icon(*names):
    """Ícono del tema de Plasma (el primero que exista)."""
    for n in names:
        if QIcon.hasThemeIcon(n):
            return QIcon.fromTheme(n)
    return QIcon()


class Panel(QMainWindow):
    def __init__(self, wv, vms, name):
        super().__init__()
        self.wv, self.vms, self.current = wv, vms, None
        # resultado de «¿entra sin contraseña?» por VM: cada prueba que falla suma penalidad
        # en el sshd (PerSourcePenalties de OpenSSH ≥ 9.8) y, si se repite, corta las conexiones
        self.key_cache = {}
        self.bridge = Bridge()
        self.bridge.done.connect(lambda fn, res: fn(res))
        self.setWindowTitle("Máquinas virtuales — panel de control")
        self.setWindowIcon(QIcon(str(wv.APP_ICON)))
        self.resize(1200, 960)  # se ve casi todo sin scroll
        self.auto_max = False  # lo maximizó fit_screen (no el usuario)

        bar = QToolBar(movable=False)
        bar.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        bar.addAction(icon("view-refresh"), "Actualizar", self.reload)
        bar.addSeparator()
        bar.addAction(icon("virt-manager", "computer"), "Abrir virt-manager", self.wv.manager)
        self.addToolBar(bar)

        split = QSplitter()
        self.list = QListWidget()
        self.list.setIconSize(QSize(32, 32))
        self.list.setMinimumWidth(260)
        self.list.currentItemChanged.connect(self.on_select)
        # doble clic o Enter: la abre como desde el menú (lo marcado en «Al elegirla»)
        self.list.itemActivated.connect(lambda _it: self.current and self.do("open", self.current))
        self.list.setToolTip("Doble clic o Enter: abrirla como desde el menú")
        split.addWidget(self.list)
        self.scroll = QScrollArea(widgetResizable=True, frameShape=QFrame.NoFrame)
        split.addWidget(self.scroll)
        split.setStretchFactor(1, 1)
        split.setSizes([320, 880])

        self.tabs = QTabWidget(documentMode=True)
        self.tabs.addTab(split, icon("computer", "virt-manager"), "VM")
        self.config = ConfigPage(wv, self.reload)
        self.tabs.addTab(self.config, icon("configure", "preferences-system"), "Config")
        self.tabs.addTab(AboutPage(wv, self.bg), icon("help-about"), "Acerca de")
        self.setCentralWidget(self.tabs)

        self.fill_list(name)
        self.timer = QTimer(self, interval=REFRESH_MS, timeout=self.tick)
        self.timer.start()

    # ---------- tamaño según la pantalla ----------
    def follow_screen(self):
        """En Wayland el compositor elige la pantalla al mostrarla: se decide ahí, y de
        nuevo si la pasan a otro monitor."""
        self.windowHandle().screenChanged.connect(lambda _s: self.fit_screen())
        self.fit_screen()
        self.fit_height()

    def fit_screen(self):
        screen = self.screen()
        if screen is None:
            return
        size = screen.size()
        small = size.width() <= SMALL_SCREEN[0] and size.height() <= SMALL_SCREEN[1]
        if small and not self.isMaximized():
            self.auto_max = True
            self.showMaximized()
        elif not small and self.auto_max:
            self.auto_max = False
            self.showNormal()

    # ---------- segundo plano ----------
    def bg(self, work, done):
        def run():
            self.bridge.done.emit(done, work())
        threading.Thread(target=run, daemon=True).start()

    # ---------- lista de VMs ----------
    def fill_list(self, select=None):
        self.list.blockSignals(True)
        self.list.clear()
        for vm in self.vms:
            state = f"{self.wv.MARK[vm['state']]} {STATE[vm['state']]}".strip()
            sub = " · ".join(p for p in (state, vm["title"], vm["ip"]) if p)
            it = QListWidgetItem(QIcon(str(self.os_icon(vm))), f"{vm['name']}\n{sub}")
            it.setData(Qt.UserRole, vm["name"])
            self.list.addItem(it)
        self.list.blockSignals(False)
        names = [v["name"] for v in self.vms]
        row = names.index(select) if select in names else 0
        if self.vms:
            self.list.setCurrentRow(row)
            self.on_select(self.list.currentItem())
        self.fit_height()

    def fit_height(self):
        """Con muchas VMs, se estira para que entren todas en la lista (tope: el alto
        disponible de la pantalla). Solo crece: si lo agrandaste vos, lo respeta."""
        if self.isMaximized() or not self.list.count():
            return
        rows = sum(self.list.sizeHintForRow(i) for i in range(self.list.count()))
        needed = rows + 2 * self.list.frameWidth() + 4 + (self.height() - self.list.height()
                                                          if self.isVisible() else CHROME)
        screen = self.screen()
        top = screen.availableGeometry().height() if screen else needed
        height = min(max(self.height(), needed), top)
        if height > self.height():
            self.resize(self.width(), height)

    def os_icon(self, vm):
        return self.wv.ICONS_DIR / f"os-{vm['os']}.png"

    def on_select(self, item, _prev=None):
        if item is None:
            return
        name = item.data(Qt.UserRole)
        self.current = next(v for v in self.vms if v["name"] == name)
        self.show_vm(self.current)

    def reload(self):
        name = self.current["name"] if self.current else None

        def done(vms):
            self.vms = vms
            self.fill_list(name)
        self.bg(self.wv.load_vms, done)

    def tick(self):
        """Cada tanto, si cambió el estado o la IP de alguna VM, actualiza."""
        def done(vms):
            key = lambda vs: [(v["name"], v["state"], v["ip"]) for v in vs]  # noqa: E731
            if key(vms) != key(self.vms):
                self.vms = vms
                self.fill_list(self.current["name"] if self.current else None)
        self.bg(self.wv.load_vms, done)

    # ---------- detalle de la VM ----------
    def show_vm(self, vm):
        wv, st = self.wv, vm["state"]
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(12)

        # Cabecera
        top = QHBoxLayout()
        pic = QLabel()
        pic.setPixmap(QIcon(str(self.os_icon(vm))).pixmap(64, 64))
        top.addWidget(pic)
        texts = QVBoxLayout()
        title = QLabel(vm["name"])
        f = QFont(title.font())
        f.setPointSizeF(f.pointSizeF() * 1.6)
        f.setBold(True)
        title.setFont(f)
        texts.addWidget(title)
        info = QLabel(" · ".join(p for p in (wv.OS_NAME[vm["os"]], STATE[st], vm["title"],
                                             vm["ip"]) if p))
        self.info, self.info_base = info, info.text()  # show_key le suma «✓ entra sin…»
        info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        info.setWordWrap(True)  # si es largo baja de renglón, no empuja los botones fuera de vista
        info.setEnabled(False)  # gris, como los subtítulos de Plasma
        texts.addWidget(info)
        top.addLayout(texts, 1)
        o = wv.open_options(vm)
        opener = QPushButton(icon("media-playback-start"), "Abrir" if st == "running" else
                             "Iniciar y abrir")

        def describe(o):
            what = ["virt-manager al frente" if o["front"] or not o["ssh"] else "virt-manager minimizado"]
            opener.setToolTip("Como desde el menú: " + " + ".join(what + ["SSH"] * o["ssh"]))
        describe(o)
        opener.setDefault(True)
        opener.setMinimumHeight(40)
        if st != "running":  # «Iniciar y abrir»: verde, como los de energía
            opener.setIcon(glyph("play", 16))
            opener.setStyleSheet(power_style(START) + " QPushButton { color: white; padding: 0 14px; }")
        opener.clicked.connect(lambda: self.do("open", vm))
        top.addWidget(opener, 0, Qt.AlignVCenter)
        for tip, kind, action, color in POWER_BUTTONS.get(st, ()):
            btn = QPushButton(glyph(kind), "")
            btn.setToolTip(tip)
            btn.setAccessibleName(tip)
            btn.setFixedSize(40, 40)
            btn.setIconSize(QSize(24, 24))
            btn.setStyleSheet(power_style(color))
            if action == "destroy":
                btn.clicked.connect(lambda: self.confirm(
                    f"¿Forzar el apagado de {vm['name']}?",
                    "Es como desenchufarla: se pierde lo que no esté guardado.",
                    "Forzar apagado", lambda: self.do("destroy", vm)))
            else:
                btn.clicked.connect(lambda _=False, a=action: self.do(a, vm))
            top.addWidget(btn, 0, Qt.AlignVCenter)
        lay.addLayout(top)

        # Acciones según el estado
        acts = []
        if st == "off":
            acts += [("Iniciar y abrir virt-manager", ("media-playback-start",), "console"),
                     ("Iniciar (virt-manager minimizado)", ("go-down", "window-minimize"), "start-min")]
        else:
            acts += [("Abrir en virt-manager", ("video-display", "computer"), "console")]
        use_ssh = wv.ssh_enabled(vm)  # el botón SSH va en el grupo SSH → General
        if st == "running":
            acts += [("Copiar IP", ("edit-copy",), "copy-ip")]
        acts += [("Detalles en virt-manager", ("document-properties", "configure"), "details")]
        box = QGroupBox("Acciones")
        grid = QGridLayout(box)
        for i, (label, icons, action) in enumerate(acts):
            btn = QPushButton(icon(*icons), label)
            btn.clicked.connect(lambda _=False, a=action: self.do(a, vm))
            grid.addWidget(btn, i // 3, i % 3)
        lay.addWidget(box)

        # IP e inicio automático
        box = QGroupBox("Red y arranque")
        form = QFormLayout(box)
        fixed = wv.VM_OPTS["IP"].get(vm["name"], "")
        ip = QLineEdit(fixed or (f"{vm['ip']} {DHCP}" if vm.get("ip") else ""))
        ip.setPlaceholderText("automática (DHCP, ARP, agente o la placa de red virtual)")
        ip.setToolTip("Fija: escribí la IP sola (libvirt no la ve en el DHCP). "
                      f"Vacía o con «{DHCP}»: automática.")
        ip.setClearButtonEnabled(True)
        ip.editingFinished.connect(lambda: self.save_ip(vm, ip))
        row = QHBoxLayout()
        row.addWidget(ip, 1)
        find = QPushButton(icon("edit-find", "system-search"), "Buscar en la red")
        find.setToolTip("Busca la MAC de su placa de red virtual en la red del bridge")
        found = QLabel("")
        find.clicked.connect(lambda: self.find_ip(vm, found))
        find.setEnabled(st == "running")
        row.addWidget(find)
        form.addRow("IP:", row)
        form.addRow("", found)
        form.setRowVisible(found, False)  # hasta que se busque
        self.ip_form = form
        auto = QCheckBox("Iniciarla al arrancar el equipo")
        auto.setChecked(wv.autostart_on(vm))
        auto.toggled.connect(lambda on: self.do("autostart", vm, "on" if on else "off"))
        form.addRow("Arranque:", auto)
        lay.addWidget(box)

        # Qué abre un clic en el menú
        box = QGroupBox("Al abrirla (desde el menú o desde acá)")
        v = QVBoxLayout(box)
        front = QCheckBox("Abrir virt-manager al frente (si no, se abre minimizado)")
        front.setChecked(o["front"])
        sshc = QCheckBox("Abrir SSH en kitty" if use_ssh else
                         "Abrir SSH en kitty (el SSH está desactivado en esta VM)")
        sshc.setChecked(o["ssh"])
        sshc.setEnabled(use_ssh)

        def save():
            opts = [k for k, c in (("front", front), ("ssh", sshc)) if c.isChecked()]
            wv.save_vm_option("OPEN", vm["name"], ",".join(opts) or "none")
            describe(wv.open_options(vm))
        front.toggled.connect(save)
        sshc.toggled.connect(save)
        v.addWidget(front)
        v.addWidget(sshc)
        closing = QCheckBox("Al apagarse la VM, cerrar su virt-manager y su pestaña de SSH")
        closing.setChecked(wv.close_on_off(vm["name"]))
        closing.toggled.connect(lambda on: wv.save_vm_option("CLOSE", vm["name"], "" if on else "no"))
        v.addWidget(closing)
        hint = QLabel("También con el botón de arriba o con doble clic en la lista.")
        hint.setEnabled(False)
        v.addWidget(hint)
        lay.addWidget(box)

        # SSH
        box = QGroupBox("SSH")
        # como los grupos activables de KDE: destildado, se apaga todo el bloque
        box.setCheckable(True)
        box.setChecked(use_ssh)
        box.setToolTip("Por defecto, activado salvo en las VMs Windows")

        def toggle_ssh(on):
            default = vm["os"] != "windows"
            wv.save_vm_option("USE_SSH", vm["name"], "" if on == default else ("yes" if on else "no"))
            QTimer.singleShot(0, lambda: self.show_vm(vm))  # botones y checkbox de SSH
        box.toggled.connect(toggle_ssh)
        box_lay = QVBoxLayout(box)
        ssh_tabs = QTabWidget()
        box_lay.addWidget(ssh_tabs)
        general = QWidget()
        cols = QHBoxLayout(general)  # 50/50: a la izquierda los datos, a la derecha el botón SSH
        left = QWidget()
        form = QFormLayout(left)
        form.setContentsMargins(0, 0, 0, 0)
        cols.addWidget(left, 1)
        if st == "running":  # solo con la VM prendida
            go = QPushButton(icon("utilities-terminal", "konsole"), "SSH")
            go.setToolTip("Abre el SSH en kitty")
            go.setIconSize(QSize(32, 32))
            go.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            f = QFont(go.font())
            f.setPointSizeF(f.pointSizeF() * 1.4)
            f.setBold(True)
            go.setFont(f)
            go.clicked.connect(lambda: self.do("ssh", vm))
            cols.addWidget(go, 1)
            self.ssh_button = go
        else:
            self.ssh_button = None
        ssh_tabs.addTab(general, "General")
        self.ssh_tabs = ssh_tabs
        user = QLineEdit(wv.SSH_VM.get(vm["name"], ""))
        user.setPlaceholderText(wv.CONF["SSH_USER"] or "usuario, usuario@host u opciones (-p 2222)")
        user.setClearButtonEnabled(True)
        user.textChanged.connect(lambda t: wv.save_vm_option("SSH", vm["name"], t.strip()))
        form.addRow("Usuario:", user)

        shell = QComboBox()
        shell.addItem("Predeterminada (la de la VM)", "")
        for s in wv.SHELLS:
            shell.addItem(s, s)
        shell.setCurrentIndex(max(0, shell.findData(wv.VM_OPTS["SHELL"].get(vm["name"], ""))))
        shell.setToolTip("Con qué consola entra el SSH (ssh -t … 'exec <consola> -l')")
        shell.currentIndexChanged.connect(
            lambda _i: wv.save_vm_option("SHELL", vm["name"], shell.currentData()))
        form.addRow("Consola:", shell)

        wait = QSpinBox(minimum=0, maximum=600, suffix=" s")
        wait.setSpecialValueText(f"global ({wv.BOOT_WAIT:g} s)")  # 0: usa BOOT_WAIT
        try:
            wait.setValue(int(float(wv.VM_OPTS["WAIT"].get(vm["name"], "0"))))
        except ValueError:
            wait.setValue(0)
        wait.setToolTip("Al iniciarla para SSH, cuánto espera a que tenga IP y atienda el "
                        "puerto. En 0, el de la pestaña Config.")
        wait.valueChanged.connect(
            lambda v: wv.save_vm_option("WAIT", vm["name"], str(v) if v else ""))
        form.addRow("Espera al iniciar:", wait)
        if vm["os"] in wv.KEY_OS:
            extras = QWidget()
            form = QFormLayout(extras)  # de acá en más, las filas van a la pestaña Extras
            ssh_tabs.addTab(extras, "Extras")
            key_box = QWidget()
            row = QHBoxLayout(key_box)
            row.setContentsMargins(0, 0, 0, 0)
            key = QPushButton(icon("document-encrypt", "dialog-password"), "Enviar clave SSH")
            key.setToolTip(f"ssh-copy-id con {wv.ssh_key()}: pide la contraseña una vez")
            key.clicked.connect(lambda: self.do("send-key", vm))
            check = QPushButton(icon("view-refresh"), "Comprobar")
            check.setToolTip("Comprobar si entra sin contraseña (el resultado va arriba)")
            check.setEnabled(st == "running")
            check.clicked.connect(lambda: self.check_key(vm, force=True))
            row.addWidget(key)
            row.addWidget(check)
            row.addStretch(1)
            form.addRow("Clave:", key_box)

            # con la clave andando: un comando cualquiera y apagar / reiniciar desde adentro
            cmd_box = QWidget()
            cmd_row = QHBoxLayout(cmd_box)
            cmd_row.setContentsMargins(0, 0, 0, 0)
            cmd = QLineEdit()
            cmd.setClearButtonEnabled(True)
            cmd.setPlaceholderText("p. ej. uptime, df -h, apk upgrade…")
            send = QPushButton(icon("system-run", "utilities-terminal"), "Enviar")
            send.setToolTip("Lo corre por SSH en una pestaña de kitty; la salida queda a la vista")

            def run_cmd():
                if cmd.text().strip():
                    self.do("ssh-cmd", vm, cmd.text().strip())
            send.clicked.connect(run_cmd)
            cmd.returnPressed.connect(run_cmd)
            cmd_row.addWidget(cmd, 1)
            cmd_row.addWidget(send)
            form.addRow("Comando:", cmd_box)

            power_box = QWidget()
            power_row = QGridLayout(power_box)  # 3 por fila: con muchos propios, no ensancha
            power_row.setContentsMargins(0, 0, 0, 0)
            power_btns = []
            off = QPushButton(icon("system-shutdown"), "Apagar (TTY)")
            off.setToolTip(f"{wv.power_command(vm, 'poweroff')} por SSH, desde adentro de la VM")
            off.clicked.connect(lambda: self.confirm(
                f"¿Apagar {vm['name']} desde adentro?",
                f"Corre «{wv.power_command(vm, 'poweroff')}» por SSH.", "Apagar",
                lambda: self.do("ssh-poweroff", vm)))
            boot = QPushButton(icon("system-reboot"), "Reiniciar (TTY)")
            boot.setToolTip(f"{wv.power_command(vm, 'reboot')} por SSH, desde adentro de la VM")
            boot.clicked.connect(lambda: self.do("ssh-reboot", vm))
            power_btns += [off, boot]
            if vm["os"] == "linux":  # los botones propios (Config → Botones por SSH)
                for n, (command, sudo, close) in enumerate(wv.custom_buttons(), 1):
                    b = QPushButton(icon("object-locked", "dialog-password") if sudo else
                                    icon("system-run", "utilities-terminal"),
                                    short(command).replace("&", "&&"))  # & no es atajo
                    full = wv.with_sudo(vm, command) if sudo else command
                    b.setToolTip(f"{full} por SSH; " + ("la pestaña se cierra al terminar "
                                 "(si falla, queda el error)" if close else
                                 "la salida queda a la vista"))
                    b.clicked.connect(lambda _=False, n=n: self.do("ssh-custom", vm, str(n)))
                    power_btns.append(b)
            for i, b in enumerate(power_btns):
                power_row.addWidget(b, i // 3, i % 3)
            for c in range(3):
                power_row.setColumnStretch(c, 1)
            form.addRow("Por SSH:", power_box)
            hint = dim("El comando y apagar / reiniciar por SSH aparecen cuando la clave "
                       "entra sin contraseña (lo dice arriba, junto a la IP).")
            form.addRow(hint)
            self.key_form, self.key_extra, self.key_hint = form, (cmd_box, power_box), hint
            self.key_box = key_box  # Enviar clave y Comprobar: se ocultan cuando ya entra
            for w in self.key_extra:
                form.setRowVisible(w, False)  # hasta que la clave dé ✓
            if st == "running" and use_ssh:
                self.check_key(vm)
        lay.addWidget(box)

        # Snapshots
        box = QGroupBox("Snapshots")
        form = QFormLayout(box)
        snaps = wv.snapshots(vm)[::-1]
        row = QHBoxLayout()
        combo = QComboBox()
        combo.addItems(snaps or ["(sin snapshots)"])
        combo.setEnabled(bool(snaps))
        revert = QPushButton(icon("edit-undo", "document-revert"), "Volver a este")
        delete = QPushButton(icon("edit-delete"), "Borrar")
        for b in (revert, delete):
            b.setEnabled(bool(snaps))
        revert.clicked.connect(lambda: self.confirm(
            f"¿Volver {vm['name']} a {combo.currentText()}?",
            "Se pierde todo lo hecho desde ese snapshot.", "Volver",
            lambda: self.do("snapshot-revert", vm, combo.currentText())))
        delete.clicked.connect(lambda: self.confirm(
            f"¿Borrar el snapshot {combo.currentText()}?", "No se puede deshacer.", "Borrar",
            lambda: self.do("snapshot-delete", vm, combo.currentText())))
        row.addWidget(combo, 1)
        row.addWidget(revert)
        row.addWidget(delete)
        form.addRow("Existentes:", row)
        row = QHBoxLayout()
        sname = QLineEdit()
        sname.setPlaceholderText("vacío: fecha y hora")
        create = QPushButton(icon("camera-photo", "document-new"), "Crear snapshot")
        create.clicked.connect(lambda: self.do("snapshot-create", vm, sname.text().strip()))
        sname.returnPressed.connect(create.click)
        row.addWidget(sname, 1)
        row.addWidget(create)
        form.addRow("Nuevo:", row)
        lay.addWidget(box)


        lay.addStretch(1)
        self.scroll.setWidget(page)

    # ---------- acciones ----------
    def do(self, action, vm, *args):
        """La corre wofi-virt --do en segundo plano; al rato, actualiza la lista."""
        if action == "send-key":  # que la próxima vez lo vuelva a probar
            self.key_cache = {k: v for k, v in self.key_cache.items() if k[0] != vm["name"]}
        subprocess.Popen([sys.executable, sys.argv[0], "--do", action, vm["name"], *args],
                         start_new_session=True, stdin=subprocess.DEVNULL)
        for ms in (2000, 6000):
            QTimer.singleShot(ms, self.reload)

    def save_ip(self, vm, field):
        """IP sola: fija. Vacía o con «(dhcp)»: automática. Inválida o de esta PC: no."""
        text = field.text().strip()
        current = self.wv.VM_OPTS["IP"].get(vm["name"], "")
        value = "" if not text or text.endswith(DHCP) else text
        if value and not self.wv.vm_ip_ok(value):
            field.setStyleSheet("color: #da4453")  # rojo de Plasma
            field.setToolTip(f"«{value}» no es una IPv4 de una VM (o es de esta PC): no se guardó")
            return
        field.setStyleSheet("")
        if value != current:
            self.wv.save_vm_option("IP", vm["name"], value)
            self.reload()

    def find_ip(self, vm, label):
        self.ip_form.setRowVisible(label, True)
        label.setText("buscando la placa de red virtual…")

        def done(res):
            try:
                ip, nics = res
                label.setText(f"→ {ip}  (MAC {', '.join(m for _, m in nics)}): si es fija, "
                              "ponela arriba" if ip else "no respondió en la red del bridge")
            except RuntimeError:  # ya se eligió otra VM
                pass
        self.bg(lambda: (self.wv.nic_ip(vm["name"], scan=True), self.wv.vm_nics(vm["name"])), done)

    def check_key(self, vm, force=False):
        cache_key = (vm["name"], vm.get("ip"), self.wv.SSH_VM.get(vm["name"], ""),
                     self.wv.CONF["SSH_USER"])
        if not force and cache_key in self.key_cache:
            self.show_key(self.key_cache[cache_key])
            return
        self.show_key(f"comprobando la clave (espera el SSH hasta {self.wv.boot_wait(vm):g} s)…")

        def done(ok):
            if ok in (True, False):  # «no atiende» no se guarda: la próxima vez, de nuevo
                self.key_cache[cache_key] = ok
            if self.current and self.current["name"] == vm["name"]:  # sigue elegida
                self.show_key(ok)
        self.bg(lambda: self.wv.key_works(vm), done)

    def show_key(self, ok):
        """El estado de la clave, al final de la línea gris del encabezado; con ✓, muestra
        el comando y apagar / reiniciar en la pestaña Extras."""
        if isinstance(ok, str) and ok != "down":
            text = ok  # «comprobando…»
        else:
            text = {True: "✓ entra sin contraseña",
                    False: "✗ pide contraseña: enviá la clave (Extras)",
                    "down": "el SSH no atiende: probá de nuevo con Comprobar (Extras)"}.get(ok, "")
        try:
            self.info.setText(" · ".join(p for p in (self.info_base, text) if p))
            for w in self.key_extra:
                self.key_form.setRowVisible(w, ok is True)
            self.key_form.setRowVisible(self.key_hint, ok is not True)
            self.key_form.setRowVisible(self.key_box, ok is not True)  # ya entra
        except (RuntimeError, AttributeError):  # ya se eligió otra VM
            return

    def confirm(self, question, detail, yes, then):
        box = QMessageBox(QMessageBox.Warning, "Confirmar", question, parent=self)
        box.setInformativeText(detail)
        ok = box.addButton(yes, QMessageBox.DestructiveRole)
        box.addButton("Cancelar", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is ok:
            then()


def big_title(text, scale=1.6):
    lbl = QLabel(text)
    f = QFont(lbl.font())
    f.setPointSizeF(f.pointSizeF() * scale)
    f.setBold(True)
    lbl.setFont(f)
    return lbl


def short(text, width=22):
    """El texto de un botón propio: el comando, cortado si es largo."""
    return text if len(text) <= width else text[:width - 1] + "…"


def dim(text, wrap=True):
    lbl = QLabel(text, wordWrap=wrap)
    lbl.setEnabled(False)  # gris, como los textos de ayuda de Plasma
    return lbl


def screens():
    """Las opciones de SCREEN: la más grande, la del foco y cada pantalla conectada."""
    return [("big", "La más grande"), ("focus", "La que tiene el foco"),
            *[(s.name(), f"{s.name()} ({s.size().width()}×{s.size().height()})")
              for s in QGuiApplication.screens() if s.name()]]


# Opciones globales del config: (grupo, [(clave, etiqueta, tipo, extra, ayuda)])
# (en «choice», extra puede ser una función que arma las opciones al abrir la página)
FIELDS = [
    ("Conexión", [
        ("URI", "Conexión de libvirt:", "edit-combo", ["qemu:///system", "qemu:///session"],
         "qemu:///session para las VMs de tu usuario"),
    ]),
    ("Ventanas", [
        ("SCREEN", "Consola y detalles en:", "choice", screens,
         "La pantalla donde se abren maximizadas las ventanas de las VMs"),
    ]),
    ("Menú (wofi)", [
        ("ICONS", "Ícono de cada sistema:", "choice",
         [("img", "Imágenes"), ("emoji", "Emoji (🐧 🪟 🍎)"), ("none", "Ninguno")], ""),
        ("ICON_SIZE", "Tamaño de los íconos:", "spin", (16, 96, " px"), ""),
    ]),
    ("Terminal (kitty)", [
        ("KITTY_SOCKET", "Socket de control remoto:", "line", None,
         "El de kitty --listen-on"),
        ("OPEN_IN", "El SSH se abre en:", "choice",
         [("tab", "Una pestaña de la kitty abierta"), ("window", "Una ventana nueva")], ""),
    ]),
    ("SSH", [
        ("SSH_USER", "Usuario para todas:", "line", None,
         "Vacío: el de ~/.ssh/config o el tuyo. Cada VM puede tener el suyo en la pestaña VM."),
        ("SSH_OPTS", "Opciones de ssh:", "line", None, "Para todas las VMs"),
        ("SSH_KEY", "Clave pública a enviar:", "file", None,
         "Vacío: ~/.ssh/id_ed25519.pub, id_ecdsa o id_rsa (si no hay, la crea)"),
        ("BOOT_WAIT", "Espera al iniciar para SSH:", "spin", (0, 600, " s"),
         "Cuánto espera a que la VM tenga IP y atienda el puerto"),
    ]),
    ("Logs", [
        ("LOG_DAYS", "Guardar los logs:", "spin", (0, 365, " días"),
         "En {LOG_DIR}: ssh.log (cada comando por SSH y su código) y "
         "wofi-virt.log (acciones, avisos y errores). 0: sin logs."),
    ]),
]


class ConfigPage(QWidget):
    """Las opciones globales, al estilo de Preferencias del sistema de Plasma."""
    def __init__(self, wv, applied):
        super().__init__()
        self.wv, self.applied, self.widgets = wv, applied, {}
        outer = QVBoxLayout(self)
        scroll = QScrollArea(widgetResizable=True, frameShape=QFrame.NoFrame)
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(20, 16, 20, 16)
        where = str(wv.CONFIG).replace(str(wv.HOME), "~", 1)
        lay.addWidget(dim(f"Se guardan en {where}. Lo de cada VM (usuario, IP, qué abrir) "
                          "está en la pestaña VM."))
        for group, fields in FIELDS:
            box = QGroupBox(group)
            form = QFormLayout(box)
            form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
            for key, text, kind, extra, help_ in fields:
                help_ = help_.replace("{LOG_DIR}", str(wv.LOG_DIR).replace(str(wv.HOME), "~", 1))
                w = self.make(key, kind, extra)
                if help_:
                    w.setToolTip(help_)
                if os.environ.get(f"WOFI_VIRT_{key}") is not None:
                    w.setEnabled(False)
                    w.setToolTip(f"La pisa la variable de entorno WOFI_VIRT_{key}")
                form.addRow(text, w)
                if help_:
                    form.addRow("", dim(help_, wrap=False))
            lay.addWidget(box)
        lay.addWidget(self.make_buttons())
        lay.addStretch(1)
        scroll.setWidget(page)
        outer.addWidget(scroll)

        self.buttons = QDialogButtonBox(QDialogButtonBox.RestoreDefaults |
                                        QDialogButtonBox.Reset | QDialogButtonBox.Apply)
        self.buttons.button(QDialogButtonBox.RestoreDefaults).setText("Predeterminados")
        self.buttons.button(QDialogButtonBox.Reset).setText("Restablecer")
        self.buttons.button(QDialogButtonBox.Apply).setText("Aplicar")
        self.buttons.button(QDialogButtonBox.RestoreDefaults).clicked.connect(
            lambda: self.load(self.wv.DEFAULTS, []))
        self.buttons.button(QDialogButtonBox.Reset).clicked.connect(lambda: self.load(self.wv.CONF))
        self.buttons.button(QDialogButtonBox.Apply).clicked.connect(self.apply)
        outer.addWidget(self.buttons)
        self.load(wv.CONF)

    def make(self, key, kind, extra):
        if kind == "edit-combo":
            w = QComboBox(editable=True)
            w.addItems(extra)
            w.currentTextChanged.connect(self.changed)
        elif kind == "choice":
            w = QComboBox()
            for value, text in (extra() if callable(extra) else extra):
                w.addItem(text, value)
            w.currentIndexChanged.connect(self.changed)
        elif kind == "spin":
            lo, hi, suffix = extra
            w = QSpinBox(minimum=lo, maximum=hi, suffix=suffix)
            w.valueChanged.connect(self.changed)
            if suffix == " días":  # 1 día, 0: sin logs
                w.setSpecialValueText("sin logs")
                w.plural = lambda v, w=w: w.setSuffix(" día" if v == 1 else " días")
                w.valueChanged.connect(w.plural)
        elif kind == "file":
            w = QWidget()
            row = QHBoxLayout(w)
            row.setContentsMargins(0, 0, 0, 0)
            w.line = QLineEdit()
            w.line.setClearButtonEnabled(True)
            w.line.setPlaceholderText("automática")
            w.line.textChanged.connect(self.changed)
            pick = QPushButton(icon("document-open"), "Elegir…")
            pick.clicked.connect(lambda: self.pick_key(w.line))
            row.addWidget(w.line, 1)
            row.addWidget(pick)
        else:
            w = QLineEdit()
            w.setClearButtonEnabled(True)
            w.textChanged.connect(self.changed)
        w.kind = kind
        self.widgets[key] = w
        return w

    def make_buttons(self):
        """Botones por SSH propios: un comando y si va con sudo; se agregan los que quieras
        y salen en la fila «Por SSH» de las VMs Linux (cuando la clave entra)."""
        box = QGroupBox("Botones por SSH (VMs Linux)")
        lay = QVBoxLayout(box)
        self.button_rows = QVBoxLayout()
        self.button_rows.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(self.button_rows)
        row = QHBoxLayout()
        add = QPushButton(icon("list-add"), "Agregar botón")
        add.clicked.connect(lambda: (self.add_button_row("", False).setFocus(), self.changed()))
        row.addWidget(add)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addWidget(dim("Salen en la pestaña VM → SSH → Extras, fila «Por SSH», junto a "
                          "Apagar y Reiniciar. sudo: se agrega si el usuario no es root. Cerrar TTY: la "
                          "pestaña de kitty se cierra al terminar (si falla, queda el error)."))
        return box

    def add_button_row(self, command, sudo, close=False):
        w = QWidget()
        row = QHBoxLayout(w)
        row.setContentsMargins(0, 0, 0, 0)
        w.line = QLineEdit(command)
        w.line.setClearButtonEnabled(True)
        w.line.setPlaceholderText("comando, p. ej. apt update && apt upgrade -y")
        w.line.textChanged.connect(self.changed)
        w.sudo = QCheckBox("sudo")
        w.sudo.setChecked(sudo)
        w.sudo.toggled.connect(self.changed)
        w.close = QCheckBox("Cerrar TTY")
        w.close.setChecked(close)
        w.close.setToolTip("Al terminar bien, cierra la pestaña de kitty (si falla, queda el error)")
        w.close.toggled.connect(self.changed)
        drop = QPushButton(icon("edit-delete", "list-remove"), "")
        drop.setToolTip("Sacar este botón")
        drop.clicked.connect(lambda: (w.setParent(None), w.deleteLater(), self.changed()))
        row.addWidget(w.line, 1)
        row.addWidget(w.sudo)
        row.addWidget(w.close)
        row.addWidget(drop)
        self.button_rows.addWidget(w)
        return w.line

    def buttons_now(self):
        """Lo que hay escrito ahora en la lista (sin las filas vacías)."""
        rows = (self.button_rows.itemAt(i).widget() for i in range(self.button_rows.count()))
        return [(w.line.text().strip(), w.sudo.isChecked(), w.close.isChecked()) for w in rows
                if w is not None and w.parent() is not None and w.line.text().strip()]

    def set_buttons(self, buttons):
        while self.button_rows.count():
            w = self.button_rows.takeAt(0).widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        for button in buttons:
            self.add_button_row(*button)

    def pick_key(self, line):
        path, _ = QFileDialog.getOpenFileName(self, "Clave pública SSH",
                                              str(self.wv.HOME / ".ssh"),
                                              "Claves públicas (*.pub);;Todos (*)")
        if path:
            line.setText(path.replace(str(self.wv.HOME), "~", 1))

    def get(self, key):
        w = self.widgets[key]
        if w.kind == "edit-combo":
            return w.currentText().strip()
        if w.kind == "choice":
            return w.currentData()
        if w.kind == "spin":
            return str(w.value())
        if w.kind == "file":
            return w.line.text().strip()
        return w.text().strip()

    def set(self, key, value):
        w = self.widgets[key]
        w.blockSignals(True)
        if w.kind == "edit-combo":
            w.setCurrentText(value)
        elif w.kind == "choice":
            if value and w.findData(value) < 0:  # una pantalla que ahora no está conectada
                w.addItem(f"{value} (no conectada)", value)
            w.setCurrentIndex(max(0, w.findData(value)))
        elif w.kind == "spin":
            try:
                w.setValue(int(float(value)))
            except ValueError:
                w.setValue(int(self.wv.DEFAULTS[key]))
        elif w.kind == "file":
            w.line.blockSignals(True)
            w.line.setText(value)
            w.line.blockSignals(False)
        else:
            w.setText(value)
        w.blockSignals(False)
        if hasattr(w, "plural"):  # set() no avisa: el sufijo, a mano
            w.plural(w.value())

    def load(self, values, buttons=None):
        for key in self.widgets:
            self.set(key, values.get(key, self.wv.DEFAULTS[key]))
        self.set_buttons(self.wv.custom_buttons() if buttons is None else buttons)
        self.changed()

    def pending(self):
        return {k: self.get(k) for k in self.widgets
                if self.widgets[k].isEnabled() and self.get(k) != self.wv.CONF.get(k, "")}

    def changed(self, *_):
        if not hasattr(self, "buttons"):  # todavía armando la página
            return
        dirty = bool(self.pending()) or self.buttons_now() != self.wv.custom_buttons()
        self.buttons.button(QDialogButtonBox.Apply).setEnabled(dirty)
        self.buttons.button(QDialogButtonBox.Reset).setEnabled(dirty)
        defaults = all(self.get(k) == self.wv.DEFAULTS[k] for k in self.widgets) and \
            not self.buttons_now()
        self.buttons.button(QDialogButtonBox.RestoreDefaults).setEnabled(not defaults)

    def apply(self):
        for key, value in self.pending().items():
            self.wv.save_option(key, value)
        if self.buttons_now() != self.wv.custom_buttons():
            self.wv.save_custom_buttons(self.buttons_now())
        self.changed()
        self.applied()


def version_of(cmd):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
        out = (r.stdout or r.stderr).strip().splitlines()
        return out[0] if out else "—"
    except (OSError, subprocess.TimeoutExpired):
        return "no instalado"


class AboutPage(QWidget):
    """Como el «Acerca de» de las aplicaciones de KDE."""
    def __init__(self, wv, bg):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 16)
        top = QHBoxLayout()
        pic = QLabel()
        pic.setPixmap(QIcon(str(wv.APP_ICON)).pixmap(96, 96))
        top.addWidget(pic, 0, Qt.AlignTop)
        texts = QVBoxLayout()
        texts.addWidget(big_title("wofi-virt", 2.0))
        texts.addWidget(QLabel(f"Versión {wv.VERSION}"))
        texts.addWidget(QLabel("Lanzador de máquinas virtuales de libvirt para KDE Plasma"))
        texts.addStretch(1)
        top.addLayout(texts, 1)
        lay.addLayout(top)

        tabs = QTabWidget()
        about = QLabel(
            "<p>Tus máquinas virtuales de libvirt a un atajo de teclado: las elegís en wofi, "
            "cada una con el ícono de su sistema, y se abren en virt-manager, siempre "
            "maximizadas o minimizadas. Con panel de control, SSH en kitty, envío de la "
            "clave SSH, snapshots y cierre al apagarse.</p>"
            "<p>© 2026 Alvaro Fimpel</p>"
            f'<p><a href="{wv.REPO_URL}">{wv.REPO_URL}</a></p>'
            '<p>Licencia: <a href="#licencia">MIT</a></p>'
            "<p><small>Proyecto independiente, sin relación con Red Hat ni con el proyecto "
            "virt-manager.</small></p>", wordWrap=True, openExternalLinks=False,
            alignment=Qt.AlignTop)
        about.setTextInteractionFlags(Qt.TextBrowserInteraction)
        about.linkActivated.connect(lambda url: tabs.setCurrentIndex(3) if url == "#licencia"
                                    else QDesktopServices.openUrl(QUrl(url)))
        about.setContentsMargins(12, 12, 12, 12)
        tabs.addTab(about, "Acerca de")

        author = QLabel(
            "<p><b>Alvaro Fimpel</b><br>Autor</p>"
            '<p><a href="https://github.com/afimpel">github.com/afimpel</a></p>'
            "<p>Hecho con la ayuda de Claude Code.</p>", wordWrap=True, openExternalLinks=True,
            alignment=Qt.AlignTop)
        author.setContentsMargins(12, 12, 12, 12)
        tabs.addTab(author, "Autor")

        comps = QWidget()
        form = QFormLayout(comps)
        form.setContentsMargins(12, 12, 12, 12)
        form.addRow("wofi-virt:", QLabel(wv.VERSION))
        form.addRow("Python:", QLabel(platform.python_version()))
        form.addRow("Qt:", QLabel(qVersion()))
        form.addRow("PySide6:", QLabel(PySide6.__version__))
        slow = {"libvirt (virsh):": ["virsh", "--version"],
                "virt-manager:": ["virt-manager", "--version"],
                "wofi:": ["wofi", "--version"], "kitty:": ["kitty", "--version"],
                "KDE Plasma:": ["plasmashell", "--version"]}
        labels = {}
        for name in slow:
            labels[name] = QLabel("…")
            form.addRow(name, labels[name])

        def done(res):
            for name, text in res.items():
                try:
                    labels[name].setText(text)
                except RuntimeError:
                    pass
        bg(lambda: {n: version_of(c) for n, c in slow.items()}, done)
        tabs.addTab(comps, "Componentes")

        lic = QTextBrowser(openExternalLinks=True)
        try:
            lic.setPlainText((wv.ICONS_DIR.parent / "LICENSE").read_text())
        except OSError:
            lic.setPlainText("MIT")
        tabs.addTab(lic, "Licencia")
        lay.addWidget(tabs, 1)


def run(wv, vms, name=None):
    app = QApplication.instance() or QApplication([sys.argv[0]])
    app.setApplicationName("wofi-virt")
    app.setDesktopFileName("wofi-virt")  # ícono y agrupación en la barra de tareas
    win = Panel(wv, vms, name)
    win.show()
    win.follow_screen()
    app.exec()


if __name__ == "__main__":
    sys.exit("Se abre con: wofi-virt --panel [vm]")
