# 1.6
"""Shoot Phase 9 without a camera: plain-words errors, leftovers 8 / 11 / 13, the icon and the sidebar logo, the launcher and
the menu entry.

  A. errors.explain / explain_event: every kind, the reset case, the raw text stays
  B. the "Camera not found" panel and the main window: connect, in use, reset failed, live-view note that goes by itself,
     a note that goes at the next connect, an empty frame is not a warning, a camera that is lost
  C. leftover 13: the client passes `retries`, the control box sends SHORT_RETRIES
  D. icon files, the logo at the top of the left sidebar, the window icon
  E. run.sh (stubbed notify-send): missing .venv, packages that cannot be loaded, already running; syntax
  F. install_desktop.sh into a temporary data folder: files, Exec path, --remove

    QT_QPA_PLATFORM=offscreen .venv/bin/python -I tests/19_01_phase9.py
"""

import logging
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from fake_client import FakeClient, full_read, standard_settings             # noqa: E402

from app import assets, errors                                                # noqa: E402
from app.camera import SHORT_RETRIES, CameraClient                            # noqa: E402
from app.camstate import CameraState, StateSync                               # noqa: E402
from app.capture import ShotSaver                                             # noqa: E402
from app.control import ControlLogic                                          # noqa: E402
from app.settings import Settings                                             # noqa: E402

RESULTS = []
TMP = Path(tempfile.mkdtemp(prefix="shoot_19_01_"))


def check(name, ok, detail=""):
    ok = bool(ok)
    RESULTS.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"   [{detail}]" if detail and not ok else ""), flush=True)


# ============================================================ A

def check_errors():
    print("\n== A. errors")
    e = errors.explain("[-105] Unknown model")
    check("Unknown model = camera not found, with the raw text", e.kind == "not_found" and e.title == "Camera not found"
          and "switch the camera on" in e.message.lower() and e.technical == "[-105] Unknown model", str(e))
    e = errors.explain("[-53] Could not claim the USB device")
    check("could not claim = in use by another program, says what to close", e.kind == "in_use"
          and "another program" in e.title and "darktable" in e.hint and "GNOME" in e.hint, str(e))
    check("the code alone is enough (-53, -105)", errors.explain("x", code=-53).kind == "in_use"
          and errors.explain("x", code=-105).kind == "not_found")
    check("camera not ready / timeout / no reply = does not answer, switch off and on",
          all(errors.explain(t).kind == "silent" for t in ("PTP Camera Not Ready (0xa102)", "[-10] Timeout",
                                                          "no reply to 'connect' within 90 s")))
    check("no device = disconnected", errors.explain("PTP No Device (-52)").kind == "gone")
    e = errors.explain("worker did not answer", context="reset")
    check("after a reset: tells to switch the camera off and on", e.kind == "reset_failed" and "off and on" in e.message
          and "reset" in e.title, str(e))
    check("in use wins over reset", errors.explain("Could not claim the USB device", context="reset").kind == "in_use")
    e = errors.explain("something odd")
    check("unknown text: general message, raw text kept", e.kind == "other" and e.technical == "something odd")
    t, k = errors.explain_event("live view keeps failing: [-110] Camera Not Ready (0xa102)")
    check("live view failing with 'not ready': says a menu may be open, kind live_fail", k == "live_fail" and "menu" in t and "close it" in t, t)
    t, k = errors.explain_event("live view keeps failing: [-7] I/O problem")
    check("live view failing otherwise: still live_fail, text names the error", k == "live_fail" and "I/O problem" in t, t)
    t, k = errors.explain_event("[-53] Could not claim the USB device")
    check("an in-use event is a plain sentence", k == "in_use" and "another program" in t, t)
    t, k = errors.explain_event("cannot set output")
    check("other messages are kept as they are", (t, k) == ("cannot set output", ""))


# ============================================================ B

