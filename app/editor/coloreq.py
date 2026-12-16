# 1.1
"""Colour equalizer: hue, saturation and brightness of the picture, each set for eight colours. No Qt.

It works on the linear picture after exposure and before the tone curve, in OKLab (Björn Ottosson's colour space,
public domain), where a colour has a lightness L, a chroma C and a hue angle.

  1. hue and saturation (C / L) are read from a copy whose colour is smoothed by a guided filter ("hue analysis
     radius"), so noise does not flip a pixel between two neighbouring colours;
  2. three curves over the hue give a turn of the hue, a factor for the saturation and one for the brightness;
     saturation and brightness count less the greyer a pixel is (a logistic curve around "saturation threshold");
  3. the three corrections are smoothed with a second guided filter ("effect radius"), which keeps to edges;
  4. they are applied to the picture as it was.

The numbers of the steps are here; app/editor/accel.py does the pixels, on the processor with the functions below and
on the graphics card with the same maths."""

import math

import numpy as np

from app.editor import colour

NODES = ("Red", "Orange", "Yellow", "Green", "Cyan", "Blue", "Lavender", "Magenta")
FIRST_HUE = 25.0                        # OKLab hue of the Red node; the others follow every 45 degrees
TABS = ("hue", "saturation", "brightness")
# tab -> (lowest, highest, neutral, decimals, unit, one wheel notch)
RANGES = {"hue": (-180.0, 180.0, 0.0, 1, " °", 1.0), "saturation": (0.0, 2.0, 1.0, 2, "", 0.02),
          "brightness": (0.0, 2.0, 1.0, 2, "", 0.02)}
# name -> (label, lowest, highest, default, decimals, unit, step)
OPTIONS = {"shift": ("Node placement", -23.0, 23.0, 0.0, 1, " °", 1.0),
           "white": ("White level", -2.0, 16.0, 1.0, 2, " EV", 0.1),
           "smoothing": ("Hue curve", 0.05, 2.0, 1.0, 2, "", 0.05),
           "radius": ("Hue analysis radius", 1.0, 10.0, 1.5, 1, " px", 0.1),
           "threshold": ("Saturation threshold", 0.0, 0.3, 0.1, 3, "", 0.005),
           "contrast": ("Contrast", -1.0, 1.0, 0.0, 2, "", 0.05),
           "effect": ("Effect radius", 1.0, 128.0, 1.0, 1, " px", 1.0)}
LUT_N = 720
STEEPNESS = 40.0                        # of the saturation weighting at contrast 0
EPS_HUE = 0.02 ** 2                     # of the guided filters, in OKLab units
EPS_EFFECT = 0.05 ** 2

# linear Rec.2020 -> cone response -> OKLab, and back
_XYZ_LMS = np.array([[0.8189330101, 0.3618667424, -0.1288597137], [0.0329845436, 0.9293118715, 0.0361456387],
                     [0.0482003018, 0.2643662691, 0.6338517070]])
TO_LMS = (_XYZ_LMS @ colour.REC2020_XYZ).astype(np.float32)
TO_LAB = np.array([[0.2104542553, 0.7936177850, -0.0040720468], [1.9779984951, -2.4285922050, 0.4505937099],
                   [0.0259040371, 0.7827717662, -0.8086757660]], np.float32)
FROM_LAB = np.linalg.inv(TO_LAB.astype(np.float64)).astype(np.float32)
FROM_LMS = np.linalg.inv(TO_LMS.astype(np.float64)).astype(np.float32)


