# 1.1
"""Colour (spec 5.2, 5.4, 6.7, 8.2). No Qt.

Working space: linear Rec.2020, floating point. Output: sRGB or Adobe RGB (1998), each with an ICC profile written by
this module (so the program does not depend on profiles installed on the computer), or the monitor's profile for the
canvas where the desktop does not apply it itself."""

import logging
import math
import os
import re
import struct
import subprocess

import numpy as np

log = logging.getLogger("shoot.editor")

# RGB -> XYZ, white D65
SRGB_XYZ = np.array([[0.4124564, 0.3575761, 0.1804375], [0.2126729, 0.7151522, 0.0721750],
                     [0.0193339, 0.1191920, 0.9503041]])
ADOBE_XYZ = np.array([[0.5767309, 0.1855540, 0.1881852], [0.2973769, 0.6273491, 0.0752741],
                      [0.0270343, 0.0706872, 0.9911085]])
REC2020_XYZ = np.array([[0.6369580, 0.1446169, 0.1688810], [0.2627002, 0.6779981, 0.0593017],
                        [0.0, 0.0280727, 1.0609851]])
LUMA_2020 = REC2020_XYZ[1].copy()

SRGB, ADOBE = "srgb", "adobe"
SPACES = (SRGB, ADOBE)
SPACE_NAMES = {SRGB: "sRGB", ADOBE: "Adobe RGB (1998)"}
ADOBE_GAMMA = 563.0 / 256.0


def from_working(space):
    """3x3: linear Rec.2020 -> linear RGB of the output space."""
    xyz = ADOBE_XYZ if space == ADOBE else SRGB_XYZ
    return np.linalg.inv(xyz) @ REC2020_XYZ


def camera_to_working(cam_xyz):
    """3x3: white-balanced camera RGB -> linear Rec.2020, the way LibRaw / dcraw build it: white stays white.
    cam_xyz is LibRaw's rgb_xyz_matrix (XYZ -> camera); only its first three rows are used."""
    cam = np.asarray(cam_xyz, np.float64)[:3, :3]
    if not np.any(cam):                       # no colour data in the file: take the camera for linear sRGB
        cam = np.linalg.inv(SRGB_XYZ)
    m = cam @ REC2020_XYZ
    m /= m.sum(axis=1, keepdims=True)
    return np.linalg.inv(m)


def encode(v, space):
    """Linear (0..1) -> encoded values of the output space."""
    v = np.clip(v, 0.0, 1.0)
    if space == ADOBE:
        return np.power(v, 1.0 / ADOBE_GAMMA)
    return np.where(v <= 0.0031308, 12.92 * v, 1.055 * np.power(v, 1.0 / 2.4) - 0.055)


def decode(v, space):
    v = np.clip(v, 0.0, 1.0)
    if space == ADOBE:
        return np.power(v, ADOBE_GAMMA)
    return np.where(v <= 0.04045, v / 12.92, np.power((v + 0.055) / 1.055, 2.4))


def hex_in_space(color, space):
    """A '#rrggbb' colour (meant as sRGB) as encoded values 0..1 of the output space."""
    rgb = np.array([int(color[i:i + 2], 16) for i in (1, 3, 5)], np.float64) / 255.0
    if space == SRGB:
        return rgb
    lin = np.linalg.inv(ADOBE_XYZ) @ SRGB_XYZ @ decode(rgb, SRGB)
    return encode(lin, ADOBE)


# ---------------------------------------------------------------- white balance as temperature and tint

def _planck_uv(t):
    """The black-body locus in CIE 1960 uv (Krystek 1985)."""
    u = (0.860117757 + 1.54118254e-4 * t + 1.28641212e-7 * t * t) / (1 + 8.42420235e-4 * t + 7.08145163e-7 * t * t)
    v = (0.317398726 + 4.22806245e-5 * t + 4.20481691e-8 * t * t) / (1 - 2.89741816e-5 * t + 1.61456053e-7 * t * t)
    return np.array([u, v])


def _normal(t):
    """Unit vector across the locus at t, pointing to the green side (larger v)."""
    d = _planck_uv(t * 1.001) - _planck_uv(t * 0.999)
    n = np.array([-d[1], d[0]])
    n /= np.linalg.norm(n)
    return n if n[1] > 0 else -n


