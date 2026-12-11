# 1.1
"""Shoot Phase 5, Step 3: checks of saving and hand-off without a camera (fake client, fake clock, fake editor).

Covers: settings (missing, broken, bad values), names and counters (first shot, continuing after a restart and from files
already in the folder, a new day, midnight, never overwriting), the temporary name and the rename, bytes saved equal
bytes received, an unwritable destination (rescue folder, warning until the next good save, nothing deleted when
everything fails), two files for one shot, a late JPEG joining the shot, the camera's shutter button, the hand-off rules
with a small fake editor (exit 0, exit 1 with the darktable message, exit 1 without it, another exit code, still
running, command not found, none), shots while the editor is starting, and the whole path through ControlLogic.

    .venv/bin/python -I tests/15_01_capture_fake.py          (writes only into a temporary folder)
"""

import json
import os
import shlex
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from fake_client import FakeClient, full_read, standard_settings             # noqa: E402

from app.camstate import CameraState, StateSync                               # noqa: E402
from app.capture import ShotNamer, ShotSaver, SaveError, _move_no_overwrite   # noqa: E402
from app.control import ControlLogic                                          # noqa: E402
from app.handoff import HandOff                                               # noqa: E402
from app.settings import DEFAULTS, Settings, load                             # noqa: E402

RESULTS = []
TMP = Path(tempfile.mkdtemp(prefix="shoot_15_01_"))
EDITOR = f"{shlex.quote(sys.executable)} {shlex.quote(str(HERE / 'fake_editor.py'))}"


def check(name, ok, detail=""):
    ok = bool(ok)
    RESULTS.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"   [{detail}]" if detail and not ok else ""), flush=True)


def new_dir(name):
    d = TMP / name
    d.mkdir(parents=True, exist_ok=True)
    return d


class Clock:
    now = datetime(2026, 12, 8, 10, 35, 12)


MONO = [100.0]


def clock():
    return Clock.now


def mono():
    return MONO[0]


class StubHand:
    """Records what the saver submits."""

    def __init__(self):
        self.submitted = []

    def submit(self, path):
        self.submitted.append(Path(path))


def make_saver(dest, rescue, hand=None, editor="none"):
    return ShotSaver(Settings(destination=dest, editor=editor), handoff=hand, clock=clock,
                     rescue_folder=rescue, mono=mono)


def write_temp(shot, files):
    """What the worker does: the first file at shot.temp, the others next to it. Returns the capture reply."""
    entries = []
    for i, (ext, data) in enumerate(files):
        target = shot.temp if i == 0 else shot.temp.with_name(f"{shot.temp.stem}_{i}{shot.temp.suffix}")
        target.write_bytes(data)
        entries.append({"path": str(target), "name": f"capt000{i}{ext.lower()}", "ext": ext, "size": len(data),
                        "rescued": False})
    return {"path": entries[0]["path"], "files": entries}


def do_shot(saver, files=((".CR3", b"RAW-DATA" * 100),)):
    shot = saver.begin()
    reply = write_temp(shot, files)
    return saver.finish(shot, reply), shot


def camera_event(dest, files, source="camera"):
    """The new_file event of the worker: files already written under temporary names in the destination."""
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    entries = []
    for i, (ext, data) in enumerate(files):
        p = dest / f".incoming_cam_{time.time_ns()}_{i}.part"
        p.write_bytes(data)
        entries.append({"path": str(p), "name": f"capt{i}{ext.lower()}", "ext": ext, "size": len(data), "rescued": False})
    return {"files": entries, "path": entries[0]["path"], "source": source, "shot_time": Clock.now.timestamp()}


# ------------------------------------------------------------------------------------------ the checks

