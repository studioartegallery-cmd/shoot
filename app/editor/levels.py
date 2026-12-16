# 1.0
"""RGB levels: a black, grey and white point for all three colours together or for each one. No Qt.

It works on the finished tones (sRGB encoded, 0 to 1: what the histogram shows), whatever the colour space of the
output. A value goes through (v - black) / (white - black), raised to 10 ** t, where t is how far grey sits from the
middle between black and white, from -1 to +1.

"Linked" uses the first set of points for all three colours; "preserve" then says which single number of a pixel goes
through the curve, and the colours are scaled with it, so they keep their relation. "none": each colour on its own."""

import math

import numpy as np

CHANNEL_NAMES = ("Red", "Green", "Blue")
NEUTRAL = (0.0, 0.5, 1.0)                   # black, grey, white
GAP = 0.05                                  # the closest two handles may come
MODES = (("linked", "RGB, linked channels"), ("independent", "RGB, independent channels"))
# the order gives the number the graphics card gets
PRESERVE = (("none", "None"), ("luminance", "Luminance"), ("max", "Max RGB"), ("average", "Average RGB"),
            ("sum", "Sum RGB"), ("norm", "Norm RGB"), ("power", "Basic power"))
PRESERVE_IDS = tuple(k for k, _ in PRESERVE)
LUMA = np.array([0.2126, 0.7152, 0.0722], np.float32)
TABLE_HI = 3.0                              # the tables reach past white: a sum of three colours can be 3
TABLE_N = 3 * 16384 + 1


def defaults():
    return {"on": True, "mode": "linked", "preserve": "luminance", "points": [list(NEUTRAL) for _ in range(3)]}


def clean_points(value, base=NEUTRAL):
    """[black, grey, white] in order and far enough apart, or `base`."""
    try:
        b, g, w = (float(v) for v in value)
    except (TypeError, ValueError):
        return list(base)
    if not all(math.isfinite(v) for v in (b, g, w)):
        return list(base)
    b = min(1.0 - 2 * GAP, max(0.0, b))
    w = min(1.0, max(b + 2 * GAP, w))
    g = min(w - GAP, max(b + GAP, g))
    return [round(b, 4), round(g, 4), round(w, 4)]


def clean(data, base=None):
    out = base if base is not None else defaults()
    if not isinstance(data, dict):
        return out
    if isinstance(data.get("on"), bool):
        out["on"] = data["on"]
    if data.get("mode") in dict(MODES):
        out["mode"] = data["mode"]
    if data.get("preserve") in PRESERVE_IDS:
        out["preserve"] = data["preserve"]
    points = data.get("points")
    if isinstance(points, list) and len(points) == 3:
        out["points"] = [clean_points(p) for p in points]
    return out


def move(points, which, value):
    """The points with handle `which` (0 black, 1 grey, 2 white) moved to `value`. Moving black or white carries grey
    along, at the same place between the two."""
    b, g, w = points
    place = (g - b) / max(w - b, 1e-9)
    if which == 0:
        b = min(w - 2 * GAP, max(0.0, value))
        g = b + place * (w - b)
    elif which == 2:
        w = max(b + 2 * GAP, min(1.0, value))
        g = b + place * (w - b)
    else:
        g = value
    return clean_points([b, g, w])


def channel_points(levels):
    """The three sets of points that are in use."""
    p = levels["points"]
    return [p[0], p[0], p[0]] if levels["mode"] == "linked" else p


def active(levels):
    return bool(levels["on"]) and any(list(p) != list(NEUTRAL) for p in channel_points(levels))


def gamma(points):
    b, g, w = points
    half = (w - b) / 2
    return 10.0 ** ((g - (b + half)) / half)


def curve(x, points):
    """The levels curve of one set of points; above white it goes on (the caller clips)."""
    b, _, w = points
    t = np.maximum((np.asarray(x, np.float64) - b) / (w - b), 0.0)
    return np.power(t, gamma(points))


class Levels:
    """What the pixel code needs: `norm` (0: each colour on its own, otherwise the number in PRESERVE) and `table`
    (3, TABLE_N) over 0..TABLE_HI."""

    def __init__(self, levels):
        linked = levels["mode"] == "linked"
        self.norm = PRESERVE_IDS.index(levels["preserve"]) if linked else 0
        x = np.linspace(0.0, TABLE_HI, TABLE_N)
        self.table = np.stack([curve(x, p) for p in channel_points(levels)]).astype(np.float32)
        if not self.norm:
            np.clip(self.table, 0.0, 1.0, out=self.table)


def norm_of(rgb, norm):
    """The one number of a pixel (..., 3) by PRESERVE's number."""
    name = PRESERVE_IDS[norm]
    if name == "luminance":
        return rgb @ LUMA
    if name == "max":
        return rgb.max(axis=-1)
    if name == "average":
        return rgb.mean(axis=-1)
    if name == "sum":
        return rgb.sum(axis=-1)
    if name == "norm":
        return np.sqrt((rgb * rgb).sum(axis=-1))
    square = (rgb * rgb).sum(axis=-1)
    return (rgb * rgb * rgb).sum(axis=-1) / np.maximum(square, 1e-12)


def _look(table, v):
    pos = np.clip(v * ((TABLE_N - 1) / TABLE_HI), 0, TABLE_N - 1.001)
    i = pos.astype(np.int32)
    f = (pos - i).astype(np.float32)
    return table[i] * (1 - f) + table[i + 1] * f


def apply(rgb, lv):
    """rgb (..., 3): encoded sRGB 0..1 -> the same after the levels (float32)."""
    if lv.norm:
        n = norm_of(rgb, lv.norm).astype(np.float32)
        ratio = _look(lv.table[0], n) / np.maximum(n, 1e-6)
        out = rgb * np.where(n > 1e-6, ratio, 0.0)[..., None]
    else:
        out = np.stack([_look(lv.table[c], rgb[..., c]) for c in range(3)], axis=-1)
    return np.clip(out, 0.0, 1.0).astype(np.float32)


# ---------------------------------------------------------------- measuring the picture

def histograms(rgb, bins=256):
    """rgb (N, 3) encoded 0..1 -> (3, bins) counts."""
    return np.stack([np.histogram(rgb[:, c], bins=bins, range=(0.0, 1.0))[0] for c in range(3)])


def auto(levels, channel, rgb):
    """The points with black and white at the darkest and lightest value of rgb (N, 3), grey in the middle. Linked: one
    set from all three colours; independent: each colour from its own."""
    out = [list(p) for p in levels["points"]]
    linked = levels["mode"] == "linked"
    for c in ([0] if linked else [0, 1, 2]):
        v = rgb if linked else rgb[:, c]
        lo, hi = float(v.min()), float(v.max())
        lo = min(lo, 1.0 - 2 * GAP)
        hi = max(hi, lo + 2 * GAP)
        out[c] = clean_points([lo, (lo + hi) / 2, hi])
    return out


def picked(levels, channel, which, rgb):
    """The points of `channel` with handle `which` set from the spot rgb (3,). Grey is only taken between black and
    white."""
    points = levels["points"][channel]
    if levels["mode"] == "linked":
        n = PRESERVE_IDS.index(levels["preserve"]) or PRESERVE_IDS.index("average")
        value = float(norm_of(rgb, n))
    else:
        value = float(rgb[channel])
    if which == 0:
        value = min(value, points[1] - GAP)
    elif which == 2:
        value = max(value, points[1] + GAP)
    elif not points[0] < value < points[2]:
        return list(points)
    out = list(points)
    out[which] = value
    return clean_points(out, points)
