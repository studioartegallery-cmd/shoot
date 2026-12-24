# 1.1
"""The editor inside the Shoot window, without a camera: getting in and out, what Shoot does meanwhile, the tools, the
unsaved-changes questions on every way out, the .sht file and the settings dialog. The dialogs are answered by the test.

    QT_QPA_PLATFORM=offscreen .venv/bin/python -I tests/30_03_editor_window.py [folder for screenshots]
"""

import copy
import json
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from editor_common import R5, R50, check, finish, idle, pump, qt, raw_copy, temp_folder    # noqa: E402

from PySide6.QtCore import QPoint, QPointF, Qt                                             # noqa: E402
from PySide6.QtTest import QTest                                                           # noqa: E402

from app.control import ControlLogic                                                       # noqa: E402
from app.editor import geometry, recent, sidecar                                           # noqa: E402
from app.editor.ui import dialogs                                                          # noqa: E402
from app.settings import Settings, load                                                    # noqa: E402
from app.settings import save as save_settings                                             # noqa: E402

TMP = temp_folder("30_03")
SHOTS = Path(sys.argv[1]) if len(sys.argv) > 1 else TMP / "screens"
SHOTS.mkdir(parents=True, exist_ok=True)
CAMERA, ASKED = [], []          # what was sent to the camera; which dialogs came
ANSWERS = {}                    # dialog -> the answers still to give


def answer(name, default=None):
    def fn(*args):
        ASKED.append(name)
        queue = ANSWERS.get(name)
        return queue.pop(0) if queue else default
    return fn


def make_window(settings):
    from app.ui import main_window as mw
    win = mw.MainWindow(settings=settings, rescue_folder=TMP / "rescue")
    win._started = True                                      # as if start() had run; no camera worker in this test
    win.client.live_view_on = True

    def live_view(on, fps=None, wait=True, timeout=30.0):
        CAMERA.append(("live_view", on))
        win.client.live_view_on = on
        win.client.session["live_view"] = on
    win.client.live_view = live_view
    win.state = mw.CONNECTED
    win.resize(2560, 1400)
    win.show()
    win.activateWindow()
    pump(settle=0.2)
    return win


def key(win, k, modifiers=Qt.KeyboardModifier.NoModifier):
    QTest.keyClick(win.focusWidget() or win, k, modifiers)
    pump(settle=0.05)


def shot(win, name):
    pump(settle=0.3)
    win.grab().save(str(SHOTS / f"{name}.png"))


def camera_shot(win, source):
    """A photo arrives from the camera's own shutter button."""
    folder = Path(win.settings.destination)
    folder.mkdir(parents=True, exist_ok=True)
    part = folder / ".incoming_cam_1.part"
    shutil.copyfile(source, part)
    info = {"path": str(part), "name": "capt0001.cr3", "ext": ".CR3", "size": part.stat().st_size, "rescued": False}
    win._on_new_file({"files": [info], "path": str(part), "size": info["size"], "source": "camera",
                      "shot_time": time.time()})


