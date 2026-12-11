# 1.2
"""Shoot Phase 8: the settings dialog and everything behind it, without a camera.

  A. naming: pattern check, names, the expression that finds the counter
  B. settings file: defaults, an old (Phase 5) file, wrong values, saving keeps unknown keys, copy / update_from
  C. saving photos: a custom pattern and its counter, other files left alone, "save the JPEG" off (RAW + JPEG, late JPEG,
     JPEG only), the RAW + JPEG notice, reconfigure()
  D. camera state: the AF method row, "RAW + JPEG" in the Image quality row
  E. the dialog (offscreen Qt): fields, checks, results, the camera part with and without a camera
  F. the main window (not started): OK applies and saves, frame rate, destination, AF method answer, the settings button

    QT_QPA_PLATFORM=offscreen .venv/bin/python -I tests/18_01_settings.py
"""

import json
import os
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from app import naming, settings as st                                       # noqa: E402
from app.camstate import CameraState                                         # noqa: E402
from app.capture import ShotNamer, ShotSaver                                 # noqa: E402
from app.settings import Settings                                            # noqa: E402

RESULTS = []
TMP = Path(tempfile.mkdtemp(prefix="shoot_18_01_"))
WHEN = datetime(2026, 12, 9, 15, 30, 12)


def check(name, ok, detail=""):
    ok = bool(ok)
    RESULTS.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"   [{detail}]" if detail and not ok else ""), flush=True)


# ============================================================ A

def check_naming():
    print("\n== A. naming")
    check("default pattern gives the names of Phases 5 to 7", naming.render(naming.DEFAULT_PATTERN, WHEN, 7) == "20261209_153012_0007")
    check("a custom pattern: Artwork_{year}-{month}-{day}_{counter}",
          naming.render("Artwork_{year}-{month}-{day}_{counter}", WHEN, 12, "_b") == "Artwork_2026-12-09_0012_b")
    bad = {"": "empty", "{date}_{time}": "no counter", "{counter}{counter}": "two counters", "a/{counter}": "slash",
           "{foo}_{counter}": "unknown token", ".{counter}": "leading dot", "{counter": "open bracket", "x" * 90 + "{counter}": "too long",
           "{date}\\{counter}": "backslash"}
    wrong = [k for k in bad if naming.validate(k)[0]]
    check("bad patterns are refused (" + ", ".join(bad.values()) + ")", not wrong, str(wrong))
    check("good patterns are accepted", all(naming.validate(p)[0] for p in ("{counter}", "Shoot {date} {counter}", "a-b_c+d.{counter}")))
    rx = naming.regex("Artwork_{date}_{counter}")
    m = rx.match("Artwork_20261209_0012.CR3")
    check("the expression finds the counter, also with _b, and refuses other names",
          m and m.group("counter") == "0012" and rx.match("Artwork_20261209_0012_b.JPG")
          and not rx.match("20261209_153012_0012.CR3") and not rx.match("Artwork_20261209_0012.CR3.xmp"))


# ============================================================ B

