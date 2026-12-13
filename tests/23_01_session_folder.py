# 1.0
"""The session folder: photos, .sht files and exports in one folder; the Default Folder otherwise; the notice at the start.

QT_QPA_PLATFORM=offscreen .venv/bin/python -I tests/23_01_session_folder.py
"""

import os
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QLabel                          # noqa: E402

from app import settings as st                                              # noqa: E402
from app.capture import ShotSaver                                           # noqa: E402
from app.editor import export                                               # noqa: E402
from app.settings import Settings                                           # noqa: E402

RESULTS = []
TMP = Path(tempfile.mkdtemp(prefix="shoot_23_01_"))
SHOTS = HERE / "output"


def check(name, ok, detail=""):
    ok = bool(ok)
    RESULTS.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"   [{detail}]" if detail and not ok else ""), flush=True)


def take(saver):
    shot = saver.begin()
    shot.temp.write_bytes(b"raw")
    return saver.finish(shot, {"files": [{"path": str(shot.temp), "ext": ".CR3", "rescued": False}]})


def main():
    default, session = TMP / "Canon RAW", TMP / "Portraits"
    session.mkdir()
    cfg = TMP / "cfg" / "settings.json"

    print("== settings and saving")
    s = st.load(cfg)
    s.destination, s.editor = default, "none"
    saver = ShotSaver(s, rescue_folder=TMP / "rescue")
    first = take(saver)
    check("no session folder: a folder per day in the Default Folder",
          first.main.parent == default / f"{datetime.now():%Y-%m-%d}", str(first.main))
    s.set_session(str(session))
    saver.reconfigure()
    a, b = take(saver), take(saver)
    check("session folder: the photos go straight into it, numbered on", a.main.parent == session == b.main.parent
          and (a.counter, b.counter) == (1, 2), f"{a.main} {b.main}")
    check("save", st.save(s, cfg) == "")
    r = st.load(cfg)
    check("remembered at the next start", r.in_session and r.shot_folder == session and not r.problems, str(r.problems))
    away = TMP / "gone"
    session.rename(away)
    r = st.load(cfg)
    check("a session folder that is not there: the Default Folder, the choice is kept",
          not r.in_session and r.session_missing and r.shot_folder == r.destination and r.session_folder == str(session))
    away.rename(session)
    options = export.clean_options({"beside": True, "folder": ""})
    check("exports of a session photo lie beside it", export.folder_for(a.main, options) == session
          and export.folder_for(a.main, export.clean_options({})) == session / "export")
    check("the .sht keeps that", export.clean_options(options).get("beside") is True)

    print("\n== the window")
    app = QApplication.instance() or QApplication([])
    from app.ui import theme
    from app.ui import main_window as mw
    theme.apply_theme(app)
    win = mw.MainWindow(settings=Settings(destination=default, editor="none", path=cfg),
                        rescue_folder=TMP / "rescue")
    win.resize(mw.MIN_WIDTH, mw.MIN_HEIGHT)
    win.show()
    app.processEvents()
    left = win.left_panel
    check("without a session: the default folder's name, no Default button",
          left.session_name.text() == "Canon RAW  (default)" and not left.session_default.isVisible(), left.session_name.text())
    win.show_session_notice()
    app.processEvents()
    n = win.session_notice
    check("the notice names the default folder", n.isVisible() and n.isModal() and n.folder.text() == "Canon RAW"
          and "default" in n.heading.text())
    win._ask_session_folder = lambda: str(session)
    n.change_button.click()
    app.processEvents()
    check("Change in the notice: it shows the new folder", n.folder.text() == session.name
          and n.heading.text() == "Current session folder", n.folder.text())
    check("the sidebar, the saver and the worker follow", left.session_name.text() == session.name
          and left.session_default.isVisible() and win.saver.namer.day_folder(datetime.now()) == session
          and win.client.session["download_folder"] == str(session))
    check("written to the file", st.load(cfg).session_folder == str(session))
    check("the count is that of the session", win.right_panel._names["today"].text() == "Shots in session"
          and win.right_panel._values["today"].text() == "2", win.right_panel._values["today"].text())
    n.grab().save(str(SHOTS / "23_session_notice.png"))
    n.ok_button.click()
    app.processEvents()
    win.grab().save(str(SHOTS / "23_session_window.png"))
    rows = [w for w in left.findChildren(QLabel, "rowValue") if w.isVisible()]
    lowest = max(w.mapTo(left, w.rect().bottomLeft()).y() for w in rows)
    check("at the smallest window everything is inside the left sidebar", lowest < left.height()
          and left.minimumSizeHint().height() <= left.height(), f"{lowest} {left.minimumSizeHint().height()} {left.height()}")
    left.session_default.click()
    app.processEvents()
    check("Default: back to the Default Folder", not win.settings.in_session and st.load(cfg).session_folder == ""
          and win.client.session["download_folder"] == str(default)
          and win.right_panel._names["today"].text() == "Shots today")
    win.timer.stop()
    win.hide()
    win.client.stop(timeout=1.0)
    shutil.rmtree(TMP)
    print(f"\n{sum(RESULTS)}/{len(RESULTS)} passed")
    return 0 if all(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
