# 2.1
"""Shoot settings (spec 5.7, chapter 10; Phase 5 reading, Phase 8 dialog and saving). No Qt.

The file is ~/.config/shoot/settings.json (JSON, one object):

    destination          folder for the photos, default ~/Pictures/Canon RAW  (a leading ~ is expanded)
    editor               the editor command, default /usr/bin/darktable, or "none"
    open_after_shot      true or false, default true
    file_name_pattern    default "{date}_{time}_{counter}" (app/naming.py)                         (Phase 8)
    save_jpeg            true: a JPEG the camera makes next to the RAW is saved too (default);
                         false: only the RAW is kept (a JPEG-only shot is always saved)             (Phase 8)
    live_view_on_connect true or false, default true (used at the next start)                         (Phase 8)
    live_view_fps        30 (default) or 15                                                          (Phase 8)

load() never raises and never stops the app:
  - file missing: the defaults are used and written to the file;
  - file unreadable or not a JSON object: all defaults, a line in the log, and the file is NOT overwritten (so it can
    be corrected by hand; saving from the dialog does overwrite it, which the user asked for by pressing OK);
  - one value of the wrong kind: that value falls back to its default, with a line in the log. A value of Phase 8 that is
    missing (a file written by Phase 5) silently takes its default.
Unknown keys are ignored when reading and kept when saving.
"""

import json
import logging
import os
import shlex
import shutil
from pathlib import Path

from app import naming

log = logging.getLogger("shoot.settings")

SETTINGS_PATH = Path.home() / ".config" / "shoot" / "settings.json"
FPS_CHOICES = (30, 15)

DEFAULTS = {
    "destination": "~/Pictures/Canon RAW",
    "editor": "/usr/bin/darktable",
    "open_after_shot": True,
    "file_name_pattern": naming.DEFAULT_PATTERN,
    "save_jpeg": True,
    "live_view_on_connect": True,
    "live_view_fps": 30,
}

# editors offered in the dialog (label, command); only those that are installed are shown
EDITOR_PRESETS = [("darktable", "/usr/bin/darktable"), ("RawTherapee", "rawtherapee"), ("digiKam", "digikam"),
                  ("GIMP", "gimp"),
                  ("ART", "/var/lib/flatpak/exports/bin/us.pixls.art.ART")]      # installed as a Flatpak


def available_presets():
    """The presets whose program exists (an absolute command by its file, a bare name on the PATH)."""
    out = []
    for label, cmd in EDITOR_PRESETS:
        found = os.access(cmd, os.X_OK) if os.path.isabs(cmd) else shutil.which(cmd) is not None
        if found:
            out.append((label, cmd))
    return out


class Settings:
    """The settings as the rest of the app uses them. Build with load(), or directly in tests."""

    def __init__(self, destination=None, editor=None, open_after_shot=None, path=None, file_name_pattern=None,
                 save_jpeg=None, live_view_on_connect=None, live_view_fps=None):
        d = DEFAULTS
        self.destination = Path(str(destination if destination is not None else d["destination"])).expanduser()
        self.editor = str(editor if editor is not None else d["editor"]).strip()
        self.open_after_shot = d["open_after_shot"] if open_after_shot is None else bool(open_after_shot)
        self.file_name_pattern = d["file_name_pattern"] if file_name_pattern is None else str(file_name_pattern)
        self.save_jpeg = d["save_jpeg"] if save_jpeg is None else bool(save_jpeg)
        self.live_view_on_connect = d["live_view_on_connect"] if live_view_on_connect is None else bool(live_view_on_connect)
        self.live_view_fps = d["live_view_fps"] if live_view_fps is None else int(live_view_fps)
        self.path = path
        self.problems = []              # texts of every value that fell back to its default

    @property
    def editor_argv(self):
        """The editor command as a list for subprocess, or None when no editor is wanted ("none" or empty)."""
        if not self.editor or self.editor.lower() == "none":
            return None
        try:
            argv = shlex.split(self.editor)
        except ValueError as e:
            log.warning("settings: editor command %r cannot be read (%s), no editor", self.editor, e)
            return None
        return argv or None

    @property
    def hands_off(self):
        """True when each saved file goes to an editor."""
        return bool(self.open_after_shot and self.editor_argv)

    def to_dict(self):
        return {"destination": str(self.destination), "editor": self.editor, "open_after_shot": self.open_after_shot,
                "file_name_pattern": self.file_name_pattern, "save_jpeg": self.save_jpeg,
                "live_view_on_connect": self.live_view_on_connect, "live_view_fps": self.live_view_fps}

    def update_from(self, other):
        """Take over every value of another Settings, in place (the saver and the editor hand-off hold this object)."""
        self.destination = other.destination
        self.editor = other.editor
        self.open_after_shot = other.open_after_shot
        self.file_name_pattern = other.file_name_pattern
        self.save_jpeg = other.save_jpeg
        self.live_view_on_connect = other.live_view_on_connect
        self.live_view_fps = other.live_view_fps

    def copy(self):
        s = Settings(path=self.path)
        s.update_from(self)
        return s

    def __repr__(self):
        return f"Settings({self.to_dict()})"


