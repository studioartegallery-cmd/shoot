# 1.1
"""Analysis of the live frames (spec 5.9). No Qt. Phase 6: the sharpness value for the focus meter (spec 6.7).
Phase 7 (rev 1.1): histogram_of(), the histogram and the clipping figures of a picture (spec 6.8), see the end of the file.

Measure: the standard deviation of the Laplacian inside the focus box (the square root of the variance of the
Laplacian). It grows as the picture gets sharper and falls steadily as it is defocused (blur series: 8.8, 8.7, 7.6, 4.9,
2.2); the square root makes the bar change gradually instead of collapsing at the first bit of blur. Cost: 0.02 ms for a
120 x 70 box, 0.1 ms for 300 x 200, 2.2 ms for the whole 960 x 640 frame and 3.5 ms for the whole 1360 x 904 frame.

FocusMeter turns the stream of values into what the bar shows:
  - value: an exponential average (alpha 0.4, about 2 frames, so about 70 ms at 30 fps): follows a focus step at once
    but does not jump with the noise of single frames (a noise spread of 1.2 % in the tests);
  - peak: the highest value the average has reached, so one noisy frame cannot set it; it stays until reset();
  - scale: peak * HEADROOM (never below FLOOR), so the peak marker sits at about 83 % of the bar and the bar can still
    rise above it; the floor keeps a featureless box from showing a full bar;
  - fraction = value / scale, peak_fraction = peak / scale (both 0 to 1).
It shows relative sharpness for the current scene (spec 6.7), not an absolute number.
"""

import numpy as np

ALPHA = 0.4
FLOOR = 2.0
HEADROOM = 1.2


def laplacian_std(gray):
    """Standard deviation of the Laplacian of a grey picture (2-D array, any numeric type)."""
    a = np.asarray(gray, dtype=np.float32)
    if a.ndim != 2 or a.shape[0] < 3 or a.shape[1] < 3:
        return 0.0
    lap = -4.0 * a[1:-1, 1:-1] + a[:-2, 1:-1] + a[2:, 1:-1] + a[1:-1, :-2] + a[1:-1, 2:]
    return float(np.sqrt(lap.var()))


class FocusMeter:
    def __init__(self, alpha=ALPHA, floor=FLOOR, headroom=HEADROOM):
        self.alpha = alpha
        self.floor = floor
        self.headroom = headroom
        self.reset()

    def reset(self):
        """Empty the meter (new box, zoom change, Esc, box moved or stretched)."""
        self.value = None           # the smoothed value, None until the first frame
        self.peak = 0.0
        self.frames = 0

    @property
    def has_value(self):
        return self.value is not None

    def feed(self, gray):
        """Measure one frame (the grey pixels inside the box) and update the average and the peak. Returns the average."""
        raw = laplacian_std(gray)
        self.value = raw if self.value is None else self.value + self.alpha * (raw - self.value)
        self.frames += 1
        if self.value > self.peak:
            self.peak = self.value
        return self.value

    @property
    def scale(self):
        return max(self.peak * self.headroom, self.floor)

    @property
    def fraction(self):
        return 0.0 if self.value is None else min(1.0, self.value / self.scale)

    @property
    def peak_fraction(self):
        return 0.0 if self.value is None else min(1.0, self.peak / self.scale)


# ---------------------------------------------------------------- histogram (Phase 7, spec 6.8)

HIST_STEP = 2                   # every second pixel in both directions: 4 times faster, the same shape (150 k pixels of a live frame)
HIGHLIGHT_LEVEL = 250           # a pixel whose brightest channel is at least this is "highlight clipped" (of 255)
SHADOW_LEVEL = 5                # a pixel whose brightest channel is at most this is "shadow clipped"
HIGHLIGHT_WARN = 0.5            # percent of the pixels: from here the highlight figure is shown in the warning colour
SHADOW_WARN = 2.0               # (a black background legitimately has many shadow pixels, so the limit is higher)


class HistogramData:
    """256 bin counts per channel and brightness, the number of pixels counted and the two clipping figures (percent)."""

    def __init__(self, r, g, b, luma, pixels, highlights, shadows):
        self.r, self.g, self.b, self.luma = r, g, b, luma
        self.pixels = pixels
        self.highlights = highlights        # percent of pixels with a channel >= HIGHLIGHT_LEVEL
        self.shadows = shadows              # percent of pixels with every channel <= SHADOW_LEVEL

    @property
    def highlights_warn(self):
        return self.highlights >= HIGHLIGHT_WARN

    @property
    def shadows_warn(self):
        return self.shadows >= SHADOW_WARN


def histogram_of(rgb, step=HIST_STEP):
    """Histogram of an (height, width, 3) uint8 array in RGB order. Brightness = (54 R + 183 G + 19 B) / 256 (Rec. 709)."""
    a = np.asarray(rgb)[::step, ::step]
    flat = a.reshape(-1, 3)
    n = flat.shape[0]
    if n == 0:
        z = np.zeros(256, np.int64)
        return HistogramData(z, z, z, z, 0, 0.0, 0.0)
    r = np.bincount(flat[:, 0], minlength=256)
    g = np.bincount(flat[:, 1], minlength=256)
    b = np.bincount(flat[:, 2], minlength=256)
    f16 = flat.astype(np.uint16)
    luma = np.bincount(((54 * f16[:, 0] + 183 * f16[:, 1] + 19 * f16[:, 2]) >> 8).astype(np.intp), minlength=256)[:256]
    mx = flat.max(axis=1)
    return HistogramData(r, g, b, luma, n, 100.0 * float((mx >= HIGHLIGHT_LEVEL).sum()) / n,
                         100.0 * float((mx <= SHADOW_LEVEL).sum()) / n)
