# 1.0
"""The speed targets of the specification (5.5), measured in the editor on a 45 megapixel photo, on a window as large as a
3840 x 2160 screen at 125 %. Slider to image at Fit < 0.1 s, a zoomed part < 0.5 s, opening < 2 s, a history click
< 0.5 s, a full-size export < 10 s.

    .venv/bin/python -I tests/30_05_editor_speed.py [cpu]
"""

import os
import sys
import time
from pathlib import Path

os.environ["QT_SCALE_FACTOR"] = "1.25"
sys.path.insert(0, str(Path(__file__).resolve().parent))
from editor_common import R5, check, finish, idle, pump, qt, raw_copy, temp_folder       # noqa: E402

from app.editor.ui.editor_view import EditorView                                         # noqa: E402
from app.settings import Settings                                                        # noqa: E402

BACKEND = sys.argv[1] if len(sys.argv) > 1 else None
TMP = temp_folder("30_05")
TIMES = []


def timed(view, what, action, slot="base", limit=None):
    """Seconds from the action until a new picture of `slot` is on the screen."""
    before = view._shown.get(slot, 0)
    t0 = time.perf_counter()
    action()
    pump(lambda: view._shown.get(slot, 0) != before, timeout=60)
    view.canvas.repaint()
    seconds = time.perf_counter() - t0
    idle(view, settle=0.05)
    TIMES.append((what, seconds, limit))
    if limit:
        check(f"{what}: {seconds * 1000:.0f} ms (target < {limit * 1000:.0f} ms)", seconds < limit)
    return seconds


def main():
    app = qt()
    raw = raw_copy(TMP, R5)
    view = EditorView(Settings(destination=TMP, path=TMP / "cfg" / "settings.json"), backend=BACKEND)
    view.resize(3072, 1660)
    view.show()
    pump(settle=0.5)
    t0 = time.perf_counter()
    view.open_file(raw)
    pump(lambda: view._shown.get("base", 0) > 0, timeout=60)
    view.canvas.repaint()
    seconds = time.perf_counter() - t0
    check(f"opening the file, first picture: {seconds:.2f} s (target < 2 s)", seconds < 2.0)
    idle(view, 0.3)
    print(f"   {view.worker.description}; canvas {view.canvas.width()} x {view.canvas.height()} at "
          f"{view.canvas.dpr()}, picture at Fit {view.canvas.base.image.width()} x {view.canvas.base.image.height()}")
    tools = view.tools

    print("\n== sliders at Fit (first move of each, then with all of them in use)")
    for name, box, value in (("exposure", tools.exposure.box, 0.3), ("contrast", tools.contrast.box, 25),
                             ("clarity", tools.clarity.box, 30), ("structure", tools.structure.box, 30),
                             ("temperature", tools.temperature.box, 5200), ("tint", tools.tint.box, 12)):
        timed(view, name, lambda: box.setValue(value), limit=0.1)
    for name, box, value in (("exposure, all tools on", tools.exposure.box, 0.5),
                             ("contrast, all tools on", tools.contrast.box, 30),
                             ("distortion amount", tools.distortion_amount.box, 80)):
        timed(view, name, lambda: box.setValue(value), limit=0.1)

    print("\n== a slider dragged for 2 seconds")
    before, gaps, last, i = view._shown.get("base", 0), [], time.perf_counter(), 0
    start = last
    seen, frames = before, 0
    slider = tools.exposure.slider
    slider.setSliderDown(True)
    while time.perf_counter() - start < 2.0:
        i += 1
        slider.setValue(1000 + (i % 200))
        app.processEvents()
        now = time.perf_counter()
        gaps.append(now - last)
        last = now
        if view._shown.get("base", 0) != seen:
            seen = view._shown["base"]
            frames += 1
        time.sleep(0.008)
    slider.setSliderDown(False)
    idle(view)
    check(f"the picture follows: {frames / 2:.0f} pictures a second, longest pause of the window "
          f"{max(gaps) * 1000:.0f} ms", frames >= 16 and max(gaps) < 0.1)

    print("\n== zoomed")
    timed(view, "zoom to 100 %", lambda: view.canvas.set_zoom(1.0), "detail", 0.5)
    timed(view, "a slider at 100 %", lambda: tools.exposure.box.setValue(0.2), "detail", 0.5)
    timed(view, "pan at 100 %", lambda: view.canvas.set_center(0.3, 0.3), "detail", 0.5)
    t0 = time.perf_counter()                # 200 % enlarges the pixels already computed for 100 %
    view.canvas.set_zoom(2.0)
    view.canvas.repaint()
    seconds = time.perf_counter() - t0
    idle(view)
    check(f"zoom to 200 %: {seconds * 1000:.0f} ms (target < 500 ms)", seconds < 0.5)
    timed(view, "a slider at 200 %", lambda: tools.clarity.box.setValue(20), "detail", 0.5)
    view.canvas.fit()
    idle(view)

    print("\n== geometry, history, before/after")
    timed(view, "rotate", lambda: tools.right.click(), limit=0.5)
    timed(view, "a click in the history", lambda: view.go_to_step(1), limit=0.5)
    timed(view, "back to the last step", lambda: view.go_to_step(len(view.history.steps) - 1), limit=0.5)
    timed(view, "Before / after on", lambda: view.set_before(True), "before_base", 0.5)
    view.set_before(False)
    view.go_to_step(1)
    view.start_mode("perspective")
    idle(view)
    view.mode.place_guides()
    idle(view)
    pers = view.work["perspective"]

    def bend(x):
        pers["corners"][0] = {"p": [0.05, 0.05], "d": [x, 0.1]}
        view.work_changed()

    bend(0.08)
    idle(view)
    timed(view, "dragging a corner (the picture bends)", lambda: bend(0.1), limit=0.1)
    view.finish_mode(False)
    idle(view)

    print("\n== export, full size")
    view.ask_overwrite = lambda names: "overwrite"
    done = []
    view.export_finished.connect(lambda: done.append(1))

    def export(what, fmt, ig=False, width=None):
        view.tools._scale_commit(lambda s: s.update(width_mm=width, height_mm=None))
        view.export_panel.set_options(dict(view.export_panel.options, format=fmt, ig=ig), view.path)
        idle(view)
        g = view.geometry()
        done.clear()
        t0 = time.perf_counter()
        view.export_now()
        pump(lambda: bool(done), timeout=120)
        seconds = time.perf_counter() - t0
        w, h = g.framed_size
        check(f"{what}, {w} x {h} ({w * h / 1e6:.0f} MP): {seconds:.1f} s (target < 10 s)", seconds < 10.0)

    export("JPEG", "jpeg")
    export("PNG 8 bit", "png8")
    export("PNG 16 bit", "png16")
    export("JPEG with both Instagram copies", "jpeg", ig=True)
    export("JPEG scaled to 600 mm wide", "jpeg", width=600.0)
    view.shutdown()
    finish()


if __name__ == "__main__":
    main()
