# 1.11
"""The behaviour of the control box (spec 6.3, 6.5, 7.1, 11.3; Phase 4). No Qt: can be used and tested from a terminal
with a fake client.

ControlLogic is driven by the window: the control box and the shortcuts call request(), shoot(), af(), focus(),
toggle_af_mf(), toggle_live_view() and reset(); the window's timer calls tick(); view() gives the control box
everything it draws. Nothing here waits for the camera: every command is sent with wait=False and its reply is looked
at on later ticks.

Changing a setting (spec 15.2)
  request(key, value) -> client.set_setting -> the read-back in the reply goes into the CameraState (apply_set) ->
  the sidebar and the selectors follow, because they redraw from the state. A set is always followed by a re-read
  0.3 s later (the shutter read-back is probably a cached value, findings 12.2); a mode change re-reads all exposure
  settings with their choice lists. A read-back that differs from the request is NOT trusted at once (the camera
  sometimes still reads back the old value for a moment, seen with the aperture on 8 December): the selector keeps
  showing the choice, and only if the re-read also differs does a message say so and the selector show the camera's
  real value. A re-read that differs after a matching read-back (a cached value) gets a message too. Never a second set for the same setting while one runs: the newest
  choice waits and goes out when the first is done. Redrawing a selector from the state never calls request().

Shooting (spec 7.1, findings 12.11)
  AF state: capture(autofocus=True) (the camera focuses first by itself). MF state, or the lens switch on MF: capture
  (autofocus=False). If the camera cannot find focus there is no photo and a message; never an automatic unfocused
  shot. While a capture or an AF runs, SHOOT, AF, the focus steps, the selectors and the live view button wait.
  Saving (Phase 5): the ShotSaver of app/capture.py gives the temporary path (begin) and, when the reply comes, the
  final names (finish). The status line says "Saved <full name>". If the worker could not save the file it says so and
  the saver keeps a warning until the next good save; the image stays in the camera and is tried again (camera.py 1.8).

Focus steps (spec 6.5, findings 12.6): at most one in flight, at most one waiting, FOCUS_GAP seconds between sends
(about 3 a second); further presses are dropped, never piled up.

Reset (spec 11.3): client.begin_reset() and reset_tick() (camera.py rev 1.7); the AF / MF state stays in the app.

Zoom and AF point (Phase 6): when the live image is at 1:1, an AF and a shot in the AF state go through Fit, because the
camera has one position for the AF point and the magnified area and AF at 1:1 can miss (findings 12.14). Before the AF or
the capture is sent, the ViewControl (app/viewctl.py) is told (focus_prepare: zoom off and the AF point are sent ahead of it);
when it is over: focus_done (back to 1:1), or shot_done after a shot (the camera dropped the magnification, 12.13). A
shot in the MF state at 1:1 goes straight ahead and is followed by shot_done. A reset tells the view (reset_started).
"""

import logging
import re
import time

from app.camera import SHORT_RETRIES, CameraError, CameraTimeout
from app.capture import SaveError
from app.camstate import (MF_TEXT, fmt_aperture, fmt_expcomp, fmt_focusmode, fmt_iso, fmt_kelvin, fmt_mode,
                          fmt_shutter)

log = logging.getLogger("shoot.control")


FOCUS_GAP = 0.33            # seconds between two focus steps sent to the camera (about 3 a second)
FOCUS_TIMEOUT = 20.0
SET_TIMEOUT = 40.0          # a set without a reply for this long is forgotten
VERIFY_SECONDS = 3.0        # how long after a set a changed re-read counts as "the camera did not keep it"
CAPTURE_EXTRA = 30.0        # seconds on top of the exposure before a capture without reply is given up
AF_TIMEOUT = 30.0
VIEW_TIMEOUT = 30.0

