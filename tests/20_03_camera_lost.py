# 1.0
"""The camera vanishes from USB while the worker is using it (10 December 2026, seen with the R50), without the camera:
the worker must not crash, it must report the loss and connect again.

    timeout 60 .venv/bin/python tests/20_03_camera_lost.py
"""

import queue
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import gphoto2 as gp

from app.camera import _Worker

results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("ok  " if ok else "FAIL"), name, "" if ok else f"({detail})")


class Widget:
    def set_value(self, value):
        pass

    def get_value(self):
        return "x"


class Camera:
    """Answers until `gone` is set; then the live picture and the settings fail as on a vanished USB device. Events
    keep answering "nothing", as in today's log where the live picture noticed the loss first."""

    def __init__(self):
        self.gone = False

    def _check(self):
        if self.gone:
            raise gp.GPhoto2Error(gp.GP_ERROR_IO_USB_FIND)

    def capture_preview(self):
        self._check()
        raise gp.GPhoto2Error(gp.GP_ERROR)        # no picture: the test needs none

    def wait_for_event(self, ms):
        time.sleep(0.001)
        return gp.GP_EVENT_TIMEOUT, None

    def get_single_config(self, name):
        self._check()
        return Widget()

    def set_single_config(self, name, widget):
        self._check()

    def exit(self):
        self._check()


class Slots:
    def write(self, *args):
        return True


def run(command=None, args=None):
    """Start a connected worker with live view, send `command`, pull the camera away. Returns what happened."""
    cmd_q, evt_q = queue.Queue(), queue.Queue()
    worker = _Worker(gp, cmd_q, evt_q, Slots(), {})
    camera = Camera()
    worker.camera, worker.connected, worker.want_connected, worker.live = camera, True, True, True
    reconnects = []
    worker.try_reconnect = lambda: (reconnects.append(1), setattr(worker, "next_reconnect", time.monotonic() + 0.1))
    crash = []

    def body():
        try:
            worker.run()
        except Exception as e:
            crash.append(f"{type(e).__name__}: {e}")

    thread = threading.Thread(target=body, daemon=True)
    thread.start()
    if command:
        cmd_q.put({"id": 1, "cmd": command, "args": args or {}})
        time.sleep(0.3)                             # the command is running
    camera.gone = True
    time.sleep(2.8)                                 # the first reconnect is due 2 s after the loss
    alive = thread.is_alive()
    worker.stopping = True
    thread.join(2)
    messages = []
    while not evt_q.empty():
        messages.append(evt_q.get())
    return {"alive": alive, "crash": crash, "reconnects": len(reconnects),
            "events": [m["name"] for m in messages if m["t"] == "event"],
            "replies": [m for m in messages if m["t"] == "reply"]}


for title, command, args in (("live view", None, None),
                             ("during autofocus", "autofocus", None),
                             ("during an MF shot", "capture", {"path": "/tmp/shoot_20_03.part", "autofocus": False})):
    worker_args = args
    if command == "capture":
        _Worker.exposure_seconds = lambda self: 0.0
    r = run(command, worker_args)
    check(f"{title}: the worker goes on", r["alive"] and not r["crash"], r["crash"])
    check(f"{title}: the loss is reported once", r["events"].count("disconnected") == 1, r["events"])
    check(f"{title}: it tries to connect again", r["reconnects"] >= 1, r["reconnects"])
    if command:
        reply = r["replies"][0] if r["replies"] else None
        error = (reply or {}).get("error") or ""
        check(f"{title}: the command answers with a plain error",
              reply and not reply["ok"] and "NoneType" not in error, reply)

def late_camera():
    """The camera is not ready when the program starts: the first connect fails, the worker connects by itself later."""
    worker = _Worker(gp, queue.Queue(), queue.Queue(), Slots(), {})
    tries_left = [1]

    def open_camera(tries=4):
        if tries_left[0]:
            tries_left[0] = 0
            raise gp.GPhoto2Error(gp.GP_ERROR_MODEL_NOT_FOUND)
        worker.camera = Camera()
        worker.camera.get_abilities = lambda: type("Abilities", (), {"model": "Canon EOS R5m2"})()

    worker.open_camera = open_camera
    worker.clean_state = worker.configure = worker.remember_values = lambda *a, **k: None
    worker.read_all = lambda: {}
    folder = Path(tempfile.mkdtemp(prefix="shoot_20_03_"))
    try:
        worker.cmd_connect(live_view=False, download_folder=str(folder / "photos"), rescue_folder=str(folder / "rescue"),
                           fps=15)
    except gp.GPhoto2Error:
        pass
    worker.try_reconnect()
    check("camera late at the start: connected, and the folders are known", worker.connected
          and worker.download_folder == str(folder / "photos") and worker.rescue_folder == str(folder / "rescue"),
          (worker.connected, worker.download_folder, worker.rescue_folder))
    check("camera late at the start: the frame rate limit stays", abs(worker.min_interval - 1 / 15) < 1e-6,
          worker.min_interval)

    worker.download_folder = None
    worker.queue_camera_file("/", "capt0000.cr3")
    check("a camera photo with no folder yet is remembered, not forgotten", ("/", "capt0000.cr3") in worker.kept,
          worker.kept)


late_camera()
print(f"{sum(results)} of {len(results)}")
sys.exit(0 if all(results) else 1)