def check_window():
    print("\n== B. panel and main window")
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication
    from app.ui import main_window as mw
    from app.ui import theme
    app = QApplication.instance() or QApplication([])
    theme.apply_theme(app)
    s = Settings(destination=TMP / "w", editor="none", open_after_shot=False)
    win = mw.MainWindow(settings=s, rescue_folder=TMP / "rescue")
    win.show()
    win._enter_not_found("[-105] Unknown model", code=-105)
    p = win.not_found
    check("not found: title, sentence, hint and the technical text are on the panel", p.title_label.text() == "Camera not found"
          and "USB cable" in p.message_label.text() and p.detail_label.text() == "Technical: [-105] Unknown model"
          and p.hint_label.isVisible() is not None and win.conn_label.text() == "Camera not found")
    win._enter_not_found("[-53] Could not claim the USB device", code=-53)
    check("in use: the panel says another program has the camera", "another program" in p.title_label.text()
          and "darktable" in p.hint_label.text())
    win._on_reset_failed("worker did not answer")
    check("reset failed: the panel says to switch the camera off and on", "reset" in p.title_label.text()
          and "off and on" in p.message_label.text())
    # status line notes
    win.state = mw.CONNECTED
    win._on_camera_event({"name": "error", "data": {"message": "live view keeps failing: [-110] Camera Not Ready (0xa102)", "code": -110}})
    check("live view failing: a plain note in the status line, in the warning colour", "menu is open" in win.note_label.text()
          and win._live_note and "color" in win.note_label.styleSheet(), win.note_label.text())
    frame = QImage(960, 640, QImage.Format.Format_RGB888)
    frame.fill(0x808080)
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    frame.save(buf, "JPEG")
    jpeg = bytes(buf.data())
    win.client.health = lambda: None                # no worker in this test: nothing to report
    win.client.latest_frame = lambda: (1, 0.0, jpeg)
    win.client.session["live_view"] = True
    win._tick()
    check("a live frame arrives: the note goes by itself", win.note_label.text() == "" and not win._live_note, win.note_label.text())
    win._on_camera_event({"name": "error", "data": {"message": "something happened"}})
    win._on_camera_event({"name": "connected", "data": {"settings": {}}})
    check("a note of the worker is gone when the camera connects", win.note_label.text() == "")
    # empty frame: no warning in the log
    records = []

    class Catch(logging.Handler):
        def emit(self, record):
            records.append(record)
    h = Catch(level=logging.WARNING)
    logging.getLogger("shoot.ui").addHandler(h)
    win.client.latest_frame = lambda: (2, 0.0, b"")
    win.state = mw.CONNECTED
    win._tick()
    bad = [r for r in records if "decoded" in r.getMessage()]
    check("an empty (0 byte) live frame is skipped without a warning (leftover 11)", not bad, str([r.getMessage() for r in bad]))
    win.client.latest_frame = lambda: (3, 0.0, b"not a jpeg")
    win._tick()
    check("a broken frame with data is still a warning", any("decoded" in r.getMessage() for r in records))
    logging.getLogger("shoot.ui").removeHandler(h)
    # a camera that is lost
    win.client.latest_frame = lambda: None
    win._on_camera_event({"name": "disconnected", "data": {"reason": "events: [-52] No device"}})
    check("camera lost: 'Disconnected - waiting for the camera' and the live image is dimmed", "Disconnected" in win.conn_label.text()
          and win.live_view._dimmed)
    win._on_camera_event({"name": "connected", "data": {"settings": {}}})
    check("camera back: Connected again", win.conn_label.text().startswith("Connected"))
    win.timer.stop()
    win.hide()
    win.client.stop(timeout=1.0)


# ============================================================ C

