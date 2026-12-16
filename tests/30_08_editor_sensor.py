# 1.0
"""The light sensor in the editor, on a copy of a real RAW: the boxes on the photo, their readings from the RAW, dragging,
the double-click, that tone edits change nothing, and that the boxes are remembered.

    QT_QPA_PLATFORM=offscreen .venv/bin/python -I tests/30_08_editor_sensor.py [folder for screenshots]

SHOOT_TEST_PAINTING: path of a RAW to use (one of a canvas with a white margin makes the readings mean something)."""

import json
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from editor_common import check, finish, idle, pump, qt, raw_copy, temp_folder    # noqa: E402

import numpy as np                                                                        # noqa: E402
from PySide6.QtCore import QPoint, Qt                                                     # noqa: E402
from PySide6.QtTest import QTest                                                          # noqa: E402

from app import lightsensor as ls                                              # noqa: E402
from app.editor.ui.editor_view import EditorView                                          # noqa: E402
from app.settings import Settings                                                         # noqa: E402

PAINTING = Path(os.environ.get("SHOOT_TEST_PAINTING", ""))
TMP = temp_folder("30_08")
SHOTS = Path(sys.argv[1]) if len(sys.argv) > 1 else TMP / "screens"
SHOTS.mkdir(parents=True, exist_ok=True)
photo = Path(shutil.copy2(PAINTING, TMP / PAINTING.name)) if PAINTING.is_file() else raw_copy(TMP)

qt()
settings = Settings()
settings.path = TMP / "settings.json"
view = EditorView(settings)
view.resize(2000, 1200)
view.show()
view.open_file(photo)
pump(lambda: view.picture is not None and view.canvas.base is not None, timeout=60)
idle(view)
sensor = view.sensor.sensor
tools = view.tools


def read():
    idle(view, settle=0.3)
    return sensor.reading


def at(u, v):
    p = view.canvas.to_widget(u * view.canvas.image_w, v * view.canvas.image_h)
    return QPoint(round(p.x()), round(p.y()))


