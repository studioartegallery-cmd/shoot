# 1.0
"""Shoot: the light sensor of the live view, without a camera.

  A. lightsensor: a canvas with a known difference in light reads as that many stops; even, too bright, too dark;
     smoothing; boxes kept inside the picture
  B. settings: the box positions are saved and read back; a wrong value gives the first places
  C. the live image widget and the sidebar (offscreen Qt): the button, five boxes, dragging with the values following,
     a press outside a box still reaching the focus gestures, the magnified picture
  D. the main window (not started, no camera): the button puts the boxes on the live image, a drag is remembered

    QT_QPA_PLATFORM=offscreen .venv/bin/python -I tests/24_01_light_sensor.py [folder for a picture of the window]
"""

import json
import math
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np                                                            # noqa: E402
from PySide6.QtCore import QEvent, QPointF, Qt                                # noqa: E402
from PySide6.QtGui import QImage, QMouseEvent                                 # noqa: E402
from PySide6.QtWidgets import QApplication                                    # noqa: E402

from app import lightsensor as ls                                             # noqa: E402
from app import settings as settings_module                                   # noqa: E402

RESULTS = []
TMP = Path(tempfile.mkdtemp(prefix="shoot_24_01_"))
W, H = 960, 640


def check(name, ok, detail=""):
    ok = bool(ok)
    RESULTS.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"   [{detail}]" if detail and not ok else ""), flush=True)


def encode(light):
    """Light (1.0 = the screen value 255) to the 8-bit values the camera would show."""
    return np.clip(np.round(np.interp(light, ls.LIGHT, np.arange(256))), 0, 255).astype(np.uint8)


def canvas(left_to_right=0.0, level=0.35):
    """A white canvas as an (H, W, 3) array: the left edge gets `left_to_right` stops more light than the right one."""
    stops = left_to_right * (0.5 - (np.arange(W) + 0.5) / W)
    row = encode(level * np.power(2.0, stops))
    return np.repeat(np.repeat(row[None, :, None], H, 0), 3, 2)


def patch_of(a):
    return lambda x, y, w, h: a[y:y + h, x:x + w]


# ---------------------------------------------------------------- A
half = math.log2(ls.LIGHT[232] / ls.LIGHT[220])
plain = math.log2(((232 / 255 + 0.055) / (220 / 255 + 0.055)) ** 2.4)
check("near white the camera's curve makes of 12 levels about twice what sRGB would", 1.6 < half / plain < 2.1,
      half / plain)
check("the curve rises all the way", bool(np.all(np.diff(ls.LIGHT) > 0)) and abs(ls.LIGHT[255] - 1.0) < 1e-6)
now = [0.0]
s = ls.LightSensor(clock=lambda: now[0])
r = s.feed(patch_of(canvas(0.0)), W, H)
check("even canvas: all five 0, good", r.spread < 0.01 and r.good and all(abs(x) < 0.01 for x in r.stops), r.spread)
now[0] += 100
r = s.feed(patch_of(canvas(1.0)), W, H)
# box centres at a quarter and three quarters of the width: half of the whole difference lies between them
check("1 stop across the canvas reads 0.5 between the boxes", abs(r.spread - 0.5) < 0.03, f"{r.spread:.3f}")
check("left brighter, right darker, middle 0",
      r.stops[0] > 0.2 and r.stops[1] < -0.2 and abs(r.stops[4]) < 0.03 and not r.good, r.stops)
check("brightest and darkest named", r.brightest in (0, 2) and r.darkest in (1, 3), (r.brightest, r.darkest))
now[0] += 100
r = s.feed(patch_of(canvas(level=1.5)), W, H)
check("burnt out canvas is too bright, never even", r.too_bright == [0, 1, 2, 3, 4] and not r.good, r.too_bright)
now[0] += 100
r = s.feed(patch_of(canvas(level=0.005)), W, H)
check("nearly black canvas is too dark, never even", r.too_dark == [0, 1, 2, 3, 4] and not r.good, r.too_dark)
one = canvas()
one[:320, :480] = 255                       # the top left quarter burnt out
s.reset()
r = s.feed(patch_of(one), W, H)
check("a burnt out box says so and does not shift the others",
      ls.box_text(r, 0) == "too bright" and [ls.box_text(r, i) for i in (1, 2, 3)] == ["0.00"] * 3,
      [ls.box_text(r, i) for i in range(5)])
