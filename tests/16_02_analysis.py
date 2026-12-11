# 1.1
"""Shoot Phase 6, Step 4: the focus meter without a camera: the measure, the smoothing, the peak, the scale, the reset,
and how fast it is on 960 x 640 and 1360 x 904 frames (box of three sizes and the whole frame), including the crop and
grey conversion of the box from the QImage that the window already has.

    QT_QPA_PLATFORM=offscreen .venv/bin/python -I tests/16_02_analysis.py
"""

import io
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np                                                            # noqa: E402
from PIL import Image, ImageFilter                                            # noqa: E402
from PySide6.QtGui import QImage                                              # noqa: E402

from app.analysis import ALPHA, FLOOR, FocusMeter, laplacian_std              # noqa: E402

RESULTS = []
RNG = np.random.default_rng(7)


def check(name, ok, detail=""):
    ok = bool(ok)
    RESULTS.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"   [{detail}]" if detail and not ok else ""), flush=True)


def scene(w, h):
    base = RNG.integers(0, 255, (h // 8, w // 8), dtype=np.uint8)
    return Image.fromarray(base).resize((w, h), Image.BICUBIC)


def jpeg(im, quality=85):
    b = io.BytesIO()
    im.save(b, "JPEG", quality=quality)
    return b.getvalue()


def qimage(im):
    return QImage.fromData(jpeg(im), "JPEG")


def grey_box(image, x0, y0, x1, y1):
    """What the window does: crop the box from the shown QImage and make it grey."""
    sub = image.copy(x0, y0, x1 - x0, y1 - y0).convertToFormat(QImage.Format.Format_Grayscale8)
    w, h = sub.width(), sub.height()
    return np.frombuffer(sub.constBits(), np.uint8).reshape(h, sub.bytesPerLine())[:, :w].copy()   # copy: sub dies here


def check_measure():
    print("\n== the measure")
    base = scene(960, 640)
    vals = []
    for blur in (0, 1, 2, 4, 8):
        im = base.filter(ImageFilter.GaussianBlur(blur)) if blur else base
        vals.append(laplacian_std(grey_box(qimage(im), 100, 100, 220, 170)))
    check("the more blur, the lower the value (strictly)", all(a > b for a, b in zip(vals, vals[1:])), str([round(x, 1) for x in vals]))
    check("a flat picture gives (almost) nothing", laplacian_std(np.full((70, 120), 128, np.uint8)) < 1e-3)
    check("a box that is too small gives 0 instead of an error", laplacian_std(np.zeros((2, 2))) == 0.0)
    img = qimage(base)
    a = grey_box(img, 100, 100, 220, 170)
    check("the value does not change with the type of the numbers (uint8 or float)", abs(laplacian_std(a) - laplacian_std(a.astype(float))) < 1e-4)


def check_meter():
    print("\n== the meter: smoothing, peak, scale, reset")
    base = scene(960, 640)
    frames = {b: grey_box(qimage(base.filter(ImageFilter.GaussianBlur(b)) if b else base), 100, 100, 260, 200) for b in (0, 1, 2, 4, 8)}
    m = FocusMeter()
    check("empty at the start", not m.has_value and m.fraction == 0.0 and m.peak_fraction == 0.0)

    # noise: the same scene, frame after frame, with sensor noise
    vals = []
    for _ in range(60):
        noisy = np.clip(frames[0].astype(np.float32) + RNG.normal(0, 3.0, frames[0].shape), 0, 255)
        m.feed(noisy)
        vals.append(m.value)
    tail = np.array(vals[10:])
    check("on a steady picture the smoothed value varies by less than 2 %", tail.std() / tail.mean() < 0.02, f"{tail.std() / tail.mean() * 100:.2f} %")
    raw = [laplacian_std(np.clip(frames[0].astype(np.float32) + RNG.normal(0, 3.0, frames[0].shape), 0, 255)) for _ in range(60)]
    check("... and less than the raw values do", tail.std() / tail.mean() < np.std(raw[10:]) / np.mean(raw[10:]) * 1.0 + 1e-9)
    check("the peak marker is at about 83 % of the bar when the value is at its peak",
          0.75 < m.peak_fraction < 0.9 and abs(m.fraction - m.peak_fraction) < 0.05, f"{m.fraction:.2f} {m.peak_fraction:.2f}")

    # defocus, then back
    m.reset()
    check("reset empties the meter", not m.has_value and m.peak == 0.0)
    seen = []
    for blur in (0, 0, 0, 1, 1, 2, 2, 4, 4, 8, 8, 8, 4, 2, 1, 0, 0, 0):
        for _ in range(8):
            m.feed(frames[blur])
        seen.append((blur, m.fraction, m.peak_fraction))
    fr = {b: f for b, f, _ in seen[:12]}
    check("the bar falls when the picture is defocused", fr[8] < fr[4] < fr[2] < fr[0], str({k: round(v, 2) for k, v in fr.items()}))
    check("... and rises when it is focused again", seen[-1][1] > 0.7 and seen[-1][1] > seen[9][1])
    peaks = {round(p, 3) for _, _, p in seen}
    check("the peak marker did not move on the way (it stays at the highest value)", len(peaks) <= 2, str(sorted(peaks)))
    check("the bar never goes above the full width", all(f <= 1.0 for _, f, _ in seen))

    # a single bad frame
    m.reset()
    for _ in range(20):
        m.feed(frames[2])
    steady = m.value
    m.feed(frames[0])                                       # one very sharp frame (a spike)
    check("one spike moves the average only by alpha of the difference, and the peak with it, never to the spike",
          m.value < laplacian_std(frames[0]) and m.value - steady <= ALPHA * (laplacian_std(frames[0]) - steady) + 1e-6)

    # the response to a step
    m.reset()
    for _ in range(20):
        m.feed(frames[8])
    low = m.value
    n = 0
    target = laplacian_std(frames[0])
    while m.value < low + 0.75 * (target - low) and n < 20:
        m.feed(frames[0])
        n += 1
    check("after a focus step the average has covered 75 % of the change in 3 frames (about 100 ms at 30 fps)", n <= 3, str(n))

    # a featureless box
    m.reset()
    for _ in range(10):
        m.feed(np.clip(128 + RNG.normal(0, 0.15, (70, 120)), 0, 255))
    check("a featureless box does not show a full bar (the scale has a floor)", m.fraction < 0.5 and m.scale >= FLOOR, f"{m.fraction:.2f} {m.scale:.2f}")

    # the bar rises past the old peak
    m.reset()
    for _ in range(15):
        m.feed(frames[4])
    old_peak = m.peak
    for _ in range(15):
        m.feed(frames[0])
    check("passing the old peak raises the peak and the scale; the bar stays within the bar", m.peak > old_peak and m.fraction <= 1.0 and m.peak_fraction <= 1.0)


def check_speed():
    print("\n== speed")
    timings = {}
    for size in ((960, 640), (1360, 904)):
        w, h = size
        img = qimage(scene(w, h))
        for label, (bw, bh) in (("small box 120 x 70", (120, 70)), ("box 300 x 200", (300, 200)), ("whole frame", (w, h))):
            x0, y0 = (0, 0) if label == "whole frame" else (100, 100)
            m = FocusMeter()
            n = 300 if label != "whole frame" else 120
            t0 = time.perf_counter()
            for _ in range(n):
                m.feed(grey_box(img, x0, y0, x0 + bw, y0 + bh))
            ms = (time.perf_counter() - t0) / n * 1000
            timings[(size, label)] = ms
            print(f"  {w} x {h}, {label}: crop + grey + measure + smoothing {ms:.2f} ms per frame")
    check("a box up to 300 x 200 costs less than 2 ms on both frame sizes",
          all(v < 2.0 for (s, lbl), v in timings.items() if lbl != "whole frame"), str(timings))
    check("even the whole frame costs less than 15 ms (a third of a frame time at 30 fps)",
          all(v < 15.0 for v in timings.values()), str(timings))
    img = qimage(scene(1360, 904))
    m = FocusMeter()
    t0 = time.perf_counter()
    worst = 0.0
    for _ in range(600):                                    # 20 s of frames at 30 fps, a 400 x 260 box
        t1 = time.perf_counter()
        m.feed(grey_box(img, 200, 200, 600, 460))
        worst = max(worst, time.perf_counter() - t1)
    check("600 frames of a 400 x 260 box at 1:1: the slowest takes less than 10 ms", worst < 0.010, f"{worst * 1000:.2f} ms")


def main():
    check_measure()
    check_meter()
    check_speed()
    print(f"\n{sum(RESULTS)} of {len(RESULTS)} passed")
    return 0 if all(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