class WhiteBalance:
    """Between camera multipliers (green = 1) and temperature (K) / tint, from the camera's colour data.
    Positive tint makes the picture more magenta, a higher temperature makes it warmer."""

    T_MIN, T_MAX = 1800.0, 50000.0

    def __init__(self, cam_xyz, tint_scale=3000.0):
        cam = np.asarray(cam_xyz, np.float64)[:3, :3]
        self.usable = bool(np.any(cam))
        self.cam = cam if self.usable else np.linalg.inv(SRGB_XYZ)
        self.inv = np.linalg.inv(self.cam)
        self.scale = tint_scale

    def to_mul(self, temp, tint):
        temp = min(self.T_MAX, max(self.T_MIN, float(temp)))
        u, v = _planck_uv(temp) + _normal(temp) * (float(tint) / self.scale)
        d = 2 * u - 8 * v + 4
        x, y = 3 * u / d, 2 * v / d
        xyz = np.array([x / y, 1.0, (1 - x - y) / y])
        neutral = np.maximum(self.cam @ xyz, 1e-4)
        return neutral[1] / neutral

    def from_mul(self, mul):
        """(temperature, tint) of the light for which these multipliers give neutral."""
        neutral = 1.0 / np.maximum(np.asarray(mul[:3], np.float64), 1e-4)
        xyz = self.inv @ neutral
        X, Y, Z = xyz
        d = X + 15 * Y + 3 * Z
        uv = np.array([4 * X / d, 6 * Y / d])
        lo, hi = math.log(self.T_MIN), math.log(self.T_MAX)
        for _ in range(4):                                   # finer and finer search along the locus
            ts = np.exp(np.linspace(lo, hi, 40))
            dist = [np.sum((_planck_uv(t) - uv) ** 2) for t in ts]
            i = int(np.argmin(dist))
            lo, hi = math.log(ts[max(0, i - 1)]), math.log(ts[min(len(ts) - 1, i + 1)])
        t = math.exp((lo + hi) / 2)
        # the offset is measured along the normal; correct the temperature so the point lies exactly on it
        for _ in range(20):
            p = _planck_uv(t)
            n = _normal(t)
            tangent = np.array([n[1], -n[0]])
            along = float((uv - p) @ tangent)
            dp = (_planck_uv(t * 1.001) - p) / (t * 0.001)
            speed = float(dp @ tangent)
            if abs(speed) < 1e-12:
                break
            t = min(self.T_MAX, max(self.T_MIN, t + along / speed))
        tint = float((uv - _planck_uv(t)) @ _normal(t)) * self.scale
        return float(t), tint


# ---------------------------------------------------------------- base look curve

def _monotone_slopes(x, y):
    """Fritsch-Carlson slopes: a smooth curve through the points that never goes down."""
    h = np.diff(x)
    d = np.diff(y) / h
    m = np.zeros_like(y)
    m[0], m[-1] = d[0], d[-1]
    for i in range(1, len(x) - 1):
        if d[i - 1] * d[i] > 0:
            w1, w2 = 2 * h[i] + h[i - 1], h[i] + 2 * h[i - 1]
            m[i] = (w1 + w2) / (w1 / d[i - 1] + w2 / d[i])
    return m


CURVE_LO, CURVE_HI, CURVE_SIZE = -16.0, 3.0, 4096


def base_curve_lut(points):
    """The base look as a table over log2(camera-linear value), CURVE_LO to CURVE_HI."""
    pts = np.array([p for p in points if p[0] > 0], np.float64)
    x, y = np.log2(pts[:, 0]), pts[:, 1]
    m = _monotone_slopes(x, y)
    g = np.linspace(CURVE_LO, CURVE_HI, CURVE_SIZE)
    i = np.clip(np.searchsorted(x, g, side="right") - 1, 0, len(x) - 2)
    h = x[i + 1] - x[i]
    t = np.clip((g - x[i]) / h, 0.0, 1.0)
    out = ((2 * t ** 3 - 3 * t ** 2 + 1) * y[i] + (t ** 3 - 2 * t ** 2 + t) * h * m[i]
           + (-2 * t ** 3 + 3 * t ** 2) * y[i + 1] + (t ** 3 - t ** 2) * h * m[i + 1])
    below = g < x[0]                                          # straight line down to black
    out[below] = y[0] * np.exp2(g[below] - x[0])
    out[g > x[-1]] = y[-1]
    return out.astype(np.float32)


def identity_lut():
    """The base look of a finished picture: none. The same table as base_curve_lut, clipping at 1."""
    return np.minimum(np.exp2(np.linspace(CURVE_LO, CURVE_HI, CURVE_SIZE)), 1.0).astype(np.float32)


def flat_lut(knee=0.8):
    """The flat look of a card profile (spec 6.11): as measured up to `knee`, then a soft roll-off towards 1."""
    v = np.exp2(np.linspace(CURVE_LO, CURVE_HI, CURVE_SIZE))
    over = knee + (1 - knee) * -np.expm1(-np.maximum(v - knee, 0) / (1 - knee))
    return np.where(v <= knee, v, over).astype(np.float32)


