# 1.2
"""Geometry of the editor (spec 5.3 step 5, 6.2 to 6.6): 90-degree rotation, four-point perspective, crop, scale and
frame, all folded into one 3x3 matrix so the picture is resampled only once. No Qt.

Coordinates are continuous pixel coordinates (pixel i covers i to i+1, its centre is at i + 0.5).
  base      the upright, lens-corrected full-resolution picture, W x H
  rotated   base turned by the 90-degree steps
  canvas    rotated after the perspective transform (same size as rotated)
  output    the cropped and scaled picture, without frame"""

import copy
import math

import numpy as np

from app.editor import units

CORNERS = ("top-left", "top-right", "bottom-right", "bottom-left")     # order of perspective["corners"]
MAX_OUTPUT_SIDE = 60000                                                # a mistyped size must not fill the memory
MAX_OUTPUT_PIXELS = 600_000_000


def rotated_size(W, H, k):
    return (H, W) if k % 2 else (W, H)


def rotation_matrix(W, H, k):
    """base -> rotated, k quarter turns clockwise."""
    k %= 4
    m = {0: [[1, 0, 0], [0, 1, 0]], 1: [[0, -1, H], [1, 0, 0]], 2: [[-1, 0, W], [0, -1, H]], 3: [[0, 1, 0], [-1, 0, W]]}[k]
    return np.array(m + [[0, 0, 1]], np.float64)


def solve_homography(src, dst):
    """The 3x3 matrix that takes the four src points to the four dst points. Raises ValueError for a degenerate set."""
    A, b = [], []
    for (x, y), (u, v) in zip(src, dst):
        A.append([x, y, 1, 0, 0, 0, -u * x, -u * y])
        b.append(u)
        A.append([0, 0, 0, x, y, 1, -v * x, -v * y])
        b.append(v)
    try:
        h = np.linalg.solve(np.array(A, np.float64), np.array(b, np.float64))
    except np.linalg.LinAlgError as e:
        raise ValueError("the four points do not span a rectangle") from e
    return np.append(h, 1.0).reshape(3, 3)


def apply_matrix(M, x, y):
    px, py, pw = M @ np.array([x, y, 1.0])
    return float(px / pw), float(py / pw)


def _convex(quad):
    """True for a convex quadrilateral given in order, turning clockwise on screen (y down)."""
    for i in range(4):
        (ax, ay), (bx, by), (cx, cy) = quad[i], quad[(i + 1) % 4], quad[(i + 2) % 4]
        if (bx - ax) * (cy - by) - (by - ay) * (cx - bx) <= 1e-9:
            return False
    return True


# ---------------------------------------------------------------- perspective

def guide_target(pers, corner):
    """The crossing of the guides for one corner, as fractions, or None while a needed guide is missing."""
    hs = sorted(v for v in pers["guides_h"] if v is not None)
    vs = sorted(v for v in pers["guides_v"] if v is not None)
    top = corner in (0, 1)
    left = corner in (0, 3)
    if len(hs) == 2:
        y = hs[0] if top else hs[1]
    elif len(hs) == 1 and (hs[0] < 0.5) == top:
        y = hs[0]
    else:
        return None
    if len(vs) == 2:
        x = vs[0] if left else vs[1]
    elif len(vs) == 1 and (vs[0] < 0.5) == left:
        x = vs[0]
    else:
        return None
    return [x, y]


IMAGE_CORNERS = ([0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0])


def perspective_points(pers):
    """(source fractions, destination fractions) of the four corners. An unplaced corner is the picture's own corner; a
    placed one goes to its guide crossing, or to the free point "d" where it was dropped."""
    src, dst = [], []
    for i, c in enumerate(pers["corners"]):
        if c is None:
            src.append(list(IMAGE_CORNERS[i]))
            dst.append(list(IMAGE_CORNERS[i]))
            continue
        target = c.get("d")
        if target is None:
            target = guide_target(pers, i)
        src.append(c["p"])
        dst.append(target if target is not None else c["p"])
    return src, dst


def perspective_matrix(pers, W, H):
    """rotated -> canvas, pixel coordinates of a W x H picture. Identity when nothing is placed or the points are
    unusable (then the second value is False)."""
    if all(c is None for c in pers["corners"]):
        return np.eye(3), True
    src, dst = perspective_points(pers)
    s = [(x * W, y * H) for x, y in src]
    d = [(x * W, y * H) for x, y in dst]
    if not (_convex(s) and _convex(d)):
        return np.eye(3), False
    try:
        M = solve_homography(s, d)
    except ValueError:
        return np.eye(3), False
    # the whole picture must stay on one side of the horizon, otherwise the transform folds it over
    w = [M[2, 0] * x + M[2, 1] * y + M[2, 2] for x, y in ((0, 0), (W, 0), (W, H), (0, H))]
    if min(w) <= 0.05:
        return np.eye(3), False
    return M, True


