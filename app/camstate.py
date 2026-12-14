# 1.6
"""The app's copy of the camera settings (spec 5.4, Phase 3). No Qt: can be used and tested from a terminal.

CameraState   holds the raw value (and the choice list, where there is one) of every displayed setting, turns raw
              values into the text a photographer reads (shutter 1/125, 0.3", f/5.6, ISO 400, +1/3 ...), and tells its
              listeners which settings changed.
StateSync     keeps the state up to date through a CameraClient: it takes the full read (from the `connected` event) and
              the setting events, and sends the re-reads that events cannot cover (see below). It is driven by the
              window's timer: call tick() often; it never blocks.

How values arrive
  - Full read: the client's `connected` event carries every setting. It comes on every connect and reconnect.
  - Events: `setting_changed` (name, value). Unknown names, the noise names and unchanged values are ignored.
  - Shooting mode change (autoexposuremode or autoexposuremodedial): 0.3 s later one re-read of the exposure settings,
    because the camera changes some of them by itself (findings 12.2).
  - Lens change: when lensname changes by an event, re-read aperture (value and choice list) and focusmode.
  - No slow re-read (dropped in rev 1.1): checks 4E, 4F and 4H on 8 December 2026 showed that the lens switch
    (focusmode), the image quality (imageformat) and a lens swap with the camera on (lensname) all send events.
  - Phase 4 (rev 1.2): the control box sets values itself. apply_set() takes the read-back of a set command in, and
    StateSync.reread_setting() / reread_mode() let the control logic ask for a re-read (a set is always followed by
    one, the shutter read-back may be a cached value). set_af_mf() holds the app's AF / MF state.
    Rev 1.3: reread_setting() can take a callback, called with the result of that re-read (or None if it failed),
    so the control logic can judge a read-back that differs from the request only after the re-read.
  - Battery: there are two properties called `batterylevel` (precise and 5-step coarse), and an event carries only the
    name, so battery events are ignored. The precise reading is read every 30 s from `other/5001` when the camera has
    it (see BATTERY_SETTING), otherwise from the first `batterylevel`.
"""

import logging
import re
import time

from app.camera import CameraError, CameraTimeout

log = logging.getLogger("shoot.state")

BATTERY_SETTING = "5001"                 # /main/other/5001, the generic PTP battery level (precise)
BATTERY_FALLBACK = "batterylevel"        # the first batterylevel of the tree, if there is no 5001
LOW_BATTERY = 20                         # percent, below this the status line warns
BATTERY_INTERVAL = 30.0                  # seconds between battery reads
MODE_DELAY = 0.3                         # seconds between a mode change and the re-read of the exposure settings
LENS_DELAY = 0.3                         # same, after a lens change
PENDING_TIMEOUT = 10.0                   # a re-read without reply for this long is forgotten

MODE_SETTINGS = ("autoexposuremode", "autoexposuremodedial")
EXPOSURE_NAMES = ["autoexposuremode", "autoexposuremodedial", "shutterspeed", "aperture", "iso", "exposurecompensation"]
LENS_NAMES = ["lensname", "aperture", "focusmode"]
IGNORED_EVENTS = {"batterylevel"}
QUIET_SETTINGS = {"availableshots"}      # change very often, not logged
MODE_NAMES = {"Manual": "M", "AV": "Av", "TV": "Tv", "P": "P", "Bulb": "B", "Fv": "Fv"}
# settings the camera sets by itself in a shooting mode (raw autoexposuremode value -> setting names). Manual, Fv and
# the rest lock nothing: the camera's own answer (the read-back) decides there.
MODE_LOCKS = {"TV": {"aperture"}, "AV": {"shutterspeed"}, "P": {"shutterspeed", "aperture"}}
RAW_VALUE = "RAW"
KELVIN_WB = "Color Temperature"
MF_TEXT = "Lens switch on MF"


# ---------------------------------------------------------------- readable values

def fmt_plain(raw):
    return raw


def fmt_mode(raw):
    return MODE_NAMES.get(raw, raw)


def fmt_shutter(raw):
    """1/125 stays, 0.3 becomes 0.3", 30 becomes 30"."""
    if "/" in raw:
        return raw
    try:
        float(raw)
    except ValueError:
        return raw
    return f'{raw}"'


def fmt_aperture(raw):
    try:
        float(raw)
    except ValueError:
        return raw
    return f"f/{raw}"


def fmt_iso(raw):
    return f"ISO {raw}"


