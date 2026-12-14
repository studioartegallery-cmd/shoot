# 1.0
"""Shoot: calibrating the light sensor, without a camera. A made-up camera with a known tone curve "photographs" a white
canvas at the shutter speeds it is set to, and the calibration has to find that curve again.

  A. sensorcal: the curve fit, what it refuses, the shutter speeds chosen, the store
  B. the whole run through the main window with the fake camera: six shots, the shutter put back, nothing left in the
     folders, the curve saved and used, the controls waiting meanwhile; cancel; a failing shot

    QT_QPA_PLATFORM=offscreen .venv/bin/python -I tests/24_02_calibrate.py [folder for a picture of the window]
"""

import io
import json
import math
import os
import struct
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["HOME"] = tempfile.mkdtemp(prefix="shoot_24_02_home_")

import numpy as np                                                            # noqa: E402
from PIL import Image                                                         # noqa: E402
from PySide6.QtGui import QImage                                              # noqa: E402
from PySide6.QtWidgets import QApplication                                    # noqa: E402

from app import lightsensor as ls, sensorcal                                  # noqa: E402
from app.camera import CameraError                                            # noqa: E402
from app.settings import Settings                                             # noqa: E402
from app.shotinfo import CANON_UUID, PREVIEW_UUID                             # noqa: E402
from fake_client import FakeClient                                            # noqa: E402

RESULTS = []
TMP = Path(tempfile.mkdtemp(prefix="shoot_24_02_"))
LEVELS = np.array(ls.CURVE_LEVELS, float)
# another camera: a gentler curve than the built-in one
OTHER = [round(float(v), 4) for v in np.interp(LEVELS, [80, 192, 250], [-2.3, 0.0, 1.15])]
SHUTTERS = ["1/4", "0.3", "0.4", "0.5", "0.6", "0.8", "1", "1.3", "1.6", "2", "2.5", "3.2", "4"]


def check(name, ok, detail=""):
    ok = bool(ok)
    RESULTS.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"   [{detail}]" if detail and not ok else ""), flush=True)


def seconds(text):
    a, _, b = text.partition("/")
    return float(a) / float(b) if b else float(a)


def shoot(exposure_stops, curve, w=960, h=640, noise=0.0, seed=1):
    """What the camera shows of a white canvas, slightly uneven, at this many stops over the starting exposure."""
    light = ls.light_table(curve)
    base = light[222] * np.power(2.0, 0.3 * (0.5 - np.arange(w) / w) + exposure_stops)
    out = np.empty((h, w, 3), np.uint8)
    rng = np.random.default_rng(seed)
    for c, tint in enumerate((1.0, 0.9, 0.75)):                                   # a cream white
        v = np.interp(base * tint, light, np.arange(256))
        out[..., c] = np.clip(np.round(v[None, :] + noise * rng.standard_normal((h, w))), 0, 255)
    return out


def box(typ, payload):
    return struct.pack(">I4s", 8 + len(payload), typ) + payload


def cr3(picture, exposure):
    """A small file with the two things the calibration reads: the preview and the exposure time."""
    buf = io.BytesIO()
    Image.fromarray(picture).save(buf, "JPEG", quality=97, subsampling=0)
    jpeg = buf.getvalue()
    num, den = (round(exposure * 1000), 1000)
    ifd = struct.pack("<H", 1) + struct.pack("<HHII", 0x829A, 5, 1, 8 + 2 + 12 + 4) + struct.pack("<I", 0)
    tiff = b"II*\x00" + struct.pack("<I", 8) + ifd + struct.pack("<II", num, den)
    moov = box(b"moov", box(b"uuid", CANON_UUID + box(b"CMT2", tiff)))
    prvw = box(b"PRVW", b"\0" * 6 + struct.pack(">HHHI", picture.shape[1], picture.shape[0], 1, len(jpeg)) + jpeg)
    return box(b"ftyp", b"crx ") + moov + box(b"uuid", PREVIEW_UUID + b"\0" * 8 + prvw)


# ---------------------------------------------------------------- A
boxes = [(0.1, 0.1, 0.13, 0.145), (0.8, 0.1, 0.83, 0.145), (0.1, 0.8, 0.13, 0.845), (0.8, 0.8, 0.83, 0.845)]
steps = [1 / 3, 0, -2 / 3, -4 / 3, -5 / 3, -7 / 3]
levels = np.stack([sensorcal.parts(shoot(s, OTHER, noise=0.7, seed=i), boxes) for i, s in enumerate(steps)], axis=1)
check("parts: 36 of each box, three colours, six shots", levels.shape == (144, 6, 3), levels.shape)
stops, residual = sensorcal.fit(levels, steps)
# the step over the range the sensor reads in
span = lambda c, a, b: c[list(LEVELS).index(b)] - c[list(LEVELS).index(a)]
for a, b in ((128, 176), (176, 208), (208, 232)):
    check(f"the curve is found, {a} to {b}", abs(span(stops, a, b) / span(OTHER, a, b) - 1) < 0.05,
          (span(stops, a, b), span(OTHER, a, b)))


