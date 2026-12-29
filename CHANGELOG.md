# Cambios

Las versiones se llaman `wv-AAAAMM-vN.N.N` (año, mes y versión).

## wv-202612-v4.1.0

- **Masivo: ¿necesita root?** Si el comando lo escribís (no es un botón propio), el masivo pregunta si necesita root; si es así, lleva `sudo` delante en las VMs que no entran como root (y no lo duplica si ya empieza con `sudo`). Por línea de comandos: `wofi-virt --do ssh-batch vm 'comando' '' sudo`.
- **Masivo: los últimos 10 comandos.** Los comandos que escribís quedan en el menú del masivo, debajo de los botones propios, marcados con 🕘 y con lo que respondiste de root (🔒 con sudo, ▶ tal cual); elegido uno, no vuelve a preguntar. El más reciente va primero y no se repiten. Se guardan en `~/.local/state/wofi-virt/masivo`.
- **Ventanas en la pantalla más grande.** La consola y los detalles de las VMs se abren maximizados en la pantalla más grande, aunque el foco esté en otra. Se cambia en Config → Ventanas (`SCREEN`): la más grande, la que tiene el foco o una pantalla en particular.
- **Arreglo: la consola sin teclado.** Abierta desde el lanzador, la consola (se notaba en las VMs Windows) no recibía el teclado: el script de KWin le devolvía el foco en un bucle durante 5 s y el visor SPICE nunca lo terminaba de tomar. Ahora la activa una sola vez, cuando ya está lista.

## wv-202612-v4.0.0

- **Masivo por SSH (VMs Linux):** nueva entrada en el menú de wofi, `⇶  Masivo por SSH`: pregunta el comando (un botón propio, con su sudo si no sos root, o lo que escribas) y las VMs (todas las Linux con SSH, o una). Corren una detrás de la otra en una sola pestaña de kitty: cada una se prende si está apagada (sin abrir virt-manager), espera el SSH, corre el comando y, si la prendió el masivo, se apaga antes de pasar a la siguiente. Si una falla sigue con las demás; si todas salen bien la pestaña se cierra sola, si no queda el resumen de las que fallaron. Para una VM en la terminal donde estás: `wofi-virt --do ssh-batch vm 'comando'` (o `'' <n>` para el botón n). Cada comando queda en `ssh.log` con su código.
- **Logs con lock:** `ssh.log` y `wofi-virt.log` se escriben con un lock de archivo, así dos procesos a la vez (menú, panel, vigilantes) no se pisan las líneas.

## wv-202612-v3.0.0

- **El botón SSH pasa al grupo SSH:** sale de Acciones y va en la pestaña General, que queda en dos columnas iguales: a la izquierda usuario, consola y espera; a la derecha un botón **SSH** grande. Solo aparece con la VM prendida.
- **Botones propios por SSH (VMs Linux):** en Config, el grupo «Botones por SSH» arma una lista de comandos, cada uno con sus casillas **sudo** y **Cerrar TTY** (desmarcada: la salida queda a la vista hasta una tecla; marcada: la pestaña se cierra sola al terminar bien, y si falla queda el error); se agregan los que quieras y se sacan con la papelera. Salen en Extras, en la fila «Por SSH», junto a Apagar y Reiniciar (TTY), en filas de tres, y corren igual que el Comando: en kitty, con la salida a la vista y solo con la clave andando. El `sudo` se agrega solo si el usuario del SSH no es root. En el config van como `BUTTON.<n>=sudo,close|comando` (las marcas que tenga; ninguna: `BUTTON.<n>=|comando`), y por línea de comandos: `wofi-virt --do ssh-custom vm <n>`.
- **`clear` antes del SSH:** la sesión, Comando, Apagar / Reiniciar por TTY, los botones propios y «Enviar clave SSH» limpian la pantalla de la pestaña de kitty antes de correr el `ssh`.
- **Logs:** dos archivos en la raíz del repo (fuera de git, `*.log` en `.gitignore`): `ssh.log`, con cada línea de comando que va por SSH (sesión, Comando, Apagar / Reiniciar por TTY y botones propios), la VM y, al terminar, su código de salida; y `wofi-virt.log`, el general, con las acciones, los avisos y los errores. Guardan un día: cada vez que se escribe se descarta lo más viejo. Se cambia en Config → Logs (`LOG_DAYS`; 0: sin logs).

## wv-202612-v2.4.0

