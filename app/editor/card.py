# 1.0
"""Card calibration (spec 6.11): the reference colours of the two cards, the fit of a profile to a photo of one, and
the saved profiles. No Qt.

A profile holds camera white balance multipliers and a 3x3 matrix from the white-balanced camera RGB to the working
space (linear Rec.2020). With it a pixel is  2^exposure * matrix @ (camera RGB * multipliers).

Reference values: CIE L*a*b*, D50, as listed in darktable 5.6.1 (src/common/colorchecker.h): "Xrite ColorChecker 24
after 2014" (the maker's values) and "Datacolor SpyderCheckr 24 after 2018". Layout: rows from top to bottom, six
patches each, of the card held landscape. The card may lie in any direction in the photo."""

import json
import logging
import math
import os
from datetime import datetime
from pathlib import Path

import numpy as np

from app.editor import colour

log = logging.getLogger("shoot.editor")

ROWS, COLS = 4, 6
CARDS = {
    "colorchecker24": {
        "name": "ColorChecker 24 (Calibrite, X-Rite)",
        "greys": (18, 19, 20, 21, 22, 23),          # white first
        "lab": (
            (37.54, 14.37, 14.92), (64.66, 19.27, 17.50), (49.32, -3.82, -22.54),
            (43.46, -12.74, 22.72), (54.94, 9.61, -24.79), (70.48, -32.26, -0.37),
            (62.73, 35.83, 56.50), (39.43, 10.75, -45.17), (50.57, 48.64, 16.67),
            (30.10, 22.54, -20.87), (71.77, -24.13, 58.19), (71.51, 18.24, 67.37),
            (28.37, 15.42, -49.80), (54.38, -39.72, 32.27), (42.43, 51.05, 28.62),
            (81.80, 2.67, 80.41), (50.63, 51.28, -14.12), (49.57, -29.71, -28.32),
            (95.19, -1.03, 2.93), (81.29, -0.57, 0.44), (66.89, -0.75, -0.06),
            (50.76, -0.13, 0.14), (35.63, -0.46, -0.48), (20.64, 0.07, -0.46))},
    "spydercheckr24": {
        "name": "SpyderCheckr 24 (Datacolor)",
        "greys": (18, 19, 20, 21, 22, 23),
        "lab": (
            (70.19, -31.85, 1.98), (54.38, 8.84, -25.71), (42.03, -15.78, 22.93),
            (48.82, -5.11, -23.08), (65.10, 18.14, 18.68), (36.13, 14.15, 15.78),
            (60.94, 38.21, 61.31), (37.80, 7.30, -43.04), (49.81, 48.50, 15.76),
            (28.88, 19.36, -24.48), (72.45, -23.57, 60.47), (71.65, 23.74, 72.28),
            (47.12, -32.50, -28.75), (50.49, 53.45, -13.55), (83.61, 3.36, 87.02),
            (41.05, 60.75, 31.17), (54.14, -40.80, 34.75), (24.75, 13.78, -49.48),
            (96.04, 2.16, 2.60), (80.44, 1.17, 2.05), (65.52, 0.69, 1.86),
            (49.62, 0.58, 1.56), (33.55, 0.35, 1.40), (16.91, 1.43, -0.81))},
}

SAMPLE = 0.2                # half the side of a sample square, of the distance between patch centres
GOOD = 2.3                  # average colour difference (CIE 2000) up to which a profile is called good
CLIPPED_SHARE = 0.02        # of a sample square

D50 = np.array([0.96422, 1.0, 0.82521])
D65 = colour.SRGB_XYZ.sum(axis=1)
_BRADFORD = np.array([[0.8951, 0.2664, -0.1614], [-0.7502, 1.7135, 0.0367], [0.0389, -0.0685, 1.0296]])


class CardError(Exception):
    pass


def _adapt(src, dst):
    return np.linalg.inv(_BRADFORD) @ np.diag((_BRADFORD @ dst) / (_BRADFORD @ src)) @ _BRADFORD


# ---------------------------------------------------------------- colour differences