# ---------------------------------------------------------------- ICC profiles

def _s15(v):
    return struct.pack(">i", int(round(v * 65536)))


def _xyz_tag(v):
    return b"XYZ " + b"\0" * 4 + b"".join(_s15(x) for x in v)


_PROFILES = {}


def icc_profile(space):
    """The bytes of a matrix ICC profile (version 2) for sRGB or an Adobe RGB (1998) compatible space."""
    if space in _PROFILES:
        return _PROFILES[space]
    xyz = ADOBE_XYZ if space == ADOBE else SRGB_XYZ
    d50 = np.array([0.96422, 1.0, 0.82521])
    d65 = xyz.sum(axis=1)
    bradford = np.array([[0.8951, 0.2664, -0.1614], [-0.7502, 1.7135, 0.0367], [0.0389, -0.0685, 1.0296]])
    adapt = np.linalg.inv(bradford) @ np.diag((bradford @ d50) / (bradford @ d65)) @ bradford
    cols = adapt @ xyz

    name = "Adobe RGB (1998) compatible (Shoot)" if space == ADOBE else "sRGB (Shoot)"
    text = name.encode("ascii") + b"\0"
    desc = (b"desc" + b"\0" * 4 + struct.pack(">I", len(text)) + text + b"\0" * 4 + b"\0" * 4
            + b"\0\0" + b"\0" + b"\0" * 67)
    cprt = b"text" + b"\0" * 4 + b"No copyright, use freely.\0"
    if space == ADOBE:
        trc = b"curv" + b"\0" * 4 + struct.pack(">IH", 1, int(round(ADOBE_GAMMA * 256)))
    else:
        table = np.round(decode(np.linspace(0, 1, 1024), SRGB) * 65535).astype(">u2")
        trc = b"curv" + b"\0" * 4 + struct.pack(">I", 1024) + table.tobytes()
    tags = [(b"desc", desc), (b"cprt", cprt), (b"wtpt", _xyz_tag(d50)), (b"rXYZ", _xyz_tag(cols[:, 0])),
            (b"gXYZ", _xyz_tag(cols[:, 1])), (b"bXYZ", _xyz_tag(cols[:, 2])), (b"rTRC", trc), (b"gTRC", trc),
            (b"bTRC", trc)]
    offset = 128 + 4 + 12 * len(tags)
    table, body, seen = [], b"", {}
    for sig, data in tags:
        if data not in seen:
            pad = (-len(data)) % 4
            seen[data] = (offset + len(body), len(data))
            body += data + b"\0" * pad
        table.append(sig + struct.pack(">II", *seen[data]))
    size = offset + len(body)
    header = (struct.pack(">I4sI4s4s4s", size, b"\0" * 4, 0x02100000, b"mntr", b"RGB ", b"XYZ ")
              + struct.pack(">6H", 2026, 1, 1, 0, 0, 0) + b"acsp" + b"\0" * 4 + b"\0" * 4 + b"\0" * 4 + b"\0" * 4
              + b"\0" * 8 + struct.pack(">I", 0) + b"".join(_s15(v) for v in d50) + b"\0" * 4)
    header += b"\0" * (128 - len(header))
    _PROFILES[space] = header + struct.pack(">I", len(tags)) + b"".join(table) + body
    return _PROFILES[space]


# ---------------------------------------------------------------- the monitor

def monitor_profile(env=None):
    """(path of the monitor's ICC profile or None, one sentence about it) for the canvas (spec 5.2).

    KDE on Wayland: the compositor applies the profile chosen in the display settings to every window itself, so the
    program must hand it sRGB. Elsewhere the profile of the colour daemon (colord, GNOME's colour settings) is used."""
    env = os.environ if env is None else env
    if "KDE" in env.get("XDG_CURRENT_DESKTOP", "").upper() and env.get("XDG_SESSION_TYPE") == "wayland":
        return None, "KDE applies the display's colour profile itself: the canvas is sent as sRGB"
    try:
        devices = subprocess.run(["colormgr", "get-devices-by-kind", "display"], capture_output=True, text=True,
                                 timeout=3).stdout
        m = re.search(r"Object Path:\s*(\S+)", devices)
        if m:
            prof = subprocess.run(["colormgr", "device-get-default-profile", m.group(1)], capture_output=True,
                                  text=True, timeout=3).stdout
            f = re.search(r"Filename:\s*(.+)", prof)
            if f and os.path.isfile(f.group(1).strip()):
                return f.group(1).strip(), f"monitor profile {os.path.basename(f.group(1).strip())}"
    except (OSError, subprocess.SubprocessError) as e:
        log.info("no monitor profile: %s", e)
    return None, "no monitor profile set: the canvas is sent as sRGB"
