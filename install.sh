#!/usr/bin/env bash
# Instala wofi-virt para tu usuario, sin root. Se puede correr las veces que haga falta.
#   ./install.sh               lanzador, acceso del menú, atajo Meta+Shift+V y regla de
#                              ventana para las VMs (KDE Plasma)
#   ./install.sh --uninstall   saca todo; deja ~/.config/wofi-virt
set -euo pipefail

REPO=$(cd "$(dirname "$(realpath "$0")")" && pwd)
BIN=$HOME/.local/bin/wofi-virt
APPS=$HOME/.local/share/applications
ICONS=$HOME/.local/share/icons/hicolor
CONFIG=${XDG_CONFIG_HOME:-$HOME/.config}/wofi-virt/config
SHORTCUT=${WOFI_VIRT_SHORTCUT:-Meta+Shift+V}

need() {
  local c faltan=()
  for c in "$@"; do command -v "$c" >/dev/null || faltan+=("$c"); done
  [ ${#faltan[@]} -eq 0 ] || { echo "Falta instalar: ${faltan[*]}" >&2; exit 1; }
}

link() {       # symlink al repo; si había un archivo propio distinto, lo guarda como .bak
  mkdir -p "$(dirname "$2")"
  if [ -e "$2" ] && [ ! -L "$2" ] && ! cmp -s "$1" "$2"; then mv "$2" "$2.bak"; echo "Guardado: $2.bak"; fi
  ln -sfn "$1" "$2"
}

# Atajo global de KDE Plasma, activo sin cerrar la sesión: se registra en kglobalaccel
# (dentro de kwin) y queda guardado en kglobalshortcutsrc como el de una aplicación.
ACCEL=(gdbus call --session --dest org.kde.kglobalaccel --object-path /kglobalaccel
       --method)
ACTION="['wofi-virt.desktop', '_launch', 'Máquinas virtuales (wofi)', 'Máquinas virtuales (wofi)']"

keycode() {    # Meta+Shift+V → código de Qt (modificadores | tecla)
  local code=0 k
  IFS=+ read -ra parts <<<"$1"
  for k in "${parts[@]}"; do
    case ${k,,} in
      meta|super) code=$((code | 0x10000000)) ;;
      ctrl)       code=$((code | 0x04000000)) ;;
      alt)        code=$((code | 0x08000000)) ;;
      shift)      code=$((code | 0x02000000)) ;;
      ?)          code=$((code | $(printf '%d' "'${k^^}"))) ;;
      *) echo "Tecla no soportada en el atajo: $k" >&2; return 1 ;;
    esac
  done
  echo "$code"
}

shortcut_set() {
  local code
  if ! gdbus introspect --session --dest org.kde.kglobalaccel --object-path /kglobalaccel >/dev/null 2>&1; then
    echo "No hay KDE Plasma (kglobalaccel): asigná el atajo $SHORTCUT a mano a $BIN"
    return
  fi
  code=$(keycode "$SHORTCUT")
  "${ACCEL[@]}" org.kde.KGlobalAccel.doRegister "$ACTION" >/dev/null
  # flags 6 = SetPresent | NoAutoloading. Sin SetPresent la acción queda "ausente" y
  # kglobalaccel ignora la tecla (aunque invokeShortcut por D-Bus la lance igual).
  "${ACCEL[@]}" org.kde.KGlobalAccel.setShortcutKeys "$ACTION" "[([$code, 0, 0, 0],)]" 6 >/dev/null
  echo "Atajo: $SHORTCUT"
}

shortcut_unset() {
  "${ACCEL[@]}" org.kde.KGlobalAccel.unregister wofi-virt.desktop _launch >/dev/null 2>&1 || true
}

# Regla de ventana de KWin para las VMs (consola y detalles de virt-manager, título
# "<vm> en QEMU/KVM"): siempre maximizadas, nunca sueltas. Las demás
# ventanas de virt-manager y las otras reglas de kwinrulesrc quedan como están.
RULE=wofi-virt-vm-windows
RULES_FILE=kwinrulesrc

rules_list() { kreadconfig6 --file "$RULES_FILE" --group General --key rules; }

