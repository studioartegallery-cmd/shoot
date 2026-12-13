# 1.4
"""Opening a saved RAW in the editor (spec 5.6, chapter 9; Phase 5). No Qt.

The editor is always started detached (own session, output into a temporary file, never a pipe that could fill up):
the app never waits for it. The result is judged by watching the process in the background, from tick():

    exit code 0                                                          success
    exit code 1 and "trying to open the images in the running instance"  success (darktable was already running, 9.2)
    exit code 1 without that message, or any other exit code             error (text for the status line, details in the log)
    still running after WATCH_SECONDS                                    success (the editor has started)
    command not found / cannot be started                                error

Shots while the editor is starting: a second call to darktable that comes while the first copy is still starting could
start a second copy or hit darktable's lock. So hand-offs go out one at a time, in order: the next file is held until
the one before has a result (an exit, or WATCH_SECONDS). When darktable is already running the result comes after about
half a second, so a queue empties quickly.

Rev 1.1 (Phase 7): open_now(path) opens a file on request (the last-shot thumbnail), also when "open after every shot" is off;
it needs an editor, otherwise it returns False.

The editor command and "open after every shot" are read from the settings object when a file is submitted and started
(editor "none" or open_after_shot false: submit() does nothing, the file is only saved).

Rev 1.2: a darktable that is already running gets the file over D-Bus (no second copy, no splash screen), and a file
asked for with open_now() also brings its window to the front (app/darktable.py). A file opened after a shot does not,
so that the app stays in front while shooting.
"""

import logging
import subprocess
import tempfile
import time
from pathlib import Path

from app import darktable

log = logging.getLogger("shoot.handoff")

RUNNING_MESSAGE = "trying to open the images in the running instance"
WATCH_SECONDS = 5.0
OUTPUT_BYTES = 8000


class HandOff:
    def __init__(self, settings, clock=time.monotonic, watch_seconds=WATCH_SECONDS, popen=subprocess.Popen,
                 is_running=darktable.is_running, raise_window=darktable.raise_window):
        self.settings = settings
        self.clock = clock
        self.watch_seconds = watch_seconds
        self._popen = popen
        self._is_running, self._raise_window = is_running, raise_window
        self.on_result = None           # fn(ok, text, path) once per file; text is a short sentence
        self.results = []               # (ok, text, path) of every finished hand-off (for the tests and the log)
        self.paused = False             # True while Shoot's own editor is on the screen: shots are only saved
        self._queue = []                # (path, bring the editor to the front)
        self._current = None            # {"proc", "out", "path", "started", "argv", "front", "dbus"}
        self._running = []              # editors judged "started": polled until they exit so they do not stay zombies

    @property
    def pending(self):
        """Files waiting or being judged."""
        return len(self._queue) + (1 if self._current else 0)

    def submit(self, path):
        """Queue a saved RAW. Returns False when no editor is wanted."""
        if self.paused:
            log.info("handoff: %s is only saved (the editor of Shoot is open)", Path(path).name)
            return False
        if not self.settings.hands_off:
            log.info("handoff: %s is only saved (no editor, or open after every shot is off)", Path(path).name)
            return False
        self._queue.append((Path(path), False))
        log.info("handoff: %s queued (%d waiting)", Path(path).name, len(self._queue))
        return True

    def open_now(self, path):
        """Queue a file on request (a click in the window). Needs an editor, but not "open after every shot". Returns False without one."""
        if not self.settings.editor_argv:
            log.info("handoff: %s was asked for, but there is no editor in the settings", Path(path).name)
            return False
        self._queue.append((Path(path), True))
        log.info("handoff: %s queued on request (%d waiting)", Path(path).name, len(self._queue))
        return True

    def tick(self):
        """Call often (the window's timer). Cheap when nothing is going on."""
        if self._running:
            self._running = [p for p in self._running if p.poll() is None]
        if self._current is not None:
            self._judge()
        if self._current is None and self._queue:
            self._start(*self._queue.pop(0))

    # ---- starting

    def _start(self, path, front):
        argv = self.settings.editor_argv
        if argv is None:
            log.info("handoff: no editor any more, %s is only saved", path.name)
            self._queue.clear()
            return
        plain = darktable.is_darktable(argv)
        dbus = plain and self._is_running()
        full = darktable.open_argv(path) if dbus else argv + [str(path)]
        out = tempfile.TemporaryFile()
        try:
            proc = self._popen(full, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                               start_new_session=True, close_fds=True)
        except FileNotFoundError:
            out.close()
            self._result(False, f"Editor not found: {argv[0]}", path, f"command not found: {full}")
            return
        except OSError as e:
            out.close()
            self._result(False, f"Editor could not be started: {e}", path, f"cannot start {full}: {e}")
            return
        log.info("handoff: %s", f"giving {path.name} to the running darktable" if dbus else f"started {full}")
        self._current = {"proc": proc, "out": out, "path": path, "started": self.clock(), "argv": full,
                         "front": front and plain, "dbus": dbus}

    # ---- judging

    def _judge(self):
        cur = self._current
        proc, path = cur["proc"], cur["path"]
        code = proc.poll()
        if code is None:
            if self.clock() - cur["started"] >= self.watch_seconds:
                self._current = None
                cur["out"].close()
                self._running.append(proc)
                self._to_front(cur)
                self._result(True, "editor started", path, "still running after the watch time")
            return
        text = self._read_output(cur["out"])
        self._current = None
        if cur["dbus"] and (code != 0 or text.strip() == "i 0"):             # "i 0": the Open call without Lua
            self._result(False, f"darktable could not open {path.name}", path, f"exit {code} {text.strip()[-500:]!r}")
        elif code == 0:
            self._to_front(cur)
            self._result(True, "opened in the editor", path, f"exit 0 {text!r}")
        elif code == 1 and RUNNING_MESSAGE in text:
            self._to_front(cur)
            self._result(True, "passed to the running editor", path, "exit 1 with the running-instance message")
        else:
            lines = [ln.strip() for ln in text.strip().splitlines() if ln.strip()]
            last = f": {lines[-1]}" if lines else ""
            name = Path(cur["argv"][0]).name
            self._result(False, f"{name} failed (exit code {code}){last}", path,
                         f"exit {code}, output: {text[-2000:]!r}")

    def _to_front(self, cur):
        if cur["front"]:
            self._raise_window()

    @staticmethod
    def _read_output(out):
        try:
            out.seek(0)
            data = out.read(OUTPUT_BYTES)
        except (OSError, ValueError):
            data = b""
        finally:
            try:
                out.close()
            except OSError:
                pass
        return data.decode("utf-8", errors="replace")

    def _result(self, ok, text, path, detail):
        (log.info if ok else log.warning)("handoff: %s %s (%s)", Path(path).name, text, detail)
        self.results.append((ok, text, Path(path)))
        if self.on_result:
            try:
                self.on_result(ok, text, Path(path))
            except Exception:
                log.exception("on_result callback failed")
