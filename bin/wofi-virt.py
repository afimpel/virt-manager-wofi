#!/usr/bin/env python3
"""Lanzador de máquinas virtuales de libvirt: wofi para elegir, virt-manager para verlas.

  wofi-virt               menú: las VMs con el ícono de su sistema; al elegir una, la
                          inicia si está apagada (o la reanuda) y abre su consola
  wofi-virt --panel [vm]  panel de control: SSH, apagar, reiniciar, snapshots…
  wofi-virt --console vm  la inicia si hace falta y abre su consola
  wofi-virt --ssh vm      SSH en kitty; si está apagada, la inicia y espera la IP
  wofi-virt --list        imprime la lista, sin wofi

Opciones en ~/.config/wofi-virt/config (ver config.example).
"""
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

HOME = Path.home()
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config") / "wofi-virt/config"
DEFAULTS = {"URI": "qemu:///system", "ICONS": "img", "ICON_SIZE": "28",
            "KITTY_SOCKET": "unix:/tmp/mykitty", "OPEN_IN": "tab", "SSH_USER": "",
            "SSH_OPTS": "-o StrictHostKeyChecking=accept-new", "BOOT_WAIT": "90"}


def read_config():
    """Valores por defecto < archivo (CLAVE=valor) < variables WOFI_VIRT_CLAVE.
    Las líneas SSH.<vm>=… van aparte: el SSH de cada VM."""
    conf, per_vm = dict(DEFAULTS), {}
    try:
        lines = CONFIG.read_text().splitlines()
    except OSError:
        lines = []
    for line in lines:
        key, sep, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if not sep or key.startswith("#"):
            continue
        if key.startswith("SSH."):
            per_vm[key[4:]] = value
        elif key in conf:
            conf[key] = value
    return {k: os.environ.get(f"WOFI_VIRT_{k}", v) for k, v in conf.items()}, per_vm


CONF, SSH_VM = read_config()
URI = CONF["URI"]
KITTY_SOCKET = CONF["KITTY_SOCKET"]
KITTY_TYPE = "os-window" if CONF["OPEN_IN"] == "window" else "tab"
try:
    BOOT_WAIT = float(CONF["BOOT_WAIT"])
except ValueError:
    BOOT_WAIT = 90
ICONS_DIR = Path(__file__).resolve().parent.parent / "icons"
APP_ICON = ICONS_DIR / "wofi-virt-256.png"
EMOJI = {"linux": "🐧", "windows": "🪟", "macos": "🍎", "other": "💻"}
OS_NAME = {"linux": "Linux", "windows": "Windows", "macos": "macOS", "other": "otro"}
MARK = {"running": "●", "paused": "‖", "off": " "}
LIBOSINFO = "{http://libosinfo.org/xmlns/libvirt/domain/1.0}"
PANEL = "⚙  Panel de control"
MANAGER = "▣  Abrir virt-manager"


def notify(msg, error=False):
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


def ip_of(name):
    for source in ("lease", "arp", "agent"):
        m = re.search(r"ipv4\s+([\d.]+)/", virsh("domifaddr", name, "--source", source).stdout)
        if m:
            return m.group(1)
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