def check_settings():
    d = new_dir("settings")
    p = d / "cfg" / "settings.json"
    s = load(p)
    check("settings: a missing file gives the defaults",
          s.destination == Path("~/Pictures/Canon RAW").expanduser() and s.editor == "/usr/bin/darktable"
          and s.open_after_shot is True and not s.problems)
    check("settings: the defaults are written to the file", p.exists() and json.loads(p.read_text()) == DEFAULTS)
    p.write_text('{"destination": "~/x/Photos", "editor": "none", "open_after_shot": false}')
    s = load(p)
    check("settings: values are read, ~ is expanded, 'none' means no editor",
          s.destination == Path("~/x/Photos").expanduser() and s.editor_argv is None and not s.hands_off)
    bad = "{ this is not json"
    p.write_text(bad)
    s = load(p)
    check("settings: a broken file gives the defaults, is reported, and is left as it is",
          s.editor == "/usr/bin/darktable" and s.problems and p.read_text() == bad)
    p.write_text('[1, 2]')
    s = load(p)
    check("settings: a JSON list instead of an object gives the defaults", s.editor == "/usr/bin/darktable" and s.problems)
    p.write_text('{"destination": 5, "editor": "", "open_after_shot": "yes"}')
    s = load(p)
    check("settings: three bad values fall back to their defaults, three problems",
          s.destination == Path("~/Pictures/Canon RAW").expanduser() and s.editor == "/usr/bin/darktable"
          and s.open_after_shot is True and len(s.problems) == 3, str(s.problems))
    p.write_text('{"editor": "/usr/bin/ART -x", "open_after_shot": true}')
    s = load(p)
    check("settings: a missing key falls back, an editor with an argument is split",
          s.editor_argv == ["/usr/bin/ART", "-x"] and s.destination == Path("~/Pictures/Canon RAW").expanduser()
          and len(s.problems) == 1)


def check_names():
    dest = new_dir("names") / "Canon RAW"                         # does not exist yet
    rescue = new_dir("rescue_names")
    Clock.now = datetime(2026, 12, 8, 10, 35, 12)
    saver = make_saver(dest, rescue)
    data1 = os.urandom(3_000_000)
    shot = saver.begin()
    check("begin: the destination folder is made, the temporary file has a hidden .part name in it",
          dest.is_dir() and shot.temp.parent == dest and shot.temp.name.startswith(".incoming_")
          and shot.temp.name.endswith(".part"))
    reply = write_temp(shot, [(".CR3", data1)])
    day = dest / "2026-12-08"
    check("before the rename the final name does not exist (nothing half-written is ever visible)", not day.exists())
    a = saver.finish(shot, reply)
    check("first shot: today's folder and the name 20261208_103512_0001.CR3",
          a.main == day / "20261208_103512_0001.CR3" and a.counter == 1 and a.raw == a.main, str(a.main))
    check("the saved bytes equal the received bytes (3 MB)", a.main.read_bytes() == data1)
    check("no temporary file is left", not list(dest.glob(".incoming_*")) and not list(day.glob("*.part")))
    Clock.now += timedelta(seconds=5)
    b, _ = do_shot(saver)
    check("second shot: counter 0002 and the time of that shot", b.main.name == "20261208_103517_0002.CR3", b.main.name)
    saver2 = make_saver(dest, rescue)                              # the app was restarted
    c, _ = do_shot(saver2)
    check("after a restart the counter continues (0003)", c.main.name.endswith("_0003.CR3"), c.main.name)
    (day / "20261208_090000_0007.CR3").write_bytes(b"old")
    saver3 = make_saver(dest, rescue)
    d, _ = do_shot(saver3)
    check("the counter continues from the highest one already in the folder (0008)", d.main.name.endswith("_0008.CR3"),
          d.main.name)
    Clock.now = datetime(2026, 12, 8, 23, 59, 58)
    e, _ = do_shot(saver3)
    Clock.now = datetime(2026, 12, 9, 0, 0, 2)
    f, _ = do_shot(saver3)
    check("a shot just before midnight stays in the old day, the next one starts the new day at 0001",
          e.main.parent.name == "2026-12-08" and e.main.name.endswith("_0009.CR3")
          and f.main == dest / "2026-12-09" / "20261209_000002_0001.CR3", f"{e.main} {f.main}")
    # never overwritten
    x = dest / ".incoming_manual.part"
    x.write_bytes(b"new data")
    namer = ShotNamer(dest)
    counter, finals = namer.place([x], [".CR3"], datetime(2026, 12, 8, 10, 35, 12), counter=1)
    check("a name that exists is never overwritten, the counter goes up",
          finals[0].name == "20261208_103512_0002.CR3" and counter == 2
          and (day / "20261208_103512_0001.CR3").read_bytes() == data1 and finals[0].read_bytes() == b"new data")
    y = dest / ".incoming_second.part"
    y.write_bytes(b"other")
    try:
        _move_no_overwrite(y, finals[0])
        refused = False
    except FileExistsError:
        refused = True
    check("moving onto an existing name is refused and the source stays", refused and y.exists()
          and finals[0].read_bytes() == b"new data")
    # old temporary files of a killed worker
    old = dest / ".incoming_old.part"
    old.write_bytes(b"x")
    two_days = time.time() - 2 * 24 * 3600
    os.utime(old, (two_days, two_days))
    fresh = dest / ".incoming_fresh.part"
    fresh.write_bytes(b"x")
    make_saver(dest, rescue)
    check("clean-up removes a temporary file older than a day and keeps a fresh one", not old.exists() and fresh.exists())


