"""Pruebas sin libvirt, wofi, kitty ni virt-manager reales: HOME temporal y comandos falsos.

    python3 -m unittest discover -s tests -v
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
FAKES = ("kitty", "zsh", "ssh", "notify-send", "virt-manager", "wl-copy", "gdbus")

# virsh falso: el estado de las VMs está en $HOME/vms.json y cada llamada queda en el log
FAKE_VIRSH = r'''#!/usr/bin/env python3
import json, os, sys
home = os.environ["HOME"]
with open(f"{home}/calls.log", "a") as f:
    f.write("virsh " + " ".join(sys.argv[1:]) + "\n")
vms = json.load(open(f"{home}/vms.json"))
a = [x for x in sys.argv[1:] if x not in ("-q",)]
if a[:1] == ["-c"]:
    a = a[2:]
cmd, rest = a[0], a[1:]
if cmd == "list":
    want = "running" if "--state-running" in rest else "paused" if "--state-paused" in rest else None
    print("\n".join(n for n, v in vms.items() if want in (None, v["state"])))
elif cmd == "dumpxml":
    v = vms[rest[0]]
    os_el = f'<libosinfo:os id="{v["osid"]}"/>' if v.get("osid") else ""
    print(f'<domain xmlns:libosinfo="http://libosinfo.org/xmlns/libvirt/domain/1.0">'
          f'<name>{rest[0]}</name><title>{v.get("title", "")}</title><metadata>'
          f'<libosinfo:libosinfo>{os_el}</libosinfo:libosinfo></metadata></domain>')
elif cmd == "domifaddr":
    v = vms[rest[0]]
    if v["state"] == "running" and v.get("ip"):
        print(f" vnet0 52:54:00:00:00:01 ipv4 {v['ip']}/24")
elif cmd in ("start", "resume"):
    v = vms[rest[0]]
    if v.get("fail"):
        sys.exit(print("error: " + v["fail"], file=sys.stderr) or 1)
    v["state"] = "running"
elif cmd in ("destroy", "shutdown"):
    vms[rest[0]]["state"] = "off"
elif cmd == "suspend":
    vms[rest[0]]["state"] = "paused"
elif cmd == "snapshot-list":
    print("\n".join(vms[rest[0]].get("snaps", [])))
elif cmd == "snapshot-create-as":
    vms[rest[0]].setdefault("snaps", []).append(rest[1])
elif cmd == "domiflist":
    print(f" vnet0  network  default  virtio  {vms[rest[0]].get('mac', '52:54:00:00:00:99')}")
elif cmd == "net-info":
    print("Bridge:         virbr9")
elif cmd == "domstate":
    if rest[0] not in vms:
        sys.exit(1)
    print({"running": "running", "paused": "paused", "off": "shut off"}[vms[rest[0]]["state"]])
elif cmd == "dominfo":
    print("Autostart:      " + ("enable" if vms[rest[0]].get("autostart") else "disable"))
json.dump(vms, open(f"{home}/vms.json", "w"))
'''

# wofi falso: guarda lo que le mostraron y contesta con la próxima línea de answers
# ip falso: la subred del bridge y la tabla de vecinos (archivo neigh)
FAKE_IP = r'''#!/bin/sh
echo "ip $*" >> "$HOME/calls.log"
case "$*" in
  *"-o addr show dev virbr9"*) echo "9: virbr9    inet 10.99.0.1/30 brd 10.99.0.3 scope global virbr9" ;;
  *"neigh show dev virbr9"*) cat "$HOME/neigh" 2>/dev/null ;;
esac
'''

# journalctl falso: lo que imprimiría el script de cierre de KWin (cuántas otras ventanas
# de virt-manager quedan, del archivo otras; por defecto 1, para no cerrar virt-manager)
FAKE_JOURNALCTL = r'''#!/bin/sh
while [ $# -gt 0 ]; do [ "$1" = "-g" ] && mark=$2; shift; done
echo "$mark otras=$(cat "$HOME/otras" 2>/dev/null || echo 1)"
'''

FAKE_WOFI = r'''#!/bin/sh
echo "wofi $*" >> "$HOME/calls.log"
n=$(cat "$HOME/wofi.n" 2>/dev/null || echo 0); n=$((n + 1)); echo $n > "$HOME/wofi.n"
cat > "$HOME/wofi.in.$n"
sed -n "${n}p" "$HOME/answers"
'''

VMS = {
    "debian13": {"state": "off", "osid": "http://debian.org/debian/13", "title": "Parrot OS",
                 "ip": "192.168.122.10"},
    "win7ee": {"state": "running", "osid": "http://microsoft.com/win/7", "ip": "192.168.122.20"},
    "sonoma": {"state": "paused"},
    "freebsd14": {"state": "off", "osid": "http://freebsd.org/freebsd/14.0"},
}


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.log = self.home / "calls.log"
        self.log.touch()
        (self.home / "answers").touch()
        for name in FAKES:
            self.fake(name, f'#!/bin/sh\nprintf "%s\\n" "{name} $*" >> "$HOME/calls.log"\n')
        self.fake("virsh", FAKE_VIRSH.replace("/usr/bin/env python3", sys.executable))
        self.fake("wofi", FAKE_WOFI)
        self.fake("ip", FAKE_IP)
        self.fake("journalctl", FAKE_JOURNALCTL)
        self.vms(VMS)
        self.env = {"HOME": str(self.home), "LANG": "C.UTF-8", "WOFI_VIRT_BOOT_WAIT": "0",
                    "XDG_RUNTIME_DIR": str(self.home),
                    "WOFI_VIRT_NO_WATCH": "1",
                    "PATH": f"{self.home}/fake:{os.environ['PATH']}"}

    def fake(self, name, body):
        path = self.home / "fake" / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(body)
        path.chmod(0o755)

    def vms(self, data):
        (self.home / "vms.json").write_text(json.dumps(data))

    def state(self, name):
        return json.loads((self.home / "vms.json").read_text())[name]

    def answers(self, *lines):
        (self.home / "answers").write_text("".join(f"{x}\n" for x in lines))

    def shown(self, n):
        return (self.home / f"wofi.in.{n}").read_text()

    def app(self, *args, code=0, **env):
        r = subprocess.run([sys.executable, REPO / "bin/wofi-virt.py", *args],
                           env={**self.env, **env}, capture_output=True, text=True)
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        return r.stdout

    def ssh_on(self, vm):
        """En Windows el SSH viene desactivado: lo activa en el config."""
        conf = self.home / ".config/wofi-virt/config"
        conf.parent.mkdir(parents=True, exist_ok=True)
        with conf.open("a") as f:
            f.write(f"USE_SSH.{vm}=yes\n")

    def calls(self, name):
        return re.findall(rf"^{name} .*", self.log.read_text(), re.M)


class TestList(Base):
    def test_os_and_order(self):
        out = self.app("--list").splitlines()
        self.assertEqual([line.split()[0] for line in out], ["Windows", "macOS", "Linux", "otro"])
        self.assertIn("●  win7ee  —  192.168.122.20", out[0])
        self.assertIn("‖  sonoma", out[1])
        self.assertIn("debian13  —  Parrot OS", out[2])

    def test_menu_shows_images(self):
        self.app()
        menu = self.shown(1)
        self.assertIn("⚙  Panel de control", menu)
        self.assertRegex(menu, r"img:\S*/icons/os-linux\.png:text:   debian13")
        self.assertRegex(menu, r"img:\S*/icons/os-windows\.png:text:●  win7ee")
        self.assertIn("--allow-images", self.calls("wofi")[0])

    def test_emoji(self):
        self.app(WOFI_VIRT_ICONS="emoji")
        self.assertIn("🐧     debian13", self.shown(1))
        self.assertNotIn("img:", self.shown(1))


class TestOpen(Base):
    def test_click_off_vm_starts_and_opens_console(self):
        self.answers("debian13  —  Parrot OS  →  virt-manager")
        self.app()
        self.assertEqual(self.state("debian13")["state"], "running")
        self.assertEqual(self.calls("virt-manager"),
                         ["virt-manager --connect qemu:///system --show-domain-console debian13"])
        # al frente y maximizada: el script de KWin va en modo "max"
        self.assertIn('MODE = "max"', (self.home / "wofi-virt-win-debian13.js").read_text())

    def test_click_paused_vm_resumes(self):
        self.answers("‖  sonoma  →  virt-manager")
        self.app()
        self.assertEqual(self.state("sonoma")["state"], "running")

    def test_running_vm_only_console(self):
        self.answers("●  win7ee  —  192.168.122.20  →  virt-manager")
        self.app()
        self.assertFalse([c for c in self.calls("virsh") if " start " in c])
        self.assertEqual(len(self.calls("virt-manager")), 1)

    def test_start_error_notifies(self):
        data = json.loads(json.dumps(VMS))
        data["debian13"]["fail"] = "Network not found"
        self.vms(data)
        self.app("--console", "debian13", code=1)
        self.assertIn("Network not found", self.calls("notify-send")[-1])
        self.assertFalse(self.calls("virt-manager"))


class TestOpenOptions(Base):
    def conf(self, text):
        path = self.home / ".config/wofi-virt/config"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def test_open_ssh_only_starts_minimized_and_ssh(self):
        self.conf("OPEN.debian13=ssh\nSSH.debian13=root\n")
        self.app("--open", "debian13")
        self.assertEqual(self.state("debian13")["state"], "running")
        self.assertIn('MODE = "min"', (self.home / "wofi-virt-win-debian13.js").read_text())
        self.assertTrue(self.calls("kitty")[0].endswith("root@192.168.122.10"))

    def test_open_front_and_ssh(self):
        self.conf("OPEN.debian13=front,ssh\nSSH.debian13=root\n")
        self.app("--open", "debian13")
        self.assertIn('MODE = "max"', (self.home / "wofi-virt-win-debian13.js").read_text())
        self.assertEqual(len(self.calls("kitty")), 1)

    def test_open_nothing_marked_running_shows_console(self):
        self.conf("OPEN.win7ee=none\n")
        self.app("--open", "win7ee")
        self.assertEqual(len(self.calls("virt-manager")), 1)
        self.assertIn('MODE = "max"', (self.home / "wofi-virt-win-win7ee.js").read_text())

    def test_menu_shows_what_opens(self):
        self.conf("OPEN.win7ee=ssh\nUSE_SSH.win7ee=yes\nOPEN.debian13=ssh\nOPEN.sonoma=front,ssh\n")
        out = self.app("--list")
        self.assertIn("win7ee  —  192.168.122.20  →  SSH\n", out)
        self.assertIn("debian13  —  Parrot OS  →  SSH + virt-manager minimizado", out)
        self.assertIn("sonoma  →  virt-manager + SSH", out)
        self.assertIn("freebsd14  →  virt-manager", out)

    def test_ssh_off_by_default_on_windows(self):
        self.conf("OPEN.win7ee=front,ssh\nOPEN.debian13=ssh\nUSE_SSH.debian13=no\n")
        out = self.app("--list")
        self.assertIn("win7ee  —  192.168.122.20  →  virt-manager\n", out)
        self.assertIn("debian13  —  Parrot OS  →  virt-manager\n", out)
        self.app("--open", "win7ee")
        self.assertFalse(self.calls("kitty"))
        self.app("--ssh", "win7ee", code=1)
        self.assertIn("desactivado", self.calls("notify-send")[-1])
        self.assertFalse(self.calls("kitty"))

    def test_menu_click_uses_options(self):
        self.conf("OPEN.win7ee=ssh\nUSE_SSH.win7ee=yes\n")
        self.answers("●  win7ee  —  192.168.122.20  →  SSH")
        self.app()
        self.assertFalse(self.calls("virt-manager"))  # ya corría: solo el SSH
        self.assertEqual(len(self.calls("kitty")), 1)

    def test_save_option_keeps_other_lines(self):
        path = self.conf("# mis opciones\nURI=qemu:///system\nSSH.debian13=root\n")
        code = ("import importlib.util as u, sys; s = u.spec_from_file_location('wv', sys.argv[1]); "
                "m = u.module_from_spec(s); s.loader.exec_module(m); "
                "m.save_vm_option('OPEN', 'debian13', 'ssh'); "
                "m.save_vm_option('SSH', 'debian13', 'admin'); "
                "m.save_vm_option('OPEN', 'win7ee', 'front'); m.save_vm_option('OPEN', 'win7ee', '')")
        self.run_py(code)
        self.assertEqual(path.read_text(), "# mis opciones\nURI=qemu:///system\n"
                                           "SSH.debian13=admin\nOPEN.debian13=ssh\n")

    def test_save_global_option_keeps_comments(self):
        path = self.conf("# Conexión\nURI=qemu:///system\n# usuario\nSSH_USER=\nSSH.debian13=root\n")
        code = ("import importlib.util as u, sys; s = u.spec_from_file_location('wv', sys.argv[1]); "
                "m = u.module_from_spec(s); s.loader.exec_module(m); "
                "m.save_option('URI', 'qemu:///session'); m.save_option('SSH_USER', 'admin'); "
                "m.save_option('OPEN_IN', 'window'); "
                "assert m.URI == 'qemu:///session' and m.KITTY_TYPE == 'os-window', (m.URI, m.KITTY_TYPE)")
        self.run_py(code)
        self.assertEqual(path.read_text(), "# Conexión\nURI=qemu:///session\n# usuario\n"
                                           "SSH_USER=admin\nSSH.debian13=root\nOPEN_IN=window\n")

    def run_py(self, code):
        r = subprocess.run([sys.executable, "-c", code, str(REPO / "bin/wofi-virt.py")],
                           env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)


class TestActions(Base):
    def test_unknown_action(self):
        self.app("--do", "explotar", "debian13", code=1)

    def test_ssh_starts_and_uses_ip(self):
        self.app("--ssh", "debian13", WOFI_VIRT_SSH_USER="root")
        self.assertEqual(self.state("debian13")["state"], "running")
        # al iniciarla, su consola se abre igual, minimizada por un script de KWin
        self.assertEqual(self.calls("virt-manager"),
                         ["virt-manager --connect qemu:///system --show-domain-console debian13"])
        self.assertTrue([c for c in self.calls("gdbus")
                         if "loadScript" in c and c.endswith("wofi-virt-win-debian13")])
        js = (self.home / "wofi-virt-win-debian13.js").read_text()
        self.assertIn('NAMES = ["debian13", "Parrot OS"]', js)
        self.assertIn('MODE = "min"', js)
        launch = self.calls("kitty")[0]
        self.assertIn("--tab-title ssh debian13", launch)
        self.assertTrue(launch.endswith("ssh -o StrictHostKeyChecking=accept-new root@192.168.122.10"))

    def test_ssh_per_vm_config(self):
        conf = self.home / ".config/wofi-virt/config"
        conf.parent.mkdir(parents=True)
        conf.write_text("SSH.win7ee=admin@win7.lan -p 2222\nUSE_SSH.win7ee=yes\n")
        self.app("--ssh", "win7ee")
        self.assertTrue(self.calls("kitty")[0].endswith("ssh -o StrictHostKeyChecking=accept-new "
                                                        "-p 2222 admin@win7.lan"))

    def test_ssh_running_vm_no_console(self):
        self.ssh_on("win7ee")
        self.app("--ssh", "win7ee")
        self.assertFalse(self.calls("virt-manager"))

    def test_destroy(self):
        self.app("--do", "destroy", "win7ee")
        self.assertEqual(self.state("win7ee")["state"], "off")

    def test_start_minimized(self):
        self.app("--do", "start-min", "debian13")
        self.assertEqual(self.state("debian13")["state"], "running")
        self.assertIn('MODE = "min"', (self.home / "wofi-virt-win-debian13.js").read_text())

    def test_snapshots(self):
        self.app("--do", "snapshot-create", "debian13")
        self.app("--do", "snapshot-create", "debian13", "antes-de-actualizar")
        snaps = self.state("debian13")["snaps"]
        self.assertRegex(snaps[0], r"^snap-\d{8}-\d{6}$")
        self.assertEqual(snaps[1], "antes-de-actualizar")
        self.app("--do", "snapshot-revert", "debian13", "antes-de-actualizar")
        self.assertIn("snapshot-revert debian13 antes-de-actualizar", self.log.read_text())

    def test_copy_ip(self):
        self.app("--do", "copy-ip", "win7ee")
        self.assertEqual(self.calls("wl-copy"), ["wl-copy 192.168.122.20"])

    def test_autostart(self):
        self.app("--do", "autostart", "win7ee", "on")
        self.assertIn("autostart win7ee", self.log.read_text())
        self.app("--do", "autostart", "win7ee", "off")
        self.assertIn("autostart --disable win7ee", self.log.read_text())


class TestFixedIp(Base):
    def setUp(self):
        super().setUp()
        data = json.loads(json.dumps(VMS))
        del data["debian13"]["ip"]  # IP fija dentro de la VM: libvirt no la ve
        self.vms(data)
        conf = self.home / ".config/wofi-virt/config"
        conf.parent.mkdir(parents=True)
        conf.write_text("IP.debian13=10.0.0.50\nSSH.debian13=root\n")

    def test_ssh_uses_fixed_ip(self):
        self.app("--ssh", "debian13")
        self.assertTrue(self.calls("kitty")[0].endswith("root@10.0.0.50"))
        self.assertFalse([c for c in self.calls("virsh") if "domifaddr debian13" in c])

    def test_list_shows_fixed_ip_when_running(self):
        self.app("--do", "start-min", "debian13")
        self.assertIn("debian13  —  Parrot OS  —  10.0.0.50", self.app("--list"))


class TestNicIp(Base):
    """IP fija dentro de la VM, sin cargarla en el panel: se encuentra por la MAC de su
    placa de red virtual en los vecinos del bridge."""
    def setUp(self):
        super().setUp()
        data = json.loads(json.dumps(VMS))
        del data["debian13"]["ip"]
        data["debian13"]["mac"] = "52:54:00:05:6c:64"
        self.vms(data)

    def test_ssh_finds_ip_by_mac(self):
        (self.home / "neigh").write_text("10.99.0.2 lladdr 52:54:00:05:6c:64 STALE\n")
        self.app("--ssh", "debian13", WOFI_VIRT_SSH_USER="root")
        self.assertTrue(self.calls("kitty")[0].endswith("root@10.99.0.2"))

    def test_failed_neighbor_is_ignored(self):
        (self.home / "neigh").write_text("10.99.0.2 lladdr 52:54:00:05:6c:64 FAILED\n")
        self.app("--ssh", "debian13", WOFI_VIRT_SSH_USER="root", code=1)
        self.assertIn("placa de red virtual", self.calls("notify-send")[-1])
        # sin vecino, barrió la subred del bridge antes de rendirse
        self.assertTrue([c for c in self.calls("ip") if "-o addr show dev virbr9" in c])
        self.assertFalse(self.calls("kitty"))


class TestCloseOnOff(Base):
    def test_ssh_tab_closes_and_is_marked(self):
        self.ssh_on("win7ee")
        self.app("--ssh", "win7ee", WOFI_VIRT_SSH_USER="root")
        launch = self.calls("kitty")[0]
        self.assertIn("--var wofi_virt_vm=win7ee", launch)
        self.assertIn("rc == 255", launch)  # solo queda abierta si no llegó a conectar
        self.assertNotIn("exec zsh -i", launch)

    def test_watch_closes_when_off(self):
        self.app("--watch", "debian13")  # está apagada: cierra al toque
        self.assertTrue([c for c in self.calls("gdbus") if "loadScript" in c
                         and c.endswith("wofi-virt-close-debian13")])
        self.assertIn("w.closeWindow()", (self.home / "wofi-virt-close-debian13.js").read_text())
        self.assertIn("kitty @ --to unix:/tmp/mykitty close-window --match var:wofi_virt_vm=debian13",
                      self.calls("kitty"))

    def manager_process(self):
        """Un proceso que se hace pasar por el virt-manager falso del PATH."""
        # como el real: python3 /usr/bin/virt-manager …
        fake = self.home / "fake/virt-manager"
        fake.write_text("import time\ntime.sleep(30)\n")
        proc = subprocess.Popen([sys.executable, str(fake), "--connect", "qemu:///system"])
        self.addCleanup(proc.kill)
        return proc

    def test_watch_quits_manager_if_no_other_window(self):
        (self.home / "otras").write_text("0")
        proc = self.manager_process()
        self.app("--watch", "debian13")
        self.assertEqual(proc.wait(timeout=5), -15)  # SIGTERM

    def test_watch_keeps_manager_with_other_windows(self):
        (self.home / "otras").write_text("2")
        proc = self.manager_process()
        self.app("--watch", "debian13")
        time.sleep(0.5)
        self.assertIsNone(proc.poll())

    def test_watch_respects_close_no(self):
        conf = self.home / ".config/wofi-virt/config"
        conf.parent.mkdir(parents=True)
        conf.write_text("CLOSE.debian13=no\n")
        self.app("--watch", "debian13")
        self.assertFalse(self.calls("kitty"))
        self.assertFalse(self.calls("gdbus"))

    def test_console_starts_watcher_that_closes_on_poweroff(self):
        env = {k: v for k, v in self.env.items() if k != "WOFI_VIRT_NO_WATCH"}
        env["WOFI_VIRT_WATCH_EVERY"] = "0.2"
        r = subprocess.run([sys.executable, REPO / "bin/wofi-virt.py", "--console", "win7ee"],
                           env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        lock = self.home / "wofi-virt-watch-win7ee.pid"
        for _ in range(50):
            if lock.exists():
                break
            time.sleep(0.1)
        self.assertTrue(lock.exists(), "no arrancó el vigilante")
        self.assertFalse(self.calls("kitty"))  # todavía corre: no cerró nada
        self.app("--do", "destroy", "win7ee")
        for _ in range(50):
            if self.calls("kitty"):
                break
            time.sleep(0.1)
        self.assertIn("close-window --match var:wofi_virt_vm=win7ee", self.calls("kitty")[-1])
        for _ in range(30):
            if not lock.exists():
                break
            time.sleep(0.1)
        self.assertFalse(lock.exists())


class TestSendKey(Base):
    def setUp(self):
        super().setUp()
        (self.home / ".ssh").mkdir()
        (self.home / ".ssh/id_ed25519.pub").write_text("ssh-ed25519 AAAA prueba\n")

    def test_send_key_linux(self):
        self.app("--do", "send-key", "debian13", WOFI_VIRT_SSH_USER="root")
        launch = self.calls("kitty")[0]
        self.assertIn("--tab-title clave ssh debian13", launch)
        self.assertIn(f"ssh-copy-id -i {self.home}/.ssh/id_ed25519.pub", launch)
        self.assertIn("root@192.168.122.10", launch)
        self.assertNotIn("ssh-keygen", launch)

    def test_send_key_creates_key_if_missing(self):
        (self.home / ".ssh/id_ed25519.pub").unlink()
        self.app("--do", "send-key", "debian13", WOFI_VIRT_SSH_USER="root")
        self.assertIn(f"ssh-keygen -t ed25519 -f {self.home}/.ssh/id_ed25519", self.calls("kitty")[0])

    def test_send_key_needs_user(self):
        self.app("--do", "send-key", "debian13", code=1)
        self.assertIn("usuario", self.calls("notify-send")[-1])
        self.assertFalse(self.calls("kitty"))

    def test_send_key_only_linux(self):
        self.app("--do", "send-key", "win7ee", WOFI_VIRT_SSH_USER="admin", code=1)
        self.assertIn("solo para VMs Linux", self.calls("notify-send")[-1])


try:
    import PySide6.QtWidgets  # noqa: F401
    HAVE_QT = True
except ImportError:
    HAVE_QT = False


@unittest.skipUnless(HAVE_QT, "sin PySide6")
class TestPanelWindow(Base):
    """Arma la ventana fuera de pantalla (offscreen) y recorre todas las VMs."""
    def test_builds_for_every_vm(self):
        code = """