def lab_to_working(lab):
    """(n, 3) L*a*b* (D50) -> linear Rec.2020 (D65)."""
    lab = np.asarray(lab, np.float64)
    fy = (lab[:, 0] + 16) / 116
    f = np.stack([fy + lab[:, 1] / 500, fy, fy - lab[:, 2] / 200], axis=1)
    d = 6 / 29
    xyz = np.where(f > d, f ** 3, 3 * d * d * (f - 4 / 29)) * D50
    return xyz @ (np.linalg.inv(colour.REC2020_XYZ) @ _adapt(D50, D65)).T


def working_to_lab(rgb):
    """(n, 3) linear Rec.2020 (D65) -> L*a*b* (D50)."""
    xyz = np.asarray(rgb, np.float64) @ (_adapt(D65, D50) @ colour.REC2020_XYZ).T
    v = xyz / D50
    d = 6 / 29
    f = np.where(v > d ** 3, np.cbrt(v), v / (3 * d * d) + 4 / 29)
    return np.stack([116 * f[:, 1] - 16, 500 * (f[:, 0] - f[:, 1]), 200 * (f[:, 1] - f[:, 2])], axis=1)


def delta_e(lab1, lab2):
    """CIEDE2000 of two (n, 3) arrays."""
    L1, a1, b1 = np.asarray(lab1, np.float64).T
    L2, a2, b2 = np.asarray(lab2, np.float64).T
    c_mean = (np.hypot(a1, b1) + np.hypot(a2, b2)) / 2
    G = 0.5 * (1 - np.sqrt(c_mean ** 7 / (c_mean ** 7 + 25.0 ** 7)))
    a1, a2 = (1 + G) * a1, (1 + G) * a2
    C1, C2 = np.hypot(a1, b1), np.hypot(a2, b2)
    h1, h2 = np.degrees(np.arctan2(b1, a1)) % 360, np.degrees(np.arctan2(b2, a2)) % 360
    grey = C1 * C2 == 0
    dh = h2 - h1
    dh = np.where(dh > 180, dh - 360, np.where(dh < -180, dh + 360, dh))
    dh = np.where(grey, 0, dh)
    dH = 2 * np.sqrt(C1 * C2) * np.sin(np.radians(dh) / 2)
    L, C, total = (L1 + L2) / 2, (C1 + C2) / 2, h1 + h2
    h = np.where(np.abs(h1 - h2) <= 180, total / 2, np.where(total < 360, (total + 360) / 2, (total - 360) / 2))
    h = np.where(grey, total, h)
    T = (1 - 0.17 * np.cos(np.radians(h - 30)) + 0.24 * np.cos(np.radians(2 * h))
         + 0.32 * np.cos(np.radians(3 * h + 6)) - 0.20 * np.cos(np.radians(4 * h - 63)))
    turn = 30 * np.exp(-((h - 275) / 25) ** 2)
    RC = 2 * np.sqrt(C ** 7 / (C ** 7 + 25.0 ** 7))
    SL = 1 + 0.015 * (L - 50) ** 2 / np.sqrt(20 + (L - 50) ** 2)
    SC, SH = 1 + 0.045 * C, 1 + 0.015 * C * T
    x, y, z = (L2 - L1) / SL, (C2 - C1) / SC, dH / SH
    return np.sqrt(np.maximum(x * x + y * y + z * z - np.sin(np.radians(2 * turn)) * RC * y * z, 0))


# ---------------------------------------------------------------- where the patches are

def turns(points):
    """The ways to read four clicked corner patches as (top-left, top-right, bottom-right, bottom-left) of a landscape
    card: clockwise, starting at either end of a long side."""
    p = np.asarray(points, np.float64)
    area = sum(p[i, 0] * p[(i + 1) % 4, 1] - p[(i + 1) % 4, 0] * p[i, 1] for i in range(4))
    if area < 0:                                        # clicked anticlockwise (y points down)
        p = p[[0, 3, 2, 1]]
    edge = [np.linalg.norm(p[(i + 1) % 4] - p[i]) for i in range(4)]
    first = 0 if edge[0] + edge[2] >= edge[1] + edge[3] else 1
    return [p[[(first + k + i) % 4 for i in range(4)]] for k in (0, 2)]


