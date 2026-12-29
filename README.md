<p align="center">
  <img src="icons/wofi-virt.svg" width="128" alt="Ícono: un monitor con un botón de play y otras dos ventanas apiladas atrás">
</p>

# virt-manager-wofi

[![ci](https://github.com/afimpel/virt-manager-wofi/actions/workflows/ci.yml/badge.svg)](https://github.com/afimpel/virt-manager-wofi/actions/workflows/ci.yml)
[![release](https://img.shields.io/github/v/release/afimpel/virt-manager-wofi)](https://github.com/afimpel/virt-manager-wofi/releases)

Tus máquinas virtuales de [libvirt](https://libvirt.org) a un atajo de teclado (**Meta+Shift+V**): las elegís en [wofi](https://hg.sr.ht/~scoopta/wofi), cada una con el ícono de su sistema (🐧 Linux, Windows, macOS), y al hacer clic **se inicia y se abre su consola** en [virt-manager](https://virt-manager.org).

<p align="center">
  <img src="docs/menu.png" alt="Menú de wofi con Panel de control, Abrir virt-manager, Masivo por SSH y siete VMs de ejemplo: dos corriendo con su IP, una pausada y cuatro apagadas, cada una con el ícono de su sistema y, al final, qué abre al elegirla: virt-manager, virt-manager + SSH o SSH + virt-manager minimizado">
</p>

¿Usás otro menú, otro visor u otra terminal? Con [`prompt.md`](prompt.md), un asistente de IA te arma uno a medida: te pregunta **en qué menú** querés ver las VMs (rofi, fuzzel, fzf…), **con qué abrir su pantalla**, **en qué terminal el SSH** y **cómo abrirlo**.

## Qué hace

- **Un clic y a usarla:** si la VM está apagada la inicia, si está pausada la reanuda, y abre lo que tenga marcado en el panel: su ventana de virt-manager (al frente o minimizada) y, si querés, el SSH. Por defecto, virt-manager al frente. Cada VM muestra en el menú qué va a abrir (`→  virt-manager + SSH`).
- **Nunca sin ventana, nunca suelta:** cada vez que el lanzador inicia o reanuda una VM, su consola queda abierta, siempre maximizada en la pantalla más grande (o la que elijas en Config → Ventanas): al frente si la elegiste en el menú, minimizada si la iniciaste para entrar por SSH o con «Iniciar con la consola minimizada» (y al restaurarla aparece maximizada). En KDE Plasma lo hacen una regla de ventana de KWin, que instala `install.sh`, y un script de KWin; en otros escritorios la ventana se abre como venga.
- **Se reconoce de un vistazo:** pingüino para Linux, ventana para Windows, manzana para macOS y un monitor para el resto (BSD, etc.). Lo saca del id de libosinfo que guarda virt-manager y, si no hay, del nombre de la VM.
- **Se cierra sola:** al terminar el SSH se cierra su pestaña (si no llegó a conectar, queda el error hasta una tecla), y al apagarse la VM se cierran su consola y su SSH, y también virt-manager si no le queda otra ventana abierta (otra consola, la principal). Lo hace un vigilante liviano, uno por VM, que queda al abrirlas (`wofi-virt --watch vm`).
- **Masivo por SSH (VMs Linux):** `⇶  Masivo por SSH` en el menú pregunta el comando (uno de tus botones propios, con su sudo, o el que escribas; si lo escribís, pregunta si necesita root, y si es así le pone `sudo` delante en las VMs que no entran como root; los últimos 10 que escribiste quedan en el menú con 🕘, con su respuesta de root, en `~/.local/state/wofi-virt/masivo`) y en qué VMs: todas las Linux con el SSH activado o una. Van una detrás de la otra, en una sola pestaña de kitty: a cada una la prende si está apagada (sin abrir su ventana), espera el SSH, corre el comando y, si la prendió, la apaga (ACPI) antes de pasar a la siguiente; las que ya corrían quedan prendidas. Si una falla sigue con las demás; si todas salen bien la pestaña se cierra sola, y si no, queda el resumen de las que fallaron hasta una tecla. Para una VM en la terminal donde estás: `wofi-virt --do ssh-batch vm 'comando'` o `ssh-batch vm '' <n>` (el botón propio n); con root: `ssh-batch vm 'comando' '' sudo`.
- **Estado a la vista:** `●` corriendo (con su IP), `‖` pausada, nada si está apagada. Las que corren van primero.
- **Panel de control** (`⚙  Panel de control` o `wofi-virt --panel [vm]`): una ventana Qt con el estilo, los colores y los íconos de KDE Plasma, con tres pestañas: **VM**, **Config** y **Acerca de**. Se abre de 1200×960, para que se vea casi todo sin scroll, y si tenés más VMs de las que entran en la lista, se estira hasta que entren todas (como mucho, el alto de la pantalla); en una pantalla de Full HD (1920×1080 lógicos) o menor, maximizado, y si lo pasás a un monitor más grande vuelve a su tamaño. En **VM**, a la izquierda las VMs y, para la elegida:
  - **Abrir:** el botón de arriba, o doble clic (o Enter) en la lista, la abre igual que desde el menú.
  - **Energía**, al lado de «Abrir» (que es verde cuando dice «Iniciar y abrir»): botones de color solo con ícono (el tooltip dice qué hacen), según el estado: apagar (ACPI, rojo), reiniciar (naranja), pausar (amarillo) / reanudar (verde) y forzar el apagado (bordó, con confirmación).
  - **Acciones** según el estado: iniciar (con virt-manager al frente o minimizado), abrir en virt-manager, copiar la IP y detalles en virt-manager.
  - **Red y arranque:** la IP (fija: la IP sola; si no, la que tiene ahora con «(dhcp)»; si escribís una IP sin «(dhcp)», queda fija, y si lo vaciás, vuelve a automática; no acepta localhost ni IPs de esta PC), «Buscar en la red» (la encuentra por la MAC de su placa de red virtual) y si se inicia al arrancar el equipo.
  - **Al abrirla:** checkboxes para elegir qué se abre por defecto: virt-manager al frente (si no, minimizado) y el SSH en [kitty](https://sw.kovidgoyal.net/kitty/). Y si, al apagarse la VM, se cierran su consola y su pestaña de SSH (por defecto, sí).
  - **SSH:** un grupo que se activa o desactiva por VM (por defecto activado, salvo en Windows; desactivado, esa VM no ofrece SSH en ningún lado), con dos pestañas. **General**, en dos columnas: a la izquierda el usuario, la consola con la que entra (la de la VM, bash, sh o ash) y la espera al iniciarla (si no, la global); a la derecha, con la VM prendida, un botón **SSH** grande que lo abre en kitty. **Extras** (Linux y macOS): **Enviar clave SSH** (corre `ssh-copy-id` en kitty: pide la contraseña una vez; si no tenés clave, primero la crea; en macOS hace falta el Ingreso remoto activado) y **Comprobar**, que se ven mientras la clave no entra; con la clave andando, en su lugar, **Comando** (corre lo que escribas por SSH en kitty y deja la salida a la vista) y **Apagar (TTY)** / **Reiniciar (TTY)** (`poweroff` / `reboot` desde adentro, `shutdown -h` / `-r` en macOS, con `sudo` si el usuario no es root); en las VMs Linux, a su lado, los **botones propios** que armes en Config (un comando cada uno, con o sin `sudo`, y con **Cerrar TTY** la pestaña se cierra sola al terminar bien). Solo con la clave: nunca quedan pidiendo la contraseña del SSH. Si la clave entra, el encabezado lo dice junto a la IP: «✓ entra sin contraseña».
  - **Snapshots:** crear, volver a uno y borrar (con confirmación).

  <p align="center">
    <img src="docs/panel.png" width="49%" alt="Panel de control: lista de VMs con su ícono y estado a la izquierda; a la derecha, la VM debian13 corriendo, con «✓ entra sin contraseña» en el encabezado, el botón Abrir y a su lado los botones de color de apagar, reiniciar, pausar y forzar el apagado, las acciones, Red y arranque con la IP 192.168.122.10 (dhcp) e iniciarla al arrancar el equipo, los checkboxes de qué abrir y de cerrar al apagarse, el grupo SSH en la pestaña General con el usuario, la consola y la espera a la izquierda y el botón SSH grande a la derecha, y los snapshots">
    <img src="docs/panel-windows.png" width="49%" alt="Panel de control con la VM Windows win11 elegida: el checkbox Abrir SSH deshabilitado y el grupo SSH desactivado, como viene por defecto en Windows">
  </p>
  <p align="center">
    <img src="docs/panel-sin-clave.png" width="49%" alt="La misma VM con la clave sin instalar: el encabezado dice «✗ pide contraseña: enviá la clave (Extras)» y la pestaña Extras muestra Enviar clave SSH, Comprobar y la nota de cuándo aparecen el comando y apagar / reiniciar">
    <img src="docs/panel-extras.png" width="49%" alt="La misma VM en la pestaña Extras del grupo SSH, con la clave andando: el campo Comando con Enviar, y en la fila Por SSH Apagar (TTY), Reiniciar (TTY) y cuatro botones propios (apt update && apt upgrade, uptime, df -h, systemctl restart nginx)">
  </p>
  <p align="center">
    <img src="docs/panel-apagada.png" width="49%" alt="Una VM apagada (alpine-www): el botón «Iniciar y abrir» en verde y, en lugar de los botones de energía, las acciones para iniciarla con virt-manager al frente o minimizado">
  </p>

  Si la VM está apagada, el SSH la inicia, espera a que tenga IP y a que atienda el puerto, y recién ahí conecta.

  En **Config** están todas las opciones globales (las de la tabla de [Configuración](#configuración)), agrupadas, con **Predeterminados / Restablecer / Aplicar** como en Preferencias del sistema: se guardan en el config sin tocar tus comentarios. Si una opción la pisa una variable `WOFI_VIRT_*`, aparece deshabilitada. Al final, **Botones por SSH**: la lista de botones propios (comando y casillas **sudo** y **Cerrar TTY**, desmarcada por defecto; «Agregar botón» suma uno y la papelera lo saca), que se guardan como `BUTTON.<n>` y salen en la fila «Por SSH» de las VMs Linux. **Acerca de** es como el de las aplicaciones de KDE: versión, autor, componentes (con sus versiones) y licencia.

  <p align="center">
    <img src="docs/config.png" width="49%" alt="Pestaña Config: opciones globales agrupadas en Conexión, Menú, Terminal, SSH y Botones por SSH (cada comando con sus casillas sudo y Cerrar TTY, papelera y «Agregar botón»), con los botones Restablecer, Predeterminados y Aplicar">
    <img src="docs/about.png" width="49%" alt="Pestaña Acerca de: ícono, nombre wofi-virt, versión, descripción y las sub-pestañas Acerca de, Autor, Componentes y Licencia">
  </p>

## Requisitos

- Linux con un compositor Wayland compatible con wofi. El atajo se registra solo en KDE Plasma 6; en otros escritorios, asignalo a mano.
- `virsh`, `virt-manager`, `wofi`, `kitty`, `bash`, `ssh`, `python3` (3.9 o superior), `notify-send` y `gdbus`. Para el panel, PySide6 (Qt 6). Para copiar la IP, `wl-copy`.
- Tu usuario en el grupo `libvirt`, para usar `qemu:///system` sin contraseña.

En Debian, Parrot o Ubuntu:

```bash
sudo apt install virt-manager libvirt-clients wofi kitty bash openssh-client python3 python3-pyside6.qtwidgets libnotify-bin libglib2.0-bin wl-clipboard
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
| `wofi-virt` | El menú: clic en una VM la inicia y abre lo que tenga marcado |
| `wofi-virt --panel [vm]` | Panel de control (ventana Qt), con esa VM elegida |
| `wofi-virt --open vm` | Lo mismo que elegirla en el menú |
| `wofi-virt --console vm` | La inicia si hace falta y la abre en virt-manager |
| `wofi-virt --ssh vm` | SSH a la VM, iniciándola si hace falta |
| `wofi-virt --do acción vm [arg]` | Una acción del panel: `ssh-cmd vm 'uptime'`, `ssh-custom vm 2`, `ssh-batch vm 'apt update'`, `ssh-poweroff`, `ssh-reboot`, `shutdown`, `snapshot-create`, `copy-ip`… |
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
| `SSH_KEY` | vacío | Clave pública que envía «Enviar clave SSH» (vacío: `~/.ssh/id_ed25519.pub`, `id_ecdsa` o `id_rsa`) |
| `SSH.<vm>` | — | SSH de una VM: `usuario`, `usuario@host` y opciones, p. ej. `SSH.alpinelinux_WWW=root -p 2222` |
| `OPEN.<vm>` | `front` | Qué abre elegirla en el menú: `front`, `ssh`, `front,ssh` o `none` (se marca en el panel) |
| `IP.<vm>` | — | IP fija de la VM, si está configurada adentro: libvirt no la ve en su DHCP (se pone en el panel) |
| `CLOSE.<vm>` | sí | `no`: al apagarse esa VM, no cerrar su consola ni su SSH (se marca en el panel) |
| `USE_SSH.<vm>` | sí (no en Windows) | `yes` / `no`: SSH activado en esa VM (se marca en el panel) |
| `SHELL.<vm>` | la de la VM | Consola del SSH: `bash`, `sh` o `ash` (entra con `ssh -t … 'exec <consola> -l'`) |
| `WAIT.<vm>` | `BOOT_WAIT` | Espera al iniciar esa VM para SSH, en segundos |
| `BOOT_WAIT` | `90` | Segundos que espera la IP y el puerto al iniciar una VM para SSH |
| `BUTTON.<n>` | — | Botón propio de la fila «Por SSH» (VMs Linux): `sudo,close\|comando`, con las marcas que tenga (se arma en Config) |
| `SCREEN` | `big` | Pantalla de la consola y los detalles: `big` (la más grande), `focus` (la que tiene el foco) o el nombre de una salida (`HDMI-A-1`); si esa no está conectada, la más grande |
| `LOG_DAYS` | `1` | Días que guardan los logs `ssh.log` y `wofi-virt.log` (en la raíz del repo, fuera de git); `0`: sin logs |

**Logs**, en la raíz del repo (`*.log` está en `.gitignore`):

- `ssh.log`: cada línea de comando que va por SSH (la sesión, Comando, Apagar / Reiniciar por TTY y los botones propios), con la VM, y al terminar su código de salida.
- `wofi-virt.log`: lo general: cada acción (`--do`, `--ssh`, `--open`, el menú), los avisos y los errores.

Cada vez que se escribe, se descarta lo que tenga más de `LOG_DAYS` días.

La IP sale, en este orden, de:

1. `IP.<vm>`, si la pusiste en el panel.
2. Los leases del DHCP de libvirt, la tabla ARP o qemu-guest-agent (`virsh domifaddr`).
3. **La placa de red virtual:** la MAC de cada placa de la VM (`virsh domiflist`) en los vecinos del host en su bridge (`ip neigh show dev virbr0`). Si no está y hace falta la IP (SSH, clave, copiar IP), barre la subred del bridge con un datagrama UDP vacío a cada dirección (sin root ni ping; solo hasta /22) para que el kernel la resuelva, y vuelve a buscar.

De cualquier fuente, se descartan localhost (127.x, como la loopback que informa el agente de la VM), las link-local y las IPs de esta PC: el SSH nunca termina en la PC anfitriona. Tampoco se conecta si la IP fija o el host del usuario SSH apuntan a esta PC.

Así una VM con IP fija configurada adentro se encuentra sola si está en la red del bridge. Con placas `direct` (macvtap) el host no ve a la VM: poné su IP en el panel.

## Cómo funciona

```
 Meta+Shift+V ──▶ wofi-virt ──▶ wofi ──▶ virsh start ──▶ virt-manager --show-domain-console
                     │                      │
                     │                      └─ ssh ──▶ kitty @ launch ──▶ ssh usuario@IP
                     ├── panel (Qt) ──▶ wofi-virt --do <acción> <vm>   (en segundo plano)
                     └── virsh list / dumpxml / domifaddr   (estado, sistema, IP)
```

## Desarrollo

```bash
python3 -m unittest discover -s tests -v
```

Las pruebas usan un `HOME` temporal y comandos falsos (`virsh`, `wofi`, `kitty`, `virt-manager`…): no tocan tus VMs. La ventana del panel se arma fuera de pantalla (`QT_QPA_PLATFORM=offscreen`) si hay PySide6. El CI de GitHub Actions corre además `shellcheck` y `desktop-file-validate`. La versión está en el archivo [`VERSION`](VERSION); los cambios de cada una, en [CHANGELOG.md](CHANGELOG.md). Al empujar un tag `wv-AAAAMM-vN.N.N`, el CI verifica que coincida con `VERSION` y crea el release con esas notas.

## Desinstalar

```bash
./install.sh --uninstall
```

Saca el comando, el acceso, los íconos, el atajo y la regla de KWin. Deja `~/.config/wofi-virt`.

## Licencia

[MIT](LICENSE) © 2026 Alvaro Fimpel. Proyecto independiente, sin relación con Red Hat ni con el proyecto virt-manager. Los íconos de los sistemas son dibujos propios y simples, sin los logos oficiales.
