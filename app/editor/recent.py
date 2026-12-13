# 1.1
"""The last opened files (spec 3: File > Open recent), newest first, at most ten. No Qt."""

import json
import logging
import os
from pathlib import Path

from app.editor import sidecar

log = logging.getLogger("shoot.editor")

LIMIT = 10


def load(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return [Path(p) for p in data if isinstance(p, str)][:LIMIT]
    except (OSError, ValueError, TypeError):
        return []


def shown(entry):
    """The file the menu names: the photo's edit file when it has one, since opening the .sht or the RAW is the same."""
    sht = sidecar.path_for(entry)
    return sht if sht.is_file() else Path(entry)


def add(path, entry):
    entry = Path(entry)
    _write(path, [entry] + [p for p in load(path) if p != entry])


def clear(path):
    """Empty the list (File > Open recent > Clear list). The photos and their edit files are not touched."""
    _write(path, [])


def _write(path, items):
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps([str(p) for p in items[:LIMIT]], indent=1), encoding="utf-8")
        os.replace(tmp, path)
    except OSError as e:
        log.warning("cannot write %s: %s", path, e)
