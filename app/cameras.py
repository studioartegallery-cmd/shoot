# 2.1
"""Reads the camera library, app/cameras.lib (JSON). No Qt, no gphoto2.

The values are in the .lib file, not here: a camera is added or changed there (its "about" lines explain the keys).
The settings the camera reports itself (ISO, shutter, aperture, their choices ...) are not in the library.

camera_for(model) gives the entry of a model, or UNKNOWN_CAMERA. A value that is missing, "untested", "none" or of the
wrong kind switches that feature off. What could not be read is listed in PROBLEMS (the window shows it); a broken file
never stops the app.

Rev 2.0: the values moved out of this file into cameras.lib.
"""

import json
from dataclasses import dataclass
from pathlib import Path

NONE = "none"
UNTESTED = "untested"
LIB_PATH = Path(__file__).with_name("cameras.lib")


def known(value):
    return value not in (NONE, UNTESTED)


@dataclass(frozen=True)
class Camera:
    name: str
    zoom_on: object = UNTESTED
    zoom_off: object = UNTESTED
    fit_size: object = UNTESTED
    zoom_size: object = UNTESTED
    zoom_window: object = UNTESTED      # 1 / "magnification" of the file
    position_grid: object = UNTESTED
    lens_position: object = UNTESTED
    focal_length: object = UNTESTED
    keep_off: object = UNTESTED

    @property
    def can_place(self):
        """Can the AF point be sent to this camera."""
        return known(self.position_grid)

    @property
    def can_magnify(self):
        return all(known(v) for v in (self.zoom_on, self.zoom_off, self.zoom_size, self.zoom_window, self.position_grid))

    @property
    def reads_lens_position(self):
        return self.lens_position is True

    @property
    def reads_focal_length(self):
        return self.focal_length is True

    @property
    def centre(self):
        """The middle of the picture in position units, or None."""
        return (self.position_grid[0] // 2, self.position_grid[1] // 2) if self.can_place else None


UNKNOWN_CAMERA = Camera(name="unknown")


def _text(value):
    return value if isinstance(value, str) and value else None


def _number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 1 else None


def _pair(value):
    ok = isinstance(value, list) and len(value) == 2 and all(isinstance(v, int) and v > 0 for v in value)
    return tuple(value) if ok else None


def _flag(value):
    return value if isinstance(value, bool) else None


# key in the file -> (field of Camera, check that gives the value to use or None)
KEYS = {"zoom_on": ("zoom_on", _text), "zoom_off": ("zoom_off", _text), "fit_size": ("fit_size", _pair),
        "zoom_size": ("zoom_size", _pair), "magnification": ("zoom_window", _number),
        "position_grid": ("position_grid", _pair), "lens_position": ("lens_position", _flag),
        "focal_length": ("focal_length", _flag),
        "keep_off": ("keep_off", _text)}


def load(path=LIB_PATH):
    """(model name -> Camera, list of problems)."""
    try:
        entries = json.loads(Path(path).read_text(encoding="utf-8"))["cameras"]
        items = entries.items()
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        return {}, [f"{Path(path).name} cannot be read: {e}"]
    cameras, problems = {}, []
    for name, entry in items:
        if not isinstance(entry, dict):
            problems.append(f"{name}: not a list of settings")
            continue
        values = {}
        for key, (field, check) in KEYS.items():
            raw = entry.get(key, UNTESTED)
            if raw in (NONE, UNTESTED):
                values[field] = raw
                continue
            value = check(raw)
            if value is None:
                problems.append(f"{name}: '{key}' has a wrong value ({raw!r})")
                continue
            values[field] = 1.0 / value if key == "magnification" else value
        cameras[name] = Camera(name=name, **values)
    return cameras, problems


CAMERAS, PROBLEMS = load()
R5_MARK_II = CAMERAS.get("Canon EOS 5Rm2", UNKNOWN_CAMERA)     # the view starts with it until a camera is connected


def camera_for(model):
    return CAMERAS.get(model, UNKNOWN_CAMERA)
