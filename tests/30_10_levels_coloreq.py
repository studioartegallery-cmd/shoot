# 1.0
"""RGB levels and the colour equalizer: the maths, the two backends against each other, and the two boxes used with the
mouse (graphs, pickers, wheel on the picture), then .sht and export. No camera; works on a copy of a CR3.

    QT_QPA_PLATFORM=offscreen .venv/bin/python -I tests/30_10_levels_coloreq.py [folder for screenshots]
"""

import copy
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from editor_common import R5, finish, idle, pump, qt, raw_copy, temp_folder    # noqa: E402
from editor_common import check as _check                                         # noqa: E402

import numpy as np                                                                     # noqa: E402
from PySide6.QtCore import QPoint, QPointF, Qt                                         # noqa: E402
from PySide6.QtGui import QWheelEvent                                                  # noqa: E402
from PySide6.QtTest import QTest                                                       # noqa: E402

from app.editor import accel, coloreq, levels, params, sidecar                         # noqa: E402
from app.editor.ui.editor_view import EditorView                                       # noqa: E402
from app.settings import load                                                          # noqa: E402

TMP = temp_folder("30_10")
SHOTS = Path(sys.argv[1]) if len(sys.argv) > 1 else TMP / "screens"
SHOTS.mkdir(parents=True, exist_ok=True)
LEFT = Qt.MouseButton.LeftButton
NONE = Qt.KeyboardModifier.NoModifier


def check(name, ok, detail=""):
    _check(name, ok, str(detail))


def logic():
    print("\n== RGB levels, the numbers")
    lv = levels.defaults()
    check("new photo: nothing to do", not levels.active(lv))
    x = np.random.default_rng(1).random((500, 3)).astype(np.float32)
    check("neutral points change nothing", np.abs(levels.apply(x, levels.Levels(lv)) - x).max() < 2e-4)
    lv["points"][0] = [0.2, 0.5, 0.8]
    lv["preserve"] = "none"
    out = levels.apply(np.array([[0.2, 0.5, 0.8], [0.1, 0.5, 0.9]], np.float32), levels.Levels(lv))
    check("black goes to 0, white to 1, grey in the middle to 0.5",
          np.allclose(out, [[0, 0.5, 1], [0, 0.5, 1]], atol=1e-3), out)
    lv["points"][0] = [0.0, 0.3, 1.0]
    check("grey to the left brightens",
          levels.apply(np.array([[0.4] * 3], np.float32), levels.Levels(lv))[0, 0] > 0.45)
    for key in levels.PRESERVE_IDS[1:]:
        lv["preserve"] = key
        out = levels.apply(np.array([[0.2, 0.3, 0.4]], np.float32), levels.Levels(lv))[0]
        check(f"preserve {key}: the colours keep their relation", np.allclose(out / out[2], [0.5, 0.75, 1], atol=1e-3),
              out)
    lv.update(mode="independent", points=[[0.1, 0.5, 0.9], [0.0, 0.5, 1.0], [0.0, 0.5, 1.0]])
    out = levels.apply(np.array([[0.5, 0.2, 0.2]], np.float32), levels.Levels(lv))[0]
    check("independent: red's points leave green and blue alone", np.allclose(out, [0.5, 0.2, 0.2], atol=1e-3), out)
    check("handles cannot cross", levels.move([0.0, 0.5, 1.0], 0, 2.0) == [0.9, 0.95, 1.0]
          and levels.move([0.2, 0.5, 0.8], 1, 0.0)[1] == 0.25)
    check("moving black takes grey along", levels.move([0.0, 0.5, 1.0], 0, 0.2) == [0.2, 0.6, 1.0])

    print("\n== the colour equalizer, the numbers")
    eq = coloreq.defaults()
    check("new photo: nothing to do", not coloreq.active(eq))
    hues = coloreq.node_hues()
    values = [1, 1, 1.8, 1, 1, 1, 1, 1]
    for smoothing in (0.05, 1.0):
        fine = coloreq.curve(values, 0, smoothing, np.arange(0, 360, 0.5))
        check(f"hue curve {smoothing}: through the nodes, never past them",
              np.allclose(coloreq.curve(values, 0, smoothing, hues), values)
              and fine.min() >= 1 - 1e-9 and fine.max() <= 1.8 + 1e-9, (fine.min(), fine.max()))
    wide = coloreq.curve(values, 0, 2.0, hues)
    check("hue curve 2: reaches further, the peak a little lower", wide[2] < 1.8 and wide[1] > 1.001, wide)
    check("distance to the closest node", coloreq.distance_text(hues[4] + 12, 0) == "Cyan, 12° away"
          and coloreq.distance_text(hues[4] + 10, 10) == "on Cyan" and coloreq.nearest(hues[0] - 5)[1] < 0)
    check("node placement moves the nodes", np.allclose(coloreq.curve(values, 10, 1.0, hues + 10), values))
    rgb = np.random.default_rng(2).random((1, 300, 3)).astype(np.float32)
    check("OKLab and back", np.abs(coloreq.from_lab(coloreq.to_lab(rgb)) - rgb).max() < 1e-4)
    for name in coloreq.PRESETS:
        p = coloreq.preset(name)
        check(f"preset {name}", coloreq.active(p) and coloreq.clean(copy.deepcopy(p)) == p)

    print("\n== the edits")
    e = params.clean({"levels": {"mode": "x", "points": [[0.9, 0.1, 0.2]] * 3},
                      "coloreq": {"hue": [999] * 8, "saturation": "x", "radius": 99}})
    check("a damaged file is made safe", e["levels"]["mode"] == "linked" and levels.GAP <= e["levels"]["points"][0][2]
          and e["coloreq"]["hue"] == [180.0] * 8 and e["coloreq"]["saturation"] == [1.0] * 8
          and e["coloreq"]["radius"] == 10.0, e["coloreq"])
    check("\"before\" is without both",
          not levels.active(params.without_tone(e)["levels"]) and not coloreq.active(params.without_tone(e)["coloreq"]))