def refused(levels, steps):
    try:
        sensorcal.fit(levels, steps)
    except sensorcal.CalibrationError as e:
        return str(e)
    return ""


moved = levels.copy()
moved[:, 2] += 25
check("refused: a shot that does not fit the others", "moved" in refused(moved, steps), refused(moved, steps))
check("refused: burnt out everywhere", refused(np.full((144, 6, 3), 255.0), steps) != "")
dark = np.stack([sensorcal.parts(shoot(s - 2.2, OTHER), boxes) for s in steps], axis=1)
check("refused: never bright enough", "bright to mid grey" in refused(dark, steps), refused(dark, steps))

store = sensorcal.CurveStore(TMP / "curves.json")
check("store: nothing yet", store.get("Canon EOS R50", "Standard") is None)
check("store: saved and read back", store.put("Canon EOS R50", "Standard", stops, residual) == ""
      and store.get("Canon EOS R50", "Standard")["stops"] == stops and store.get("Canon EOS R50", "Portrait") is None)
(TMP / "curves.json").write_text('{"Canon EOS R50 | Standard": {"stops": [1, 2]}}')
check("store: a damaged entry is not used", store.get("Canon EOS R50", "Standard") is None)


class Cam:
    def __init__(self, shutter="1", choices=SHUTTERS):
        self.values = {"shutterspeed": shutter, "autoexposuremode": "Manual", "iso": "100", "picturestyle": "Standard"}
        self.choices = {"shutterspeed": choices}


check("white at 228: the steps go round the current shutter",
      sensorcal.shutter_choices(Cam(choices=SHUTTERS + ["1/5"]), 228) == ["1.3", "1", "0.6", "0.4", "0.3", "1/5"],
      sensorcal.shutter_choices(Cam(shutter="1", choices=SHUTTERS + ["1/5"]), 228))
check("a dim white: they start longer", seconds(sensorcal.shutter_choices(Cam(), 190)[1]) > 1.5,
      sensorcal.shutter_choices(Cam(), 190))
for top, word in ((255, "burnt"), (100, "dark")):
    try:
        sensorcal.shutter_choices(Cam(), top)
        said = ""
    except sensorcal.CalibrationError as e:
        said = str(e)
    check(f"white at {top} is refused", word in said, said)
try:
    sensorcal.shutter_choices(Cam(shutter="1/4"), 228)
    said = ""
except sensorcal.CalibrationError as e:
    said = str(e)
check("no shutter speed far enough: said", "beyond" in said, said)
cam = Cam()
cam.values["autoexposuremode"] = "AV"
check("not in M: said", "in M" in sensorcal.why_not(cam))

# ---------------------------------------------------------------- B
app = QApplication.instance() or QApplication([])
from app.ui import theme                                                      # noqa: E402
from app.ui.main_window import CONNECTED, MainWindow                          # noqa: E402

app.setStyleSheet(theme.STYLESHEET)


class Camera(FakeClient):
    """A fake R50 whose shots show the canvas as its curve makes it, at the shutter speed that is set."""

    def __init__(self, *a):
        super().__init__(*a)
        self.model = "Canon EOS R50"
        self.fail_shot = None
        self.set_log = []

    def set_setting(self, name, value, wait=True, timeout=30.0, retries=None):
        self.set_log.append((name, value))
        return super().set_setting(name, value, wait, timeout, retries)

    def capture(self, path, autofocus=True, wait=True, timeout=60.0):
        if self.fail_shot == len(self.shot_log):
            self.shot_log.append(None)
            cid = self._new("capture", path=str(path), autofocus=False)
            self._replies[cid] = ("err", "the camera could not shoot")
            return cid
        value = seconds(self.actual["shutterspeed"])
        nominal = round(math.log2(value) * 3) / 3
        self.shot_files = [(".CR3", cr3(shoot(nominal, OTHER), value))]
        return super().capture(path, autofocus, wait, timeout)


def qimage(a):
    return QImage(a.tobytes(), a.shape[1], a.shape[0], a.shape[1] * 3, QImage.Format.Format_RGB888).copy()


actual = {"autoexposuremode": "Manual", "shutterspeed": "1", "aperture": "6.3", "iso": "100", "picturestyle": "Standard"}
now = time.monotonic
camera = Camera(actual, {"shutterspeed": SHUTTERS + ["1/5"]}, now)
settings = Settings(destination=TMP / "photos", editor="none", path=TMP / "config" / "settings.json")
window = MainWindow(settings=settings, rescue_folder=TMP / "rescue")
window.client = window.control.client = window.sync.client = window.view.client = camera
window.resize(1920, 1040)
window.show()
window.state = CONNECTED
window._set_state(CONNECTED)
window.cam.load_full({k: {"value": v, "choices": camera.choices.get(k)} for k, v in actual.items()})
window.cam.choices.update(camera.choices)
app.processEvents()
window.live_view.set_frame(qimage(shoot(0.0, OTHER)))
panel = window.right_panel
check("the style is known and says the R50 is not calibrated", "Not calibrated for R50, Standard" in
      panel.curve_label.text(), panel.curve_label.text())