- **Botones de energía al lado de «Abrir»:** apagar (ACPI), reiniciar, pausar / reanudar y forzar el apagado pasan a botones cuadrados de color, solo con ícono y tooltip (rojo, naranja, amarillo / verde, bordó), a la derecha de «Abrir»; forzar sigue pidiendo confirmación. Salen del grupo Acciones, que queda con abrir en virt-manager, SSH, copiar la IP y detalles. «Iniciar y abrir» (la VM apagada o pausada) también va en verde.
- **El encabezado ya no corta el panel:** un subtítulo largo (por ejemplo, «✗ pide contraseña: enviá la clave (Extras)») baja de renglón en vez de ensanchar el detalle, que con 1200 px de ancho mostraba scroll horizontal y cortaba los botones de la derecha.

## wv-202612-v2.3.0

- **El SSH nunca entra a la PC anfitriona:** el agente de la VM informa también su loopback (`lo 127.0.0.1`), y si el lease y el ARP venían vacíos, el SSH iba a `127.0.0.1`, o sea a esta PC (y con tu clave entraba directo). Ahora se descartan localhost (127.x), las link-local y cualquier IP de esta PC, se toma la primera IP de verdad de la VM, y no se conecta si la IP fija o el host del usuario SSH (`root@localhost`, el nombre de la PC…) apuntan a esta PC.
- **El SSH espera a que la VM atienda el puerto:** antes solo esperaba si la arrancaba el propio SSH; con «virt-manager + SSH» (que la arranca antes) o si la habías iniciado un momento antes, conectaba en el acto, con sshd todavía sin levantar (y el lease de la vez anterior da la IP al instante). Ahora espera siempre, hasta la espera de la VM o la global, con aviso; si ya atiende, conecta sin demora.
- **«Enviar clave SSH» con OpenSSH ≥ 9.8:** `PerSourcePenalties` corta un rato las conexiones de tu IP después de varios logins fallidos, y `ssh-copy-id` terminaba en `Connection reset by peer` antes de pedir la contraseña. Ahora hace hasta dos intentos, con 20 s de espera entre uno y otro (`WOFI_VIRT_COPY_RETRY`).
- **bash en vez de zsh:** el SSH, «Enviar clave SSH» y el shell que queda si algo falla corren en `bash -i` (PATH y alias de `.bashrc`). Ya no hace falta zsh.
- **«Red y arranque»:** la IP sale del grupo SSH y va debajo de Acciones, junto con «Iniciarla al arrancar el equipo» (antes, «Con el equipo»). El campo muestra la IP: la fija sola, o la que tiene con «(dhcp)»; una IP sin «(dhcp)» queda fija, vacía o con «(dhcp)» vuelve a automática, y no acepta localhost ni IPs de esta PC.
- **Grupo SSH en dos pestañas:** **General** (usuario, IP fija, consola, espera) y **Extras**: mientras la clave no entra, enviarla y comprobarla; cuando entra, eso se oculta y aparecen el comando, apagar y reiniciar. El estado de la clave pasa al encabezado, junto a la IP: «✓ entra sin contraseña».
- **Comando por SSH y apagar / reiniciar desde adentro:** con la clave andando, Extras suma un campo para correr un comando (en kitty, con la salida y el código a la vista) y los botones **Apagar (TTY)** y **Reiniciar (TTY)** (`poweroff` / `reboot` por SSH; en macOS, `shutdown -h now` / `-r now`; con `sudo` si no es root; apagar pide confirmación). Usan `BatchMode=yes`: solo con la clave. También desde la línea de comandos: `--do ssh-cmd vm 'comando'`, `--do ssh-poweroff vm`, `--do ssh-reboot vm`.
- **Clave SSH también en macOS:** «Enviar clave SSH» y los Extras andan en VMs macOS (con el Ingreso remoto activado), no solo en Linux.
- **Consola y espera por VM:** en el grupo SSH, un selector de consola (la de la VM, bash, sh o ash; `SHELL.<vm>`) y la espera al iniciarla para SSH (`WAIT.<vm>`; en 0, la global `BOOT_WAIT`).
- **Panel maximizado en pantallas chicas:** se abre de 1200×960, para que se vea casi todo sin scroll, y con más VMs de las que entran en la lista se estira hasta que entren todas (tope: el alto de la pantalla; solo crece); en una de Full HD (1920×1080 lógicos, ya con la escala) o menor se abre maximizado; si lo pasás a un monitor más grande, vuelve a su tamaño.
- **La prueba de la clave espera el SSH:** recién arrancada la VM, probaba antes de que levantara sshd y daba un falso «✗ pide contraseña» (que encima quedaba guardado). Ahora espera el puerto (la espera de la VM o la global) y recién ahí prueba; «✗ pide contraseña» es solo si el servidor rechaza la clave (`Permission denied`). Si no atiende o corta la conexión, dice «el SSH no atiende» y no lo guarda.
- **El panel prueba la clave una vez por VM:** antes lo hacía cada vez que mostraba la VM, y cada prueba fallida sumaba penalidad. El botón ↻ la vuelve a probar, y enviar la clave borra el resultado guardado.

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
