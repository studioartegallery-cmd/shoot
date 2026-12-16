# 1.1
"""For the film strip and the compare screen: which photos a folder holds, and the settings of one photo as short texts.
No Qt."""

import os
import re
from pathlib import Path

from app.editor import coloreq, levels, sidecar

IG_RE = re.compile(r"_ig_(9x16|1x1)(_\d+)?$")


def photos(folder, keep=()):
    """The photos of a folder, in the order of their names (the camera's names sort by time): every RAW, and the JPEG,
    PNG, WebP and TIFF files that are photos of their own. Left out: what the editor has exported, and the camera's JPEG next
    to its RAW. keep: paths that are listed in any case (the ones on the screen)."""
    folder = Path(folder)
    try:
        with os.scandir(folder) as it:
            names = [e.name for e in it if not e.name.startswith(".") and e.is_file()]
    except OSError:
        return []
    raws, images, edits = [], [], []
    for name in names:
        suffix = Path(name).suffix.lower()
        if suffix in sidecar.RAW_SUFFIXES:
            raws.append(name)
        elif suffix in sidecar.IMAGE_SUFFIXES:
            images.append(name)
        elif suffix == sidecar.EXTENSION:
            edits.append(name)
    if images:
        images = _own(folder, images, raws, edits)
    found = {folder / n for n in raws + images}
    found |= {Path(p) for p in keep if p and Path(p).parent == folder and Path(p).name in names}
    return sorted(found, key=lambda p: p.name.lower())


def _own(folder, images, raws, edits):
    """The image files that are not an export: not named after a RAW or an edit file, and not in an export list."""
    sources = {Path(n).stem for n in raws}
    exported = set()
    for name in edits:
        stem = Path(name).stem
        if Path(stem).suffix.lower() not in sidecar.IMAGE_SUFFIXES:      # not the edit file of a JPEG (photo.jpg.sht)
            sources.add(stem)
        try:
            last = sidecar.read(folder / name).get("last_export") or {}
            exported |= {Path(f).name for f in last.get("files", []) if Path(f).parent == folder}
        except (sidecar.SidecarError, AttributeError, TypeError):
            pass
    made = re.compile(rf"({'|'.join(map(re.escape, sources))})(_\d{{1,2}})?$") if sources else None
    return [n for n in images
            if n not in exported and not IG_RE.search(Path(n).stem) and not (made and made.match(Path(n).stem))]


def _frame(frame):
    if not frame["on"]:
        return "Off"
    colour = {"#ffffff": "white", "#000000": "black"}.get(frame["color"], frame["color"])
    return f"{frame['width_mm']:g} mm {colour}"


def _white_balance(wb, as_shot):
    if wb["mode"] == "custom":
        return f"{wb['temp']:.0f} K, tint {wb['tint']:+.0f}"
    return f"As shot ({as_shot[0]:.0f} K)" if as_shot else "As shot"


def settings(edits, shot, as_shot, size):
    """[(label, text)] in the order they are shown, the same labels for every photo so two can be read line by line.
    shot: shotinfo.ShotInfo; as_shot: (temperature, tint) or None; size: (width, height) of the finished picture."""
    card = edits.get("card")
    return [("Shutter", shot.shutter_text() or "—"),
            ("Aperture", shot.aperture_text() or "—"),
            ("ISO", str(shot.iso) if shot.iso else "—"),
            ("White balance", _white_balance(edits["wb"], as_shot)),
            ("Exposure", f"{edits['exposure']:+.2f} EV"),
            ("Blacks", f"{edits['black']:+d}"),
            ("Contrast", f"{edits['contrast']:+d}"),
            ("Clarity", f"{edits['clarity']:+d}"),
            ("Structure", f"{edits['structure']:+d}"),
            ("R G B", "  ".join(f"{edits[c]:+.2f}" for c in ("red", "green", "blue"))),
            ("Lens corr.", "On" if edits["lens"]["on"] else "Off"),
            ("Colour card", card["name"] if card else "—"),
            ("RGB levels", "On" if levels.active(edits["levels"]) else "—"),
            ("Colour eq.", "On" if coloreq.active(edits["coloreq"]) else "—"),
            ("Rotation", f"{edits['rotation'] * 90}°"),
            ("Perspective", "On" if any(c is not None for c in edits["perspective"]["corners"]) else "Off"),
            ("Crop", "On" if edits["crop"]["rect"] else "Off"),
            ("Frame", _frame(edits["frame"])),
            ("Size", f"{size[0]} × {size[1]}")]