# built-in settings; the values are in the order of NODES
PRESETS = {
    "Bleach bypass": {"saturation": [0.45] * 8,
                      "brightness": [1.05, 1.08, 1.10, 0.95, 0.90, 0.85, 0.90, 1.0]},
    "Warm slide film": {"hue": [3, 0, -5, 8, 0, -4, 0, 0],
                        "saturation": [1.25, 1.20, 1.10, 0.95, 0.95, 1.15, 1.0, 1.10],
                        "brightness": [0.95, 1.0, 1.02, 0.95, 0.97, 0.90, 1.0, 1.0]},
    "Soft portrait film": {"hue": [4, 2, -6, 0, 0, 0, 0, 0],
                           "saturation": [0.92, 0.95, 0.85, 0.80, 0.80, 0.85, 0.90, 0.92],
                           "brightness": [1.03, 1.05, 1.03, 1.0, 1.0, 0.98, 1.0, 1.02]},
    "Teal and orange": {"hue": [8, 0, -25, 30, 0, -35, -20, 10],
                        "saturation": [1.10, 1.20, 1.05, 0.70, 1.15, 1.10, 0.70, 0.80],
                        "brightness": [1.0, 1.05, 1.0, 0.95, 0.95, 0.92, 0.95, 1.0]},
}


def preset(name):
    """All settings of the equalizer as the preset sets them."""
    return clean({k: [float(v) for v in values] for k, values in PRESETS[name].items()})


def defaults():
    out = {"on": True, "hue": [0.0] * 8, "saturation": [1.0] * 8, "brightness": [1.0] * 8, "filter": True}
    out.update({name: spec[3] for name, spec in OPTIONS.items()})
    return out


def _number(v, lo, hi, default, decimals):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return default
    return round(float(min(hi, max(lo, v))), decimals) + 0.0


def clean(data, base=None):
    out = base if base is not None else defaults()
    if not isinstance(data, dict):
        return out
    for key in ("on", "filter"):
        if isinstance(data.get(key), bool):
            out[key] = data[key]
    for tab in TABS:
        lo, hi, neutral, decimals = RANGES[tab][:4]
        values = data.get(tab)
        if isinstance(values, list) and len(values) == 8:
            out[tab] = [_number(v, lo, hi, neutral, max(decimals, 2)) for v in values]
    for name, (_, lo, hi, default, decimals, _, _) in OPTIONS.items():
        out[name] = _number(data.get(name), lo, hi, out.get(name, default), decimals)
    return out


def active(eq):
    return bool(eq["on"]) and any(v != RANGES[tab][2] for tab in TABS for v in eq[tab])


def node_hues(shift=0.0):
    return (FIRST_HUE + shift + 45.0 * np.arange(8)) % 360.0


GREY = 0.03                             # chroma / lightness below this: no colour to speak of


def nearest(hue, shift=0.0):
    """(node, degrees from that node to the hue, negative: the hue lies to the left of it)."""
    away = (hue - node_hues(shift) + 180.0) % 360.0 - 180.0
    node = int(np.argmin(np.abs(away)))
    return node, float(away[node])


def distance_text(hue, shift=0.0):
    node, away = nearest(hue, shift)
    return f"on {NODES[node]}" if abs(away) < 0.5 else f"{NODES[node]}, {abs(away):.0f}° away"


def curve(values, shift, smoothing, hues):
    """The closed curve through the eight node values, at `hues` (degrees). It never goes past the values of the two
    nodes it runs between (a monotone cubic), so a change of one colour does not ripple into the others. `smoothing`
    (the "hue curve" setting): below 1 each node keeps to itself, with a quicker change half way to the next; above 1
    the curve is evened out, so a node reaches further and its own peak gets a little lower."""
    v = np.asarray(values, np.float64)
    hues = np.asarray(hues, np.float64)
    step = np.roll(v, -1) - v                                    # from each node to the next
    before = np.roll(step, 1)
    product = before * step
    slope = np.where(product > 0, 2 * product / np.where(product > 0, before + step, 1.0), 0.0)

    def at(h):
        pos = ((h - FIRST_HUE - shift) % 360.0) / 45.0
        i = np.floor(pos).astype(int) % 8
        t = pos - np.floor(pos)
        if smoothing < 1:
            k = 1 + 2 * (1 - smoothing)
            t = t ** k / (t ** k + (1 - t) ** k)
        j = (i + 1) % 8
        t2, t3 = t * t, t * t * t
        return ((2 * t3 - 3 * t2 + 1) * v[i] + (t3 - 2 * t2 + t) * slope[i]
                + (-2 * t3 + 3 * t2) * v[j] + (t3 - t2) * slope[j])

    if smoothing <= 1:
        return at(hues)
    sigma = 30.0 * (smoothing - 1)                              # degrees
    offsets = np.linspace(-3 * sigma, 3 * sigma, 61)
    share = np.exp(-0.5 * (offsets / sigma) ** 2)
    return at(hues[..., None] + offsets) @ (share / share.sum())


