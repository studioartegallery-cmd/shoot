# 1.0
"""Calibrating the light sensor of the live view for a camera and its picture style. No Qt.

The live frame is the camera's own rendering, bent by its tone curve. To turn screen values back into light the curve
has to be known. It is measured from shots of a surface that does not change: with the boxes on something white, six
shots are taken at shutter speeds from 1/3 stop above to 7/3 stops below a starting one. The exposure of each shot is
exactly known from its shutter speed, so how the screen values follow it gives the curve. Each box is cut into small
parts, and every part and colour is compared only with itself, so the colour of the paper, the lens darkening the corners
and uneven light do not matter. The camera's JPEG preview inside each shot is read (the same rendering as live view); the
shots are not kept.

Tried on 14 December 2026 on five R5 Mark II shots: the curve from the shutter speeds came within 4 % of the one made with
the RAW data.

fit()         the curve from the parts' screen values and the shots' exposure steps
CurveStore    the measured curves, one per camera model and picture style, in sensor_curves.json beside the settings
Calibrator    takes the shots: set the shutter, shoot, read, and at the end put the shutter back. tick() drives it from
              the window's timer; nothing waits for the camera.
"""

import io
import json
import logging
import math
import time
from datetime import datetime
from pathlib import Path

import numpy as np

from app import lightsensor
from app.camera import SHORT_RETRIES, CameraError, CameraTimeout
from app.control import exposure_seconds
from app.shotinfo import read_shot

log = logging.getLogger("shoot.sensorcal")

OFFSETS = (1 / 3, 0.0, -2 / 3, -4 / 3, -5 / 3, -7 / 3)     # stops from the starting exposure, one shot each
TARGET_LEVEL = 228          # the screen value the brightest colour of the white should have at the starting exposure
PARTS = 6                   # a box is cut into PARTS x PARTS parts
KNOTS = np.array(lightsensor.CURVE_LEVELS, np.float64)
ANCHOR = 192                # the curve is 0 here
LOW, HIGH = 80, 248         # screen values used by the fit
SMOOTH = 30.0               # how much a change of slope costs
MAX_RESIDUAL = 0.06         # stops: more means something moved or the light changed
NEED_LOW, NEED_HIGH = 150, 225      # the shots must reach down to and up to these screen values
SETTLE = 0.5                # seconds between setting the shutter and shooting
SET_LIMIT = 30.0
SHOT_LIMIT = 45.0           # seconds on top of the exposure

# the curve measured with the RAW data, built in (lightsensor.CURVE_STOPS): (camera model, picture style)
BUILT_IN = ("Canon EOS 5Rm2", "Standard")
NAMES = {"Canon EOS 5Rm2": "R5 Mark II"}


class CalibrationError(Exception):
    pass


def camera_name(model):
    return NAMES.get(model, str(model).replace("Canon EOS ", ""))


# ---------------------------------------------------------------- the curve

def parts(rgb, boxes):
    """(n, 3): the median colour of every part of the boxes, each (u0, v0, u1, v1), of an (h, w, 3) picture."""
    h, w = rgb.shape[:2]
    out = []
    for u0, v0, u1, v1 in boxes:
        xs = np.linspace(u0 * w, u1 * w, PARTS + 1).round().astype(int).clip(0, w)
        ys = np.linspace(v0 * h, v1 * h, PARTS + 1).round().astype(int).clip(0, h)
        for j in range(PARTS):
            for i in range(PARTS):
                a = rgb[ys[j]:max(ys[j + 1], ys[j] + 1), xs[i]:max(xs[i + 1], xs[i] + 1)]
                out.append(np.median(a.reshape(-1, 3), axis=0))
    return np.array(out, np.float64)


def _basis(v):
    i = np.clip(np.searchsorted(KNOTS, v, side="right") - 1, 0, len(KNOTS) - 2)
    t = (v - KNOTS[i]) / (KNOTS[i + 1] - KNOTS[i])
    B = np.zeros((len(v), len(KNOTS)))
    B[np.arange(len(v)), i] = 1 - t
    B[np.arange(len(v)), i + 1] = t
    return B


