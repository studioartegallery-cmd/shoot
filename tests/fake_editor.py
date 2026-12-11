# 1.0
"""A fake editor for the Phase 5 hand-off checks. Called like darktable:  python fake_editor.py FILE

What it does is chosen with the environment variable FAKE_EDITOR_MODE:
    ok        exit 0 at once
    running   print darktable's "already running" message and exit 1 (counts as success)
    fail1     print "boom" and exit 1 (an error)
    fail3     exit 3 (an error)
    stay      keep running for 8 seconds (the editor "has started"), then exit 0
    start     take 1.2 seconds to start, then exit 0 (for the shots-while-starting check)
If FAKE_EDITOR_LOG is set, a line "start <time> <file>" and a line "end <time> <file>" are appended to that file.
"""

import os
import sys
import time

MODE = os.environ.get("FAKE_EDITOR_MODE", "ok")
LOG = os.environ.get("FAKE_EDITOR_LOG")
FILE = sys.argv[-1] if len(sys.argv) > 1 else "-"


def log(what):
    if LOG:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(f"{what} {time.time():.3f} {os.path.basename(FILE)}\n")


log("start")
code = 0
if MODE == "running":
    print("[init] trying to open the images in the running instance")
    code = 1
elif MODE == "fail1":
    print("boom")
    code = 1
elif MODE == "fail3":
    code = 3
elif MODE == "stay":
    time.sleep(8.0)
elif MODE == "start":
    time.sleep(1.2)
log("end")
sys.exit(code)