# selector key -> camera setting
SETTERS = {
    "mode": "autoexposuremode",
    "shutter": "shutterspeed",
    "aperture": "aperture",
    "iso": "iso",
    "expcomp": "exposurecompensation",
    "wb": "whitebalance",
    "kelvin": "colortemperature",
    "afop": "focusmode",
}
LABELS = {
    "mode": "Mode", "shutter": "Shutter", "aperture": "Aperture", "iso": "ISO", "expcomp": "Exp. comp.",
    "wb": "White balance", "kelvin": "Kelvin", "afop": "AF operation",
}
# shown name, camera value. C1 to C3, Bulb, Auto and the scene modes are left out on purpose.
MODE_VALUES = [("M", "Manual"), ("Av", "AV"), ("Tv", "TV"), ("P", "P"), ("Fv", "Fv")]
WB_OFFER = ["Auto", "AWB White", "Daylight", "Shadow", "Cloudy", "Tungsten", "Fluorescent", "Flash",
            "Color Temperature"]
AF_OFFER = ["One Shot", "AI Servo", "AI Focus"]      # AI Focus: the camera accepted it (Phase 4 Step 3, 8 Dec)
FORMATTERS = {"mode": fmt_mode, "shutter": fmt_shutter, "aperture": fmt_aperture, "iso": fmt_iso,
              "expcomp": fmt_expcomp, "kelvin": fmt_kelvin, "afop": fmt_focusmode}
FOCUS_SIZES = {"small": 1, "medium": 2, "large": 3}


def exposure_seconds(raw):
    """Seconds of a shutter speed text ('1/125', '0.3', '30'); 60 for bulb or anything unknown."""
    try:
        if "/" in raw:
            a, b = raw.split("/")
            return float(a) / float(b)
        return float(raw)
    except (ValueError, ZeroDivisionError, AttributeError):
        return 60.0


def is_number(raw):
    try:
        float(raw)
        return True
    except (TypeError, ValueError):
        return False


# ---------------------------------------------------------------- the logic

