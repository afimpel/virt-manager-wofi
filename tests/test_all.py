"""Pruebas sin libvirt, wofi, kitty ni virt-manager reales: HOME temporal y comandos falsos.

    python3 -m unittest discover -s tests -v
"""
import json
import os
import re
import subprocess
import sys
import tempfile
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
elif cmd == "dominfo":
    print("Autostart:      " + ("enable" if vms[rest[0]].get("autostart") else "disable"))
json.dump(vms, open(f"{home}/vms.json", "w"))
'''

# wofi falso: guarda lo que le mostraron y contesta con la próxima línea de answers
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
            self.fake(name, f'#!/bin/sh\necho "{name} $*" >> "$HOME/calls.log"\n')
        self.fake("virsh", FAKE_VIRSH.replace("/usr/bin/env python3", sys.executable))
        self.fake("wofi", FAKE_WOFI)
        self.vms(VMS)
        self.env = {"HOME": str(self.home), "LANG": "C.UTF-8", "WOFI_VIRT_BOOT_WAIT": "0",
                    "XDG_RUNTIME_DIR": str(self.home),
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
        self.answers("debian13  —  Parrot OS")
        self.app()
        self.assertEqual(self.state("debian13")["state"], "running")
        self.assertEqual(self.calls("virt-manager"),
                         ["virt-manager --connect qemu:///system --show-domain-console debian13"])
        # al frente y maximizada: el script de KWin va en modo "max"
        self.assertIn('MODE = "max"', (self.home / "wofi-virt-win-debian13.js").read_text())

    def test_click_paused_vm_resumes(self):
        self.answers("‖  sonoma")
        self.app()
        self.assertEqual(self.state("sonoma")["state"], "running")

    def test_running_vm_only_console(self):
        self.answers("●  win7ee  —  192.168.122.20")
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


class TestPanel(Base):
    def test_actions_depend_on_state(self):
        self.answers("debian13  —  Parrot OS")
        self.app("--panel")
        off = self.shown(2)
        self.assertIn("Iniciar y abrir consola", off)
        self.assertNotIn("Forzar apagado", off)
        self.answers("●  win7ee  —  192.168.122.20")
        (self.home / "wofi.n").unlink()
        self.app("--panel")
        on = self.shown(2)
        self.assertIn("Apagar", on)
        self.assertIn("Copiar IP", on)
        self.assertNotIn("Iniciar y abrir", on)

    def test_ssh_starts_and_uses_ip(self):
        self.app("--ssh", "debian13", WOFI_VIRT_SSH_USER="root")
        self.assertEqual(self.state("debian13")["state"], "running")
        # al iniciarla, su consola se abre igual, minimizada por un script de KWin
        self.assertEqual(self.calls("virt-manager"),
                         ["virt-manager --connect qemu:///system --show-domain-console debian13"])
        self.assertTrue([c for c in self.calls("gdbus")
                         if "loadScript" in c and c.endswith("wofi-virt-win-debian13")])
        js = (self.home / "wofi-virt-win-debian13.js").read_text()
        self.assertIn('NAME = "debian13"', js)
        self.assertIn('MODE = "min"', js)
        launch = self.calls("kitty")[0]
        self.assertIn("--tab-title ssh debian13", launch)
        self.assertTrue(launch.endswith("ssh -o StrictHostKeyChecking=accept-new root@192.168.122.10"))

    def test_ssh_per_vm_config(self):
        conf = self.home / ".config/wofi-virt/config"
        conf.parent.mkdir(parents=True)
        conf.write_text("SSH.win7ee=admin@win7.lan -p 2222\n")
        self.app("--ssh", "win7ee")
        self.assertTrue(self.calls("kitty")[0].endswith("ssh -o StrictHostKeyChecking=accept-new "
                                                        "-p 2222 admin@win7.lan"))

    def test_force_off_asks(self):
        self.answers("⚡  Forzar apagado", "No")
        self.app("--panel", "win7ee")
        self.assertEqual(self.state("win7ee")["state"], "running")
        (self.home / "wofi.n").unlink()
        self.answers("⚡  Forzar apagado", "Sí, forzar (como desenchufarla)")
        self.app("--panel", "win7ee")
        self.assertEqual(self.state("win7ee")["state"], "off")

    def test_snapshot_create_default_name(self):
        self.answers("📷  Crear snapshot", "")
        self.app("--panel", "debian13")
        self.assertRegex(self.state("debian13")["snaps"][0], r"^snap-\d{8}-\d{6}$")

    def test_start_minimized(self):
        self.answers("▷  Iniciar con la consola minimizada")
        self.app("--panel", "debian13")
        self.assertEqual(self.state("debian13")["state"], "running")
        self.assertEqual(len(self.calls("virt-manager")), 1)
        self.assertTrue([c for c in self.calls("gdbus") if "loadScript" in c])

    def test_ssh_running_vm_no_console(self):
        self.app("--ssh", "win7ee")
        self.assertFalse(self.calls("virt-manager"))

    def test_copy_ip(self):
        self.answers("⧉  Copiar IP")
        self.app("--panel", "win7ee")
        self.assertEqual(self.calls("wl-copy"), ["wl-copy 192.168.122.20"])


if __name__ == "__main__":
    unittest.main()
