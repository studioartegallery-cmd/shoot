# 1.7
"""Shoot Phase 4, Step 3: checks of the control logic with a fake client (no camera).

Covers: set and read-back, the newest choice wins, a refused value, a different answer, a cached read-back that the
re-read corrects, the enable rules by mode, Kelvin rounding, no loops between selectors and state, the focus press
limit, one press one photo, the AF / MF logic, a failing autofocus, live view off, and RESET.

    QT_QPA_PLATFORM=offscreen .venv/bin/python tests/14_01_control_fake.py
"""

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from fake_client import FakeClient, full_read, standard_settings             # noqa: E402

from app.camstate import CameraState, StateSync                               # noqa: E402
from app.capture import ShotSaver                                            # noqa: E402
from app.settings import Settings                                            # noqa: E402
from app.control import FOCUS_GAP, ControlLogic                              # noqa: E402

RESULTS = []


def check(name, ok, detail=""):
    ok = bool(ok)
    RESULTS.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"   [{detail}]" if detail and not ok else ""))


class Rig:
    def __init__(self):
        self.t = [100.0]
        actual, choices = standard_settings()
        self.client = FakeClient(actual, choices, lambda: self.t[0])
        self.cam = CameraState()
        self.sync = StateSync(self.client, self.cam, clock=lambda: self.t[0])
        self.tmp = tempfile.mkdtemp(prefix="shoot_14_01_")
        self.client.session["download_folder"] = self.tmp
        self.saver = ShotSaver(Settings(destination=self.tmp, editor="none"), rescue_folder=Path(self.tmp) / "rescue")
        self.control = ControlLogic(self.client, self.cam, self.sync, clock=lambda: self.t[0], saver=self.saver)
        self.messages = []
        self.files = []
        self.control.on_message = lambda text, kind: self.messages.append((text, kind))
        self.control.on_file = self.files.append
        self.sync.on_connected(full_read(actual, choices))

    def advance(self, seconds, step=0.01):
        end = self.t[0] + seconds
        while self.t[0] < end - 1e-9:
            self.t[0] += step
            self.sync.tick()
            self.control.tick()

    def warnings(self):
        return [t for t, k in self.messages if k == "warning"]

    def sel(self, key):
        return self.control.view()["selectors"][key]


