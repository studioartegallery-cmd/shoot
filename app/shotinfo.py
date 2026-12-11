# 1.2
"""What a saved photo tells without a RAW converter (Phase 7, last shot). No Qt.

read_shot(files) looks at the files of one shot and returns a ShotInfo:
  - jpeg:      the bytes of a JPEG to show (the camera's own preview inside the CR3, or the camera's JPEG next to it);
               None if there is none. It is the camera's rendering (picture style), not the sensor data, so its
               histogram is "what the camera made of it", not the RAW histogram;
  - orientation: the EXIF orientation of the CR3 (the preview inside a CR3 is stored unrotated); 1 for a JPEG file
               (Qt rotates a JPEG by itself);
  - exposure, fnumber, iso, taken: what the camera wrote into the file for this shot (exact, also with ISO Auto).

CR3 is an ISO box file. Only the top-level boxes are walked (a seek per box, the 40 MB of picture data are never read):
  - the "moov" box holds the Canon uuid box with CMT1 (TIFF, orientation) and CMT2 (TIFF, the Exif data);
  - a top-level uuid box eaf42b5e-1c98-4b88-b9fb-b7dc406e4d16 holds the preview picture (PRVW, 1620 x 1080 JPEG).
Checked on the R5 Mark II files of 8 December 2026 (tests/17_01_analysis_shotinfo.py).

count_shots(folder) counts the shots in a day folder (distinct counters in the names, so RAW + JPEG count once).
Nothing here raises for a damaged or unknown file: the fields stay None.

Rev 1.2: the last shot is remembered across restarts. remember_shot() writes it to a small file next to the settings;
recall_shot() gives it back, or, if there is none or the photo is gone, the newest photo in the destination folder.
"""

import json
import logging
import os
import re
import struct
from datetime import datetime
from pathlib import Path

from app.capture import NAME_RE, RAW_EXTENSIONS, Saved

log = logging.getLogger("shoot.shotinfo")

CANON_UUID = bytes.fromhex("85c0b687820f11e08111f4ce462b6a48")
PREVIEW_UUID = bytes.fromhex("eaf42b5e1c984b88b9fbb7dc406e4d16")
MAX_BOX_READ = 8 * 1024 * 1024          # a preview or header box larger than this is not read
TAG_EXPOSURE, TAG_FNUMBER, TAG_ISO, TAG_TAKEN = 0x829A, 0x829D, 0x8827, 0x9003
TAG_ORIENTATION, TAG_EXIF_IFD = 0x0112, 0x8769


class ShotInfo:
    def __init__(self):
        self.jpeg = None            # bytes
        self.jpeg_name = ""         # where it came from (for the log)
        self.orientation = 1        # EXIF orientation 1..8 (only 1, 3, 6, 8 are turned)
        self.exposure = None        # (numerator, denominator) seconds
        self.fnumber = None         # float
        self.iso = None             # int
        self.taken = None           # datetime

    def shutter_text(self):
        return fmt_exposure(self.exposure)

    def aperture_text(self):
        return f"f/{self.fnumber:.1f}".replace(".0", "") if self.fnumber else ""

    def iso_text(self):
        return f"ISO {self.iso}" if self.iso else ""

    def exposure_line(self):
        """'1/15 s   f/2.5   ISO 2500', or '' when the file had none of it."""
        parts = []
        s = self.shutter_text()
        if s:
            parts.append(s + ("" if s.endswith('"') else " s"))
        for t in (self.aperture_text(), self.iso_text()):
            if t:
                parts.append(t)
        return "   ".join(parts)


def fmt_exposure(exposure):
    """Same look as the left sidebar: 1/125, 0.3", 30"."""
    if not exposure or not exposure[1] or exposure[0] <= 0:
        return ""
    t = exposure[0] / exposure[1]
    if t >= 0.3:
        return (f"{t:.1f}".rstrip("0").rstrip(".")) + '"'
    return f"1/{round(1 / t)}"


# ---------------------------------------------------------------- TIFF (Exif) reading

