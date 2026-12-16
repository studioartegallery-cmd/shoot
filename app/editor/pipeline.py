# 1.3
"""The fixed processing order (spec 5.3) and what can be kept between two renders (spec 5.5, 5.6). No Qt.

A Renderer turns (edits, variant, scale, rectangle) into pixels. Preview, zoomed view and export all go through the
same code, so they show the same picture:
  1. geometry: one warp from the decoded data (kept: a tone change does not redo it)
  2. tone: white balance, colour, exposure, colour equalizer, contrast, clarity, structure, base look, output colour
     space, RGB levels

Clarity works on a broad scale, so its guided filter is computed once on a small copy of the whole finished picture
(CLARITY_LONG pixels on the long side) and read from there by every render: the same result at any zoom and in the
export. Structure works on the rendered pixels; its radius follows the render scale, so it is exact from 100 % up and
an approximation below."""

import json
import math
import threading
from collections import OrderedDict

import numpy as np

from app import lightsensor
from app.editor import accel, card, colour, coloreq, geometry, lens, levels, params

CLARITY_LONG = 1536
TILE_ROWS = 1024
GEOMETRY_KEEP = 8
SENSOR_LONG = 3000          # the light sensor reads the picture at this size at most
SENSOR_DARK = 1.0 / 16      # green below this part of clipping: the shot is too dark to compare (4 stops under)


def _key(*parts):
    return json.dumps(parts, sort_keys=True, default=float)


class Picture:
    """The decoded photo as the renderers share it: the source data, the colour data and the lens."""

    def __init__(self, raw, source, lensdb, tuning):
        self.raw, self.source, self.lensdb = raw, source, lensdb
        self.developed = raw.developed
        self.white = 0.0                    # stops above middle grey that contrast leaves where it is; 0: none
        if self.developed:                  # a finished picture: no base look, grey and white where they are
            tuning = dict(tuning, base_exposure=0.0, base_saturation=1.0, middle_grey=0.18)
            self.white = math.log2(1.0 / 0.18)
        self.tuning = tuning
        self.W, self.H = source.W, source.H
        self.cam_matrix = colour.camera_to_working(raw.cam_xyz)
        self.wb = colour.WhiteBalance(raw.cam_xyz, tuning["wb_tint_scale"])
        self.as_shot = self.wb.from_mul(raw.mul)
        self.curve = colour.identity_lut() if self.developed else colour.base_curve_lut(tuning["base_curve"])
        self.flat = None if self.developed else colour.flat_lut()        # the look of a card profile (spec 6.11)
        self._grids = OrderedDict()
        self._lens = {}
        self._lock = threading.RLock()           # the render and the export thread share the lens data

    def lens_info(self, settings):
        profile = settings.get("profile")
        key = _key(profile)
        with self._lock:
            if key not in self._lens:
                self._lens[key] = lens.LensInfo(self.lensdb, self.raw.meta, profile)
            return self._lens[key]

    def lens_grid(self, settings):
        key = _key(settings)
        with self._lock:
            if key not in self._grids:
                info = self.lens_info(settings) if settings.get("on") else None
                self._grids[key] = lens.build_grid(info, self.W, self.H, settings)
                while len(self._grids) > 16:
                    self._grids.popitem(last=False)
            self._grids.move_to_end(key)
            return self._grids[key]