class ControlLogic:
    def __init__(self, client, cam, sync, clock=time.monotonic, saver=None, view=None):
        self.client = client
        self.viewctl = view            # app.viewctl.ViewControl (zoom, AF point, focus box), or None
        self.cam = cam
        self.sync = sync
        self.clock = clock
        self.saver = saver          # app.capture.ShotSaver (names, saves and hands off the files)
        self.on_message = None      # fn(text, kind)   kind: "info" or "warning"
        self.on_change = None       # fn()             what the control box shows may have changed
        self.on_file = None         # fn(path)         a photo was saved
        self.on_reset_failed = None  # fn(text)
        self.camera_hdmi = False    # the setting "Camera HDMI": no SHOOT while live view is on
        self.locked = ""            # why everything waits ("" = it does not): the light sensor is being calibrated
        self.busy = None            # {"kind": "capture" | "af", "cid", "sent", "limit", "path", "shot", "af", "extra"}
        self.last_file = None
        self.dropped_focus = 0      # focus presses dropped because one was already waiting (for the tests)
        self._sets = {}             # setting -> {"key", "cid", "value", "pending", "sent"}
        self._verify = {}           # setting -> (requested value, until)
        self._checking = {}         # setting -> (requested value, until): read-back differed, the re-read decides
        self._focus = None          # {"cid", "sent"} the step in flight
        self._focus_pending = None  # (direction, size) the one step that waits
        self._last_focus = -1e9
        self._view_cmd = None       # {"cid", "target", "sent"} live view switch in flight
        cam.add_listener(self._on_cam)

    # ---- small helpers

    def _notice(self, text, kind="info"):
        (log.warning if kind == "warning" else log.info)("control: %s", text)
        if self.on_message:
            self.on_message(text, kind)

    def _changed(self):
        if self.on_change:
            self.on_change()

    def _shown(self, key, raw):
        if raw is None:
            return "-"
        fmt = FORMATTERS.get(key)
        return fmt(str(raw)) if fmt else str(raw)

    # ---- what is possible now

    @property
    def resetting(self):
        return self.client.resetting

    def usable(self):
        """Connected, the full read is in, no reset running."""
        c = self.client
        return bool(c.connected and self.cam.loaded and not self.cam.stale and not c.resetting)

    def idle(self):
        return self.usable() and self.busy is None and not self.locked

    def live_on(self):
        return bool(self.client.live_view_on)

    def capturing(self):
        return self.busy is not None and self.busy["kind"] == "capture"

    def _can_drive(self):
        return self.idle() and self._view_cmd is None

    def can_shoot(self):
        return self._can_drive() and not (self.camera_hdmi and self.live_on())

    def can_af(self):
        return self._can_drive() and not self.cam.lens_switch_on_mf

    def can_focus(self):
        return self.idle()

    def can_toggle_live(self):
        return self.idle() and self._view_cmd is None

    def can_toggle_af_mf(self):
        return self.usable() and not self.locked

    def why_not_shoot(self):
        """A short text for a SHOOT press that cannot run, or None when it is ignored without a word."""
        if self.client.resetting:
            return "Resetting, please wait"
        if not self.usable():
            return "The camera is not connected"
        if self.locked:
            return self.locked
        if self.busy is None and self.camera_hdmi and self.live_on():
            return "Camera HDMI is on: switch live view off to shoot"
        return None

    # ---- the selectors

    def _selector(self, key):
        cam = self.cam
        setting = SETTERS[key]
        raw = cam.values.get(setting)
        ss = self._sets.get(setting)
        if ss is not None:                      # a set is running: show the choice, not the old value
            raw = ss["pending"] if ss["pending"] is not None else ss["value"]
        elif setting in self._checking:         # the re-read after a set that read back differently is still to come
            raw = self._checking[setting][0]
        choices = cam.choices.get(setting)
        visible = cam.is_visible("kelvin") if key == "kelvin" else True
        enabled = self.idle() and visible and raw is not None
        if key == "mode":
            items = list(MODE_VALUES)
        elif choices is None:
            items = []
        elif key == "shutter":
            items = [(fmt_shutter(c), c) for c in choices if c.lower() != "bulb"]
        elif key == "aperture":
            items = [(fmt_aperture(c), c) for c in choices if is_number(c)]
        elif key == "iso":
            items = [(fmt_iso(c), c) for c in choices]
        elif key == "expcomp":
            items = [(fmt_expcomp(c), c) for c in choices]
        elif key == "wb":
            items = [(c, c) for c in choices if c in WB_OFFER]
        elif key == "kelvin":
            items = [(fmt_kelvin(c), c) for c in choices if c.isdigit()]
        else:   # afop
            items = [(c, c) for c in AF_OFFER if c in choices]
        if key in ("shutter", "aperture") and cam.locked_by_mode(setting):
            enabled = False
        if key == "aperture" and not is_number(raw):        # no lens: the camera says 'implicit auto'
            enabled = False
        if key == "afop" and cam.lens_switch_on_mf:
            enabled = False
        if key == "expcomp" and cam.values.get("autoexposuremode") == "Manual" and cam.values.get("iso") != "Auto":
            enabled = False         # in M the camera takes a compensation only with ISO Auto (refused after 5 s, 8 Dec)
        text = MF_TEXT if (key == "afop" and cam.lens_switch_on_mf) else self._shown(key, raw)
        return {"visible": visible, "enabled": enabled, "label": LABELS[key], "text": text, "value": raw,
                "items": items}

    def view(self):
        """Everything the control box draws, as plain data."""
        cam = self.cam
        return {
            "selectors": {key: self._selector(key) for key in SETTERS},
            "shoot": self.can_shoot(),
            "af": self.can_af(),
            "focus": self.can_focus(),
            "live_view": self.can_toggle_live(),
            "live_on": self.live_on(),
            "af_mf": cam.af_mf,
            "toggle_af_mf": self.can_toggle_af_mf(),
            "capturing": self.capturing(),
            "resetting": self.client.resetting,
            "mf_lens": cam.lens_switch_on_mf,
        }

    # ---- changing a setting

    def nearest_kelvin(self, value):
        """The camera's Kelvin step nearest to a typed number or a list text ('3200', '3200 K'); None if no number."""
        m = re.search(r"\d+", str(value))
        if not m:
            return None
        n = int(m.group())
        steps = [int(c) for c in (self.cam.choices.get("colortemperature") or []) if c.isdigit()]
        if not steps:
            return str(int(round(n / 100.0)) * 100)
        return str(min(steps, key=lambda c: abs(c - n)))

    def request(self, key, value):
        """The user chose `value` in selector `key`. Returns True if it was accepted (sent or waiting)."""
        if key not in SETTERS:
            return False
        sel = self._selector(key)
        if not sel["enabled"]:
            self._notice(f"{LABELS[key]} can't be changed now")
            self._changed()
            return False
        if key == "kelvin":
            value = self.nearest_kelvin(value)
            if value is None:
                self._notice("Kelvin: please type a number, for example 3200", "warning")
                self._changed()
                return False
        value = str(value)
        setting = SETTERS[key]
        ss = self._sets.get(setting)
        if ss is not None:
            ss["pending"] = value           # the newest choice wins; it goes out when the first set is done
            return True
        return self._send_set(key, setting, value)

    def _send_set(self, key, setting, value):
        try:
            cid = self.client.set_setting(setting, value, wait=False, retries=SHORT_RETRIES)   # rev 1.7: a refusal costs about 2 s, not 5 (leftover 13)
        except CameraError as e:
            self._notice(f"{LABELS[key]}: not sent: {e}", "warning")
            self._changed()
            return False
        self._sets[setting] = {"key": key, "cid": cid, "value": value, "pending": None, "sent": self.clock()}
        log.info("control: set %s = %r", setting, value)
        self._changed()
        return True

    def _collect_sets(self, now):
        for setting, ss in list(self._sets.items()):
            key = ss["key"]
            try:
                result = self.client.wait(ss["cid"], 0)
            except CameraTimeout:
                if now - ss["sent"] > SET_TIMEOUT:
                    del self._sets[setting]
                    self._notice(f"{LABELS[key]}: no answer from the camera", "warning")
                    self.sync.reread_setting(setting, 0.0)
                    self._changed()
                continue
            except CameraError as e:
                del self._sets[setting]
                reason = "busy, or not changeable now" if ("-110" in str(e) or "I/O in progress" in str(e)) else str(e)
                self._notice(f"{LABELS[key]}: the camera refused {self._shown(key, ss['value'])} ({reason})", "warning")
                self.sync.reread_setting(setting, 0.0)
                self._send_waiting(ss)
                self._changed()
                continue
            del self._sets[setting]
            readback = str(result.get("value")) if isinstance(result, dict) and result.get("value") is not None else None
            requested = ss["value"]
            if readback is not None and readback == requested:
                self.cam.apply_set(setting, readback)
                self._verify[setting] = (requested, now + VERIFY_SECONDS)     # a cached copy? the re-read says
                self.sync.reread_setting(setting)
            else:
                # a different read-back may only be late: the re-read after the pause decides, and the selector
                # keeps showing the choice until then
                self._checking[setting] = (requested, now + SET_TIMEOUT)
                self.sync.reread_setting(setting, callback=lambda result, k=key, s=setting, req=requested:
                                         self._after_check(k, s, req, result))
            if key == "mode":
                self.sync.reread_mode()
            elif key == "wb":
                self.sync.reread_setting("colortemperature")
            self._send_waiting(ss)
            self._changed()

    def _after_check(self, key, setting, requested, result):
        """The re-read after a set whose read-back differed from the request."""
        self._checking.pop(setting, None)
        if result is not None:
            actual = result.get(setting, {}).get("value")
            if actual is not None and str(actual) != requested:
                self._notice(f"{LABELS[key]}: the camera answered {self._shown(key, actual)}, "
                             f"not {self._shown(key, requested)}", "warning")
        self._changed()

    def _send_waiting(self, ss):
        """The choice that came while the set was running goes out now (if it can still be changed)."""
        value = ss["pending"]
        if value is None:
            return
        key = ss["key"]
        if self._selector(key)["enabled"]:
            self._send_set(key, SETTERS[key], value)

    def _on_cam(self, names, source):
        now = self.clock()
        for setting in list(self._verify):
            requested, until = self._verify[setting]
            if now > until:
                del self._verify[setting]
            elif setting in names and source == "reread":
                del self._verify[setting]
                actual = self.cam.values.get(setting)
                if actual != requested:
                    key = next(k for k, v in SETTERS.items() if v == setting)
                    self._notice(f"{LABELS[key]}: the camera did not keep {self._shown(key, requested)}, "
                                 f"it reads {self._shown(key, actual)}", "warning")
        self._changed()

    # ---- AF / MF state

    def toggle_af_mf(self):
        if not self.can_toggle_af_mf():
            return False
        self.cam.set_af_mf("MF" if self.cam.af_mf == "AF" else "AF")
        self._changed()
        return True

    # ---- shooting and autofocus

    def shoot(self):
        """SHOOT or Ctrl + Space. One press, one photo: ignored while a capture or an AF runs."""
        if not self.can_shoot():
            why = self.why_not_shoot()
            if why:
                self._notice(why)
            else:
                log.info("control: SHOOT ignored (busy)")
            return False
        lens_mf = self.cam.lens_switch_on_mf
        autofocus = self.cam.af_mf == "AF" and not lens_mf
        prepared = False
        try:
            shot = self.saver.begin()
            if self.viewctl is not None and autofocus:
                prepared = self.viewctl.focus_prepare()        # at 1:1: Fit and the AF point first, sent ahead of the shot
            cid = self.client.capture(shot.temp, autofocus=autofocus, wait=False)
        except (CameraError, OSError) as e:
            if prepared:
                self.viewctl.focus_done()
            self._notice(f"SHOOT not sent: {e}", "warning")
            return False
        limit = CAPTURE_EXTRA + exposure_seconds(self.cam.values.get("shutterspeed"))
        self.busy = {"kind": "capture", "cid": cid, "sent": self.clock(), "limit": limit, "path": str(shot.temp),
                     "shot": shot, "af": autofocus, "prepared": prepared,
                     "extra": "lens switch on MF, shot without focusing" if lens_mf else ""}
        if lens_mf and self.cam.af_mf == "AF":
            self._notice("Lens switch on MF: shooting without focusing")
        else:
            self._notice("Shooting..." if autofocus else "Shooting without focusing...")
        log.info("control: SHOOT %s -> %s", "with AF" if autofocus else "without AF", shot.temp)
        self._changed()
        return True

    def af(self):
        """The AF button: autofocus once."""
        if not self.can_af():
            return False
        prepared = False
        try:
            if self.viewctl is not None:
                prepared = self.viewctl.focus_prepare()
            cid = self.client.autofocus(wait=False)
        except CameraError as e:
            if prepared:
                self.viewctl.focus_done()
            self._notice(f"AF not sent: {e}", "warning")
            return False
        self.busy = {"kind": "af", "cid": cid, "sent": self.clock(), "limit": AF_TIMEOUT, "prepared": prepared}
        self._changed()
        return True

    def _collect_busy(self, now):
        b = self.busy
        if b is None:
            return
        try:
            result = self.client.wait(b["cid"], 0)
        except CameraTimeout:
            if now - b["sent"] > b["limit"]:
                self.busy = None
                self._view_after(b, False)
                self._notice("No answer from the camera: try RESET", "warning")
                self._changed()
            return
        except CameraError as e:
            self.busy = None
            self._view_after(b, False)
            if b["kind"] == "capture":
                self.saver.discard(b["shot"])
                text = str(e)
                if "could not save" in text:
                    self.saver.report_failure(text)
                    self._notice(f"Photo NOT saved: {text}", "warning")
                elif b["af"]:
                    # the library says "Auto-Focus failed, could not capture", but the worker's error only carries
                    # "[-1] Unspecified error" (seen on 8 December), so an error in the AF state is taken as that
                    self._notice("No photo taken: autofocus failed or the camera could not shoot. "
                                 "Press M for MF to shoot anyway", "warning")
                else:
                    self._notice(f"No photo: {e}", "warning")
            else:
                self._notice(f"Autofocus failed: {e}", "warning")
            self._changed()
            return
        self.busy = None
        self._view_after(b, b["kind"] == "capture")
        if b["kind"] == "capture":
            try:
                saved = self.saver.finish(b["shot"], result)
            except SaveError as e:
                self._notice(f"Photo NOT saved: {e}", "warning")
                self._changed()
                return
            path = str(saved.main)
            self.last_file = path
            # the lens-switch note would be replaced by "Saved" about a second later: keep it in the same message
            self._notice(f"Saved {saved.label}" + (f" ({b['extra']})" if b.get("extra") else ""))
            if self.on_file:
                self.on_file(path)
        elif (result or {}).get("focus_events", 1) == 0:
            self._notice("Autofocus finished without a focus signal from the camera", "warning")
        self._changed()

    def _view_after(self, b, shot_taken):
        """An AF or a capture is over: tell the view (back to 1:1; after a shot the camera dropped the magnification)."""
        v = self.viewctl
        if v is None:
            return
        if shot_taken:
            v.shot_done()
        elif b.get("prepared"):
            v.focus_done()

    # ---- focus steps

    def focus(self, direction, size):
        """One focus step ('near' or 'far', size 1 to 3), from a key or a button. Returns True if it was taken."""
        if not self.can_focus():
            return False
        step = (direction, int(size))
        now = self.clock()
        if self._focus is None and now - self._last_focus >= FOCUS_GAP:
            self._send_focus(step, now)
        elif self._focus_pending is None:
            self._focus_pending = step
        else:
            self.dropped_focus += 1         # one is waiting already: extra presses are dropped
        return True

    def _send_focus(self, step, now):
        try:
            cid = self.client.manual_focus(step[0], step[1], wait=False)
        except CameraError as e:
            self._notice(f"Focus step not sent: {e}", "warning")
            return
        self._focus = {"cid": cid, "sent": now}
        self._last_focus = now

    def _collect_focus(self, now):
        f = self._focus
        if f is not None:
            try:
                self.client.wait(f["cid"], 0)
                self._focus = None
            except CameraTimeout:
                if now - f["sent"] > FOCUS_TIMEOUT:
                    self._focus = None
                    self._notice("A focus step got no answer", "warning")
            except CameraError as e:
                self._focus = None
                self._notice(f"Focus step failed: {e}", "warning")
        if self._focus is None and self._focus_pending is not None and now - self._last_focus >= FOCUS_GAP:
            step, self._focus_pending = self._focus_pending, None
            if self.can_focus():
                self._send_focus(step, now)

    # ---- live view

    def toggle_live_view(self):
        if not self.can_toggle_live():
            return False
        target = not self.live_on()
        try:
            cid = self.client.live_view(target, wait=False)
        except CameraError as e:
            self._notice(f"Live view: not sent: {e}", "warning")
            return False
        self._view_cmd = {"cid": cid, "target": target, "sent": self.clock()}
        self._changed()
        return True

    def _collect_view(self, now):
        v = self._view_cmd
        if v is None:
            return
        try:
            self.client.wait(v["cid"], 0)
        except CameraTimeout:
            if now - v["sent"] > VIEW_TIMEOUT:
                self._view_cmd = None
                self.client.session["live_view"] = self.live_on()
                self._notice("Live view: no answer from the camera", "warning")
                self._changed()
            return
        except CameraError as e:
            self._view_cmd = None
            self.client.session["live_view"] = self.live_on()        # what a Reset must restore: what really is
            self._notice(f"Live view could not be switched: {e}", "warning")
            self._changed()
            return
        self._view_cmd = None
        self._changed()

    # ---- reset

    def reset(self):
        """RESET: always possible. Does not wait; tick() follows the reset."""
        if self.client.resetting:
            log.info("control: RESET pressed while a reset is running, ignored")
            return False
        self.busy = None
        self._sets.clear()
        self._verify.clear()
        self._checking.clear()
        self._focus = None
        self._focus_pending = None
        self._view_cmd = None
        if self.viewctl is not None:
            self.viewctl.reset_started()
        self.sync.on_disconnected()                 # the values stay, dimmed, until the full read after the reset
        self._notice("Resetting...")
        started = self.client.begin_reset()
        self._changed()
        return started

    def _tick_reset(self):
        try:
            times = self.client.reset_tick()
        except CameraError as e:
            text = f"Reset failed: {e}. Switch the camera off and on, then press RESET again"
            self._notice(text, "warning")
            if self.on_reset_failed:
                self.on_reset_failed(text)
            self._changed()
            return
        if times is not None:
            self._notice(f"Reset done in {times.get('total', 0):.1f} s")
            self._changed()

    # ---- the timer

    def tick(self):
        """Look at replies, send the waiting focus step. Never blocks. Call it from the window's timer."""
        if self.client.resetting:
            self._tick_reset()
            return
        now = self.clock()
        for setting in [s for s, (_, until) in self._checking.items() if now > until]:
            del self._checking[setting]
        self._collect_sets(now)
        self._collect_busy(now)
        self._collect_focus(now)
        self._collect_view(now)