def _tiff_tags(data):
    """Read a TIFF block: returns {tag: value} for the tags this module needs, following the Exif IFD pointer."""
    out = {}
    try:
        if data[:2] == b"II":
            e = "<"
        elif data[:2] == b"MM":
            e = ">"
        else:
            return out
        if struct.unpack(e + "H", data[2:4])[0] != 42:
            return out
        todo, seen = [struct.unpack(e + "I", data[4:8])[0]], set()
        sizes = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1}
        while todo:
            off = todo.pop()
            if off in seen or off + 2 > len(data):
                continue
            seen.add(off)
            n = struct.unpack(e + "H", data[off:off + 2])[0]
            for i in range(min(n, 400)):
                p = off + 2 + 12 * i
                if p + 12 > len(data):
                    break
                tag, typ, count = struct.unpack(e + "HHI", data[p:p + 8])
                size = sizes.get(typ, 0) * count
                raw = data[p + 8:p + 12] if size <= 4 else data[struct.unpack(e + "I", data[p + 8:p + 12])[0]:][:size]
                if tag == TAG_EXIF_IFD and typ == 4:
                    todo.append(struct.unpack(e + "I", raw[:4])[0])
                elif tag in (TAG_EXPOSURE, TAG_FNUMBER) and typ == 5 and len(raw) >= 8:
                    out[tag] = struct.unpack(e + "II", raw[:8])
                elif tag in (TAG_ISO, TAG_ORIENTATION) and typ == 3:
                    out[tag] = struct.unpack(e + "H", raw[:2])[0]
                elif tag == TAG_TAKEN and typ == 2:
                    out[tag] = raw.split(b"\0")[0].decode("ascii", "replace")
    except (struct.error, IndexError, ValueError):
        pass
    return out


def _apply_tags(info, tags):
    if TAG_EXPOSURE in tags and tags[TAG_EXPOSURE][1]:
        info.exposure = tags[TAG_EXPOSURE]
    if TAG_FNUMBER in tags and tags[TAG_FNUMBER][1]:
        info.fnumber = tags[TAG_FNUMBER][0] / tags[TAG_FNUMBER][1]
    if tags.get(TAG_ISO):
        info.iso = tags[TAG_ISO]
    if TAG_ORIENTATION in tags:
        info.orientation = tags[TAG_ORIENTATION]
    if TAG_TAKEN in tags:
        try:
            info.taken = datetime.strptime(tags[TAG_TAKEN].strip(), "%Y:%m:%d %H:%M:%S")
        except ValueError:
            pass


# ---------------------------------------------------------------- the file types

def _boxes(f, start, end):
    """(type, payload start, payload end, header size) of the boxes between start and end."""
    pos = start
    while pos + 8 <= end:
        f.seek(pos)
        head = f.read(16)
        size, typ = struct.unpack(">I4s", head[:8])
        hs = 8
        if size == 1 and len(head) >= 16:
            size, hs = struct.unpack(">Q", head[8:16])[0], 16
        elif size == 0:
            size = end - pos
        if size < hs or pos + size > end:
            return
        yield typ, pos + hs, pos + size
        pos += size


def _read_cr3(path, info):
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        for typ, a, b in _boxes(f, 0, size):
            if typ == b"moov" and b - a <= MAX_BOX_READ:
                for t2, a2, b2 in _boxes(f, a, b):
                    if t2 != b"uuid":
                        continue
                    f.seek(a2)
                    if f.read(16) != CANON_UUID:
                        continue
                    for t3, a3, b3 in _boxes(f, a2 + 16, b2):
                        if t3 in (b"CMT1", b"CMT2"):
                            f.seek(a3)
                            _apply_tags(info, _tiff_tags(f.read(b3 - a3)))
            elif typ == b"uuid" and b - a <= MAX_BOX_READ:
                f.seek(a)
                if f.read(16) == PREVIEW_UUID:
                    body = f.read(b - a - 16)
                    start, end = body.find(b"\xff\xd8\xff"), body.rfind(b"\xff\xd9")
                    if 0 <= start < end:
                        info.jpeg = body[start:end + 2]
                        info.jpeg_name = Path(path).name + " (preview inside)"


def _read_jpeg(path, info):
    data = Path(path).read_bytes()
    if data[:2] != b"\xff\xd8":
        return
    # Exif is in an APP1 segment near the start
    pos = 2
    while pos + 4 <= len(data) and data[pos] == 0xFF and data[pos + 1] != 0xDA:
        seg = struct.unpack(">H", data[pos + 2:pos + 4])[0]
        if data[pos + 1] == 0xE1 and data[pos + 4:pos + 10] == b"Exif\0\0":
            tags = _tiff_tags(data[pos + 10:pos + 2 + seg])
            tags.pop(TAG_ORIENTATION, None)         # Qt turns a JPEG file by itself
            _apply_tags(info, tags)
            break
        pos += 2 + seg
    info.jpeg = data
    info.jpeg_name = Path(path).name