rules_save() {    # $1: lista separada por comas
  local n=0
  [ -z "$1" ] || n=$(tr ',' '\n' <<<"$1" | grep -c .)
  kwriteconfig6 --file "$RULES_FILE" --group General --key rules "$1"
  kwriteconfig6 --file "$RULES_FILE" --group General --key count "$n"
}

rule_delete() {   # kwriteconfig no borra grupos enteros: se saca a mano
  local f=${XDG_CONFIG_HOME:-$HOME/.config}/$RULES_FILE
  [ -f "$f" ] && sed -i "/^\[$RULE\]\$/,/^\[/{/^\[$RULE\]\$/d;/^\[/!d}" "$f"
  return 0
}

kwin_reload() {
  gdbus call --session --dest org.kde.KWin --object-path /KWin --method org.kde.KWin.reconfigure >/dev/null 2>&1 || true
}

rule_set() {
  if ! command -v kwriteconfig6 >/dev/null; then
    echo "No hay KDE Plasma 6: las ventanas de las VMs no se fuerzan a maximizadas."
    return
  fi
  local k v
  rule_delete  # sin claves viejas de otra versión
  while IFS='=' read -r k v; do
    kwriteconfig6 --file "$RULES_FILE" --group "$RULE" --key "$k" "$v"
  done <<'EOF'
Description=wofi-virt: ventanas de VMs siempre maximizadas
wmclass=virt-manager
wmclassmatch=1
wmclasscomplete=false
title=^.+ (en|on) QEMU
titlematch=3
types=1
maximizehoriz=true
maximizehorizrule=2
maximizevert=true
maximizevertrule=2
EOF
  local list
  list=$(rules_list)
  grep -qx "$RULE" <<<"${list//,/$'\n'}" || rules_save "${list:+$list,}$RULE"
  kwin_reload
  echo "Regla de KWin: ventanas de VMs siempre maximizadas"
}

rule_unset() {
  command -v kwriteconfig6 >/dev/null || return 0
  local list
  list=$(rules_list | tr ',' '\n' | grep -vx "$RULE" | paste -sd, -)
  rules_save "$list"
  rule_delete
  kwin_reload
}

case "${1:-}" in
  "") ;;
  --uninstall)
    shortcut_unset
    rule_unset
    rm -f "$BIN" "$APPS/wofi-virt.desktop" "$ICONS"/*/apps/wofi-virt.{svg,png}
    echo "Desinstalado."
    exit ;;
  *) sed -n '2,5s/^# \{0,1\}//p' "$0"; exit 1 ;;
esac

need python3 wofi virsh virt-manager kitty bash ssh notify-send gdbus

link "$REPO/bin/wofi-virt.py" "$BIN"
mkdir -p "$APPS" "$(dirname "$CONFIG")"
install -Dm644 "$REPO/icons/wofi-virt.svg" "$ICONS/scalable/apps/wofi-virt.svg"
for s in 192 256; do
  install -Dm644 "$REPO/icons/wofi-virt-$s.png" "$ICONS/${s}x$s/apps/wofi-virt.png"
done
sed "s#@BIN@#$BIN#" "$REPO/desktop/wofi-virt.desktop.in" > "$APPS/wofi-virt.desktop"
[ -e "$CONFIG" ] || cp "$REPO/config.example" "$CONFIG"
# Que Plasma vuelva a leer los íconos y los accesos sin cerrar la sesión
gdbus emit --session --object-path /KIconLoader --signal org.kde.KIconLoader.iconChanged 0 >/dev/null 2>&1 || true
command -v kbuildsycoca6 >/dev/null && kbuildsycoca6 >/dev/null 2>&1 || true
shortcut_set
rule_set
python3 -c "import PySide6.QtWidgets" 2>/dev/null || echo "Ojo: el panel de control necesita PySide6 (sudo apt install python3-pyside6.qtwidgets)"
grep -qw libvirt <<<"$(id -nG)" || echo "Ojo: tu usuario no está en el grupo libvirt (sudo usermod -aG libvirt $USER)"

echo "Listo. Probalo con: $BIN"
echo "Opciones: $CONFIG"
