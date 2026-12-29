#!/usr/bin/env python3
"""Lanzador de máquinas virtuales de libvirt: wofi para elegir, virt-manager para verlas.

  wofi-virt               menú: las VMs con el ícono de su sistema; al elegir una, la
                          inicia si está apagada (o la reanuda) y abre lo que tenga
                          marcado en el panel (virt-manager al frente o minimizado, SSH)
  wofi-virt --panel [vm]  panel de control (ventana Qt): pestañas VM, Config y Acerca de
  wofi-virt --console vm  la inicia si hace falta y la abre en virt-manager
  wofi-virt --ssh vm      SSH en kitty; si está apagada, la inicia y espera el SSH
  wofi-virt --open vm     lo mismo que elegirla en el menú
  wofi-virt --do acción vm [arg]
                          una acción del panel (ver ACTIONS); p. ej. ssh-cmd vm 'uptime',
                          ssh-poweroff vm, ssh-reboot vm, ssh-custom vm 2 (el botón
                          propio número 2 de la config), snapshot-create vm
  wofi-virt --do ssh-batch vm 'comando' [n] [sudo]
                          masivo (VMs Linux), en esta terminal: la prende si está apagada,
                          espera el SSH, corre el comando (o el botón propio n) y, si la
                          prendió, la apaga (sudo: con sudo si no entra como root). En el menú: «Masivo por SSH», pregunta el
                          comando y las VMs, y las corre una detrás de la otra en kitty
  wofi-virt --watch vm    espera a que la VM se apague y cierra su virt-manager y su SSH
                          (lo lanza solo al abrirlas, salvo CLOSE.<vm>=no)
  wofi-virt --list        imprime la lista, sin wofi

Opciones en ~/.config/wofi-virt/config (ver config.example).
"""
import fcntl
import ipaddress
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

REPO_URL = "https://github.com/afimpel/virt-manager-wofi"
HOME = Path.home()


def read_version():
    """La versión está en el archivo VERSION de la raíz del repo (el CI verifica que
    coincida con el tag wv-AAAAMM-vX.Y.Z)."""
    try:
        return (Path(__file__).resolve().parent.parent / "VERSION").read_text().strip()
    except OSError:
        return "desconocida"


VERSION = read_version()
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config") / "wofi-virt/config"
DEFAULTS = {"URI": "qemu:///system", "ICONS": "img", "ICON_SIZE": "28",
            "KITTY_SOCKET": "unix:/tmp/mykitty", "OPEN_IN": "tab", "SSH_USER": "",
            "SSH_OPTS": "-o StrictHostKeyChecking=accept-new", "SSH_KEY": "",
            "BOOT_WAIT": "90", "LOG_DAYS": "1", "SCREEN": "big"}
PER_VM = ("SSH", "OPEN", "IP", "CLOSE", "USE_SSH", "SHELL", "WAIT")  # líneas SSH.<vm>=…, OPEN.<vm>=…, etc. del config
# BUTTON.<n>=[sudo][,close]|comando: los botones propios de la fila «Por SSH» (VMs Linux)
LISTS = ("BUTTON",)


def read_config():
    """Valores por defecto < archivo (CLAVE=valor) < variables WOFI_VIRT_CLAVE.
    Las líneas SSH.<vm>=…, OPEN.<vm>=…, IP.<vm>=… y CLOSE.<vm>=… van aparte: las opciones
    de cada VM."""
    conf, per_vm = dict(DEFAULTS), {k: {} for k in PER_VM + LISTS}
    try:
        lines = CONFIG.read_text().splitlines()
    except OSError:
        lines = []
    for line in lines:
        key, sep, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if not sep or key.startswith("#"):
            continue
        prefix, dot, vm = key.partition(".")
        if dot and prefix in per_vm:
            per_vm[prefix][vm] = value
        elif key in conf:
            conf[key] = value
    return {k: os.environ.get(f"WOFI_VIRT_{k}", v) for k, v in conf.items()}, per_vm


def write_option(key, value, keep_empty=False):
    """Escribe CLAVE=valor en el config, en su línea si ya estaba (los comentarios y el
    resto quedan igual). Valor vacío: la saca, salvo keep_empty (CLAVE= vacía)."""
    try:
        lines = CONFIG.read_text().splitlines()
    except OSError:
        lines = []
    keep = value or keep_empty
    out, done = [], False
    for line in lines:
        if line.partition("=")[0].strip() == key:
            if keep and not done:
                out.append(f"{key}={value}")
            done = True
        else:
            out.append(line)
    if keep and not done:
        out.append(f"{key}={value}")
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    CONFIG.write_text("".join(f"{line}\n" for line in out))


def save_vm_option(prefix, vm, value):
    """Escribe PREFIX.<vm>=valor en el config (vacío: la saca), sin tocar lo demás."""
    write_option(f"{prefix}.{vm}", value)
    VM_OPTS[prefix][vm] = value
    if not value:
        VM_OPTS[prefix].pop(vm, None)


BUTTON_FLAGS = ("sudo", "close")


def custom_buttons():
    """Los botones propios, en orden: [(comando, sudo, cerrar)]. BUTTON.<n>=sudo,close|comando
    (las marcas que tenga, o ninguna: BUTTON.<n>=|comando); sin marcas válidas antes del
    primer «|», todo es el comando."""
    out = []
    def order(item):
        return (0, int(item[0]), "") if item[0].isdigit() else (1, 0, item[0])
    for _, value in sorted(VM_OPTS["BUTTON"].items(), key=order):
        head, sep, command = value.partition("|")
        flags = {f.strip() for f in head.split(",") if f.strip()}
        if not sep or not flags <= set(BUTTON_FLAGS):
            flags, command = set(), value
        if command.strip():
            out.append((command.strip(), "sudo" in flags, "close" in flags))
    return out


def save_custom_buttons(buttons):
    """Reescribe todos los BUTTON.<n> con la lista [(comando, sudo, cerrar)] (los vacíos
    no van)."""
    for n in list(VM_OPTS["BUTTON"]):
        write_option(f"BUTTON.{n}", "")
    VM_OPTS["BUTTON"].clear()
    for i, (command, *marks) in enumerate((c.strip(), *m) for c, *m in buttons if c.strip()):
        flags = ",".join(f for f, on in zip(BUTTON_FLAGS, marks) if on)
        value = f"{flags}|{command}"
        write_option(f"BUTTON.{i + 1}", value)
        VM_OPTS["BUTTON"][str(i + 1)] = value


def save_option(key, value):
    """Una opción global (DEFAULTS). Queda escrita aunque esté vacía: vacía también es un
    valor (SSH_USER=, SSH_KEY=). Se aplica en este proceso con apply_config()."""
    write_option(key, value, keep_empty=True)
    CONF[key] = os.environ.get(f"WOFI_VIRT_{key}", value)
    apply_config()


