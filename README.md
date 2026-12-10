<p align="center">
  <img src="icons/wofi-virt.svg" width="128" alt="Ícono: un monitor con un botón de play y otras dos ventanas apiladas atrás">
</p>

# virt-manager-wofi

[![ci](https://github.com/afimpel/virt-manager-wofi/actions/workflows/ci.yml/badge.svg)](https://github.com/afimpel/virt-manager-wofi/actions/workflows/ci.yml)
[![release](https://img.shields.io/github/v/release/afimpel/virt-manager-wofi)](https://github.com/afimpel/virt-manager-wofi/releases)

Tus máquinas virtuales de [libvirt](https://libvirt.org) a un atajo de teclado (**Meta+Shift+V**): las elegís en [wofi](https://hg.sr.ht/~scoopta/wofi), cada una con el ícono de su sistema (🐧 Linux, Windows, macOS), y al hacer clic **se inicia y se abre su consola** en [virt-manager](https://virt-manager.org).

<p align="center">
  <img src="docs/menu.png" alt="Menú de wofi con Panel de control, Abrir virt-manager y siete VMs de ejemplo: dos corriendo con su IP, una pausada y cuatro apagadas, cada una con el ícono de su sistema">
</p>

¿Usás otro menú, otro visor u otra terminal? Con [`prompt.md`](prompt.md), un asistente de IA te arma uno a medida: te pregunta **en qué menú** querés ver las VMs (rofi, fuzzel, fzf…), **con qué abrir su pantalla**, **en qué terminal el SSH** y **cómo abrirlo**.

## Qué hace

- **Un clic y a usarla:** si la VM está apagada la inicia, si está pausada la reanuda, y abre su consola. Si ya está corriendo, solo la consola.
- **Nunca sin ventana, nunca suelta:** cada vez que el lanzador inicia o reanuda una VM, su consola queda abierta, siempre maximizada: al frente si la elegiste en el menú, minimizada si la iniciaste para entrar por SSH o con «Iniciar con la consola minimizada» (y al restaurarla aparece maximizada). En KDE Plasma lo hacen una regla de ventana de KWin, que instala `install.sh`, y un script de KWin; en otros escritorios la ventana se abre como venga.
- **Se reconoce de un vistazo:** pingüino para Linux, ventana para Windows, manzana para macOS y un monitor para el resto (BSD, etc.). Lo saca del id de libosinfo que guarda virt-manager y, si no hay, del nombre de la VM.
- **Estado a la vista:** `●` corriendo (con su IP), `‖` pausada, nada si está apagada. Las que corren van primero.
- **Panel de control** (`⚙  Panel de control` o `wofi-virt --panel`), con las opciones que tienen sentido según el estado:
  - **SSH** en una pestaña de [kitty](https://sw.kovidgoyal.net/kitty/). Si la VM está apagada, la inicia (con la consola minimizada), espera a que tenga IP y a que atienda el puerto, y recién ahí conecta.
  - Copiar la IP, apagar (ACPI), reiniciar, pausar / reanudar y forzar el apagado (con confirmación).
  - Snapshots: crear, volver a uno y borrar (con confirmación).
  - Inicio automático con el equipo: activar o desactivar.
  - Abrir los detalles de la VM en virt-manager.

## Requisitos

- Linux con un compositor Wayland compatible con wofi. El atajo se registra solo en KDE Plasma 6; en otros escritorios, asignalo a mano.
- `virsh`, `virt-manager`, `wofi`, `kitty`, `zsh`, `ssh`, `python3` (3.9 o superior), `notify-send` y `gdbus`. Para copiar la IP, `wl-copy`.
- Tu usuario en el grupo `libvirt`, para usar `qemu:///system` sin contraseña.

En Debian, Parrot o Ubuntu:

```bash
sudo apt install virt-manager libvirt-clients wofi kitty zsh openssh-client python3 libnotify-bin libglib2.0-bin wl-clipboard
```

## Instalación

```bash
git clone https://github.com/afimpel/virt-manager-wofi.git
cd virt-manager-wofi
./install.sh
```

No usa root. Instala el comando `~/.local/bin/wofi-virt` (enlace a esta carpeta: no la muevas sin volver a correr `./install.sh`; para actualizar, `git pull && ./install.sh`), el acceso del menú **Máquinas virtuales (wofi)**, los íconos, el atajo **Meta+Shift+V**, que queda activo al toque, sin cerrar la sesión, y una regla de ventana de KWin que mantiene maximizadas las ventanas de las VMs (solo esas; tus otras reglas no se tocan). Para otro atajo: `WOFI_VIRT_SHORTCUT=Meta+Alt+V ./install.sh`.

- **Sway:** `bindsym $mod+Shift+v exec ~/.local/bin/wofi-virt`
- **Hyprland:** `bind = SUPER SHIFT, V, exec, ~/.local/bin/wofi-virt`

### kitty

El SSH se abre en una pestaña de la kitty abierta con el socket de control remoto : `allow_remote_control socket-only` en `kitty.conf` y `kitty --listen-on unix:/tmp/mykitty`. Si no hay ninguna, abre una ventana nueva.

## Uso

| Comando | Qué hace |
|---|---|
| `wofi-virt` | El menú: clic en una VM la inicia y abre su consola |
| `wofi-virt --panel [vm]` | Panel de control (sin VM, primero la elegís) |
| `wofi-virt --console vm` | La inicia si hace falta y abre su consola |
| `wofi-virt --ssh vm` | SSH a la VM, iniciándola si hace falta |
| `wofi-virt --list` | Imprime la lista, sin wofi |

## Configuración

En `~/.config/wofi-virt/config` ([ejemplo](config.example)). Cada opción se puede pisar con una variable `WOFI_VIRT_<OPCIÓN>`.

| Opción | Por defecto | Para qué |
|---|---|---|
| `URI` | `qemu:///system` | Conexión de libvirt (`qemu:///session` para las VMs de tu usuario) |
| `ICONS` | `img` | Íconos de los sistemas: `img`, `emoji` (🐧 🪟 🍎) o `none` |
| `ICON_SIZE` | `28` | Tamaño de los íconos en píxeles |
| `KITTY_SOCKET` | `unix:/tmp/mykitty` | Socket de control remoto de kitty |
| `OPEN_IN` | `tab` | SSH en una pestaña (`tab`) o en una ventana nueva (`window`) |
| `SSH_USER` | vacío | Usuario de SSH para todas (vacío: el de `~/.ssh/config` o el tuyo) |
| `SSH_OPTS` | `-o StrictHostKeyChecking=accept-new` | Opciones de ssh para todas |
| `SSH.<vm>` | — | SSH de una VM: `usuario`, `usuario@host` y opciones, p. ej. `SSH.alpinelinux_WWW=root -p 2222` |
| `BOOT_WAIT` | `90` | Segundos que espera la IP y el puerto al iniciar una VM para SSH |

La IP sale de los leases de DHCP de libvirt, de la tabla ARP o de qemu-guest-agent, en ese orden. Con una red puenteada (bridge) sin agente no hay IP: poné el host en `SSH.<vm>`.

## Cómo funciona

```
 Meta+Shift+V ──▶ wofi-virt ──▶ wofi ──▶ virsh start ──▶ virt-manager --show-domain-console
                     │                      │
                     │                      └─ panel ──▶ kitty @ launch ──▶ ssh usuario@IP
                     └── virsh list / dumpxml / domifaddr   (estado, sistema, IP)
```

## Desarrollo

```bash
python3 -m unittest discover -s tests -v
```

Las pruebas usan un `HOME` temporal y comandos falsos (`virsh`, `wofi`, `kitty`, `virt-manager`…): no tocan tus VMs. El CI de GitHub Actions corre además `shellcheck` y `desktop-file-validate`. Los cambios de cada versión están en [CHANGELOG.md](CHANGELOG.md); al empujar un tag `wv-AAAAMM-vN.N.N`, el CI crea el release con esas notas.

## Desinstalar

```bash
./install.sh --uninstall
```

Saca el comando, el acceso, los íconos, el atajo y la regla de KWin. Deja `~/.config/wofi-virt`.

## Licencia

[MIT](LICENSE) © 2026 Alvaro Fimpel. Proyecto independiente, sin relación con Red Hat ni con el proyecto virt-manager. Los íconos de los sistemas son dibujos propios y simples, sin los logos oficiales.