def read_shot(files):
    """ShotInfo of one shot from its files (RAW first, then a JPEG). Never raises."""
    info = ShotInfo()
    paths = [Path(f) for f in files]
    ordered = sorted(paths, key=lambda p: 0 if p.suffix.upper() in RAW_EXTENSIONS else 1)
    for p in ordered:
        try:
            ext = p.suffix.upper()
            if ext == ".CR3":
                _read_cr3(p, info)
            elif ext in (".JPG", ".JPEG") and info.jpeg is None:
                keep = (info.exposure, info.fnumber, info.iso, info.taken)
                _read_jpeg(p, info)
                if keep[0] or keep[1] or keep[2] or keep[3]:        # the CR3's own data win
                    info.exposure, info.fnumber, info.iso, info.taken = (
                        keep[0] or info.exposure, keep[1] or info.fnumber, keep[2] or info.iso, keep[3] or info.taken)
        except (OSError, struct.error, ValueError) as e:
            log.warning("shotinfo: cannot read %s: %s", p.name, e)
    return info


def count_shots(folder, regex=NAME_RE):
    """Number of shots in a day folder: the distinct counters in the file names (0 if the folder is missing). regex: the
    expression of the file name pattern in use (ShotNamer.regex), default the default pattern."""
    counters = set()
    try:
        with os.scandir(folder) as it:
            for entry in it:
                m = regex.match(entry.name)
                if m:
                    counters.add(int(m.group("counter")))
    except OSError:
        return 0
    return len(counters)


JPEG_EXTENSIONS = {".JPG", ".JPEG"}
DAY_FOLDER_RE = re.compile(r"\d{4}-\d{2}-\d{2}$")


def remember_shot(state_path, saved):
    """Write which files the last shot has. A failure is only logged."""
    data = {"files": [str(f) for f in saved.files], "raw": str(saved.raw) if saved.raw else None,
            "when": saved.when.isoformat()}
    try:
        state_path = Path(state_path)
        state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = state_path.with_name(state_path.name + ".tmp")
        tmp.write_text(json.dumps(data) + "\n", encoding="utf-8")
        os.replace(tmp, state_path)
    except OSError as e:
        log.warning("shotinfo: the last shot could not be remembered: %s", e)


def recall_shot(state_path, destination):
    """The remembered last shot as a capture.Saved, else the newest photo of the destination, else None."""
    try:
        data = json.loads(Path(state_path).read_text(encoding="utf-8"))
        files = [f for f in map(Path, data["files"]) if f.is_file()]
        if files:
            raw = Path(data["raw"]) if data.get("raw") else None
            return Saved(files, raw if raw in files else None, 0, datetime.fromisoformat(data["when"]))
    except FileNotFoundError:
        pass
    except (OSError, ValueError, KeyError, TypeError) as e:
        log.warning("shotinfo: the remembered last shot cannot be read: %s", e)
    return newest_shot(destination)


def newest_shot(destination):
    """The newest photo (by file time; a RAW before a JPEG) of the latest day folder that has one, else of the
    destination folder itself, else None."""
    destination = Path(destination)
    try:
        days = sorted((d for d in destination.iterdir() if DAY_FOLDER_RE.match(d.name) and d.is_dir()), reverse=True)
    except OSError:
        return None
    for folder in days + [destination]:
        try:
            photos = [(f.suffix.upper() in RAW_EXTENSIONS, f.stat().st_mtime, f) for f in folder.iterdir()
                      if f.suffix.upper() in RAW_EXTENSIONS | JPEG_EXTENSIONS and not f.name.startswith(".")
                      and f.is_file()]
        except OSError:
            continue
        if photos:
            _, mtime, main = max(photos)
            files = [main] + [f for _, _, f in photos if f != main and f.stem == main.stem]
            raw = main if main.suffix.upper() in RAW_EXTENSIONS else None
            return Saved(files, raw, 0, datetime.fromtimestamp(mtime))
    return None