def apply_real_size(pers, W, H):
    """With a real size entered, the bottom guide moves so the guide rectangle has the artwork's shape (spec 6.3.6).
    When the picture is too low for that, the two vertical guides also come closer together.
    Returns a new perspective dictionary."""
    p = copy.deepcopy(pers)
    rs = p.get("real_size")
    hs, vs = p["guides_h"], p["guides_v"]
    if not rs or None in vs or all(v is None for v in hs):
        return p
    width = abs(vs[1] - vs[0]) * W
    height = width * rs[1] / rs[0] / H              # as a fraction of the picture height
    placed = sorted(v for v in hs if v is not None)
    top = placed[0]
    if height > 0.9:                                # not even the whole height would do: narrower
        centre = (vs[0] + vs[1]) / 2
        half = abs(vs[1] - vs[0]) / 2 * 0.9 / height
        p["guides_v"] = sorted([max(0.0, centre - half), min(1.0, centre + half)])
        height = 0.9
    if top + height > 0.999:                        # no room below: move the top guide up as far as needed
        top = max(0.0, min(top, 0.95 - height))
    p["guides_h"] = [top, min(1.0, top + height)]
    return p


def guide_rect(pers):
    """[x0, y0, x1, y1] of the four guides, or None."""
    hs, vs = pers["guides_h"], pers["guides_v"]
    if None in hs or None in vs:
        return None
    x0, x1 = sorted(vs)
    y0, y1 = sorted(hs)
    if x1 - x0 < 0.01 or y1 - y0 < 0.01:
        return None
    return [x0, y0, x1, y1]


def corner_area(u, v):
    """Which corner a press at fractions (u, v) belongs to (spec 6.3.4: by the area of the picture)."""
    return (0 if u < 0.5 else 1) if v < 0.5 else (3 if u < 0.5 else 2)


# ---------------------------------------------------------------- rotating the stored coordinates

def _turn_point(p, cw):
    u, v = p
    return [1.0 - v, u] if cw else [v, 1.0 - u]


def rotate_edits(edits, clockwise):
    """Turn the picture by 90 degrees: the rotation count and everything stored in picture fractions turn with it, so
    crop, guides and corners stay on the same part of the photo."""
    e = copy.deepcopy(edits)
    e["rotation"] = (e["rotation"] + (1 if clockwise else 3)) % 4
    pers = e["perspective"]
    old_h, old_v = pers["guides_h"], pers["guides_v"]
    if clockwise:        # horizontal guide y -> vertical guide 1 - y; vertical x -> horizontal x
        new_v = [None if y is None else 1.0 - y for y in old_h][::-1]
        new_h = list(old_v)
    else:                # horizontal y -> vertical y; vertical x -> horizontal 1 - x
        new_v = list(old_h)
        new_h = [None if x is None else 1.0 - x for x in old_v][::-1]
    pers["guides_h"], pers["guides_v"] = new_h, new_v
    corners = [None, None, None, None]
    for i, c in enumerate(pers["corners"]):
        j = (i + 1) % 4 if clockwise else (i + 3) % 4
        if c is not None:
            corners[j] = {"p": _turn_point(c["p"], clockwise),
                          "d": None if c.get("d") is None else _turn_point(c["d"], clockwise)}
    pers["corners"] = corners
    if pers["real_size"]:
        pers["real_size"] = pers["real_size"][::-1]
    rect = e["crop"]["rect"]
    if rect:
        a = _turn_point(rect[:2], clockwise)
        b = _turn_point(rect[2:], clockwise)
        e["crop"]["rect"] = [min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])]
    ratio = e["crop"]["ratio"]
    e["crop"]["ratio"] = {"3:2": "2:3", "2:3": "3:2"}.get(ratio, ratio)
    s = e["scale"]
    s["width_mm"], s["height_mm"] = s["height_mm"], s["width_mm"]
    return e


# ---------------------------------------------------------------- the whole chain