def write_defaults(path):
    """Write the default settings file. Returns True if it worked."""
    try:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(DEFAULTS, indent=2) + "\n", encoding="utf-8")
        log.info("settings: wrote the default settings file %s", path)
        return True
    except OSError as e:
        log.warning("settings: cannot write %s: %s", path, e)
        return False


def save(settings, path=None):
    """Write the settings to the file (all values; unknown keys of the existing file are kept). Atomic: a temporary
    file, then a rename. Returns "" if it worked, otherwise a sentence."""
    path = Path(path or settings.path or SETTINGS_PATH)
    data = {}
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(old, dict):
            data.update(old)
    except (OSError, ValueError):
        pass
    data.update(settings.to_dict())
    tmp = path.with_name(path.name + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    except OSError as e:
        try:
            tmp.unlink()
        except OSError:
            pass
        text = f"settings could not be saved to {path}: {e}"
        log.warning("settings: %s", text)
        return text
    log.info("settings: saved %s", path)
    return ""


def load(path=SETTINGS_PATH):
    """Read the settings file. Always returns a usable Settings."""
    path = Path(path)
    s = Settings(path=path)
    if not path.exists():
        log.info("settings: %s is missing, using the defaults", path)
        write_defaults(path)
        return s
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("the file is not a JSON object")
    except (OSError, ValueError) as e:        # json.JSONDecodeError is a ValueError
        text = f"settings file {path} cannot be read ({e}), using the defaults"
        log.warning("settings: %s", text)
        s.problems.append(text)
        return s

    def problem(key, why):
        text = f"setting {key!r} {why}, using the default {DEFAULTS[key]!r}"
        log.warning("settings: %s", text)
        s.problems.append(text)

    value = data.get("destination")
    if isinstance(value, str) and value.strip():
        s.destination = Path(value.strip()).expanduser()
    else:
        problem("destination", "is missing or not a folder name" if "destination" not in data else "is not a folder name")
        s.destination = Path(DEFAULTS["destination"]).expanduser()

    value = data.get("editor")
    if isinstance(value, str) and value.strip():
        s.editor = value.strip()
    else:
        problem("editor", "is missing or not a command" if "editor" not in data else "is not a command")
        s.editor = DEFAULTS["editor"]

    value = data.get("open_after_shot")
    if isinstance(value, bool):
        s.open_after_shot = value
    else:
        problem("open_after_shot", "is missing or not true / false" if "open_after_shot" not in data
                else "is not true / false")
        s.open_after_shot = DEFAULTS["open_after_shot"]

    # Phase 8 values: missing = silently the default
    if "file_name_pattern" in data:
        ok, why = naming.validate(data["file_name_pattern"])
        if ok:
            s.file_name_pattern = data["file_name_pattern"]
        else:
            problem("file_name_pattern", f"cannot be used ({why})")
    for key in ("save_jpeg", "live_view_on_connect"):
        if key in data:
            if isinstance(data[key], bool):
                setattr(s, key, data[key])
            else:
                problem(key, "is not true / false")
    if "live_view_fps" in data:
        if data["live_view_fps"] in FPS_CHOICES and not isinstance(data["live_view_fps"], bool):
            s.live_view_fps = int(data["live_view_fps"])
        else:
            problem("live_view_fps", "is not 30 or 15")
    return s