def label(vm):
    parts = [vm["name"], vm["title"], vm["ip"]]
    text = f"{MARK[vm['state']]}  " + "  —  ".join(p for p in parts if p)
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
# suelta, siempre maximizada, y además al frente (MODE "max") o minimizada ("min").
# Si ya estaba abierta: con "max" la trae maximizada; con "min", si está minimizada la deja
# así y si no, solo la maximiza. Se descarga sola al terminar.
WINDOW_JS = """
const NAME = %s, PLUGIN = %s, MODE = %s;
// virt-manager trae la ventana al frente (present) justo después de mostrarla: durante
// este tiempo, si se des-minimiza, se la vuelve a minimizar
const GUARD_MS = 4000;
function isVmWindow(w) {
  return String(w.resourceClass) === "virt-manager" && String(w.caption).indexOf(NAME + " ") === 0;
}
function unload() {
  callDBus("org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting", "unloadScript", PLUGIN);
}
function place(w, isNew) {
  w.setMaximize(true, true);
  if (MODE === "min") {
    if (isNew) w.minimized = true;
  } else {
    w.minimized = false;
    workspace.activeWindow = w;  // si ya estaba abierta, la trae al frente
  }
}
// Al frente: la ventana recién creada todavía no acepta el foco, y justo después de
// mostrarla otra ventana se lo puede quitar (prevención de robo de foco, el menú que se
// cierra). Durante ACTIVE_MS se le devuelve el foco cada vez que lo pierde.
const ACTIVE_MS = 5000;
function keepActive(w) {
  const t0 = Date.now();
  let stop = false;
  function tick() {
    if (stop) return;
    if (Date.now() - t0 > ACTIVE_MS) { stop = true; return unload(); }
    if (workspace.activeWindow !== w) workspace.activeWindow = w;
  }
  ["readyForPaintingChanged", "windowShown", "frameGeometryChanged", "activeChanged"]
    .forEach(function (s) { if (w[s]) w[s].connect(tick); });
  workspace.windowActivated.connect(tick);
  tick();
}
let done = false;
function grab(w) {
  if (done) return;
  done = true;
  workspace.windowAdded.disconnect(added);
  place(w, true);
  if (MODE !== "min") return keepActive(w);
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


def place_window(name, minimized=False):
    """En Wayland no se puede maximizar ni minimizar una ventana ajena desde afuera: se le
    pide a KWin. Fuera de KDE Plasma no hace nada y la ventana se abre como venga."""
    if not shutil.which("gdbus"):
        return
    plugin = "wofi-virt-win-" + re.sub(r"[^A-Za-z0-9_-]", "_", name)
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    script = runtime / f"{plugin}.js"
    mode = "min" if minimized else "max"
    try:
        script.write_text(WINDOW_JS % (json.dumps(name), json.dumps(plugin), json.dumps(mode)))
    except OSError:
        return
    kwin("unloadScript", plugin)  # uno viejo, si quedó colgado
    if kwin("loadScript", str(script), plugin).returncode == 0:
        kwin("start")


def vm_window(name, page="console", minimized=False):
    place_window(name, minimized)
    manager(f"--show-domain-{page}", name)


def power_on(vm, show=False):
    """Deja la VM corriendo y su ventana abierta: maximizada al frente si show, si no
    minimizada (siempre que la acabe de iniciar o reanudar). True si estaba apagada."""
    started = vm["state"] != "running"
    if vm["state"] == "off":
        virsh_ok("start", vm["name"], what=f"No pude iniciar {vm['name']}")
        notify(f"Iniciando {vm['name']}")
    elif vm["state"] == "paused":
        virsh_ok("resume", vm["name"], what=f"No pude reanudar {vm['name']}")
        notify(f"Reanudada: {vm['name']}")
    booted = vm["state"] == "off"
    vm["state"] = "running"
    if show or started:
        vm_window(vm["name"], minimized=not show)
    return booted


def console(vm):
    power_on(vm, show=True)


def wait_ip(vm):
    ip = ip_of(vm["name"])
    if ip:
        return ip
    notify(f"Esperando la IP de {vm['name']}…")
    deadline = time.time() + BOOT_WAIT
    while time.time() < deadline:
        time.sleep(2)
        ip = ip_of(vm["name"])
        if ip:
            return ip
    die(f"{vm['name']} no tiene IP después de {BOOT_WAIT:g} s. ¿Tiene red y DHCP "
        "(o qemu-guest-agent)?")


def wait_port(host, port):
    """Recién arrancada, la IP llega antes que sshd: espera a que atienda el puerto."""
    deadline = time.time() + BOOT_WAIT
    while time.time() < deadline:
        try:
            socket.create_connection((host, port), timeout=2).close()
            return
        except OSError:
            time.sleep(2)


def kitty(*args):
    return subprocess.run(["kitty", "@", "--to", KITTY_SOCKET, *args],
                          capture_output=True, text=True)


def in_kitty(title, *cmd):
    # zsh interactivo para tener el PATH y los alias de .zshrc. Si el comando falla,
    # queda el shell abierto con el error a la vista; si sale bien, se cierra.
    cmd = ["zsh", "-ic", '"$@" || exec zsh -i', "zsh", *cmd]
    if kitty("launch", f"--type={KITTY_TYPE}", "--tab-title", title, *cmd).returncode:
        detached("kitty", "--start-as=maximized", "--listen-on", KITTY_SOCKET, *cmd)


def ssh_target(vm):
    """(destino, opciones extra, host para esperar el puerto) según SSH.<vm> o SSH_USER."""
    custom = shlex.split(SSH_VM.get(vm["name"], ""))
    first, extra = (custom[0], custom[1:]) if custom else (CONF["SSH_USER"], [])
    user, at, host = first.rpartition("@") if "@" in first else (first, "", "")
    if host:  # host propio (alias de ~/.ssh/config, DNS…): no hace falta la IP
        return first, extra, None
    ip = wait_ip(vm)
    return (f"{user}@{ip}" if user else ip), extra, ip


def ssh(vm):
    booted = power_on(vm)
    dest, extra, ip = ssh_target(vm)
    if booted and ip and BOOT_WAIT > 0:
        port = extra[extra.index("-p") + 1] if "-p" in extra[:-1] else "22"
        wait_port(ip, int(port))
    in_kitty(f"ssh {vm['name']}", "ssh", *shlex.split(CONF["SSH_OPTS"]), *extra, dest)


def copy_ip(vm):
    ip = wait_ip(vm)
    if shutil.which("wl-copy"):
        subprocess.run(["wl-copy", ip], check=False)
        notify(f"IP de {vm['name']} copiada: {ip}")
    else:
        notify(f"IP de {vm['name']}: {ip}")


def confirm(question, yes):
    return wofi(["No", yes], f"{question} > ") == yes


def simple(cmd, done, what):
    def run(vm):
        virsh_ok(cmd, vm["name"], what=f"No pude {what} {vm['name']}")
        notify(f"{done}: {vm['name']}")
    return run


def force_off(vm):
    if confirm(f"¿Forzar el apagado de {vm['name']}?", "Sí, forzar (como desenchufarla)"):
        simple("destroy", "Apagada a la fuerza", "apagar")(vm)


def snapshots(vm):
    return [s for s in virsh("snapshot-list", vm["name"], "--name").stdout.splitlines() if s.strip()]


def snapshot_create(vm):
    name = wofi([], "nombre del snapshot (vacío: fecha y hora) > ") or \
        time.strftime("snap-%Y%m%d-%H%M%S")
    notify(f"Creando el snapshot {name} de {vm['name']}…")
    virsh_ok("snapshot-create-as", vm["name"], name, what=f"No pude crear el snapshot {name}")
    notify(f"Snapshot creado: {vm['name']} → {name}")


def snapshot_pick(vm, prompt):
    snaps = snapshots(vm)
    choice = wofi(snaps[::-1], prompt)  # el más nuevo arriba
    return choice if choice in snaps else None


def snapshot_revert(vm):
    snap = snapshot_pick(vm, "volver al snapshot > ")
    if snap and confirm(f"¿Volver {vm['name']} a {snap}?", "Sí, perder lo hecho desde entonces"):
        virsh_ok("snapshot-revert", vm["name"], snap, what=f"No pude volver a {snap}")
        notify(f"{vm['name']} volvió al snapshot {snap}")


def snapshot_delete(vm):
    snap = snapshot_pick(vm, "borrar el snapshot > ")
    if snap and confirm(f"¿Borrar el snapshot {snap}?", f"Sí, borrar {snap}"):
        virsh_ok("snapshot-delete", vm["name"], snap, what=f"No pude borrar {snap}")
        notify(f"Snapshot borrado: {vm['name']} → {snap}")


def autostart_on(vm):
    return bool(re.search(r"^Autostart:\s+enable", virsh("dominfo", vm["name"]).stdout, re.M))


def actions(vm):
    """Las opciones del panel que tienen sentido en el estado de la VM."""
    st = vm["state"]
    acts = []
    if st == "off":
        acts += [("▶  Iniciar y abrir consola", console),
                 ("▷  Iniciar con la consola minimizada", power_on)]
    else:
        acts += [("🖥  Abrir consola", console)]
    acts += [("⌨  SSH" + ("  (la inicia y espera la IP)" if st == "off" else ""), ssh)]
    if st == "running":
        acts += [("⧉  Copiar IP", copy_ip),
                 ("⏻  Apagar", simple("shutdown", "Apagándose", "apagar")),
                 ("↻  Reiniciar", simple("reboot", "Reiniciándose", "reiniciar")),
                 ("‖  Pausar", simple("suspend", "Pausada", "pausar"))]
    if st == "paused":
        acts += [("▶  Reanudar", power_on)]
    if st != "off":
        acts += [("⚡  Forzar apagado", force_off)]
    acts += [("📷  Crear snapshot", snapshot_create)]
    if snapshots(vm):
        acts += [("⟲  Volver a un snapshot…", snapshot_revert),
                 ("✕  Borrar un snapshot…", snapshot_delete)]
    if autostart_on(vm):
        acts += [("★  Inicio automático: sí (desactivar)",
                  lambda v: (virsh_ok("autostart", "--disable", v["name"], what="No pude"),
                             notify(f"{v['name']} ya no arranca con el equipo")))]
    else:
        acts += [("☆  Inicio automático: no (activar)",
                  lambda v: (virsh_ok("autostart", v["name"], what="No pude"),
                             notify(f"{v['name']} va a arrancar con el equipo")))]
    acts += [("✎  Detalles en virt-manager", lambda v: vm_window(v["name"], "editor"))]
    return acts


def panel(vm):
    acts = actions(vm)
    by_label = dict(acts)
    where = f"  ({vm['ip']})" if vm["ip"] else ""
    choice = wofi([a for a, _ in acts], f"{OS_NAME[vm['os']]} · {vm['name']}{where} > ")
    if choice in by_label:
        by_label[choice](vm)
    elif choice:
        die(f"No hay una opción que coincida con: {choice}")


def main():
    args = sys.argv[1:]
    arg = args[0] if args else ""
    if arg not in ("", "--panel", "--console", "--ssh", "--list") or \
            (arg in ("--console", "--ssh") and len(args) < 2):
        sys.exit(__doc__)
    vms = load_vms()
    if arg == "--list":
        return print("\n".join(f"{OS_NAME[v['os']]:8} {label(v)}" for v in vms))
    if arg in ("--console", "--ssh"):
        return (console if arg == "--console" else ssh)(find(vms, args[1]))
    if arg == "--panel":
        vm = find(vms, args[1]) if len(args) > 1 else pick(vms, "panel de control > ")
        return vm and panel(vm)

    choice = pick(vms, "vm > ", (PANEL, MANAGER))
    if choice == PANEL:
        vm = pick(vms, "panel de control > ")
        return vm and panel(vm)
    if choice == MANAGER:
        return manager()
    if choice:
        console(choice)


if __name__ == "__main__":
    main()