class Geometry:
    """Everything that follows from the edits for a base picture of W x H.

    variant "final": crop, scale and frame applied. variant "nocrop": lens, rotation and perspective only (the crop and
    perspective modes show this)."""

    def __init__(self, W, H, edits, default_ppi=300.0, variant="final"):
        self.W, self.H = int(W), int(H)
        self.variant = variant
        k = edits["rotation"]
        self.canvas_w, self.canvas_h = rotated_size(self.W, self.H, k)
        cw, ch = self.canvas_w, self.canvas_h
        R = rotation_matrix(self.W, self.H, k)
        P, self.perspective_ok = perspective_matrix(edits["perspective"], cw, ch)
        self.base_to_canvas = P @ R
        self.canvas_to_base = np.linalg.inv(self.base_to_canvas)

        rect = edits["crop"]["rect"] if variant == "final" else None
        if rect:
            x0 = max(0, min(cw - 1, round(rect[0] * cw)))
            y0 = max(0, min(ch - 1, round(rect[1] * ch)))
            x1 = max(x0 + 1, min(cw, round(rect[2] * cw)))
            y1 = max(y0 + 1, min(ch, round(rect[3] * ch)))
        else:
            x0, y0, x1, y1 = 0, 0, cw, ch
        self.crop = (x0, y0, x1 - x0, y1 - y0)
        frame = edits["frame"]
        self.inside = variant == "final" and frame["on"] and bool(frame.get("inside"))
        self.out_w, self.out_h, self.ppi = scaled_size(x1 - x0, y1 - y0, edits["scale"] if variant == "final" else None,
                                                       default_ppi, frame["width_mm"] if self.inside else 0.0)
        self.frame_px = (int(round(units.mm_to_px(frame["width_mm"], self.ppi)))
                         if variant == "final" and frame["on"] else 0)
        self.frame_px = min(self.frame_px, MAX_OUTPUT_SIDE // 4)

    @property
    def framed_size(self):
        return self.out_w + 2 * self.frame_px, self.out_h + 2 * self.frame_px

    @property
    def size(self):
        """The size Scale shows and sets: with the frame when the frame is inside it."""
        return self.framed_size if self.inside else (self.out_w, self.out_h)

    def out_to_base(self):
        """3x3: output pixel coordinates -> base coordinates."""
        x0, y0, w, h = self.crop
        S = np.array([[w / self.out_w, 0, x0], [0, h / self.out_h, y0], [0, 0, 1]], np.float64)
        return self.canvas_to_base @ S

    def render_to_base(self, z, ox=0, oy=0):
        """3x3: pixel coordinates of a picture rendered at scale z, starting at (ox, oy) of it -> base coordinates."""
        T = np.array([[1.0 / z, 0, ox / z], [0, 1.0 / z, oy / z], [0, 0, 1]], np.float64)
        return self.out_to_base() @ T


def scaled_size(cw, ch, scale, default_ppi, border_mm=0.0):
    """Output pixels and resolution for a cropped picture of cw x ch pixels (spec 6.5).

    resample on: pixels = physical size x resolution. resample off: the pixels stay, the resolution follows from the
    size. With linked sides the width decides and the height follows the crop's shape.

    border_mm: a frame on each side that the size includes, so the picture shrinks. Without a typed size the whole stays
    within the size the picture had on its own (one side may come out a little smaller: the shape is kept)."""
    ppi = float(default_ppi)
    if not scale:
        if not border_mm:
            return int(cw), int(ch), ppi
        scale = {}
    if scale.get("ppi"):
        ppi = float(scale["ppi"])
    w_mm, h_mm = scale.get("width_mm"), scale.get("height_mm")
    linked = scale.get("linked", True)
    if border_mm:
        natural = not w_mm and not h_mm
        if natural:
            w_mm, h_mm = cw / ppi * units.MM_PER_INCH, ch / ppi * units.MM_PER_INCH
        w_mm = max(1.0, w_mm - 2 * border_mm) if w_mm else w_mm
        h_mm = max(1.0, h_mm - 2 * border_mm) if h_mm else h_mm
        if natural and linked:                  # inside both sides, the shape kept
            if w_mm / cw <= h_mm / ch:
                h_mm = None
            else:
                w_mm = None
    if not scale.get("resample", True):
        if w_mm:
            ppi = cw * units.MM_PER_INCH / w_mm
        elif h_mm:
            ppi = ch * units.MM_PER_INCH / h_mm
        return int(cw), int(ch), ppi
    if not w_mm and not h_mm:
        return int(cw), int(ch), ppi
    if linked:
        if w_mm and h_mm and abs(w_mm / h_mm * ch / cw - 1.0) < 0.01:     # the artwork's size: both exactly
            w, h = units.mm_to_px(w_mm, ppi), units.mm_to_px(h_mm, ppi)
        elif w_mm:
            w = units.mm_to_px(w_mm, ppi)
            h = w * ch / cw
        else:
            h = units.mm_to_px(h_mm, ppi)
            w = h * cw / ch
    else:
        w = units.mm_to_px(w_mm, ppi) if w_mm else cw
        h = units.mm_to_px(h_mm, ppi) if h_mm else ch
    w, h = max(1.0, w), max(1.0, h)
    shrink = min(1.0, MAX_OUTPUT_SIDE / max(w, h), math.sqrt(MAX_OUTPUT_PIXELS / (w * h)))
    return max(1, int(round(w * shrink))), max(1, int(round(h * shrink))), ppi


def ratio_value(name, original, artwork):
    """Width / height of a crop ratio name (spec 6.4), or None for free."""
    if name == "original":
        return original
    if name == "artwork" and artwork:
        return artwork[0] / artwork[1]
    if ":" in name:
        a, b = name.split(":", 1)
        try:
            return float(a) / float(b)
        except (ValueError, ZeroDivisionError):
            return None
    return None
