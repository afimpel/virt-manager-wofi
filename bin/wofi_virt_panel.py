"""Panel de control de wofi-virt: ventana Qt 6 (con el estilo, los colores y los íconos de
KDE Plasma), con las VMs a la izquierda y, para la elegida, sus acciones, qué abrir por
defecto, el SSH (usuario y clave), los snapshots y el inicio automático.

La ventana solo muestra y confirma: cada acción la corre `wofi-virt --do <acción> <vm>`
en segundo plano, así un SSH que espera a que arranque la VM no la congela, y los
errores llegan como notificación, igual que desde el menú.
"""
import subprocess
import sys
import threading

from PySide6.QtCore import QObject, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFormLayout, QFrame,
                               QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMainWindow, QMessageBox,
                               QPushButton, QScrollArea, QSplitter, QToolBar, QVBoxLayout,
                               QWidget)

STATE = {"running": "corriendo", "paused": "pausada", "off": "apagada"}
REFRESH_MS = 5000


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
        self.bridge = Bridge()
        self.bridge.done.connect(lambda fn, res: fn(res))
        self.setWindowTitle("Máquinas virtuales — panel de control")
        self.setWindowIcon(QIcon(str(wv.APP_ICON)))
        self.resize(1000, 680)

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
        split.setSizes([300, 700])
        self.setCentralWidget(split)

        self.fill_list(name)
        self.timer = QTimer(self, interval=REFRESH_MS, timeout=self.tick)
        self.timer.start()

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
        info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        info.setEnabled(False)  # gris, como los subtítulos de Plasma
        texts.addWidget(info)
        top.addLayout(texts, 1)
        o = wv.open_options(vm)
        opener = QPushButton(icon("media-playback-start"), "Abrir" if st == "running" else
                             "Iniciar y abrir")

        def describe(o):
            what = ["consola al frente" if o["front"] or not o["ssh"] else "consola minimizada"]
            opener.setToolTip("Como desde el menú: " + " + ".join(what + ["SSH"] * o["ssh"]))
        describe(o)
        opener.setDefault(True)
        opener.setMinimumHeight(40)
        opener.clicked.connect(lambda: self.do("open", vm))
        top.addWidget(opener, 0, Qt.AlignVCenter)
        lay.addLayout(top)

        # Acciones según el estado
        acts = []
        if st == "off":
            acts += [("Iniciar y abrir consola", ("media-playback-start",), "console"),
                     ("Iniciar (consola minimizada)", ("go-down", "window-minimize"), "start-min")]
        else:
            acts += [("Abrir consola", ("video-display", "computer"), "console")]
        acts += [("SSH", ("utilities-terminal", "konsole"), "ssh")]
        if st == "running":
            acts += [("Copiar IP", ("edit-copy",), "copy-ip"),
                     ("Apagar", ("system-shutdown",), "shutdown"),
                     ("Reiniciar", ("system-reboot",), "reboot"),
                     ("Pausar", ("media-playback-pause",), "suspend")]
        if st == "paused":
            acts += [("Reanudar", ("media-playback-start",), "resume")]
        if st != "off":
            acts += [("Forzar apagado", ("process-stop", "dialog-cancel"), "destroy")]
        acts += [("Detalles en virt-manager", ("document-properties", "configure"), "details")]
        box = QGroupBox("Acciones")
        grid = QGridLayout(box)
        for i, (label, icons, action) in enumerate(acts):
            btn = QPushButton(icon(*icons), label)
            if action == "destroy":
                btn.clicked.connect(lambda: self.confirm(
                    f"¿Forzar el apagado de {vm['name']}?",
                    "Es como desenchufarla: se pierde lo que no esté guardado.",
                    "Forzar apagado", lambda: self.do("destroy", vm)))
            else:
                btn.clicked.connect(lambda _=False, a=action: self.do(a, vm))
            grid.addWidget(btn, i // 3, i % 3)
        lay.addWidget(box)

        # Qué abre un clic en el menú
        box = QGroupBox("Al abrirla (desde el menú o desde acá)")
        v = QVBoxLayout(box)
        front = QCheckBox("Abrir la consola al frente (si no, se abre minimizada)")
        front.setChecked(o["front"])
        sshc = QCheckBox("Abrir SSH en kitty")
        sshc.setChecked(o["ssh"])

        def save():
            opts = [k for k, c in (("front", front), ("ssh", sshc)) if c.isChecked()]
            wv.save_vm_option("OPEN", vm["name"], ",".join(opts) or "none")
            describe(wv.open_options(vm))
        front.toggled.connect(save)
        sshc.toggled.connect(save)
        v.addWidget(front)
        v.addWidget(sshc)
        closing = QCheckBox("Al apagarse la VM, cerrar su consola y su pestaña de SSH")
        closing.setChecked(wv.close_on_off(vm["name"]))
        closing.toggled.connect(lambda on: wv.save_vm_option("CLOSE", vm["name"], "" if on else "no"))
        v.addWidget(closing)
        hint = QLabel("También con el botón de arriba o con doble clic en la lista.")
        hint.setEnabled(False)
        v.addWidget(hint)
        lay.addWidget(box)

        # SSH
        box = QGroupBox("SSH")
        form = QFormLayout(box)
        user = QLineEdit(wv.SSH_VM.get(vm["name"], ""))
        user.setPlaceholderText(wv.CONF["SSH_USER"] or "usuario, usuario@host u opciones (-p 2222)")
        user.setClearButtonEnabled(True)
        user.textChanged.connect(lambda t: wv.save_vm_option("SSH", vm["name"], t.strip()))
        form.addRow("Usuario:", user)
        ip = QLineEdit(wv.VM_OPTS["IP"].get(vm["name"], ""))
        ip.setPlaceholderText("automática (DHCP, ARP, agente o la placa de red virtual)")
        ip.setToolTip("Si la VM tiene IP fija, ponela: libvirt no la ve en el DHCP")
        ip.setClearButtonEnabled(True)
        ip.textChanged.connect(lambda t: wv.save_vm_option("IP", vm["name"], t.strip()))
        ip.editingFinished.connect(self.reload)
        row = QHBoxLayout()
        row.addWidget(ip, 1)
        find = QPushButton(icon("edit-find", "system-search"), "Buscar en la red")
        find.setToolTip("Busca la MAC de su placa de red virtual en la red del bridge")
        found = QLabel("")
        find.clicked.connect(lambda: self.find_ip(vm, found))
        find.setEnabled(st == "running")
        row.addWidget(find)
        form.addRow("IP fija:", row)
        form.addRow("", found)
        form.setRowVisible(found, False)  # hasta que se busque
        self.ip_form = form
        if vm["os"] == "linux":
            row = QHBoxLayout()
            key = QPushButton(icon("document-encrypt", "dialog-password"), "Enviar clave SSH")
            key.setToolTip(f"ssh-copy-id con {wv.ssh_key()}: pide la contraseña una vez")
            key.clicked.connect(lambda: self.do("send-key", vm))
            check = QPushButton(icon("view-refresh"), "")
            check.setToolTip("Comprobar si entra sin contraseña")
            status = QLabel("comprobando…" if st == "running" else "— la VM está apagada")
            check.clicked.connect(lambda: self.check_key(vm, status))
            row.addWidget(key)
            row.addWidget(check)
            row.addWidget(status, 1)
            form.addRow("Clave:", row)
            if st == "running":
                self.check_key(vm, status)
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

        # Inicio automático
        box = QGroupBox("Con el equipo")
        v = QVBoxLayout(box)
        auto = QCheckBox("Iniciarla al arrancar el equipo")
        auto.setChecked(wv.autostart_on(vm))
        auto.toggled.connect(lambda on: self.do("autostart", vm, "on" if on else "off"))
        v.addWidget(auto)
        lay.addWidget(box)

        lay.addStretch(1)
        self.scroll.setWidget(page)

    # ---------- acciones ----------
    def do(self, action, vm, *args):
        """La corre wofi-virt --do en segundo plano; al rato, actualiza la lista."""
        subprocess.Popen([sys.executable, sys.argv[0], "--do", action, vm["name"], *args],
                         start_new_session=True, stdin=subprocess.DEVNULL)
        for ms in (2000, 6000):
            QTimer.singleShot(ms, self.reload)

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

    def check_key(self, vm, label):
        label.setText("comprobando…")

        def done(ok):
            try:
                label.text()
            except RuntimeError:  # ya se eligió otra VM y la etiqueta no existe
                return
            if ok is None:
                label.setText("— poné el usuario (y la VM tiene que tener IP)")
            elif ok:
                label.setText("✓ entra sin contraseña")
            else:
                label.setText("✗ pide contraseña: enviá la clave")
        self.bg(lambda: self.wv.key_works(vm), done)

    def confirm(self, question, detail, yes, then):
        box = QMessageBox(QMessageBox.Warning, "Confirmar", question, parent=self)
        box.setInformativeText(detail)
        ok = box.addButton(yes, QMessageBox.DestructiveRole)
        box.addButton("Cancelar", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is ok:
            then()


def run(wv, vms, name=None):
    app = QApplication.instance() or QApplication([sys.argv[0]])
    app.setApplicationName("wofi-virt")
    app.setDesktopFileName("wofi-virt")  # ícono y agrupación en la barra de tareas
    win = Panel(wv, vms, name)
    win.show()
    app.exec()


if __name__ == "__main__":
    sys.exit("Se abre con: wofi-virt --panel [vm]")