def check_retries():
    print("\n== C. retries (leftover 13)")
    c = CameraClient.__new__(CameraClient)
    seen = []
    c._cmd = lambda cmd, wait, timeout, **args: seen.append((cmd, args)) or 1
    c.set_setting("iso", "100", wait=False)
    c.set_setting("iso", "200", wait=False, retries=SHORT_RETRIES)
    check("client: retries is only sent when given", "retries" not in seen[0][1] and seen[1][1]["retries"] == SHORT_RETRIES, str(seen))
    check("a short try count is much less than the default 10", SHORT_RETRIES <= 4)
    actual, choices = standard_settings()
    t = [100.0]
    client = FakeClient(actual, choices, lambda: t[0])
    cam = CameraState()
    sync = StateSync(client, cam, clock=lambda: t[0])
    tmp = tempfile.mkdtemp(prefix="shoot_19_c_")
    saver = ShotSaver(Settings(destination=tmp, editor="none"), rescue_folder=Path(tmp) / "rescue")
    control = ControlLogic(client, cam, sync, clock=lambda: t[0], saver=saver)
    sync.on_connected(full_read(actual, choices))
    control.request("shutter", "1/8")
    check("the control box sends its sets with SHORT_RETRIES", getattr(client, "last_retries", None) == SHORT_RETRIES,
          str(getattr(client, "last_retries", None)))


# ============================================================ D

def check_icon():
    print("\n== D. icon and logo")
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication, QLabel
    from app.ui import theme
    from app.ui.sidebar import LOGO_SIZE, SettingsSidebar
    app = QApplication.instance() or QApplication([])
    theme.apply_theme(app)
    logo_img = QImage(str(assets.LOGO))
    check("the sidebar picture (Shoot!) exists with transparent corners", logo_img.width() == 560 and logo_img.pixelColor(0, 0).alpha() == 0
          and logo_img.pixelColor(280, 280).alpha() == 255)
    sizes_ok = True
    for size in assets.ICON_SIZES:
        img = QImage(str(assets.ASSETS / f"shoot-{size}.png"))
        sizes_ok &= (img.width() == size and img.height() == size and img.hasAlphaChannel())
    check("all icon files exist, square, with transparency", sizes_ok)
    img = QImage(str(assets.ASSETS / "shoot-256.png"))
    check("the corners are transparent and the middle is not", img.pixelColor(0, 0).alpha() == 0 and img.pixelColor(128, 128).alpha() == 255)
    check("icon_file picks the next size up", assets.icon_file(100).name == "shoot-128.png" and assets.icon_file(9999).name == "shoot-512.png")
    sb = SettingsSidebar()
    sb.setFixedWidth(340)
    sb.resize(340, 1300)
    sb.show()
    logo = sb.findChild(QLabel, "logo")
    head = [w for w in sb.findChildren(QLabel, "sectionTitle")][0]
    check("the logo is at the top, left-aligned, above the 'Camera' title", logo is not None and head.text() == "Camera"
          and logo.geometry().bottom() < head.geometry().top() and logo.geometry().left() < 20
          and logo.width() == LOGO_SIZE, f"{logo and logo.geometry()} {head.geometry()}")
    check("the logo has a picture", logo.pixmap() is not None and not logo.pixmap().isNull())
    sb.close()
    # every row still fits at the minimum window height
    from app.ui import main_window as mw
    win = mw.MainWindow(settings=Settings(destination=TMP / "d", editor="none"), rescue_folder=TMP / "rescue")
    win.resize(mw.MIN_WIDTH, mw.MIN_HEIGHT)
    win.show()
    app.processEvents()
    rows = [w for w in win.left_panel.findChildren(QLabel, "rowValue")]
    lowest = max(w.mapTo(win.left_panel, w.rect().bottomLeft()).y() for w in rows if w.isVisible())
    check("at the minimum window size the last row of the left sidebar is inside it", lowest < win.left_panel.height(),
          f"{lowest} of {win.left_panel.height()}")
    win.timer.stop()
    win.hide()
    win.client.stop(timeout=1.0)


# ============================================================ E

def run_script(script, cwd, env, args=()):
    return subprocess.run(["bash", str(script), *args], cwd=cwd, env=env, capture_output=True, text=True, timeout=30)


