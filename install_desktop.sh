#!/usr/bin/env bash
# 2.0
# Puts Shoot in the application menu with its icon (Phase 9) and tells the desktop about the editor's .sht files
# (editor spec 7.5). No sudo: everything goes into ~/.local/share and ~/.config of this user.
#   ./install_desktop.sh            install (or update after the project folder was moved)
#   ./install_desktop.sh --remove   take it out again
# The menu entry starts run.sh of this folder, so the folder must stay where it is (run the script again if it moves).
# Rev 2.0: the file type "Shoot edit" (*.sht) with its icon, Shoot as the program that opens it, "Open with" for CR3 (the
# program that opens CR3 by default stays the same). The icon of .sht files is assets/sht-<size>.png when it exists,
# the program's own icon until then.
here="$(dirname "$(readlink -f "$0")")"
data="${XDG_DATA_HOME:-$HOME/.local/share}"
config="${XDG_CONFIG_HOME:-$HOME/.config}"
apps="$data/applications"
desktop="$apps/shoot.desktop"
package="$data/mime/packages/shoot-edit-type.xml"
type="application/x-shoot-edit"
type_icon="application-x-shoot-edit"
sizes="32 48 64 128 256 512"

# which program opens a file type is stored in the configuration folder: leave it alone when only the data folder is
# somebody else's (a test installing into a temporary folder)
defaults=1
[ "$data" != "$HOME/.local/share" ] && [ "$config" = "$HOME/.config" ] && defaults=0

refresh() {
    command -v update-mime-database >/dev/null 2>&1 && [ -d "$data/mime" ] && update-mime-database "$data/mime" >/dev/null 2>&1
    command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$apps" >/dev/null 2>&1
    command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -q -t -f "$data/icons/hicolor" >/dev/null 2>&1
    [ "$defaults" = 1 ] && command -v kbuildsycoca6 >/dev/null 2>&1 && kbuildsycoca6 >/dev/null 2>&1
    true
}

if [ "$1" = "--remove" ]; then
    rm -f "$desktop" "$package"
    for s in $sizes; do
        rm -f "$data/icons/hicolor/${s}x${s}/apps/shoot.png" "$data/icons/hicolor/${s}x${s}/mimetypes/$type_icon.png"
    done
    [ "$defaults" = 1 ] && [ -f "$config/mimeapps.list" ] && sed -i "\|^$type=shoot.desktop;\?$|d" "$config/mimeapps.list"
    refresh
    echo "Shoot! removed from the menu."
    exit 0
fi

[ -x "$here/run.sh" ] || { echo "run.sh not found next to this script" >&2; exit 1; }
for s in $sizes; do
    [ -f "$here/assets/shoot-$s.png" ] || { echo "missing $here/assets/shoot-$s.png" >&2; exit 1; }
done
mkdir -p "$apps" "$data/mime/packages"
for s in $sizes; do
    mkdir -p "$data/icons/hicolor/${s}x${s}/apps" "$data/icons/hicolor/${s}x${s}/mimetypes"
    cp "$here/assets/shoot-$s.png" "$data/icons/hicolor/${s}x${s}/apps/shoot.png"
    sht="$here/assets/sht-$s.png"
    [ -f "$sht" ] || sht="$here/assets/shoot-$s.png"
    cp "$sht" "$data/icons/hicolor/${s}x${s}/mimetypes/$type_icon.png"
done
cat > "$package" <<MIME
<?xml version="1.0" encoding="UTF-8"?>
<mime-info xmlns="http://www.freedesktop.org/standards/shared-mime-info">
  <mime-type type="$type">
    <comment>Shoot edit</comment>
    <icon name="$type_icon"/>
    <glob pattern="*.sht"/>
  </mime-type>
</mime-info>
MIME
cr3_before="$(xdg-mime query default image/x-canon-cr3 2>/dev/null)"
cat > "$desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Version=1.0
Name=Shoot!
GenericName=Tethered shooting
Comment=Live view and shooting for the Canon EOS R5 Mark II over USB
Exec="$here/run.sh" %f
Path=$here
Icon=shoot
Terminal=false
Categories=Graphics;Photography;
MimeType=$type;image/x-canon-cr3;
StartupWMClass=Shoot
DESKTOP
chmod 644 "$desktop"
command -v desktop-file-validate >/dev/null 2>&1 && desktop-file-validate "$desktop"
refresh
if [ "$defaults" = 1 ] && command -v xdg-mime >/dev/null 2>&1; then
    xdg-mime default shoot.desktop "$type" 2>/dev/null
    # CR3 files keep opening with the program they opened with before
    if [ -n "$cr3_before" ] && [ "$cr3_before" != shoot.desktop ]; then
        [ "$(xdg-mime query default image/x-canon-cr3)" = "$cr3_before" ] || xdg-mime default "$cr3_before" image/x-canon-cr3
    fi
fi
echo "Shoot! is in the application menu ($desktop)."
