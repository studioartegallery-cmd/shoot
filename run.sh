#!/usr/bin/env bash
# 3.0
# Shoot launcher. Starts the program from any folder, a terminal or the menu entry (install_desktop.sh). It checks what
# the program needs and says so in words when something is missing (in the terminal and, if notify-send exists, as a
# desktop message, because a menu entry has no terminal), lets go of the camera if GNOME grabbed it, and starts the
# program with the project's own Python (set up by install.sh).
# A file may be given (RAW, JPEG, PNG, WebP, TIFF or .sht); while a copy of this folder runs, the file is handed to it.
here="$(dirname "$(readlink -f "$0")")"
args=()
for a in "$@"; do                       # relative file names are meant from where the caller stands
    [ -e "$a" ] && a="$(realpath -- "$a")"
    args+=("$a")
done
cd "$here" || exit 1

fail() {
    echo "Shoot: $1" >&2
    command -v notify-send >/dev/null 2>&1 && notify-send -u critical -i "$here/assets/shoot-128.png" "Shoot cannot start" "$1"
    exit 1
}

[ -x .venv/bin/python ] || fail "the Python environment is missing ($here/.venv). Run ./install.sh first."
.venv/bin/python -c "
import importlib.util, sys
import gphoto2    # really imported: it also needs the system's libgphoto2
if not all(importlib.util.find_spec(m) for m in ('PySide6', 'numpy')):
    sys.exit(1)" >/dev/null 2>&1 || fail "PySide6, NumPy or gphoto2 cannot be loaded. Run ./install.sh again."

# two copies cannot share the camera: a second start hands its file to the running one and ends
if pgrep -u "$(id -u)" -f -- "-m app\.main" >/dev/null 2>&1; then
    .venv/bin/python -m app.instance "${args[@]}" && exit 0
    fail "Shoot is already running. Two copies cannot use the camera at the same time."
fi

gio mount -s gphoto2 >/dev/null 2>&1 || true      # let go of the camera if GNOME grabbed it; errors are ignored

# KDE's file window prints "No node found for item that was just removed" when its own list of a folder gets out of step:
# harmless, so that one kind of warning is left out (rules already set by the caller come after and win)
export QT_LOGGING_RULES="kf.kio.widgets.kdirmodel.warning=false${QT_LOGGING_RULES:+;$QT_LOGGING_RULES}"
exec .venv/bin/python -m app.main "${args[@]}"
