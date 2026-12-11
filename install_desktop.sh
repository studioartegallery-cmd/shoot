#!/usr/bin/env bash
# 1.0
# Puts Shoot in the application menu with its icon (Phase 9). No sudo: everything goes into ~/.local/share.
#   ./install_desktop.sh            install (or update after the project folder was moved)
#   ./install_desktop.sh --remove   take it out again
# The menu entry starts run.sh of this folder, so the folder must stay where it is (run the script again if it moves).
here="$(dirname "$(readlink -f "$0")")"
data="${XDG_DATA_HOME:-$HOME/.local/share}"
apps="$data/applications"
desktop="$apps/shoot.desktop"
sizes="32 48 64 128 256 512"

if [ "$1" = "--remove" ]; then
    rm -f "$desktop"
    for s in $sizes; do rm -f "$data/icons/hicolor/${s}x${s}/apps/shoot.png"; done
    command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$apps" >/dev/null 2>&1
    command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -q -t -f "$data/icons/hicolor" >/dev/null 2>&1
    echo "Shoot! removed from the menu."
    exit 0
fi

[ -x "$here/run.sh" ] || { echo "run.sh not found next to this script" >&2; exit 1; }
for s in $sizes; do
    [ -f "$here/assets/shoot-$s.png" ] || { echo "missing $here/assets/shoot-$s.png" >&2; exit 1; }
done
mkdir -p "$apps"
for s in $sizes; do
    mkdir -p "$data/icons/hicolor/${s}x${s}/apps"
    cp "$here/assets/shoot-$s.png" "$data/icons/hicolor/${s}x${s}/apps/shoot.png"
done
cat > "$desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Version=1.0
Name=Shoot!
GenericName=Tethered shooting
Comment=Live view and shooting for the Canon EOS R5 Mark II over USB
Exec="$here/run.sh"
Path=$here
Icon=shoot
Terminal=false
Categories=Graphics;Photography;
StartupWMClass=Shoot
DESKTOP
chmod 644 "$desktop"
command -v desktop-file-validate >/dev/null 2>&1 && desktop-file-validate "$desktop"
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$apps" >/dev/null 2>&1
command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -q -t -f "$data/icons/hicolor" >/dev/null 2>&1
echo "Shoot! is in the application menu ($desktop)."