def fit(levels, steps):
    """levels: (parts, shots, 3) screen values; steps: the exposure of each shot in stops. Returns (stops at
    lightsensor.CURVE_LEVELS, residual in stops). Raises CalibrationError with a sentence for the user."""
    levels, steps = np.asarray(levels, np.float64), np.asarray(steps, np.float64)
    rows, rhs, seen = [], [], []
    for c in range(3):
        lv = levels[:, :, c]
        ok = (lv >= LOW) & (lv <= HIGH)
        count = ok.sum(axis=1)
        use = count >= 2
        if not use.any():
            continue
        B = _basis(lv.ravel()).reshape(lv.shape[0], lv.shape[1], -1) * ok[..., None]
        x = np.broadcast_to(steps, lv.shape)
        Bm = B.sum(axis=1) / np.maximum(count, 1)[:, None]
        xm = (x * ok).sum(axis=1) / np.maximum(count, 1)
        rows.append(((B - Bm[:, None, :]) * ok[..., None])[use].reshape(-1, len(KNOTS)))
        rhs.append(((x - xm[:, None]) * ok)[use].ravel())
        seen.append(lv[use][ok[use]])
    if not rows or sum(len(s) for s in seen) < 100:
        raise CalibrationError("The boxes did not give enough to measure. Put them all on something white.")
    seen = np.concatenate(seen)
    if seen.min() > NEED_LOW or seen.max() < NEED_HIGH:
        raise CalibrationError("The shots did not go from bright to mid grey. Put the boxes on something white, with "
                               "no box too bright or too dark, and calibrate again.")
    A, b = np.vstack(rows), np.concatenate(rhs)
    D = np.zeros((len(KNOTS) - 2, len(KNOTS)))
    for i in range(len(KNOTS) - 2):
        left, right = KNOTS[i + 1] - KNOTS[i], KNOTS[i + 2] - KNOTS[i + 1]
        D[i, i:i + 3] = (1 / left, -1 / left - 1 / right, 1 / right)
    pin = np.zeros((1, len(KNOTS)))
    pin[0, list(KNOTS).index(ANCHOR)] = 1
    A2 = np.vstack([A, D * SMOOTH * math.sqrt(len(b) / 1000), pin * 100])
    b2 = np.concatenate([b, np.zeros(len(D) + 1)])
    g = np.linalg.lstsq(A2, b2, rcond=None)[0]
    res = (A @ g - b)[b != 0]
    residual = float(np.sqrt(np.mean(res ** 2)))
    if residual > MAX_RESIDUAL:
        raise CalibrationError("The shots do not agree: something moved or the light changed. Calibrate again.")
    if np.any(np.diff(g) <= 0):
        raise CalibrationError("The result makes no sense (brighter did not read brighter). Calibrate again.")
    return [round(float(v), 4) for v in g], residual


# ---------------------------------------------------------------- the measured curves

class CurveStore:
    def __init__(self, path):
        self.path = None if path is None else Path(path)

    def _read(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError, AttributeError):
            return {}

    def get(self, model, style):
        """{"stops", "date", ...} of this camera and picture style, or None."""
        entry = self._read().get(f"{model} | {style}")
        stops = entry.get("stops") if isinstance(entry, dict) else None
        if (not isinstance(stops, list) or len(stops) != len(KNOTS)
                or not all(isinstance(v, (int, float)) for v in stops) or np.any(np.diff(stops) <= 0)):
            return None
        return entry

    def put(self, model, style, stops, residual):
        """Returns "" or why it could not be written."""
        data = self._read()
        data[f"{model} | {style}"] = {"levels": [int(v) for v in KNOTS], "stops": stops,
                                      "residual": round(residual, 4), "date": f"{datetime.now():%Y-%m-%d}"}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        except (OSError, AttributeError) as e:
            log.warning("the calibration could not be saved: %s", e)
            return f"the calibration could not be saved: {e}"
        return ""


# ---------------------------------------------------------------- taking the shots

def why_not(cam):
    """Why the camera's settings do not allow a calibration, or ""."""
    if cam.values.get("autoexposuremode") != "Manual":
        return "Put the camera in M to calibrate."
    if cam.values.get("iso") in (None, "Auto"):
        return "Choose a fixed ISO (not Auto) to calibrate."
    if not cam.values.get("picturestyle"):
        return "The camera did not say which picture style it uses."
    if not math.isfinite(_seconds(cam.values.get("shutterspeed"))):
        return "Choose a shutter speed (not bulb) to calibrate."
    return ""


def _seconds(raw):
    if raw is None or raw.lower() in ("bulb", "auto"):
        return float("nan")
    return exposure_seconds(raw)


def shutter_choices(cam, top, curve=lightsensor.CURVE_STOPS):
    """The six shutter speeds as the camera names them. top: the screen value of the brightest colour of the white in the
    boxes now. curve: the curve in use, to guess how far that is from TARGET_LEVEL."""
    if top >= 250:
        raise CalibrationError("The white is burnt out: close the aperture or use a faster shutter first.")
    if top < lightsensor.DARK_LEVEL:
        raise CalibrationError("The white is too dark: open the aperture or use a slower shutter first.")
    at = lambda v: float(np.interp(v, lightsensor.CURVE_LEVELS, curve))
    start = math.log2(_seconds(cam.values.get("shutterspeed"))) + round((at(TARGET_LEVEL) - at(top)) * 3) / 3
    known = [(math.log2(_seconds(c)), c) for c in cam.choices.get("shutterspeed", []) if math.isfinite(_seconds(c))
             and _seconds(c) > 0]
    out = []
    for offset in OFFSETS:
        want = start + offset
        near = min(known, key=lambda k: abs(k[0] - want), default=None)
        if near is None or abs(near[0] - want) > 0.25 or near[1] in out:
            raise CalibrationError("The shutter speeds needed are beyond what the camera has. Change the aperture so "
                                   "that the shutter speed is between about 1/500 and 10 seconds.")
        out.append(near[1])
    return out