import importlib.util as u, os, sys
s = u.spec_from_file_location('wv', sys.argv[1]); wv = u.module_from_spec(s); s.loader.exec_module(wv)
sys.path.insert(0, os.path.dirname(sys.argv[1]))
import wofi_virt_panel as P
from PySide6.QtWidgets import QApplication
app = QApplication([])
win = P.Panel(wv, wv.load_vms(), 'win7ee')
assert win.current['name'] == 'win7ee', win.current
for i in range(win.list.count()):
    win.list.setCurrentRow(i)
    print(win.current['name'])
assert [win.tabs.tabText(i) for i in range(win.tabs.count())] == ['VM', 'Config', 'Acerca de']
from PySide6.QtWidgets import QGroupBox
def ssh_box():
    return [b for b in win.scroll.widget().findChildren(QGroupBox) if b.title() == 'SSH'][0]
for i in range(win.list.count()):
    win.list.setCurrentRow(i)
    if win.current['name'] in ('win7ee', 'debian13'):
        assert ssh_box().isChecked() == (win.current['name'] == 'debian13'), win.current['name']
    if win.current['name'] == 'win7ee':
        ssh_box().setChecked(True)
        app.processEvents()
        assert wv.ssh_enabled(win.current)
cfg = win.config
assert not cfg.pending()
assert not cfg.widgets['BOOT_WAIT'].isEnabled()  # la pisa WOFI_VIRT_BOOT_WAIT
cfg.set('ICON_SIZE', '40'); cfg.set('OPEN_IN', 'window'); cfg.changed()
assert cfg.pending() == {'ICON_SIZE': '40', 'OPEN_IN': 'window'}, cfg.pending()
cfg.apply()
assert not cfg.pending() and wv.KITTY_TYPE == 'os-window'
about = win.tabs.widget(2)
from PySide6.QtWidgets import QLabel
assert any(l.text() == 'Versión ' + open(os.path.join(os.path.dirname(sys.argv[1]), '..', 'VERSION')).read().strip()
           for l in about.findChildren(QLabel)), 'sin versión'
"""
        r = subprocess.run([sys.executable, "-c", code, str(REPO / "bin/wofi-virt.py")],
                           env={**self.env, "QT_QPA_PLATFORM": "offscreen"},
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(sorted(r.stdout.split()), sorted(VMS))
        conf = (self.home / ".config/wofi-virt/config").read_text()
        self.assertIn("ICON_SIZE=40\n", conf)
        self.assertIn("OPEN_IN=window\n", conf)
        self.assertIn("USE_SSH.win7ee=yes\n", conf)


if __name__ == "__main__":
    unittest.main()