def patches(corners):
    """(centres (24, 2), half sides (24,)) of the sample squares, rows first, from the centres of the four corner
    patches in the order top-left, top-right, bottom-right, bottom-left (perspective followed)."""
    from app.editor.geometry import solve_homography
    unit = [(0, 0), (COLS - 1, 0), (COLS - 1, ROWS - 1), (0, ROWS - 1)]
    try:
        M = solve_homography(unit, [tuple(c) for c in corners])
    except ValueError as e:
        raise CardError("The four points do not make a card.") from e

    def at(x, y):
        q = M @ np.array([x, y, 1.0])
        return q[:2] / q[2]

    centres, half = [], []
    for row in range(ROWS):
        for col in range(COLS):
            c = at(col, row)
            step = min(np.linalg.norm(at(col + 0.5, row) - at(col - 0.5, row)),
                       np.linalg.norm(at(col, row + 0.5) - at(col, row - 0.5)))
            centres.append(c)
            half.append(SAMPLE * step)
    return np.array(centres), np.array(half)


# ---------------------------------------------------------------- the fit

def _solve(matrix, c, lab_ref):
    """The 3x3 matrix with the smallest average colour difference of c @ M.T from the reference (Levenberg-Marquardt
    on the square roots, so that the sum of squares is the sum of the differences)."""
    def residuals(v):
        return np.sqrt(delta_e(working_to_lab(c @ v.reshape(3, 3).T), lab_ref) + 1e-9)

    v = np.asarray(matrix, np.float64).ravel().copy()
    r = residuals(v)
    damping = 1e-2
    for _ in range(200):
        J = np.stack([(residuals(v + h) - r) / 1e-6 for h in np.eye(9) * 1e-6], axis=1)
        A, g = J.T @ J, J.T @ r
        step = np.linalg.solve(A + damping * (np.diag(np.diag(A)) + 1e-9 * np.eye(9)), -g)
        r_new = residuals(v + step)
        if r_new @ r_new < r @ r:
            gain = r @ r - r_new @ r_new
            v, r, damping = v + step, r_new, damping / 3
            if gain < 1e-7:
                break
        else:
            damping *= 4
            if damping > 1e8:
                break
    return v.reshape(3, 3)


def fit(values, card, as_shot_mul, cam_matrix, clipped=None):
    """values: (24, 3) camera RGB of the patches with the as-shot white balance applied; cam_matrix: the camera's own
    3x3 to the working space. Returns a dictionary: mul, matrix, exposure, de (24,), before (24,)."""
    ref = CARDS[card]
    values = np.asarray(values, np.float64)
    lab = np.array(ref["lab"])
    target = lab_to_working(lab)
    usable = np.ones(len(values), bool) if clipped is None else ~np.asarray(clipped, bool)
    greys = [i for i in ref["greys"][:-1] if usable[i]]         # not the darkest: stray light lifts it most
    if len(greys) < 2 or values[greys].min() <= 1e-5:
        raise CardError("The grey patches cannot be measured: too bright, too dark, or the points are misplaced.")
    w = np.median(values[greys, 1:2] / values[greys], axis=0)
    c = values * w
    luma = colour.LUMA_2020
    Y = np.maximum((c[greys] @ np.asarray(cam_matrix).T) @ luma, 1e-6)
    gain = float(np.exp(np.mean(np.log((target[greys] @ luma) / Y))))
    scaled = gain * c
    start = np.linalg.lstsq(scaled[usable], target[usable], rcond=None)[0].T
    matrix = _solve(start, scaled[usable], lab[usable])
    mul = np.asarray(as_shot_mul, np.float64)[:3] * w
    return {"mul": mul / mul[1], "matrix": matrix, "exposure": math.log2(gain),
            "de": delta_e(working_to_lab(scaled @ matrix.T), lab),
            "before": delta_e(working_to_lab(gain * (values @ np.asarray(cam_matrix).T)), lab)}


# ---------------------------------------------------------------- profiles

