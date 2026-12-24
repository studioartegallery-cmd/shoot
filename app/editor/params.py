# 1.3
"""The edits of one photo: a plain dictionary of JSON values (spec 7.2 "edits"). No Qt.

Coordinates are fractions (0 to 1) of the full-resolution picture they belong to, never of a preview:
  perspective guides and corners, and the crop rectangle: of the picture after lens correction and the 90-degree
  rotation (the perspective result has the same size, so both use the same scale)."""

import copy
import math

from app.editor import card, coloreq, levels

LENS_DEFAULT = {"on": True, "distortion": True, "vignetting": True, "tca": True, "distortion_amount": 100,
                "vignetting_amount": 100, "profile": None, "manual": 0}
PERSPECTIVE_DEFAULT = {"guides_h": [None, None], "guides_v": [None, None], "corners": [None, None, None, None],
                       "real_size": None, "crop_to_guides": True}
CROP_DEFAULT = {"rect": None, "ratio": "free"}
SCALE_DEFAULT = {"width_mm": None, "height_mm": None, "ppi": None, "resample": True, "linked": True}
# inside: the frame is part of the size set under Scale (the picture shrinks); off: it is added around that size
FRAME_DEFAULT = {"on": True, "width_mm": 20.0, "color": "#ffffff", "inside": True}
WB_DEFAULT = {"mode": "asshot", "temp": None, "tint": None}
CHANNELS = ("red", "green", "blue")         # exposure of one colour of the finished picture, EV
TONES = ("exposure", "black", "contrast", "clarity", "structure") + CHANNELS


def defaults(lens_on=True, frame_on=True, frame_width_mm=20.0, frame_color="#ffffff"):
    """The edits of a new photo. The arguments come from the settings (spec 9.2)."""
    lens = dict(LENS_DEFAULT, on=bool(lens_on))
    frame = dict(FRAME_DEFAULT, on=bool(frame_on), width_mm=float(frame_width_mm), color=str(frame_color))
    return {"lens": lens, "rotation": 0, "perspective": copy.deepcopy(PERSPECTIVE_DEFAULT),
            "crop": dict(CROP_DEFAULT), "scale": dict(SCALE_DEFAULT), "frame": frame, "wb": dict(WB_DEFAULT),
            "card": None, "levels": levels.defaults(), "coloreq": coloreq.defaults(),
            "exposure": 0.0, "red": 0.0, "green": 0.0, "blue": 0.0, "black": 0, "contrast": 0, "clarity": 0, "structure": 0}


def _num(v, default, lo=None, hi=None):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return default
    if lo is not None:
        v = max(lo, v)
    if hi is not None:
        v = min(hi, v)
    return v


def _point(v):
    """[x, y] of finite numbers, or None."""
    if isinstance(v, (list, tuple)) and len(v) == 2:
        x, y = _num(v[0], None, -3, 4), _num(v[1], None, -3, 4)
        if x is not None and y is not None:
            return [float(x), float(y)]
    return None