class Renderer:
    """One per thread."""

    def __init__(self, backend, picture, default_ppi=300.0):
        self.backend, self.picture = backend, picture
        self.default_ppi = default_ppi
        self._geom = OrderedDict()
        self._clarity = OrderedDict()

    # ---- geometry

    def geometry(self, edits, variant="final"):
        return geometry.Geometry(self.picture.W, self.picture.H, edits, self.default_ppi, variant)

    def _geom_key(self, edits, variant, geo):
        crop = edits["crop"]["rect"] if variant == "final" else None
        return _key(edits["lens"], edits["rotation"], edits["perspective"]["corners"],
                    edits["perspective"]["guides_h"], edits["perspective"]["guides_v"], crop, geo.out_w, geo.out_h)

    def _warp(self, edits, geo, z, rect, keep=True):
        x, y, w, h = rect
        key = _key(self._geom_key(edits, geo.variant, geo), geo.variant, z, rect)
        if keep and key in self._geom:
            self._geom.move_to_end(key)
            return self._geom[key]
        M = geo.render_to_base(z, x, y)
        level, ss = sampling(M, w, h, len(self.picture.source.levels))
        out = self.backend.warp(self.picture.source, level, M, self.picture.lens_grid(edits["lens"]), w, h, ss)
        if keep:
            self._geom[key] = out
            while len(self._geom) > GEOMETRY_KEEP:
                self._geom.popitem(last=False)
        return out

    # ---- tone

    def tone_params(self, edits, geo, z, space):
        pic, tu = self.picture, self.picture.tuning
        tp = accel.ToneParams()
        wb = edits["wb"]
        profile = None if pic.developed else edits.get("card")
        mul = None
        if wb["mode"] == "custom":
            mul = pic.wb.to_mul(wb["temp"], wb["tint"])
        elif profile:
            mul = np.array(profile["mul"])
        if mul is not None:
            tp.wb = (mul / pic.raw.mul).astype(np.float32)
        tp.matrix = (np.array(profile["matrix"]) if profile else pic.cam_matrix).astype(np.float32)
        tp.gain = float(2.0 ** (edits["exposure"] + (0.0 if profile else tu["base_exposure"])))
        tp.mid = 0.18 if profile else tu["middle_grey"]
        tp.lift = edits["black"] / 100.0 * tu["black_range"]
        tp.contrast = edits["contrast"] / 100.0 * tu["contrast_strength"]
        tp.contrast_width = tu["contrast_width"]
        tp.white = math.log2(1.0 / 0.18) if profile else pic.white
        c = edits["clarity"] / 100.0
        tp.clarity = c * (tu["clarity_strength"] if c > 0 else tu["clarity_soften"])
        tp.clarity_low, tp.clarity_high = tu["clarity_protect_low"], tu["clarity_protect_high"]
        s = edits["structure"] / 100.0
        exact = tu["structure_radius"] * max(geo.out_w, geo.out_h) * z
        tp.structure_radius = max(1, int(round(exact)))
        tp.structure = s * (tu["structure_strength"] if s > 0 else tu["structure_soften"]) * min(1.0, exact)
        tp.structure_eps = tu["structure_edge"] ** 2
        tp.structure_noise = tu["structure_noise"]
        tp.curve = pic.flat if profile else pic.curve
        tp.out_matrix = colour.from_working(space).astype(np.float32)
        xyz = colour.ADOBE_XYZ if space == colour.ADOBE else colour.SRGB_XYZ
        tp.out_luma = xyz[1].astype(np.float32)
        tp.space = space
        stops = np.array([edits[k] for k in params.CHANNELS], np.float64)
        if stops.any():                 # sRGB's red, green and blue, whatever the space of the output
            to_srgb = colour.from_working(colour.SRGB) @ np.linalg.inv(colour.from_working(space))
            tp.channels = (np.linalg.inv(to_srgb) @ np.diag(2.0 ** stops) @ to_srgb).astype(np.float32)
        tp.saturation = 1.0 if profile else tu["base_saturation"]
        if coloreq.active(edits["coloreq"]):
            tp.eq = coloreq.Equalizer(edits["coloreq"], z * geo.out_w / geo.crop[2])
        if levels.active(edits["levels"]):
            tp.levels = levels.Levels(edits["levels"])
            tp.to_srgb = (colour.from_working(colour.SRGB)
                          @ np.linalg.inv(colour.from_working(space))).astype(np.float32)
            tp.from_srgb = np.linalg.inv(tp.to_srgb).astype(np.float32)
        return tp

    def _clarity_coefficients(self, edits, geo):
        """(h, w, 2) slope and offset of the guided filter on the small copy of the whole picture."""
        import cv2
        key = _key(self._geom_key(edits, geo.variant, geo), geo.variant, edits["wb"], edits["exposure"],
                   edits["black"], edits["contrast"], edits.get("card"), edits["coloreq"])
        if key in self._clarity:
            self._clarity.move_to_end(key)
            return self._clarity[key]
        z = min(1.0, CLARITY_LONG / max(geo.out_w, geo.out_h))
        lw, lh = max(2, int(round(geo.out_w * z))), max(2, int(round(geo.out_h * z)))
        geom = self._warp(edits, geo, z, (0, 0, lw, lh))
        tp = self.tone_params(edits, geo, z, colour.SRGB)
        tp.clarity = 0.0
        lin, t = self.backend.linear(geom, tp)
        t = self.backend.t_array(t)
        tu = self.picture.tuning
        r = max(1, int(round(tu["clarity_radius"] * max(lw, lh))))

        def box(a):
            return cv2.boxFilter(a, -1, (2 * r + 1, 2 * r + 1), borderType=cv2.BORDER_REPLICATE)

        mean = box(t)
        var = np.maximum(box(t * t) - mean * mean, 0)
        a = var / (var + np.float32(tu["clarity_edge"] ** 2))
        out = np.ascontiguousarray(np.dstack([box(a), box(mean * (1 - a))]).astype(np.float32))
        self._clarity[key] = out
        while len(self._clarity) > 6:
            self._clarity.popitem(last=False)
        return out

    # ---- rendering

    def render(self, edits, variant="final", z=1.0, rect=None, space=colour.SRGB, bits=8, dither=False, keep=True,
               outside=False):
        """The picture (without frame) at scale z, or the rectangle (x, y, w, h) of that scaled picture.
        Returns (h, w, 4) uint8 or uint16; alpha 0 where there is no picture. outside: the rectangle may reach past the
        picture's edges, to show what the perspective has pushed out."""
        geo = self.geometry(edits, variant)
        full_w, full_h = scaled_dims(geo, z)
        x, y, w, h = rect if rect else (0, 0, full_w, full_h)
        if not outside:
            x, y = max(0, min(full_w - 1, x)), max(0, min(full_h - 1, y))
            w, h = max(1, min(full_w - x, w)), max(1, min(full_h - y, h))
        tp = self.tone_params(edits, geo, z, space)
        pad = 2 * tp.structure_radius + 1 if tp.structure else 0
        pad += tp.eq.pad if tp.eq else 0
        x0, y0, x1, y1 = x - pad, y - pad, x + w + pad, y + h + pad
        if not outside:
            x0, y0, x1, y1 = max(0, x0), max(0, y0), min(full_w, x1), min(full_h, y1)
        geom = self._warp(edits, geo, z, (x0, y0, x1 - x0, y1 - y0), keep)
        clarity = None
        if tp.clarity:
            coeff = self._clarity_coefficients(edits, geo)
            lh, lw = coeff.shape[:2]
            sx, sy = lw / (geo.out_w * z), lh / (geo.out_h * z)
            clarity = (coeff, sx, x0 * sx, sy, y0 * sy)
        lin, t = self.backend.linear(geom, tp, clarity)
        out = self.backend.finish(lin, t, tp, geom, bits, dither, (x0, y0))
        return out[y - y0:y - y0 + h, x - x0:x - x0 + w]

    def render_full(self, edits, space, bits, dither, progress=None):
        """The finished picture at full output resolution, computed in horizontal pieces (export)."""
        geo = self.geometry(edits)
        out = np.empty((geo.out_h, geo.out_w, 4), np.uint16 if bits == 16 else np.uint8)
        rows = min(TILE_ROWS, max(128, 8_000_000 // geo.out_w))
        for y in range(0, geo.out_h, rows):
            h = min(rows, geo.out_h - y)
            out[y:y + h] = self.render(edits, "final", 1.0, (0, y, geo.out_w, h), space, bits, dither, keep=False)
            if progress:
                progress((y + h) / geo.out_h)
        return out

    def pick_white(self, edits, variant, z, rect):
        """(temperature, tint) that make the average of this rectangle neutral, or None outside the picture."""
        geo = self.geometry(edits, variant)
        full_w, full_h = scaled_dims(geo, z)
        x, y, w, h = rect
        x, y = max(0, min(full_w - 1, x)), max(0, min(full_h - 1, y))
        w, h = max(1, min(full_w - x, w)), max(1, min(full_h - y, h))
        mean = self.backend.mean_camera(self._warp(edits, geo, z, (x, y, w, h), keep=False))
        if mean is None or mean.min() <= 1e-5:
            return None
        mul = self.picture.raw.mul * (mean[1] / mean)
        temp, tint = self.picture.wb.from_mul(mul)
        return float(temp), float(max(-200.0, min(200.0, tint)))


    def levels_input(self, edits, variant, z, rect=None):
        """(N, 3) encoded sRGB 0..1 of the picture as it comes into RGB levels (the rectangle of the picture at scale
        z, or all of it): for the histogram of that tool, its pickers and Auto."""
        before = dict(edits, levels=levels.defaults())
        out = self.render(before, variant, z, rect, colour.SRGB, 16, keep=False)
        return (out[..., :3][out[..., 3] > 0] / 65535.0).astype(np.float32)

    def _scene(self, edits, variant, z):
        """The colour equalizer's input at scale z, on the processor: (geometry array, rgb, lab, a, b, params)."""
        geo = self.geometry(edits, variant)
        w, h = scaled_dims(geo, z)
        geom = self.backend.array(self._warp(edits, geo, z, (0, 0, w, h)))
        tp = self.tone_params(edits, geo, z, colour.SRGB)
        rgb = accel.camera_colour(geom, tp)
        rgb[geom[..., 3] < 0] = 0
        lab = coloreq.to_lab(rgb)
        a, b = np.ascontiguousarray(lab[..., 1]), np.ascontiguousarray(lab[..., 2])
        eq = edits["coloreq"]
        r = int(round(eq["radius"] * z * geo.out_w / geo.crop[2])) if eq["filter"] else 0
        if r:
            light = np.ascontiguousarray(lab[..., 0])
            a, b = accel.guided(light, a, r, coloreq.EPS_HUE), accel.guided(light, b, r, coloreq.EPS_HUE)
        return geom, rgb, lab, a, b, tp

    def eq_map(self, edits, variant="final", long_side=1200):
        """For pointing at the picture: the hue (degrees) and brightness (luminance) of every place, as the
        equalizer sees them. Places are fractions of the picture without frame."""
        geo = self.geometry(edits, variant)
        z = min(1.0, long_side / max(geo.out_w, geo.out_h))
        geom, rgb, _, a, b, _ = self._scene(edits, variant, z)
        return {"hue": np.degrees(np.arctan2(b, a)) % 360.0, "chroma": np.hypot(a, b),
                "y": rgb @ colour.LUMA_2020.astype(np.float32), "valid": geom[..., 3] >= 0}

    def eq_view(self, edits, variant, z, rect, show):
        """A picture that explains the equalizer, (h, w, 4) uint8. show: "weight" (blue: a pixel is hardly changed
        in saturation and brightness, red: fully) or a tab's name (red where it raises, blue where it lowers)."""
        plain = dict(edits, coloreq=dict(edits["coloreq"], on=False), levels=levels.defaults())
        under = self.render(plain, variant, z, rect, colour.SRGB, 8)
        geo = self.geometry(edits, variant)
        full_w, full_h = scaled_dims(geo, z)
        x, y, w, h = rect if rect else (0, 0, full_w, full_h)
        x, y = max(0, min(full_w - 1, x)), max(0, min(full_h - 1, y))
        w, h = under.shape[1], under.shape[0]
        geom = self.backend.array(self._warp(edits, geo, z, (x, y, w, h), keep=False))
        tp = self.tone_params(edits, geo, z, colour.SRGB)
        rgb = accel.camera_colour(geom, tp)
        lab = coloreq.to_lab(np.maximum(rgb, 0))
        a, b = lab[..., 1], lab[..., 2]
        eqz = coloreq.Equalizer(edits["coloreq"], z * geo.out_w / geo.crop[2])
        grey = (under[..., :3] @ np.array([0.2126, 0.7152, 0.0722], np.float32))[..., None].astype(np.float32)
        grey = np.repeat(grey, 3, axis=2)
        red, blue = np.array([230, 50, 40], np.float32), np.array([40, 90, 230], np.float32)
        if show == "weight":
            k = coloreq.weight(lab, a, b, eqz)[..., None].astype(np.float32)
            colours = blue * (1 - k) + red * k
            mixed = 0.3 * grey + 0.7 * colours
        else:
            corr = coloreq.corrections(lab, a, b, eqz)
            i = coloreq.TABS.index(show)
            amount = corr[..., i] / (np.pi / 4 if show == "hue" else 0.5)
            if show == "hue":                           # a grey pixel has no hue to turn
                amount = amount * coloreq.weight(lab, a, b, eqz)
            k = np.clip(np.abs(amount), 0, 1)[..., None].astype(np.float32)
            mixed = grey * (1 - k) + np.where((amount > 0)[..., None], red, blue) * k
        out = under.copy()
        out[..., :3] = np.clip(mixed + 0.5, 0, 255).astype(np.uint8)
        out[under[..., 3] == 0] = 0
        return out

    def measure_boxes(self, edits, boxes):
        """The light sensor on the RAW: boxes as (u0, v0, u1, v1) fractions of the finished picture without frame.
        Returns (values, too bright, too dark): the median of the green channel in linear light, after lens correction
        and before any exposure or tone edit."""
        geo = self.geometry(edits, "final")
        z = min(1.0, SENSOR_LONG / max(geo.out_w, geo.out_h))
        W, H = scaled_dims(geo, z)
        dark_below = SENSOR_DARK * self.picture.raw.clip
        values, bright, dark = [], [], []
        for u0, v0, u1, v1 in boxes:
            w, h = max(3, min(W, int(round((u1 - u0) * W)))), max(3, min(H, int(round((v1 - v0) * H))))
            x, y = max(0, min(W - w, int(round(u0 * W)))), max(0, min(H - h, int(round(v0 * H))))
            a = self.backend.array(self._warp(edits, geo, z, (x, y, w, h), keep=False))
            inside = a[..., 3] >= 0
            green = a[..., 1][inside]
            values.append(float(np.median(green)) if green.size else 0.0)
            bright.append(bool(green.size and (a[..., 3][inside] > 0.5).mean() >= lightsensor.CLIP_SHARE))
            dark.append(values[-1] < dark_below)
        return values, bright, dark

    def measure_card(self, edits, points, name):
        """Fit a profile to the card whose corner patches are at `points` (fractions of the picture as shown with
        lens correction and rotation). Returns card.fit's dictionary plus "squares" (24 x 4 corners, fractions),
        "clipped" (24 flags). Raises card.CardError."""
        geo = self.geometry(edits, "nocrop")
        W, H = scaled_dims(geo, 1.0)
        corners = [(x * W, y * H) for x, y in points]
        best = None
        for turn in card.turns(corners):
            centres, half = card.patches(turn)
            values, clipped, squares = [], [], []
            for (x, y), r in zip(centres, half):
                side = max(3, int(round(2 * r)))
                x0, y0 = int(round(x - side / 2)), int(round(y - side / 2))
                if x0 < 0 or y0 < 0 or x0 + side > W or y0 + side > H:
                    raise card.CardError("A part of the card is outside the picture.")
                a = self.backend.array(self._warp(edits, geo, 1.0, (x0, y0, side, side), keep=False))
                inside = a[..., 3] >= 0
                if not inside.any():
                    raise card.CardError("A part of the card is outside the picture.")
                values.append(np.median(a[..., :3][inside], axis=0))
                clipped.append(bool((a[..., 3][inside] > 0.5).mean() > card.CLIPPED_SHARE))
                squares.append([[x0 / W, y0 / H], [(x0 + side) / W, y0 / H],
                                [(x0 + side) / W, (y0 + side) / H], [x0 / W, (y0 + side) / H]])
            try:
                result = card.fit(values, name, self.picture.raw.mul, self.picture.cam_matrix, clipped)
            except card.CardError as e:
                error = e
                continue
            if best is None or result["de"].mean() < best["de"].mean():
                best = dict(result, squares=squares, clipped=clipped)
        if best is None:
            raise error
        return best


def scaled_dims(geo, z):
    return max(1, int(round(geo.out_w * z))), max(1, int(round(geo.out_h * z)))


def sampling(M, w, h, levels):
    """(level, supersampling) for a warp with matrix M: how many source pixels one rendered pixel steps over."""
    def base(u, v):
        x, y, z = M @ np.array([u, v, 1.0])
        return np.array([x / z, y / z])

    p = base(w / 2, h / 2)
    step = max(np.linalg.norm(base(w / 2 + 1, h / 2) - p), np.linalg.norm(base(w / 2, h / 2 + 1) - p))
    if not math.isfinite(step) or step <= 0:
        step = 1.0
    level = min(levels - 1, max(0, int(math.floor(math.log2(step) + 1e-6)))) if step >= 2 else 0
    rest = step / (1 << level)
    ss = 1 if rest <= 1.2 else 2 if rest <= 2.4 else 3 if rest <= 3.6 else 4
    return level, ss