def fmt_expcomp(raw):
    """-2.6 becomes -2 2/3, 0.3 becomes +1/3, 0 stays 0. Values that are not thirds of a stop are shown as they are."""
    try:
        v = float(raw)
    except ValueError:
        return raw
    n = v * 3
    r = round(n)
    if abs(n - r) > 0.25:
        return raw
    if r == 0:
        return "0"
    whole, frac = divmod(abs(r), 3)
    parts = ([str(whole)] if whole else []) + ([{1: "1/3", 2: "2/3"}[frac]] if frac else [])
    return ("+" if r > 0 else "-") + " ".join(parts)


def fmt_kelvin(raw):
    return f"{raw} K"


def fmt_focusmode(raw):
    return MF_TEXT if raw == "Manual" else raw


class Row:
    """One sidebar row: key, label, the setting that feeds it (None = the app's own state) and the formatter."""

    def __init__(self, key, label, setting, fmt=fmt_plain):
        self.key, self.label, self.setting, self.fmt = key, label, setting, fmt


CAMERA_ROWS = [
    Row("mode", "Shooting mode", "autoexposuremode", fmt_mode),
    Row("shutter", "Shutter speed", "shutterspeed", fmt_shutter),
    Row("aperture", "Aperture", "aperture", fmt_aperture),
    Row("iso", "ISO", "iso", fmt_iso),
    Row("expcomp", "Exposure comp.", "exposurecompensation", fmt_expcomp),
    Row("wb", "White balance", "whitebalance"),
    Row("kelvin", "Kelvin", "colortemperature", fmt_kelvin),
    Row("afop", "AF operation", "focusmode", fmt_focusmode),
    Row("afmethod", "AF method", "afmethod"),
    Row("afmf", "AM / MF", None),
    Row("metering", "Metering", "meteringmode"),
    Row("drive", "Drive mode", "drivemode"),
    Row("quality", "Image quality", "imageformat"),
    Row("battery", "Battery", None),
    Row("shots", "Shots remaining", "availableshots"),
    Row("lens", "Lens", "lensname"),
    Row("focal", "Focal length", None),
]
METADATA_ROWS = [
    Row("artist", "Artist", "artist"),
    Row("copyright", "Copyright", "copyright"),
    Row("owner", "Owner name", "ownername"),
    Row("serial", "Serial number", "eosserialnumber"),
    Row("firmware", "Firmware", "deviceversion"),
]
ROWS = CAMERA_ROWS + METADATA_ROWS
ROW_BY_KEY = {r.key: r for r in ROWS}

# every setting the state keeps
# picturestyle is not shown: the light sensor's tone curve depends on it (app/sensorcal.py)
WATCHED = ({r.setting for r in ROWS if r.setting}
           | {"autoexposuremodedial", "picturestyle", BATTERY_SETTING, BATTERY_FALLBACK})


# ---------------------------------------------------------------- the state

