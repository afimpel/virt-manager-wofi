# Prompt: un lanzador de máquinas virtuales a tu medida

Copiá todo lo que está debajo de la línea y pegalo en un asistente de IA que pueda ejecutar comandos en tu PC, por ejemplo [Claude Code](https://claude.com/claude-code). Primero te pregunta en qué menú querés ver las VMs, con qué abrir su pantalla, en qué terminal el SSH y cómo querés abrirlo; después lo arma.

Si usás wofi, virt-manager y kitty no hace falta: instalá directamente [este proyecto](README.md#instalación).

---

Quiero un **lanzador de máquinas virtuales de libvirt** para mi PC con Linux: un menú con todas mis VMs, cada una con el ícono de su sistema (Linux, Windows, macOS), que al elegir una la inicie si está apagada y abra su pantalla, más un panel de control con SSH, apagado y snapshots. Trabajá en español.

Tomá como referencia https://github.com/afimpel/virt-manager-wofi (wofi, virt-manager, kitty y Python sin dependencias, licencia MIT). Cloná el repo, leelo y adaptalo: no empieces de cero. Si lo publicás, conservá el aviso de licencia.

## 1. Antes de preguntar, mirá mi PC

Sin instalar ni cambiar nada: distro, escritorio o compositor, Wayland o X11, shell, qué terminales, menús y visores de VMs tengo instalados (virt-manager, virt-viewer, remote-viewer), si mi usuario está en el grupo `libvirt` y qué VMs hay en `qemu:///system` y en `qemu:///session`.

## 2. Preguntame

Todo junto y una sola vez, con opciones. Mostrá primero lo que ya tengo instalado y marcá cuál recomendás para mi escritorio.

1. **Visualizador: ¿en qué menú veo la lista?**
   - wofi, rofi, fuzzel, KRunner, `fzf` dentro de la terminal, un diálogo (`kdialog`, `zenity`) u otro.
   - Decime cuáles muestran imágenes (para el ícono del sistema) y cuáles solo texto: en esos, emoji (🐧 🪟 🍎).
   - Descartá los que no andan en mi escritorio: por ejemplo, wofi y fuzzel necesitan `wlr-layer-shell`, que GNOME no tiene.
2. **Pantalla de la VM: ¿con qué se abre?** La consola de virt-manager, `virt-viewer` o `remote-viewer` (SPICE/VNC).
3. **Terminal para el SSH:** kitty, WezTerm, Konsole, GNOME Terminal, Ghostty, Alacritty, foot, tmux u otra.
   - **3.2. ¿Ventana o pestaña?** Si se abre en una pestaña de la terminal que ya tengo (por defecto, si se puede) o en una ventana nueva.
4. **Cómo abrirlo:** un atajo de teclado (¿cuál?, fijate antes que esté libre), el menú de aplicaciones, un ícono en el panel, un comando o varios de estos.
5. **Panel de control:** si lo quiero como ventana (Qt para KDE, GTK para GNOME) o dentro del menú, qué opciones (SSH, copiar IP, apagar, reiniciar, pausar, forzar apagado, snapshots, inicio automático, detalles), qué se abre por defecto al elegir cada VM (consola, SSH) y con qué usuario entro por SSH; en las Linux, si quiero enviarles mi clave SSH.

No sigas sin mis respuestas. Si una combinación no funciona o pierde algo, decímelo y proponé la más cercana.

## 3. Cómo quiero que funcione

- Las que están corriendo primero, marcadas y con su IP; las pausadas, marcadas aparte.
- Al elegir una: si está apagada, que la inicie; si está pausada, que la reanude; y que abra su pantalla.
- En el panel, solo las opciones que tienen sentido según el estado de la VM.
- SSH a una VM apagada: que la inicie, espere a que tenga IP y a que atienda el puerto, y recién ahí conecte.
- Lo que no tiene vuelta atrás (forzar el apagado, volver a un snapshot, borrarlo), con confirmación.
- Los errores, en una notificación: al abrirlo con un atajo no hay terminal donde verlos.

## 4. Cómo trabajar

1. **Sin root**, salvo para instalar un paquete que falte, y pidiéndome permiso.
2. **No toques mis VMs para probar:** nada de iniciarlas, apagarlas ni crearles snapshots. Las pruebas, con un `virsh` falso.
3. **No pises mi configuración:** antes de cambiar los atajos o la config de la terminal, hacé una copia y mostrame qué agregás.
4. **Probalo de verdad:** el listado con mis VMs reales, y el resto pidiéndome que lo pruebe yo. El atajo también: ejecutar el comando no prueba la tecla.
5. **Datos de mi PC fuera del código:** van en `~/.config/<proyecto>/config`, y el repo lleva un `config.example`.
6. Al final, dejalo como repo git con README, `install.sh` (repetible y con `--uninstall`) y pruebas. No lo publiques sin preguntarme.

## Lo que ya sabemos (problemas reales del proyecto de referencia)

- **virsh traducido:** los estados y los errores vienen en el idioma del sistema. Corré `virsh` con `LC_ALL=C` y pedí las listas con `--name --state-running` / `--state-paused`, en vez de leer la tabla.
- **Sistema de la VM:** virt-manager guarda el id de libosinfo en `<metadata>` (`http://microsoft.com/win/…`, `http://debian.org/…`). Si no hay, adiviná por el nombre. Las de macOS (OSX-KVM y similares) suelen no tenerlo, pero llevan el dispositivo `applesmc`.
- **IP:** `virsh domifaddr` con `--source lease` (DHCP de libvirt), si no `arp`, si no `agent` (qemu-guest-agent). Con una red puenteada sin agente no hay IP: dejá configurar el host a mano.
- **IP fija:** si la VM tiene la IP configurada adentro, no está en los leases de libvirt (y en ARP solo después de que haya tráfico). Buscá la MAC de su placa (`virsh domiflist`, el bridge con `net-info`) en `ip neigh show dev <bridge>`; si no está, barré la subred del bridge con un UDP vacío a cada dirección (sin root) para que el kernel resuelva ARP. Y dejá ponerla a mano por VM, para placas macvtap.
- **Recién arrancada**, la IP llega antes que sshd: esperá a que el puerto atienda antes de abrir el SSH.
- **Íconos en wofi:** `--allow-images` y líneas `img:<ruta>:text:<texto>`. Con `-D dmenu-parse_action=true` devuelve solo el texto; igual sacale el prefijo, por las dudas.
- **PATH:** un atajo no carga el `.zshrc` ni el `.bashrc`. Abrí el SSH con un shell interactivo y, si falla, dejá la terminal abierta con el error a la vista.
- **kitty:** con `listen_on` en `kitty.conf`, kitty agrega su pid al nombre del socket; con `--listen-on` en el comando, no.
- **Atajos en KDE Plasma 6:** los atiende kglobalaccel dentro de KWin. Si los registrás por D-Bus, usá `setShortcutKeys` con el flag `SetPresent`: sin él la acción queda "ausente" y la tecla no hace nada, aunque `invokeShortcut` la lance igual. Escribir `kglobalshortcutsrc` a mano solo toma efecto al reiniciar la sesión.
- **Ventana maximizada o minimizada en Wayland:** un programa no puede cambiar la ventana de otro. En KDE Plasma: una regla de ventana en `kwinrulesrc` (agregala a `rules=` y `count=` de `[General]`, sin activar reglas ajenas, y recargá con `org.kde.KWin.reconfigure`) para forzar el maximizado, y un script de KWin por D-Bus (`org.kde.kwin.Scripting.loadScript` y `start`) que espere la ventana (`resourceClass` `virt-manager`, título `<vm> en QEMU/KVM`, traducido; ojo: si la VM tiene `<title>`, virt-manager usa ese título en vez del nombre), la minimice o la active y se descargue solo con `unloadScript`. Ojo: virt-manager la trae al frente justo después de mostrarla y la ventana recién creada no acepta el foco; hay que reintentar unos segundos. Y virt-manager es de instancia única: al probar, esperá a que el proceso anterior termine.
- **Panel en ventana:** que no se congele. Corré cada acción como proceso aparte (el mismo script con un `--do`) y las comprobaciones lentas (¿entra la clave SSH?) en un hilo. Para probar la ventana sin mostrarla, `QT_QPA_PLATFORM=offscreen` y `grab()`.
- **Clave SSH:** `ssh-copy-id` necesita una terminal para la contraseña: corrélo en la terminal elegida. Para saber si ya entra sin contraseña, `ssh -o BatchMode=yes -o ConnectTimeout=4 … true`.
- **Cerrar al apagarse:** marcá la pestaña de kitty con `--var` al abrirla y cerrala con `kitty @ close-window --match var:…`; la ventana de virt-manager, con un script de KWin (`closeWindow()`). Un vigilante por VM (con archivo de bloqueo) que mire `virsh domstate`. Para cerrar virt-manager solo si no le quedan ventanas, que el script de KWin las cuente e imprima el número con una marca única (`print()` va al journal de kwin) y leelo con `journalctl -g`.
- **Opciones globales en el panel:** al guardarlas, reemplazá la línea `CLAVE=valor` del config (sin tocar comentarios) y recalculá en el proceso lo que sale de ellas; si una variable de entorno la pisa, mostrala deshabilitada.
- **Notificaciones en Plasma:** las de urgencia `critical` suelen ignorar el tiempo de cierre.
- **Líneas largas:** el menú las corta a la derecha. Lo importante va adelante.