def wheel(widget, pos, notches, modifiers=NONE):
    event = QWheelEvent(QPointF(pos), widget.mapToGlobal(QPointF(pos)), QPoint(), QPoint(0, int(120 * notches)),
                        Qt.MouseButton.NoButton, modifiers, Qt.ScrollPhase.NoScrollPhase, False)
    qt().sendEvent(widget, event)


def click(view, b):
    b.click()
    idle(view)


def drag(view, widget, a, b):
    QTest.mousePress(widget, LEFT, NONE, a.toPoint())
    QTest.mouseMove(widget, b.toPoint())
    QTest.mouseRelease(widget, LEFT, NONE, b.toPoint())
    idle(view)


def window():
    settings = load(TMP / "cfg" / "settings.json")
    settings.frame_on = False
    view = EditorView(settings)
    view.resize(1900, 1040)
    view.show()
    photo = raw_copy(TMP / "photos", R5, "a.CR3")
    view.open_file(photo)
    pump(lambda: view.picture is not None)
    idle(view, 0.5)
    lv, eq, canvas = view.tools.levels, view.tools.coloreq, view.canvas
    print(f"\n== the RGB levels box ({view.worker.description})")
    click(view, lv.section.head)
    check("open: the histogram of the picture", lv.graph.histogram is not None and lv.graph.histogram.sum() > 1e5)
    plain = canvas.base.image.copy()
    r = lv.graph.plot()
    y = r.center().y()

    def at(v):
        return QPointF(r.left() + v * r.width(), y)

    QTest.mouseClick(lv.graph, LEFT, NONE, at(0.3).toPoint())
    idle(view)
    check("a click on the graph alone changes nothing", view.work["levels"]["points"][0] == [0.0, 0.5, 1.0]
          and len(view.history.steps) == 1)
    drag(view, lv.graph, at(0.01), at(0.15))
    pts = view.work["levels"]["points"][0]
    check("drag the black handle: black and grey move", abs(pts[0] - 0.15) < 0.01 and abs(pts[1] - 0.575) < 0.01, pts)
    check("... the picture follows, one history step",
          canvas.base.image != plain and view.history.steps[-1]["label"] == "RGB levels"
          and len(view.history.steps) == 2)
    before = view.work["levels"]["points"][0][1]
    wheel(lv.graph, at(before).toPoint(), 5)
    idle(view)
    after = view.work["levels"]["points"][0][1]
    check("wheel: fine step of the handle under the mouse", abs(after - before - 0.01) < 1e-3, (before, after))
    QTest.mouseDClick(lv.graph, LEFT, NONE, at(0.5).toPoint())
    idle(view)
    check("double-click: the points back", view.work["levels"]["points"][0] == [0.0, 0.5, 1.0],
          view.work["levels"]["points"][0])

    click(view, lv.auto)
    pts = view.work["levels"]["points"][0]
    check("Auto: black and white from the picture", 0 <= pts[0] < 0.2 and 0.7 < pts[2] <= 1
          and abs(pts[1] - (pts[0] + pts[2]) / 2) < 1e-3, pts)
    click(view, lv.reset_button)

    def place(u, v):
        return canvas.to_widget(u * canvas.image_w, v * canvas.image_h)

    click(view, lv.pickers[2])
    check("a picker waits on the picture", view.mode is not None and view.mode.name == "levels"
          and lv.section.isEnabled() and view.tools.tone.isEnabled())
    QTest.mouseClick(canvas, LEFT, NONE, place(0.5, 0.5).toPoint())
    idle(view, 0.4)
    pts = view.work["levels"]["points"][0]
    check("white picker: white from the clicked spot, picker done", view.mode is None and pts[2] < 1.0, pts)
    click(view, lv.pickers[0])
    QTest.mouseClick(canvas, LEFT, NONE, place(0.05, 0.5).toPoint())
    idle(view, 0.4)
    check("black picker", view.work["levels"]["points"][0][0] > 0.0, view.work["levels"]["points"][0])
    click(view, lv.reset_button)
    click(view, lv.region)
    drag(view, canvas, place(0.3, 0.3), place(0.7, 0.7))
    idle(view, 0.4)
    pts = view.work["levels"]["points"][0]
    check("Auto region", view.mode is None and pts != [0.0, 0.5, 1.0]
          and view.history.steps[-1]["label"] == "Auto levels from a region", pts)
    click(view, lv.region)
    QTest.mouseClick(canvas, Qt.MouseButton.RightButton, NONE, place(0.5, 0.5).toPoint())
    idle(view)
    check("right-click cancels", view.mode is None)

    lv.mode.setCurrentIndex(1)
    lv.mode.activated.emit(1)
    idle(view)
    click(view, lv.tabs[2])
    drag(view, lv.graph, at(1.0), at(0.8))
    p = view.work["levels"]["points"]
    check("independent: the B tab changes only blue", p[2][2] < 0.82 and p[1] == [0.0, 0.5, 1.0]
          and not lv.preserve.isVisible(), p)
    view.grab().save(str(SHOTS / "levels.png"))
    click(view, lv.on)
    check("Off: the levels are kept but not applied",
          view.work["levels"]["points"] == p and not levels.active(view.work["levels"]))
    click(view, lv.reset_button)

    print("\n== the colour equalizer box")
    click(view, lv.section.head)
    click(view, eq.section.head)
    view.scroll.verticalScrollBar().setValue(10 ** 6)
    idle(view, 0.4)
    check("open: the map of the picture", view.eq_map is not None and view.eq_map["hue"].shape[1] == 1200)
    click(view, eq.tabs["saturation"])
    plain = canvas.base.image.copy()
    g = eq.graph
    node = QPointF(g._x(coloreq.node_hues()[2]), g._y(1.0))
    drag(view, g, node, node + QPointF(0, -40))
    sat = view.work["coloreq"]["saturation"]
    check("drag the Yellow node up", sat[2] > 1.2 and sat.count(1.0) == 7, sat)
    check("... the picture follows", canvas.base.image != plain
          and view.history.steps[-1]["label"] == "Colour equalizer")
    start = sat[2]
    wheel(g, node.toPoint(), -5)
    idle(view)
    check("wheel on the graph", abs(view.work["coloreq"]["saturation"][2] - start + 0.1) < 1e-6,
          view.work["coloreq"]["saturation"][2])
    wheel(g, node.toPoint(), -1, Qt.KeyboardModifier.AltModifier)
    check("Alt + wheel changes the tab", eq.tab == "brightness", eq.tab)
    click(view, eq.tabs["saturation"])
    QTest.mouseClick(g, Qt.MouseButton.MiddleButton, NONE, node.toPoint())
    idle(view)
    check("middle click shows the sliders of this tab",
          eq.node_sliders["saturation"][0].isVisible() and not eq.node_sliders["hue"][0].isVisible())
    eq.node_sliders["saturation"][5].box.setValue(0.4)
    idle(view)
    check("a slider changes its colour", view.work["coloreq"]["saturation"][5] == 0.4)
    click(view, eq.slider_button)
    QTest.mouseDClick(g, LEFT, NONE, node.toPoint())
    idle(view)
    check("double-click resets the tab", view.work["coloreq"]["saturation"] == [1.0] * 8,
          view.work["coloreq"]["saturation"])

    click(view, eq.adjust)
    pos = place(0.6, 0.3)               # a coloured part of the photo
    QTest.mouseMove(canvas, pos.toPoint())
    idle(view)
    check("Adjust on picture: the pointed colour is marked on the curve", g.marker is not None)
    check("... and the other boxes stay usable", view.tools.crop_section.isEnabled()
          and view.tools.perspective_section.isEnabled() and view.tools.tone.isEnabled())
    zoom = canvas.current_zoom()
    for _ in range(10):
        wheel(canvas, pos.toPoint(), 1)
    idle(view, 0.4)
    sat = view.work["coloreq"]["saturation"]
    check("... the wheel raises that colour, not the zoom",
          sum(v != 1.0 for v in sat) == 1 and max(sat) > 1.15 and canvas.current_zoom() == zoom, sat)
    view.grab().save(str(SHOTS / "adjust.png"))
    canvas.setFocus()
    QTest.keyPress(canvas, Qt.Key.Key_A)
    wheel(canvas, pos.toPoint(), 1)
    QTest.keyRelease(canvas, Qt.Key.Key_A)
    idle(view)
    check("... with A held the wheel zooms", canvas.current_zoom() > zoom and view.work["coloreq"]["saturation"] == sat)
    canvas.fit()
    view.undo()
    idle(view)
    check("... undo works while adjusting", view.work["coloreq"]["saturation"] == [1.0] * 8
          and view.mode is not None)
    view.redo()
    QTest.keyClick(canvas, Qt.Key.Key_Escape)
    idle(view)
    check("... Esc ends it", view.mode is None and view.work["coloreq"]["saturation"] == sat)

    click(view, eq.pick_shift)
    QTest.mouseMove(canvas, pos.toPoint())
    idle(view)
    hue = g.marker
    check("pointing while placing: the colour is marked on the curve", hue is not None)
    view.grab().save(str(SHOTS / "placing.png"))
    QTest.mouseClick(canvas, LEFT, NONE, pos.toPoint())
    idle(view, 0.3)
    away = coloreq.nearest(g.marked(), view.work["coloreq"]["shift"])[1] if g.marked() is not None else None
    check("... after the click the line stays, with a node on it",
          g.marker is None and g.pinned is not None and abs(away) < 1.5, (g.pinned, away))
    view.grab().save(str(SHOTS / "placed.png"))
    check("node placement picker", view.mode is None and -23 <= view.work["coloreq"]["shift"] <= 23
          and view.history.steps[-1]["label"] == "Node placement picked", view.work["coloreq"]["shift"])
    click(view, eq.options.head)
    click(view, eq.pick_white)
    QTest.mouseClick(canvas, LEFT, NONE, place(0.5, 0.5).toPoint())
    idle(view, 0.3)
    check("white level picker", view.work["coloreq"]["white"] != 1.0 and view.mode is None,
          view.work["coloreq"]["white"])
    edited = canvas.base.image.copy()
    click(view, eq.show_weight)
    idle(view, 0.4)
    check("Show weighting: another picture, the edits unchanged",
          canvas.base.image != edited and view.history.index == len(view.history.steps) - 1)
    view.grab().save(str(SHOTS / "weighting.png"))
    click(view, eq.show_change)
    idle(view, 0.4)
    view.grab().save(str(SHOTS / "changes.png"))
    click(view, eq.show_change)
    idle(view, 0.4)
    check("... and back", view.eq_view is None and canvas.base.image == edited)
    eq.option_sliders["effect"].box.setValue(30)
    eq.option_sliders["threshold"].box.setValue(0.05)
    idle(view)
    check("options are edits too", view.work["coloreq"]["effect"] == 30
          and view.work["coloreq"]["threshold"] == 0.05)
    click(view, eq.filter)
    check("guided filter off greys its radii", not eq.option_sliders["radius"].isEnabled()
          and not view.work["coloreq"]["filter"])

    eq.presets.setCurrentIndex(1)
    eq.presets.activated.emit(1)
    idle(view, 0.4)
    name = list(coloreq.PRESETS)[0]
    check("a preset sets everything, one history step",
          view.work["coloreq"] == coloreq.preset(name) and view.history.steps[-1]["label"] == f"Preset: {name}")
    view.grab().save(str(SHOTS / "preset.png"))
    click(view, eq.section.head)
    check("a closed box leaves no view and no mode", view.eq_view is None and view.mode is None)

    print("\n== saved and exported")
    view.work["levels"]["points"][0] = [0.05, 0.45, 0.95]
    view.commit("levels")
    idle(view)
    want = copy.deepcopy(view.work)
    check("Save", view.save())
    data = sidecar.read(view.sht_path)
    check("the .sht holds both, as version 3", data["format_version"] == 3
          and data["edits"]["coloreq"] == want["coloreq"] and data["edits"]["levels"] == want["levels"])
    view.open_file(view.sht_path)
    pump(lambda: view.picture is not None and not view.opening)
    idle(view, 0.5)
    check("opened again: the same edits", view.work == want and not view.is_dirty())
    view.export_now()
    pump(lambda: view.exporter is None or view.last_export and not view.busy_exporting(), timeout=60)
    idle(view, 0.5)
    files = sorted((TMP / "photos").rglob("*.jpg"))
    check("export with both tools", files and files[0].stat().st_size > 1e5, files)
    view.reset_all()
    idle(view)
    check("Reset all takes both back",
          not levels.active(view.work["levels"]) and not coloreq.active(view.work["coloreq"]))
    view.save()
    check("a file without them is version 3 while its history has them",
          sidecar.read(view.sht_path)["format_version"] == 3)

    click(view, lv.section.head) if not lv.section.is_open else None
    old = lv.graph.histogram
    view.open_file(raw_copy(TMP / "photos", R5, "b.CR3"))
    pump(lambda: view.picture is not None and not view.opening)
    idle(view, 0.8)
    check("another photo: its own histogram, nothing carried over",
          lv.graph.histogram is not None and lv.graph.histogram is not old and view.mode is None
          and not levels.active(view.work["levels"]))

    print("\n== graphics card and processor")
    picture = view.picture
    view.shutdown()
    return picture, want