def check_settings():
    print("\n== B. settings file")
    p = TMP / "s1" / "settings.json"
    s = st.load(p)
    check("no file: defaults, the file is written with every key", s.file_name_pattern == "{date}_{time}_{counter}"
          and s.save_jpeg and s.live_view_on_connect and s.live_view_fps == 30 and not s.problems
          and set(json.loads(p.read_text())) == set(st.DEFAULTS))
    p2 = TMP / "s2.json"
    p2.write_text(json.dumps({"destination": "/x/y", "editor": "none", "open_after_shot": False, "other": 5}))
    s = st.load(p2)
    check("a Phase 5 file (only three keys) loads without any problem and with the new defaults",
          not s.problems and s.save_jpeg and s.live_view_fps == 30 and str(s.destination) == "/x/y")
    p3 = TMP / "s3.json"
    p3.write_text(json.dumps({"destination": "/x", "editor": "none", "open_after_shot": True, "file_name_pattern": "{date}",
                              "save_jpeg": "yes", "live_view_fps": 25, "live_view_on_connect": 1}))
    s = st.load(p3)
    check("wrong values fall back to the default, each with a problem text",
          len(s.problems) == 4 and s.file_name_pattern == "{date}_{time}_{counter}" and s.save_jpeg and s.live_view_fps == 30,
          str(s.problems))
    s = Settings(destination="/photos", editor="/bin/true", open_after_shot=False, file_name_pattern="A_{counter}",
                 save_jpeg=False, live_view_on_connect=False, live_view_fps=15, path=p2)
    check("save() works", st.save(s) == "")
    data = json.loads(p2.read_text())
    check("saved file: all keys, the unknown key kept, no temporary file left", data["other"] == 5 and data["live_view_fps"] == 15
          and data["file_name_pattern"] == "A_{counter}" and data["save_jpeg"] is False and not p2.with_name("s2.json.tmp").exists())
    r = st.load(p2)
    check("round trip", r.to_dict() == s.to_dict() and not r.problems)
    t = s.copy()
    t.live_view_fps = 30
    check("copy is independent; update_from changes in place", s.live_view_fps == 15)
    s.update_from(t)
    check("update_from", s.live_view_fps == 30)
    check("a folder that cannot be written gives a sentence, no exception",
          "could not be saved" in st.save(s, "/proc/nothing/settings.json"))
    check("presets: only installed programs", all(os.access(c, os.X_OK) if os.path.isabs(c) else True
                                                   for _, c in st.available_presets()))


# ============================================================ C

def make_saver(dest, pattern="{date}_{time}_{counter}", save_jpeg=True):
    now = [WHEN]
    s = Settings(destination=dest, editor="none", file_name_pattern=pattern, save_jpeg=save_jpeg)
    return ShotSaver(s, rescue_folder=TMP / "rescue", clock=lambda: now[0], mono=time.monotonic), s


def shoot(saver, files):
    shot = saver.begin()
    entries = []
    for i, (ext, data) in enumerate(files):
        target = shot.temp.with_name(f"{shot.temp.stem}_{i}{shot.temp.suffix}")
        target.write_bytes(data)
        entries.append({"path": str(target), "ext": ext, "rescued": False})
    return saver.finish(shot, {"path": entries[0]["path"], "files": entries})


def check_capture():
    print("\n== C. saving photos")
    dest = TMP / "c1"
    saver, s = make_saver(dest, "Art_{date}_{counter}")
    day = dest / "2026-12-09"
    day.mkdir(parents=True)
    (day / "20261209_101010_0050.CR3").write_bytes(b"x")            # a name of the default pattern: not ours
    (day / "Art_20261209_0003.CR3").write_bytes(b"x")
    a = shoot(saver, [(".CR3", b"RAW")])
    check("custom pattern: the counter continues after the highest of ITS names (0003 -> 0004), other names are ignored",
          a.main.name == "Art_20261209_0004.CR3", a.main.name)
    shoot(saver, [(".CR3", b"RAW")])
    saver2, _ = make_saver(dest, "Art_{date}_{counter}")
    check("after a restart the numbering continues", shoot(saver2, [(".CR3", b"R")]).main.name == "Art_20261209_0006.CR3")

    seen = []
    saver.on_jpeg = seen.append
    b = shoot(saver, [(".CR3", b"RAW"), (".JPG", b"JPG")])
    check("save the JPEG on (default): both files, same name, notice True", [f.suffix for f in b.files] == [".CR3", ".JPG"]
          and seen == [True] and saver.last_had_jpeg)
    c = shoot(saver, [(".CR3", b"RAW")])
    check("the next shot without a JPEG: notice False", seen == [True, False] and not saver.last_had_jpeg)

    s.save_jpeg = False
    d = shoot(saver, [(".CR3", b"RAW"), (".JPG", b"JPG")])
    left = sorted(p.name for p in (dest).iterdir() if p.name.startswith(".incoming_"))
    check("save the JPEG off: only the RAW is kept, the JPEG temporary file is gone, the notice still says True",
          [f.suffix for f in d.files] == [".CR3"] and not left and saver.last_had_jpeg, str((d.files, left)))
    e = shoot(saver, [(".JPG", b"JPG")])
    check("a JPEG-only shot is always kept", [f.suffix for f in e.files] == [".JPG"] and e.files[0].exists())
    # a late JPEG (announced alone after the RAW) joins and is dropped
    shoot(saver, [(".CR3", b"RAW")])                                  # a RAW shot first: only then a lone JPEG is a late one
    shot_files = day / ".incoming_late_9.part"
    shot_files.write_bytes(b"late")
    out = saver.camera_files({"files": [{"path": str(shot_files), "ext": ".JPG", "rescued": False}], "shot_time": WHEN.timestamp()})
    check("a late JPEG after a saved RAW is dropped too (nothing returned, file removed)", out is None and not shot_files.exists())
    s.save_jpeg = True
    f = ShotNamer(dest, "{bad")
    check("a bad pattern in the namer falls back to the default", f.pattern == naming.DEFAULT_PATTERN)
    s.file_name_pattern = "Z_{counter}"
    s.destination = TMP / "c2"
    saver.reconfigure()
    g = shoot(saver, [(".CR3", b"RAW")])
    check("reconfigure(): new destination and pattern, counter 0001 in the new day folder",
          g.main == TMP / "c2" / "2026-12-09" / "Z_0001.CR3", str(g.main))


