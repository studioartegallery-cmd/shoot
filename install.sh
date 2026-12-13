#!/usr/bin/env bash
# 2.0
# Sets Shoot up. No sudo: everything goes into this folder (and the entry into your application menu).
#
#   1. libgphoto2 2.5.34 or newer, which Shoot needs (older ones cannot save the photos of some newer cameras). The
#      system's own is used if it is new enough; otherwise it is downloaded and built into .gphoto (a few minutes).
#   2. A Python environment (.venv) with the packages of requirements.txt.
#   3. lensfunpy, for the editor's lens correction. Without the lensfun development files Shoot still installs and works,
#      only without lens correction.
#   4. The entry in the application menu.
#
# What has to come from the system is installed by you first. On Fedora:
#
#   sudo dnf install gcc make pkgconf-pkg-config curl xz python3-devel python3-pyside6 python3-numpy \
#                    libusb1-devel libtool-ltdl-devel libexif-devel perl-Image-ExifTool lensfun-devel
#
# Safe to run again. If you move the folder, delete .venv and .gphoto and run it again.
here="$(dirname "$(readlink -f "$0")")"
cd "$here" || exit 1

NEEDED=2.5.34
URL="https://github.com/gphoto/libgphoto2/releases/download/v$NEEDED/libgphoto2-$NEEDED.tar.xz"
SHA256=51993f5d9bfb6b4e5925cbbe5883085791bff6f81bcacb8ffe1b783ce76d586a
LENSFUNPY_URL="https://github.com/letmaik/lensfunpy/archive/refs/tags/v1.6.1.tar.gz"
LENSFUNPY_SHA256=a7ed253458b7fa3f62e89ac8561595991fc8d3e74faa2702d259b2d27ada4107
PREFIX="$here/.gphoto"
BUILD="$here/.build"
FEDORA="sudo dnf install gcc make pkgconf-pkg-config curl xz python3-devel python3-pyside6 python3-numpy libusb1-devel libtool-ltdl-devel libexif-devel perl-Image-ExifTool lensfun-devel"

fail() {
    echo >&2
    echo "Shoot: $1" >&2
    echo "On Fedora, install this first and run ./install.sh again:" >&2
    echo "    $FEDORA" >&2
    exit 1
}

new_enough() { [ -n "$1" ] && [ "$(printf '%s\n%s\n' "$NEEDED" "$1" | sort -V | head -n 1)" = "$NEEDED" ]; }

build_libgphoto2() {
    for tool in gcc make pkg-config curl xz sha256sum; do
        command -v "$tool" >/dev/null 2>&1 || fail "'$tool' is not installed."
    done
    pkg-config --exists libusb-1.0 || fail "the libusb development files are missing (without them there is no USB)."
    mkdir -p "$BUILD" || fail "cannot make $BUILD"
    tarball="$BUILD/libgphoto2-$NEEDED.tar.xz"
    echo "Downloading libgphoto2 $NEEDED ..."
    [ -f "$tarball" ] || curl -fL -o "$tarball" "$URL" || fail "the download failed ($URL)."
    echo "$SHA256  $tarball" | sha256sum -c --quiet || { rm -f "$tarball"; fail "the downloaded file is not the expected one."; }
    rm -rf "$BUILD/libgphoto2-$NEEDED"
    tar -xf "$tarball" -C "$BUILD" || fail "cannot unpack $tarball"
    log="$BUILD/build.log"
    echo "Building libgphoto2 $NEEDED (a few minutes; details in $log) ..."
    (cd "$BUILD/libgphoto2-$NEEDED" && ./configure --prefix="$PREFIX" && make -j"$(nproc)" && make install) >"$log" 2>&1 \
        || fail "building libgphoto2 failed, see $log"
}

install_lensfunpy() {
    .venv/bin/python -c "import lensfunpy" >/dev/null 2>&1 && return 0
    # a ready-made package if there is one for this Python, otherwise built from the project's source
    .venv/bin/python -m pip install --only-binary lensfunpy --no-deps lensfunpy >/dev/null 2>&1 && return 0
    pkg-config --exists lensfun || return 1
    mkdir -p "$BUILD" || return 1
    tarball="$BUILD/lensfunpy.tar.gz"
    curl -fL -o "$tarball" "$LENSFUNPY_URL" || return 1
    echo "$LENSFUNPY_SHA256  $tarball" | sha256sum -c --quiet || return 1
    .venv/bin/python -m pip install cython setuptools || return 1
    .venv/bin/python -m pip install --no-build-isolation --no-deps "$tarball"
}

command -v python3 >/dev/null 2>&1 || fail "Python 3 is not installed."

if new_enough "$(pkg-config --modversion libgphoto2 2>/dev/null)"; then
    echo "Using the system's libgphoto2."
else
    new_enough "$(PKG_CONFIG_PATH="$PREFIX/lib/pkgconfig" pkg-config --modversion libgphoto2 2>/dev/null)" || build_libgphoto2
    export GPHOTO2_ROOT="$PREFIX"
    export PKG_CONFIG_PATH="$PREFIX/lib/pkgconfig${PKG_CONFIG_PATH:+:$PKG_CONFIG_PATH}"
fi

# --system-site-packages: PySide6 and NumPy of the system are used when they are there
[ -x .venv/bin/python ] || python3 -m venv --system-site-packages .venv || fail "the Python environment could not be made."
# python-gphoto2 is always built here, against exactly the library chosen above (a ready-made one brings its own)
.venv/bin/python -m pip install --no-binary gphoto2 --no-cache-dir --ignore-installed --no-deps "$(grep -i '^gphoto2' requirements.txt)" \
    || fail "python-gphoto2 could not be built (see above)."
.venv/bin/python -m pip install -r requirements.txt || fail "the Python packages could not be installed (see above)."
install_lensfunpy \
    || echo "Shoot: lens correction is left out. Install lensfun-devel and run ./install.sh again to add it." >&2
command -v exiftool >/dev/null 2>&1 \
    || echo "Shoot: exiftool is not installed (perl-Image-ExifTool): the editor shows no metadata." >&2
.venv/bin/python -c "
import sys, PySide6, numpy, gphoto2, rawpy, cv2, pyopencl, imagecodecs, PIL
lib = gphoto2.gp_library_version(gphoto2.GP_VERSION_SHORT)[0]
print('PySide6', PySide6.__version__, '/ NumPy', numpy.__version__, '/ libgphoto2', lib)
sys.exit(tuple(map(int, lib.split('.')[:3])) < tuple(map(int, '$NEEDED'.split('.'))))
" || fail "the packages cannot be loaded, or libgphoto2 is older than $NEEDED (see above)."

./install_desktop.sh || exit 1
rm -rf "$BUILD"
echo "Done. Start Shoot! from the application menu, or with ./run.sh"