def _number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def shot_of(meta):
    """Shutter, aperture and ISO of a photo, None where the file does not say."""
    out = {}
    for key, tag in (("shutter", "ExposureTime"), ("aperture", "FNumber"), ("iso", "ISO")):
        v = (meta or {}).get(tag)
        out[key] = float(v) if _number(v) and v > 0 else None
    return out


def make(name, card, camera, meta, result):
    de, before = result["de"], result["before"]
    return {"name": name, "card": card, "camera": camera, "mul": [float(v) for v in result["mul"]],
            "matrix": [[float(v) for v in r] for r in result["matrix"]],
            "exposure": round(float(result["exposure"]), 2), "shot": shot_of(meta),
            "de": {"average": round(float(de.mean()), 2), "largest": round(float(de.max()), 2),
                   "before_average": round(float(before.mean()), 2), "before_largest": round(float(before.max()), 2)},
            "date": datetime.now().isoformat(timespec="seconds")}


def clean(data):
    """A usable profile from `data` (a file or a .sht), or None."""
    try:
        mul = [float(v) for v in data["mul"]]
        matrix = [[float(v) for v in r] for r in data["matrix"]]
        if (len(mul) != 3 or len(matrix) != 3 or any(len(r) != 3 for r in matrix) or min(mul) <= 0
                or not all(math.isfinite(v) for v in mul + sum(matrix, []))):
            return None
        shot, de = data.get("shot") or {}, data.get("de") or {}
        return {"name": str(data["name"]), "card": str(data.get("card", "")), "camera": str(data.get("camera", "")),
                "mul": mul, "matrix": matrix,
                "exposure": float(data["exposure"]) if _number(data.get("exposure")) else 0.0,
                "shot": {k: float(shot[k]) if _number(shot.get(k)) else None for k in ("shutter", "aperture", "iso")},
                "de": {k: float(v) for k, v in de.items() if _number(v)}, "date": str(data.get("date", ""))}
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


def exposure_for(profile, meta):
    """(EV for the Exposure slider, difference in EV made for the photo's settings). The card's exposure value, plus
    what the photo got less light than the card shot."""
    a, b = profile["shot"], shot_of(meta)
    difference = 0.0
    if all(a.values()) and all(b.values()):
        light = lambda s: s["shutter"] * s["iso"] / s["aperture"] ** 2
        difference = math.log2(light(a) / light(b))
        if abs(difference) < 0.05:
            difference = 0.0
    return round(min(3.0, max(-3.0, profile["exposure"] + difference)), 2), round(difference, 2)


def _file(folder, name):
    safe = "".join("-" if ch in '/\\\0' else ch for ch in name).strip().lstrip(".")
    return Path(folder) / f"{safe[:120] or 'card'}.json"


def saved(folder):
    """The profiles in the folder, newest first."""
    out = []
    try:
        entries = sorted(Path(folder).glob("*.json"))
    except OSError:
        return out
    for path in entries:
        try:
            profile = clean(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, UnicodeDecodeError, ValueError):
            profile = None
        if profile is None:
            log.warning("card profile %s cannot be read", path)
        else:
            out.append(profile)
    return sorted(out, key=lambda p: p["date"], reverse=True)


def free_name(folder, name):
    candidate, n = name, 2
    while _file(folder, candidate).exists():
        candidate, n = f"{name} {n}", n + 1
    return candidate


def save(folder, profile):
    """Raises CardError."""
    path = _file(folder, profile["name"])
    tmp = path.with_name(f".{path.name}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(profile, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    except OSError as e:
        raise CardError(f"The profile could not be saved: {e.strerror or e}") from e


def delete(folder, name):
    try:
        _file(folder, name).unlink(missing_ok=True)
    except OSError as e:
        raise CardError(f"The profile could not be deleted: {e.strerror or e}") from e


def rename(folder, old, new):
    """Returns the name it got."""
    profile = next((p for p in saved(folder) if p["name"] == old), None)
    if profile is None or not new or new == old:
        return old
    if _file(folder, new) != _file(folder, old):
        new = free_name(folder, new)
    profile["name"] = new
    previous = _file(folder, old)
    save(folder, profile)
    if previous != _file(folder, new):
        delete(folder, old)
    return new
