# 1.3
"""The pixel work (spec 5.3, 5.6): on the graphics card through OpenCL, and the same maths with NumPy and OpenCV on the
processor. No Qt. The two give the same result within a small tolerance.

A backend object belongs to one thread (the render thread and the export thread each make their own); the decoded
picture (Source) may be shared between objects of the same kind.

Steps
  prepare   LibRaw's numbers -> upright float32 camera RGB plus a highlight weight, and half-size copies (levels)
  warp      one resampling step: rotation, perspective, crop, scale and lens correction (bicubic, a = -0.75, which is
            what OpenCV's INTER_CUBIC uses)
  linear    white balance, highlight neutralisation, conversion to linear Rec.2020, exposure, then contrast and
            clarity on log luminance ("t", in stops from middle grey)
  finish    structure (guided filter), base look curve, output colour space, RGB levels, rounding or dithering
The colour equalizer (app/editor/coloreq.py), when it is used, runs between the colour conversion and the tone part
of `linear`: `equalize` makes the picture after exposure, changes it, and the rest of `linear` goes on from that."""

import copy
import logging
import math
import os
import threading
import warnings
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from app.editor import colour, coloreq, levels

log = logging.getLogger("shoot.editor")

LEVELS = 4                              # full size, 1/2, 1/4, 1/8
OUTSIDE_T = -16.0                       # t of a pixel with no picture
CURVE_LO, CURVE_HI = colour.CURVE_LO, colour.CURVE_HI


class ToneParams:
    """Everything the per-pixel steps need; built by app/editor/pipeline.py."""

    def __init__(self):
        self.wb = np.ones(3, np.float32)        # new / as-shot multipliers
        self.matrix = np.eye(3, dtype=np.float32)       # camera -> Rec.2020
        self.gain = 1.0                         # exposure
        self.lift = 0.0                         # blacks: added after exposure
        self.mid = 0.075                        # middle grey (camera linear)
        self.contrast = 0.0                     # stops at the ends
        self.contrast_width = 1.6
        self.white = 0.0                        # finished picture: contrast leaves white (in stops) where it is
        self.clarity = 0.0                      # signed strength
        self.clarity_low, self.clarity_high = -5.0, 2.2
        self.structure = 0.0                    # signed strength
        self.structure_radius = 1               # pixels of the rendered picture
        self.structure_eps = 0.1225
        self.structure_noise = 0.06
        self.curve = None                       # float32 table over log2
        self.out_matrix = np.eye(3, dtype=np.float32)   # Rec.2020 -> output, linear
        self.out_luma = np.array([0.2126, 0.7152, 0.0722], np.float32)
        self.space = colour.SRGB
        self.saturation = 1.0                   # of the base look
        self.channels = None                    # 3x3 on the linear output: exposure of single colours
        self.eq = None                          # coloreq.Equalizer
        self.levels = None                      # levels.Levels
        self.to_srgb = self.from_srgb = np.eye(3, dtype=np.float32)    # linear output <-> linear sRGB, for levels

    def equalized(self):
        """The same for a picture that `equalize` has made: colour and exposure are done."""
        tp = copy.copy(self)
        tp.wb, tp.matrix = np.ones(3, np.float32), np.eye(3, dtype=np.float32)
        tp.gain, tp.lift, tp.eq = 1.0, 0.0, None
        return tp


def camera_colour(g, tp):
    """(h, w, 4) of the warp -> (h, w, 3) linear Rec.2020 after white balance, highlights, exposure and blacks."""
    c = g[..., :3] * tp.wb.astype(np.float32)
    top = c.max(axis=2, keepdims=True)
    k = np.clip(g[..., 3], 0, 1)[..., None]
    c += (top - c) * k
    c = c @ tp.matrix.astype(np.float32).T
    c *= np.float32(tp.gain)
    if tp.lift:
        c = np.maximum(c + np.float32(tp.lift), 0)
    return c


def guided(guide, p, r, eps):
    """He's guided filter: p smoothed, keeping the edges of `guide`."""
    import cv2

    def box(a):
        return cv2.boxFilter(a, -1, (2 * r + 1, 2 * r + 1), borderType=cv2.BORDER_REPLICATE)

    mean_i, mean_p = box(guide), box(p)
    var = np.maximum(box(guide * guide) - mean_i * mean_i, 0)
    a = (box(guide * p) - mean_i * mean_p) / (var + np.float32(eps))
    b = mean_p - a * mean_i
    return box(a) * guide + box(b)


class Level:
    def __init__(self, w, h, scale):
        self.w, self.h, self.scale = w, h, scale
        self.data = self.r = self.b = self.hl = None


class Source:
    def __init__(self, W, H):
        self.W, self.H = W, H
        self.levels = []


def highlight_range(raw):
    """(sat levels per channel in output units, low, high) for the highlight weight."""
    if raw.developed:                               # a finished picture has no highlights to repair
        return np.full(3, 1e9, np.float32), 0.5, 1.0
    lo = min(0.95 * raw.clip, 0.95)
    hi = max(min(1.04 * raw.clip, 0.995), lo + 0.02)
    return np.maximum(raw.mul, 1e-3).astype(np.float32), float(lo), float(hi)


def smoothstep(a, b, x):
    t = np.clip((x - a) / (b - a), 0.0, 1.0)
    return t * t * (3 - 2 * t)


# ====================================================================== processor