def check_failures():
    if os.geteuid() == 0:
        print("SKIP  unwritable folder checks (running as root)")
        return
    dest = new_dir("unwritable") / "Canon RAW"
    rescue = new_dir("rescue_unwritable")
    Clock.now = datetime(2026, 12, 8, 10, 35, 12)
    saver = make_saver(dest, rescue)
    warnings = []
    saver.on_warning = warnings.append
    data = b"IMPORTANT" * 500
    shot = saver.begin()
    reply = write_temp(shot, [(".CR3", data)])
    os.chmod(dest, 0o555)
    try:
        saved = saver.finish(shot, reply)
        ok = saved.rescued and str(saved.main).startswith(str(rescue)) and saved.main.read_bytes() == data
    finally:
        os.chmod(dest, 0o755)
    check("destination not writable: the photo is saved in the rescue folder, nothing lost", ok)
    check("... with a warning that stays", saver.warning and warnings and warnings[-1] == saver.warning, str(warnings))
    for stray in dest.glob(".incoming_*"):
        stray.unlink()
    good, _ = do_shot(saver)
    check("the next good save clears the warning", saver.warning == "" and warnings[-1] == "" and not good.rescued)
    # both folders fail
    shot = saver.begin()
    reply = write_temp(shot, [(".CR3", data)])
    locked = [dest, rescue] + [d for d in (dest / "2026-12-08", rescue / "2026-12-08") if d.exists()]
    for d in locked:
        os.chmod(d, 0o555)
    try:
        try:
            saver.finish(shot, reply)
            raised = False
        except SaveError:
            raised = True
    finally:
        for d in locked:
            os.chmod(d, 0o755)
    check("both folders fail: SaveError, the temporary file keeps the only copy, the warning says where",
          raised and shot.temp.exists() and shot.temp.read_bytes() == data and str(shot.temp) in saver.warning,
          saver.warning)
    # a missing file (the worker's reply is wrong)
    shot = saver.begin()
    try:
        saver.finish(shot, {"path": str(shot.temp), "files": [{"path": str(shot.temp), "ext": ".CR3"}]})
        raised = False
    except SaveError:
        raised = True
    check("a file that is not there is an error, not a crash", raised)


def check_two_files():
    dest = new_dir("two") / "Canon RAW"
    rescue = new_dir("rescue_two")
    Clock.now = datetime(2026, 12, 8, 10, 35, 12)
    hand = StubHand()
    saver = make_saver(dest, rescue, hand, editor=EDITOR)
    saved, _ = do_shot(saver, [(".CR3", b"raw" * 100), (".JPG", b"jpeg" * 100)])
    names = sorted(f.name for f in saved.files)
    check("two files of one shot: same name and counter, own extensions",
          names == ["20261208_103512_0001.CR3", "20261208_103512_0001.JPG"], str(names))
    check("only the RAW goes to the editor", hand.submitted == [saved.raw] and saved.raw.suffix == ".CR3")
    check("the status text names the other file", "(+ .JPG)" in saved.label, saved.label)
    Clock.now += timedelta(seconds=20)
    jpg_only, _ = do_shot(saver, [(".JPG", b"only jpeg")])
    check("a JPEG-only shot is saved but not handed to the editor", jpg_only.raw is None and len(hand.submitted) == 1
          and jpg_only.main.suffix == ".JPG")
    # a late JPEG after a RAW alone
    Clock.now += timedelta(seconds=20)
    MONO[0] = 1000.0
    raw, _ = do_shot(saver)
    MONO[0] = 1001.0
    late = saver.camera_files(camera_event(dest, [(".JPG", b"late jpeg")]))
    check("a late JPEG within 3 s joins the shot of the RAW (same name, own extension)",
          late.main.stem == raw.main.stem and late.main.suffix == ".JPG" and late.counter == raw.counter, str(late.main))
    MONO[0] = 1010.0
    later = saver.camera_files(camera_event(dest, [(".JPG", b"much later")]))
    check("a JPEG 10 s later is a shot of its own", later.counter == raw.counter + 1, str(later.counter))
    Clock.now += timedelta(seconds=30)
    MONO[0] = 1100.0
    raw2, _ = do_shot(saver)
    MONO[0] = 1101.0
    raw3 = saver.camera_files(camera_event(dest, [(".CR3", b"another raw")]))
    check("a RAW from the camera's button never joins a shot", raw3.counter == raw2.counter + 1)
    check("the camera's shutter button: saved with the same naming, the RAW goes to the editor",
          raw3.raw is not None and raw3.source == "camera" and hand.submitted[-1] == raw3.raw)