for grey, dark in ((127, True), (128, False)):
    s.reset()
    r = s.feed(patch_of(np.full((H, W, 3), grey, np.uint8)), W, H)
    check(f"white at {grey} of 255 is {'too dark' if dark else 'readable'}", bool(r.too_dark) == dark, r.too_dark)
s.reset()
s.feed(patch_of(canvas()), W, H)
now[0] += 1 / 30
r = s.feed(patch_of(canvas(1.0)), W, H)
check("one frame later the value has moved only a little", 0.02 < r.spread < 0.15, f"{r.spread:.3f}")
s.move(0, -1.0, 2.0, W / H)
u0, v0, u1, v1 = s.box(0, W / H)
check("a box cannot leave the picture", u0 >= -1e-9 and v1 <= 1 + 1e-9, (u0, v0, u1, v1))
x, y, w, h = s.pixels(0, W, H)
check("a box is a square of pixels inside the frame", w == h == 30 and x >= 0 and y + h <= H, (x, y, w, h))
check("hit finds the box, misses elsewhere", s.hit(0.75, 0.25, W / H) == 1 and s.hit(0.6, 0.6, W / H) is None)
check("signs of the stops text", (ls.stops_text(0.321), ls.stops_text(-0.2), ls.stops_text(-0.001))
      == ("+0.32", "−0.20", "0.00"))

# ---------------------------------------------------------------- B
path = TMP / "settings.json"
st = settings_module.Settings(path=path)
st.light_sensor_boxes = [[0.1, 0.2], [0.9, 0.2], [0.1, 0.8], [0.9, 0.8], [0.5, 0.4]]
check("saved", settings_module.save(st) == "")
check("read back", settings_module.load(path).light_sensor_boxes == st.light_sensor_boxes)
check("copied with the settings", st.copy().light_sensor_boxes == st.light_sensor_boxes)
data = json.loads(path.read_text())
data["light_sensor_boxes"] = [[2, 0]]
path.write_text(json.dumps(data))
bad = settings_module.load(path)
check("a wrong value gives the first places, with a note", bad.light_sensor_boxes == [] and bad.problems
      and ls.LightSensor(bad.light_sensor_boxes).positions[4] == [0.5, 0.5], bad.problems)

st.light_sensor_middle = False
settings_module.save(st, path)
check("the middle box off is remembered", settings_module.load(path).light_sensor_middle is False
      and st.copy().light_sensor_middle is False)

# ---------------------------------------------------------------- C
app = QApplication.instance() or QApplication([])
from app.ui.live_view import LiveImageWidget                                  # noqa: E402
from app.ui.right_sidebar import RightSidebar                                 # noqa: E402


def qimage(a):
    return QImage(a.tobytes(), a.shape[1], a.shape[0], a.shape[1] * 3, QImage.Format.Format_RGB888).copy()


def mouse(widget, kind, x, y):
    held = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseButtonRelease else Qt.MouseButton.LeftButton
    e = QMouseEvent(kind, QPointF(x, y), QPointF(x, y), Qt.MouseButton.LeftButton, held, Qt.KeyboardModifier.NoModifier)
    {QEvent.Type.MouseButtonPress: widget.mousePressEvent, QEvent.Type.MouseMove: widget.mouseMoveEvent,
     QEvent.Type.MouseButtonRelease: widget.mouseReleaseEvent}[kind](e)


class Gestures:
    def __init__(self):
        self.presses, self.preview_box = 0, None

    def press(self, *a):
        self.presses += 1

    def move(self, *a):
        pass

    release = move


