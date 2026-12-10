# Cambios

Las versiones se llaman `wv-AAAAMM-vN.N.N` (año, mes y versión).

## wv-202612-v1.0.0

- **Menú de VMs:** las máquinas de libvirt en wofi, con el ícono de su sistema (Linux, Windows, macOS u otro) y su estado (`●` corriendo con su IP, `‖` pausada). Al elegir una, la inicia o la reanuda y abre su consola en virt-manager.
- **Panel de control:** SSH en kitty (si está apagada, la inicia y espera la IP y el puerto), copiar IP, apagar, reiniciar, pausar, forzar apagado, snapshots (crear, volver, borrar), inicio automático y detalles en virt-manager.
- **Atajo Meta+Shift+V** en KDE Plasma, registrado por `install.sh` sin cerrar la sesión.
