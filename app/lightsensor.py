# 1.8
"""The light sensor of the live view: five small boxes that compare how much light falls where they are. No Qt.

The boxes are placed on a white canvas. Each one gives the median brightness of its pixels, turned from the screen
values of the live frame back into light and smoothed over about half a second. What is shown is each box against the
average of the five, in stops, and the spread from the brightest to the darkest.

The way back to light is the camera's own tone curve (CURVE_LEVELS, CURVE_STOPS), not sRGB: with plain sRGB the live
view showed about half of a real difference on a white border. It was measured on 14 December 2026 on an R5 Mark II,
Picture Style Standard, from five shots 1.3 s to 0.3 s of the same white paper: red, green and blue follow one curve
(residual 0.012 stop). It is built in; app/sensorcal.py measures the curve of another camera or picture style,
which set_curve() takes. Auto Lighting Optimizer bends the tones again. The lens darkens
the corners a little and the camera corrects only part of it: boxes equally far from the middle are not affected.

Positions are (u, v) centres in full-picture coordinates (0 to 1), in the order top left, top right, bottom left, bottom
right, middle. A reading needs the whole picture: the camera's magnified frame cannot be used.

A side of a box is SIZE times the picture's longer side, at the middle step of the "box size" setting (1 to 10,
5 in the middle: a step is a fifth of SIZE, so 10 is twice as wide and 1 a fifth).

The editor reads its boxes from the RAW data itself (app/editor/pipeline.py, measure_boxes) and hands the numbers over
with set_values(); only the live view uses feed().

The middle box can be switched off (on a painting there is nothing white under it): it then counts for nothing.
"""

import math
import time

import numpy as np

COUNT = 5
MIDDLE = 4                      # the number (from 0) of the box that can be switched off
DEFAULT_POSITIONS = ((0.25, 0.25), (0.75, 0.25), (0.25, 0.75), (0.75, 0.75), (0.5, 0.5))
SIZE = 0.0315                   # side of a box as a part of the picture's longer side (30 px of a 960 px frame)
SIZE_STEPS = (1, 10)            # the box size setting
SIZE_DEFAULT = 5
GOOD_STOPS = 0.15               # brightest to darkest: at most this is even
SMOOTH_SECONDS = 0.4            # time constant of the smoothing
CLIP_LEVEL = 250                # a pixel with a channel at least this is burnt out (of 255)
CLIP_SHARE = 0.05               # part of a box's pixels burnt out from which the box is "too bright"
DARK_LEVEL = 128                # a box whose median brightest channel is below this is "too dark": the white of the
                                # canvas should be bright, about 2 stops at most under burnt out

# the camera's tone curve: the light (in stops, 0 at level 192) that gives these screen values
CURVE_LEVELS = (80, 96, 112, 128, 144, 160, 176, 192, 208, 220, 232, 242, 250)
CURVE_STOPS = (-2.022, -1.731, -1.443, -1.155, -0.884, -0.607, -0.322, 0.0, 0.332, 0.614, 0.916, 1.208, 1.458)


def light_table(curve=CURVE_STOPS):
    """The light of every screen value 0 to 255, as a part of that of 255; outside the measured part the curve goes on
    straight (there a box is too dark or too bright anyway)."""
    v = np.arange(256, dtype=np.float64)
    stops = np.interp(v, CURVE_LEVELS, curve)
    for end, other, outside in ((0, 1, v < CURVE_LEVELS[0]), (-1, -2, v > CURVE_LEVELS[-1])):
        slope = (curve[end] - curve[other]) / (CURVE_LEVELS[end] - CURVE_LEVELS[other])
        stops[outside] = curve[end] + slope * (v[outside] - CURVE_LEVELS[end])
    return np.power(2.0, stops - stops[255]).astype(np.float32)


LIGHT = light_table()


def valid_positions(value):
    """The five positions as lists of floats, or None when the value cannot be used."""
    if not isinstance(value, (list, tuple)) or len(value) != COUNT:
        return None
    out = []
    for p in value:
        if not isinstance(p, (list, tuple)) or len(p) != 2:
            return None
        if not all(isinstance(c, (int, float)) and not isinstance(c, bool) and 0.0 <= c <= 1.0 for c in p):
            return None
        out.append([float(p[0]), float(p[1])])
    return out


def valid_size(value):
    """The box size as a whole number from 1 to 10, or None when the value cannot be used."""
    lo, hi = SIZE_STEPS
    if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
        return None
    return value


def measure(rgb, light=LIGHT):
    """(median light, too bright, too dark) of an (h, w, 3) uint8 array in RGB order, as the live frame shows it."""
    a = np.asarray(rgb).reshape(-1, 3)
    lin = light[a]
    luminance = 0.2126 * lin[:, 0] + 0.7152 * lin[:, 1] + 0.0722 * lin[:, 2]
    top = a.max(axis=1)
    return (float(np.median(luminance)), bool((top >= CLIP_LEVEL).mean() >= CLIP_SHARE),
            bool(np.median(top) < DARK_LEVEL))


