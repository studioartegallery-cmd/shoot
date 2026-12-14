# 1.1
"""The film strip and the compare screen: which files are listed, real clicks on the strip, zoom and drag on both
pictures, lining the second one up by hand, and that the compared photo is only looked at.

    QT_QPA_PLATFORM=offscreen .venv/bin/python -I tests/30_09_filmstrip_compare.py [folder for screenshots]
"""

import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from editor_common import R5, check, finish, idle, pump, qt, raw_copy, temp_folder        # noqa: E402

from PySide6.QtCore import QPoint, QPointF, Qt                                             # noqa: E402
from PySide6.QtGui import QImage                                                           # noqa: E402
from PySide6.QtTest import QTest                                                           # noqa: E402

from app.editor import shots, sidecar                                                      # noqa: E402
from app.editor.ui.editor_view import EditorView                                           # noqa: E402
from app.settings import load                                                              # noqa: E402

TMP = temp_folder("30_09")
SHOTS = Path(sys.argv[1]) if len(sys.argv) > 1 else TMP / "screens"
SHOTS.mkdir(parents=True, exist_ok=True)


def names(view):
    return [p.name for p in view.filmstrip.paths()]


def ready(view):
    pump(lambda: view.picture is not None and not view.opening, 60)
    idle(view)


def compared(view):
    pump(lambda: view.compare.ready() and view.compare.canvas.base is not None, 60)
    pump(settle=0.4)


def click(view, path, double=False):
    strip = view.filmstrip
    pos = strip.visualItemRect(strip.item_of(path)).center()
    QTest.mouseClick(strip.viewport(), Qt.MouseButton.LeftButton, pos=pos)
    if double:
        QTest.mouseDClick(strip.viewport(), Qt.MouseButton.LeftButton, pos=pos)
        QTest.mouseRelease(strip.viewport(), Qt.MouseButton.LeftButton, pos=pos)
    pump(settle=0.1)


def same_view(view):
    a, b = view.canvas, view.compare.canvas
    return (a.zoom == b.zoom and abs(a.center.x() - b.center.x()) < 1e-6 and abs(a.center.y() - b.center.y()) < 1e-6)