def clean(data, base=None):
    """A complete, safe edits dictionary from `data` (a damaged or older file): every value that is missing or of the
    wrong kind is taken from `base` (the defaults)."""
    out = copy.deepcopy(base if base is not None else defaults())
    if not isinstance(data, dict):
        return out

    def merge_flags(dst, src, keys):
        for k in keys:
            if isinstance(src.get(k), bool):
                dst[k] = src[k]

    lens = data.get("lens")
    if isinstance(lens, dict):
        d = out["lens"]
        merge_flags(d, lens, ("on", "distortion", "vignetting", "tca"))
        d["distortion_amount"] = _num(lens.get("distortion_amount"), d["distortion_amount"], 0, 200)
        d["vignetting_amount"] = _num(lens.get("vignetting_amount"), d["vignetting_amount"], 0, 200)
        d["manual"] = _num(lens.get("manual"), d["manual"], -100, 100)
        p = lens.get("profile")
        d["profile"] = ({"maker": str(p["maker"]), "model": str(p["model"])}
                        if isinstance(p, dict) and "maker" in p and "model" in p else None)

    rot = data.get("rotation")
    if rot in (0, 1, 2, 3) and not isinstance(rot, bool):
        out["rotation"] = int(rot)

    pers = data.get("perspective")
    if isinstance(pers, dict):
        d = out["perspective"]
        for k in ("guides_h", "guides_v"):
            g = pers.get(k)
            if isinstance(g, list) and len(g) == 2:
                d[k] = [_num(v, None, 0, 1) for v in g]
        corners = pers.get("corners")
        if isinstance(corners, list) and len(corners) == 4:
            res = []
            for c in corners:
                p = _point(c.get("p")) if isinstance(c, dict) else None
                res.append(None if p is None else {"p": p, "d": _point(c.get("d"))})
            d["corners"] = res
        rs = _point_positive(pers.get("real_size"))
        d["real_size"] = rs
        merge_flags(d, pers, ("crop_to_guides",))

    crop = data.get("crop")
    if isinstance(crop, dict):
        r = crop.get("rect")
        if isinstance(r, list) and len(r) == 4:
            vals = [_num(v, None, 0, 1) for v in r]
            if None not in vals and vals[2] - vals[0] > 1e-4 and vals[3] - vals[1] > 1e-4:
                out["crop"]["rect"] = [float(v) for v in vals]
        if isinstance(crop.get("ratio"), str):
            out["crop"]["ratio"] = crop["ratio"]

    scale = data.get("scale")
    if isinstance(scale, dict):
        d = out["scale"]
        d["width_mm"] = _num(scale.get("width_mm"), None, 0.1, 100000)
        d["height_mm"] = _num(scale.get("height_mm"), None, 0.1, 100000)
        d["ppi"] = _num(scale.get("ppi"), None, 1, 20000)
        merge_flags(d, scale, ("resample", "linked"))

    frame = data.get("frame")
    if isinstance(frame, dict):
        d = out["frame"]
        merge_flags(d, frame, ("on",))
        d["inside"] = frame.get("inside") is True         # a file from before this existed keeps its look
        d["width_mm"] = float(_num(frame.get("width_mm"), d["width_mm"], 0, 1000))
        c = frame.get("color")
        if isinstance(c, str) and len(c) == 7 and c[0] == "#" and all(ch in "0123456789abcdefABCDEF" for ch in c[1:]):
            d["color"] = c.lower()

    wb = data.get("wb")
    if isinstance(wb, dict) and wb.get("mode") == "custom":
        t, n = _num(wb.get("temp"), None, 1500, 60000), _num(wb.get("tint"), None, -200, 200)
        if t is not None and n is not None:
            out["wb"] = {"mode": "custom", "temp": float(t), "tint": float(n)}
    elif isinstance(wb, dict) and wb.get("mode") == "asshot":
        out["wb"] = dict(WB_DEFAULT)

    if "card" in data:                  # a copy of the whole profile (spec 7.2), or None
        out["card"] = card.clean(data["card"]) if data["card"] else None

    out["exposure"] = round(float(_num(data.get("exposure"), out["exposure"], -3, 3)), 2)
    for k in ("black", "contrast", "clarity", "structure"):
        out[k] = int(round(_num(data.get(k), out[k], -100, 100)))
    for k in CHANNELS:
        out[k] = round(float(_num(data.get(k), out[k], -2, 2)), 2)
    out["levels"] = levels.clean(data.get("levels"), out["levels"])
    out["coloreq"] = coloreq.clean(data.get("coloreq"), out["coloreq"])
    return out


def _point_positive(v):
    """[width, height] both greater than zero, or None."""
    if isinstance(v, (list, tuple)) and len(v) == 2:
        w, h = _num(v[0], None, 0.1, 100000), _num(v[1], None, 0.1, 100000)
        if w is not None and h is not None:
            return [float(w), float(h)]
    return None


def without_tone(edits):
    """The "Before" picture (spec 4.7): all tone settings at zero, the geometry kept."""
    e = copy.deepcopy(edits)
    e["wb"] = dict(WB_DEFAULT)
    e["card"] = None
    e["levels"], e["coloreq"] = levels.defaults(), coloreq.defaults()
    for k in TONES:
        e[k] = 0.0 if k == "exposure" or k in CHANNELS else 0
    return e