def main():
    qt()
    shoots = []
    ControlLogic.shoot = lambda self: shoots.append("shoot")
    ControlLogic.af = lambda self: shoots.append("af")
    photos = TMP / "photos"
    a, b = raw_copy(photos, R5, "a.CR3"), raw_copy(photos, R50, "b.CR3")
    original = a.read_bytes()
    settings = load(TMP / "cfg" / "settings.json")
    settings.destination, settings.editor, settings.open_after_shot = TMP / "shots", "/bin/true", True
    save_settings(settings)

    dialogs.open_file = answer("open")
    dialogs.other_raw = answer("other_raw", False)
    dialogs.find_raw = answer("find_raw")
    dialogs.warn = answer("warn")
    win = make_window(settings)
    win._ask_file = answer("shoot_open", "")

    print("\n== the Shoot window")
    check("menu bar: File with Open (Ctrl+O) and Open recent", [x.text() for x in win.menuBar().actions()] == ["File"]
          and win.open_action.shortcut().toString() == "Ctrl+O" and win.recent_menu.title() == "Open recent")
    check("Edit button next to Open, off without a last shot", not win.right_panel.edit_button.isEnabled())
    key(win, Qt.Key.Key_O, Qt.KeyboardModifier.ControlModifier)
    key(win, Qt.Key.Key_F)
    check("Ctrl+O and F work in Shoot", ASKED == ["shoot_open"] and shoots == ["af"], f"{ASKED} {shoots}")
    camera_shot(win, a)
    pump(settle=0.2)
    check("a shot enables Edit", win.right_panel.edit_button.isEnabled() and win.right_panel.open_button.isEnabled())
    check("... and, with \"open after every shot\", goes to the external editor", win.handoff.pending == 1
          or win.handoff._current is not None or win.handoff.results, str(win.handoff.results))
    pump(settle=0.3)
    win.handoff.tick()
    shot(win, "01_shoot")

    print("\n== into the editor")
    ASKED.clear()
    shoots.clear()
    CAMERA.clear()
    last = win.right_panel._shot["path"]
    win.right_panel.edit_button.click()
    ed = win.editor
    pump(lambda: ed.picture is not None, timeout=30)
    idle(ed)
    check("the editor replaces the window", win.pages.currentWidget() is ed and not win.menuBar().isVisible()
          and not win.statusBar().isVisible() and not win.control_panel.isVisible() and ed.path == last)
    check("title: Shoot editor: <file name>", win.windowTitle() == f"Shoot editor: {last.name}", win.windowTitle())
    check("live view is switched off", CAMERA == [("live_view", False)], str(CAMERA))
    for k, m in ((Qt.Key.Key_Space, Qt.KeyboardModifier.ControlModifier), (Qt.Key.Key_F, Qt.KeyboardModifier.NoModifier),
                 (Qt.Key.Key_M, Qt.KeyboardModifier.NoModifier), (Qt.Key.Key_Left, Qt.KeyboardModifier.NoModifier)):
        key(win, k, m)
    check("no Shoot shortcut works", shoots == [] and not any(s.isEnabled() for s in win._shortcuts), str(shoots))
    key(win, Qt.Key.Key_O, Qt.KeyboardModifier.ControlModifier)
    check("Ctrl+O is the editor's Open here", ASKED == ["open"], str(ASKED))
    queued, results = win.handoff.pending, len(win.handoff.results)
    count = len(list((TMP / "shots").rglob("*.CR3")))
    camera_shot(win, a)
    pump(settle=0.3)
    check("a shot with the camera's button is saved, and nothing is opened", len(list((TMP / "shots").rglob("*.CR3")))
          == count + 1 and win.handoff.pending == queued and len(win.handoff.results) == results and ed.path == last)
    win._on_camera_event({"name": "live_view", "data": {"on": True}})
    check("live view that comes on meanwhile is switched off again", CAMERA[-1] == ("live_view", False))
    shot(win, "02_editor")

    print("\n== the tools and the history")
    check("a new photo: Original, lens on, frame on 20 mm, nothing to save", [s["label"] for s in ed.history.steps]
          == ["Original"] and ed.work["lens"]["on"] and ed.work["frame"]["on"] and not ed.is_dirty()
          and ed.work["frame"]["width_mm"] == 20)
    ed.tools.exposure.box.setValue(0.35)
    check("history entry names tool and value; the title gets a *", ed.history.steps[-1]["label"] ==
          "Exposure +0.35 EV" and win.windowTitle().endswith("*"), ed.history.steps[-1]["label"])
    ed.tools.exposure.box.setValue(0.5)
    ed.tools.contrast.box.setValue(20)
    check("same tool merges, another adds", [s["label"] for s in ed.history.steps] ==
          ["Original", "Exposure +0.50 EV", "Contrast +20"])
    ed.tools.contrast.slider.reset.emit()
    check("double-click resets a slider", ed.work["contrast"] == 0)
    key(win, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    check("Ctrl+Z undoes", ed.history.index == 1 and ed.work["contrast"] == 0 and ed.work["exposure"] == 0.5)
    key(win, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
    check("Ctrl+Shift+Z redoes", ed.history.index == 2)
    ed.history_panel.step_chosen.emit(0)
    check("a click in the history goes there; later entries grey", ed.work["exposure"] == 0 and ed.history.index == 0
          and ed.history_panel.list.count() == 3)
    ed.history_panel.step_chosen.emit(2)

    size = (ed.geometry().out_w, ed.geometry().out_h)
    ed.tools.right.click()
    idle(ed)
    g = ed.geometry()
    check("rotate: width and height change places", (g.out_w, g.out_h) == size[::-1]
          and ed.canvas.base.size == size[::-1])
    ed.tools.left.click()
    ed.tools.crop_button.click()
    ed.tools.ratio.setCurrentIndex(ed.tools.ratio.findData("1:1"))
    key(win, Qt.Key.Key_Return)
    idle(ed)
    g = ed.geometry()
    check("crop 1:1, Enter keeps it: a square", ed.mode is None and abs(g.out_w - g.out_h) <= 1
          and ed.history.steps[-1]["label"] == "Crop", f"{g.out_w}x{g.out_h}")
    ed.tools.crop_button.click()
    ed.canvas.setFocus()
    c = ed.canvas
    r = ed.mode._screen_rect(c)
    QTest.mousePress(c, Qt.MouseButton.LeftButton, pos=r.topLeft().toPoint())
    QTest.mouseMove(c, (r.topLeft() + QPointF(100, 100)).toPoint())
    QTest.mouseRelease(c, Qt.MouseButton.LeftButton, pos=(r.topLeft() + QPointF(100, 100)).toPoint())
    smaller = ed.geometry().crop[2]
    shot(win, "03_crop")
    key(win, Qt.Key.Key_Escape)
    check("dragging a corner makes the crop smaller; Esc forgets it", smaller < g.crop[2] and ed.geometry().crop[2]
          == g.crop[2], f"{smaller} {g.crop[2]}")

    # the frame inside and around the size, with nothing typed under Scale
    def span():
        g = ed.geometry("final")
        k = 25.4 / g.ppi
        start = -(ed.ruler()[3]) * k
        left, right = -g.frame_px * k - start, (g.out_w + g.frame_px) * k - start       # as the ruler reads them
        return left, right, g.crop[2] / 300 * 25.4

    left, right, natural = span()
    check("frame inside: the ruler reads 0 to the size", abs(left) < 0.2 and right <= natural + 0.2
          and right > natural - 5, f"{left} {right} {natural}")
    shot(win, "02b_frame_inside")
    ed.tools.frame_inside.click()
    idle(ed)
    left, right, natural = span()
    check("frame around: from -20 mm to the size + 20", abs(left + 20) < 0.2 and abs(right - natural - 20) < 0.2,
          f"{left} {right} {natural}")
    shot(win, "02c_frame_around")
    ed.tools.frame_inside.click()
    idle(ed)

    # sizes and units (first with the frame added around the size)
    ed.tools.frame_inside.click()
    ed.tools.width_box.setValue(300.0)
    g = ed.geometry()
    check("Width 300 mm: 3543 px, the height follows", (g.out_w, g.out_h) == (3543, 3543), f"{g.out_w}x{g.out_h}")
    ed.tools.link.click()
    ed.tools.height_box.setValue(200.0)
    g = ed.geometry()
    check("chain open: width and height separate", (g.out_w, g.out_h) == (3543, 2362), f"{g.out_w}x{g.out_h}")
    ed.tools.link.click()
    ed.tools.resample.click()
    g = ed.geometry()
    check("resample off: the photo's own pixels, the resolution says the size", g.out_w == g.crop[2]
          and abs(g.ppi - g.out_w * 25.4 / 300.0) < 0.5, f"{g.out_w} {g.ppi}")
    ed.tools.resample.click()
    ed.tools.scale_reset.click()
    before = (ed.geometry().out_w, ed.geometry().out_h, ed.geometry().frame_px, dict(ed.work["frame"]))
    for unit, res in (("cm", "ppcm"), ("in", "ppi"), ("px", "ppi"), ("mm", "ppi")):
        settings.length_unit, settings.resolution_unit = unit, res
        ed.settings_changed()
        g = ed.geometry()
        if (g.out_w, g.out_h, g.frame_px, ed.work["frame"]) != before or unit not in ed.tools.frame_width_label.text():
            check(f"units {unit}", False, f"{g.out_w} {g.frame_px}")
    check("switching the units changes no picture, only the numbers shown", ed.tools.frame_width.value() == 20)

    # before / after, zoom
    key(win, Qt.Key.Key_B)
    idle(ed)
    check("B: split view with a Before picture", ed.canvas.split and ed.canvas.before_base is not None
          and ed.act_before.isChecked())
    ed.canvas.split_at = 0.5
    grabbed = ed.canvas.grab().toImage()
    check("... and the tools stay usable", ed.tools.tone.isEnabled())
    ed.canvas.set_zoom(5.0)
    idle(ed)
    check("the wheel zooms to at most 200 %, with a sharp part", ed.canvas.current_zoom() == 2.0
          and ed.canvas.detail is not None and ed.canvas.before_detail is not None)
    centre = QPointF(ed.canvas.center)
    mid = QPoint(ed.canvas.width() // 3, ed.canvas.height() // 2)
    QTest.mousePress(ed.canvas, Qt.MouseButton.LeftButton, pos=mid)
    QTest.mouseMove(ed.canvas, mid + QPoint(120, 80))
    QTest.mouseRelease(ed.canvas, Qt.MouseButton.LeftButton, pos=mid + QPoint(120, 80))
    check("dragging pans", ed.canvas.center != centre)
    nav = ed.navigator
    QTest.mouseClick(nav, Qt.MouseButton.LeftButton, pos=nav._inner().center().toPoint())
    idle(ed)
    check("the navigator moves the view", abs(ed.canvas.center.x() - 0.5) < 0.02 and abs(ed.canvas.center.y() - 0.5) < 0.02,
          f"{ed.canvas.center}")
    shot(win, "04_before_zoom")
    ed.canvas.fit()
    key(win, Qt.Key.Key_B)

    # white balance
    idle(ed)
    ed.tools.picker.click()
    at = ed.canvas.to_widget(ed.canvas.image_w * 0.5, ed.canvas.image_h * 0.02).toPoint()
    QTest.mouseClick(ed.canvas, Qt.MouseButton.LeftButton, pos=at)
    pump(lambda: ed.work["wb"]["mode"] == "custom", timeout=10)
    check("picker: a click sets the white balance, named in the history", ed.mode is None
          and ed.history.steps[-1]["label"].startswith("White balance ") and " K" in ed.history.steps[-1]["label"],
          ed.history.steps[-1]["label"])
    ed.tools.as_shot.click()
    check("As shot goes back", ed.work["wb"]["mode"] == "asshot")
    ed.tools.temperature.box.setValue(7000)
    check("the Temperature slider switches to Custom", ed.work["wb"]["mode"] == "custom"
          and ed.work["wb"]["temp"] == 7000)

    # lens
    name = ed.tools.lens_name.text()
    info = ed.picture.lens_info(ed.work["lens"])
    dialog = dialogs.LensDialog(info, None, ed)
    dialog.filter.setText("rf 50mm")
    visible = [dialog.list.item(i).text() for i in range(dialog.list.count()) if not dialog.list.item(i).isHidden()]
    check(f"lens detected ({name}); Change… lists this camera's profiles and searches", info.lens is not None
          and dialog.list.count() > 50 and visible and all("50mm" in v for v in visible), f"{len(visible)}")

    # perspective: guides, a corner, arrows, OK
    ed.tools.perspective_button.click()
    idle(ed)
    ed.tools.place_guides.click()
    check("Place guides: all four at 10 %", ed.work["perspective"]["guides_h"] == [0.1, 0.9]
          and ed.work["perspective"]["guides_v"] == [0.1, 0.9])
    c = ed.canvas
    p0 = c.to_widget(c.image_w * 0.04, c.image_h * 0.05).toPoint()
    target = c.to_widget(c.image_w * 0.1, c.image_h * 0.1).toPoint()
    def corner():
        return ed.work["perspective"]["corners"][0]

    def pixels_from(before):
        g = ed.geometry("nocrop")
        return (round((corner()["p"][0] - before[0]) * g.canvas_w, 6), round((corner()["p"][1] - before[1])
                * g.canvas_h, 6))

    QTest.mouseClick(c, Qt.MouseButton.LeftButton, pos=p0)
    idle(ed)
    check("a click on a corner sends it to its circle", corner() is not None and corner()["d"] is None, str(corner()))
    check("... and opens the frame on it", c.loupe is not None and c.loupe[0] is not None and c.loupe[4] is not None)
    frame = c.loupe[4]
    each = frame.width() / ed.frame_pixels * c.dpr()
    check("in the frame one pixel of the photo is at least 3 screen pixels, a whole number",
          each >= 3 and abs(each - round(each)) < 1e-9, str(each))
    check("both guides run through the middle of the frame", sorted(k for k, f in c.loupe[3]) == ["h", "v"]
          and all(abs(f - 0.5) <= 1.0 / ed.frame_pixels for k, f in c.loupe[3]), str(c.loupe[3]))
    QTest.mouseMove(c, target + QPoint(200, 150))
    pump(settle=0.2)
    check("the frame stays when the mouse goes away", c.loupe is not None and c.loupe[4] == frame)
    shot(win, "05_perspective_frame")
    check("the histogram cannot be dragged while the perspective tool is open", not ed.histogram.graph.isEnabled())
    before = list(corner()["p"])
    first = c.loupe[0]
    key(win, Qt.Key.Key_Right)
    idle(ed)
    check("right arrow: the picture goes one pixel right", pixels_from(before) == (-1, 0), str(pixels_from(before)))
    check("... and the frame shows it", c.loupe[0] != first and c.loupe[4] == frame)
    key(win, Qt.Key.Key_Down)
    key(win, Qt.Key.Key_Left, Qt.KeyboardModifier.ShiftModifier)
    check("down one more, Shift+left ten", pixels_from(before) == (9, -1), str(pixels_from(before)))
    key(win, Qt.Key.Key_Up, Qt.KeyboardModifier.ControlModifier)
    check("Ctrl+up twenty", pixels_from(before) == (9, 19), str(pixels_from(before)))
    before = list(corner()["p"])
    QTest.mouseClick(c, Qt.MouseButton.LeftButton, pos=c.loupe[4].center().toPoint() + QPoint(30, 0))
    moved = pixels_from(before)
    check("a click in the frame brings that spot onto the lines", abs(moved[0] - 30 * c.dpr() / each) <= 1
          and abs(moved[1]) <= 1, str(moved))
    before = list(corner()["p"])
    QTest.mouseClick(c, Qt.MouseButton.LeftButton, pos=target)
    check("a click on the circle only opens the frame again", pixels_from(before) == (0, 0)
          and c.loupe[4] is not None, str(pixels_from(before)))
    key(win, Qt.Key.Key_Return)
    check("Enter closes the frame, the perspective tool stays", ed.mode is not None and ed.mode.pinned is None
          and c.loupe is None)
    # a click well away from the corner throws the picture past its edge; further out it can be seen and clicked
    good = copy.deepcopy(ed.work["perspective"]["corners"])
    fit = c.fit_zoom()
    QTest.mouseClick(c, Qt.MouseButton.LeftButton, pos=c.to_widget(c.image_w * 0.28, c.image_h * 0.3).toPoint())
    idle(ed)
    c.set_zoom(fit / 2)
    idle(ed, 0.4)
    check("the wheel goes further out than Fit", abs(c.current_zoom() - fit / 2) < 1e-9
          and c.image_rect().width() < c.width() / 1.5)
    seen = c.around is not None and c.around.image.width() > c.image_rect().width() * 1.5
    if seen:
        w_, h_ = c.around.image.width(), c.around.image.height()
        fx, fy, fw, fh = c.around.fractions()
        beyond = sum(c.around.image.pixelColor(x, y).alpha() > 0 for x in range(0, w_, 4) for y in range(0, h_, 4)
                     if not (0 <= fx + fw * x / w_ <= 1 and 0 <= fy + fh * y / h_ <= 1))
        seen = beyond > 50
    check("... and shows what was pushed past the picture's edges", seen)
    shot(win, "05b_perspective_zoomed_out")
    c.set_zoom(fit / 100)
    idle(ed, 0.4)
    check("... as far as a quarter of Fit", abs(c.current_zoom() - fit / 4) < 1e-9, str(c.current_zoom() / fit))
    g = ed.geometry("nocrop")
    matrix, _ = geometry.perspective_matrix(ed.work["perspective"], g.canvas_w, g.canvas_h)
    px, py = geometry.apply_matrix(matrix, 0.0, 0.0)                # the photo's own top-left corner, now outside
    pos = c.to_widget(px / g.canvas_w * c.image_w + 3, py / g.canvas_h * c.image_h + 3)
    if px < 0 and py < 0 and pos.x() > 30 and pos.y() > 30:
        key(win, Qt.Key.Key_Return)
        QTest.mouseClick(c, Qt.MouseButton.LeftButton, pos=pos.toPoint())
        idle(ed)
        p = ed.work["perspective"]["corners"][0]["p"]
        check("a click out there picks that spot", p[0] < 0.05 and p[1] < 0.05, str(p))
    else:
        check("the test's point outside the picture is on the screen", False, f"{px} {py} {pos}")
    c.set_zoom(c.current_zoom() * 10)
    check("zooming in again stops at Fit", c.zoom is None, str(c.zoom))
    key(win, Qt.Key.Key_Return)
    kept = copy.deepcopy(ed.work["perspective"]["corners"])
    check("Enter keeps the click and the arrows", ed.mode.pinned is None and kept != good)
    QTest.mouseClick(c, Qt.MouseButton.LeftButton, pos=c.to_widget(c.image_w * 0.3, c.image_h * 0.7).toPoint())
    key(win, Qt.Key.Key_Right)
    QTest.mouseClick(c, Qt.MouseButton.LeftButton, pos=c.to_widget(c.image_w * 0.35, c.image_h * 0.65).toPoint())
    idle(ed)
    check("two clicks and an arrow on another corner; the second click, which cannot be used, leaves the frame open",
          ed.work["perspective"]["corners"] != kept and ed.mode.pinned == 3 and c.loupe is not None)
    key(win, Qt.Key.Key_Escape)
    idle(ed)
    check("Esc takes them all back; the tool stays open", ed.work["perspective"]["corners"] == kept
          and ed.mode is not None and ed.mode.pinned is None and c.loupe is None and ed.mode.last_corner == 0,
          str(ed.work["perspective"]["corners"]))
    key(win, Qt.Key.Key_Left)
    key(win, Qt.Key.Key_Escape)
    idle(ed)
    check("... also after the arrows alone", ed.work["perspective"]["corners"] == kept and ed.mode is not None)
    ed.work["perspective"]["corners"] = good
    ed.work_changed()
    idle(ed)
    r = geometry.guide_rect(ed.work["perspective"])
    ed.tools.perspective_ok.click()
    idle(ed)
    g = ed.geometry()
    check("OK with \"Crop to guides\": cropped to the artwork", ed.work["crop"]["rect"] == r
          and ed.history.steps[-1]["label"] == "Perspective", f"{ed.work['crop']} {g.out_w}x{g.out_h}")
    saved, steps = copy.deepcopy(ed.work["perspective"]), len(ed.history.steps)

    def matrix_now():
        g = ed.geometry("nocrop")
        return geometry.perspective_matrix(ed.work["perspective"], g.canvas_w, g.canvas_h)[0]

    bent = matrix_now()
    ed.tools.perspective_button.click()
    idle(ed)
    pers = ed.work["perspective"]
    check("opened again: no guides, the picture as it was", pers["guides_h"] == [None, None]
          and pers["guides_v"] == [None, None] and abs(matrix_now() - bent).max() < 1e-9, str(pers))
    ed.tools.perspective_ok.click()
    idle(ed)
    check("OK without touching anything changes nothing", ed.work["perspective"] == saved
          and len(ed.history.steps) == steps, str(ed.work["perspective"]))
    ed.apply("scale", None, lambda e: e["scale"].update(width_mm=1000.0, height_mm=None, linked=True))
    idle(ed)
    for tool in ("perspective", "crop"):
        ed.start_mode(tool)
        geo = ed.geometry("final")
        across = geo.crop[2] / ed.ruler()[2][0] / ed.ruler()[1] * 25.4
        across += 2 * geo.frame_px / geo.ppi * 25.4 if geo.inside else 0      # the rulers start inside the frame
        check(f"{tool}: the rulers measure the size set under Scale", abs(across - 1000.0) < 0.5, f"{across}")
        ed.finish_mode(False)
    ed.tools.scale_reset.click()
    idle(ed)
    ed.tools.perspective_button.click()
    ed.tools.place_guides.click()
    idle(ed)
    start = c.to_widget(c.image_w * 0.3, c.image_h * 0.1).toPoint()
    end = start + QPoint(0, 80)
    QTest.mousePress(c, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(c, end)
    QTest.mouseRelease(c, Qt.MouseButton.LeftButton, pos=end)
    idle(ed)
    check("a guide moves, the picture does not", ed.work["perspective"]["guides_h"][0] > 0.12
          and abs(matrix_now() - bent).max() < 1e-9, str(ed.work["perspective"]["guides_h"]))
    ed.tools.perspective_cancel.click()
    ed.tools.perspective_button.click()
    QTest.mousePress(c, Qt.MouseButton.LeftButton, pos=QPoint(c.width() // 3, 8))
    QTest.mouseMove(c, QPoint(c.width() // 3, c.height() // 3))
    QTest.mouseRelease(c, Qt.MouseButton.LeftButton, pos=QPoint(c.width() // 3, c.height() // 3))
    check("nothing comes out of the ruler", ed.work["perspective"]["guides_h"] == [None, None])
    ed.tools.perspective_cancel.click()
    shot(win, "06_scaled")

    print("\n== dragging the histogram")
    graph = ed.histogram.graph
    idle(ed)
    w, mid = graph.width(), graph.height() // 2
    for mode in ("luma", "rgb"):
        ed.histogram.choose(mode)
        steps, was = len(ed.history.steps), ed.work["exposure"]
        luma = ed.histogram.data.luma.copy()
        QTest.mousePress(graph, Qt.MouseButton.LeftButton, pos=QPoint(w // 2, mid))
        QTest.mouseMove(graph, QPoint(w // 2 + w // 8, mid))
        idle(ed)
        check(f"{mode}: dragging right raises the exposure while the button is down", ed.work["exposure"] > was + 0.3
              and len(ed.history.steps) == steps and not (ed.histogram.data.luma == luma).all(),
              str(ed.work["exposure"]))
        QTest.mouseRelease(graph, Qt.MouseButton.LeftButton, pos=QPoint(w // 2 + w // 8, mid))
        check("... and is one history step on release", ed.history.steps[ed.history.index]["label"]
              .startswith("Exposure"), ed.history.steps[ed.history.index]["label"])
        ed.undo()
        idle(ed)
    was = ed.work["exposure"]
    QTest.mousePress(graph, Qt.MouseButton.LeftButton, pos=QPoint(w // 10, mid))
    QTest.mouseMove(graph, QPoint(w // 10 + w // 4, mid))
    QTest.mouseRelease(graph, Qt.MouseButton.LeftButton, pos=QPoint(w // 10 + w // 4, mid))
    idle(ed)
    check("at the left edge the drag changes the blacks, not the exposure", 45 <= ed.work["black"] <= 55
          and ed.work["exposure"] == was and ed.tools.black.value() == ed.work["black"], str(ed.work["black"]))
    QTest.mouseDClick(graph, Qt.MouseButton.LeftButton, pos=QPoint(w // 10, mid))
    check("a double click puts the blacks back to zero", ed.work["black"] == 0, str(ed.work["black"]))
    idle(ed)
    ed.histogram.choose("split")
    for band, key_ in enumerate(("red", "green", "blue")):
        y = int((band + 0.5) * graph.height() / 3)
        before = {k: getattr(ed.histogram.data, k).copy() for k in "rgb"}
        rest = {k: ed.work[k] for k in ("exposure", "black", "red", "green", "blue") if k != key_}
        QTest.mousePress(graph, Qt.MouseButton.LeftButton, pos=QPoint(w // 10, y))      # the left edge too
        QTest.mouseMove(graph, QPoint(w // 10 + w // 4, y))
        idle(ed)
        moved = [k for k in "rgb" if not (getattr(ed.histogram.data, k) == before[k]).all()]
        if key_ == "red":
            shot(win, "07_histogram_drag")
        QTest.mouseRelease(graph, Qt.MouseButton.LeftButton, pos=QPoint(w // 10 + w // 4, y))
        check(f"R G B: the {key_} band changes {key_} only", 0.4 < ed.work[key_] < 0.6 and moved == [key_[0]]
              and {k: ed.work[k] for k in rest} == rest and ed.tools.channels[key_].value() == ed.work[key_],
              f"{ed.work[key_]} {moved}")
        check("... as a history step of its own", ed.history.steps[ed.history.index]["label"]
              .startswith(key_.capitalize()), ed.history.steps[ed.history.index]["label"])
        QTest.mouseDClick(graph, Qt.MouseButton.LeftButton, pos=QPoint(w // 2, y))
        idle(ed)
        check("... a double click puts it back", ed.work[key_] == 0, str(ed.work[key_]))

    print("\n== saving, leaving, asking")
    key(win, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)
    sht = sidecar.path_for(last)
    data = json.loads(sht.read_text())
    edits, steps = ed.history.edits, ed.history.steps
    check("Ctrl+S writes <name>.sht next to the RAW; no * any more", data["format"] == "shoot-edit"
          and data["raw"]["name"] == last.name and not win.windowTitle().endswith("*") and not ed.is_dirty())
    ASKED.clear()
    key(win, Qt.Key.Key_Q, Qt.KeyboardModifier.ControlModifier)
    check("Ctrl+Q with everything saved: straight back to Shoot", ASKED == [] and win.pages.currentIndex() == 0
          and win.windowTitle() == "Shoot!" and win.menuBar().isVisible() and win.statusBar().isVisible())
    check("live view is on again, shortcuts too", CAMERA[-1] == ("live_view", True)
          and all(s.isEnabled() for s in win._shortcuts) and not win.handoff.paused, str(CAMERA))
    key(win, Qt.Key.Key_F)
    check("F focuses again", shoots == ["af"], str(shoots))
    check("Open recent has the file", recent.load(TMP / "cfg" / "recent.json")[0] == last)
    win._fill_recent()
    names = [x.text().split()[0] for x in win.recent_menu.actions() if "—" in x.text()]
    check("... named by its .sht, one line per photo; a photo without one keeps its RAW name",
          names[0] == last.with_suffix(".sht").name and last.name not in names
          and recent.shown(TMP / "none.CR3").name == "none.CR3", str(names))

    remembered = (TMP / "cfg" / "recent.json").read_text()
    win.recent_menu.actions()[-1].trigger()
    win._fill_recent()
    check("Clear list: Open recent is empty, the photos stay", [x.text() for x in win.recent_menu.actions()] == ["No files yet"]
          and recent.load(TMP / "cfg" / "recent.json") == [] and last.exists() and last.with_suffix(".sht").exists())
    (TMP / "cfg" / "recent.json").write_text(remembered)

    win.open_in_editor_view(last)
    ed = win.editor
    idle(ed)
    pump(lambda: ed.history is not None, timeout=30)
    check("reopened: the same edits and the same history", ed.history.edits == edits and ed.history.steps == steps
          and not ed.is_dirty())

    ed.tools.exposure.box.setValue(-0.2)
    ed.ask_unsaved = answer("unsaved")
    ASKED.clear()
    ANSWERS["unsaved"] = ["cancel"]
    key(win, Qt.Key.Key_Q, Qt.KeyboardModifier.ControlModifier)
    check("Quit editor with changes asks; Cancel stays", ASKED == ["unsaved"] and win.editing and ed.is_dirty())
    ANSWERS["unsaved"] = ["cancel"]
    win.close()
    pump(settle=0.1)
    check("the window's X asks too; Cancel keeps the window", ASKED == ["unsaved"] * 2 and win.isVisible())
    ANSWERS["unsaved"] = ["cancel"]
    win.open_in_editor_view(b)
    check("opening another file asks; Cancel keeps this one", ASKED == ["unsaved"] * 3 and ed.path == last)
    ed.reset_all()
    ed.ask_unsaved = answer("unsaved")
    ANSWERS["unsaved"] = ["discard"]
    ed.tools.exposure.box.setValue(0.11)
    saved_before = sht.read_text()
    win.open_in_editor_view(b)
    idle(ed)
    pump(lambda: ed.history is not None, timeout=30)
    check("Discard: the other file opens, the .sht is untouched", ed.path == b and sht.read_text() == saved_before)
    ed.tools.clarity.box.setValue(15)
    ANSWERS["unsaved"] = ["save"]
    win.leave_editor()
    check("Save on the way out writes the file and leaves", not win.editing
          and json.loads(sidecar.path_for(b).read_text())["edits"]["clarity"] == 15)

    print("\n== .sht files")
    ASKED.clear()
    win.open_in_editor_view(sidecar.path_for(b))
    ed = win.editor
    pump(lambda: ed.history is not None, timeout=30)
    check("opening a .sht loads the RAW of the same name", ed.path == b and ed.work["clarity"] == 15 and ASKED == [])
    away = TMP / "away"
    away.mkdir()
    alone = away / "b.sht"
    shutil.copy(sidecar.path_for(b), alone)
    ANSWERS["find_raw"] = [str(b)]
    win.open_in_editor_view(alone)
    pump(lambda: ed.history is not None and ed.sht_path == alone, timeout=30)
    idle(ed)
    check("RAW not there: it is asked for, and remembered in the .sht", ASKED == ["find_raw"]
          and json.loads(alone.read_text())["raw"].get("path") == str(b), str(ASKED))
    ASKED.clear()
    win.open_in_editor_view(alone)
    pump(lambda: ed.history is not None, timeout=30)
    check("... so it is not asked again", ASKED == [] and ed.path == b)

    other = json.loads(sidecar.path_for(b).read_text())
    other["raw"]["sha256"] = "0" * 64
    sidecar.path_for(b).write_text(json.dumps(other))
    ANSWERS["other_raw"] = [False]
    win.open_in_editor_view(b)
    pump(lambda: ed.centre.currentIndex() == 1, timeout=30)
    check("another RAW's edit file: the question; Cancel does not open it", ASKED == ["other_raw"]
          and ed.picture is None and "different RAW" in ed.error_label.text())
    ANSWERS["other_raw"] = [True]
    win.open_in_editor_view(b)
    pump(lambda: ed.history is not None, timeout=30)
    check("... Open anyway opens with those edits", ed.work["clarity"] == 15)

    sidecar.path_for(b).write_text("broken {")
    ASKED.clear()
    win.open_in_editor_view(b)
    pump(lambda: ed.history is not None, timeout=30)
    check("an unreadable .sht: a message, then the photo without edits", ASKED == ["warn"] and ed.work["clarity"] == 0)
    ed.tools.clarity.box.setValue(5)
    ed.save()
    check("... saving keeps the broken file as .damaged", (photos / "b.sht.damaged").read_text() == "broken {"
          and json.loads((photos / "b.sht").read_text())["edits"]["clarity"] == 5)

    junk = photos / "junk.CR3"
    junk.write_bytes(b"not a photo" * 100)
    win.open_in_editor_view(junk)
    pump(lambda: ed.centre.currentIndex() == 1, timeout=30)
    check("a file that cannot be opened: the reason and \"Back to Shoot\"", "junk.CR3" in ed.error_label.text()
          and ed.back_button.isVisible())
    shot(win, "07_cannot_open")
    ed.back_button.click()
    check("... which goes back", not win.editing)

    print("\n== boxes when the editor is opened again")
    win.open_in_editor_view(b)
    pump(lambda: ed.history is not None, timeout=30)
    idle(ed)
    for name in ("Crop", "Histogram", "History"):
        ed.sections[name].set_open(True)
    win.leave_editor()
    win.open_in_editor_view(b)
    pump(lambda: ed.history is not None, timeout=30)
    idle(ed)
    still = [n for n, s in ed.sections.items() if s.is_open and n not in ed.left_sections]
    check("every box on the right is closed, the left ones stay as they were",
          not still and ed.sections["History"].is_open, f"open on the right: {still}")
    win.leave_editor()

    print("\n== export from the window")
    win.open_in_editor_view(b)
    pump(lambda: ed.history is not None, timeout=30)
    idle(ed)
    ed.ask_overwrite = answer("overwrite", "cancel")
    ed.sections["Export"].set_open(True)
    ed.export_panel.quality.setValue(90)
    done = []
    ed.export_finished.connect(lambda: done.append(1))
    ASKED.clear()
    key(win, Qt.Key.Key_E, Qt.KeyboardModifier.ControlModifier)
    check("Ctrl+E exports in the background, the window stays alive", ed.busy_exporting()
          and not ed.export_panel.export_button.isEnabled())
    ticks = []
    pump(lambda: (ticks.append(time.monotonic()), bool(done))[1], timeout=60)
    gaps = max((y - x for x, y in zip(ticks, ticks[1:])), default=0)
    out = photos / "export" / "b.jpg"
    check(f"the file is in the \"export\" folder; longest pause of the window {gaps * 1000:.0f} ms", out.exists()
          and gaps < 0.5 and ed.export_panel.show_button.isVisible(), f"{out.exists()} {gaps}")
    check("exporting saves the edits too, and the choices become the defaults", not ed.is_dirty()
          and load(settings.path).jpeg_quality == 90
          and json.loads((photos / "b.sht").read_text())["last_export"]["files"] == [str(out)])
    ANSWERS["overwrite"] = ["cancel"]
    stamp = out.stat().st_mtime_ns
    ed.export_now()
    check("existing file: asked; Cancel writes nothing", ASKED[-1] == "overwrite" and not ed.busy_exporting()
          and out.stat().st_mtime_ns == stamp)
    ANSWERS["overwrite"] = ["keep"]
    done.clear()
    ed.export_now()
    pump(lambda: bool(done), timeout=60)
    check("Keep both: b_2.jpg", (photos / "export" / "b_2.jpg").exists())
    ANSWERS["overwrite"] = ["overwrite"]
    done.clear()
    ed.export_now()
    win.close()
    check("closing during an export waits for it", win.isVisible() and ed.busy_exporting())
    pump(lambda: not win.isVisible(), timeout=60)
    check("... then closes", not win.isVisible() and out.stat().st_mtime_ns != stamp)

    print("\n== the settings dialog")
    from app.ui.settings_dialog import SettingsDialog

    class NoCamera:
        connected = False

    stored = load(settings.path)
    stored.tuning = {"base_saturation": 0.9}
    dialog = SettingsDialog(stored.copy(), NoCamera(), None)
    dialog.show()
    pump(settle=0.3)
    dialog.grab().save(str(SHOTS / "08_settings.png"))
    result = dialog.result_settings()
    check("OK without touching anything changes nothing (tuning kept)", result.to_dict() == stored.to_dict()
          and result.tuning == stored.tuning, str({k: (v, stored.to_dict()[k]) for k, v in result.to_dict().items()
                                                   if v != stored.to_dict()[k]}))
    s = dialog.editor_sections
    s.length.setCurrentIndex(s.length.findData("cm"))
    check("choosing cm shows 2 cm for the 20 mm frame", abs(s.frame_width.value() - 2.0) < 1e-9)
    s.frame_width.setValue(3.0)
    s.ig.setChecked(True)
    result = dialog.result_settings()
    check("the new values come out in mm and ppi", result.length_unit == "cm" and result.frame_width_mm == 30.0
          and result.instagram_on)
    dialog.close()

    print("\n== started with a file")
    started = []
    win = make_window(load(settings.path))
    win._started = False
    win.start = lambda: started.append(1)
    win.open_in_editor_view(a)
    pump(lambda: win.editor.history is not None, timeout=30)
    check("straight into the editor, the camera is not started", win.editing and not started)
    win.leave_editor()
    check("leaving the editor starts the camera", started == [1])
    win.close()
    pump(settle=0.3)
    check("the original photo is unchanged", a.read_bytes() == original)
    print("screenshots in", SHOTS)


if __name__ == "__main__":
    main()
    finish()
