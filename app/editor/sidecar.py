# 1.4
"""The .sht file (spec chapter 7): all edits and the history of one photo, as JSON. The photo is never touched. No Qt.
The "raw" entry of the file names the photo, also when it is a JPEG, PNG, WebP or TIFF."""

import copy
import hashlib
import json
import logging
import os
import shutil
from datetime import datetime
from pathlib import Path

from app.editor import VERSION, coloreq, levels

log = logging.getLogger("shoot.editor")

EXTENSION = ".sht"
# 2: a file that uses a card profile; 3: one that uses RGB levels or the colour equalizer; all others stay 1
FORMAT, FORMAT_VERSION = "shoot-edit", 3
RAW_SUFFIXES = (".cr3", ".cr2", ".crw", ".dng", ".nef", ".arw", ".raf", ".orf", ".rw2", ".pef")
IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff")


class SidecarError(Exception):
    pass


def path_for(raw_path):
    """photo.CR3 -> photo.sht. A JPEG, PNG, WebP or TIFF keeps its ending (photo.jpg.sht): a RAW of the same name may lie next
    to it, as with a camera that saves both."""
    path = Path(raw_path)
    if path.suffix.lower() in IMAGE_SUFFIXES:
        return path.with_name(path.name + EXTENSION)
    return path.with_suffix(EXTENSION)


def file_filter():
    """For the Open dialogs."""
    patterns = " ".join(f"*{s} *{s.upper()}" for s in RAW_SUFFIXES + IMAGE_SUFFIXES + (EXTENSION,))
    return f"Photos and edit files ({patterns});;All files (*)"


def is_sidecar(path):
    return Path(path).suffix.lower() == EXTENSION


def fingerprint(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def read(path):
    """The file as a dictionary. Raises SidecarError with a sentence for the user."""
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("format") != FORMAT:
            raise ValueError("it is not a Shoot edit file")
        if not isinstance(data.get("format_version"), int) or data["format_version"] > FORMAT_VERSION:
            raise ValueError("it was written by a newer version of Shoot")
        if not isinstance(data.get("edits"), dict) or not isinstance(data.get("raw"), dict):
            raise ValueError("parts of it are missing")
    except (OSError, UnicodeDecodeError, ValueError) as e:
        raise SidecarError(f"The edit file {path.name} cannot be read ({e}).") from e
    return data


def find_raw(sht_path, data=None):
    """The RAW file that belongs to a .sht: next to it (the recorded name, then the same name with a RAW ending),
    otherwise the place the .sht remembers. None when it is nowhere."""
    sht_path = Path(sht_path)
    raw = (data or {}).get("raw") or {}
    name = raw.get("name") if isinstance(raw.get("name"), str) else None
    if name and (raw.get("renamed") or sht_path.stem in (Path(name).stem, Path(name).name)) and (sht_path.parent / Path(name).name).is_file():
        return sht_path.parent / Path(name).name
    try:
        for entry in sorted(sht_path.parent.iterdir()):
            suffix = entry.suffix.lower()
            if (((entry.stem == sht_path.stem and suffix in RAW_SUFFIXES)
                    or (entry.name == sht_path.stem and suffix in IMAGE_SUFFIXES)) and entry.is_file()):
                return entry
    except OSError:
        pass
    remembered = raw.get("path")
    if isinstance(remembered, str) and Path(remembered).is_file():
        return Path(remembered)
    return None


def raw_record(raw_path, sht_path, sha256=None):
    raw_path = Path(raw_path)
    record = {"name": raw_path.name, "size": raw_path.stat().st_size, "sha256": sha256 or fingerprint(raw_path)}
    if raw_path.parent.resolve() != Path(sht_path).parent.resolve():
        record["path"] = str(raw_path.resolve())
    if Path(sht_path).name != path_for(raw_path).name:
        record["renamed"] = True          # "Save As": the edit file is not named after its photo
    return record


def matches(data, size, sha256):
    raw = data.get("raw") or {}
    return raw.get("size") == size and raw.get("sha256") == sha256


def document(raw, edits, history, last_export, created=None):
    now = datetime.now().isoformat(timespec="seconds")
    steps = history.get("steps", []) if isinstance(history, dict) else []
    used = [edits] + [s.get("edits") or {} for s in steps]
    version = 2 if any(e.get("card") for e in used) else 1
    if any(e.get("levels") and levels.active(e["levels"]) or e.get("coloreq") and coloreq.active(e["coloreq"])
           for e in used):
        version = FORMAT_VERSION
    return {"format": FORMAT, "format_version": version, "shoot_version": VERSION, "raw": raw,
            "created": created or now, "modified": now, "edits": copy.deepcopy(edits), "history": history,
            "last_export": copy.deepcopy(last_export)}


def write(path, data, keep_damaged=False):
    """Safe writing: a temporary file, then a rename. keep_damaged: the file that is there could not be read; a copy of
    it is kept as <name>.sht.damaged. Raises SidecarError."""
    path = Path(path)
    tmp = path.with_name(f".{path.name}.tmp")
    try:
        if keep_damaged and path.exists():
            shutil.copy2(path, path.with_name(path.name + ".damaged"))
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1, ensure_ascii=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except OSError as e:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise SidecarError(f"{path.name} could not be saved: {e.strerror or e}") from e
    log.info("saved %s", path)