class Calibrator:
    """One calibration. start() it, call tick() until .done; then .result is (stops, residual) or .error says why not.
    on_progress(text) after every step."""

    def __init__(self, client, cam, boxes, shutters, folder, clock=time.monotonic):
        self.client, self.cam, self.boxes, self.folder = client, cam, list(boxes), Path(folder)
        self.shutters = list(shutters)
        self.clock = clock
        self.original = cam.values.get("shutterspeed")
        self.on_progress = None
        self.done, self.result, self.error = False, None, ""
        self.index = 0
        self.levels, self.steps = [], []
        self._state, self._cid, self._since, self._path = "set", None, 0.0, None

    def progress_text(self):
        return f"Calibrating: shot {min(self.index + 1, len(self.shutters))} of {len(self.shutters)}"

    def cancel(self, why="Calibration cancelled."):
        """Stop after the command in flight; the shutter is put back."""
        if not self.done and not self.error:
            self.error = why

    def abort(self, why, restore=False):
        """Stop at once (camera lost, reset, the window closes). restore: set the shutter back and wait for it."""
        if self.done:
            return
        self.error = self.error or why
        if restore and self.client.connected:
            try:
                self.client.set_setting("shutterspeed", self.original, wait=True, timeout=8.0)
            except CameraError as e:
                log.warning("the shutter speed %s could not be set back: %s", self.original, e)
        self._remove(None)
        self.done = True

    def tick(self):
        if self.done:
            return
        try:
            getattr(self, "_" + self._state)()
        except CameraTimeout:
            limit = SHOT_LIMIT + _seconds(self.shutters[min(self.index, len(self.shutters) - 1)]) \
                if self._state == "shot" else SET_LIMIT
            if self.clock() - self._since > limit:
                self._fail("No answer from the camera: try RESET.", restore=self._state != "restored")
        except CalibrationError as e:
            self._fail(str(e))
        except (CameraError, OSError, ValueError) as e:
            log.warning("calibration: %s", e)
            self._fail(f"Calibration failed: {e}")

    # ---- the states

    def _fail(self, why, restore=True):
        self.error = self.error or why
        if restore and self._state not in ("restore", "restored"):
            self._state, self._cid = "restore", None
        else:
            self._finish()

    def _send(self, cid, state):
        self._cid, self._state, self._since = cid, state, self.clock()

    def _set(self):
        if self.error:
            self._state = "restore"
            return
        if self.on_progress:
            self.on_progress(self.progress_text())
        self._send(self.client.set_setting("shutterspeed", self.shutters[self.index], wait=False,
                                           retries=SHORT_RETRIES), "was_set")

    def _was_set(self):
        result = self.client.wait(self._cid, 0)
        value = result.get("value") if isinstance(result, dict) else None
        self.cam.apply_set("shutterspeed", str(value) if value is not None else self.shutters[self.index])
        self._since, self._state = self.clock(), "settle"

    def _settle(self):
        if self.error:
            self._state = "restore"
        elif self.clock() - self._since >= SETTLE:
            self.folder.mkdir(parents=True, exist_ok=True)
            self._path = self.folder / f"calibration_{self.index + 1}.part"
            self._send(self.client.capture(self._path, autofocus=False, wait=False), "shot")

    def _shot(self):
        result = self.client.wait(self._cid, 0)
        files = []                          # the worker's temporary names end in .part: give each its real ending
        for f in (result or {}).get("files") or [{"path": str(self._path), "ext": ".CR3"}]:
            path = Path(f["path"])
            named = path.with_name(path.stem + (f.get("ext") or ".CR3").upper())
            path.replace(named)
            files.append(named)
        try:
            self._read(files)
        finally:
            self._remove(files)
        self.index += 1
        self._state = "set" if self.index < len(self.shutters) else "restore"

    def _read(self, files):
        from PIL import Image

        info = read_shot(files)
        if not info.jpeg:
            raise CalibrationError("A shot had no preview to read.")
        picture = np.asarray(Image.open(io.BytesIO(info.jpeg)).convert("RGB"))
        if info.exposure and info.exposure[1] and info.exposure[0] > 0:
            seconds = info.exposure[0] / info.exposure[1]
        else:
            seconds = _seconds(self.shutters[self.index])
        self.levels.append(parts(picture, self.boxes))
        self.steps.append(round(math.log2(seconds) * 6) / 6)        # 1.3 s is really 1/3 stop over 1 s

    def _remove(self, files):
        for f in files or ([self._path] if self._path else []):
            try:
                Path(f).unlink()
            except OSError:
                pass

    def _restore(self):
        self._send(self.client.set_setting("shutterspeed", self.original, wait=False, retries=SHORT_RETRIES),
                   "restored")

    def _restored(self):
        try:
            result = self.client.wait(self._cid, 0)
        except CameraTimeout:
            raise
        except CameraError as e:
            self.error = self.error or f"The shutter speed could not be set back to {self.original}: {e}"
        else:
            value = result.get("value") if isinstance(result, dict) else None
            self.cam.apply_set("shutterspeed", str(value) if value is not None else self.original)
        self._finish()

    def _finish(self):
        if not self.error:
            try:
                self.result = fit(np.stack(self.levels, axis=1), self.steps)
            except CalibrationError as e:
                self.error = str(e)
        self.done = True