class CameraState:
    def __init__(self):
        self.values = {}            # setting name -> raw text
        self.choices = {}           # setting name -> list of choices (radio / menu settings)
        self.loaded = False         # a full read has arrived
        self.stale = False          # the camera is gone, values are the last known
        self.af_mf = "AF"           # the app's own state (Phase 4 adds the F key)
        self.jpeg_with_raw = False  # the last shot came with a JPEG (the camera reports RAW + JPEG as plain RAW, Phase 8)
        self.focal_length = None    # millimetres the lens is set to, from live view (None = not known)
        self._listeners = []
        self._seen_other = set()

    # ---- listeners

    def add_listener(self, fn):
        """fn(names, source): names = set of changed setting names; source = full, event, reread, mode, lens, stale."""
        self._listeners.append(fn)

    def _notify(self, names, source):
        for fn in self._listeners:
            try:
                fn(names, source)
            except Exception:
                log.exception("a state listener failed")

    # ---- taking values in

    def _set(self, name, value, choices, changed, source):
        if value is not None:
            value = str(value)
            old = self.values.get(name)
            if old != value:
                self.values[name] = value
                changed.add(name)
                if name not in QUIET_SETTINGS and name != BATTERY_FALLBACK:
                    log.info("%s: %r -> %r (%s)", name, old, value, source)
        if choices is not None:
            choices = [str(c) for c in choices]
            if self.choices.get(name) != choices:
                self.choices[name] = choices
                changed.add(name)

    def load_full(self, settings):
        """The full read: settings = the dict of the client's `connected` event (name -> info)."""
        changed = set()
        for name in WATCHED:
            info = settings.get(name)
            if info is not None:
                self._set(name, info.get("value"), info.get("choices"), changed, "full")
        for name in ("aperture", "iso", "shutterspeed"):     # the choice lists Phase 4 needs
            info = settings.get(name)
            if info is not None and info.get("choices") is not None:
                self.choices[name] = [str(c) for c in info["choices"]]
        self.loaded = True
        self.stale = False
        log.info("full read: %d settings kept, battery %s%%, lens %r", len(self.values), self.battery_percent,
                 self.values.get("lensname"))
        self._notify(changed | {"*"}, "full")

    def apply_event(self, name, value):
        """A `setting_changed` event. Returns True if a displayed value changed."""
        if name in IGNORED_EVENTS:
            return False
        if name not in WATCHED:
            if name.startswith("imageformat") or "lens" in name:
                log.info("event for %s = %r (not shown, logged for the record)", name, value)
            elif name not in self._seen_other:
                self._seen_other.add(name)
                log.info("event for a setting that is not shown: %s = %r", name, value)
            return False
        changed = set()
        self._set(name, value, None, changed, "event")
        if changed:
            self._notify(changed, "event")
        return bool(changed)

    def apply_set(self, name, value):
        """The read-back of a set command made by the app. Returns True if a displayed value changed."""
        changed = set()
        self._set(name, value, None, changed, "set")
        if changed:
            self._notify(changed, "set")
        return bool(changed)

    def set_af_mf(self, value):
        """The app's own AF / MF state ("AF" or "MF"); the sidebar row follows."""
        if value != self.af_mf:
            self.af_mf = value
            log.info("AF / MF: %s", value)
            self._notify({"afmf"}, "app")

    def set_focal_length(self, value):
        """The focal length read from live view; the sidebar row follows."""
        if value != self.focal_length:
            self.focal_length = value
            self._notify({"focal"}, "app")

    def set_jpeg_with_raw(self, value):
        """The last shot did / did not come with a JPEG next to the RAW: the Image quality row says so."""
        value = bool(value)
        if value != self.jpeg_with_raw:
            self.jpeg_with_raw = value
            log.info("the last shot %s a JPEG next to the RAW", "came with" if value else "had no")
            self._notify({"imageformat"}, "app")

    def locked_by_mode(self, setting):
        """True if the camera sets this setting itself in the current shooting mode."""
        return setting in MODE_LOCKS.get(self.values.get("autoexposuremode"), ())

    def apply_info(self, infos, source):
        """The result of a get_settings re-read (name -> info). Returns the set of changed names."""
        changed = set()
        for name, info in infos.items():
            self._set(name, info.get("value"), info.get("choices"), changed, source)
        if changed:
            self._notify(changed, source)
        return changed

    def set_stale(self, stale):
        if stale != self.stale:
            self.stale = stale
            self._notify({"*"}, "stale")

    # ---- reading values out

    @property
    def battery_setting(self):
        """The setting to read the battery from: other/5001 if the camera has it, otherwise the first batterylevel."""
        return BATTERY_SETTING if BATTERY_SETTING in self.values else BATTERY_FALLBACK

    @property
    def battery_percent(self):
        raw = self.values.get(self.battery_setting)
        if raw is None:
            return None
        m = re.search(r"\d+(\.\d+)?", raw)
        return round(float(m.group())) if m else None

    @property
    def lens_switch_on_mf(self):
        return self.values.get("focusmode") == "Manual"

    @property
    def image_quality(self):
        return self.values.get("imageformat")

    def text(self, key):
        """The text of a sidebar row. A dash for an empty or missing value."""
        if key == "afmf":
            return "AM" if self.af_mf == "AF" else self.af_mf     # shown as assisted manual; the state itself stays "AF"
        if key == "battery":
            p = self.battery_percent
            return f"{p}%" if p is not None else "-"
        if key == "focal":
            return f"{self.focal_length} mm" if self.focal_length else "-"
        row = ROW_BY_KEY[key]
        raw = self.values.get(row.setting)
        if raw is None or not raw.strip():
            return "-"
        if key == "quality" and self.jpeg_with_raw:
            return f"{row.fmt(raw)} + JPEG"                 # "RAW + JPEG", "cRAW + JPEG"
        return row.fmt(raw)

    def is_visible(self, key):
        """The Kelvin row only shows while white balance is Color Temperature."""
        if key == "kelvin":
            return self.values.get("whitebalance") == KELVIN_WB
        return True

    def is_warning(self, key):
        """Rows drawn in the warning colour."""
        if key == "afop":
            return self.lens_switch_on_mf
        if key == "quality":
            return self.loaded and self.image_quality is not None and self.image_quality != RAW_VALUE
        if key == "battery":
            p = self.battery_percent
            return p is not None and p < LOW_BATTERY
        return False

    def warnings(self):
        """Texts for the status line."""
        out = []
        p = self.battery_percent
        if p is not None and p < LOW_BATTERY:
            out.append(f"Battery low: {p}%")
        if self.is_warning("quality"):
            out.append(f"Image quality is {self.image_quality}, not RAW")
        return out


