# 1.0
"""The last shot is remembered across restarts (10 December 2026), without the camera.

    .venv/bin/python tests/20_02_last_shot.py
"""

import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.capture import Saved
from app.shotinfo import recall_shot, remember_shot

TMP = Path(tempfile.mkdtemp(prefix="shoot_20_02_"))
DEST, STATE = TMP / "photos", TMP / "config" / "last_shot.json"
results = []


def check(name, ok):
    results.append(bool(ok))
    print("ok  " if ok else "FAIL", name)


def photo(day, name, mtime):
    f = DEST / day / name
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(b"x")
    os.utime(f, (mtime, mtime))
    return f


check("no destination yet: nothing", recall_shot(STATE, DEST) is None)
old = photo("2026-11-09", "a_0001.CR3", 1_000_000)
a = photo("2026-12-10", "b_0001.CR3", 2_000_000)
b = photo("2026-12-10", "b_0002.CR3", 3_000_000)
j = photo("2026-12-10", "b_0002.jpg", 3_000_001)
photo("2026-12-10", ".incoming.CR3", 9_000_000)
got = recall_shot(STATE, DEST)
check("nothing remembered: the newest photo, RAW first with its JPEG", got.main == b and got.files == [b, j])
remember_shot(STATE, Saved([old], old, 1, datetime(2026, 11, 9, 17, 10)))
got = recall_shot(STATE, DEST)
check("the remembered shot, also from a month ago", got.main == old and got.when == datetime(2026, 11, 9, 17, 10))
old.unlink()
check("the remembered photo was deleted: the newest one instead", recall_shot(STATE, DEST).main == b)
STATE.write_text("not json")
check("a damaged memory file does no harm", recall_shot(STATE, DEST).main == b)

print(f"{sum(results)} of {len(results)} passed")
sys.exit(0 if all(results) else 1)
