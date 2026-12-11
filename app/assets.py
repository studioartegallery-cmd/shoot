# 1.1
"""Where the program's pictures are (Phase 9). No Qt. The icon (a pop-art camera with a bullet) is in the project's
assets folder in several sizes: assets/shoot-<size>.png, with rounded, transparent corners."""

from pathlib import Path

ASSETS = Path(__file__).resolve().parent.parent / "assets"
ICON_SIZES = (32, 48, 64, 128, 256, 512)


def icon_file(size):
    """The icon file that is at least `size` pixels (the largest if none is), or None if the assets folder is missing."""
    files = [(s, ASSETS / f"shoot-{s}.png") for s in ICON_SIZES if (ASSETS / f"shoot-{s}.png").exists()]
    if not files:
        return None
    for s, f in files:
        if s >= size:
            return f
    return files[-1][1]


LOGO = ASSETS / "logo-560.png"      # the "Shoot!" picture for the left sidebar (rev 1.1); the app icon stays shoot-*.png


def logo_file():
    """The picture shown at the top of the left sidebar, or None if it is missing."""
    return LOGO if LOGO.exists() else None


def icon_files():
    """All icon files that exist (for a window icon with every size)."""
    return [ASSETS / f"shoot-{s}.png" for s in ICON_SIZES if (ASSETS / f"shoot-{s}.png").exists()]
