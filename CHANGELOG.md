# Cambios

Las versiones se llaman `wv-AAAAMM-vN.N.N` (año, mes y versión).

## wv-202612-v2.2.0

- **Panel en pestañas:** **VM** (lo de antes), **Config** y **Acerca de**.
- **Config:** todas las opciones globales en un formulario agrupado (Conexión, Menú, Terminal, SSH), con Predeterminados / Restablecer / Aplicar como en Preferencias del sistema. Guarda en el config sin tocar los comentarios y se aplica al toque; las que pisa una variable `WOFI_VIRT_*` aparecen deshabilitadas.
- **Acerca de**, como el de KDE: versión, autor, componentes con sus versiones (Python, Qt, PySide6, libvirt, virt-manager, wofi, kitty, Plasma) y licencia.
- **SSH activable por VM:** el bloque SSH del panel es un grupo que se activa o desactiva (`USE_SSH.<vm>`); por defecto activado, salvo en Windows. Desactivado, ni el menú ni el panel ofrecen SSH para esa VM, y `--ssh` avisa en vez de conectar.
- **«virt-manager» en vez de «consola»:** el menú y el panel nombran la ventana como lo que es: `→  virt-manager + SSH`, «Abrir en virt-manager», «Iniciar (virt-manager minimizado)».
- **Archivo `VERSION`:** la versión está ahí; el código la lee y el CI verifica que el tag coincida.

## wv-202612-v2.0.0

Versión mayor: el panel de control deja de ser un menú de wofi y pasa a ser una ventana, y elegir una VM ya no abre siempre lo mismo.

- **Panel de control en una ventana Qt** (estilo, colores e íconos de KDE Plasma), en vez del menú de wofi: las VMs a la izquierda y, para la elegida, acciones según su estado, SSH, snapshots e inicio automático. Se abre desde `⚙  Panel de control` o con `wofi-virt --panel [vm]`; necesita PySide6.
- **Qué abrir por defecto, por VM:** checkboxes en el panel para abrir la consola al frente (si no, minimizada) y/o el SSH al elegirla en el menú. Se guarda como `OPEN.<vm>` en el config.
- **El menú muestra qué abre cada VM** al final de su línea: `→  consola`, `→  consola + SSH`, `→  SSH` o `→  SSH + consola minimizada` (si la tiene que iniciar).
- **Abrir desde el panel:** botón en la cabecera y doble clic (o Enter) en la lista, igual que desde el menú.
- **Enviar clave SSH (VMs Linux):** `ssh-copy-id` en kitty, creando la clave si no hay; el panel muestra si el SSH ya entra sin contraseña. Opción `SSH_KEY`.
- **IP fija por VM** (`IP.<vm>`, campo en el panel): para las VMs con IP fija configurada adentro, que libvirt no ve en su DHCP. El SSH, la clave, la lista y «Copiar IP» la usan directo.
- **IP por la placa de red virtual:** si libvirt no la sabe (IP fija adentro de la VM, sin agente), busca la MAC de cada placa en los vecinos del host (`ip neigh` del bridge) y, si hace falta, barre la subred del bridge para que aparezca. En el panel, «Buscar en la red» la muestra.
- **Al cerrar el SSH se cierra la pestaña**, salga como salga (exit, la VM que se reinicia o se apaga). Solo queda abierta, con el error y hasta una tecla, si ssh no llegó a conectar.
- **Al apagarse la VM, se cierran su consola y su SSH** (activado por defecto; checkbox en el panel, `CLOSE.<vm>=no` para no hacerlo). Si no queda ninguna otra ventana de virt-manager abierta, cierra también virt-manager: al abrirlas queda un vigilante liviano, `wofi-virt --watch vm`, uno por VM.
- **Arreglo:** las VMs con título propio (el `<title>` que se pone en virt-manager) no se maximizaban, minimizaban ni cerraban, porque virt-manager titula su ventana con ese título y no con el nombre. Ahora se reconocen por los dos.
- `wofi-virt --open vm` y `wofi-virt --do <acción> vm`, que usa el panel para correr cada acción en segundo plano.

## wv-202612-v1.2.0

- **Siempre con su ventana, nunca suelta:** al iniciar o reanudar una VM desde el lanzador, su consola de virt-manager se abre siempre, maximizada: al frente si la elegiste en el menú, minimizada al iniciarla para SSH o con «Iniciar con la consola minimizada» (antes «Iniciar sin consola»). Si ya estaba abierta, la trae al frente o la deja minimizada.
- **Regla de ventana de KWin:** `install.sh` agrega una regla que fuerza maximizadas las ventanas de las VMs (consola y detalles), sin tocar tus otras reglas; `--uninstall` la saca. El minimizado y el foco los maneja un script de KWin que se descarga solo.

## wv-202612-v1.0.0

- **Menú de VMs:** las máquinas de libvirt en wofi, con el ícono de su sistema (Linux, Windows, macOS u otro) y su estado (`●` corriendo con su IP, `‖` pausada). Al elegir una, la inicia o la reanuda y abre su consola en virt-manager.
- **Panel de control:** SSH en kitty (si está apagada, la inicia y espera la IP y el puerto), copiar IP, apagar, reiniciar, pausar, forzar apagado, snapshots (crear, volver, borrar), inicio automático y detalles en virt-manager.
- **Atajo Meta+Shift+V** en KDE Plasma, registrado por `install.sh` sin cerrar la sesión.