def apply_config():
    """Recalcula lo que sale de CONF (al arrancar y cuando el panel guarda la config)."""
    global URI, KITTY_SOCKET, KITTY_TYPE, BOOT_WAIT
    URI = CONF["URI"]
    KITTY_SOCKET = CONF["KITTY_SOCKET"]
    KITTY_TYPE = "os-window" if CONF["OPEN_IN"] == "window" else "tab"
    try:
        BOOT_WAIT = float(CONF["BOOT_WAIT"])
    except ValueError:
        BOOT_WAIT = 90


CONF, VM_OPTS = read_config()
SSH_VM = VM_OPTS["SSH"]
apply_config()
ICONS_DIR = Path(__file__).resolve().parent.parent / "icons"
APP_ICON = ICONS_DIR / "wofi-virt-256.png"
EMOJI = {"linux": "🐧", "windows": "🪟", "macos": "🍎", "other": "💻"}
OS_NAME = {"linux": "Linux", "windows": "Windows", "macos": "macOS", "other": "otro"}
MARK = {"running": "●", "paused": "‖", "off": " "}
LIBOSINFO = "{http://libosinfo.org/xmlns/libvirt/domain/1.0}"
PANEL = "⚙  Panel de control"
MANAGER = "▣  Abrir virt-manager"
MASS = "⇶  Masivo por SSH (VMs Linux): prende, corre y apaga"
ROOT_YES = "🔒  Sí: sudo delante en las que no entran como root"
ROOT_NO = "▶  No: tal cual"


# Logs en la raíz del repo (fuera de git: *.log en .gitignore): ssh.log (cada línea de
# comando que va por SSH y con qué código terminó) y wofi-virt.log (lo general: acciones,
# avisos y errores). Cada vez que se escribe se descarta lo que tenga más de LOG_DAYS días;
# LOG_DAYS=0: sin logs. WOFI_VIRT_LOG_DIR: en otra carpeta (los tests).
LOG_DIR = Path(os.environ.get("WOFI_VIRT_LOG_DIR") or Path(__file__).resolve().parent.parent)
SSH_LOG, MAIN_LOG = LOG_DIR / "ssh.log", LOG_DIR / "wofi-virt.log"
STAMP = "%Y-%m-%d %H:%M:%S"


def log_days():
    try:
        return max(0.0, float(CONF["LOG_DAYS"]))
    except ValueError:
        return 1.0


def write_log(path, text):
    """Agrega «fecha hora  texto» al log y saca las líneas más viejas que LOG_DAYS."""
    days = log_days()
    if not days:
        return
    cutoff = time.strftime(STAMP, time.localtime(time.time() - days * 86400))
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        with open(path, "a+") as f:
            fcntl.flock(f, fcntl.LOCK_EX)  # el masivo escribe desde varios procesos a la vez
            f.seek(0)
            keep = [line for line in f.read().splitlines() if line[:19] >= cutoff]
            keep.append(f"{time.strftime(STAMP)}  {' ⏎ '.join(text.splitlines())}")
            f.seek(0)
            f.truncate()
            f.write("".join(f"{line}\n" for line in keep))
    except OSError:
        pass  # sin log, pero que la acción siga


def log(text):
    write_log(MAIN_LOG, text)


def notify(msg, error=False):
    log(f"{'ERROR ' if error else 'aviso '}{msg}")
    subprocess.run(["notify-send", "Máquinas virtuales", msg, "--app-name=wofi-app",
                    "-t", "10000", f"--icon={'dialog-error' if error else APP_ICON}"],
                   check=False)


def die(msg):
    notify(msg, error=True)
    sys.exit(msg)


def wofi(lines, prompt, images=False):
    """Devuelve el texto elegido (o escrito), sin el escape img: del ícono."""
    cmd = ["wofi", "-i", "--show", "dmenu", "--width", "50%", "--height", "65%",
           "--prompt", prompt, "--cache-file", "/dev/null"]
    if images:
        cmd += ["--allow-images", "-D", f"image_size={CONF['ICON_SIZE']}",
                "-D", "parse_search=true", "-D", "dmenu-parse_action=true"]
    r = subprocess.run(cmd, input="\n".join(lines) + "\n", stdout=subprocess.PIPE, text=True)
    return re.sub(r"^img:[^:]*:text:", "", r.stdout.strip()).strip()


def virsh(*args):
    # LC_ALL=C: los mensajes y estados de virsh vienen traducidos
    return subprocess.run(["virsh", "-q", "-c", URI, *args], capture_output=True, text=True,
                          env={**os.environ, "LC_ALL": "C"})


def virsh_ok(*args, what):
    r = virsh(*args)
    if r.returncode:
        die(f"{what}: {r.stderr.strip().removeprefix('error: ') or 'falló virsh'}")
    return r.stdout


def names(*flags):
    r = virsh("list", "--name", *flags)
    if r.returncode:
        die(f"No me pude conectar a {URI}: {r.stderr.strip()}")
    return [n for n in r.stdout.splitlines() if n.strip()]


