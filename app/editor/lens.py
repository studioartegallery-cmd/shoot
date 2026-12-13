# 1.1
"""Lens correction (spec 6.1): profiles from the lensfun database (lensfunpy), turned into a coarse grid of source
positions and a vignetting gain that the warp step reads. No Qt.

Database: the newest copy in ~/.local/share/shoot/lensfun if there is one, otherwise the
system's. The grid has one node every GRID_STEP pixels of the corrected picture; the correction is smooth, so reading it
between the nodes is exact to a small fraction of a pixel.

Two things lensfunpy 1.6 does not give and this module does itself:
  - its per-channel results have the wrong shape (they are really 3 channels x 2 coordinates);
  - it cannot apply vignetting, so the "pa" model is applied here: gain = 1 / (1 + k1 r^2 + k2 r^4 + k3 r^6) with
    r = 1 at the corner of the sensor the lens was measured on."""

import glob
import logging
import math
import re
import threading
from pathlib import Path

import numpy as np

log = logging.getLogger("shoot.editor")

GRID_STEP = 16
USER_DB = Path.home() / ".local" / "share" / "shoot" / "lensfun"
MANUAL_STRENGTH = 0.12                     # manual distortion at 100: this fraction at the corner


class LensGrid:
    """data: float32 (gh, gw, 8) = rx, ry, gx, gy, bx, by (source positions, continuous pixel coordinates), vignetting
    gain, unused. Node (i, j) belongs to the corrected position (i * step, j * step)."""

    def __init__(self, data, step=GRID_STEP):
        self.data = np.ascontiguousarray(data, np.float32)
        self.step = float(step)

    @property
    def size(self):
        return self.data.shape[1], self.data.shape[0]


def _tokens(name):
    """The numbers and the letters that tell two lenses apart."""
    text = name.lower().replace("–", "-")
    numbers = tuple(re.findall(r"\d+(?:\.\d+)?", text))
    flags = tuple(sorted(set(re.findall(r"\b(macro|usm|stm|is|l|di|dg|art|ii|iii)\b", text))))
    return numbers, flags


class LensDB:
    def __init__(self, folder=USER_DB):
        self.folder = Path(folder)
        self._db = None
        self._lock = threading.Lock()
        self.source = ""
        self.error = ""

    def db(self):
        """The lensfunpy database, loaded on first use. None when lensfunpy or its data are missing."""
        with self._lock:
            if self._db is None and not self.error:
                try:
                    import lensfunpy
                    files = sorted(glob.glob(str(self.folder / "*.xml")))
                    if files:
                        self._db = lensfunpy.Database(paths=files, load_common=False)
                        self.source = str(self.folder)
                    else:
                        self._db = lensfunpy.Database()
                        self.source = "the system's lensfun database"
                    log.info("lens database: %s", self.source)
                except Exception as e:                     # a missing library must not stop the editor
                    self.error = f"lens database not available: {e}"
                    log.warning("%s", self.error)
            return self._db

    def camera(self, maker, model):
        db = self.db()
        if db is None or not model:
            return None
        found = db.find_cameras(maker or None, model) or db.find_cameras(maker or None, model, loose_search=True)
        return found[0] if found else None

    def find(self, camera, lens_name):
        """The profile of the lens recorded in the file, or None. Only a lens with the same numbers is accepted."""
        db = self.db()
        if db is None or camera is None or not lens_name:
            return None
        want = _tokens(lens_name)
        best = None
        for lens in db.find_lenses(camera, None, lens_name, loose_search=True):
            have = _tokens(lens.model)
            if have[0] != want[0]:
                continue
            score = (len(set(have[1]) ^ set(want[1])), -lens.score)
            if best is None or score < best[0]:
                best = (score, lens)
        return best[1] if best else None

    def by_name(self, camera, profile):
        """The profile the user picked: {"maker", "model"}."""
        db = self.db()
        if db is None or camera is None or not profile:
            return None
        for lens in db.find_lenses(camera):
            if lens.maker == profile["maker"] and lens.model == profile["model"]:
                return lens
        return None

    def profiles(self, camera):
        """Every profile usable on this camera, as sorted (maker, model) pairs."""
        db = self.db()
        if db is None or camera is None:
            return []
        return sorted({(x.maker, x.model) for x in db.find_lenses(camera)}, key=lambda p: (p[0].lower(), p[1].lower()))