def main():
    # ---- set and read back, then the re-read
    r = Rig()
    r.control.request("shutter", "1/8")
    r.advance(0.05)
    check("set: command sent, read-back in the state", r.client.commands("set_setting")[0][1]["value"] == "1/8"
          and r.cam.values["shutterspeed"] == "1/8" and not r.warnings())
    r.advance(0.5)
    rereads = [a for _, a in r.client.commands("get_settings") if a["names"] == ["shutterspeed"]]
    check("set: followed by one re-read of that setting", len(rereads) == 1, str(rereads))

    # ---- the newest choice wins, never two sets at once
    r = Rig()
    r.client.hold = True
    r.control.request("shutter", "1/8")
    r.control.request("shutter", "1/15")
    r.control.request("shutter", "1/30")
    check("newest wins: one set in flight, the rest waits", len(r.client.commands("set_setting")) == 1)
    check("newest wins: the selector shows the newest choice meanwhile", r.sel("shutter")["value"] == "1/30")
    r.client.release()
    r.advance(0.05)
    r.client.release()
    r.advance(0.05)
    sets = [a["value"] for _, a in r.client.commands("set_setting")]
    check("newest wins: then exactly the newest goes out", sets == ["1/8", "1/30"] and r.cam.values["shutterspeed"] == "1/30",
          str(sets))

    # ---- refused value, different answer, cached read-back
    r = Rig()
    r.client.refuse.add(("aperture", "8"))
    r.control.request("aperture", "8")
    r.advance(0.05)
    check("refused: message, selector back at the camera's value",
          any("refused" in t for t in r.warnings()) and r.sel("aperture")["value"] == "5.6", str(r.messages))
    r = Rig()
    r.client.coerce["iso"] = "Auto"
    r.control.request("iso", "400")
    r.advance(0.6)
    check("different answer: message names both, state has the camera's value",
          any("answered" in t for t in r.warnings()) and r.cam.values["iso"] == "Auto", str(r.messages))
    r = Rig()
    r.client.stale.add("aperture")
    r.control.request("aperture", "8")
    r.advance(0.05)
    early = r.sel("aperture")["value"]
    r.advance(0.6)
    check("late read-back: no false alarm, the selector keeps the choice, ends at it",
          not r.warnings() and early == "8" and r.sel("aperture")["value"] == "8" and r.cam.values["aperture"] == "8",
          f"{r.messages} early={early}")
    r = Rig()
    r.client.ignore.add("shutterspeed")
    r.control.request("shutter", "1/8")
    r.advance(0.05)
    check("cached read-back shows the requested value first", r.cam.values["shutterspeed"] == "1/8")
    r.advance(0.5)
    check("cached read-back: the re-read corrects it and says so",
          r.cam.values["shutterspeed"] == "1/4" and any("did not keep" in t for t in r.warnings()), str(r.messages))

    # ---- enable rules by mode, mode change re-reads the exposure settings
    r = Rig()
    expect = {"Manual": (True, True), "AV": (False, True), "TV": (True, False), "P": (False, False), "Fv": (True, True)}
    ok = True
    for raw, (shutter_on, aperture_on) in expect.items():
        r.cam.apply_set("autoexposuremode", raw)
        v = r.control.view()["selectors"]
        ok &= v["shutter"]["enabled"] == shutter_on and v["aperture"]["enabled"] == aperture_on
        ok &= v["iso"]["enabled"] and v["expcomp"]["enabled"] and v["mode"]["enabled"]
    check("enable rules: shutter / aperture by mode, the rest always", ok)
    r = Rig()
    r.control.request("mode", "AV")
    r.advance(0.6)
    names = [a["names"] for _, a in r.client.commands("get_settings")]
    check("mode change: re-read of the exposure settings with choices",
          any("shutterspeed" in n and "aperture" in n and "iso" in n for n in names), str(names))

    r = Rig()
    r.cam.apply_set("iso", "400")
    locked = not r.sel("expcomp")["enabled"]
    r.cam.apply_set("autoexposuremode", "AV")
    free_in_av = r.sel("expcomp")["enabled"]
    r.cam.apply_set("autoexposuremode", "Manual")
    r.cam.apply_set("iso", "Auto")
    check("exposure compensation: off in M with a fixed ISO, on with ISO Auto and in other modes",
          locked and free_in_av and r.sel("expcomp")["enabled"])
    check("AF operation offers One Shot, AI Servo and AI Focus",
          [v for _, v in r.sel("afop")["items"]] == ["One Shot", "AI Servo", "AI Focus"])

    # ---- Kelvin
    r = Rig()
    check("kelvin: hidden and disabled unless white balance is Color Temperature",
          not r.sel("kelvin")["visible"] and not r.sel("kelvin")["enabled"])
    r.control.request("wb", "Color Temperature")
    r.advance(0.05)
    check("kelvin: appears with Color Temperature", r.sel("kelvin")["visible"] and r.sel("kelvin")["enabled"])
    got = [r.control.nearest_kelvin(x) for x in ("3250", "3200 K", "99999", "10", "6500")]
    check("kelvin: typed value rounded to the camera's steps, inside the range", got == ["3200", "3200", "10000", "2500", "6500"],
          str(got))
    n = len(r.client.commands("set_setting"))
    r.control.request("kelvin", "abc")
    check("kelvin: text without a number sends nothing", len(r.client.commands("set_setting")) == n and r.warnings())

    # ---- focus press limit (a key held down for 1 s, then let go)
    r = Rig()
    pressed_until = r.t[0] + 1.0
    last_press = None
    while r.t[0] < pressed_until:
        r.control.focus("far", 1)
        last_press = r.t[0]
        r.advance(0.01)
    r.advance(1.0)
    times = [t for t, _ in r.client.commands("manual_focus")]
    gaps = [b - a for a, b in zip(times, times[1:])]
    check("focus limit: about 3 a second while held", 3 <= len(times) <= 5, f"{len(times)} steps")
    check("focus limit: never closer than the gap", all(g >= FOCUS_GAP - 0.011 for g in gaps), str(gaps))
    check("focus limit: stops within 0.4 s of letting go", times[-1] - last_press <= 0.4, f"{times[-1] - last_press:.2f} s")
    check("focus limit: extra presses were dropped, not queued", r.control.dropped_focus > 50, str(r.control.dropped_focus))

    # ---- one press one photo
    r = Rig()
    r.client.hold = True
    r.control.shoot()
    r.control.shoot()
    r.control.toggle_af_mf()
    ok_blocked = not r.control.request("iso", "400") and not r.control.af() and not r.control.focus("far", 1)
    check("one press, one photo: the second press is ignored", len(r.client.commands("capture")) == 1)
    check("capture running: AF, focus steps and selectors wait", ok_blocked)
    r.client.release()
    r.advance(0.05)
    check("capture done: saved once, controls free again", len(r.files) == 1 and r.control.can_shoot(), str(r.messages))
    r.control.shoot()
    check("a new press after the capture works", len(r.client.commands("capture")) == 2)

    # ---- AF / MF logic
    r = Rig()
    r.control.shoot()
    r.advance(0.05)
    r.control.toggle_af_mf()
    r.control.shoot()
    r.advance(0.05)
    modes = [a["autofocus"] for _, a in r.client.commands("capture")]
    check("SHOOT: AF state focuses, MF state does not", modes == [True, False], str(modes))
    r = Rig()
    r.cam.apply_set("focusmode", "Manual")
    v = r.control.view()
    check("lens switch on MF: AF button off, AF operation shows the lens switch text, focus steps work",
          not v["af"] and not v["selectors"]["afop"]["enabled"] and v["selectors"]["afop"]["text"] == "Lens switch on MF"
          and v["focus"])
    r.control.shoot()
    check("lens switch on MF: SHOOT shoots without focusing, says so",
          r.client.commands("capture")[0][1]["autofocus"] is False and any("Lens switch on MF" in t for t, _ in r.messages))
    r = Rig()
    r.client.af_fails = True
    r.control.shoot()
    r.advance(0.05)
    check("AF fails: no photo, message with the way out, no second try",
          not r.files and any("No photo taken" in t and "Press M" in t for t in r.warnings()) and len(r.client.commands("capture")) == 1
          and r.control.can_shoot(), str(r.messages))

    # ---- live view off
    r = Rig()
    r.control.toggle_live_view()
    r.advance(0.05)
    v = r.control.view()
    check("live view off: SHOOT, AF, steps and selectors stay",
          v["shoot"] and v["af"] and v["focus"] and v["selectors"]["iso"]["enabled"] and not v["live_on"])
    r.control.shoot()
    r.advance(0.05)
    check("live view off: a SHOOT press takes the photo", len(r.client.commands("capture")) == 1 and len(r.files) == 1,
          str(r.messages))

    # ---- Camera HDMI
    r = Rig()
    r.control.camera_hdmi = True
    v = r.control.view()
    r.control.shoot()
    check("Camera HDMI, live view on: SHOOT off and says why, AF stays",
          not v["shoot"] and v["af"] and not r.client.commands("capture")
          and any("Camera HDMI" in t for t, _ in r.messages), str(r.messages))
    r.control.toggle_live_view()
    r.advance(0.05)
    check("Camera HDMI, live view off: SHOOT works", r.control.view()["shoot"] and r.control.shoot())

    # ---- reset
    r = Rig()
    r.control.toggle_af_mf()
    r.client.hold = True
    r.control.shoot()
    r.control.request("iso", "400")
    started = r.control.reset()
    again = r.control.reset()
    v = r.control.view()
    check("reset: started once, a second press is ignored", started and not again and r.client.begin_reset_calls == 1)
    check("reset: everything else disabled meanwhile, nothing left waiting",
          not v["shoot"] and not v["af"] and not v["focus"] and not v["live_view"] and v["resetting"]
          and not any(s["enabled"] for s in v["selectors"].values()) and r.control.busy is None)
    r.advance(0.1)
    check("reset: done message, AF / MF state kept, values stay until the full read",
          any("Reset done" in t for t, _ in r.messages) and r.cam.af_mf == "MF" and r.cam.stale)
    r.sync.on_connected(full_read(*[standard_settings()[0], standard_settings()[1]]))
    check("after the full read the controls are free again", r.control.can_shoot() and not r.cam.stale)

    # ---- no loops between the control box and the state (Qt, offscreen)
    from PySide6.QtWidgets import QApplication
    from app.ui.control_box import ControlBox
    app = QApplication.instance() or QApplication([])
    r = Rig()
    box = ControlBox()
    sent = []
    box.selector_chosen.connect(lambda k, v: sent.append((k, v)))
    other = []
    for sig in (box.shoot, box.autofocus, box.toggle_af_mf, box.toggle_live_view, box.reset):
        sig.connect(lambda *a: other.append(a))
    box.refresh(r.control.view())
    r.cam.apply_set("iso", "400")
    r.cam.apply_set("autoexposuremode", "AV")
    r.cam.apply_set("whitebalance", "Color Temperature")
    box.refresh(r.control.view())
    r.cam.apply_set("iso", "Auto")
    box.refresh(r.control.view())
    check("redrawing the selectors from the state sends nothing", not sent and not other, f"{sent} {other}")
    iso = box.selectors["iso"]
    iso.combo.activated.emit(2)
    check("a user choice emits exactly once, with the camera value", sent == [("iso", "200")], str(sent))
    sent.clear()
    k = box.selectors["kelvin"]
    k.combo.lineEdit().setText("3200")
    k.combo.lineEdit().returnPressed.emit()
    k.combo.activated.emit(k.combo.currentIndex())
    check("Kelvin: Enter gives one signal, not two", sent == [("kelvin", "3200")], str(sent))
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QComboBox, QPushButton
    takes_focus = [w for w in box.findChildren(QPushButton) if w.focusPolicy() != Qt.FocusPolicy.NoFocus]
    takes_focus += [w for w in box.findChildren(QComboBox)
                    if w.focusPolicy() != Qt.FocusPolicy.NoFocus and not w.isEditable()]
    check("no button or list takes keyboard focus (Space and the arrows stay with the window)", not takes_focus)

    print(f"\n{sum(RESULTS)} of {len(RESULTS)} passed")
    return 0 if all(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