def os_kind(xml_text, name):
    """linux, windows, macos u other: por el id de libosinfo y, si no hay, por el nombre."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        root = None
    osid = ""
    if root is not None:
        el = root.find(f".//{LIBOSINFO}os")
        osid = (el.get("id") if el is not None else "") or ""
    text = f"{osid} {name}".lower()
    # applesmc: el dispositivo que agregan OSX-KVM y similares
    if "applesmc" in xml_text or re.search(
            r"apple\.com|macos|\bosx|os-?x|mac-?os|mojave|catalina|big-?sur|monterey|"
            r"ventura|sonoma|sequoia|tahoe|high-?sierra", text):
        return "macos"
    if re.search(r"microsoft\.com|\bwin(dows|\d|xp|7|8|10|11|srv|server)?\b|^win", text) or \
            re.search(r"\bwin", name.lower()):
        return "windows"
    if re.search(r"bsd|solaris|illumos|haiku|reactos|freedos|msdos", text):
        return "other"
    if osid or re.search(r"linux|debian|ubuntu|fedora|arch|alpine|mint|parrot|kali|suse|"
                         r"centos|rocky|alma|rhel|gentoo|void|nixos|manjaro|mx", text):
        return "linux"
    return "other"


def ip_of(name, scan=False):
    """La IP fija de IP.<vm> si la tiene; si no, la que sabe libvirt (leases del DHCP,
    tabla ARP o qemu-guest-agent) y, por último, la de la MAC de su placa de red virtual
    en los vecinos del host. Una IP fija configurada en la VM no está en los leases.
    scan: si no aparece, barre la subred del bridge para que el kernel la resuelva."""
    fixed = VM_OPTS["IP"].get(name)
    if fixed:
        return fixed
    for source in ("lease", "arp", "agent"):
        out = virsh("domifaddr", name, "--source", source).stdout
        # el agente informa también la loopback de la VM (lo 127.0.0.1): conectarse ahí
        # es entrar a esta PC, así que se toma la primera IP que sea de verdad de la VM
        for ip in re.findall(r"ipv4\s+([\d.]+)/", out):
            if vm_ip_ok(ip):
                return ip
    ip = nic_ip(name, scan)
    return ip if ip and vm_ip_ok(ip) else None


def host_ips():
    """Las IPv4 de esta PC (la anfitriona), en todas sus interfaces."""
    out = subprocess.run(["ip", "-4", "-o", "addr", "show"], capture_output=True,
                         text=True).stdout
    return set(re.findall(r"\binet\s+([\d.]+)/", out))


def is_this_pc(host):
    """True si el host es localhost o esta PC (por nombre o por IP)."""
    name = host.strip("[]").lower()
    if name in ("localhost", "localhost.localdomain", "ip6-localhost",
                socket.gethostname().lower(), socket.getfqdn().lower()):
        return True
    try:
        ip = socket.gethostbyname(name)
    except OSError:  # alias de ~/.ssh/config que no resuelve: no se puede saber, se deja
        return False
    return not vm_ip_ok(ip)


def vm_ip_ok(ip):
    """False si la IP no puede ser de la VM: loopback, link-local, inválida o de esta PC."""
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if addr.is_loopback or addr.is_link_local or addr.is_unspecified:
        return False
    return ip not in host_ips()


def vm_nics(name):
    """[(bridge del host, MAC)] de las placas de red virtuales de la VM."""
    nics = []
    for line in virsh("domiflist", name).stdout.splitlines():
        cols = line.split()
        if len(cols) < 5 or not re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", cols[4].lower()):
            continue
        kind, source, mac = cols[1], cols[2], cols[4].lower()
        if kind == "network":
            m = re.search(r"^Bridge:\s+(\S+)", virsh("net-info", source).stdout, re.M)
            if not m:
                continue
            source = m.group(1)
        elif kind != "bridge":
            continue  # direct (macvtap), user…: el host no ve a la VM como vecina
        nics.append((source, mac))
    return nics


def neigh_ip(bridge, mac):
    r = subprocess.run(["ip", "-4", "neigh", "show", "dev", bridge], capture_output=True, text=True)
    for line in r.stdout.splitlines():
        cols = line.split()
        if "lladdr" in cols and cols[cols.index("lladdr") + 1].lower() == mac and \
                not {"FAILED", "INCOMPLETE"} & set(cols):
            return cols[0]
    return None


def sweep(bridge):
    """Un datagrama UDP vacío a cada dirección de la subred del bridge: sin root ni ping,
    alcanza para que el kernel resuelva ARP y la VM aparezca en los vecinos."""
    r = subprocess.run(["ip", "-4", "-o", "addr", "show", "dev", bridge],
                       capture_output=True, text=True)
    m = re.search(r"inet\s+(\S+)", r.stdout)
    if not m:
        return False
    net = ipaddress.ip_interface(m.group(1)).network
    if net.num_addresses > 1024:  # más grande que /22: no se barre
        return False
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setblocking(False)
        for host in net.hosts():
            try:
                s.sendto(b"", (str(host), 9))  # puerto discard
            except OSError:
                pass
    return True


def nic_ip(name, scan=False):
    nics = vm_nics(name)
    for bridge, mac in nics:
        ip = neigh_ip(bridge, mac)
        if ip:
            return ip
    if scan and any([sweep(bridge) for bridge in {b for b, _ in nics}]):
        time.sleep(1.5)  # que lleguen las respuestas de ARP
        for bridge, mac in nics:
            ip = neigh_ip(bridge, mac)
            if ip:
                return ip
    return None


def load_vms():
    running, paused = set(names("--state-running")), set(names("--state-paused"))
    vms = []
    for name in names("--all"):
        xml_text = virsh("dumpxml", name).stdout
        try:
            title = (ET.fromstring(xml_text).findtext("title") or "").strip()
        except ET.ParseError:
            title = ""
        state = "running" if name in running else "paused" if name in paused else "off"
        vms.append({"name": name, "title": title, "state": state,
                    "os": os_kind(xml_text, name),
                    "ip": ip_of(name) if state == "running" else None})
    order = {"running": 0, "paused": 1, "off": 2}
    return sorted(vms, key=lambda v: (order[v["state"]], v["name"].lower()))


def opens(vm):
    """Qué abre elegirla, según lo marcado en el panel (para mostrarlo en el menú)."""
    o = open_options(vm)
    if not o["ssh"]:
        return "virt-manager"
    if o["front"]:
        return "virt-manager + SSH"
    # solo SSH: si la tiene que iniciar o reanudar, la consola se abre igual, minimizada
    return "SSH" if vm["state"] == "running" else "SSH + virt-manager minimizado"


def label(vm):
    parts = [vm["name"], vm["title"], vm["ip"]]
    text = f"{MARK[vm['state']]}  " + "  —  ".join(p for p in parts if p) + f"  →  {opens(vm)}"
    if CONF["ICONS"] == "emoji":
        return f"{EMOJI[vm['os']]}  {text}"
    return text


def entry(vm):
    if CONF["ICONS"] == "img":
        return f"img:{ICONS_DIR / ('os-' + vm['os'] + '.png')}:text:{label(vm)}"
    return label(vm)


def pick(vms, prompt, extra=()):
    """Menú de VMs (con extra arriba). Devuelve la VM, la opción extra elegida o None."""
    by_label = {label(v).strip(): v for v in vms}
    choice = wofi([*extra, *(entry(v) for v in vms)], prompt, images=CONF["ICONS"] == "img")
    if not choice or choice in extra:
        return choice or None
    vm = by_label.get(choice)
    if not vm:
        die(f"No hay una VM que coincida con: {choice}")
    return vm


def find(vms, name):
    for v in vms:
        if v["name"] == name:
            return v
    die(f"No existe la VM {name} en {URI}")


def detached(*cmd):
    subprocess.Popen(cmd, start_new_session=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def manager(*args):
    detached("virt-manager", "--connect", URI, *args)


# Script de KWin para la ventana de la VM (consola y detalles de virt-manager): nunca
# suelta, siempre maximizada en su pantalla (SCREEN), y además al frente (MODE "max") o
# minimizada ("min").
# Si ya estaba abierta: con "max" la trae maximizada; con "min", si está minimizada la deja
# así y si no, solo la maximiza. Se descarga sola al terminar.
WINDOW_JS = """
// virt-manager titula la ventana con el título de la VM si tiene, si no con su nombre
const NAMES = %s, PLUGIN = %s, MODE = %s, SCREEN = %s;
function ownCaption(c) {
  return NAMES.some(function (n) { return String(c).indexOf(n + " ") === 0; });
}
// virt-manager trae la ventana al frente (present) justo después de mostrarla: durante
// este tiempo, si se des-minimiza, se la vuelve a minimizar
const GUARD_MS = 4000;
function isVmWindow(w) {
  return String(w.resourceClass) === "virt-manager" && ownCaption(w.caption);
}
function unload() {
  callDBus("org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting", "unloadScript", PLUGIN);
}
// En qué pantalla (SCREEN del config): "big", la más grande (más píxeles; a igual tamaño,
// la primera); "focus", donde la abra (la que tiene el foco); si no, la salida con ese
// nombre (HDMI-A-1…), o la más grande si no está conectada
function target() {
  if (SCREEN === "focus") return null;
  const named = workspace.screens.filter(function (s) { return s.name === SCREEN; });
  if (named.length) return named[0];
  return workspace.screens.reduce(function (a, s) {
    return s.geometry.width * s.geometry.height > a.geometry.width * a.geometry.height ? s : a;
  });
}
function place(w, isNew) {
  const out = target();
  if (out && w.output !== out) workspace.sendClientToScreen(w, out);
  w.setMaximize(true, true);
  if (MODE === "min") {
    if (isNew) w.minimized = true;
  } else {
    w.minimized = false;
    workspace.activeWindow = w;  // si ya estaba abierta, la trae al frente
  }
}
// Al frente: la ventana recién creada todavía no acepta el foco; se activa una sola vez,
// cuando ya se puede pintar. Nada de devolverle el foco en un bucle: esa pelea con KWin
// dejaba la consola sin teclado (el visor SPICE nunca terminaba de tomarlo).
function activateOnce(w) {
  let fired = false;
  function go() {
    if (fired || !w.readyForPainting) return;
    fired = true;
    workspace.activeWindow = w;
    unload();
  }
  w.readyForPaintingChanged.connect(go);
  go();
}
let done = false;
function grab(w) {
  if (done) return;
  done = true;
  workspace.windowAdded.disconnect(added);
  place(w, true);
  if (MODE !== "min") return activateOnce(w);
  const t0 = Date.now();
  w.minimizedChanged.connect(function () {
    if (Date.now() - t0 > GUARD_MS) return unload();  // la restauró el usuario: no se toca
    if (!w.minimized) w.minimized = true;
  });
}
function added(w) {
  if (String(w.resourceClass) !== "virt-manager") return;
  if (isVmWindow(w)) return grab(w);
  w.captionChanged.connect(function () { if (isVmWindow(w)) grab(w); });
}
const open = workspace.windowList().filter(isVmWindow);
if (open.length) {
  open.forEach(function (w) { place(w, false); });
  unload();
} else {
  workspace.windowAdded.connect(added);
}
"""


def kwin(method, *args):
    return subprocess.run(["gdbus", "call", "--session", "--dest", "org.kde.KWin",
                           "--object-path", "/Scripting", "--method",
                           f"org.kde.kwin.Scripting.{method}", *args],
                          capture_output=True, text=True)


def safe(name):
    return re.sub(r"[^A-Za-z0-9_-]", "_", name)


def runtime_dir():
    return Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")


def captions(name):
    """Con qué empieza el título de su ventana en virt-manager: el título de la VM si
    tiene (<title> del XML), si no el nombre. Se buscan los dos."""
    try:
        title = (ET.fromstring(virsh("dumpxml", name).stdout).findtext("title") or "").strip()
    except ET.ParseError:
        title = ""
    return [name] + ([title] if title and title != name else [])


def kwin_script(plugin, js):
    """Carga y corre un script de KWin. Fuera de KDE Plasma no hace nada."""
    if not shutil.which("gdbus"):
        return
    script = runtime_dir() / f"{plugin}.js"
    try:
        script.write_text(js)
    except OSError:
        return
    kwin("unloadScript", plugin)  # uno viejo, si quedó colgado
    if kwin("loadScript", str(script), plugin).returncode == 0:
        kwin("start")


def place_window(name, minimized=False):
    """En Wayland no se puede maximizar ni minimizar una ventana ajena desde afuera: se le
    pide a KWin. Fuera de KDE Plasma no hace nada y la ventana se abre como venga."""
    plugin = "wofi-virt-win-" + safe(name)
    mode ="min" if minimized else "max"
    kwin_script(plugin, WINDOW_JS % (json.dumps(captions(name)), json.dumps(plugin),
                                     json.dumps(mode), json.dumps(CONF["SCREEN"])))


# Cierra las ventanas de la VM en virt-manager (consola y detalles), cuenta cuántas otras
# de virt-manager quedan (lo imprime al journal con una marca, para que lo lea quien lo
# cargó) y se descarga
CLOSE_JS = """
const NAMES = %s, PLUGIN = %s, MARK = %s;
let others = 0;
workspace.windowList().forEach(function (w) {
  if (String(w.resourceClass) !== "virt-manager") return;
  if (NAMES.some(function (n) { return String(w.caption).indexOf(n + " ") === 0; }))
    w.closeWindow();
  else
    others++;
});
print(MARK + " otras=" + others);
callDBus("org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting", "unloadScript", PLUGIN);
"""


def close_on_off(name):
    return VM_OPTS["CLOSE"].get(name, "yes").lower() not in ("no", "0", "false")


def close_vm_windows(name):
    """Cierra su consola y su pestaña de SSH; si no queda ninguna otra ventana de
    virt-manager (otra consola, la principal, un diálogo), cierra también virt-manager."""
    plugin = "wofi-virt-close-" + safe(name)
    mark = f"wofi-virt-close-{os.getpid()}-{time.time_ns()}"
    kwin_script(plugin, CLOSE_JS % (json.dumps(captions(name)), json.dumps(plugin),
                                    json.dumps(mark)))
    kitty("close-window", "--match", f"var:wofi_virt_vm={name}")
    if kwin_others(mark) == 0:
        quit_manager()


def kwin_others(mark):
    """Cuántas otras ventanas de virt-manager contó el script de cierre (None: no se sabe)."""
    for _ in range(10):
        r = subprocess.run(["journalctl", "--user", "--since", "-1min", "--no-pager", "-o", "cat",
                            "-g", mark], capture_output=True, text=True)
        m = re.search(re.escape(mark) + r" otras=(\d+)", r.stdout)
        if m:
            return int(m.group(1))
        time.sleep(0.3)
    return None


def quit_manager():
    """Termina los virt-manager de tu usuario (el ejecutable del PATH), ya sin ventanas."""
    exe = shutil.which("virt-manager")
    if not exe:
        return
    exe = os.path.realpath(exe)
    for proc in Path("/proc").glob("[0-9]*"):
        try:
            if proc.stat().st_uid != os.getuid():
                continue
            args = proc.joinpath("cmdline").read_bytes().split(b"\0")
            if any(a and os.path.realpath(a.decode(errors="replace")) == exe for a in args[:2]):
                os.kill(int(proc.name), 15)
        except (OSError, ValueError):
            continue


def start_watch(name):
    """Deja corriendo `--watch` para cerrar consola y SSH cuando la VM se apague."""
    if close_on_off(name) and not os.environ.get("WOFI_VIRT_NO_WATCH"):
        detached(sys.executable, str(Path(__file__).resolve()), "--watch", name)


def vm_state(name):
    r = virsh("domstate", name)
    return r.stdout.strip() if r.returncode == 0 else "gone"


def watch(vm):
    """Uno por VM: si ya hay uno vigilándola, no hace nada. Revisa el estado cada 3 s y,
    cuando la VM se apaga (o la borran), cierra su consola y su pestaña de SSH."""
    lock = runtime_dir() / f"wofi-virt-watch-{safe(vm['name'])}.pid"
    try:
        pid = int(lock.read_text())
        if b"--watch" in Path(f"/proc/{pid}/cmdline").read_bytes():
            return
    except (OSError, ValueError):
        pass
    lock.write_text(str(os.getpid()))
    try:
        while vm_state(vm["name"]) not in ("shut off", "crashed", "gone"):
            time.sleep(float(os.environ.get("WOFI_VIRT_WATCH_EVERY", "3")))
        if close_on_off(vm["name"]):
            close_vm_windows(vm["name"])
    finally:
        try:
            if lock.read_text() == str(os.getpid()):
                lock.unlink()
        except OSError:
            pass


def vm_window(name, page="console", minimized=False):
    place_window(name, minimized)
    manager(f"--show-domain-{page}", name)
    start_watch(name)


def power_on(vm, show=False, window=True):
    """Deja la VM corriendo y su ventana abierta: maximizada al frente si show, si no
    minimizada (siempre que la acabe de iniciar o reanudar; sin window, sin ventana).
    True si estaba apagada."""
    started = vm["state"] != "running"
    if vm["state"] == "off":
        virsh_ok("start", vm["name"], what=f"No pude iniciar {vm['name']}")
        notify(f"Iniciando {vm['name']}")
    elif vm["state"] == "paused":
        virsh_ok("resume", vm["name"], what=f"No pude reanudar {vm['name']}")
        notify(f"Reanudada: {vm['name']}")
    booted = vm["state"] == "off"
    vm["state"] = "running"
    if window and (show or started):
        vm_window(vm["name"], minimized=not show)
    return booted


def console(vm):
    power_on(vm, show=True)


SHELLS = ("bash", "sh", "ash")  # consola del SSH en la VM (SHELL.<vm>); vacío: la de la VM


def boot_wait(vm):
    """WAIT.<vm> en segundos; si no está (o no es un número), el global BOOT_WAIT."""
    try:
        return float(VM_OPTS["WAIT"][vm["name"]])
    except (KeyError, ValueError):
        return BOOT_WAIT


def wait_ip(vm):
    ip = ip_of(vm["name"], scan=True)
    if ip:
        return ip
    notify(f"Esperando la IP de {vm['name']}…")
    wait = boot_wait(vm)
    deadline = time.time() + wait
    while time.time() < deadline:
        time.sleep(2)
        ip = ip_of(vm["name"], scan=True)
        if ip:
            return ip
    die(f"{vm['name']} no tiene IP después de {wait:g} s: no está en el DHCP de "
        "libvirt ni su placa de red virtual responde en la red. Si tiene IP fija en otra "
        "red, ponela en el panel.")


def port_open(host, port):
    try:
        socket.create_connection((host, port), timeout=2).close()
        return True
    except OSError:
        return False


def wait_port(vm, host, port, quiet=False):
    """Recién arrancada, la IP llega antes que sshd (y el lease de la vez anterior está
    al instante): espera a que atienda el puerto. Si ya atiende, no demora nada."""
    if port_open(host, port):
        return True
    wait = boot_wait(vm)
    if not quiet:
        notify(f"Esperando el SSH de {vm['name']} (hasta {wait:g} s)…")
    deadline = time.time() + wait
    while time.time() < deadline:
        time.sleep(2)
        if port_open(host, port):
            time.sleep(1)  # que sshd termine de arrancar
            return True
    return False  # se intenta igual: si no conecta, ssh muestra el error


def kitty(*args):
    return subprocess.run(["kitty", "@", "--to", KITTY_SOCKET, *args],
                          capture_output=True, text=True)


# SSH: al terminar la sesión se cierra la pestaña, salga como salga (exit, la VM que se
# reinicia o se apaga). Solo si ssh no llegó a conectar (255 en los primeros segundos)
# queda el error a la vista hasta una tecla.
SSH_WRAP = ('s=$SECONDS; "$@"; rc=$?; '
            'if (( rc == 255 && SECONDS - s < 5 )); then '
            'printf "\\n\\e[31mssh no pudo conectar (código %s)\\e[0m\\n" "$rc"; '
            'read -rsn1 -p "Tecla para cerrar…"; fi')


# Comando por SSH: la salida queda a la vista, con el código, hasta una tecla.
CMD_WRAP = ('"$@"; rc=$?; printf "\\n\\e[2m[código %s]\\e[0m " "$rc"; '
            'read -rsn1 -p "Tecla para cerrar…"')
# Botón propio con «Cerrar TTY»: si sale bien, la pestaña se cierra sola; si falla, queda
# la salida con el código a la vista.
CLOSE_WRAP = ('"$@"; rc=$?; if (( rc != 0 )); then '
              'printf "\\n\\e[31mFalló (código %s)\\e[0m\\n" "$rc"; '
              'read -rsn1 -p "Tecla para cerrar…"; fi')
# poweroff / reboot por SSH: si sale bien (0, o 255 porque la VM cortó la conexión al
# apagarse) se cierra; si no (sudo que no anduvo, por ejemplo), queda el error a la vista.
POWER_WRAP = ('"$@"; rc=$?; if (( rc != 0 && rc != 255 )); then '
              'printf "\\n\\e[31mNo se pudo (código %s)\\e[0m\\n" "$rc"; '
              'read -rsn1 -p "Tecla para cerrar…"; fi')


def in_kitty(title, *cmd, vm=None, close_always=False, wrap=None):
    # bash interactivo para tener el PATH y los alias de .bashrc. Si el comando falla,
    # queda el shell abierto con el error a la vista; si sale bien, se cierra.
    script = wrap or (SSH_WRAP if close_always else '"$@" || exec bash -i')
    script = "clear; " + script  # pantalla limpia antes del ssh
    if cmd[0] == "ssh" and log_days():  # al ssh.log: la línea y, al terminar, el código
        who = f"[{vm or '?'}] {title.removesuffix(f' {vm}') if vm else title}"  # [vm] comando
        write_log(SSH_LOG, f"{who}: {shlex.join(cmd)}")
        done = (f'printf "%s  %s fin: código %s\\n" "$(date \'+{STAMP}\')" '
                f'{shlex.quote(who)} "$rc" >> {shlex.quote(str(SSH_LOG))}; ')
        script = script.replace("rc=$?; ", "rc=$?; " + done, 1)
    cmd = ["bash", "-ic", script, "bash", *cmd]
    mark = ["--var", f"wofi_virt_vm={vm}"] if vm else []  # para cerrarla al apagarse
    if kitty("launch", f"--type={KITTY_TYPE}", "--tab-title", title, *mark, *cmd).returncode:
        detached("kitty", "--start-as=maximized", "--listen-on", KITTY_SOCKET, *cmd)


def ssh_target(vm):
    """(destino, opciones extra, host para esperar el puerto) según SSH.<vm> o SSH_USER."""
    custom = shlex.split(SSH_VM.get(vm["name"], ""))
    first, extra = (custom[0], custom[1:]) if custom else (CONF["SSH_USER"], [])
    user, at, host = first.rpartition("@") if "@" in first else (first, "", "")
    if host:  # host propio (alias de ~/.ssh/config, DNS…): no hace falta la IP
        if is_this_pc(host):
            die(f"El SSH de {vm['name']} apunta a esta PC ({host}): no me conecto. "
                "Revisá el usuario SSH en el panel.")
        return first, extra, None
    ip = wait_ip(vm)
    if not vm_ip_ok(ip):  # p. ej. una IP fija mal puesta: no entrar a la PC anfitriona
        die(f"La IP de {vm['name']} ({ip}) es de esta PC o no es de una VM: no me conecto. "
            "Revisá la IP fija en el panel.")
    return (f"{user}@{ip}" if user else ip), extra, ip


def ssh_ready(vm, window=True):
    """Deja la VM corriendo con sshd atendiendo. Devuelve (destino, opciones de ssh)."""
    power_on(vm, window=window)
    dest, extra, ip = ssh_target(vm)
    # siempre, no solo si la arrancó recién este SSH: «virt-manager + SSH» la inicia antes,
    # o la iniciaste un momento antes desde el panel
    if ip and boot_wait(vm) > 0:
        port = extra[extra.index("-p") + 1] if "-p" in extra[:-1] else "22"
        wait_port(vm, ip, int(port))
    return dest, [*shlex.split(CONF["SSH_OPTS"]), *extra]


def need_ssh(vm):
    if not ssh_enabled(vm):
        die(f"El SSH está desactivado en {vm['name']}: activalo en el panel (pestaña VM)")


def ssh(vm):
    need_ssh(vm)
    dest, opts = ssh_ready(vm)
    shell = VM_OPTS["SHELL"].get(vm["name"], "")
    # con una consola elegida: -t para tener terminal y esa consola como login shell
    remote = ["-t", dest, f"exec {shell} -l"] if shell in SHELLS else [dest]
    in_kitty(f"ssh {vm['name']}", "ssh", *opts, *remote, vm=vm["name"], close_always=True)
    start_watch(vm["name"])


def ssh_command(vm, command, title, wrap=CMD_WRAP):
    """Un comando en la VM por SSH, en una pestaña de kitty (-t: para sudo y lo que pida
    terminal). Solo con la clave (BatchMode): nunca queda pidiendo la contraseña del SSH."""
    need_ssh(vm)
    if vm["state"] != "running":
        die(f"{vm['name']} no está corriendo")
    if not command.strip():
        die("El comando está vacío")
    dest, opts = ssh_ready(vm)
    in_kitty(f"{title} {vm['name']}", "ssh", *opts, "-o", "BatchMode=yes", "-t", dest, command,
             vm=vm["name"], wrap=wrap)


KEY_OS = ("linux", "macos")  # donde anda ssh-copy-id (macOS: Ingreso remoto activado)
# macOS no tiene poweroff: shutdown -h / -r
POWER_CMD = {"macos": {"poweroff": "shutdown -h now", "reboot": "shutdown -r now"}}


def power_command(vm, what):
    """El comando para apagar / reiniciar desde adentro, según el sistema; sudo si no es root."""
    return with_sudo(vm, POWER_CMD.get(vm["os"], {}).get(what, what))


def with_sudo(vm, command):
    return command if ssh_user(vm) == "root" else f"sudo {command}"


def custom_command(vm, n):
    """El botón propio número n (desde 1): (comando, con sudo delante si lo tiene marcado;
    si cierra la pestaña al terminar)."""
    buttons = custom_buttons()
    try:
        command, sudo, close = buttons[int(n) - 1]
    except (ValueError, IndexError):
        die(f"No hay un botón propio número {n} (hay {len(buttons)})")
    return (with_sudo(vm, command) if sudo else command), close


def ssh_custom(vm, n="", *_):
    if vm["os"] != "linux":
        die(f"Los botones propios son para VMs Linux ({vm['name']} es {OS_NAME[vm['os']]})")
    command, close = custom_command(vm, n)
    ssh_command(vm, command, "comando", wrap=CLOSE_WRAP if close else CMD_WRAP)


def ssh_batch(vm, command="", n="", root="", *_):
    """Masivo, para una VM y en esta terminal: la prende si está apagada (sin abrir su
    ventana), espera el SSH, corre el comando (o el botón propio n, con su sudo) y, si la
    prendió, la apaga (virsh shutdown). Con root=sudo, el comando lleva sudo delante si el
    usuario del SSH no es root. Sale con el código del comando."""
    if vm["os"] != "linux":
        die(f"El masivo es para VMs Linux ({vm['name']} es {OS_NAME[vm['os']]})")
    need_ssh(vm)
    if n:
        command = custom_command(vm, n)[0]
    if not command.strip():
        die("El comando está vacío")
    if root == "sudo" and not command.startswith("sudo "):
        command = with_sudo(vm, command)
    off = vm["state"] == "off"
    if off:
        print(f"Prendiendo {vm['name']} y esperando el SSH…", flush=True)
    dest, opts = ssh_ready(vm, window=False)
    cmd = ["ssh", *opts, "-o", "BatchMode=yes", "-t", dest, command]
    who = f"[{vm['name']}] masivo"
    write_log(SSH_LOG, f"{who}: {shlex.join(cmd)}")
    rc = subprocess.run(cmd).returncode
    write_log(SSH_LOG, f"{who} fin: código {rc}")
    if off:  # la prendió el masivo: la apaga, salga bien o mal
        print(f"Apagando {vm['name']}…", flush=True)
        virsh_ok("shutdown", vm["name"], what=f"No pude apagar {vm['name']}")
    sys.exit(rc)


# Los últimos comandos escritos en el masivo, con si necesitan root: «sudo|comando» o
# «|comando», uno por línea, el más reciente primero.
MASS_HISTORY = Path(os.environ.get("XDG_STATE_HOME") or HOME / ".local/state") / \
    "wofi-virt/masivo"
MASS_KEEP = 10


def mass_history():
    """[(comando, necesita root)] del historial del masivo."""
    try:
        lines = MASS_HISTORY.read_text().splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        flag, sep, command = line.partition("|")
        if sep and command.strip():
            out.append((command, flag == "sudo"))
    return out[:MASS_KEEP]


def remember_mass(command, root):
    """Lo pone primero en el historial (sin repetirlo) y deja los últimos MASS_KEEP."""
    items = [(command, root)] + [h for h in mass_history() if h[0] != command]
    try:
        MASS_HISTORY.parent.mkdir(parents=True, exist_ok=True)
        MASS_HISTORY.write_text("".join(f"{'sudo' if r else ''}|{c}\n"
                                        for c, r in items[:MASS_KEEP]))
    except OSError:
        pass  # sin historial, pero que el masivo siga


def mass(vms):
    """Menú «Masivo»: qué comando (un botón propio o lo que escribas) y en qué VMs Linux
    con SSH (todas o una). Corren una detrás de la otra en una sola pestaña de kitty: si
    todas salen bien se cierra sola; si alguna falla, queda el resumen hasta una tecla."""
    linux = [v for v in vms if v["os"] == "linux" and ssh_enabled(v)]
    if not linux:
        die("No hay VMs Linux con el SSH activado")
    buttons = {f"{'🔒' if sudo else '▶'}  {cmd}": str(i + 1)
               for i, (cmd, sudo, _) in enumerate(custom_buttons())}
    recent = {f"🕘 {'🔒' if r else '▶'}  {c}": (c, r) for c, r in mass_history()
              if f"{'🔒' if r else '▶'}  {c}" not in buttons}
    command = wofi([*buttons, *recent], "comando por SSH > ")
    if not command:
        return
    root = ""
    if command in recent:  # del historial: ya se sabe si necesita root
        command, needs = recent[command]
        root = "sudo" if needs else ""
    elif command not in buttons:  # los botones propios ya dicen si llevan sudo
        answer = wofi([ROOT_YES, ROOT_NO], "¿necesita root? > ")
        if answer not in (ROOT_YES, ROOT_NO):
            return
        root = "sudo" if answer == ROOT_YES else ""
    every = f"⇶  Todas ({len(linux)}): " + ", ".join(v["name"] for v in linux)
    by_label = {f"{MARK[v['state']]}  {v['name']}" +
                ("  (apagada: la prende y la apaga)" if v["state"] == "off" else ""): v
                for v in linux}
    choice = wofi([every, *by_label], f"{command} en > ")
    if not choice:
        return
    targets = linux if choice == every else [by_label[choice]] if choice in by_label else None
    if not targets:
        die(f"No hay una VM que coincida con: {choice}")
    args = ["", buttons[command]] if command in buttons else [command, "", root] if root \
        else [command]
    if command not in buttons:
        remember_mass(command, bool(root))
    log(f"menú: masivo {command!r} en " + ", ".join(v["name"] for v in targets))
    me = shlex.join([sys.executable, str(Path(__file__).resolve()), "--do", "ssh-batch"])
    script = ('fail=(); for vm in "$@"; do '
              'printf "\\n\\e[1;36m━━ %s ━━\\e[0m\\n" "$vm"; '
              f'{me} "$vm" {shlex.join(args)} || fail+=("$vm"); done; '
              'if (( ${#fail[@]} )); then '
              'printf "\\n\\e[31mFallaron: %s\\e[0m\\n" "${fail[*]}"; '
              'read -rsn1 -p "Tecla para cerrar…"; fi')
    in_kitty("masivo", "bash", "-c", script, "masivo", *(v["name"] for v in targets),
             wrap='"$@"')


def ssh_power(what):
    """poweroff / reboot desde adentro (por la TTY del SSH)."""
    def run(vm, *_):
        ssh_command(vm, power_command(vm, what), what, wrap=POWER_WRAP)
    return run


def ssh_user(vm):
    """El usuario con el que entra el SSH (para saber si hace falta sudo). Sin usuario
    configurado, ssh usa el de ~/.ssh/config o el tuyo: se toma el tuyo."""
    custom = shlex.split(SSH_VM.get(vm["name"], ""))
    first = custom[0] if custom else CONF["SSH_USER"]
    user = first.rpartition("@")[0] if "@" in first else first
    return user or os.environ.get("USER", "")


def ssh_key():
    """La clave pública a enviar: SSH_KEY, o la primera que exista de las comunes."""
    if CONF["SSH_KEY"]:
        return Path(os.path.expanduser(CONF["SSH_KEY"]))
    for name in ("id_ed25519.pub", "id_ecdsa.pub", "id_rsa.pub"):
        if (HOME / ".ssh" / name).exists():
            return HOME / ".ssh" / name
    return HOME / ".ssh/id_ed25519.pub"  # no existe: send_key la crea


COPY_RETRY = int(os.environ.get("WOFI_VIRT_COPY_RETRY", "20"))
RETRY_MSG = (f"No se pudo; reintento en {COPY_RETRY} s (el sshd corta un rato las conexiones "
             "después de varios logins fallidos)…")


def send_key(vm):
    """ssh-copy-id en kitty: pide la contraseña una vez y después el SSH entra directo.
    Si no tenés clave, primero la crea (ssh-keygen te pregunta la frase)."""
    if vm["os"] not in KEY_OS:
        die(f"Enviar la clave SSH es solo para VMs Linux y macOS ({vm['name']} es "
            f"{OS_NAME[vm['os']]})")
    need_ssh(vm)
    dest, opts = ssh_ready(vm)
    if "@" not in dest:
        die(f"Poné el usuario de SSH de {vm['name']} en el panel antes de enviar la clave")
    key = ssh_key()
    steps = []
    if not key.exists():
        steps.append(shlex.join(["ssh-keygen", "-t", "ed25519", "-f", str(key.with_suffix(""))]))
    # Dos intentos: OpenSSH ≥ 9.8 (PerSourcePenalties) corta un rato las conexiones de una IP
    # después de varios logins fallidos (la prueba de ssh-copy-id, los chequeos del panel), y
    # la que pide la contraseña llega con «Connection reset». Pasados unos segundos, entra.
    copy = shlex.join(["ssh-copy-id", "-i", str(key), *opts, dest])
    steps.append(f"ok=0; for i in 1 2; do if {copy}; then ok=1; break; fi; "
                 f"[ $i = 1 ] && {{ echo; echo {shlex.quote(RETRY_MSG)}; sleep {COPY_RETRY}; }}; "
                 "done; [ $ok = 1 ]")
    steps.append(shlex.join(["notify-send", "Máquinas virtuales", "--app-name=wofi-app",
                             f"--icon={APP_ICON}",
                             f"Clave SSH instalada en {vm['name']}: ya entra sin contraseña"]))
    in_kitty(f"clave ssh {vm['name']}", "bash", "-c", " && ".join(steps))


def key_works(vm):
    """¿El SSH entra sin contraseña? True / False; "down" si el SSH no atiende (después de
    la espera de la VM o la global, o se cortó: sshd arrancando, penalidades de OpenSSH);
    None si no se puede saber (apagada, sin usuario, sin IP o apunta a esta PC).
    Primero espera el puerto: recién arrancada, probar antes daría un falso «pide
    contraseña»."""
    if vm["state"] != "running":
        return None
    custom = shlex.split(SSH_VM.get(vm["name"], ""))
    first, extra = (custom[0], custom[1:]) if custom else (CONF["SSH_USER"], [])
    if "@" in first and first.rpartition("@")[2]:
        dest, host = first, first.rpartition("@")[2]
        if is_this_pc(host):
            return None
    else:
        ip = vm.get("ip") or ip_of(vm["name"], scan=True)
        if not ip or not first or not vm_ip_ok(ip):
            return None
        dest, host = f"{first}@{ip}", ip
    port = extra[extra.index("-p") + 1] if "-p" in extra[:-1] else "22"
    if not wait_port(vm, host, int(port), quiet=True):
        return "down"
    r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=4",
                        *shlex.split(CONF["SSH_OPTS"]), *extra, dest, "true"],
                       capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if r.returncode == 0:
        return True
    # solo «Permission denied» es que la clave no entra; lo demás es que no se pudo probar
    return False if "Permission denied" in r.stderr else "down"


def copy_ip(vm):
    ip = wait_ip(vm)
    if shutil.which("wl-copy"):
        subprocess.run(["wl-copy", ip], check=False)
        notify(f"IP de {vm['name']} copiada: {ip}")
    else:
        notify(f"IP de {vm['name']}: {ip}")


def ssh_enabled(vm):
    """USE_SSH.<vm>; si no está, activado salvo en Windows."""
    value = VM_OPTS["USE_SSH"].get(vm["name"])
    if value is None:
        return vm.get("os") != "windows"
    return value.lower() not in ("no", "0", "false")


def open_options(vm):
    """Qué abre un clic en el menú, según OPEN.<vm> (por defecto, la consola al frente).
    Con el SSH desactivado en esa VM, nunca lo abre."""
    opts = set(VM_OPTS["OPEN"].get(vm["name"], "front").replace(" ", "").split(","))
    return {"front": "front" in opts, "ssh": "ssh" in opts and ssh_enabled(vm)}


def open_vm(vm):
    """Elegirla en el menú: la inicia si hace falta y abre lo marcado en el panel. La
    ventana se abre siempre que arranca (minimizada si no está marcada al frente)."""
    o = open_options(vm)
    if o["front"] or not o["ssh"]:
        # sin nada marcado, igual algo tiene que abrir: la consola al frente
        power_on(vm, show=o["front"] or vm["state"] == "running" and not o["ssh"])
    if o["ssh"]:
        ssh(vm)


def autostart_on(vm):
    return bool(re.search(r"^Autostart:\s+enable", virsh("dominfo", vm["name"]).stdout, re.M))


def snapshots(vm):
    return [s for s in virsh("snapshot-list", vm["name"], "--name").stdout.splitlines() if s.strip()]


def simple(cmd, done, what):
    def run(vm, *_):
        virsh_ok(cmd, vm["name"], what=f"No pude {what} {vm['name']}")
        notify(f"{done}: {vm['name']}")
    return run


def snapshot_create(vm, name=""):
    name = name or time.strftime("snap-%Y%m%d-%H%M%S")
    notify(f"Creando el snapshot {name} de {vm['name']}…")
    virsh_ok("snapshot-create-as", vm["name"], name, what=f"No pude crear el snapshot {name}")
    notify(f"Snapshot creado: {vm['name']} → {name}")


def snapshot_revert(vm, snap):
    virsh_ok("snapshot-revert", vm["name"], snap, what=f"No pude volver a {snap}")
    notify(f"{vm['name']} volvió al snapshot {snap}")


def snapshot_delete(vm, snap):
    virsh_ok("snapshot-delete", vm["name"], snap, what=f"No pude borrar {snap}")
    notify(f"Snapshot borrado: {vm['name']} → {snap}")


def autostart(vm, on):
    virsh_ok("autostart", *([] if on == "on" else ["--disable"]), vm["name"],
             what=f"No pude cambiar el inicio automático de {vm['name']}")
    notify(f"{vm['name']} {'va a arrancar' if on == 'on' else 'ya no arranca'} con el equipo")


# Lo que el panel GTK ejecuta con --do (las confirmaciones las pide el panel)
ACTIONS = {
    "open": lambda vm, *_: open_vm(vm),
    "console": lambda vm, *_: console(vm),
    "start-min": lambda vm, *_: power_on(vm),
    "ssh": lambda vm, *_: ssh(vm),
    "send-key": lambda vm, *_: send_key(vm),
    "ssh-cmd": lambda vm, command="", *_: ssh_command(vm, command, "comando"),
    "ssh-poweroff": ssh_power("poweroff"),
    "ssh-reboot": ssh_power("reboot"),
    "ssh-custom": ssh_custom,
    "ssh-batch": ssh_batch,
    "copy-ip": lambda vm, *_: copy_ip(vm),
    "shutdown": simple("shutdown", "Apagándose", "apagar"),
    "reboot": simple("reboot", "Reiniciándose", "reiniciar"),
    "suspend": simple("suspend", "Pausada", "pausar"),
    "resume": lambda vm, *_: power_on(vm),
    "destroy": simple("destroy", "Apagada a la fuerza", "apagar"),
    "details": lambda vm, *_: vm_window(vm["name"], "editor"),
    "snapshot-create": snapshot_create,
    "snapshot-revert": snapshot_revert,
    "snapshot-delete": snapshot_delete,
    "autostart": autostart,
}


def panel(vms, name=None):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        import wofi_virt_panel
    except (ImportError, ValueError) as e:
        die(f"El panel necesita PySide6 (python3-pyside6.qtwidgets): {e}")
    wofi_virt_panel.run(sys.modules[__name__], vms, name)


def main():
    args = sys.argv[1:]
    arg = args[0] if args else ""
    need = {"--console": 2, "--ssh": 2, "--open": 2, "--do": 3, "--watch": 2}
    if arg not in ("", "--panel", "--list", *need) or len(args) < need.get(arg, 0) or \
            (arg == "--do" and args[1] not in ACTIONS):
        sys.exit(__doc__)
    if arg == "--watch":
        return watch({"name": args[1]})  # sin cargar todas: corre en segundo plano
    vms = load_vms()
    if arg == "--list":
        return print("\n".join(f"{OS_NAME[v['os']]:8} {label(v)}" for v in vms))
    if args and arg != "--panel":
        log("wofi-virt " + shlex.join(args))
    if arg in ("--console", "--ssh", "--open"):
        return {"--console": console, "--ssh": ssh, "--open": open_vm}[arg](find(vms, args[1]))
    if arg == "--do":
        return ACTIONS[args[1]](find(vms, args[2]), *args[3:])
    if arg == "--panel":
        return panel(vms, args[1] if len(args) > 1 else None)

    choice = pick(vms, "vm > ", (PANEL, MANAGER, MASS))
    if choice == PANEL:
        return panel(vms)
    if choice == MASS:
        return mass(vms)
    if choice == MANAGER:
        return manager()
    if choice:
        log(f"menú: abrir {choice['name']}")
        open_vm(choice)


if __name__ == "__main__":
    main()