def main():
    qt()
    day = TMP / "day"
    a = raw_copy(day, R5, "20261214_100000_0001.CR3")
    b = raw_copy(day, R5, "20261214_100100_0002.CR3")
    c = raw_copy(day, R5, "20261214_100200_0003.CR3")
    picture = QImage(600, 400, QImage.Format.Format_RGB32)
    picture.fill(0x808080)
    for name in ("20261214_100000_0001.jpg",          # export of a
                 "20261214_100000_0001_2.jpg",        # "Keep both"
                 "20261214_100000_0001_ig_1x1.jpg",   # Instagram copy
                 "other_name.jpg",                    # export of an edit saved under another name
                 "from_the_phone.jpg"):               # a photo of its own
        picture.save(str(day / name))
    (day / "other_name.sht").write_text(json.dumps({"format": "shoot-edit", "format_version": 1, "edits": {},
                                                    "raw": {"name": a.name}}))
    want = [a.name, b.name, c.name, "from_the_phone.jpg"]
    check("the strip lists the photos, not the exports", [p.name for p in shots.photos(day)] == want,
          str([p.name for p in shots.photos(day)]))

    view = EditorView(load(TMP / "cfg" / "settings.json"))
    view.resize(2560, 1400)
    view.show()
    view.open_file(b)
    ready(view)
    view.apply("exposure", None, lambda e: e.update(exposure=0.7))
    view.save()
    saved_b = sidecar.path_for(b).read_bytes()
    view.open_file(a)
    ready(view)
    pump(lambda: not view.filmstrip.busy(), 30, settle=0.2)
    check("the strip is shown with the folder's photos", view.filmstrip.isVisible() and names(view) == want, str(names(view)))

    click(view, a)
    check("a click on the photo being edited does nothing", view.compare.path is None)

    view.canvas.set_zoom(0.5)
    click(view, b)
    compared(view)
    check("a click shows the other photo beside it, with the edits of its .sht",
          view.compare.path == b and view.compare.edits["exposure"] == 0.7)
    values = view.column.values, view.compare.column.values
    check("the settings are under both, the difference marked",
          values[0].get("Exposure") == "+0.00 EV" and values[1].get("Exposure") == "+0.70 EV"
          and "Exposure" in view.compare.column.differing and "Aperture" not in view.compare.column.differing,
          str(values))
    check("both pictures are the same size on the screen", view.canvas.size() == view.compare.canvas.size(),
          f"{view.canvas.size()} {view.compare.canvas.size()}")
    check("the second one arrives at the zoom of the first", view.compare.canvas.zoom == 0.5 and same_view(view))
    check("Before / after is off while comparing", not view.act_before.isEnabled())
    view.grab().save(str(SHOTS / "compare.png"))

    left, right = view.canvas, view.compare.canvas

    def at(canvas):
        """The middle of the canvas, in pixels of its picture."""
        return canvas.center.x() * canvas.image_w, canvas.center.y() * canvas.image_h

    def apart():
        return at(right)[0] - at(left)[0], at(right)[1] - at(left)[1]

    def close(p, q):
        return abs(p[0] - q[0]) < 0.01 and abs(p[1] - q[1]) < 0.01

    def drag(canvas, dx, dy):
        middle = QPoint(canvas.width() // 2, canvas.height() // 2)
        QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=middle)
        QTest.mouseMove(canvas, middle + QPoint(dx, dy))
        QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=middle + QPoint(dx, dy))
        pump(settle=0.1)

    def zoom(canvas, factor):
        canvas.set_zoom(factor, QPointF(200, 200))
        pump(settle=0.1)

    zoom(left, 1.0)
    check("zooming the left picture zooms both", same_view(view))
    zoom(right, 1.5)
    check("zooming the right picture zooms both", same_view(view))
    zoom(left, 1.0)
    drag(left, -150, -90)
    check("dragging the left picture moves both", same_view(view) and close(apart(), (0, 0)))

    held = at(left)
    drag(right, 0, -120)
    check("dragging the right picture moves it alone", at(left) == held and close(apart(), (0, 120)), str(apart()))
    check("... and says it is lined up by hand", "lined up" in view.compare.column.name.text())
    drag(left, -200, 70)
    check("dragging the left one then moves both, the difference kept", at(left) != held and close(apart(), (0, 120)),
          str(apart()))
    zoom(left, 2.0)
    check("... also after zooming on the left", close(apart(), (0, 120)), str(apart()))
    zoom(right, 1.0)
    check("... and on the right", close(apart(), (0, 120)), str(apart()))

    zoom(left, 0.17)                     # the height now fits in its column, the width does not
    left.set_center(0.5, 0.5)
    pump(settle=0.1)
    drag(right, -60, 0)
    zoom(left, 1.0)
    check("a sideways drag where the height cannot move keeps the height",
          abs(apart()[1] - 120) < 0.01 and abs(apart()[0] - 60 / 0.17) < 6, str(apart()))
    kept = apart()
    left.set_center(0.5, 1.0)            # the bottom edge: the right one is stopped by its own edge first
    pump(settle=0.1)
    stopped = apart()[1]
    left.set_center(0.5, 0.5)
    pump(settle=0.1)
    check("stopped by an edge, then back: lined up again", stopped < 1 and close(apart(), kept), f"{stopped} {apart()}")
    view.grab().save(str(SHOTS / "lined_up.png"))
    left.fit()
    pump(settle=0.1)
    check("Fit fits both", right.zoom is None)
    zoom(left, 1.0)
    check("... and the difference is still there after it", close(apart(), kept), str(apart()))

    QTest.mouseDClick(right, Qt.MouseButton.LeftButton, pos=QPoint(300, 300))
    QTest.mouseRelease(right, Qt.MouseButton.LeftButton, pos=QPoint(300, 300))
    pump(settle=0.1)
    check("a double click on the right picture undoes it",
          view.compare.shift is None and same_view(view) and "lined up" not in view.compare.column.name.text())

    view.apply("crop", None, lambda e: e["crop"].update(rect=[0.05, 0.2, 0.85, 0.9]))
    pump(settle=0.3)
    zoom(left, 1.0)
    left.set_center(0.5, 0.5)
    pump(settle=0.1)
    # the left is cropped by 409.6 and 1092.8 pixels from the left and top: drag the right until the same detail is there
    target = (at(left)[0] + 0.05 * view.picture.W, at(left)[1] + 0.2 * view.picture.H)
    for _ in range(12):
        dx, dy = at(right)[0] - target[0], at(right)[1] - target[1]
        if abs(dx) < 1 and abs(dy) < 1:
            break
        drag(right, round(max(-300, min(300, dx))), round(max(-300, min(300, dy))))
    zoom(left, 2.0)
    left.set_center(0.4, 0.6)
    pump(settle=0.1)
    target = (at(left)[0] + 0.05 * view.picture.W, at(left)[1] + 0.2 * view.picture.H)
    check("cropped against uncropped: lined up once, the same detail is in the middle of both everywhere",
          close(tuple(round(v) for v in at(right)), tuple(round(v) for v in target))
          or (abs(at(right)[0] - target[0]) < 2 and abs(at(right)[1] - target[1]) < 2), f"{at(right)} {target}")
    view.undo()
    left.fit()
    pump(settle=0.3)
    pump(lambda: view.compare.canvas.detail is not None and view.compare.canvas.detail.z == 1.0, 30)
    check("the compared picture is sharp when zoomed in", view.compare.canvas.detail is not None)
    view.canvas.fit()
    pump(settle=0.1)
    check("Fit fits both", view.compare.canvas.zoom is None)

    view.apply("exposure", None, lambda e: e.update(exposure=0.7))
    pump(settle=0.1)
    check("a change on the left is in its settings at once",
          view.column.values["Exposure"] == "+0.70 EV" and "Exposure" not in view.column.differing)

    zoom(left, 1.0)
    drag(right, 0, -80)
    left.fit()
    click(view, c)
    compared(view)
    check("another photo starts without the adjustment", view.compare.shift is None)
    check("a click on a third photo swaps the right side", view.compare.path == c
          and view.compare.column.values["Exposure"] == "+0.00 EV")
    check("... which is said to be unedited", "not edited yet" in view.compare.column.name.text())
    check("comparing writes nothing", sidecar.path_for(b).read_bytes() == saved_b and not sidecar.path_for(c).exists())

    view.compare.column.close_button.click()
    pump(settle=0.3)
    check("the ✕ gives back the normal screen", view.compare.path is None and not view.compare.column.isVisible()
          and not view.column.header.isVisible() and not view.column.info.isVisible() and view.act_before.isEnabled())
    click(view, b)
    QTest.keyClick(view.canvas, Qt.Key.Key_Escape)
    check("Esc does the same", view.compare.path is None)

    asked = []
    view.ask_unsaved = lambda: asked.append(1) or "discard"
    click(view, c, double=True)
    ready(view)
    check("a double click edits that photo, asking about unsaved changes once",
          view.path == c and len(asked) == 1 and view.compare.path is None, f"{view.path} {len(asked)}")

    d = day / "20261214_100300_0004.CR3"
    part = day / ".incoming_cam_1.part"
    shutil.copyfile(a, part)
    part.rename(d)
    pump(lambda: d.name in names(view), 10)
    check("a new shot appears in the strip", names(view) == want[:3] + [d.name, "from_the_phone.jpg"], str(names(view)))

    click(view, a)
    compared(view)
    view.open_file(b)
    ready(view)
    check("opening another photo keeps the comparison", view.compare.path == a and view.compare.column.isVisible())
    view.open_file(a)
    ready(view)
    check("... unless it is the compared one", view.compare.path is None)
    click(view, b)
    view.close_file()
    check("closing the editor clears strip and comparison",
          view.compare.path is None and not view.filmstrip.isVisible() and view.filmstrip.count() == 0)
    view.shutdown()
    finish()


main()