class CpuBackend:
    name = "cpu"

    def __init__(self, threads=None):
        self.threads = threads or os.cpu_count() or 4
        self.pool = ThreadPoolExecutor(self.threads)
        self.description = f"processor ({self.threads} threads)"

    def _bands(self, n, fn, minimum=64):
        """Run fn(a, b) over 0..n in bands on all cores."""
        step = max(minimum, -(-n // (self.threads * 2)))
        list(self.pool.map(lambda a: fn(a, min(n, a + step)), range(0, n, step)))

    def prepare(self, raw):
        import cv2
        cx, cy, cw, ch = raw.crop
        W, H = raw.size
        src = raw.rgb[cy:cy + ch, cx:cx + cw]
        if raw.flip == 3:
            src = src[::-1, ::-1]
        elif raw.flip == 5:
            src = src.transpose(1, 0, 2)[::-1]
        elif raw.flip == 6:
            src = src.transpose(1, 0, 2)[:, ::-1]
        sat, lo, hi = highlight_range(raw)
        rgb = np.empty((H, W, 3), np.float32)
        hl = np.empty((H, W), np.float32)

        def band(a, b):
            v = src[a:b].astype(np.float32) * np.float32(raw.norm)
            rgb[a:b] = v
            hl[a:b] = smoothstep(lo, hi, (v / sat).max(axis=2))

        self._bands(H, band)
        out = Source(W, H)
        for i in range(LEVELS):
            if i:
                w, h = max(1, rgb.shape[1] // 2), max(1, rgb.shape[0] // 2)
                rgb = cv2.resize(rgb[:h * 2, :w * 2], (w, h), interpolation=cv2.INTER_AREA)
                hl = cv2.resize(hl[:h * 2, :w * 2], (w, h), interpolation=cv2.INTER_AREA)
            level = Level(rgb.shape[1], rgb.shape[0], 1.0 / (1 << i))
            level.data, level.hl = rgb, hl
            level.r, level.b = np.ascontiguousarray(rgb[..., 0]), np.ascontiguousarray(rgb[..., 2])
            out.levels.append(level)
        return out

    def warp(self, source, level, M, grid, ow, oh, ss):
        import cv2
        lv = source.levels[level]
        W, H = float(source.W), float(source.H)
        M = np.asarray(M, np.float32)
        out = np.empty((oh, ow, 4), np.float32)
        planes = None
        if grid is not None:
            planes = [np.ascontiguousarray(grid.data[..., k]) for k in range(7)]
            tca = not (np.array_equal(planes[0], planes[2]) and np.array_equal(planes[4], planes[2])
                       and np.array_equal(planes[1], planes[3]) and np.array_equal(planes[5], planes[3]))

        def band(a, b):
            h = b - a
            total = np.zeros((h, ow, 4), np.float32)
            count = np.zeros((h, ow), np.float32)
            for sy in range(ss):
                for sx in range(ss):
                    u = np.arange(ow, dtype=np.float32)[None, :] + np.float32((sx + 0.5) / ss)
                    v = np.arange(a, b, dtype=np.float32)[:, None] + np.float32((sy + 0.5) / ss)
                    z = M[2, 0] * u + M[2, 1] * v + M[2, 2]
                    with np.errstate(divide="ignore", invalid="ignore"):
                        X = (M[0, 0] * u + M[0, 1] * v + M[0, 2]) / z
                        Y = (M[1, 0] * u + M[1, 1] * v + M[1, 2]) / z
                    ok = (z > 0) & (X >= -0.001) & (X <= W + 0.001) & (Y >= -0.001) & (Y <= H + 0.001)
                    X, Y = np.where(ok, X, 0).astype(np.float32), np.where(ok, Y, 0).astype(np.float32)
                    if planes is None:
                        rx = gx = bx = X
                        ry = gy = by = Y
                        gain = None
                    else:
                        mx, my = X / np.float32(grid.step), Y / np.float32(grid.step)

                        def look(k):
                            return cv2.remap(planes[k], mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)

                        gx, gy, gain = look(2), look(3), look(6)
                        rx, ry, bx, by = (look(0), look(1), look(4), look(5)) if tca else (gx, gy, gx, gy)
                    ok &= (gx >= -0.5) & (gx <= W + 0.5) & (gy >= -0.5) & (gy <= H + 0.5)

                    def sample(plane, x, y, how=cv2.INTER_CUBIC):
                        return cv2.remap(plane, x * np.float32(lv.scale) - np.float32(0.5),
                                         y * np.float32(lv.scale) - np.float32(0.5), how,
                                         borderMode=cv2.BORDER_REPLICATE)

                    px = sample(lv.data, gx, gy)
                    if rx is not gx:
                        px[..., 0] = sample(lv.r, rx, ry)
                        px[..., 2] = sample(lv.b, bx, by)
                    if gain is not None:
                        px *= gain[..., None]
                    px[~ok] = 0
                    total[..., :3] += px
                    total[..., 3] += np.where(ok, sample(lv.hl, gx, gy, cv2.INTER_LINEAR), 0)
                    count += ok
            covered = count * 2 >= ss * ss
            total /= np.maximum(count, 1)[..., None]
            total[~covered] = (0, 0, 0, -1)
            out[a:b] = total

        self._bands(oh, band)
        return out

    def linear(self, geom, tp, clarity=None):
        """(lin (h, w, 4) = rgb after exposure and t0, t (h, w))."""
        if tp.eq is not None:
            geom, tp = self.equalize(geom, tp), tp.equalized()
        h, w = geom.shape[:2]
        lin = np.empty((h, w, 4), np.float32)
        t = np.empty((h, w), np.float32)
        lum = colour.LUMA_2020.astype(np.float32)

        def band(a, b):
            g = geom[a:b]
            outside = g[..., 3] < 0
            c = camera_colour(g, tp)
            y = c @ lum
            t0 = np.log2(np.maximum(y, 1e-6) / np.float32(tp.mid))
            if tp.contrast:
                bend = np.float32(tp.contrast) * np.tanh(t0 / np.float32(tp.contrast_width))
                if tp.white:
                    bend = bend * (1 - np.clip(t0 / np.float32(tp.white), 0, 1) ** 2)
                tt = t0 + bend
            else:
                tt = t0.copy()
            if tp.clarity and clarity is not None:
                ab, sx, tx, sy, ty = clarity
                base_a, base_b = _bilinear2(ab, np.arange(w) * sx + 0.5 * sx + tx,
                                            np.arange(a, b) * sy + 0.5 * sy + ty)
                base = base_a * tt + base_b
                wgt = (smoothstep(tp.clarity_low - 1, tp.clarity_low + 1, base)
                       * (1 - smoothstep(tp.clarity_high - 0.8, tp.clarity_high + 0.8, base)))
                tt = tt + np.float32(tp.clarity) * wgt * (tt - base)
            c[outside] = 0
            tt[outside] = OUTSIDE_T
            t0[outside] = OUTSIDE_T
            lin[a:b, :, :3] = c
            lin[a:b, :, 3] = t0
            t[a:b] = tt

        self._bands(h, band)
        return lin, t

    def equalize(self, geom, tp):
        """(h, w, 4): the picture after exposure with the colour equalizer on it, ready for the rest of `linear`."""
        eqz = tp.eq
        h, w = geom.shape[:2]
        rgb = np.empty((h, w, 3), np.float32)
        lab = np.empty((h, w, 3), np.float32)
        corr = np.empty((h, w, 3), np.float32)
        out = np.empty((h, w, 4), np.float32)

        def first(a, b):
            rgb[a:b] = camera_colour(geom[a:b], tp)
            rgb[a:b][geom[a:b, :, 3] < 0] = 0
            lab[a:b] = coloreq.to_lab(rgb[a:b])

        self._bands(h, first)
        light = np.ascontiguousarray(lab[..., 0])
        pa, pb = np.ascontiguousarray(lab[..., 1]), np.ascontiguousarray(lab[..., 2])
        if eqz.radius_hue:
            pa = guided(light, pa, eqz.radius_hue, coloreq.EPS_HUE)
            pb = guided(light, pb, eqz.radius_hue, coloreq.EPS_HUE)
        self._bands(h, lambda a, b: corr.__setitem__(slice(a, b),
                                                     coloreq.corrections(lab[a:b], pa[a:b], pb[a:b], eqz)))
        if eqz.radius_effect:
            for k in range(3):
                corr[..., k] = guided(light, np.ascontiguousarray(corr[..., k]), eqz.radius_effect,
                                      coloreq.EPS_EFFECT)

        def last(a, b):
            out[a:b, :, :3] = coloreq.apply(rgb[a:b], lab[a:b], corr[a:b], eqz)
            out[a:b, :, 3] = np.where(geom[a:b, :, 3] < 0, -1.0, 0.0)

        self._bands(h, last)
        return out

    def t_array(self, t):
        return t

    def array(self, geom):
        """What warp made, as an array (h, w, 4)."""
        return geom

    def finish(self, lin, t, tp, geom, bits=8, dither=False, offset=(0, 0)):
        """(h, w, 4) uint8 or uint16; alpha is 0 where there is no picture."""
        import cv2
        h, w = t.shape
        q = None
        if tp.structure:
            r = int(tp.structure_radius)

            def box(a):
                return cv2.boxFilter(a, -1, (2 * r + 1, 2 * r + 1), borderType=cv2.BORDER_REPLICATE)

            mean = box(t)
            var = np.maximum(box(t * t) - mean * mean, 0)
            a = var / (var + np.float32(tp.structure_eps))
            q = box(a) * t + box(mean * (1 - a))
        top = 65535 if bits == 16 else 255
        out = np.empty((h, w, 4), np.uint16 if bits == 16 else np.uint8)
        M = tp.out_matrix.astype(np.float32)
        luma = tp.out_luma.astype(np.float32)
        curve = tp.curve
        n = len(curve)
        low = np.float32(2.0 ** CURVE_LO)

        def look(v):
            lv = np.log2(np.maximum(v, low))
            pos = np.clip((lv - CURVE_LO) / (CURVE_HI - CURVE_LO) * (n - 1), 0, n - 1.001)
            i = pos.astype(np.int32)
            f = (pos - i).astype(np.float32)
            y = curve[i] * (1 - f) + curve[i + 1] * f
            return np.where(v < low, curve[0] * np.maximum(v, 0) / low, y).astype(np.float32)

        def band(a, b):
            tt = t[a:b]
            if q is not None:
                d = tt - q[a:b]
                wgt = smoothstep(tp.clarity_low - 1, tp.clarity_low + 1, tt)
                if tp.structure > 0:
                    wgt = wgt * d * d / (d * d + np.float32(tp.structure_noise) ** 2)
                tt = tt + np.float32(tp.structure) * wgt * d
            gain = np.exp2(tt - lin[a:b, :, 3])
            c = np.maximum(lin[a:b, :, :3] * gain[..., None], 0)
            mx = c.max(axis=2)
            mn = c.min(axis=2)
            hi, lo = look(mx), look(mn)
            span = mx - mn
            scale = np.where(span > 1e-9, (hi - lo) / np.maximum(span, 1e-9), 0)
            v = lo[..., None] + (c - mn[..., None]) * scale[..., None]
            v = np.where((span > 1e-9)[..., None], v, hi[..., None])
            o = v.astype(np.float32) @ M.T
            y = o @ luma
            o = y[..., None] + (o - y[..., None]) * np.float32(tp.saturation)
            small = o.min(axis=2)
            k = np.where(small < 0, y / np.maximum(y - small, 1e-9), 1.0)
            o = np.clip(y[..., None] + (o - y[..., None]) * k[..., None], 0, 1)
            if tp.channels is not None:
                o = np.clip(o @ tp.channels.T, 0, 1)
            if tp.levels is not None:
                s = colour.encode(o @ tp.to_srgb.T, colour.SRGB).astype(np.float32)
                s = colour.decode(levels.apply(s, tp.levels), colour.SRGB).astype(np.float32)
                o = np.clip(s @ tp.from_srgb.T, 0, 1)
            enc = colour.encode(o, tp.space).astype(np.float32) * top
            if dither:
                enc += _tpdf(offset[0], offset[1] + a, w, b - a) * np.clip(np.minimum(enc, top - enc), 0, 1)
            px = np.clip(np.floor(enc + 0.5), 0, top)
            inside = geom[a:b, :, 3] >= 0
            px[~inside] = 0
            out[a:b, :, :3] = px
            out[a:b, :, 3] = np.where(inside, top, 0)

        self._bands(h, band)
        return out

    def mean_camera(self, geom):
        inside = geom[..., 3] >= 0
        if not inside.any():
            return None
        return geom[..., :3][inside].astype(np.float64).mean(axis=0)


def _bilinear2(ab, x, y):
    """The two planes of ab (h, w, 2) at every (x[i], y[j]); node centres at integers + 0.5 -> index = pos - 0.5."""
    h, w = ab.shape[:2]
    gx = np.clip(np.asarray(x, np.float32) - 0.5, 0, w - 1.001)
    gy = np.clip(np.asarray(y, np.float32) - 0.5, 0, h - 1.001)
    ix, iy = gx.astype(np.int32), gy.astype(np.int32)
    fx, fy = (gx - ix)[None, :], (gy - iy)[:, None]
    out = []
    for k in range(2):
        p = ab[..., k]
        top = p[iy][:, ix] * (1 - fx) + p[iy][:, ix + 1] * fx
        bot = p[iy + 1][:, ix] * (1 - fx) + p[iy + 1][:, ix + 1] * fx
        out.append(top * (1 - fy) + bot * fy)
    return out


def _hash(x, y, c):
    h = (x.astype(np.uint32) * np.uint32(73856093)) ^ (y.astype(np.uint32) * np.uint32(19349663)) ^ np.uint32(c)
    h ^= h >> np.uint32(13)
    h *= np.uint32(1274126177)
    h ^= h >> np.uint32(16)
    return (h >> np.uint32(8)).astype(np.float32) / np.float32(16777216.0)


def _tpdf(ox, oy, w, h):
    """Triangular noise of +-1 step, the same for the same pixel however the picture is cut into pieces."""
    x = np.arange(ox, ox + w, dtype=np.uint32)[None, :].repeat(h, 0)
    y = np.arange(oy, oy + h, dtype=np.uint32)[:, None].repeat(w, 1)
    with np.errstate(over="ignore"):
        return np.stack([_hash(x, y, 83492791 * (c + 1) % (1 << 32)) + _hash(x, y, 2971215073 + c) - 1
                         for c in range(3)], axis=2)


# ====================================================================== graphics card


def _defines():
    """Numbers the kernels share with the processor's code."""
    lines = [f"#define LEVELS_N {levels.TABLE_N}", f"#define LEVELS_HI ({levels.TABLE_HI:.8f}f)",
             f"#define EQ_N {coloreq.LUT_N}"]
    for name, m in (("TO_LMS", coloreq.TO_LMS), ("TO_LAB", coloreq.TO_LAB), ("FROM_LAB", coloreq.FROM_LAB),
                    ("FROM_LMS", coloreq.FROM_LMS)):
        for i, r in enumerate(m):
            lines.append(f"#define {name}{i} ((float3)({r[0]:.9e}f, {r[1]:.9e}f, {r[2]:.9e}f))")
    return "\n".join(lines) + "\n"


KERNELS = r"""
#define CURVE_LO (-16.0f)
#define CURVE_HI (3.0f)
#define OUTSIDE_T (-16.0f)

static float4 cubic_weights(float t) {
    const float A = -0.75f;
    float4 w;
    w.s0 = ((A * (t + 1) - 5 * A) * (t + 1) + 8 * A) * (t + 1) - 4 * A;
    w.s1 = ((A + 2) * t - (A + 3)) * t * t + 1;
    w.s2 = ((A + 2) * (1 - t) - (A + 3)) * (1 - t) * (1 - t) + 1;
    w.s3 = 1.0f - w.s0 - w.s1 - w.s2;
    return w;
}

static float4 cubic(__global const float4 *src, int sw, int sh, float2 p) {
    int ix = (int)floor(p.x), iy = (int)floor(p.y);
    float4 wx = cubic_weights(p.x - ix), wy = cubic_weights(p.y - iy);
    int x0 = clamp(ix - 1, 0, sw - 1), x1 = clamp(ix, 0, sw - 1);
    int x2 = clamp(ix + 1, 0, sw - 1), x3 = clamp(ix + 2, 0, sw - 1);
    float wys[4] = {wy.s0, wy.s1, wy.s2, wy.s3};
    float4 sum = 0;
    for (int j = 0; j < 4; j++) {
        __global const float4 *row = src + (size_t)clamp(iy - 1 + j, 0, sh - 1) * sw;
        sum += wys[j] * (wx.s0 * row[x0] + wx.s1 * row[x1] + wx.s2 * row[x2] + wx.s3 * row[x3]);
    }
    return sum;
}

static float linear_w(__global const float4 *src, int sw, int sh, float2 p) {
    int ix = (int)floor(p.x), iy = (int)floor(p.y);
    float fx = p.x - ix, fy = p.y - iy;
    int x0 = clamp(ix, 0, sw - 1), x1 = clamp(ix + 1, 0, sw - 1);
    int y0 = clamp(iy, 0, sh - 1), y1 = clamp(iy + 1, 0, sh - 1);
    float a = mix(src[(size_t)y0 * sw + x0].w, src[(size_t)y0 * sw + x1].w, fx);
    float b = mix(src[(size_t)y1 * sw + x0].w, src[(size_t)y1 * sw + x1].w, fx);
    return mix(a, b, fy);
}

__kernel void prepare(__global const ushort *rgb, int cols, int crop_x, int crop_y, int cw, int ch, int flip,
                      float norm, float4 sat, float lo, float hi, __global float4 *out, int W) {
    int x = get_global_id(0), y = get_global_id(1);
    int sx = x, sy = y;
    if (flip == 3) { sx = cw - 1 - x; sy = ch - 1 - y; }
    else if (flip == 5) { sx = cw - 1 - y; sy = x; }
    else if (flip == 6) { sx = y; sy = ch - 1 - x; }
    float3 v = convert_float3(vload3((size_t)(sy + crop_y) * cols + sx + crop_x, rgb)) * norm;
    float m = max(v.x / sat.x, max(v.y / sat.y, v.z / sat.z));
    out[(size_t)y * W + x] = (float4)(v, smoothstep(lo, hi, m));
}

__kernel void halve(__global const float4 *in, int sw, __global float4 *out, int w) {
    int x = get_global_id(0), y = get_global_id(1);
    size_t i = (size_t)(2 * y) * sw + 2 * x;
    out[(size_t)y * w + x] = 0.25f * (in[i] + in[i + 1] + in[i + sw] + in[i + sw + 1]);
}

__kernel void warp(__global const float4 *src, int sw, int sh, float lscale, __global const float8 *grid, int gw,
                   int gh, float step, int use_grid, int tca, float4 m0, float4 m1, float4 m2, int ss, float W,
                   float H, __global float4 *out) {
    int i = get_global_id(0), j = get_global_id(1);
    float3 sum = 0;
    float hs = 0;
    int n = 0;
    for (int b = 0; b < ss; b++) {
        for (int a = 0; a < ss; a++) {
            float u = i + (a + 0.5f) / ss, v = j + (b + 0.5f) / ss;
            float z = m2.x * u + m2.y * v + m2.z;
            if (!(z > 0)) continue;
            float X = (m0.x * u + m0.y * v + m0.z) / z, Y = (m1.x * u + m1.y * v + m1.z) / z;
            if (!(X >= -0.001f && X <= W + 0.001f && Y >= -0.001f && Y <= H + 0.001f)) continue;
            float2 pr = (float2)(X, Y), pg = pr, pb = pr;
            float gain = 1.0f;
            if (use_grid) {
                float gx = clamp(X / step, 0.0f, (float)(gw - 1)), gy = clamp(Y / step, 0.0f, (float)(gh - 1));
                int ix = min((int)gx, gw - 2), iy = min((int)gy, gh - 2);
                float fx = gx - ix, fy = gy - iy;
                float8 top = grid[iy * gw + ix] * (1 - fx) + grid[iy * gw + ix + 1] * fx;
                float8 bot = grid[(iy + 1) * gw + ix] * (1 - fx) + grid[(iy + 1) * gw + ix + 1] * fx;
                float8 g = top * (1 - fy) + bot * fy;
                pr = g.s01; pg = g.s23; pb = g.s45; gain = g.s6;
            }
            if (!(pg.x >= -0.5f && pg.x <= W + 0.5f && pg.y >= -0.5f && pg.y <= H + 0.5f)) continue;
            float2 q = pg * lscale - 0.5f;
            float4 c = cubic(src, sw, sh, q);
            if (tca) {
                c.x = cubic(src, sw, sh, pr * lscale - 0.5f).x;
                c.z = cubic(src, sw, sh, pb * lscale - 0.5f).z;
            }
            sum += c.xyz * gain;
            hs += linear_w(src, sw, sh, q);
            n++;
        }
    }
    size_t o = (size_t)j * get_global_size(0) + i;
    out[o] = (2 * n >= ss * ss) ? (float4)(sum / n, hs / n) : (float4)(0, 0, 0, -1);
}

static float3 camera_colour(float4 g, float4 wb, float4 m0, float4 m1, float4 m2, float gain, float lift) {
    float3 c = g.xyz * wb.xyz;
    float top = max(c.x, max(c.y, c.z));
    c += ((float3)(top) - c) * clamp(g.w, 0.0f, 1.0f);
    c = (float3)(dot(m0.xyz, c), dot(m1.xyz, c), dot(m2.xyz, c)) * gain;
    if (lift != 0) c = max(c + lift, 0.0f);
    return c;
}

__kernel void linear_stage(__global const float4 *geom, float4 wb, float4 m0, float4 m1, float4 m2, float gain,
                           float mid, float contrast, float cwidth, float clarity, float clow, float chigh,
                           __global const float2 *ab, int lw, int lh, float4 map, __global float4 *lin,
                           __global float *t, float lift, float white) {
    int i = get_global_id(0), j = get_global_id(1);
    size_t o = (size_t)j * get_global_size(0) + i;
    float4 g = geom[o];
    if (g.w < 0) {
        lin[o] = (float4)(0, 0, 0, OUTSIDE_T);
        t[o] = OUTSIDE_T;
        return;
    }
    float3 c = camera_colour(g, wb, m0, m1, m2, gain, lift);
    float y = 0.2627002f * c.x + 0.6779981f * c.y + 0.0593017f * c.z;
    float t0 = log2(max(y, 1e-6f) / mid);
    float tt = t0;
    if (contrast != 0) {
        float bend = contrast * tanh(t0 / cwidth);
        if (white > 0) { float u = clamp(t0 / white, 0.0f, 1.0f); bend *= 1 - u * u; }
        tt = t0 + bend;
    }
    if (clarity != 0) {
        float px = clamp((i + 0.5f) * map.x + map.y - 0.5f, 0.0f, lw - 1.001f);
        float py = clamp((j + 0.5f) * map.z + map.w - 0.5f, 0.0f, lh - 1.001f);
        int ix = (int)px, iy = (int)py;
        float fx = px - ix, fy = py - iy;
        float2 up = mix(ab[iy * lw + ix], ab[iy * lw + ix + 1], fx);
        float2 dn = mix(ab[(iy + 1) * lw + ix], ab[(iy + 1) * lw + ix + 1], fx);
        float2 k = mix(up, dn, fy);
        float base = k.x * tt + k.y;
        float w = smoothstep(clow - 1, clow + 1, base) * (1 - smoothstep(chigh - 0.8f, chigh + 0.8f, base));
        tt += clarity * w * (tt - base);
    }
    lin[o] = (float4)(c, t0);
    t[o] = tt;
}

__kernel void box_h(__global const float *in, __global float *out, int r) {
    int x = get_global_id(0), y = get_global_id(1), w = get_global_size(0);
    float s = 0;
    for (int k = -r; k <= r; k++) s += in[(size_t)y * w + clamp(x + k, 0, w - 1)];
    out[(size_t)y * w + x] = s / (2 * r + 1);
}

__kernel void box_v(__global const float *in, __global float *out, int r) {
    int x = get_global_id(0), y = get_global_id(1), w = get_global_size(0), h = get_global_size(1);
    float s = 0;
    for (int k = -r; k <= r; k++) s += in[(size_t)clamp(y + k, 0, h - 1) * w + x];
    out[(size_t)y * w + x] = s / (2 * r + 1);
}

__kernel void square(__global const float *in, __global float *out) {
    size_t i = get_global_id(0);
    out[i] = in[i] * in[i];
}

__kernel void coefficients(__global float *mean, __global float *meansq, float eps) {
    size_t i = get_global_id(0);
    float m = mean[i];
    float var = max(meansq[i] - m * m, 0.0f);
    float a = var / (var + eps);
    mean[i] = m * (1 - a);
    meansq[i] = a;
}

__kernel void apply_guide(__global const float *a, __global const float *b, __global const float *t,
                          __global float *q) {
    size_t i = get_global_id(0);
    q[i] = a[i] * t[i] + b[i];
}

static float look(__global const float *curve, int n, float v) {
    const float low = 1.52587890625e-05f;     /* 2^-16 */
    if (v < low) return curve[0] * max(v, 0.0f) / low;
    float pos = clamp((log2(v) - CURVE_LO) / (CURVE_HI - CURVE_LO) * (n - 1), 0.0f, n - 1.001f);
    int i = (int)pos;
    return mix(curve[i], curve[i + 1], pos - i);
}

static float look_level(__global const float *table, float v) {
    float pos = clamp(v * ((LEVELS_N - 1) / LEVELS_HI), 0.0f, LEVELS_N - 1.001f);
    int i = (int)pos;
    return mix(table[i], table[i + 1], pos - i);
}

static float3 srgb_encode(float3 e) {
    float3 low = 12.92f * e, high = 1.055f * pow(e, 1.0f / 2.4f) - 0.055f;
    return select(high, low, islessequal(e, (float3)(0.0031308f)));
}

static float3 srgb_decode(float3 v) {
    float3 low = v / 12.92f, high = pow((v + 0.055f) / 1.055f, 2.4f);
    return select(high, low, islessequal(v, (float3)(0.04045f)));
}

/* RGB levels on encoded sRGB; the numbers of `norm` are those of levels.PRESERVE */
static float3 apply_levels(float3 s, __global const float *table, int norm) {
    float3 o;
    if (norm == 0) {
        o = (float3)(look_level(table, s.x), look_level(table + LEVELS_N, s.y),
                     look_level(table + 2 * LEVELS_N, s.z));
    } else {
        float n;
        if (norm == 1) n = 0.2126f * s.x + 0.7152f * s.y + 0.0722f * s.z;
        else if (norm == 2) n = max(s.x, max(s.y, s.z));
        else if (norm == 3) n = (s.x + s.y + s.z) / 3.0f;
        else if (norm == 4) n = s.x + s.y + s.z;
        else if (norm == 5) n = sqrt(dot(s, s));
        else n = dot(s * s, s) / max(dot(s, s), 1e-12f);
        o = n > 1e-6f ? s * (look_level(table, n) / n) : (float3)(0.0f);
    }
    return clamp(o, 0.0f, 1.0f);
}

static float hash01(uint x, uint y, uint c) {
    uint h = (x * 73856093u) ^ (y * 19349663u) ^ c;
    h ^= h >> 13;
    h *= 1274126177u;
    h ^= h >> 16;
    return (float)(h >> 8) / 16777216.0f;
}

__kernel void finish(__global const float4 *geom, __global const float4 *lin, __global const float *t,
                     __global const float *q, float structure, float noise, float clow,
                     __global const float *curve, int n, float4 m0, float4 m1, float4 m2, float4 luma, int space,
                     int bits, int dither, int ox, int oy, float saturation, __global uchar *out8, __global ushort *out16,
                     int mix_on, float4 c0, float4 c1, float4 c2, int lv_norm, __global const float *lv_table,
                     float4 s0, float4 s1, float4 s2, float4 f0, float4 f1, float4 f2) {
    int i = get_global_id(0), j = get_global_id(1);
    size_t o = (size_t)j * get_global_size(0) + i;
    float top = bits == 16 ? 65535.0f : 255.0f;
    float4 px = 0;
    if (geom[o].w >= 0) {
        float tt = t[o];
        if (structure != 0) {
            float d = tt - q[o];
            float w = smoothstep(clow - 1, clow + 1, tt);
            if (structure > 0) w *= d * d / (d * d + noise * noise);
            tt += structure * w * d;
        }
        float gain = exp2(tt - lin[o].w);
        float3 c = max(lin[o].xyz * gain, 0.0f);
        float mx = max(c.x, max(c.y, c.z)), mn = min(c.x, min(c.y, c.z));
        float hi = look(curve, n, mx), lo = look(curve, n, mn);
        float3 v = (float3)(hi);
        if (mx - mn > 1e-9f) v = (float3)(lo) + (c - mn) * ((hi - lo) / (mx - mn));
        float3 e = (float3)(dot(m0.xyz, v), dot(m1.xyz, v), dot(m2.xyz, v));
        float y = dot(luma.xyz, e);
        e = (float3)(y) + (e - y) * saturation;
        float small_ = min(e.x, min(e.y, e.z));
        if (small_ < 0) e = (float3)(y) + (e - y) * (y / max(y - small_, 1e-9f));
        e = clamp(e, 0.0f, 1.0f);
        if (mix_on) e = clamp((float3)(dot(c0.xyz, e), dot(c1.xyz, e), dot(c2.xyz, e)), 0.0f, 1.0f);
        if (lv_norm >= 0) {
            float3 s = clamp((float3)(dot(s0.xyz, e), dot(s1.xyz, e), dot(s2.xyz, e)), 0.0f, 1.0f);
            s = srgb_decode(apply_levels(srgb_encode(s), lv_table, lv_norm));
            e = clamp((float3)(dot(f0.xyz, s), dot(f1.xyz, s), dot(f2.xyz, s)), 0.0f, 1.0f);
        }
        if (space == 1) {
            e = pow(e, 256.0f / 563.0f);
        } else {
            float3 low = 12.92f * e, high = 1.055f * pow(e, 1.0f / 2.4f) - 0.055f;
            e = select(high, low, islessequal(e, (float3)(0.0031308f)));
        }
        e *= top;
        if (dither) {
            float3 noise3;
            uint x = i + ox, yy = j + oy;
            noise3.x = hash01(x, yy, 83492791u) + hash01(x, yy, 2971215073u) - 1;
            noise3.y = hash01(x, yy, 166985582u) + hash01(x, yy, 2971215074u) - 1;
            noise3.z = hash01(x, yy, 250478373u) + hash01(x, yy, 2971215075u) - 1;
            e += noise3 * clamp(min(e, (float3)(top) - e), 0.0f, 1.0f);
        }
        px = (float4)(clamp(floor(e + 0.5f), 0.0f, top), top);
    }
    if (bits == 16) vstore4(convert_ushort4(px), o, out16);
    else vstore4(convert_uchar4(px), o, out8);
}

/* ---- the colour equalizer: see app/editor/coloreq.py, whose functions these follow */

static float3 mat3(float3 r0, float3 r1, float3 r2, float3 v) {
    return (float3)(dot(r0, v), dot(r1, v), dot(r2, v));
}

__kernel void eq_lab(__global const float4 *geom, float4 wb, float4 m0, float4 m1, float4 m2, float gain,
                     float lift, __global float4 *rgb, __global float4 *lab) {
    size_t o = get_global_id(0);
    float4 g = geom[o];
    float3 c = g.w < 0 ? (float3)(0.0f) : camera_colour(g, wb, m0, m1, m2, gain, lift);
    float3 lms = mat3(TO_LMS0, TO_LMS1, TO_LMS2, c);
    float3 root = copysign(cbrt(fabs(lms)), lms);
    rgb[o] = (float4)(c, g.w < 0 ? -1.0f : 0.0f);
    lab[o] = (float4)(mat3(TO_LAB0, TO_LAB1, TO_LAB2, root), 0.0f);
}

__kernel void get_plane(__global const float4 *src, int channel, __global float *out) {
    size_t i = get_global_id(0);
    float4 v = src[i];
    out[i] = channel == 0 ? v.x : channel == 1 ? v.y : v.z;
}

__kernel void product(__global const float *a, __global const float *b, __global float *out) {
    size_t i = get_global_id(0);
    out[i] = a[i] * b[i];
}

/* box means with a running sum: the same time at every radius */
__kernel void run_h(__global const float *in, __global float *out, int r, int w) {
    size_t row = (size_t)get_global_id(0) * w;
    float s = 0, n = 2 * r + 1;
    for (int k = -r; k <= r; k++) s += in[row + clamp(k, 0, w - 1)];
    for (int x = 0; x < w; x++) {
        out[row + x] = s / n;
        s += in[row + min(x + r + 1, w - 1)] - in[row + max(x - r, 0)];
    }
}

__kernel void run_v(__global const float *in, __global float *out, int r, int w, int h) {
    size_t x = get_global_id(0);
    float s = 0, n = 2 * r + 1;
    for (int k = -r; k <= r; k++) s += in[(size_t)clamp(k, 0, h - 1) * w + x];
    for (int y = 0; y < h; y++) {
        out[(size_t)y * w + x] = s / n;
        s += in[(size_t)min(y + r + 1, h - 1) * w + x] - in[(size_t)max(y - r, 0) * w + x];
    }
}

/* in place: corr_ip becomes a, mean_p becomes b */
__kernel void gf_coeff(__global const float *mean_i, __global float *mean_p, __global const float *corr_ii,
                       __global float *corr_ip, float eps) {
    size_t i = get_global_id(0);
    float m = mean_i[i], p = mean_p[i];
    float a = (corr_ip[i] - m * p) / (max(corr_ii[i] - m * m, 0.0f) + eps);
    corr_ip[i] = a;
    mean_p[i] = p - a * m;
}

__kernel void eq_corr(__global const float4 *lab, __global const float *a, __global const float *b,
                      __global const float4 *lut, float threshold, float steep, __global float *turn,
                      __global float *sat, __global float *bright) {
    size_t o = get_global_id(0);
    float hue = degrees(atan2(b[o], a[o]));
    if (hue < 0) hue += 360.0f;
    float pos = hue * (EQ_N / 360.0f);
    int i = (int)pos % EQ_N;
    float4 v = mix(lut[i], lut[(i + 1) % EQ_N], pos - floor(pos));
    float s = hypot(a[o], b[o]) / max(lab[o].x, 1e-4f);
    float w = 1.0f / (1.0f + exp(clamp((threshold - s) * steep, -40.0f, 40.0f)));
    turn[o] = v.x;
    sat[o] = v.y * w;
    bright[o] = v.z * w;
}

__kernel void eq_apply(__global const float4 *rgb, __global const float4 *lab, __global const float *turn,
                       __global const float *sat, __global const float *bright, float white,
                       __global float4 *out) {
    size_t o = get_global_id(0);
    float4 c = rgb[o], l = lab[o];
    float cs = cos(turn[o]), sn = sin(turn[o]), k = max(1.0f + sat[o], 0.0f);
    float y = 0.2627002f * c.x + 0.6779981f * c.y + 0.0593017f * c.z;
    float t = clamp((y - 0.5f * white) / (0.5f * white), 0.0f, 1.0f);
    float f = max(1.0f + bright[o] * (1.0f - t * t * (3.0f - 2.0f * t)), 0.0f);
    float3 n = (float3)(l.x * f, (l.y * cs - l.z * sn) * k * f, (l.y * sn + l.z * cs) * k * f);
    float3 lms = mat3(FROM_LAB0, FROM_LAB1, FROM_LAB2, n);
    out[o] = (float4)(mat3(FROM_LMS0, FROM_LMS1, FROM_LMS2, lms * lms * lms), c.w);
}
"""


class GpuBackend:
    name = "gpu"
    _context = None
    _program = None
    _lock = threading.Lock()

    def __init__(self):
        import pyopencl as cl
        self.cl = cl
        with GpuBackend._lock:
            if GpuBackend._context is None:
                device = _find_device(cl)
                if device is None:
                    raise RuntimeError("no OpenCL graphics card found")
                # NVIDIA writes notes while building the program; errors still raise
                warnings.filterwarnings("ignore", category=cl.CompilerWarning)
                GpuBackend._context = cl.Context([device])
                GpuBackend._program = cl.Program(GpuBackend._context, _defines() + KERNELS).build()
        self.ctx = GpuBackend._context
        self.device = self.ctx.devices[0]
        self.queue = cl.CommandQueue(self.ctx)
        # kernel objects hold their arguments, so every backend (thread) has its own
        self.k = {name: cl.Kernel(GpuBackend._program, name)
                  for name in ("prepare", "halve", "warp", "linear_stage", "box_h", "box_v", "square",
                               "coefficients", "apply_guide", "finish", "eq_lab", "get_plane", "product",
                               "run_h", "run_v", "gf_coeff", "eq_corr", "eq_apply")}
        self.description = f"graphics card {self.device.name.strip()} (OpenCL)"
        self._grids = {}
        self._curves = {}
        self._dummy = self._buffer(16)

    def _buffer(self, nbytes):
        return self.cl.Buffer(self.ctx, self.cl.mem_flags.READ_WRITE, max(16, int(nbytes)))

    def _upload(self, array):
        a = np.ascontiguousarray(array)
        b = self._buffer(a.nbytes)
        self.cl.enqueue_copy(self.queue, b, a, is_blocking=True)
        return b

    def _download(self, buf, shape, dtype):
        out = np.empty(shape, dtype)
        self.cl.enqueue_copy(self.queue, out, buf, is_blocking=True)
        return out

    def _run(self, name, size, *args):
        k = self.k[name]
        k.set_args(*args)
        self.cl.enqueue_nd_range_kernel(self.queue, k, size, None)

    def prepare(self, raw):
        cl = self.cl
        cx, cy, cw, ch = raw.crop
        W, H = raw.size
        sat, lo, hi = highlight_range(raw)
        rgb = self._upload(raw.rgb)
        out = Source(W, H)
        level = Level(W, H, 1.0)
        level.data = self._buffer(W * H * 16)
        self._run("prepare", (W, H), rgb, np.int32(raw.rgb.shape[1]), np.int32(cx), np.int32(cy), np.int32(cw),
                  np.int32(ch), np.int32(raw.flip), np.float32(raw.norm), _f4(sat), np.float32(lo), np.float32(hi),
                  level.data, np.int32(W))
        out.levels.append(level)
        for i in range(1, LEVELS):
            prev = out.levels[-1]
            w, h = max(1, prev.w // 2), max(1, prev.h // 2)
            level = Level(w, h, 1.0 / (1 << i))
            level.data = self._buffer(w * h * 16)
            self._run("halve", (w, h), prev.data, np.int32(prev.w), level.data, np.int32(w))
            out.levels.append(level)
        self.queue.finish()
        rgb.release()
        return out

    def _grid_buffer(self, grid):
        if grid is None:
            return self._dummy, 2, 2, 1.0, False, False
        entry = self._grids.get(id(grid))
        if entry is None or entry[0] is not grid:
            d = grid.data
            tca = not (np.array_equal(d[..., 0:2], d[..., 2:4]) and np.array_equal(d[..., 4:6], d[..., 2:4]))
            if len(self._grids) > 6:
                self._grids.clear()
            entry = self._grids[id(grid)] = (grid, self._upload(d), tca)
        w, h = grid.size
        return entry[1], w, h, grid.step, True, entry[2]

    def warp(self, source, level, M, grid, ow, oh, ss):
        lv = source.levels[level]
        gbuf, gw, gh, step, use, tca = self._grid_buffer(grid)
        M = np.asarray(M, np.float64)
        M = M / max(1e-12, abs(M[2, 2]))
        out = _Image(self._buffer(ow * oh * 16), ow, oh)
        self._run("warp", (ow, oh), lv.data, np.int32(lv.w), np.int32(lv.h), np.float32(lv.scale), gbuf,
                  np.int32(gw), np.int32(gh), np.float32(step), np.int32(use), np.int32(tca), _f4(M[0]), _f4(M[1]),
                  _f4(M[2]), np.int32(ss), np.float32(source.W), np.float32(source.H), out.buf)
        self.queue.finish()
        return out

    def equalize(self, geom, tp):
        eqz = tp.eq
        w, h = geom.w, geom.h
        n = (w * h,)
        rgb, lab = _Image(self._buffer(w * h * 16), w, h), self._buffer(w * h * 16)
        M = tp.matrix
        self._run("eq_lab", n, geom.buf, _f4(tp.wb), _f4(M[0]), _f4(M[1]), _f4(M[2]), np.float32(tp.gain),
                  np.float32(tp.lift), rgb.buf, lab)

        def plane():
            return self._buffer(w * h * 4)

        light, pa, pb = plane(), plane(), plane()
        for channel, buf in enumerate((light, pa, pb)):
            self._run("get_plane", n, lab, np.int32(channel), buf)
        if eqz.radius_hue:
            pa, pb = self._smooth(light, (pa, pb), w, h, eqz.radius_hue, coloreq.EPS_HUE)
        key = eqz.lut.tobytes()
        lut = self._curves.get(key)
        if lut is None:
            if len(self._curves) > 8:
                self._curves.clear()
            lut = self._curves[key] = self._upload(eqz.lut)
        corr = [plane(), plane(), plane()]
        self._run("eq_corr", n, lab, pa, pb, lut, np.float32(eqz.threshold), np.float32(eqz.steep), *corr)
        if eqz.radius_effect:
            corr = self._smooth(light, corr, w, h, eqz.radius_effect, coloreq.EPS_EFFECT)
        out = _Image(self._buffer(w * h * 16), w, h)
        self._run("eq_apply", n, rgb.buf, lab, *corr, np.float32(eqz.white), out.buf)
        self.queue.finish()
        return out

    def _smooth(self, guide, planes, w, h, r, eps):
        """The guided filter on each of `planes` (float buffers)."""
        n = (w * h,)
        tmp = self._buffer(w * h * 4)

        def box(a):
            out = self._buffer(w * h * 4)
            self._run("run_h", (h,), a, tmp, np.int32(r), np.int32(w))
            self._run("run_v", (w,), tmp, out, np.int32(r), np.int32(w), np.int32(h))
            return out

        def times(a, b):
            out = self._buffer(w * h * 4)
            self._run("product", n, a, b, out)
            return out

        mean_i, corr_ii = box(guide), box(times(guide, guide))
        out = []
        for p in planes:
            b, a = box(p), box(times(guide, p))
            self._run("gf_coeff", n, mean_i, b, corr_ii, a, np.float32(eps))
            mean_a, mean_b, q = box(a), box(b), self._buffer(w * h * 4)
            self._run("apply_guide", n, mean_a, mean_b, guide, q)
            out.append(q)
        return out

    def linear(self, geom, tp, clarity=None):
        if tp.eq is not None:
            geom, tp = self.equalize(geom, tp), tp.equalized()
        w, h = geom.w, geom.h
        lin = _Image(self._buffer(w * h * 16), w, h)
        t = _Image(self._buffer(w * h * 4), w, h)
        ab, lw, lh, mapping, amount = self._dummy, 2, 2, (1, 0, 1, 0), 0.0
        keep = None
        if tp.clarity and clarity is not None:
            coeff, sx, tx, sy, ty = clarity
            keep = ab = self._upload(coeff.astype(np.float32))
            lh, lw = coeff.shape[:2]
            mapping, amount = (sx, tx, sy, ty), tp.clarity
        M = tp.matrix
        self._run("linear_stage", (w, h), geom.buf, _f4(tp.wb), _f4(M[0]), _f4(M[1]), _f4(M[2]),
                  np.float32(tp.gain), np.float32(tp.mid), np.float32(tp.contrast), np.float32(tp.contrast_width),
                  np.float32(amount), np.float32(tp.clarity_low), np.float32(tp.clarity_high), ab, np.int32(lw),
                  np.int32(lh), _f4(mapping), lin.buf, t.buf,
                  np.float32(tp.lift), np.float32(tp.white))
        self.queue.finish()
        del keep
        return lin, t

    def t_array(self, t):
        return self._download(t.buf, (t.h, t.w), np.float32)

    def array(self, geom):
        return self._download(geom.buf, (geom.h, geom.w, 4), np.float32)

    def _guided(self, t, r, eps):
        w, h = t.w, t.h
        n = w * h
        sq, tmp, mean, meansq, a, b = (self._buffer(n * 4) for _ in range(6))
        r = np.int32(r)
        self._run("square", (n,), t.buf, sq)
        self._run("box_h", (w, h), t.buf, tmp, r)
        self._run("box_v", (w, h), tmp, mean, r)
        self._run("box_h", (w, h), sq, tmp, r)
        self._run("box_v", (w, h), tmp, meansq, r)
        self._run("coefficients", (n,), mean, meansq, np.float32(eps))       # mean -> b, meansq -> a
        self._run("box_h", (w, h), meansq, tmp, r)
        self._run("box_v", (w, h), tmp, a, r)
        self._run("box_h", (w, h), mean, tmp, r)
        self._run("box_v", (w, h), tmp, b, r)
        self._run("apply_guide", (n,), a, b, t.buf, sq)
        return sq

    def finish(self, lin, t, tp, geom, bits=8, dither=False, offset=(0, 0)):
        w, h = t.w, t.h
        q = self._guided(t, int(tp.structure_radius), tp.structure_eps) if tp.structure else self._dummy
        key = tp.curve.tobytes()
        curve = self._curves.get(key)
        if curve is None:
            if len(self._curves) > 8:
                self._curves.clear()
            curve = self._curves[key] = self._upload(tp.curve)
        lv_norm, lv_table = -1, self._dummy
        if tp.levels is not None:
            lv_norm = tp.levels.norm
            key = tp.levels.table.tobytes()
            lv_table = self._curves.get(key)
            if lv_table is None:
                if len(self._curves) > 8:
                    self._curves.clear()
                lv_table = self._curves[key] = self._upload(tp.levels.table)
        dtype = np.uint16 if bits == 16 else np.uint8
        out = self._buffer(w * h * 4 * dtype().itemsize)
        M = tp.out_matrix
        self._run("finish", (w, h), geom.buf, lin.buf, t.buf, q, np.float32(tp.structure),
                  np.float32(tp.structure_noise), np.float32(tp.clarity_low), curve, np.int32(len(tp.curve)),
                  _f4(M[0]), _f4(M[1]), _f4(M[2]), _f4(tp.out_luma),
                  np.int32(1 if tp.space == colour.ADOBE else 0), np.int32(bits), np.int32(dither),
                  np.int32(offset[0]), np.int32(offset[1]), np.float32(tp.saturation), out if bits == 8 else self._dummy,
                  out if bits == 16 else self._dummy,
                  np.int32(tp.channels is not None), *(_f4(row) for row in (np.eye(3) if tp.channels is None
                                                                            else tp.channels)),
                  np.int32(lv_norm), lv_table, *(_f4(row) for row in (*tp.to_srgb, *tp.from_srgb)))
        return self._download(out, (h, w, 4), dtype)

    def mean_camera(self, geom):
        a = self._download(geom.buf, (geom.h, geom.w, 4), np.float32)
        inside = a[..., 3] >= 0
        if not inside.any():
            return None
        return a[..., :3][inside].astype(np.float64).mean(axis=0)


class _Image:
    def __init__(self, buf, w, h):
        self.buf, self.w, self.h = buf, w, h


def _f4(v):
    """Up to four numbers as the 16 bytes of an OpenCL float4."""
    a = np.zeros(4, np.float32)
    v = np.asarray(v, np.float32).ravel()[:4]
    a[:len(v)] = v
    return a.tobytes()


def _find_device(cl):
    found = []
    for platform in cl.get_platforms():
        try:
            found += platform.get_devices(cl.device_type.GPU)
        except cl.Error:
            continue
    if not found:
        return None
    # a separate graphics card before the one inside the processor, then the larger memory
    return max(found, key=lambda d: ("nvidia" in d.vendor.lower(), d.global_mem_size))


def create(prefer=None):
    """The graphics card when it works, otherwise the processor. prefer: "cpu" or "gpu" (the environment variable
    SHOOT_EDITOR_BACKEND does the same)."""
    prefer = prefer or os.environ.get("SHOOT_EDITOR_BACKEND") or "gpu"
    if prefer != "cpu":
        try:
            return GpuBackend()
        except Exception as e:
            log.warning("graphics card not used: %s", e)
            backend = CpuBackend()
            backend.description += f" (graphics card not usable: {e})"
            return backend
    return CpuBackend()