def run_editor(mode, files, editor=EDITOR, watch=5.0, open_after=True):
    os.environ["FAKE_EDITOR_MODE"] = mode
    log = TMP / f"editor_{mode}.log"
    if log.exists():
        log.unlink()
    os.environ["FAKE_EDITOR_LOG"] = str(log)
    h = HandOff(Settings(destination=TMP, editor=editor, open_after_shot=open_after), watch_seconds=watch)
    t0 = time.monotonic()
    queued = [h.submit(f) for f in files]
    while h.pending and time.monotonic() - t0 < 30:
        h.tick()
        time.sleep(0.02)
    return h, time.monotonic() - t0, queued, log


def check_handoff():
    f = TMP / "20261208_103512_0001.CR3"
    f.write_bytes(b"x")
    h, secs, _, _ = run_editor("ok", [f])
    check("hand-off: exit 0 is success", h.results and h.results[0][0] is True and "opened" in h.results[0][1], str(h.results))
    h, secs, _, _ = run_editor("running", [f])
    check("hand-off: exit 1 with the 'running instance' message is success",
          h.results and h.results[0][0] is True and "running" in h.results[0][1], str(h.results))
    h, secs, _, _ = run_editor("fail1", [f])
    check("hand-off: exit 1 without that message is an error with the output in the text",
          h.results and h.results[0][0] is False and "exit code 1" in h.results[0][1] and "boom" in h.results[0][1],
          str(h.results))
    h, secs, _, _ = run_editor("fail3", [f])
    check("hand-off: another exit code is an error", h.results and h.results[0][0] is False
          and "exit code 3" in h.results[0][1], str(h.results))
    h, secs, _, _ = run_editor("stay", [f], watch=1.0)
    check("hand-off: still running after the watch time is success, and the app did not wait for the end",
          h.results and h.results[0][0] is True and "started" in h.results[0][1] and 0.9 <= secs < 3.0,
          f"{h.results} {secs:.2f}")
    h, secs, _, _ = run_editor("ok", [f], editor="/nonexistent/editor")
    check("hand-off: a command that does not exist is an error at once",
          h.results and h.results[0][0] is False and "not found" in h.results[0][1] and secs < 1.0, str(h.results))
    h, secs, queued, log = run_editor("ok", [f], editor="none")
    check("hand-off: editor 'none' only saves, nothing is started", queued == [False] and not h.results
          and not log.exists())
    h, secs, queued, log = run_editor("ok", [f], open_after=False)
    check("hand-off: 'open after every shot' off only saves", queued == [False] and not h.results and not log.exists())
    # results reach the callback
    got = []
    os.environ["FAKE_EDITOR_MODE"] = "fail3"
    h = HandOff(Settings(destination=TMP, editor=EDITOR), watch_seconds=2.0)
    h.on_result = lambda ok, text, path: got.append((ok, path.name))
    h.submit(f)
    t0 = time.monotonic()
    while h.pending and time.monotonic() - t0 < 10:
        h.tick()
        time.sleep(0.02)
    check("hand-off: the result is given to the callback with the file name", got == [(False, f.name)], str(got))


def check_starting():
    files = []
    for n in range(3):
        p = TMP / f"start_{n}.CR3"
        p.write_bytes(b"x")
        files.append(p)
    h, secs, _, log = run_editor("start", files)
    lines = [ln.split() for ln in log.read_text().splitlines()]
    starts = [(float(t), name) for what, t, name in lines if what == "start"]
    ends = [(float(t), name) for what, t, name in lines if what == "end"]
    check("shots while the editor starts: all three are opened, in order",
          [n for _, n in starts] == ["start_0.CR3", "start_1.CR3", "start_2.CR3"], str(starts))
    check("... one at a time: each call starts only after the one before has ended",
          len(starts) == 3 and all(starts[i + 1][0] >= ends[i][0] - 0.05 for i in range(2)), f"{starts} {ends}")
    check("... and every one has a good result", len(h.results) == 3 and all(r[0] for r in h.results), str(h.results))