view = LiveImageWidget()
view.resize(960, 640)
view.gestures = Gestures()
side = RightSidebar()
side.sensor_toggled.connect(lambda on: view.set_sensor(sensor if on else None))
view.sensor_read.connect(side.show_sensor)
moved = []
view.sensor_moved.connect(lambda: moved.append(True))
sensor = ls.LightSensor()
check("the button is enabled without a last shot, the panel hidden",
      side.sensor_button.isEnabled() and side.sensor_panel.isHidden())
view.set_frame(qimage(canvas(1.0)))
side.sensor_button.click()
check("on: panel shown, readings of the frame already there",
      not side.sensor_panel.isHidden() and side.sensor_values[0].text().startswith("1:  +"),
      side.sensor_values[0].text())
check("spread written", side.sensor_spread.text().startswith("Brightest to darkest: 0.5"), side.sensor_spread.text())
before = side.sensor_values[0].text()
mouse(view, QEvent.Type.MouseButtonPress, 240, 160)
mouse(view, QEvent.Type.MouseMove, 480, 100)
during = side.sensor_values[0].text()
mouse(view, QEvent.Type.MouseMove, 700, 60)
mouse(view, QEvent.Type.MouseButtonRelease, 700, 60)
check("the value follows the box while it is dragged",
      len({before, during, side.sensor_values[0].text()}) == 3, (before, during, side.sensor_values[0].text()))
check("the box is where it was dropped", abs(sensor.positions[0][0] - 700 / 960) < 0.01
      and abs(sensor.positions[0][1] - 60 / 640) < 0.01, sensor.positions[0])
check("a drag is reported once, and never reaches the focus gestures", moved == [True] and view.gestures.presses == 0)
mouse(view, QEvent.Type.MouseButtonPress, 400, 500)
mouse(view, QEvent.Type.MouseButtonRelease, 400, 500)
check("a press outside the boxes reaches the focus gestures", view.gestures.presses == 1)
view.set_frame(qimage(np.zeros((904, 1360, 3), np.uint8)))
check("magnified picture: no reading, told to zoom out",
      side.sensor_values[0].text() == "1:  -" and "Zoom out" in side.sensor_note.text(), side.sensor_note.text())
view.set_frame(qimage(canvas()))
check("back at Fit: even, in green", "Even" in side.sensor_note.text()
      and "64c878" in side.sensor_spread.styleSheet(), side.sensor_note.text())
odd = canvas()
odd[270:370, 430:530] = (200, 100, 30)      # something orange under the middle box
view.set_frame(qimage(odd))
sensor.reset()
view.set_frame(qimage(odd))
check("orange under the middle box: not even", "Even" not in side.sensor_note.text(), side.sensor_note.text())
reports = len(moved)