# ---------------------------------------------------------------- keeping it up to date

class StateSync:
    """Feeds a CameraState from a CameraClient (see the module text). Call tick() from the window's timer."""

    def __init__(self, client, state, clock=time.monotonic):
        self.client = client
        self.state = state
        self.clock = clock
        self._pending = {}          # command id -> (kind, sent at)
        self._due = {}              # kind -> time it should be sent ("mode", "lens", "set:<setting>")
        self._callbacks = {}        # kind -> fn(result or None), called when that re-read is done
        self._next_battery = 0.0
        state.add_listener(self._on_state_changed)

    # ---- from the window's event handler

    def on_connected(self, settings):
        now = self.clock()
        self._pending.clear()
        self._due.clear()
        self._callbacks.clear()
        self.state.load_full(settings)
        self._next_battery = now + BATTERY_INTERVAL

    def on_disconnected(self):
        self._pending.clear()
        self._due.clear()
        self._callbacks.clear()
        self.state.set_stale(True)

    def on_setting_event(self, name, value):
        if self.state.apply_event(name, value) and name in MODE_SETTINGS:
            self._schedule("mode", MODE_DELAY)

    def _on_state_changed(self, names, source):
        if "lensname" in names and source != "full":
            log.info("lens changed (%s): re-reading aperture and focus mode", source)
            self._schedule("lens", LENS_DELAY)

    def _schedule(self, kind, delay):
        self._due[kind] = self.clock() + delay

    def reread_mode(self, delay=MODE_DELAY):
        """Ask for the re-read of the exposure settings (values and choice lists), as after a mode change."""
        self._schedule("mode", delay)

    def reread_setting(self, name, delay=MODE_DELAY, callback=None):
        """Ask for a re-read of one setting (value and choice list), for example after the app set it.
        callback(result) is called when it is done (result = the settings dict, None if the re-read failed)."""
        kind = f"set:{name}"
        if callback is not None:
            self._callbacks[kind] = callback
        self._schedule(kind, delay)

    @staticmethod
    def _names_for(kind):
        if kind == "mode":
            return EXPOSURE_NAMES
        if kind == "lens":
            return LENS_NAMES
        return [kind.split(":", 1)[1]]

    # ---- the timer

    def tick(self):
        """Look at replies and send the re-reads that are due. Never blocks."""
        now = self.clock()
        self._collect_replies(now)
        if not (self.client.connected and self.state.loaded and not self.state.stale):
            return
        sending = {kind for kind, _ in self._pending.values()}
        for kind in list(self._due):
            if self._due[kind] <= now and kind not in sending:
                del self._due[kind]
                self._send(kind, self._names_for(kind), now)
        if now >= self._next_battery and "battery" not in sending:
            self._next_battery = now + BATTERY_INTERVAL
            self._send("battery", [self.state.battery_setting], now)

    def _send(self, kind, names, now):
        try:
            cid = self.client.get_settings(names=list(names), wait=False)
        except CameraError as e:
            log.warning("re-read '%s' not sent: %s", kind, e)
            return
        self._pending[cid] = (kind, now)

    def _collect_replies(self, now):
        for cid, (kind, sent) in list(self._pending.items()):
            try:
                result = self.client.wait(cid, 0)
            except CameraTimeout:
                if now - sent > PENDING_TIMEOUT:
                    log.warning("re-read '%s' got no reply in %.0f s, forgotten", kind, PENDING_TIMEOUT)
                    del self._pending[cid]
                    self._call_back(kind, None)
                continue
            except CameraError as e:
                log.warning("re-read '%s' failed: %s", kind, e)
                del self._pending[cid]
                self._call_back(kind, None)
                continue
            del self._pending[cid]
            self.state.apply_info(result, "reread" if kind == "battery" or kind.startswith("set:") else kind)
            self._call_back(kind, result)

    def _call_back(self, kind, result):
        fn = self._callbacks.pop(kind, None)
        if fn is not None:
            try:
                fn(result)
            except Exception:
                log.exception("a re-read callback failed")