def drag(i, u, v):
    start, end = at(*sensor.positions[i]), at(u, v)
    QTest.mousePress(view.canvas, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(view.canvas, end)
    QTest.mouseRelease(view.canvas, Qt.MouseButton.LeftButton, pos=end)


check("off at first: nothing on the canvas, readings hidden", view.canvas.sensor is None
      and tools.sensor_readout.isHidden() and sensor.reading is None)
tools.sensor_section.set_open(True)
tools.sensor_button.click()
r = read()
check("on: five readings from the RAW", r is not None and len(r.stops) == 5 and not tools.sensor_readout.isHidden(),
      tools.sensor_readout.note.text())
check("they are written in the sidebar", tools.sensor_readout.values[0].text() != "1:  -",
      tools.sensor_readout.values[0].text())

# towards the corners, where a canvas has its white margin (fractions of the picture)
for i, (u, v) in enumerate(((0.04, 0.04), (0.96, 0.04), (0.04, 0.96), (0.96, 0.96))):
    drag(i, u, v)
r = read()
check("dragged to the corners", abs(sensor.positions[0][0] - 0.04) < 0.01 and abs(sensor.positions[3][1] - 0.96) < 0.01,
      sensor.positions)
corners = list(r.stops)
saved = json.loads((TMP / "editor_light_sensor.json").read_text())
check("the places are remembered", saved["boxes"] == sensor.positions, saved)

# the middle box: a double-click switches it off and on. A real one is a whole click first, then the double-click
QTest.mouseClick(view.canvas, Qt.MouseButton.LeftButton, pos=at(*sensor.positions[4]))
idle(view)
QTest.mouseDClick(view.canvas, Qt.MouseButton.LeftButton, pos=at(*sensor.positions[4]))
QTest.mouseRelease(view.canvas, Qt.MouseButton.LeftButton, pos=at(*sensor.positions[4]))
r = read()
check("double-click: box 5 off", not sensor.middle_on and r.off == [4]
      and tools.sensor_readout.values[4].text() == "5:  off", tools.sensor_readout.values[4].text())
QTest.mouseClick(view.canvas, Qt.MouseButton.LeftButton, pos=at(0.5, 0.2))
check("and remembered", json.loads((TMP / "editor_light_sensor.json").read_text())["middle"] is False)
readable = [i for i in range(4) if i not in r.too_dark and i not in r.too_bright]
check("the other boxes are compared only with each other", abs(sum(r.stops[i] for i in readable)) < 1e-6, r.stops)
print("      readings:", [tools.sensor_readout.values[i].text() for i in range(5)])
print("     ", tools.sensor_readout.spread.text(), "|", tools.sensor_readout.note.text().replace("\n", " / "))
view.grab().save(str(SHOTS / "editor_sensor.png"))

before = (list(r.stops), r.spread)
view.apply("exposure", None, lambda e: e.update(exposure=1.5, contrast=60, black=-20))
r = read()
check("exposure and tone edits change nothing", np.allclose(r.stops, before[0], atol=1e-6), (before[0], r.stops))
check("no history step for the sensor", len(view.history.to_json().get("steps", [])) <= 2)

view.apply("lens", "Lens vignetting off", lambda e: e["lens"].update(vignetting=False))
r = read()
check("without vignetting correction the readings change and the sidebar says why",
      not np.allclose(r.stops, before[0], atol=1e-3) and "vignetting" in tools.sensor_readout.note.text(),
      tools.sensor_readout.note.text())
view.apply("lens", "Lens vignetting on", lambda e: e["lens"].update(vignetting=True))
read()

view.apply("crop", "Crop", lambda e: e["crop"].update(rect=[0.3, 0.3, 0.7, 0.7]))
r = read()
check("a crop moves the boxes with the picture: read again", not np.allclose(r.stops, before[0], atol=1e-3), r.stops)
view.apply("crop", "Crop off", lambda e: e["crop"].update(rect=None))
read()

size = tools.sensor_size
check("box size: 5 is the usual size", size.isVisible() and size.slider.value() == 5 and sensor.side == ls.SIZE)
places = [list(p) for p in sensor.positions]
u0, v0, u1, v1 = sensor.box(1, 1.5)
size.slider.setValue(1)
idle(view, 0.6)
a0, b0, a1, b1 = sensor.box(1, 1.5)
check("... 1: a fifth as wide, read again", abs((a1 - a0) / (u1 - u0) - 0.2) < 1e-6 and sensor.reading is not None
      and tools.sensor_readout.values[0].text() != "1:  -", (a1 - a0) / (u1 - u0))
size.slider.setValue(10)
idle(view, 0.6)
view.grab().save(str(SHOTS / "editor_sensor_10.png"))
check("... 10: twice as wide, the places kept, all inside the picture",
      abs((sensor.box(1, 1.5)[2] - sensor.box(1, 1.5)[0]) / (u1 - u0) - 2.0) < 1e-6 and sensor.positions == places
      and all(min(sensor.box(i, 1.5)) >= -1e-9 and max(sensor.box(i, 1.5)) <= 1 + 1e-9 for i in range(5)),
      sensor.positions)
check("... and remembered", json.loads((TMP / "editor_light_sensor.json").read_text())["size"] == 10)
size.slider.setValue(5)
idle(view, 0.4)
tools.sensor_section.head.click()                        # close the box in the sidebar
check("closing the box switches the sensor off: no boxes on the photo", view.canvas.sensor is None
      and not view.sensor_on and not tools.sensor_section.is_open)
tools.sensor_section.head.click()
check("opened again it waits for Show boxes", view.canvas.sensor is None and tools.sensor_section.is_open
      and tools.sensor_readout.isHidden())
tools.sensor_button.click()
check("and they come back where they were", view.canvas.sensor is view.sensor and read() is not None)

view.start_mode("crop")
idle(view)
check("a tool hides the boxes' use", not tools.sensor_section.isEnabled())
view.finish_mode(False)
idle(view)

view.close_file()
check("closed: no readings", sensor.reading is None and tools.sensor_readout.note.text().startswith("No photo"),
      tools.sensor_readout.note.text())
view.open_file(photo)
pump(lambda: view.picture is not None and view.canvas.base is not None, timeout=60)
check("the next photo is read without pressing again", read() is not None)
tools.sensor_button.click()
check("off again", view.canvas.sensor is None and tools.sensor_readout.isHidden())
view.shutdown()
finish()