panel.sensor_button.click()
before = window.sensor.reading.stops


def run(limit=20.0, during=None):
    end = time.monotonic() + limit
    while window.calibrator is not None and time.monotonic() < end:
        window._tick_calibration()
        if during:
            during()
        app.processEvents()
        time.sleep(0.005)


window._ask_calibrate = lambda: True
panel.calibrate_button.click()
check("it starts: the button cancels, the controls wait", window.calibrator is not None
      and panel.calibrate_button.text() == "Cancel calibration" and not window.control.can_shoot()
      and not window.control.view()["selectors"]["shutter"]["enabled"] and "please wait" in window.control.why_not_shoot(),
      (panel.calibrate_button.text(), window.control.can_shoot()))
cal = window.calibrator
run()
if cal.error:
    print("      calibration said:", cal.error)
chosen = [v for n, v in camera.set_log if n == "shutterspeed"]
check("six shots, without focusing", len(camera.shot_log) == 6 and not any(s[2] for s in camera.shot_log),
      camera.shot_log)
check("the shutter speed is put back", camera.actual["shutterspeed"] == "1" and chosen[-1] == "1", chosen)
left = list((Path.home() / ".cache" / "shoot" / "calibration").glob("*")) + list((TMP / "photos").rglob("*.CR3"))
check("no shot is kept", not left, left)
entry = json.loads((TMP / "config" / "sensor_curves.json").read_text()).get("Canon EOS R50 | Standard", {})
check("the curve is saved for this camera and style", len(entry.get("stops", [])) == len(LEVELS), entry)
check("and used", "Calibrated: R50, Standard" in panel.curve_label.text()
      and list(window.sensor.curve) == entry.get("stops"), panel.curve_label.text())
check("close to the camera's real curve", abs(span(entry["stops"], 176, 232) / span(OTHER, 176, 232) - 1) < 0.06,
      (span(entry["stops"], 176, 232), span(OTHER, 176, 232)))
window.live_view.set_frame(qimage(shoot(0.0, OTHER)))
# 0.3 stop from edge to edge of the canvas, the boxes at a quarter and three quarters of the width
check("the reading is now the true difference", abs(window.sensor.reading.spread - 0.15) < 0.02,
      window.sensor.reading.spread)
check("controls free again", window.control.can_shoot() and panel.calibrate_button.text() == "Calibrate")
app.processEvents()
check("the sidebar still fits", panel.minimumSizeHint().height() <= panel.height(),
      (panel.minimumSizeHint().height(), panel.height()))
if len(sys.argv) > 1:
    window.grab().save(str(Path(sys.argv[1]) / "calibrate_window.png"))

saved = (TMP / "config" / "sensor_curves.json").read_text()
for what, prepare in (("cancel", lambda: None), ("a failing shot", lambda: setattr(camera, "fail_shot",
                                                                                   len(camera.shot_log) + 2))):
    window.live_view.set_frame(qimage(shoot(0.0, OTHER)))
    prepare()
    start = len(camera.shot_log)
    panel.calibrate_button.click()
    if what == "cancel":
        run(during=lambda: panel.calibrate_button.click() if window.calibrator and len(camera.shot_log) == start + 2
            and not window.calibrator.error else None)
    else:
        run()
    check(f"{what}: stops, shutter back, old curve kept, controls free", window.calibrator is None
          and len(camera.shot_log) - start < 6 and camera.actual["shutterspeed"] == "1" and window.control.can_shoot()
          and (TMP / "config" / "sensor_curves.json").read_text() == saved, (len(camera.shot_log) - start,
                                                                             camera.actual["shutterspeed"]))
    camera.fail_shot = None

window.cam.apply_set("picturestyle", "Portrait")
check("another picture style: not calibrated", "Not calibrated for R50, Portrait" in panel.curve_label.text()
      and tuple(window.sensor.curve) == ls.CURVE_STOPS, panel.curve_label.text())
window._curve_key = None
camera.model = "Canon EOS 5Rm2"
window.cam.apply_set("picturestyle", "Standard")
check("the R5 Mark II in Standard: built in", panel.curve_label.text() == "Built-in curve: R5 Mark II, Standard",
      panel.curve_label.text())
window.timer.stop()

print(f"\n{sum(RESULTS)} of {len(RESULTS)} passed")
sys.exit(0 if all(RESULTS) else 1)