def check_launcher():
    print("\n== E. run.sh")
    check("bash -n run.sh, install.sh and install_desktop.sh", all(subprocess.run(["bash", "-n", str(ROOT / n)]).returncode == 0
          for n in ("run.sh", "install.sh", "install_desktop.sh")))
    stub = TMP / "bin"
    stub.mkdir()
    note = TMP / "notified.txt"
    (stub / "notify-send").write_text(f'#!/bin/sh\necho "$@" >> "{note}"\n')
    (stub / "notify-send").chmod(0o755)
    env = dict(os.environ, PATH=f"{stub}:{os.environ['PATH']}")
    # a copy of the launcher in an empty folder: no .venv
    empty = TMP / "empty"
    empty.mkdir()
    shutil.copy(ROOT / "run.sh", empty / "run.sh")
    r = run_script(empty / "run.sh", empty, env)
    check("no .venv: exit 1, a sentence in the terminal and a desktop message", r.returncode == 1 and ".venv" in r.stderr
          and note.exists() and "cannot start" in note.read_text(), r.stderr)
    # a .venv whose packages cannot be loaded: a Python that always fails
    note.unlink()
    (empty / ".venv" / "bin").mkdir(parents=True)
    (empty / ".venv" / "bin" / "python").write_text("#!/bin/sh\nexit 1\n")
    (empty / ".venv" / "bin" / "python").chmod(0o755)
    r = run_script(empty / "run.sh", empty, env)
    check("packages that cannot be loaded: says so", r.returncode == 1 and "gphoto2 cannot be loaded" in r.stderr, r.stderr)
    # already running: a stand-in process with '-m app.main' on its command line
    note.unlink(missing_ok=True)
    dummy = subprocess.Popen(["python3", "-c", "import time; time.sleep(20)", "-m", "app.main"])
    try:
        time.sleep(0.3)
        # an instance name nobody listens on: a copy the user has open must not be reached by this test
        r = run_script(ROOT / "run.sh", ROOT, dict(env, SHOOT_INSTANCE="shoot-test-nobody"))
        check("already running: no second copy is started, a sentence says why", r.returncode == 1 and "already running" in r.stderr,
              f"{r.returncode} {r.stderr!r}")
    finally:
        dummy.terminate()
        dummy.wait()


# ============================================================ F

def check_installer():
    print("\n== F. install_desktop.sh")
    data = TMP / "xdg"
    env = dict(os.environ, XDG_DATA_HOME=str(data))
    r = run_script(ROOT / "install_desktop.sh", ROOT, env)
    desktop = data / "applications" / "shoot.desktop"
    text = desktop.read_text() if desktop.exists() else ""
    check("installs the menu entry with the right Exec, Icon, no terminal", r.returncode == 0 and f'Exec="{ROOT}/run.sh"' in text
          and "Icon=shoot" in text and "Terminal=false" in text and "Name=Shoot!" in text, r.stderr + text)
    check("six icon sizes are copied", all((data / "icons" / "hicolor" / f"{s}x{s}" / "apps" / "shoot.png").exists() for s in assets.ICON_SIZES))
    if shutil.which("desktop-file-validate"):
        v = subprocess.run(["desktop-file-validate", str(desktop)], capture_output=True, text=True)
        check("desktop-file-validate has nothing to say", v.returncode == 0 and not v.stdout.strip(), v.stdout + v.stderr)
    r = run_script(ROOT / "install_desktop.sh", ROOT, env, ["--remove"])
    check("--remove takes everything out again", r.returncode == 0 and not desktop.exists()
          and not any((data / "icons" / "hicolor").rglob("shoot.png")))


if __name__ == "__main__":
    check_errors()
    check_window()
    check_retries()
    check_icon()
    check_launcher()
    check_installer()
    print(f"\n{sum(RESULTS)} of {len(RESULTS)} passed")
    sys.exit(0 if all(RESULTS) else 1)