def backends(photo_edits):
    from app.editor import decode, lens, pipeline, tuning
    tune = tuning.load({})
    out, tiled = {}, {}
    e = photo_edits
    e["coloreq"] = coloreq.preset("Teal and orange")
    e["coloreq"].update(effect=40.0, radius=6.0)
    e["levels"]["points"][0] = [0.05, 0.4, 0.95]
    for name in ("gpu", "cpu"):
        backend = accel.create(name)
        if backend.name != name:
            print(f"(no {name} here)")
            continue
        raw = decode.load(TMP / "photos" / "a.CR3", tune["demosaic"])
        r = pipeline.Renderer(backend, pipeline.Picture(raw, backend.prepare(raw), lens.LensDB(), tune))
        out[name] = r.render(e, "final", 1.0, (2000, 1500, 1500, 1100))
        tiled[name] = r.render(e, "final", 1.0, (2300, 1900, 500, 300))
        d = np.abs(out[name][400:700, 300:800].astype(int) - tiled[name].astype(int))
        check(f"{name}: a piece is the same as its place in the whole", d.max() <= 1, d.max())
    if len(out) == 2:
        d = np.abs(out["gpu"].astype(int) - out["cpu"].astype(int))
        check("both give the same picture", d.max() <= 2 and d.mean() < 0.05, (d.max(), d.mean()))


def main():
    qt()
    logic()
    _, edits = window()
    backends(edits)
    finish()


if __name__ == "__main__":
    main()