def double_click(x, y):
    mouse(view, QEvent.Type.MouseButtonPress, x, y)
    mouse(view, QEvent.Type.MouseButtonRelease, x, y)
    e = QMouseEvent(QEvent.Type.MouseButtonDblClick, QPointF(x, y), QPointF(x, y), Qt.MouseButton.LeftButton,
                    Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    view.mouseDoubleClickEvent(e)
    mouse(view, QEvent.Type.MouseButtonRelease, x, y)


double_click(480, 320)
check("double-click: box 5 off, the other four even",
      not sensor.middle_on and side.sensor_values[4].text() == "5:  off" and "Even" in side.sensor_note.text()
      and len(moved) > reports, (side.sensor_values[4].text(), side.sensor_note.text()))
double_click(480, 320)
check("double-click again: box 5 back", sensor.middle_on and side.sensor_values[4].text() != "5:  off"
      and "Even" not in side.sensor_note.text(), side.sensor_values[4].text())
presses = view.gestures.presses
double_click(*view.to_widget(*sensor.positions[1]))
check("double-click on another box changes nothing", sensor.middle_on and view.gestures.presses == presses)
view.set_frame(qimage(canvas()))
sensor.reset()
view.set_frame(qimage(canvas()))
side.set_live_active(False)
check("live view stopped: said, and not green", "not running" in side.sensor_note.text()
      and "64c878" not in side.sensor_spread.styleSheet())
side.set_live_active(True)
side.sensor_button.click()
mouse(view, QEvent.Type.MouseButtonPress, 700, 60)
check("off: panel hidden, the boxes cannot be grabbed", side.sensor_panel.isHidden() and view.gestures.presses == 2)

# ---------------------------------------------------------------- D
from app.ui import theme                                                      # noqa: E402
from app.ui.main_window import MainWindow                                     # noqa: E402

app.setStyleSheet(theme.STYLESHEET)
path = TMP / "window" / "settings.json"
st = settings_module.Settings(destination=TMP / "photos", editor="none", path=path)
window = MainWindow(settings=st, rescue_folder=TMP / "rescue")
window.resize(1920, 1040)
window.show()
app.processEvents()
window.live_view.set_frame(qimage(canvas(0.6)))
window.right_panel.sensor_button.click()
app.processEvents()
check("window: the button puts the boxes on the live image",
      window.sensor.reading is not None and window.right_panel.sensor_values[0].text().startswith("1:  +"))
centre = window.live_view.to_widget(*window.sensor.positions[4])
mouse(window.live_view, QEvent.Type.MouseButtonPress, *centre)
mouse(window.live_view, QEvent.Type.MouseMove, centre[0] + 60, centre[1])
mouse(window.live_view, QEvent.Type.MouseButtonRelease, centre[0] + 60, centre[1])
saved = json.loads(path.read_text()).get("light_sensor_boxes", [])
check("window: the dragged box is saved", len(saved) == 5 and saved[4][0] > 0.52, saved)
window.live_view.set_frame(qimage(canvas(level=0.05)))      # the longest note: the sidebar still has to fit
window.sensor.reset()
window.live_view.set_frame(qimage(canvas(level=0.05)))
window.right_panel.set_live_active(True)
app.processEvents()
panel = window.right_panel
check("window: too dark is said on the sidebar", "too dark" in panel.sensor_note.text(), panel.sensor_note.text())
check("window: the sidebar fits its height", panel.minimumSizeHint().height() <= panel.height(),
      (panel.minimumSizeHint().height(), panel.height()))
buttons = (panel.open_button, panel.edit_button, panel.sensor_button, panel.folder_button)
check("window: the four buttons fit the sidebar's width",
      all(b.width() >= b.sizeHint().width() for b in buttons), [(b.width(), b.sizeHint().width()) for b in buttons])
slider = panel.size_slider
check("window: box size 5, in view under the readings", slider.isVisible() and slider.slider.value() == 5)
places = [list(p) for p in window.sensor.positions]
narrow = window.sensor.box(0, 1.5)
slider.slider.setValue(2)
app.processEvents()
small = window.sensor.box(0, 1.5)
check("window: 2 makes the boxes 2/5 as wide, read again at once, saved",
      abs((small[2] - small[0]) / (narrow[2] - narrow[0]) - 0.4) < 1e-6 and window.sensor.reading is not None
      and json.loads(path.read_text())["light_sensor_size"] == 2 and window.sensor.positions == places)
slider.slider.setValue(10)
app.processEvents()
check("window: at 10 the sidebar still fits", panel.minimumSizeHint().height() <= panel.height(),
      (panel.minimumSizeHint().height(), panel.height()))
check("window: a size that cannot be used is left at 5",
      settings_module.load(path).light_sensor_size == 10
      and not (path.write_text(json.dumps({"light_sensor_size": 11})) and False)
      and settings_module.load(path).light_sensor_size == 5)
if len(sys.argv) > 1:
    window.grab().save(str(Path(sys.argv[1]) / "light_sensor_window.png"))
window.timer.stop()

print(f"\n{sum(RESULTS)} of {len(RESULTS)} passed")
sys.exit(0 if all(RESULTS) else 1)