class LensInfo:
    """What the file and the database say about one photo."""

    def __init__(self, db, meta, profile=None):
        self.db = db
        self.lens_name = str(meta.get("LensModel") or meta.get("LensID") or "").strip()
        self.focal = _positive(meta.get("FocalLength"), 0.0)
        self.aperture = _positive(meta.get("FNumber"), 0.0)
        self.distance = _distance(meta)
        self.camera = db.camera(str(meta.get("Make") or ""), str(meta.get("Model") or "")) if db else None
        self.detected = db.find(self.camera, self.lens_name) if db else None
        self.chosen = db.by_name(self.camera, profile) if (db and profile) else None

    @property
    def lens(self):
        return self.chosen or self.detected

    @property
    def description(self):
        if self.lens is not None:
            return self.lens.model
        return f"No profile for {self.lens_name}" if self.lens_name else "No lens recorded in the file"


def _positive(v, default):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return default
    return f if f > 0 and math.isfinite(f) else default


def _distance(meta):
    """Focus distance in metres for the vignetting model; unknown or infinite counts as far away."""
    for key in ("FocusDistanceUpper", "FocusDistanceLower"):
        v = meta.get(key)
        if isinstance(v, str):
            v = v.split()[0]
        d = _positive(v, 0.0)
        if d:
            return min(d, 1000.0)
    return 1000.0


# ---------------------------------------------------------------- the grid

def _sample(field, x, y, x0, y0, step):
    """Bilinear reading of field (h, w, c), whose node (i, j) is at (x0 + i step, y0 + j step)."""
    h, w = field.shape[:2]
    gx = np.clip((x - x0) / step, 0, w - 1.000001)
    gy = np.clip((y - y0) / step, 0, h - 1.000001)
    ix, iy = gx.astype(np.int64), gy.astype(np.int64)
    fx, fy = (gx - ix)[..., None], (gy - iy)[..., None]
    a = field[iy, ix] * (1 - fx) + field[iy, ix + 1] * fx
    b = field[iy + 1, ix] * (1 - fx) + field[iy + 1, ix + 1] * fx
    return a * (1 - fy) + b * fy


def _sample_grid(field, qx, qy, x0, y0, step):
    """_sample at every crossing of the columns qx and the rows qy, one direction after the other (much faster)."""
    gx = np.clip((qx - x0) / step, 0, field.shape[1] - 1.000001)
    gy = np.clip((qy - y0) / step, 0, field.shape[0] - 1.000001)
    ix, iy = gx.astype(np.int64), gy.astype(np.int64)
    fx = (gx - ix).astype(np.float32)[None, :, None]
    fy = (gy - iy).astype(np.float32)[:, None, None]
    top, bottom = int(iy.min()), int(iy.max()) + 2
    rows = field[top:bottom]
    cols = rows[:, ix] * (1 - fx) + rows[:, ix + 1] * fx
    return cols[iy - top] * (1 - fy) + cols[iy - top + 1] * fy


def _lensfun_field(info, W, H, use_distortion, use_tca, x0, y0, nx, ny, step):
    """(ny, nx, 6) source positions of lensfun at the nodes, continuous coordinates."""
    import lensfunpy
    flags = 0
    if use_distortion:
        flags |= lensfunpy.ModifyFlags.DISTORTION
    if use_tca:
        flags |= lensfunpy.ModifyFlags.TCA
    mod = lensfunpy.Modifier(info.lens, info.camera.crop_factor, W, H)
    focal = info.focal or info.lens.min_focal
    mod.initialize(focal, info.aperture or 8.0, info.distance, scale=1.0, flags=flags, pixel_format=np.float32)
    width = (nx - 1) * int(step) + 1
    out = np.empty((ny, nx, 6), np.float32)
    ys = y0 + np.arange(ny) * step
    xs = x0 + np.arange(nx) * step
    for j, y in enumerate(ys):
        if use_tca:                                     # flat layout per pixel: rx ry gx gy bx by
            row = mod.apply_subpixel_geometry_distortion(x0 - 0.5, float(y) - 0.5, width, 1)
        else:
            row = mod.apply_geometry_distortion(x0 - 0.5, float(y) - 0.5, width, 1) if use_distortion else None
        if row is None:
            out[j] = np.stack([xs, np.full(nx, y)] * 3, axis=1)
            continue
        flat = row.reshape(width, -1)[::int(step)]
        if flat.shape[1] == 2:
            flat = np.tile(flat, (1, 3))
        out[j] = flat + 0.5
    return out


def _fit_zoom(field, x0, y0, step, W, H):
    """The smallest enlargement s with no blank border: the corrected pixel p then reads field(c + (p - c) / s)."""
    t = np.linspace(0.0, 1.0, 101)
    edge = np.concatenate([np.stack([t * W, np.zeros_like(t)], 1), np.stack([t * W, np.full_like(t, H)], 1),
                           np.stack([np.zeros_like(t), t * H], 1), np.stack([np.full_like(t, W), t * H], 1)])
    c = np.array([W / 2.0, H / 2.0])

    def inside(s):
        q = c + (edge - c) / s
        pos = _sample(field, q[:, 0], q[:, 1], x0, y0, step).reshape(-1, 3, 2)
        return bool((pos[..., 0] >= -0.01).all() and (pos[..., 0] <= W + 0.01).all()
                    and (pos[..., 1] >= -0.01).all() and (pos[..., 1] <= H + 0.01).all())

    lo, hi = 0.85, 1.4
    if not inside(hi):
        return hi
    if inside(lo):
        return lo
    for _ in range(24):
        mid = (lo + hi) / 2
        lo, hi = (lo, mid) if inside(mid) else (mid, hi)
    return hi


