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
FAKES = ("kitty", "ssh", "notify-send", "virt-manager", "wl-copy", "gdbus")

# virsh falso: el estado de las VMs está en $HOME/vms.json y cada llamada queda en el log
FAKE_VIRSH = r'''#!/usr/bin/env python3
import fcntl, json, os, sys
home = os.environ["HOME"]
lock = open(f"{home}/vms.lock", "w")
fcntl.flock(lock, fcntl.LOCK_EX)  # el masivo lo llama desde varios procesos a la vez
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
    if v["state"] == "running" and v.get("lo"):  # el agente informa primero la loopback
        print(" lo 00:00:00:00:00:00 ipv4 127.0.0.1/8")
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
  *"-o addr show") printf '%s\n' "1: lo    inet 127.0.0.1/8 scope host lo" \
      "2: enp7s0    inet 192.168.8.2/21 scope global enp7s0" \
      "9: virbr9    inet 10.99.0.1/30 brd 10.99.0.3 scope global virbr9" ;;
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
                    "WOFI_VIRT_LOG_DIR": str(self.home / "logs"),  # no en el repo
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

    def run_py(self, code):
        r = subprocess.run([sys.executable, "-c", code, str(REPO / "bin/wofi-virt.py")],
                           env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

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

    def test_ssh_shell_per_vm(self):
        self.conf("SSH.debian13=root\nSHELL.debian13=ash\n")
        self.app("--ssh", "debian13")
        self.assertIn("-t root@192.168.122.10 exec ash -l", self.calls("kitty")[0])

    def test_ssh_default_shell(self):
        self.conf("SSH.debian13=root\nSHELL.debian13=\n")
        self.app("--ssh", "debian13")
        launch = self.calls("kitty")[0]
        self.assertTrue(launch.endswith("root@192.168.122.10"), launch)
        self.assertNotIn(" -t ", launch)

    def test_wait_per_vm_or_global(self):
        self.conf("WAIT.debian13=12\nWAIT.sonoma=x\n")  # global: WOFI_VIRT_BOOT_WAIT=0
        code = ("import importlib.util as u, sys; s = u.spec_from_file_location('wv', sys.argv[1]); "
                "m = u.module_from_spec(s); s.loader.exec_module(m); "
                "w = {n: m.boot_wait({'name': n}) for n in ('debian13', 'sonoma', 'fedora')}; "
                "assert w == {'debian13': 12.0, 'sonoma': 0.0, 'fedora': 0.0}, w")
        self.run_py(code)

    WAIT_CODE = """
import importlib.util as u, sys
s = u.spec_from_file_location('wv', sys.argv[1]); m = u.module_from_spec(s); s.loader.exec_module(m)
seq = iter(STATES); waited = []
m.port_open = lambda h, p: next(seq)
m.time.sleep = lambda s: None
m.notify = lambda msg, **k: waited.append(msg)
m.VM_OPTS['WAIT']['debian13'] = '30'
"""

    def test_port_already_open_no_wait(self):
        self.run_py(self.WAIT_CODE.replace("STATES", "[True]") +
                    "assert m.wait_port({'name': 'debian13'}, '192.168.122.10', 22)\n"
                    "assert not waited, waited")

    def test_port_waits_until_open(self):
        self.run_py(self.WAIT_CODE.replace("STATES", "[False, False, False, True]") +
                    "assert m.wait_port({'name': 'debian13'}, '192.168.122.10', 22)\n"
                    "assert len(waited) == 1 and 'Esperando el SSH' in waited[0], waited")

    def test_front_and_ssh_waits_for_port(self):
        """virt-manager + SSH: power_on la arranca antes, y el SSH igual espera el puerto."""
        self.conf("OPEN.debian13=front,ssh\nSSH.debian13=root\n")
        code = ("import importlib.util as u, sys; s = u.spec_from_file_location('wv', sys.argv[1]); "
                "m = u.module_from_spec(s); s.loader.exec_module(m); got = []; "
                "m.VM_OPTS['WAIT']['debian13'] = '30'; "
                "m.wait_port = lambda vm, h, p: got.append((h, p)); "
                "m.in_kitty = lambda *a, **k: None; m.start_watch = lambda n: None; "
                "m.open_vm([v for v in m.load_vms() if v['name'] == 'debian13'][0]); "
                "assert got == [('192.168.122.10', 22)], got")
        self.run_py(code)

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


class TestNotTheHost(Base):
    """El SSH nunca tiene que terminar en la PC anfitriona: ni por la loopback que informa
    el agente de la VM ni por una IP fija que sea de la PC."""
    def test_agent_loopback_only_is_not_an_ip(self):
        data = json.loads(json.dumps(VMS))
        data["win7ee"].update(lo=True, ip=None)
        self.vms(data)
        self.ssh_on("win7ee")
        self.app("--ssh", "win7ee", WOFI_VIRT_SSH_USER="root", code=1)
        self.assertFalse(self.calls("kitty"))
        self.assertNotIn("127.0.0.1", self.app("--list"))

    def test_agent_loopback_first_takes_real_ip(self):
        data = json.loads(json.dumps(VMS))
        data["win7ee"]["lo"] = True
        self.vms(data)
        self.ssh_on("win7ee")
        self.app("--ssh", "win7ee", WOFI_VIRT_SSH_USER="root")
        self.assertTrue(self.calls("kitty")[0].endswith("root@192.168.122.20"))

    def test_fixed_ip_of_the_host_refused(self):
        conf = self.home / ".config/wofi-virt/config"
        conf.parent.mkdir(parents=True, exist_ok=True)
        conf.write_text("IP.win7ee=192.168.8.2\nUSE_SSH.win7ee=yes\n")
        self.app("--ssh", "win7ee", WOFI_VIRT_SSH_USER="root", code=1)
        self.assertIn("es de esta PC", self.calls("notify-send")[-1])
        self.assertFalse(self.calls("kitty"))


class TestNotTheHostCustom(Base):
    def test_custom_localhost_refused(self):
        for target in ("root@localhost", "afimpel@127.0.1.1", "root@192.168.8.2"):
            conf = self.home / ".config/wofi-virt/config"
            conf.parent.mkdir(parents=True, exist_ok=True)
            conf.write_text(f"SSH.win7ee={target}\nUSE_SSH.win7ee=yes\n")
            self.app("--ssh", "win7ee", code=1)
            self.assertIn("apunta a esta PC", self.calls("notify-send")[-1])
        self.assertFalse(self.calls("kitty"))


class TestSshCommands(Base):
    """Comando custom y poweroff / reboot por la TTY del SSH (win7ee corre; debian13 no)."""
    def test_custom_command(self):
        self.ssh_on("win7ee")
        self.app("--do", "ssh-cmd", "win7ee", "df -h /", WOFI_VIRT_SSH_USER="root")
        launch = self.calls("kitty")[0]
        self.assertIn("--tab-title comando win7ee", launch)
        self.assertIn("-o BatchMode=yes -t root@192.168.122.20 df -h /", launch)
        self.assertIn("[código", launch)

    def test_poweroff_root_no_sudo(self):
        self.ssh_on("win7ee")
        self.app("--do", "ssh-poweroff", "win7ee", WOFI_VIRT_SSH_USER="root")
        self.assertTrue(self.calls("kitty")[0].endswith("-t root@192.168.122.20 poweroff"))

    def test_reboot_user_with_sudo(self):
        self.ssh_on("win7ee")
        self.app("--do", "ssh-reboot", "win7ee", WOFI_VIRT_SSH_USER="admin")
        self.assertTrue(self.calls("kitty")[0].endswith("-t admin@192.168.122.20 sudo reboot"))

    def test_macos_power_uses_shutdown(self):
        data = json.loads(json.dumps(VMS))
        data["sonoma"].update(state="running", ip="192.168.122.30")
        self.vms(data)
        self.app("--do", "ssh-poweroff", "sonoma", WOFI_VIRT_SSH_USER="admin")
        self.app("--do", "ssh-reboot", "sonoma", WOFI_VIRT_SSH_USER="admin")
        kitty = self.calls("kitty")
        self.assertTrue(kitty[0].endswith("-t admin@192.168.122.30 sudo shutdown -h now"), kitty[0])
        self.assertTrue(kitty[1].endswith("-t admin@192.168.122.30 sudo shutdown -r now"), kitty[1])

    def custom(self, *lines):
        conf = self.home / ".config/wofi-virt/config"
        conf.parent.mkdir(parents=True, exist_ok=True)
        conf.write_text("".join(f"{x}\n" for x in lines))
        data = json.loads(json.dumps(VMS))
        data["debian13"].update(state="running", ip="192.168.122.10")
        self.vms(data)

    def test_custom_buttons(self):
        """BUTTON.<n>=sudo|comando: sudo solo si el usuario no es root; en orden numérico."""
        self.custom("BUTTON.10=close|df -h", "BUTTON.2=sudo|apt update", "BUTTON.1=|uptime")
        self.app("--do", "ssh-custom", "debian13", "1", WOFI_VIRT_SSH_USER="admin")
        self.app("--do", "ssh-custom", "debian13", "2", WOFI_VIRT_SSH_USER="admin")
        self.app("--do", "ssh-custom", "debian13", "2", WOFI_VIRT_SSH_USER="root")
        self.app("--do", "ssh-custom", "debian13", "3", WOFI_VIRT_SSH_USER="root")
        kitty = self.calls("kitty")
        self.assertTrue(kitty[0].endswith("-t admin@192.168.122.10 uptime"), kitty[0])
        self.assertTrue(kitty[1].endswith("-t admin@192.168.122.10 sudo apt update"), kitty[1])
        self.assertTrue(kitty[2].endswith("-t root@192.168.122.10 apt update"), kitty[2])
        self.assertTrue(kitty[3].endswith("-t root@192.168.122.10 df -h"), kitty[3])
        self.assertIn("[código", kitty[0])  # la salida queda a la vista
        self.assertIn("Falló (código", kitty[3])  # Cerrar TTY: solo queda si falla
        self.assertNotIn("[código", kitty[3])

    def test_custom_button_bad_number_and_not_linux(self):
        self.custom("BUTTON.1=|uptime")
        self.app("--do", "ssh-custom", "debian13", "5", code=1)
        self.assertIn("No hay un botón propio número 5", self.calls("notify-send")[-1])
        self.ssh_on("win7ee")
        self.app("--do", "ssh-custom", "win7ee", "1", code=1)
        self.assertIn("para VMs Linux", self.calls("notify-send")[-1])
        self.assertFalse(self.calls("kitty"))

    def test_custom_buttons_parse_and_save(self):
        code = ("import importlib.util as u, sys; s = u.spec_from_file_location('wv', sys.argv[1]); "
                "m = u.module_from_spec(s); s.loader.exec_module(m)\n"
                "m.VM_OPTS['BUTTON'].update({'1': 'ls | wc -l', '2': 'sudo|a|b', '3': '|  ', '4': 'close,sudo|x'})\n"
                "assert m.custom_buttons() == [('ls | wc -l', False, False), ('a|b', True, False),"
                " ('x', True, True)], m.custom_buttons()\n"
                "m.save_custom_buttons([('uptime', False, True), ('', True, False), ('apt update', True, True)])\n"
                "assert m.custom_buttons() == [('uptime', False, True), ('apt update', True, True)]\n"
                "assert 'BUTTON.2=sudo,close|apt update' in m.CONFIG.read_text()\n"
                "m.save_custom_buttons([('free -h', False, False)])\n"
                "t = m.CONFIG.read_text(); assert t == 'BUTTON.1=|free -h\\n', repr(t)\n")
        self.run_py(code)

    def test_vm_off_refused(self):
        self.app("--do", "ssh-cmd", "debian13", "uptime", WOFI_VIRT_SSH_USER="root", code=1)
        self.assertIn("no está corriendo", self.calls("notify-send")[-1])
        self.assertEqual(self.state("debian13")["state"], "off")  # no la arranca
        self.assertFalse(self.calls("kitty"))

    def test_wraps_in_real_bash(self):
        code = ("import importlib.util as u, subprocess, sys; s = u.spec_from_file_location('wv', sys.argv[1]); "
                "m = u.module_from_spec(s); s.loader.exec_module(m)\n"
                "def run(wrap, rc):\n"
                "    return subprocess.run(['bash', '-c', wrap, 'bash', 'sh', '-c', f'echo hola; exit {rc}'],"
                " input='x', capture_output=True, text=True).stdout\n"
                "out = run(m.CMD_WRAP, 3); assert 'hola' in out and '[código 3]' in out, out\n"
                "assert 'No se pudo' not in run(m.POWER_WRAP, 0)\n"
                "assert 'No se pudo' not in run(m.POWER_WRAP, 255)  # la VM cortó al apagarse\n"
                "assert 'No se pudo (código 1)' in run(m.POWER_WRAP, 1)\n"
                "assert run(m.CLOSE_WRAP, 0) == 'hola\\n'  # Cerrar TTY: sale sin esperar\n"
                "assert 'Falló (código 2)' in run(m.CLOSE_WRAP, 2)\n")
        self.run_py(code)

    def test_clear_before_ssh(self):
        """Toda pestaña de SSH hace clear antes de correr el ssh."""
        code = ("import importlib.util as u, subprocess, sys; s = u.spec_from_file_location('wv', sys.argv[1]); "
                "m = u.module_from_spec(s); s.loader.exec_module(m)\n"
                "got = []\n"
                "m.kitty = lambda *a: got.append(a) or type('R', (), {'returncode': 0})()\n"
                "m.in_kitty('comando vm1', 'sh', '-c', 'echo hola; exit 0', vm='vm1', wrap=m.CLOSE_WRAP)\n"
                "script = got[0][got[0].index('-ic') + 1]\n"
                "assert script.startswith('clear; '), script\n"
                "out = subprocess.run(['bash', '-c', script, 'bash', 'sh', '-c', 'echo hola; exit 0'],"
                " env={'TERM': 'dumb', 'PATH': '/usr/bin:/bin'}, capture_output=True, text=True).stdout\n"
                "assert out == 'hola\\n', repr(out)  # clear sin terminal no imprime nada\n")
        self.run_py(code)


class TestMass(Base):
    """Masivo por SSH (menú): VMs Linux; prende las apagadas, corre y apaga las que prendió."""
    def setUp(self):
        super().setUp()
        data = json.loads(json.dumps(VMS))
        data["ubuntu"] = {"state": "running", "osid": "http://ubuntu.com/ubuntu/24.04",
                          "ip": "192.168.122.11"}
        self.vms(data)
        conf = self.home / ".config/wofi-virt/config"
        conf.parent.mkdir(parents=True, exist_ok=True)
        conf.write_text("BUTTON.1=sudo|apt update\n")

    def launch(self):
        got = [c for c in self.calls("kitty") if "--tab-title masivo" in c]
        self.assertEqual(len(got), 1, got)  # una sola pestaña, en serie
        return got[0]

    def test_menu_all_in_series(self):
        self.answers(wv_mass(), "df -h /", "▶  No: tal cual", "⇶  Todas (2): ubuntu, debian13")
        self.app(WOFI_VIRT_SSH_USER="admin")
        self.assertIn("🔒  apt update", self.shown(2))  # los botones propios, para elegir
        self.assertIn("¿necesita root?", self.calls("wofi")[2])
        menu = self.shown(4)
        self.assertIn("debian13  (apagada: la prende y la apaga)", menu)
        self.assertNotIn("win7ee", menu)  # solo Linux
        launch = self.launch()
        self.assertIn('for vm in "$@"', launch)
        self.assertIn("--do ssh-batch \"$vm\" 'df -h /'", launch)
        self.assertTrue(launch.endswith("masivo ubuntu debian13"), launch)
        self.assertEqual(self.state("debian13")["state"], "off")  # el menú no prende nada

    def test_menu_one_vm_custom_button(self):
        self.answers(wv_mass(), "🔒  apt update", "●  ubuntu")
        self.app()
        launch = self.launch()
        self.assertIn("--do ssh-batch \"$vm\" '' 1", launch)
        self.assertEqual(len(self.calls("wofi")), 3)  # un botón propio: no pregunta root
        self.assertTrue(launch.endswith("masivo ubuntu"), launch)

    def test_batch_starts_runs_and_shuts_down(self):
        self.app("--do", "ssh-batch", "debian13", "uptime", WOFI_VIRT_SSH_USER="admin")
        self.assertTrue(self.calls("ssh")[-1].endswith("-t admin@192.168.122.10 uptime"))
        self.assertIn("virsh -q -c qemu:///system shutdown debian13", self.log.read_text())
        self.assertEqual(self.state("debian13")["state"], "off")
        self.assertFalse(self.calls("virt-manager"))  # sin abrir ventanas
        self.assertFalse(self.calls("kitty"))  # en esta terminal
        ssh_log = (self.home / "logs/ssh.log").read_text()
        self.assertIn("[debian13] masivo: ssh", ssh_log)
        self.assertIn("[debian13] masivo fin: código 0", ssh_log)

    def test_batch_running_stays_on_and_exit_code(self):
        self.fake("ssh", '#!/bin/sh\nprintf "%s\\n" "ssh $*" >> "$HOME/calls.log"; exit 3\n')
        self.app("--do", "ssh-batch", "ubuntu", "", "1", WOFI_VIRT_SSH_USER="admin", code=3)
        self.assertTrue(self.calls("ssh")[-1].endswith("-t admin@192.168.122.11 sudo apt update"))
        self.assertNotIn("shutdown", self.log.read_text())  # ya corría: queda prendida

    def test_series_script_in_real_bash(self):
        """El script de la pestaña, en bash: una VM detrás de la otra; si una falla, sigue
        con las demás y al final queda el resumen."""
        self.answers(wv_mass(), "uptime", "▶  No: tal cual", "⇶  Todas (2): ubuntu, debian13")
        self.app(WOFI_VIRT_SSH_USER="admin")
        launch = self.launch()
        script = launch.split(" bash bash -c ", 1)[1].rsplit(" masivo ubuntu debian13", 1)[0]
        self.fake("ssh", '#!/bin/sh\nprintf "%s\\n" "ssh $*" >> "$HOME/calls.log"\n'
                         'case "$*" in *122.11*) exit 4;; esac\n')
        r = subprocess.run(["bash", "-c", script, "masivo", "ubuntu", "debian13"], input="x",
                           env={**self.env, "WOFI_VIRT_SSH_USER": "admin"},
                           capture_output=True, text=True)
        self.assertEqual([c.split()[-2] for c in self.calls("ssh")],
                         ["admin@192.168.122.11", "admin@192.168.122.10"])  # en orden
        self.assertIn("Fallaron: ubuntu", r.stdout)
        self.assertEqual(self.state("debian13")["state"], "off")  # la prendió y la apagó
        self.assertIn("virsh -q -c qemu:///system start debian13", self.log.read_text())

    def test_needs_root_sudo_unless_root(self):
        self.answers(wv_mass(), "systemctl restart nginx",
                     "🔒  Sí: sudo delante en las que no entran como root", "●  ubuntu")
        self.app()
        self.assertIn("--do ssh-batch \"$vm\" 'systemctl restart nginx' '' sudo", self.launch())
        args = ("--do", "ssh-batch", "ubuntu", "systemctl restart nginx", "", "sudo")
        self.app(*args, WOFI_VIRT_SSH_USER="admin")
        self.app(*args, WOFI_VIRT_SSH_USER="root")
        self.app("--do", "ssh-batch", "ubuntu", "sudo ls", "", "sudo", WOFI_VIRT_SSH_USER="admin")
        ssh = self.calls("ssh")
        self.assertTrue(ssh[-3].endswith("admin@192.168.122.11 sudo systemctl restart nginx"))
        self.assertTrue(ssh[-2].endswith("root@192.168.122.11 systemctl restart nginx"))
        self.assertTrue(ssh[-1].endswith("admin@192.168.122.11 sudo ls"))  # sin sudo doble

    def test_history_last_ten_with_root(self):
        """Recuerda los últimos 10 comandos escritos, con si necesitan root: elegido del
        historial no vuelve a preguntar."""
        def run(*answers):
            (self.home / "wofi.n").unlink(missing_ok=True)
            self.answers(wv_mass(), *answers)
            self.app()
        for i in range(11):
            run(f"echo {i}", "🔒  Sí: sudo delante en las que no entran como root" if i % 2
                else "▶  No: tal cual", "●  ubuntu")
        hist = (self.home / ".local/state/wofi-virt/masivo").read_text().splitlines()
        self.assertEqual(len(hist), 10)
        self.assertEqual(hist[:2], ["|echo 10", "sudo|echo 9"])
        self.assertNotIn("|echo 0", hist)
        run("🕘 🔒  echo 9", "●  ubuntu")
        menu = self.shown(2)
        self.assertLess(menu.index("🔒  apt update"), menu.index("🕘 ▶  echo 10"))
        self.assertEqual(len(self.calls("wofi")), 11 * 4 + 3, "del historial: no pregunta root")
        self.assertIn("--do ssh-batch \"$vm\" 'echo 9' '' sudo", self.launch_last())
        hist = (self.home / ".local/state/wofi-virt/masivo").read_text().splitlines()
        self.assertEqual(hist[:2], ["sudo|echo 9", "|echo 10"])  # primero, sin repetirse
        self.assertEqual(len(hist), 10)

    def launch_last(self):
        return [c for c in self.calls("kitty") if "--tab-title masivo" in c][-1]

    def test_cancel_and_not_linux(self):
        self.answers(wv_mass(), "")
        self.app()
        self.assertFalse(self.calls("kitty"))
        self.ssh_on("win7ee")
        self.app("--do", "ssh-batch", "win7ee", "uptime", code=1)
        self.assertIn("para VMs Linux", self.calls("notify-send")[-1])


def wv_mass():
    return "⇶  Masivo por SSH (VMs Linux): prende, corre y apaga"


class TestLogs(Base):
    """ssh.log (cada comando por SSH y su código) y wofi-virt.log (lo general), con LOG_DAYS."""
    def logs(self):
        d = self.home / "logs"
        return [(d / n).read_text() if (d / n).exists() else None for n in ("ssh.log", "wofi-virt.log")]

    def test_ssh_and_general(self):
        self.ssh_on("win7ee")
        self.app("--do", "ssh-cmd", "win7ee", "df -h /", WOFI_VIRT_SSH_USER="root")
        ssh_log, main_log = self.logs()
        self.assertRegex(ssh_log, r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d  \[win7ee\] comando: ssh .*"
                                  r"-t root@192\.168\.122\.20 'df -h /'\n$")
        self.assertIn("wofi-virt --do ssh-cmd win7ee 'df -h /'", main_log)
        self.assertIn("ssh.log", self.calls("kitty")[0])  # el código lo anota la pestaña

    def test_errors_go_to_general(self):
        self.app("--do", "ssh-cmd", "debian13", "uptime", code=1)
        self.assertIn("ERROR debian13 no está corriendo", self.logs()[1])
        self.assertIsNone(self.logs()[0])

    def test_old_lines_dropped(self):
        d = self.home / "logs"
        d.mkdir(parents=True)
        (d / "wofi-virt.log").write_text("2020-01-01 00:00:00  viejo\n")
        self.app("--do", "start-min", "debian13")
        main_log = self.logs()[1]
        self.assertNotIn("viejo", main_log)
        self.assertIn("start-min debian13", main_log)

    def test_zero_days_no_logs(self):
        self.ssh_on("win7ee")
        self.app("--do", "ssh-cmd", "win7ee", "uptime", WOFI_VIRT_LOG_DAYS="0")
        self.assertEqual(self.logs(), [None, None])
        self.assertNotIn("ssh.log", self.calls("kitty")[0])

    def test_exit_code_logged_by_bash(self):
        code = ("import importlib.util as u, subprocess, sys; s = u.spec_from_file_location('wv', sys.argv[1]); "
                "m = u.module_from_spec(s); s.loader.exec_module(m)\n"
                "got = []\n"
                "m.kitty = lambda *a: got.append(a) or type('R', (), {'returncode': 0})()\n"
                "m.in_kitty('comando vm1', 'ssh', 'x', vm='vm1', wrap=m.CMD_WRAP)\n"
                "script = got[0][got[0].index('-ic') + 1]\n"
                "subprocess.run(['bash', '-c', script, 'bash', 'sh', '-c', 'exit 3'], input='x', text=True,"
                " capture_output=True)\n"
                "text = m.SSH_LOG.read_text()\n"
                "assert '[vm1] comando: ssh x' in text and '[vm1] comando fin: código 3' in text, text\n")
        self.run_py(code)


class TestKeyWorks(Base):
    """La prueba de la clave espera el SSH (espera de la VM o global) antes de probar, y
    solo «Permission denied» cuenta como que la clave no entra."""
    def check(self, ssh_rc, ssh_err="", port="True"):
        fake = self.home / "fake/ssh"
        fake.write_text(f"#!/bin/sh\necho '{ssh_err}' >&2\nexit {ssh_rc}\n")
        fake.chmod(0o755)
        code = ("import importlib.util as u, sys; s = u.spec_from_file_location('wv', sys.argv[1]); "
                "m = u.module_from_spec(s); s.loader.exec_module(m); "
                f"m.port_open = lambda h, p: {port}; m.time.sleep = lambda s: None; "
                "m.VM_OPTS['WAIT']['win7ee'] = '5'; "
                "vm = [v for v in m.load_vms() if v['name'] == 'win7ee'][0]; "
                "print(repr(m.key_works(vm)))")
        r = subprocess.run([sys.executable, "-c", code, str(REPO / "bin/wofi-virt.py")],
                           env={**self.env, "WOFI_VIRT_SSH_USER": "root"},
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def test_works(self):
        self.assertEqual(self.check(0), "True")

    def test_denied(self):
        self.assertEqual(self.check(255, "root@x: Permission denied (publickey,password)."), "False")

    def test_reset_is_not_denied(self):
        self.assertEqual(self.check(255, "Connection reset by 192.168.122.20 port 22"), "'down'")

    def test_port_never_opens(self):
        self.assertEqual(self.check(0, port="False"), "'down'")
        self.assertNotIn("ssh ", self.log.read_text())  # ni lo intenta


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
        self.assertNotIn("exec bash -i", launch)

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

    def copy_script(self, fails):
        """Corre el script de «Enviar clave» con un ssh-copy-id que falla las primeras veces."""
        fake = self.home / "fake/ssh-copy-id"
        fake.write_text(f"#!/bin/sh\nn=$(cat {self.home}/copies 2>/dev/null || echo 0)\n"
                        f"echo $((n+1)) > {self.home}/copies\n"
                        f"[ $n -ge {fails} ] || {{ echo 'Connection reset by peer' >&2; exit 1; }}\n")
        fake.chmod(0o755)
        code = ("import importlib.util as u, subprocess, sys; s = u.spec_from_file_location('wv', sys.argv[1]); "
                "m = u.module_from_spec(s); s.loader.exec_module(m); got = []; "
                "m.in_kitty = lambda title, *cmd, **kw: got.append(cmd); "
                "m.send_key([v for v in m.load_vms() if v['name'] == 'debian13'][0]); "
                "sys.exit(subprocess.run(list(got[0])).returncode)")
        r = subprocess.run([sys.executable, "-c", code, REPO / "bin/wofi-virt.py"],
                           env={**self.env, "WOFI_VIRT_SSH_USER": "root", "WOFI_VIRT_COPY_RETRY": "0"},
                           capture_output=True, text=True)
        copies = self.home / "copies"
        self.assertTrue(copies.exists(), r.stdout + r.stderr)
        return r, int(copies.read_text())

    def test_send_key_retries_once(self):
        r, copies = self.copy_script(fails=1)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(copies, 2)
        self.assertIn("reintento", r.stdout)
        self.assertIn("Clave SSH instalada", self.calls("notify-send")[-1])

    def test_send_key_gives_up_after_two(self):
        r, copies = self.copy_script(fails=5)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(copies, 2)
        self.assertFalse([c for c in self.calls("notify-send") if "Clave SSH instalada" in c])

    def test_send_key_macos(self):
        data = json.loads(json.dumps(VMS))
        data["sonoma"].update(state="running", ip="192.168.122.30")
        self.vms(data)
        self.app("--do", "send-key", "sonoma", WOFI_VIRT_SSH_USER="admin")
        self.assertIn("ssh-copy-id", self.calls("kitty")[0])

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
from PySide6.QtWidgets import QGroupBox as _GB, QLineEdit as _LE
def ip_field():
    box = [b for b in win.scroll.widget().findChildren(_GB) if b.title() == 'Red y arranque'][0]
    return box.findChildren(_LE)[0]
def select(name):
    for i in range(win.list.count()):
        win.list.setCurrentRow(i)
        if win.current['name'] == name:
            return
from PySide6.QtWidgets import QPushButton as _PB
def power_tips():  # botones de energía: solo ícono, con tooltip
    return [b.toolTip() for b in win.scroll.widget().findChildren(_PB) if not b.text() and b.toolTip()]
def action_texts():
    box = [b for b in win.scroll.widget().findChildren(_GB) if b.title() == 'Acciones'][0]
    return [b.text() for b in box.findChildren(_PB)]
select('win7ee')
assert power_tips() == ['Apagar (ACPI)', 'Reiniciar', 'Pausar', 'Forzar apagado (como desenchufarla)'], power_tips()
assert not {'Apagar', 'Reiniciar', 'Pausar', 'Forzar apagado'} & set(action_texts()), action_texts()
assert 'SSH' not in action_texts(), 'el SSH va en el grupo SSH, no en Acciones'
assert win.ssh_button is not None and win.ssh_button.text() == 'SSH', 'prendida: botón SSH en General'
select('debian13')
assert power_tips() == [], 'apagada: sin botones de energía'
assert win.ssh_button is None, 'apagada: sin botón SSH'
win.current['state'] = 'paused'; win.show_vm(win.current)
assert power_tips() == ['Reanudar', 'Forzar apagado (como desenchufarla)'], power_tips()
win.current['state'] = 'off'
select('win7ee')  # corre, sin IP fija: la que tiene, con (dhcp)
assert ip_field().text() == '192.168.122.20 (dhcp)', ip_field().text()
f = ip_field(); f.setText('192.168.122.77'); win.save_ip(win.current, f)
assert wv.VM_OPTS['IP']['win7ee'] == '192.168.122.77'
f = ip_field(); f.setText('192.168.8.2'); win.save_ip(win.current, f)  # de la PC: no
assert wv.VM_OPTS['IP']['win7ee'] == '192.168.122.77' and 'no se guardó' in f.toolTip()
f = ip_field(); f.setText('127.0.0.1'); win.save_ip(win.current, f)  # localhost: no
assert wv.VM_OPTS['IP']['win7ee'] == '192.168.122.77'
select('debian13'); select('win7ee')
assert ip_field().text() == '192.168.122.77', ip_field().text()  # fija: la IP sola
f = ip_field(); f.setText('192.168.122.20 (dhcp)'); win.save_ip(win.current, f)
assert 'win7ee' not in wv.VM_OPTS['IP'], 'con (dhcp): vuelve a automática'
from PySide6.QtWidgets import QLabel
for i in range(win.list.count()):
    win.list.setCurrentRow(i)
    if win.current['name'] == 'debian13':
        break
assert [win.ssh_tabs.tabText(i) for i in range(win.ssh_tabs.count())] == ['General', 'Extras']
assert not any(win.key_form.isRowVisible(w) for w in win.key_extra), 'sin clave: ocultas'
win.show_key(True)
assert win.info.text().endswith(' · ✓ entra sin contraseña'), win.info.text()
assert all(win.key_form.isRowVisible(w) for w in win.key_extra), 'con clave: visibles'
assert not win.key_form.isRowVisible(win.key_hint)
assert not win.key_form.isRowVisible(win.key_box), 'con la clave andando, la fila Clave se oculta'
win.show_key(False)
assert '✗ pide contraseña' in win.info.text(), win.info.text()
assert win.key_form.isRowVisible(win.key_box), 'sin la clave, la fila Clave se ve'
assert not any(win.key_form.isRowVisible(w) for w in win.key_extra)
win.show_key(None)
assert win.info.text() == win.info_base
for i in range(win.list.count()):
    win.list.setCurrentRow(i)
    if win.current['name'] == 'win7ee':
        break
assert [win.ssh_tabs.tabText(i) for i in range(win.ssh_tabs.count())] == ['General'], 'Windows: sin Extras'
from PySide6.QtWidgets import QComboBox, QSpinBox
for i in range(win.list.count()):
    win.list.setCurrentRow(i)
    if win.current['name'] == 'debian13':
        break
box = ssh_box()
combo = [c for c in box.findChildren(QComboBox) if c.findData('ash') >= 0][0]
combo.setCurrentIndex(combo.findData('ash'))
spin = box.findChildren(QSpinBox)[0]
assert spin.text().startswith('global'), spin.text()
spin.setValue(25)
about = win.tabs.widget(2)
from PySide6.QtWidgets import QLabel
assert any(l.text() == 'Versión ' + open(os.path.join(os.path.dirname(sys.argv[1]), '..', 'VERSION')).read().strip()
           for l in about.findChildren(QLabel)), 'sin versión'
from PySide6.QtWidgets import QCheckBox as _CB
cfg.set_buttons([])
cfg.add_button_row('uptime', False, True); cfg.add_button_row('apt update && apt upgrade -y', True)
cfg.add_button_row('   ', True); cfg.changed()  # la vacía no cuenta
assert cfg.buttons.button(P.QDialogButtonBox.Apply).isEnabled()
cfg.apply()
assert wv.custom_buttons() == [('uptime', False, True), ('apt update && apt upgrade -y', True, False)]
assert not cfg.buttons.button(P.QDialogButtonBox.Apply).isEnabled()
def extras_texts():
    return [b.text() for b in win.ssh_tabs.widget(1).findChildren(_PB) if b.text()]
select('debian13'); win.current['state'] = 'running'; win.show_vm(win.current); win.show_key(True)
assert extras_texts()[-2:] == ['uptime', 'apt update &&&& apt upg…'], extras_texts()  # & escapado
tip = [b.toolTip() for b in win.ssh_tabs.widget(1).findChildren(_PB) if b.text() == 'uptime'][0]
assert tip.startswith('uptime por SSH; la pestaña se cierra'), tip
win.current['state'] = 'off'
win.current['state'] = 'running'; win.current['os'] = 'macos'; win.show_vm(win.current); win.show_key(True)
assert 'uptime' not in extras_texts(), 'solo en VMs Linux'
win.current['os'] = 'linux'; win.current['state'] = 'off'
win.tabs.setCurrentIndex(0); select('debian13')
win.current['state'] = 'running'; win.show_vm(win.current); win.show_key(True)  # con los botones propios
win.scroll.widget().layout().activate()
w = win.scroll.widget().minimumSizeHint().width()
assert w <= 700, f'con los botones propios el detalle pide {w} px'
win.show_key(False)  # botones + encabezado largo
win.scroll.widget().layout().activate()
w = win.scroll.widget().minimumSizeHint().width()
assert w <= 700, f'el detalle pide {w} px: con fuentes más grandes aparece el scroll horizontal y se corta'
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
        self.assertIn("SHELL.debian13=ash\n", conf)
        self.assertIn("WAIT.debian13=25\n", conf)
        self.assertIn("BUTTON.1=close|uptime\n", conf)
        self.assertIn("BUTTON.2=sudo|apt update && apt upgrade -y\n", conf)

    def test_grows_with_many_vms(self):
        """En una pantalla 4K falsa: con pocas VMs queda en 960 de alto; con 40 se estira
        hasta que entran todas (sin scroll); con 80, hasta el alto de la pantalla."""
        screens = self.home / "screens.json"
        screens.write_text('{"screens": [{"name": "tele", "x": 0, "y": 0, "width": 3840, '
                           '"height": 2160, "logicalDpi": 96, "logicalBaseDpi": 96, "dpr": 1}]}')
        code = """
import importlib.util as u, os, sys
s = u.spec_from_file_location('wv', sys.argv[1]); wv = u.module_from_spec(s); s.loader.exec_module(wv)
sys.path.insert(0, os.path.dirname(sys.argv[1]))
import wofi_virt_panel as P
from PySide6.QtWidgets import QApplication
app = QApplication([])
def vms(n):
    return [{'name': f'vm{i:02}', 'state': 'off', 'title': '', 'ip': '', 'os': 'linux', 'osid': ''}
            for i in range(n)]
def panel(n):
    w = P.Panel(wv, vms(n), None); w.show(); w.follow_screen(); app.processEvents()
    return w
w = panel(7)
assert (w.width(), w.height()) == (1200, 960) and not w.isMaximized(), w.size()
w = panel(40)
assert 960 < w.height() < 2160, w.height()
assert w.list.verticalScrollBar().maximum() == 0, 'con 40 VMs la lista no tendría que tener scroll'
w = panel(80)
assert w.height() == 2160, w.height()
"""
        r = subprocess.run([sys.executable, "-c", code, str(REPO / "bin/wofi-virt.py")],
                           env={**self.env, "QT_QPA_PLATFORM": f"offscreen:configfile={screens}"},
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_maximized_on_small_screen(self):
        """La pantalla offscreen mide 800×800: chica, va maximizado; con un umbral menor,
        es «grande» y vuelve a su tamaño."""
        code = """
import importlib.util as u, os, sys
s = u.spec_from_file_location('wv', sys.argv[1]); wv = u.module_from_spec(s); s.loader.exec_module(wv)
sys.path.insert(0, os.path.dirname(sys.argv[1]))
import wofi_virt_panel as P
from PySide6.QtWidgets import QApplication
app = QApplication([])
win = P.Panel(wv, wv.load_vms(), None); win.show(); win.follow_screen(); app.processEvents()
assert win.isMaximized(), 'chica: tendría que estar maximizado'
P.SMALL_SCREEN = (100, 100); win.fit_screen(); app.processEvents()
assert not win.isMaximized(), 'grande: tendría que volver a su tamaño'
"""
        r = subprocess.run([sys.executable, "-c", code, str(REPO / "bin/wofi-virt.py")],
                           env={**self.env, "QT_QPA_PLATFORM": "offscreen"},
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