# ============================================================ D

def check_state():
    print("\n== D. camera state")
    cam = CameraState()
    cam.load_full({"afmethod": {"value": "Live", "choices": ["LiveSpotAF", "Live"]}, "imageformat": {"value": "RAW", "choices": ["RAW"]}})
    check("AF method row: value and choices", cam.text("afmethod") == "Live" and cam.choices["afmethod"] == ["LiveSpotAF", "Live"])
    check("Image quality row says RAW first", cam.text("quality") == "RAW" and not cam.is_warning("quality"))
    seen = []
    cam.add_listener(lambda names, source: seen.append(names))
    cam.set_jpeg_with_raw(True)
    check("a shot with a JPEG: the row reads RAW + JPEG, no warning, listeners told", cam.text("quality") == "RAW + JPEG"
          and not cam.is_warning("quality") and {"imageformat"} in seen)
    cam.set_jpeg_with_raw(False)
    check("and back", cam.text("quality") == "RAW")
    cam.apply_event("afmethod", "LiveSpotAF")
    check("an AF method event changes the row", cam.text("afmethod") == "LiveSpotAF")


# ============================================================ E

class FakeCamera:
    def __init__(self, connected=True, af=("Live", ["LiveSpotAF", "Live", "WholeAreaAF"])):
        self.connected = connected
        self._af = af
        self.synced = 0

    def afmethod(self):
        return self._af

    def clock_text(self):
        return "2026-12-09 15:30:12, 7 s ahead of this computer"

    def sync_clock(self):
        self.synced += 1
        return "Clock set. 2026-12-09 15:31:00, matches this computer"