class Rig2:
    """ControlLogic with the fake client and a real saver, as the window wires them."""

    def __init__(self, name):
        self.t = [100.0]
        actual, choices = standard_settings()
        self.client = FakeClient(actual, choices, lambda: self.t[0])
        self.cam = CameraState()
        self.sync = StateSync(self.client, self.cam, clock=lambda: self.t[0])
        base = new_dir(name)
        self.dest = base / "photos"
        self.rescue = base / "rescue"
        self.client.session["download_folder"] = str(self.dest)
        self.hand = StubHand()
        self.saver = ShotSaver(Settings(destination=self.dest, editor=EDITOR), handoff=self.hand, rescue_folder=self.rescue)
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

    def photos(self):
        return sorted(p.name for p in self.dest.rglob("*") if p.is_file() and not p.name.startswith("."))


def check_control():
    r = Rig2("control")
    r.control.shoot()
    r.advance(0.05)
    check("SHOOT through ControlLogic: saved under its final name, the label has the full name",
          len(r.files) == 1 and Path(r.files[0]).name.endswith("_0001.CR3")
          and any(t == f"Saved {Path(r.files[0]).name}" for t, _ in r.messages), str(r.messages))
    check("... the RAW went to the editor and the fake camera's memory is empty",
          r.hand.submitted == [Path(r.files[0])] and r.client.ram == [], f"{r.hand.submitted} {r.client.ram}")
    r.control.shoot()
    r.advance(0.05)
    check("a second shot gets the next counter", Path(r.files[1]).name.endswith("_0002.CR3"))
    r.client.shot_files = [(".CR3", None), (".JPG", None)]
    r.control.shoot()
    r.advance(0.05)
    check("two files for one shot: both saved with one name, only the RAW to the editor, memory empty",
          len(r.photos()) == 4 and r.photos()[-1].endswith("_0003.JPG") and r.hand.submitted[-1].suffix == ".CR3"
          and r.client.ram == [] and any("(+ .JPG)" in t for t, _ in r.messages), str(r.photos()))
    r.client.shot_files = [(".CR3", None)]
    ev = r.client.announce()
    saved = r.saver.camera_files(ev)
    check("the camera's own shutter button through the same saver: next counter, no .part left, memory empty",
          saved.main.name.endswith("_0004.CR3") and saved.main.exists() and not list(r.dest.glob(".incoming_*"))
          and r.client.ram == [])
    # saving fails: the image stays in the camera
    before = len(r.photos())
    r.client.dest_fails = True
    r.control.shoot()
    r.advance(0.05)
    check("write failure without a rescue folder: no photo, a clear warning, the image stays in the camera memory",
          len(r.photos()) == before and any("NOT saved" in t for t in r.warnings())
          and r.saver.warning and len(r.client.ram) == 1 and r.control.can_shoot(), f"{r.messages[-2:]} {r.client.ram}")
    r.client.dest_fails = False
    r.control.shoot()
    r.advance(0.05)
    check("the next good save clears the saving warning", r.saver.warning == "" and len(r.photos()) == before + 1)
    # rescue folder (the image kept by the failure above is still in the fake camera's memory: it is not counted)
    kept_before = len(r.client.ram)
    r.client.dest_fails = True
    r.client.rescue_dir = r.rescue
    r.control.shoot()
    r.advance(0.05)
    check("destination failure with a rescue folder: saved there, warning kept, nothing more left in the camera",
          r.saver.warning and any(p.is_file() for p in r.rescue.glob("*")) and len(r.client.ram) == kept_before
          and r.files and Path(r.files[-1]).parent == r.rescue, f"{r.files[-1:]}")
    r.client.dest_fails = False
    r.client.rescue_dir = None
    r.control.shoot()
    r.advance(0.05)
    check("... and the next good save clears it", r.saver.warning == "")


def main():
    check_settings()
    check_names()
    check_failures()
    check_two_files()
    check_handoff()
    check_starting()
    check_control()
    print(f"\n{sum(RESULTS)} of {len(RESULTS)} passed   (files in {TMP})")
    return 0 if all(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