def tab_curve(eq, tab, hues):
    lo, hi = RANGES[tab][:2]
    return np.clip(curve(eq[tab], eq["shift"], eq["smoothing"], hues), lo, hi)


class Equalizer:
    """What the pixel code needs. scale: rendered pixels per pixel of the finished picture at its own size."""

    def __init__(self, eq, scale=1.0):
        hues = np.arange(LUT_N) * (360.0 / LUT_N)
        self.lut = np.zeros((LUT_N, 4), np.float32)
        self.lut[:, 0] = np.radians(tab_curve(eq, "hue", hues))
        self.lut[:, 1] = tab_curve(eq, "saturation", hues) - 1.0
        self.lut[:, 2] = tab_curve(eq, "brightness", hues) - 1.0
        self.threshold = float(eq["threshold"])
        self.steep = STEEPNESS * 4.0 ** float(eq["contrast"])
        self.white = float(2.0 ** eq["white"])
        on = eq["filter"]
        self.radius_hue = int(round(eq["radius"] * scale)) if on else 0
        self.radius_effect = int(round(eq["effect"] * scale)) if on else 0

    @property
    def pad(self):
        """How far around a rectangle the filters look."""
        return 2 * (self.radius_hue + self.radius_effect)

    def key(self):
        return (self.lut.tobytes(), self.threshold, self.steep, self.white, self.radius_hue, self.radius_effect)


# ---------------------------------------------------------------- the pixel maths, on the processor

def to_lab(rgb):
    """linear Rec.2020 (..., 3) -> OKLab (..., 3), float32."""
    lms = np.asarray(rgb, np.float32) @ TO_LMS.T
    return np.cbrt(lms) @ TO_LAB.T


def from_lab(lab):
    lms = lab @ FROM_LAB.T
    return (lms * lms * lms) @ FROM_LMS.T


def weight(lab, a, b, eqz):
    """How much saturation and brightness changes count for a pixel, 0 to 1, from its (smoothed) colour a, b."""
    s = np.hypot(a, b) / np.maximum(lab[..., 0], 1e-4)
    return 1.0 / (1.0 + np.exp(np.clip((eqz.threshold - s) * np.float32(eqz.steep), -40, 40)))


def hue_position(a, b, n=LUT_N):
    return (np.degrees(np.arctan2(b, a)) % 360.0) * (n / 360.0)


def corrections(lab, a, b, eqz):
    """(h, w, 3): the hue turn in radians, and saturation and brightness factor - 1."""
    pos = np.asarray(hue_position(a, b), np.float32)
    i = pos.astype(np.int32) % LUT_N
    f = (pos - np.floor(pos))[..., None]
    out = eqz.lut[i][..., :3] * (1 - f) + eqz.lut[(i + 1) % LUT_N][..., :3] * f
    w = np.asarray(weight(lab, a, b, eqz), np.float32)
    out[..., 1] *= w
    out[..., 2] *= w
    return out.astype(np.float32)


def apply(rgb, lab, corr, eqz):
    """The corrections on the picture: rgb and lab are the same pixels."""
    turn, saturation, brightness = corr[..., 0], np.maximum(1 + corr[..., 1], 0), corr[..., 2]
    cos, sin = np.cos(turn), np.sin(turn)
    a, b = lab[..., 1], lab[..., 2]
    out = np.empty_like(lab)
    # brightness changes fade out between half the white level and the white level
    y = rgb @ colour.LUMA_2020.astype(np.float32)
    t = np.clip((y - 0.5 * eqz.white) / (0.5 * eqz.white), 0.0, 1.0)
    factor = np.maximum(1 + brightness * (1 - t * t * (3 - 2 * t)), 0)
    out[..., 0] = lab[..., 0] * factor
    out[..., 1] = (a * cos - b * sin) * saturation * factor
    out[..., 2] = (a * sin + b * cos) * saturation * factor
    return from_lab(out)