def check_dialog():
    print("\n== E. the dialog")
    from PySide6.QtWidgets import QApplication, QDialogButtonBox
    from app.ui import theme
    from app.ui.settings_dialog import SettingsDialog
    app = QApplication.instance() or QApplication([])
    theme.apply_theme(app)
    s = Settings(destination=TMP / "d", editor="/usr/bin/darktable", open_after_shot=True, file_name_pattern="A_{counter}",
                 save_jpeg=False, live_view_on_connect=False, live_view_fps=15)
    cam = FakeCamera()
    dlg = SettingsDialog(s, cam)
    dlg.show()
    ok = dlg.buttons.button(QDialogButtonBox.StandardButton.Ok)
    check("fields show the settings", dlg.dest_edit.text() == str(TMP / "d") and dlg.pattern_edit.text() == "A_{counter}"
          and not dlg.jpeg_box.isChecked() and dlg.open_box.isChecked() and not dlg.live_box.isChecked()
          and dlg.fps_combo.currentData() == 15)
    check("example line follows the pattern", dlg.example_label.text().startswith("Example: A_0007.CR3"), dlg.example_label.text())
    check("without changes the result equals the settings and the AF method is None", dlg.result_settings().to_dict() == s.to_dict()
          and dlg.result_afmethod() is None, str(dlg.result_settings().to_dict()))
    dlg.pattern_edit.setText("{date}")
    check("a pattern without {counter}: OK is off and the reason is shown", not ok.isEnabled() and "{counter}" in dlg.message.text())
    dlg.pattern_edit.setText("{date}-{counter}")
    check("a good pattern: OK is on again", ok.isEnabled() and dlg.message.text() == "")
    dlg.dest_edit.setText("  ")
    check("an empty destination: OK is off", not ok.isEnabled())
    dlg.dest_edit.setText("/photos/x")
    i = dlg.editor_combo.findData("none")
    dlg.editor_combo.setCurrentIndex(i)
    check("editor None: the open-after-shot box is off", not dlg.open_box.isEnabled() and dlg.result_settings().editor == "none")
    dlg.editor_combo.setCurrentIndex(dlg.editor_combo.findData("custom"))
    check("custom command: empty is refused", not ok.isEnabled() and dlg.custom_edit.isEnabled())
    dlg.custom_edit.setText("/no/such/editor --flag")
    check("a program that does not exist is only a note, OK stays on", ok.isEnabled() and "not found" in dlg.message.text())
    dlg.custom_edit.setText("/usr/bin/gimp --new-instance")
    dlg.fps_combo.setCurrentIndex(dlg.fps_combo.findData(30))
    dlg.live_box.setChecked(True)
    dlg.jpeg_box.setChecked(True)
    dlg.af_combo.setCurrentIndex(dlg.af_combo.findData("LiveSpotAF"))
    r = dlg.result_settings()
    check("the results", str(r.destination) == "/photos/x" and r.editor == "/usr/bin/gimp --new-instance" and r.live_view_fps == 30
          and r.live_view_on_connect and r.save_jpeg and r.file_name_pattern == "{date}-{counter}"
          and dlg.result_afmethod() == "LiveSpotAF", str(r.to_dict()))
    check("the camera's clock line is shown; the button sets the clock and shows the answer", "7 s ahead" in dlg.clock_label.text())
    dlg.clock_button.click()
    check("clock button", cam.synced == 1 and dlg.clock_label.text().startswith("Clock set."))
    dlg.grab()
    dlg.close()
    # the editor of the settings is an installed preset / none
    s2 = Settings(destination=TMP, editor="none")
    d2 = SettingsDialog(s2, FakeCamera(connected=False))
    check("camera off: AF combo and clock button are disabled, the AF method result is None, nothing breaks",
          not d2.af_combo.isEnabled() and not d2.clock_button.isEnabled() and d2.result_afmethod() is None
          and d2.editor_combo.currentData() == "none" and d2.result_settings().editor == "none")
    d2.close()


# ============================================================ F