def build_grid(info, W, H, settings):
    """The grid for these lens settings, or None when nothing is to be corrected. W x H: the upright full picture."""
    if not settings.get("on"):
        return None
    has = info is not None and info.lens is not None and info.camera is not None
    use_dist = has and settings.get("distortion", True) and settings.get("distortion_amount", 100) > 0
    use_tca = has and settings.get("tca", True)
    use_vig = has and settings.get("vignetting", True) and settings.get("vignetting_amount", 100) > 0
    manual = 0 if has else settings.get("manual", 0)
    if not (use_dist or use_tca or use_vig or manual):
        return None
    step = GRID_STEP
    gw, gh = int(math.ceil(W / step)) + 1, int(math.ceil(H / step)) + 1
    xs = np.arange(gw) * float(step)
    ys = np.arange(gh) * float(step)
    px, py = np.meshgrid(xs, ys)
    cx, cy = W / 2.0, H / 2.0
    pos = np.stack([px, py] * 3, axis=2).astype(np.float64)

    if use_dist or use_tca:
        try:
            mx, my = int(math.ceil(0.2 * W / step)), int(math.ceil(0.2 * H / step))
            x0, y0 = -mx * step, -my * step
            # asking lensfun takes ~0.1 s; the amount slider only changes how the answer is used, so it is kept
            cache = getattr(info, "fields", None)
            if cache is None:
                cache = info.fields = {}
            key = (W, H, use_dist, use_tca)
            field = cache.get(key)
            if field is None:
                field = cache[key] = _lensfun_field(info, W, H, use_dist, use_tca, x0, y0, gw + 2 * mx, gh + 2 * my,
                                                    step)
            if use_dist and settings.get("distortion_amount", 100) != 100:
                nx, ny = np.meshgrid(x0 + np.arange(field.shape[1]) * step, y0 + np.arange(field.shape[0]) * step)
                ident = np.stack([nx, ny] * 3, axis=2)
                green = field[..., 2:4] - ident[..., 2:4]          # the distortion; red and blue keep their offset
                amount = settings["distortion_amount"] / 100.0
                field = (field + np.tile(green, (1, 1, 3)) * (amount - 1.0)).astype(np.float32)
            zoom = _fit_zoom(field, x0, y0, step, W, H) if use_dist else 1.0
            pos = _sample_grid(field, cx + (xs - cx) / zoom, cy + (ys - cy) / zoom, x0, y0, step)
        except Exception:
            log.exception("lens correction: the profile of %s could not be applied", info.lens_name)
    elif manual:
        k = -manual / 100.0 * MANUAL_STRENGTH
        half2 = cx * cx + cy * cy

        def bend(x, y):
            r2 = ((x - cx) ** 2 + (y - cy) ** 2) / half2
            f = 1 + k * r2
            return cx + (x - cx) * f, cy + (y - cy) * f

        m = 64
        nx, ny = np.meshgrid(np.arange(-m, gw + m) * float(step), np.arange(-m, gh + m) * float(step))
        bx, by = bend(nx, ny)
        field = np.stack([bx, by] * 3, axis=2).astype(np.float32)
        zoom = _fit_zoom(field, -m * step, -m * step, step, W, H)
        ax, ay = bend(cx + (px - cx) / zoom, cy + (py - cy) / zoom)
        pos = np.stack([ax, ay] * 3, axis=2)

    gain = np.ones((gh, gw), np.float64)
    if use_vig:
        focal = info.focal or info.lens.min_focal
        cal = info.lens.interpolate_vignetting(focal, info.aperture or 8.0, info.distance)
        if cal is not None:
            k1, k2, k3 = cal.terms[:3]
            rel = (info.lens.crop_factor or 1.0) / (info.camera.crop_factor or 1.0)
            r2 = ((pos[..., 2] - cx) ** 2 + (pos[..., 3] - cy) ** 2) / (cx * cx + cy * cy) * rel * rel
            c = 1 + k1 * r2 + k2 * r2 ** 2 + k3 * r2 ** 3
            g = 1.0 / np.maximum(c, 0.125)
            gain = np.maximum(0.0, 1 + settings.get("vignetting_amount", 100) / 100.0 * (g - 1))
    data = np.zeros((gh, gw, 8), np.float32)
    data[..., :6] = pos
    data[..., 6] = gain
    return LensGrid(data, step)
