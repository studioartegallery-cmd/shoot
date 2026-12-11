# 1.1
"""Opening a photo in darktable, with stand-ins for darktable and KDE (nothing real is started).

    timeout 60 .venv/bin/python tests/22_01_darktable_open.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import darktable
from app.handoff import HandOff
from app.settings import Settings

results = []


def check(name, ok, detail=""):
    results.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + ("" if ok else f"   [{detail}]"))


class Done:
    def __init__(self, code):
        self.code = code

    def poll(self):
        return self.code


def run(running, on_request, answer="i 7", editor="/usr/bin/darktable"):
    started, raised = [], []

    def popen(argv, stdout, **kwargs):
        started.append(argv)
        stdout.write(answer.encode())
        return Done(0)

    h = HandOff(Settings(destination="/tmp", editor=editor, open_after_shot=True), popen=popen,
                is_running=lambda: running, raise_window=lambda: raised.append(True))
    (h.open_now if on_request else h.submit)("/photos/a.CR3")
    h.tick()
    h.tick()
    return started[0], bool(raised), h.results[0][0]


argv, raised, ok = run(running=True, on_request=True)
check("Open, darktable running: no second copy, the window comes to the front",
      argv == darktable.open_argv("/photos/a.CR3") and raised and ok, (argv, raised, ok))
argv, raised, ok = run(running=False, on_request=True)
check("Open, darktable closed: it is started", argv == ["/usr/bin/darktable", "/photos/a.CR3"] and raised and ok, argv)
argv, raised, ok = run(running=True, on_request=False)
check("after a shot: the photo is passed on, the app stays in front",
      argv == darktable.open_argv("/photos/a.CR3") and not raised and ok, (argv, raised, ok))
argv, raised, ok = run(running=True, on_request=True, answer="i 0")
check("darktable cannot open the file: reported as an error", not ok and not raised, (raised, ok))
odd = 'a "b" \\c.CR3'
check("a file name with quotes stays one Lua string", darktable.lua_text(odd) == '"a \\"b\\" \\\\c.CR3"',
      darktable.lua_text(odd))
argv, raised, ok = run(running=True, on_request=True, editor="rawtherapee")
check("another editor: started as before", argv == ["rawtherapee", "/photos/a.CR3"] and not raised, (argv, raised))

print(f"{sum(results)} of {len(results)}")
sys.exit(0 if all(results) else 1)