def check_window():
    print("\n== F. the main window (not started)")
    from PySide6.QtWidgets import QApplication
    from app.ui import theme
    from app.ui import main_window as mw
    app = QApplication.instance() or QApplication([])
    theme.apply_theme(app)
    path = TMP / "w" / "settings.json"
    settings = Settings(destination=TMP / "w" / "photos", editor="none", open_after_shot=False, path=path,
                        live_view_on_connect=False)
    win = mw.MainWindow(settings=settings, rescue_folder=TMP / "w" / "rescue")
    win.show()
    check("live view off on connect: the session starts with live view off; 30 fps = no limit",
          win.client.session["live_view"] is False and win.client.session["fps"] is None)
    check("the gear button is in the left sidebar, not in the control box",
          not win.left_panel.settings_button.icon().isNull() and not hasattr(win.control_panel, "settings_button"))
    sent = []
    win.client.set_download_folder = lambda *a, **k: sent.append(("dest", a))
    win.client.live_view = lambda *a, **k: sent.append(("live", a, k))
    win.client.set_setting = lambda *a, **k: (sent.append(("set", a)) or 77)
    win.state = mw.CONNECTED
    new = settings.copy()
    new.live_view_fps = 15
    new.file_name_pattern = "Art_{counter}"
    new.destination = TMP / "w" / "other"
    new.save_jpeg = False
    new.editor = "/usr/bin/darktable"
    win._apply_settings(new, "LiveSpotAF")
    data = json.loads(path.read_text())
    check("OK: the file has the new values", data["file_name_pattern"] == "Art_{counter}" and data["live_view_fps"] == 15
          and data["save_jpeg"] is False and data["destination"] == str(TMP / "w" / "other"))
    check("the Settings object was changed in place (the saver and the hand-off hold it)", win.saver.settings is settings
          and settings.file_name_pattern == "Art_{counter}" and win.handoff.settings is settings)
    check("the saver uses the new pattern and destination", win.saver.namer.pattern == "Art_{counter}"
          and win.saver.namer.destination == TMP / "w" / "other")
    check("frame rate 15 reaches the session and the worker", win.client.session["fps"] == 15 and any(x[0] == "live" for x in sent))
    check("the new download folder is sent and kept in the session", any(x[0] == "dest" for x in sent)
          and win.client.session["download_folder"] == str(TMP / "w" / "other"))
    check("the AF method is sent", ("set", ("afmethod", "LiveSpotAF")) in sent)
    check("status line says Settings saved", "Settings saved" in win.note_label.text())
    # the answer
    win.client.wait = lambda cid, t=0: {"name": "afmethod", "value": "LiveSpotAF", "tries": 1}
    win._collect_side()
    check("the camera's answer is taken into the state and shown", win.cam.values.get("afmethod") == "LiveSpotAF"
          and "AF method: LiveSpotAF" in win.note_label.text() and not win._side)
    win._side.append({"cid": 5, "what": "AF method", "value": "Live", "sent": time.monotonic()})

    def refuse(cid, t=0):
        raise mw.CameraError("[-110] I/O in progress")
    win.client.wait = refuse
    win._collect_side()
    check("a refused AF method gives a warning and is forgotten", "not changed" in win.note_label.text() and not win._side)
    # a file that cannot be saved is only a warning
    bad = settings.copy()
    bad.path = Path("/proc/nothing/settings.json")
    settings.path = bad.path
    win._apply_settings(bad)
    check("a settings file that cannot be written: warning, the new values are still used", "could not be saved" in win.note_label.text())
    check("the access object reads the AF method from the state",
          mw._CameraAccess(win).afmethod() is None)           # no choices in this state
    check("clock texts: ahead, behind, equal", [mw._clock_difference(x) for x in (7, -3700, 0.4)]
          == ["7 s ahead of this computer", "1 h 1 min behind this computer", "matches this computer"],
          str([mw._clock_difference(x) for x in (7, -3700, 0.4)]))
    # the camera's clock: a camera that stores the written value 7 hours late (like the real one did with its own sync action)
    class Cam:
        def __init__(self, shift, fail_write=False):
            self.shift, self.fail_write, self.value, self.writes = shift, fail_write, time.time() - 99, []

        def set_setting(self, name, value, timeout=0):
            if name == "datetimeutc" and self.fail_write:
                raise mw.CameraError("not supported")
            if name == "datetimeutc":
                self.writes.append(value)
                self.value = value + self.shift
            else:
                self.writes.append(name)
                self.value = time.time() - 25200            # the old action: UTC instead of local time

        def get_settings(self, names, timeout=0):
            return {"datetimeutc": {"value": self.value}}

    real_client = win.client
    cam = Cam(-25200)
    win.client = cam
    text = mw._CameraAccess(win).sync_clock()
    check("clock: a written value that lands 7 h late is corrected by the measured difference (second write 7 h later)",
          text.startswith("Clock set.") and "matches this computer" in text and len(cam.writes) == 2
          and abs((cam.writes[1] - cam.writes[0]) - 25200) < 3, f"{text} {cam.writes}")
    cam = Cam(0)
    win.client = cam
    text = mw._CameraAccess(win).sync_clock()
    check("clock: a camera that takes the value as it is needs one write", text.startswith("Clock set.") and len(cam.writes) == 1, text)
    cam = Cam(0, fail_write=True)
    win.client = cam
    text = mw._CameraAccess(win).sync_clock()
    check("clock: when the value cannot be written the camera's own action is the fallback, and the answer says it may be UTC",
          cam.writes == ["syncdatetime"] and "may use UTC" in text, text)
    win.client = real_client
    win.state = mw.CONNECTING
    win.timer.stop()
    win.hide()
    win.client.stop(timeout=1.0)


if __name__ == "__main__":
    check_naming()
    check_settings()
    check_capture()
    check_state()
    check_dialog()
    check_window()
    print(f"\n{sum(RESULTS)} of {len(RESULTS)} passed")
    sys.exit(0 if all(RESULTS) else 1)