class Reading:
    """What the five boxes say now. stops: each box against the average of those that can be read."""

    def __init__(self, values, bright, dark, off=()):
        self.off = list(off)
        on = [i for i in range(len(values)) if i not in off]
        logs = [math.log2(max(v, 1e-5)) for v in values]
        readable = [logs[i] for i in on if not (bright[i] or dark[i])] or [logs[i] for i in on]
        mean = sum(readable) / len(readable)
        self.stops = [x - mean for x in logs]
        self.spread = max(logs[i] for i in on) - min(logs[i] for i in on)
        self.brightest = max(on, key=logs.__getitem__)
        self.darkest = min(on, key=logs.__getitem__)
        self.too_bright = [i for i in on if bright[i]]
        self.too_dark = [i for i in on if dark[i]]
        # a burnt out or nearly black box hides a difference, so it is never called even
        self.good = self.spread <= GOOD_STOPS and not self.too_bright and not self.too_dark


class LightSensor:
    def __init__(self, positions=None, clock=time.monotonic, middle_on=True, size=SIZE_DEFAULT):
        self.middle_on = bool(middle_on)
        self.size = valid_size(size) or SIZE_DEFAULT
        self.positions = valid_positions(positions) or [list(p) for p in DEFAULT_POSITIONS]
        self._clock = clock
        self.curve, self.light = CURVE_STOPS, LIGHT
        self.reset()

    def set_curve(self, curve=None):
        """Another camera's tone curve (stops at CURVE_LEVELS), None for the built-in one. The readings start again."""
        self.curve = CURVE_STOPS if curve is None else tuple(curve)
        self.light = LIGHT if curve is None else light_table(self.curve)
        self.reset()

    def reset(self):
        """Forget the readings (sensor switched on, live view back)."""
        self._values = [None] * COUNT
        self._times = [0.0] * COUNT
        self._bright = [False] * COUNT
        self._dark = [False] * COUNT
        self.reading = None

    # ---- the boxes

    @property
    def side(self):
        """Side of a box as a part of the picture's longer side."""
        return SIZE * self.size / SIZE_DEFAULT

    def set_size(self, size):
        """Another box size. The readings start again; the old ones stay shown until the next is there."""
        size = valid_size(size)
        if size is None or size == self.size:
            return
        self.size = size
        self._values = [None] * COUNT

    def half(self, aspect):
        """Half the width and height of a box in (u, v), for a picture with width / height = aspect: square in pixels."""
        long = max(aspect, 1.0)
        return self.side * long / aspect / 2.0, self.side * long / 2.0

    def box(self, i, aspect):
        """(u0, v0, u1, v1) of box i."""
        (u, v), (hu, hv) = self.positions[i], self.half(aspect)
        u, v = min(max(u, hu), 1.0 - hu), min(max(v, hv), 1.0 - hv)     # a larger box at an edge stays inside
        return u - hu, v - hv, u + hu, v + hv

    def hit(self, u, v, aspect):
        """The box under (u, v), the one drawn last first, or None."""
        for i in reversed(range(COUNT)):
            u0, v0, u1, v1 = self.box(i, aspect)
            if u0 <= u <= u1 and v0 <= v <= v1:
                return i
        return None

    def toggle_middle(self):
        """Switch the middle box off or on again."""
        self.middle_on = not self.middle_on

    def move(self, i, u, v, aspect):
        """Put the centre of box i at (u, v), kept wholly inside the picture. If that moves it, its reading starts
        again (a press without a drag changes nothing)."""
        hu, hv = self.half(aspect)
        place = [min(max(u, hu), 1.0 - hu), min(max(v, hv), 1.0 - hv)]
        if place != self.positions[i]:
            self.positions[i] = place
            self._values[i] = None

    # ---- reading

    def pixels(self, i, width, height):
        """(x, y, w, h) of box i in a frame of this size."""
        side = max(4, int(round(self.side * max(width, height))))
        u, v = self.positions[i]
        x = min(max(int(round(u * width - side / 2.0)), 0), width - side)
        y = min(max(int(round(v * height - side / 2.0)), 0), height - side)
        return x, y, side, side

    def feed(self, patch, width, height, only=None):
        """Read one frame of the whole picture. patch(x, y, w, h) gives its pixels as an (h, w, 3) uint8 RGB array.
        only: read just this box (while it is dragged over a frame already counted). Returns the Reading."""
        now = self._clock()
        for i in range(COUNT) if only is None else (only,):
            value, self._bright[i], self._dark[i] = measure(patch(*self.pixels(i, width, height)), self.light)
            if self._values[i] is None:
                self._values[i] = value
            else:
                alpha = 1.0 - math.exp(-max(0.0, now - self._times[i]) / SMOOTH_SECONDS)
                self._values[i] += alpha * (value - self._values[i])
            self._times[i] = now
        self.refresh()
        return self.reading

    def set_values(self, values, bright, dark):
        """Five values of linear light measured elsewhere, with their too bright / too dark flags."""
        self._values, self._bright, self._dark = list(values), list(bright), list(dark)
        self.refresh()

    def refresh(self):
        """The reading again, from the values held (after the middle box was switched)."""
        if all(v is not None for v in self._values):
            self.reading = Reading(self._values, self._bright, self._dark, () if self.middle_on else (MIDDLE,))


def box_text(reading, i):
    """What box i shows: its stops, or why it has none."""
    if i in reading.off:
        return "off"
    if i in reading.too_bright:
        return "too bright"
    if i in reading.too_dark:
        return "too dark"
    return stops_text(reading.stops[i])


def stops_text(stops):
    """+0.32, −0.21 or 0.00 (a true minus sign, so the signs line up)."""
    n = round(stops, 2)
    if n == 0:
        return "0.00"
    return f"+{n:.2f}" if n > 0 else f"−{-n:.2f}"
