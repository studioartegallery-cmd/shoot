# 1.1
"""Shared by the editor tests (30_xx): the checks, copies of RAW files (the originals are only read), waiting for Qt."""

import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

RAW_FOLDER = Path.home() / "Pictures" / "Canon RAW"
# names of two photos to test with (R5 Mark II, R50); any CR3 is used when they are not set or not there
R5, R50 = os.environ.get("SHOOT_TEST_R5", "R5.CR3"), os.environ.get("SHOOT_TEST_R50", "R50.CR3")
RESULTS = []


def check(name, ok, detail=""):
    ok = bool(ok)
    RESULTS.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"   [{detail}]" if detail and not ok else ""), flush=True)


def finish():
    print(f"\n{sum(RESULTS)} of {len(RESULTS)} passed")
    sys.exit(0 if all(RESULTS) else 1)


def temp_folder(name):
    return Path(tempfile.mkdtemp(prefix=f"shoot_{name}_"))


def raw_copy(folder, name=R5, as_name=None):
    """A copy of one of the photos (any CR3 if that one is gone)."""
    found = sorted(RAW_FOLDER.rglob(name)) or sorted(RAW_FOLDER.rglob("*.CR3"))
    if not found:
        sys.exit(f"no CR3 file under {RAW_FOLDER}: this test needs one")
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / (as_name or found[0].name)
    shutil.copy2(found[0], target)
    return target


def qt():
    from PySide6.QtWidgets import QApplication

    from app.ui import theme
    app = QApplication.instance()
    if app is None:                     # once only: styling again costs ~50 ms and would spoil the speed measurements
        app = QApplication([])
        theme.apply_theme(app)
    return app


def pump(cond=None, timeout=30.0, settle=0.0):
    """Run Qt until cond() is true (or the time is over), then `settle` seconds more. Returns cond()."""
    app = qt()
    end = time.monotonic() + (timeout if cond else 0)
    while time.monotonic() < end and not cond():
        app.processEvents()
        time.sleep(0.002)
    end = time.monotonic() + settle
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.005)
    app.processEvents()
    return bool(cond()) if cond else True


def idle(view, settle=0.15):
    """Wait until the editor's render thread has nothing left to do."""
    w = view.worker
    pump(lambda: not w._pending and w._open is None and not view.opening, settle=settle)
