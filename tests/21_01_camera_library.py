# 1.3
"""The camera library (app/cameras.lib), without a camera: what the worker really sends to each model over a whole
session (connect, live view, 1:1, move the AF point, Fit, autofocus, live view off and on, disconnect).

    timeout 60 .venv/bin/python tests/21_01_camera_library.py
"""

import queue
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import gphoto2 as gp


class Widget:
    def __init__(self, value="x"):
        self.value = value

    def set_value(self, value):
        self.value = value

    def get_value(self):
        return self.value


class Camera:
    """Records every setting written to it."""

    def __init__(self, model):
        self.model, self.writes = model, []

    def get_abilities(self):
        return type("Abilities", (), {"model": self.model})()

    def get_single_config(self, name):
        return Widget("TFT" if name == "output" else "x")

    def set_single_config(self, name, widget):
        self.writes.append((name, widget.value))

    def capture_preview(self):
        return type("File", (), {"get_data_and_size": lambda self: b"jpeg"})()

    def wait_for_event(self, ms):
        return gp.GP_EVENT_TIMEOUT, None

    def exit(self):
        pass


class Slots:
    def write(self, *args):
        return True


def session(worker_class, model):
    """What a session writes to the camera, and the answers to the zoom and position commands."""
    camera = Camera(model)
    worker = worker_class(gp, queue.Queue(), queue.Queue(), Slots(), {})
    worker.open_camera = lambda tries=4: setattr(worker, "camera", camera)
    worker.read_all = lambda: {}
    answers = []

    def command(name, **args):
        before = worker.evt_q.qsize()
        worker.handle({"id": 1, "cmd": name, "args": args})
        replies = [m for m in list(worker.evt_q.queue)[before:] if m["t"] == "reply"]
        answers.append((name, replies[0]["ok"]))

    command("connect", live_view=True, position=(4096, 2732))
    command("set_position", x=1000, y=900, window=True)
    command("set_magnification", on=True)
    command("set_position", x=1100, y=950, window=True)
    command("set_magnification", on=False)
    command("set_position", x=3000, y=2000)
    command("manual_focus", direction="near", size=2)
    command("set_magnification", on=True)
    command("live_view", on=False)
    command("live_view", on=True)
    command("disconnect")
    return camera.writes, dict(answers), worker


def main():
    from app.camera import _Worker
    results = []

    def check(name, ok, detail=""):
        results.append(bool(ok))
        print(("ok  " if ok else "FAIL"), name, "" if ok else f"({detail})")

    writes, answers, _ = session(_Worker, "Canon EOS 5Rm2")
    zoom = [v for n, v in writes if n == "eoszoom"]
    places = [v for n, v in writes if n == "eoszoomposition"]
    check("R5 Mark II: magnifies with '6' and goes back with '1'", set(zoom) == {"1", "6"}, zoom)
    check("R5 Mark II: the AF point is sent, and put back to 4096,2732 at the end",
          "3000,2000" in places and places[-1] == "4096,2732", places)

    for model in ("Canon EOS R50", "Canon EOS Something Else"):
        writes, answers, worker = session(_Worker, model)
        zoom = {v for n, v in writes if n == "eoszoom"}
        places = [v for n, v in writes if n == "eoszoomposition"]
        if model == "Canon EOS R50":
            check(f"{model}: magnifies with '5', never with the R5's '6'", zoom == {"1", "5"}, zoom)
            check(f"{model}: the AF point is sent, and put back to its own middle at the end",
                  "3000,2000" in places and places[-1] == "3000,2000", places)
        else:
            check(f"{model}: never magnified", zoom <= {"1"}, zoom)
            check(f"{model}: no position is sent", not places, places)
        check(f"{model}: the rest still works", answers["connect"] and answers["manual_focus"] and answers["live_view"],
              answers)

    # a hand-edited file with mistakes: the app keeps going, only the wrong value is switched off
    from app import cameras
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "cameras.lib"
        path.write_text('{"cameras": {"X": {"zoom_on": "5", "position_grid": "6000x4000"}}}')
        entries, problems = cameras.load(path)
        check("a wrong value is named and switched off, the rest is used",
              entries["X"].zoom_on == "5" and not entries["X"].can_place and len(problems) == 1, (entries, problems))
        path.write_text('{"cameras": {"X": {')
        entries, problems = cameras.load(path)
        check("a broken file gives a message, not a crash", entries == {} and len(problems) == 1, problems)

    print(f"{sum(results)} of {len(results)}")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
