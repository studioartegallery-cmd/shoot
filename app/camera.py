# 1.19
"""Shoot camera layer (spec 5.2, 5.3, 11.3): the camera worker process and its client.

Two halves in one file:

  CameraClient   runs in the main program. No Qt, no gphoto2 import. Starts and
                 stops the worker, sends commands, receives replies, events and
                 live view frames, watches the worker's heartbeat and can reset it.

  _worker_main   runs in a separate process (multiprocessing, start method
                 "spawn"). The only place that imports gphoto2 and talks to the
                 camera. It handles one command at a time; between commands it
                 grabs live view frames and polls camera events.

Why a process: if libgphoto2 freezes inside a call, a thread cannot be stopped,
but a process can be terminated and started again (Reset).

Everything the worker does is based on the results of tests with the real camera
(setting names under /main/...).

Messages from the worker to the client (plain dicts, one multiprocessing queue):
    {"t": "reply", "id", "ok", "result" | "error", "code"}
    {"t": "event", "name", "data", "time"}
        names: connected, disconnected, setting_changed, new_file, live_view, error
    {"t": "heartbeat", "time", "cmd", "busy_for", "limit", "connected", "live", "frames"}

Live view frames do NOT go through a queue (rev 1.3). A queue reader waits for the
rest of a message when the writer stops in the middle of it, so a worker frozen or
killed while writing a 200 KB frame would hang the client forever (found in test
12.12, hang B). Instead the worker writes the JPEG into one of two shared memory
slots with a sequence counter, and the client copies the newest complete slot. No
waiting is possible, and a slow client simply misses the older frames. Frames
come out as (serial, time, jpeg bytes).

Reset (rev 1.4): a worker killed in the middle of a USB transfer leaves the camera
with a half-finished session; every camera.init() after that times out until the
camera is switched off and on (test 12.12, hang B). So after the kill, Reset does
a USB device reset of the Canon camera (ioctl USBDEVFS_RESET on its /dev/bus/usb
node, done by the client, no gphoto2 needed) and waits for it to come back.

Rev 1.5 (Phase 2):
  - Exit rule of spec 5.2: disconnect() puts the AF point back to the middle of the
    picture (after zoom off, before live view off).
  - GNOME grabs the camera again each time it is switched off and on (it looks like a
    new USB device). Before every camera.init() the worker runs `gio mount -s gphoto2`
    (errors ignored, short timeout), so reconnects do not fail for that reason.

Rev 1.6 (Phase 3): the window re-reads a few settings every 2 seconds
(app/camstate.py), so `get_settings` commands are logged at DEBUG, not INFO
(otherwise 1800 log lines an hour). Every other command is still logged at INFO.

Rev 1.7 (Phase 4): a Reset that never blocks the caller. reset() waits for the kill (up to
4 s), the 2 s USB pause and the whole connect (up to 90 s), which would freeze the window.
begin_reset() starts the same steps (SIGKILL at once, USB device reset, 2 s pause, new worker,
connect) and reset_tick() moves them on a little each time it is called from the window's
timer. reset() stays for the tests.

Rev 1.8 (Phase 5): saving. Every file the camera makes for a shot is downloaded under a hidden temporary name
(".incoming_..._<n>.part") in the download folder (the destination folder of the photos); app/capture.py gives the
final names. A file is deleted from the camera only AFTER the write worked (written, flushed, size compared with the
size the camera reports). If the destination fails, the rescue folder is tried; if that fails too, the file stays in the
camera, is remembered, and the download is tried again every 10 seconds. The capture reply and the new_file event carry
the list of stored files ("files"), because one shot can make more than one (RAW + JPEG, only if the camera is set so).
A file that the camera announces by itself (its own shutter button) is collected for 1 second so the files of one shot
come together. The image quality is no longer set on connect (the photos are saved as the camera is set to make them).
Writing is done with Python file I/O, not CameraFile.save(): a failing write must not look like a lost camera.
New command list_files() (read only): what is in the camera's memory, for the tests.

Rev 1.9 (Phase 6): two small changes for the zoom, the AF point and the focus box (findings 12.13, 12.14).
  - After a capture the worker's zoom flag is False and the reply says "magnified": False: the camera drops the
    magnification at every shot (12.13), the worker kept believing it was on.
  - set_position(x, y, window=False): there is ONE position in the camera, the AF point at normal zoom and the top-left
    corner of the magnified area at 1:1 (12.14). window=True writes a corner and does not touch the remembered AF
    point (client session and worker). The app (app/viewctl.py) decides what it writes when.

Commands (CameraClient methods, or send(name, **args)):
    connect(live_view, download_folder, position, rescue_folder)  disconnect()
    get_settings(names=None)      set_setting(name, value)
    live_view(on, fps=None)       capture(path, autofocus=True)
    autofocus()                   manual_focus(direction, size)
    set_magnification(on)         set_position(x, y, window=False)
    set_download_folder(path, rescue_folder=None)     list_files()     test_hang()   (only if test_commands=True)

Camera facts used here:
  - On connect: capture target 'Internal RAM' (the image format is left as the user set it, rev 1.8). The camera is
    first put in a clean state (no half-press, no AF, no zoom, live view off,
    output 'TFT'), because a killed worker can leave it in any of these.
  - Live view starts with capture_preview(); it stops with viewfinder = 0 and
    output back to 'TFT'.
  - Autofocus: actions/autofocusdrive = 1, then always actions/cancelautofocus
    = 1. Busy answers (-110) are retried.
  - Manual focus: actions/manualfocusdrive 'Near n' / 'Far n' (n = 1 to 3),
    then 'None'.
  - Shoot in AF state: camera.capture() (it focuses first by itself). Shoot in
    MF state: eosremoterelease 'Press Full MF', wait for the FILE_ADDED event,
    then 'Release Full' and 'Release Half'.
  - Magnify: eoszoom '6' on, '1' off ('0' is refused; the read-back stays '0').
  - eoszoomposition 'x,y' (units of an 8192 x 5464 grid): at normal zoom it is
    the AF point (centre of the focus box; it stays where it was set and cannot
    be read, so it is sent on every connect; '0,0' is the top-left corner and
    must not be used as a reset); at magnified view it is the top-left corner of
    the visible window.
  - The camera's own shutter button sends FILE_ADDED: the worker collects the files of the shot (1 s), downloads
    them into the download folder under temporary names, deletes them from the camera and sends "new_file" with
    "files" (list of {path, name, ext, size, rescued}), "shot_time", "source". Computer-started shots in AF state send
    no FILE_ADDED; in MF state ("Press Full MF") they do, and the capture command takes them itself.
  - Setting changes made on the camera arrive as events 'PTP Property <hex>
    changed, "<name>" to "<value>"'; repeats of the same value, the noise names
    and values the library cannot read ("Unhandled type") are dropped.
  - The lens position (rev 1.15, measured 10 Dec 2026): every live view answer carries extra blocks that libgphoto2
    drops but writes to its data log. Block type 32, payload byte 1, is the focus position, near (low) to far (high,
    100). A log function is added around one frame every FOCUS_POSITION_INTERVAL (about 1 ms each time) and a change
    is sent as the event "focus_position" (value int, or None when the block is not there).

Rev 1.16 (10 December 2026, R50): the worker crashed (AttributeError on None) when the camera vanished from USB while
it was in use, and then nothing reconnected. lost() now leaves a _LostCamera behind, so a call made after the loss fails
like any call to a vanished camera, and the loops that wait for the camera stop at once.

Rev 1.17 (10 December 2026): the zoom values, the position grid and the lens position come from the camera library
(app/cameras.py), chosen by the model name at connect. What the library does not know is not sent to the camera.

Rev 1.18: the focal length the lens is set to, from live view block type 33 (4 bytes, millimetres; seen on the R50,
10 December 2026), read with the lens position and sent as the event "focal_length".
Rev 1.19 (13 December 2026): when the camera was not ready at the first connect, the worker's own reconnect had no
folder, and the photos of the camera's shutter button were not fetched. What connect is given is now kept first.
"""

import fcntl
import logging
import multiprocessing
import os
import queue
import re
import signal
import struct
import subprocess
import threading
import sys
import time
from datetime import datetime
from multiprocessing import shared_memory
from pathlib import Path

from app import cameras

LOG_PATH = Path.home() / ".local" / "share" / "shoot" / "shoot.log"

HEARTBEAT_INTERVAL = 0.5        # worker -> client, seconds
HEARTBEAT_TIMEOUT = 3.0         # client: no message for this long = frozen
RETRIES = 10                    # tries for a setting while the camera answers busy (-110)
RETRY_WAIT = 0.5
LIVE_FAIL_TELL = 3                # live view frames failing in a row before the window is told (the note goes when a frame arrives again)
SHORT_RETRIES = 4              # tries for a setting from the control box or the dialog (about 2 s); a refused set no longer stalls live view for 5 s (rev 1.13)
NOISE_SETTINGS = {"oneshotrawon", "flashcharged", "depthoffield"}
UNREADABLE = "Unhandled type"   # value libgphoto2 gives to properties it cannot decode
LOG_REPEAT_SECONDS = 30.0       # the same libgphoto2 message is logged at most this often
QUIET_COMMANDS = {"get_settings"}   # logged at DEBUG: the window sends them every few seconds
PROP_RE = re.compile(r'PTP Property (\w+) changed(?:, "(.*?)" to "(.*)")?')

CANON_VENDOR = "04a9"           # USB vendor id of Canon
USBDEVFS_RESET = 0x5514         # ioctl number: reset a USB device
USB_RESET_WAIT = 2.0            # seconds to let the camera come back after a USB reset
RESET_KILL_WAIT = 3.0           # begin_reset(): seconds a killed worker may take to disappear
GROUP_SECONDS = 1.0             # files announced by the camera's own shutter this soon after the first belong to one shot
KEPT_RETRY_SECONDS = 10.0       # a file that could not be saved is downloaded again this often ...
KEPT_RETRIES = 30               # ... this many times, then it is given up (the camera has probably lost it)
GIO_TIMEOUT = 3.0               # seconds `gio mount -s gphoto2` may take before it is given up
FOCUS_POSITION_INTERVAL = 0.2   # seconds between two readings of the lens position in live view
FOCUS_BLOCK_HEADER = "get_viewfinder_image header: (hexdump of 20 bytes)"
FOCAL_BLOCK_HEADER = "get_viewfinder_image header: (hexdump of 12 bytes)"
HEX_BYTE = re.compile(r"[0-9a-f]{2}")

# shared memory for live view frames: two slots, each = header + JPEG bytes
FRAME_HEADER = struct.Struct("<QQdI4x")     # sequence (odd = being written), serial, time, length
FRAME_DATA_MAX = 2 * 1024 * 1024
FRAME_SLOT = FRAME_HEADER.size + FRAME_DATA_MAX
FRAME_SHM_SIZE = 2 * FRAME_SLOT

log = logging.getLogger("shoot.camera")


# ---------------------------------------------------------------- logging

class _RepeatFilter(logging.Filter):
    """Let the same message through at most once per LOG_REPEAT_SECONDS (libgphoto2 repeats itself a lot)."""

    def __init__(self):
        super().__init__()
        self.last = {}          # message -> (time of the last one let through, number held back since)

    def filter(self, record):
        key = record.getMessage()
        now = time.monotonic()
        t, held = self.last.get(key, (None, 0))
        if t is not None and now - t < LOG_REPEAT_SECONDS:
            self.last[key] = (t, held + 1)
            return False
        if held:
            record.msg = f"{key} (repeated {held} more times)"
            record.args = ()
        self.last[key] = (now, 0)
        if len(self.last) > 500:
            self.last.clear()
        return True


def setup_logging(log_path=LOG_PATH):
    """Log to a file (spec 5.8), in the main process and in the worker. Safe to call twice."""
    log_path = Path(log_path)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger("shoot")
    if any(getattr(h, "_shoot_file", None) == str(log_path) for h in root.handlers):
        return
    handler = logging.FileHandler(log_path, encoding="utf-8")
    handler._shoot_file = str(log_path)
    handler.setFormatter(logging.Formatter(
        "%(asctime)s %(levelname)-7s [%(processName)s %(process)d] %(name)s: %(message)s"))
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    root.propagate = False
    gp_logger = logging.getLogger("gphoto2")        # libgphoto2's own warnings and errors
    gp_logger.addHandler(handler)
    gp_logger.addFilter(_RepeatFilter())
    gp_logger.setLevel(logging.WARNING)
    gp_logger.propagate = False


# ---------------------------------------------------------------- lens position

def parse_focus_position(text):
    """The focus position (0 to 100) in one libgphoto2 data log message, or None if it is not that block.

    The message is a hex dump: 4 bytes length (20), 4 bytes block type (32), then the payload; payload byte 1 is
    the position."""
    if not text.startswith(FOCUS_BLOCK_HEADER):
        return None
    lines = text.split("\n")
    if len(lines) < 2:
        return None
    b = [int(x, 16) for x in HEX_BYTE.findall(lines[1][6:53])]
    if len(b) < 10 or b[0] != 20 or b[4] != 32 or b[9] > 100:
        return None
    return b[9]


def parse_focal_length(text):
    """The focal length in millimetres in one libgphoto2 data log message, or None if it is not that block.

    4 bytes length (12), 4 bytes block type (33), 4 bytes millimetres."""
    if not text.startswith(FOCAL_BLOCK_HEADER):
        return None
    lines = text.split("\n")
    if len(lines) < 2:
        return None
    b = [int(x, 16) for x in HEX_BYTE.findall(lines[1][6:53])]
    if len(b) < 12 or b[0] != 12 or b[4] != 33:
        return None
    mm = int.from_bytes(bytes(b[8:12]), "little")
    return mm if 0 < mm <= 3000 else None


# ---------------------------------------------------------------- USB reset

def usb_reset_canon():
    """USB device reset of every Canon camera on the bus. Returns a short text saying what happened."""
    done = []
    sys_usb = Path("/sys/bus/usb/devices")
    for dev in sorted(sys_usb.glob("*")):
        try:
            if (dev / "idVendor").read_text().strip() != CANON_VENDOR:
                continue
            bus = int((dev / "busnum").read_text())
            num = int((dev / "devnum").read_text())
        except (OSError, ValueError):
            continue
        node = f"/dev/bus/usb/{bus:03d}/{num:03d}"
        try:
            fd = os.open(node, os.O_WRONLY)
            try:
                fcntl.ioctl(fd, USBDEVFS_RESET, 0)
            finally:
                os.close(fd)
            done.append(f"{node} reset")
        except OSError as e:
            done.append(f"{node} FAILED: {e}")
    return "; ".join(done) if done else "no Canon USB device found"


def release_from_gnome():
    """`gio mount -s gphoto2`: let go of the camera if GNOME grabbed it. Errors and a slow gio are ignored."""
    try:
        subprocess.run(["gio", "mount", "-s", "gphoto2"], capture_output=True, timeout=GIO_TIMEOUT, check=False)
    except (OSError, subprocess.SubprocessError) as e:
        log.debug("gio mount -s gphoto2 did not run: %s", e)


# ---------------------------------------------------------------- errors

class CameraError(Exception):
    """A command failed in the worker (code = libgphoto2 error code, if there is one)."""

    def __init__(self, message, code=None, cmd=None):
        super().__init__(message)
        self.code = code
        self.cmd = cmd


class CameraTimeout(CameraError):
    """No reply within the time given. The worker may be busy or frozen: see CameraClient.health()."""


# ================================================================ client

class CameraClient:
    """Main-side handle of the camera worker. Not thread safe: call it from one thread."""

    def __init__(self, log_path=LOG_PATH, test_commands=False, auto_reconnect=True):
        self.log_path = Path(log_path)
        self.test_commands = test_commands
        self.auto_reconnect = auto_reconnect
        self.on_event = None            # optional callable(event dict), called from poll()
        self.process = None
        self._ctx = multiprocessing.get_context("spawn")
        self._cmd_q = self._evt_q = None
        self._shm = None
        self._next_id = 1
        self._replies = {}
        self._cmd_names = {}
        # state, kept up to date from worker messages
        self.connected = False
        self.live_view_on = False
        self.model = None
        self.settings = {}              # name -> info dict (value updated by events)
        self.heartbeat = {}
        self.last_message = 0.0
        self.frames_received = 0
        self.frames_dropped = 0
        self.last_frame_serial = 0
        self.focus_position = None      # lens position 0 (near) to 100 (far) from live view, None = not known
        self.focal_length = None        # millimetres, from live view, None = not known
        # what a Reset must restore
        self.session = {"live_view": True, "download_folder": None, "position": None, "rescue_folder": None, "fps": None}
        self.magnified = False
        self._reset = None              # state of a non-blocking reset (begin_reset), None when none runs
        setup_logging(self.log_path)

    # ---- process

    def start(self):
        """Start the worker process (does not connect to the camera)."""
        if self.is_alive():
            return
        self._cmd_q = self._ctx.Queue()
        self._evt_q = self._ctx.Queue()
        self._shm = shared_memory.SharedMemory(create=True, size=FRAME_SHM_SIZE)
        self._replies.clear()
        self._cmd_names.clear()
        self.connected = False
        self.live_view_on = False
        self.heartbeat = {}
        self.last_frame_serial = 0
        opts = {"test_commands": self.test_commands, "auto_reconnect": self.auto_reconnect}
        self.process = self._ctx.Process(
            target=_worker_main, name="shoot-camera", daemon=True,
            args=(self._cmd_q, self._evt_q, self._shm.name, str(self.log_path), opts))
        self.process.start()
        self.last_message = time.monotonic()
        log.info("worker started, pid %s", self.process.pid)

    def is_alive(self):
        return self.process is not None and self.process.is_alive()

    def stop(self, timeout=5.0):
        """Ask the worker to disconnect and end; terminate it if it does not."""
        if self.process is None:
            return
        if self.is_alive():
            try:
                self._cmd_q.put({"id": 0, "cmd": "shutdown", "args": {}, "limit": None})
                self.process.join(timeout)
            except Exception:
                log.exception("sending shutdown failed")
        self._kill_worker()
        self.connected = False
        self.live_view_on = False

    def _kill_worker(self):
        """terminate, then kill; free the queues and the shared memory. Returns the seconds it took."""
        t0 = time.monotonic()
        p = self.process
        if p is None:
            return 0.0
        if p.is_alive():
            p.terminate()
            p.join(2.0)
        if p.is_alive():
            log.warning("worker did not end after terminate, killing it")
            p.kill()
            p.join(2.0)
        log.info("worker ended, exit code %s", p.exitcode)
        for q in (self._cmd_q, self._evt_q):
            try:
                q.cancel_join_thread()
                q.close()
            except Exception:
                pass
        shm, self._shm = self._shm, None
        if shm is not None:
            try:
                shm.close()
            except BufferError:
                pass
            try:
                shm.unlink()
            except FileNotFoundError:
                pass
        return time.monotonic() - t0

    # ---- commands

    def send(self, cmd, _limit=None, **args):
        """Send a command without waiting. Returns its id; the reply arrives through poll()/wait()."""
        if not self.is_alive():
            raise CameraError("worker is not running", cmd=cmd)
        cid = self._next_id
        self._next_id += 1
        self._cmd_names[cid] = cmd
        self._cmd_q.put({"id": cid, "cmd": cmd, "args": args, "limit": _limit})
        return cid

    def wait(self, cid, timeout=30.0):
        """Wait for the reply of command `cid`. Returns the result; raises CameraError or CameraTimeout."""
        deadline = time.monotonic() + timeout
        while True:
            self.poll()
            reply = self._replies.pop(cid, None)
            if reply is not None:
                name = self._cmd_names.pop(cid, "?")
                if reply["ok"]:
                    return reply.get("result")
                raise CameraError(reply.get("error", "failed"), reply.get("code"), name)
            if time.monotonic() > deadline:
                raise CameraTimeout(f"no reply to '{self._cmd_names.get(cid, '?')}' within {timeout:.0f} s",
                                    cmd=self._cmd_names.get(cid))
            if not self.is_alive():
                raise CameraError("worker process ended", cmd=self._cmd_names.get(cid))
            time.sleep(0.005)

    def call(self, cmd, timeout=30.0, _limit=None, **args):
        """send() and wait()."""
        return self.wait(self.send(cmd, _limit=_limit, **args), timeout)

    def _cmd(self, cmd, wait, timeout, **args):
        cid = self.send(cmd, **args)
        return self.wait(cid, timeout) if wait else cid

    def connect(self, wait=True, timeout=90.0, **overrides):
        """Connect (retried inside the worker). Uses the session values unless overridden."""
        args = dict(self.session)
        args.update(overrides)
        return self._cmd("connect", wait, timeout, **args)

    def disconnect(self, wait=True, timeout=15.0):
        return self._cmd("disconnect", wait, timeout)

    def get_settings(self, names=None, wait=True, timeout=60.0):
        return self._cmd("get_settings", wait, timeout, names=names)

    def set_setting(self, name, value, wait=True, timeout=30.0, retries=None):
        """retries: how many times the worker tries while the camera answers busy (default RETRIES = 10, about 5 s;
        SHORT_RETRIES for settings the user changes, so a refusal does not stall live view for long)."""
        args = {} if retries is None else {"retries": int(retries)}
        return self._cmd("set_setting", wait, timeout, name=name, value=value, **args)

    def live_view(self, on, fps=None, wait=True, timeout=30.0):
        """fps: the frame rate limit; None keeps the one in the session (Phase 8: the settings' 30 or 15, None = no limit)."""
        self.session["live_view"] = bool(on)
        if fps is not None:
            self.session["fps"] = fps
        return self._cmd("live_view", wait, timeout, on=bool(on), fps=self.session.get("fps"))

    def capture(self, path, autofocus=True, wait=True, timeout=60.0):
        """Shoot to `path`. autofocus=True: AF state (the camera focuses first); False: MF state (no focusing)."""
        return self._cmd("capture", wait, timeout, path=str(path), autofocus=bool(autofocus))

    def autofocus(self, wait=True, timeout=30.0):
        return self._cmd("autofocus", wait, timeout)

    def manual_focus(self, direction, size, wait=True, timeout=15.0):
        """direction 'near' or 'far', size 1 to 3."""
        return self._cmd("manual_focus", wait, timeout, direction=direction, size=int(size))

    def set_magnification(self, on, wait=True, timeout=15.0):
        self.magnified = bool(on)
        return self._cmd("set_magnification", wait, timeout, on=bool(on))

    def set_position(self, x, y, wait=True, timeout=15.0, window=False):
        """The camera's one position, in 8192 x 5464 units: the AF point at normal zoom, the top-left corner of the
        magnified area at 1:1. window=True: it is a corner, so the remembered AF point (used on connect, after a Reset
        and by the worker's own reconnect) stays as it is."""
        if not window:
            self.session["position"] = (int(x), int(y))
        return self._cmd("set_position", wait, timeout, x=int(x), y=int(y), window=bool(window))

    def set_download_folder(self, path, rescue_folder=None, wait=True, timeout=15.0):
        """Where the worker writes the files of the camera (temporary names), and where it goes if that fails."""
        self.session["download_folder"] = str(path)
        if rescue_folder is not None:
            self.session["rescue_folder"] = str(rescue_folder)
        return self._cmd("set_download_folder", wait, timeout, path=str(path),
                         rescue_folder=None if rescue_folder is None else str(rescue_folder))

    def list_files(self, wait=True, timeout=30.0):
        """Read only: the files in the camera's memory, {"files": [{folder, name, size}], "kept": [...], "error": ...}."""
        return self._cmd("list_files", wait, timeout)

    # ---- receiving

    def poll(self):
        """Read everything the worker has sent. Updates the state, calls on_event, returns the events."""
        events = []
        if self._evt_q is None:
            return events
        while True:
            try:
                msg = self._evt_q.get_nowait()
            except (queue.Empty, OSError, ValueError):
                break
            self.last_message = time.monotonic()
            kind = msg.get("t")
            if kind == "heartbeat":
                self.heartbeat = msg
                self.heartbeat["received"] = time.monotonic()
            elif kind == "reply":
                self._replies[msg["id"]] = msg
            elif kind == "event":
                self._apply_event(msg)
                events.append(msg)
                if self.on_event:
                    try:
                        self.on_event(msg)
                    except Exception:
                        log.exception("on_event callback failed")
        return events

    def _apply_event(self, msg):
        name, data = msg["name"], msg["data"]
        if name == "connected":
            self.connected = True
            self.model = data.get("model")
            self.settings = data.get("settings", {})
        elif name == "disconnected":
            self.connected = False
            self.live_view_on = False
            self.focus_position = self.focal_length = None
        elif name == "setting_changed":
            if data["name"] in self.settings:
                self.settings[data["name"]]["value"] = data["value"]
            else:
                self.settings[data["name"]] = {"name": data["name"], "value": data["value"]}
        elif name == "live_view":
            self.live_view_on = bool(data.get("on"))
            if not self.live_view_on:
                self.focus_position = self.focal_length = None
        elif name == "focus_position":
            self.focus_position = data.get("value")
        elif name == "focal_length":
            self.focal_length = data.get("value")
        elif name == "error":
            log.warning("worker error: %s", data)

    def latest_frame(self):
        """The newest complete live view frame as (serial, time, jpeg bytes), or None if there is no new one.

        Never waits: reads the shared memory slots and takes the newest whose sequence counter is even and
        did not change while it was copied. Frames the client did not pick up are counted in frames_dropped.
        """
        buf = self._shm.buf if self._shm is not None else None
        if buf is None:
            return None
        best = None
        for slot in (0, 1):
            off = slot * FRAME_SLOT
            seq, serial, ts, length = FRAME_HEADER.unpack_from(buf, off)
            if seq == 0 or seq & 1 or serial <= self.last_frame_serial or length > FRAME_DATA_MAX:
                continue
            if best is not None and serial < best[0]:
                continue
            start = off + FRAME_HEADER.size
            data = bytes(buf[start:start + length])
            if struct.unpack_from("<Q", buf, off)[0] != seq:     # the worker started on this slot again
                continue
            best = (serial, ts, data)
        if best is None:
            return None
        self.frames_received += 1
        self.frames_dropped += max(0, best[0] - self.last_frame_serial - 1)
        self.last_frame_serial = best[0]
        return best

    # ---- health and reset

    def health(self):
        """None if the worker looks fine, otherwise a text saying why it looks frozen or dead.

        Frozen = no message at all for HEARTBEAT_TIMEOUT seconds, or the heartbeat says one command
        has been running longer than its limit. A busy worker (a long exposure) keeps sending
        heartbeats and stays within its limit, so it is not reported.
        """
        self.poll()
        if self.process is None:
            return "worker not started"
        if not self.process.is_alive():
            return f"worker process ended (exit code {self.process.exitcode})"
        quiet = time.monotonic() - self.last_message
        if quiet > HEARTBEAT_TIMEOUT:
            return f"no message from the worker for {quiet:.1f} s"
        hb = self.heartbeat
        if hb and hb.get("cmd") and hb.get("limit"):
            busy = hb["busy_for"] + (time.monotonic() - hb["received"])
            if busy > hb["limit"]:
                return f"command '{hb['cmd']}' has been running for {busy:.1f} s (limit {hb['limit']:.0f} s)"
        return None

    def reset(self, reconnect=True, connect_timeout=90.0, usb_reset=True):
        """Reset (spec 11.3): end the worker (terminate, then kill), reset the camera's USB device,
        start a new worker, reconnect.

        Works also when the worker is stuck inside a libgphoto2 call. Returns the seconds taken:
        {"kill", "usb", "start", "connect", "total"} and the text of the USB reset under "usb_text".
        Raises CameraError if the reconnect fails (for example when the camera itself stays
        stuck: it then has to be switched off and on).
        """
        t0 = time.monotonic()
        log.warning("RESET requested")
        times = {"kill": self._kill_worker()}
        self.connected = False
        self.live_view_on = False
        self.magnified = False
        times["usb"] = 0.0
        if usb_reset:
            t1 = time.monotonic()
            text = usb_reset_canon()
            log.warning("USB reset: %s", text)
            time.sleep(USB_RESET_WAIT)
            times["usb"] = time.monotonic() - t1
            times["usb_text"] = text
        t1 = time.monotonic()
        self.start()
        times["start"] = time.monotonic() - t1
        times["connect"] = 0.0
        if reconnect:
            t2 = time.monotonic()
            try:
                self.connect(timeout=connect_timeout)
            finally:
                times["connect"] = time.monotonic() - t2
        times["total"] = time.monotonic() - t0
        log.warning("RESET done: %s", {k: (round(v, 2) if isinstance(v, float) else v) for k, v in times.items()})
        return times

    @property
    def resetting(self):
        """True while a reset started with begin_reset() has not finished."""
        return self._reset is not None

    def begin_reset(self, usb_reset=True, connect_timeout=90.0):
        """Start a reset without waiting (spec 11.3). Same steps as reset(): kill the worker, USB reset,
        2 s pause, new worker, connect. Call reset_tick() often (the window's timer) until it returns.
        Returns False, and does nothing, if a reset is already running."""
        if self._reset is not None:
            return False
        now = time.monotonic()
        log.warning("RESET requested (not blocking)")
        self.connected = False
        self.live_view_on = False
        self.magnified = False
        p = self.process
        if p is not None and p.is_alive():
            try:
                p.kill()                # SIGKILL also ends a worker that was stopped; terminate() would not
            except Exception:
                log.exception("reset: kill failed")
        self._reset = {"step": "kill", "t0": now, "t": now, "usb_reset": usb_reset,
                       "connect_timeout": connect_timeout, "times": {}}
        return True

    def reset_tick(self):
        """Move a reset started with begin_reset() on. Never blocks for more than a moment.

        Returns None while it runs, the dict of times (as reset()) when it is done. Raises CameraError, and
        ends the reset, if the reconnect fails (the camera then has to be switched off and on)."""
        r = self._reset
        if r is None:
            return None
        self.poll()
        now = time.monotonic()
        times = r["times"]
        if r["step"] == "kill":
            p = self.process
            if p is not None and p.is_alive() and now - r["t"] < RESET_KILL_WAIT:
                p.join(0)
                return None
            times["kill"] = self._kill_worker()        # the process is gone (terminate/kill only as a last resort)
            times["usb"] = 0.0
            if r["usb_reset"]:
                text = usb_reset_canon()
                log.warning("USB reset: %s", text)
                times["usb_text"] = text
                r["step"], r["t"] = "pause", now
            else:
                r["step"] = "start"
        if r["step"] == "pause":
            if now - r["t"] < USB_RESET_WAIT:
                return None
            times["usb"] = now - r["t"]
            r["step"] = "start"
        if r["step"] == "start":
            t1 = time.monotonic()
            self.start()
            times["start"] = time.monotonic() - t1
            try:
                r["cid"] = self.connect(wait=False)
            except CameraError:
                self._reset = None
                raise
            r["step"], r["t"] = "connect", time.monotonic()
            return None
        if r["step"] == "connect":
            try:
                self.wait(r["cid"], 0)
            except CameraTimeout:
                if now - r["t"] > r["connect_timeout"]:
                    self._reset = None
                    raise CameraError(f"reconnect after the reset failed: no answer within {r['connect_timeout']:.0f} s")
                return None
            except CameraError as e:
                self._reset = None
                log.warning("RESET failed: %s", e)
                raise
            times["connect"] = now - r["t"]
            times["total"] = now - r["t0"]
            self._reset = None
            log.warning("RESET done: %s", {k: (round(v, 2) if isinstance(v, float) else v) for k, v in times.items()})
            return times
        return None


# ================================================================ worker

class _CmdError(Exception):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


class _LostCamera:
    """Stands in for the camera after it was lost (rev 1.16): every call fails the way a vanished camera does. The
    code that was in the middle of using the camera then ends through its normal error handling."""

    def __init__(self, gp):
        self.gp = gp

    def __getattr__(self, name):
        def gone(*args, **kwargs):
            raise self.gp.GPhoto2Error(self.gp.GP_ERROR_IO_USB_FIND)
        return gone


class _FrameSlots:
    """Worker side of the shared memory frame slots (see the module text)."""

    def __init__(self, buf):
        self.buf = buf
        self.seq = [0, 0]

    def write(self, serial, ts, data):
        """Write one frame. Returns False if it does not fit."""
        if len(data) > FRAME_DATA_MAX:
            return False
        slot = serial % 2
        off = slot * FRAME_SLOT
        seq = self.seq[slot]
        struct.pack_into("<Q", self.buf, off, seq + 1)          # odd: being written
        start = off + FRAME_HEADER.size
        self.buf[start:start + len(data)] = data
        FRAME_HEADER.pack_into(self.buf, off, seq + 2, serial, ts, len(data))   # even again
        self.seq[slot] = seq + 2
        return True


def _worker_main(cmd_q, evt_q, shm_name, log_path, opts):
    """Entry point of the worker process."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)    # the client decides when the worker ends
    setup_logging(log_path)
    try:
        import gphoto2 as gp
    except Exception:
        log.exception("cannot import gphoto2 in the worker")
        evt_q.put({"t": "event", "name": "error", "time": time.time(),
                   "data": {"message": "cannot import gphoto2 (run ./install.sh again)"}})
        return
    # libgphoto2's own errors and warnings into the log, nothing below that (it would be slow)
    gp_mapping = {gp.GP_LOG_VERBOSE: 5, gp.GP_LOG_DEBUG: 5, gp.GP_LOG_DATA: 5}
    log_handle = gp.use_python_logging(gp_mapping)
    # the client owns and removes it. track=False is new in Python 3.13; before that the worker shares the client's
    # resource tracker, so attaching without it registers the same name a second time, which changes nothing
    shm = shared_memory.SharedMemory(name=shm_name, **({"track": False} if sys.version_info >= (3, 13) else {}))
    slots = _FrameSlots(shm.buf)
    try:
        _Worker(gp, cmd_q, evt_q, slots, opts).run()
    except Exception:
        log.exception("worker crashed")
        raise
    finally:
        del log_handle
        # A process cannot end while its queue still waits to push data into a pipe nobody reads.
        # Give the feeder thread a moment, then let go.
        time.sleep(0.2)
        evt_q.cancel_join_thread()
        del slots
        try:
            shm.close()
        except BufferError:
            pass


class _Worker:
    def __init__(self, gp, cmd_q, evt_q, slots, opts):
        self.gp = gp
        self.cmd_q, self.evt_q, self.slots = cmd_q, evt_q, slots
        self.test_commands = opts.get("test_commands", False)
        self.auto_reconnect = opts.get("auto_reconnect", True)
        self.camera = None
        self.model = None
        self.profile = cameras.UNKNOWN_CAMERA       # set from the model name at connect
        self.connected = False
        self.want_connected = False
        self.live = False
        self.zoom = False
        self.af_position = None
        self.download_folder = None
        self.rescue_folder = None
        self.kept = {}                  # (folder, name) -> tries: files that could not be saved and are still in the camera
        self.group = None               # files the camera announced by itself, being collected
        self.next_retry = 0.0
        self.part_seq = 0
        self.min_interval = 0.0
        self.cur = None                 # (command, start, limit) while a command runs
        self.stopping = False
        self.values = {}                # last value seen per named setting (drops repeats)
        self.expect_files = None        # list while a command waits for FILE_ADDED
        self.focus_info = 0             # count of 'Focus Info' events (autofocus finished)
        self.frame_serial = 0
        self.frame_fails = 0
        self.resume_live = True
        self.next_reconnect = 0.0
        self.last_frame_time = 0.0
        self.focus_position = None      # last lens position sent to the client
        self.focal_length = None        # last focal length sent to the client
        self.last_position_read = 0.0
        self.io_codes = {gp.GP_ERROR_IO, gp.GP_ERROR_IO_READ, gp.GP_ERROR_IO_WRITE,
                         gp.GP_ERROR_IO_USB_FIND, gp.GP_ERROR_IO_USB_CLAIM}

    # ---- messaging

    def emit(self, event, **data):
        self.evt_q.put({"t": "event", "name": event, "data": data, "time": time.time()})

    def reply(self, cid, ok, result=None, error=None, code=None):
        if cid:
            self.evt_q.put({"t": "reply", "id": cid, "ok": ok, "result": result, "error": error, "code": code})

    def heartbeat_loop(self):
        parent = os.getppid()
        while not self.stopping:
            cur = self.cur
            hb = {"t": "heartbeat", "time": time.time(), "cmd": None, "busy_for": 0.0, "limit": None,
                  "connected": self.connected, "live": self.live, "frames": self.frame_serial}
            if cur:
                hb.update(cmd=cur[0], busy_for=time.monotonic() - cur[1], limit=cur[2])
            try:
                self.evt_q.put(hb)
            except Exception:
                pass
            if os.getppid() != parent:      # the main program is gone
                os._exit(1)
            time.sleep(HEARTBEAT_INTERVAL)

    # ---- camera helpers

    def read(self, name):
        try:
            return self.camera.get_single_config(name).get_value()
        except self.gp.GPhoto2Error as e:
            return f"<cannot read: {e}>"

    def set(self, name, value, retry=True, attempts=None):
        """Set one setting. While the camera answers busy (-110) try again (attempts times, default RETRIES). Returns the number of tries."""
        gp = self.gp
        attempts = (attempts or RETRIES) if retry else 1
        for attempt in range(1, attempts + 1):
            try:
                w = self.camera.get_single_config(name)
                w.set_value(value)
                self.camera.set_single_config(name, w)
                return attempt
            except gp.GPhoto2Error as e:
                if e.code != gp.GP_ERROR_CAMERA_BUSY or attempt == attempts:
                    raise
                time.sleep(RETRY_WAIT)

    def try_set(self, name, value, retry=False):
        """Like set(), but only logs a failure. Returns True if it worked."""
        try:
            self.set(name, value, retry=retry)
            return True
        except self.gp.GPhoto2Error as e:
            log.debug("try_set %s=%r failed: %s", name, value, e)
            return False

    def exposure_seconds(self):
        v = str(self.read("shutterspeed"))
        try:
            if "/" in v:
                a, b = v.split("/")
                return float(a) / float(b)
            return float(v)
        except ValueError:
            return 60.0                 # bulb or unknown

    def limit_for(self, cmd):
        if cmd == "connect":
            return 90.0
        if cmd == "get_settings":
            return 40.0
        if cmd == "capture":
            return 20.0 + (self.exposure_seconds() if self.connected else 0.0)
        return 20.0

    # ---- main loop

    def run(self):
        threading.Thread(target=self.heartbeat_loop, daemon=True, name="heartbeat").start()
        log.info("worker running, pid %s", os.getpid())
        while not self.stopping:
            try:
                if self.live and self.connected:
                    msg = self.cmd_q.get_nowait()
                else:
                    msg = self.cmd_q.get(timeout=0.05)
            except queue.Empty:
                msg = None
            if msg is not None:
                self.handle(msg)
                continue
            if not self.connected:
                if self.want_connected and self.auto_reconnect and time.monotonic() >= self.next_reconnect:
                    self.try_reconnect()
                continue
            if self.live:
                self.live_step()
            if not self.connected:      # lost in that frame
                continue
            self.poll_events()
            self.background_files()
        log.info("worker ends")

    def handle(self, msg):
        cid, cmd, args = msg["id"], msg["cmd"], msg.get("args") or {}
        fn = getattr(self, "cmd_" + cmd, None)
        if fn is None or (cmd.startswith("test_") and not self.test_commands):
            self.reply(cid, False, error=f"unknown command '{cmd}'")
            return
        self.cur = (cmd, time.monotonic(), msg.get("limit") or self.limit_for(cmd))
        log.log(logging.DEBUG if cmd in QUIET_COMMANDS else logging.INFO, "command %s %s", cmd, args)
        try:
            self.reply(cid, True, fn(**args))
        except self.gp.GPhoto2Error as e:
            log.warning("command %s failed: %s (code %s)", cmd, e, e.code)
            self.reply(cid, False, error=str(e), code=e.code)
            if e.code in self.io_codes:
                self.lost(f"{cmd}: {e}")
        except _CmdError as e:
            log.warning("command %s failed: %s", cmd, e)
            self.reply(cid, False, error=str(e), code=e.code)
        except Exception as e:
            log.exception("command %s crashed", cmd)
            self.reply(cid, False, error=f"{type(e).__name__}: {e}")
        finally:
            self.cur = None

    # ---- live view

    def live_step(self):
        gp = self.gp
        if self.min_interval:
            wait = self.min_interval - (time.monotonic() - self.last_frame_time)
            if wait > 0:
                time.sleep(wait)
        found, hook = None, None
        wanted = self.profile.reads_lens_position or self.profile.reads_focal_length
        if wanted and time.monotonic() - self.last_position_read >= FOCUS_POSITION_INTERVAL:
            found, hook = self.position_hook()
        try:
            cam_file = self.camera.capture_preview()
            data = bytes(cam_file.get_data_and_size())   # cam_file must stay alive while copying
            del cam_file
        except gp.GPhoto2Error as e:
            self.frame_fails += 1
            log.debug("live view frame failed: %s (code %s, %d in a row)", e, e.code, self.frame_fails)
            if self.frame_fails >= 5 and e.code in self.io_codes:
                self.lost(f"live view: {e}")
            elif self.frame_fails == LIVE_FAIL_TELL:     # rev 1.14: tell at once (was after 30 failures = 90 s while the camera's menu was open)
                self.emit("error", message=f"live view keeps failing: {e}", code=e.code)
            time.sleep(0.05)
            return
        finally:
            hook = None                                 # dropping the handle removes the log function
        if not data:                                    # rev 1.13 (leftover 11): the camera sometimes answers with 0 bytes
            log.debug("live view frame of 0 bytes skipped")
            time.sleep(0.01)
            return
        self.frame_fails = 0
        self.last_frame_time = time.monotonic()
        self.frame_serial += 1
        if not self.slots.write(self.frame_serial, time.time(), data):
            log.error("live view frame of %d bytes does not fit the shared memory slot", len(data))
        if found is not None:
            self.last_position_read = self.last_frame_time
            for name, values in found.items():            # "focus_position", "focal_length"
                value = values[-1] if values else None
                if value != getattr(self, name):
                    setattr(self, name, value)
                    self.emit(name, value=value)

    def position_hook(self):
        """(list that gets the lens position, handle of the log function that fills it). (None, None) if the log
        function cannot be added: live view goes on without the position."""
        readers = {}
        if self.profile.reads_lens_position:
            readers["focus_position"] = parse_focus_position
        if self.profile.reads_focal_length:
            readers["focal_length"] = parse_focal_length
        found = {name: [] for name in readers}

        def collect(level, domain, string, data=None):
            text = str(string)
            for name, parse in readers.items():
                value = parse(text)
                if value is not None:
                    found[name].append(value)

        try:
            return found, self.gp.check_result(self.gp.gp_log_add_func(self.gp.GP_LOG_DATA, collect))
        except (AttributeError, self.gp.GPhoto2Error) as e:
            log.debug("lens position not read: %s", e)
            return None, None

    def pump_once(self):
        """One step of the background work (a live view frame, if live view is on, and the camera events)."""
        if self.live:
            self.live_step()
        else:
            time.sleep(0.02)
        self.poll_events()

    def send_position(self, position):
        """The AF point, if this camera's position grid is known."""
        if self.profile.can_place and position:
            self.try_set("eoszoomposition", f"{position[0]},{position[1]}", retry=True)

    def live_on(self):
        self.frame_fails = 0
        self.live = True
        self.focus_position, self.focal_length, self.last_position_read = None, None, 0.0      # send them again
        self.live_step()                    # the first capture_preview() starts live view
        if self.frame_fails:
            self.live = False
            raise _CmdError("live view did not start")
        self.emit("live_view", on=True)
        self.send_position(self.af_position or self.profile.centre)

    def live_off(self, centre_af_point=False):
        """Live view off: zoom off, (optionally the AF point back to the middle), viewfinder 0, output TFT."""
        was = self.live
        self.live = False
        if self.zoom and cameras.known(self.profile.zoom_off):
            self.try_set("eoszoom", self.profile.zoom_off, retry=True)
        self.zoom = False
        if centre_af_point and was:         # exit rule, spec 5.2: only works with live view running, at normal zoom
            self.send_position(self.profile.centre)
        self.try_set("viewfinder", 0, retry=True)
        time.sleep(0.5)
        # Rev 1.11: the same clean-up as at connect, with `output` always written. Seen: after the Live view
        # off button the camera screen stayed black until RESET (whose connect runs clean_state); closing the app also brought
        # it back. The old code wrote `output` only when it did not read TFT, an unclean end can leave it at 'Off'.
        self.clean_state(force_output=True)
        if was:
            self.emit("live_view", on=False)

    # ---- events from the camera

    def poll_events(self):
        gp = self.gp
        for _ in range(100):
            try:
                etype, data = self.camera.wait_for_event(1)
            except gp.GPhoto2Error as e:
                log.debug("wait_for_event failed: %s", e)
                if e.code in self.io_codes:
                    self.lost(f"events: {e}")
                return
            if etype == gp.GP_EVENT_TIMEOUT:
                return
            self.on_event(etype, data)

    def on_event(self, etype, data):
        gp = self.gp
        if etype == gp.GP_EVENT_FILE_ADDED:
            if self.expect_files is not None:
                self.expect_files.append((data.folder, data.name))
            else:
                self.queue_camera_file(data.folder, data.name)
        elif etype == gp.GP_EVENT_UNKNOWN:
            text = str(data)
            if text.startswith("Focus Info"):
                self.focus_info += 1
                return
            m = PROP_RE.search(text)
            if m and m.group(2) and m.group(2) not in NOISE_SETTINGS and m.group(3) != UNREADABLE:
                name, value = m.group(2), m.group(3)
                if self.values.get(name) != value:      # the camera repeats the same change
                    self.values[name] = value
                    self.emit("setting_changed", name=name, value=value)
        elif etype == gp.GP_EVENT_CAPTURE_COMPLETE:
            log.debug("capture complete")

    def unique_path(self, folder, name):
        stem, ext = os.path.splitext(name)
        base = Path(folder) / f"{datetime.now():%Y%m%d_%H%M%S}_{stem}{ext.lower() or '.cr3'}"
        path, n = base, 1
        while path.exists():
            path = base.with_name(f"{base.stem}_{n}{base.suffix}")
            n += 1
        return path

    def camera_file_size(self, folder, name):
        """The size the camera reports for a file, or 0 if it does not say."""
        try:
            return int(self.camera.file_get_info(folder, name).file.size or 0)
        except (self.gp.GPhoto2Error, AttributeError, TypeError, ValueError):
            return 0

    def fetch(self, folder, name, dest):
        """Copy one file from the camera to `dest`, flush it to disk and check the size. Returns the size.

        Raises OSError (writing failed) or GPhoto2Error (the camera failed). A partial `dest` is removed."""
        dest = Path(dest)
        try:
            cam_file = self.camera.file_get(folder, name, self.gp.GP_FILE_TYPE_NORMAL)
            data = cam_file.get_data_and_size()
            size = len(data)
            with open(dest, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            del data, cam_file
            written = dest.stat().st_size
            expected = self.camera_file_size(folder, name)
            if size == 0 or written != size or (expected and expected != size):
                raise OSError(f"{dest.name}: {written} bytes written, {size} received, the camera says {expected}")
            return size
        except (OSError, self.gp.GPhoto2Error):
            try:
                dest.unlink()
            except OSError:
                pass
            raise

    def delete_from_camera(self, folder, name):
        """Delete a file from the camera's memory (a few tries). Returns True if it is gone."""
        last = None
        for _ in range(3):
            try:
                self.camera.file_delete(folder, name)
                log.info("deleted %s/%s from the camera", folder, name)
                return True
            except self.gp.GPhoto2Error as e:
                last = e
                time.sleep(0.3)
        log.warning("could not delete %s/%s from the camera: %s", folder, name, last)
        self.emit("error", message=f"{name} could not be deleted from the camera's memory: {last}")
        return False

    def rescue_path(self, name):
        """A free path for `name` in the rescue folder, or None if there is none or it cannot be made."""
        if not self.rescue_folder:
            return None
        try:
            Path(self.rescue_folder).mkdir(parents=True, exist_ok=True)
        except OSError as e:
            log.error("rescue folder %s cannot be made: %s", self.rescue_folder, e)
            return None
        return self.unique_path(self.rescue_folder, name)

    def keep(self, folder, name):
        self.kept.setdefault((folder, name), 0)

    def store(self, folder, name, dest, rescue_only=False):
        """Save one camera file at `dest` (rescue folder if that fails), then delete it from the camera.

        Returns {"path", "name", "ext", "size", "rescued"}. If nothing worked the file stays in the camera, is
        remembered for a later try, and _CmdError is raised. A GPhoto2Error (the camera failed) is raised as it is."""
        dest = Path(dest)
        reasons = []
        where, rescued, size = None, False, 0
        try:
            if not rescue_only:
                try:
                    size = self.fetch(folder, name, dest)
                    where = dest
                except OSError as e:
                    reasons.append(f"{dest.parent}: {e}")
            if where is None:
                rescue = self.rescue_path(name)
                if rescue is None:
                    reasons.append("no usable rescue folder")
                else:
                    try:
                        size = self.fetch(folder, name, rescue)
                        where, rescued = rescue, True
                        log.warning("%s saved in the rescue folder %s (%s)", name, rescue.parent, "; ".join(reasons))
                    except OSError as e:
                        reasons.append(f"{rescue.parent}: {e}")
        except self.gp.GPhoto2Error:
            self.keep(folder, name)
            raise
        if where is None:
            self.keep(folder, name)
            log.error("could not save %s/%s: %s", folder, name, "; ".join(reasons))
            raise _CmdError("could not save the photo (" + "; ".join(reasons) +
                            "). The image is still in the camera: do not switch it off")
        self.delete_from_camera(folder, name)
        return {"path": str(where), "name": name, "ext": os.path.splitext(name)[1].upper() or ".CR3",
                "size": size, "rescued": rescued}

    def store_shot(self, files, dest):
        """Store every file of one shot: the first at `dest`, the others next to it (_1, _2 ...).

        Returns the list of stored files. Raises only if the first one could not be stored."""
        dest = Path(dest)
        out = []
        rescue_only = False
        for i, (folder, name) in enumerate(files):
            target = dest if i == 0 else dest.with_name(f"{dest.stem}_{i}{dest.suffix}")
            try:
                r = self.store(folder, name, target, rescue_only)
            except (_CmdError, self.gp.GPhoto2Error) as e:
                if i == 0:
                    raise
                log.error("the other file of the shot, %s, was not saved: %s", name, e)
                self.emit("error", message=f"{name} could not be saved; it is still in the camera")
                continue
            rescue_only = rescue_only or r["rescued"]
            out.append(r)
        return out

    # ---- files the camera announces by itself (its own shutter button), and files that stayed in the camera

    def queue_camera_file(self, folder, name):
        if not self.download_folder:
            log.warning("new file %s/%s on the camera but no download folder is set", folder, name)
            self.keep(folder, name)             # fetched as soon as there is a folder
            self.emit("error", message=f"new file {name} on the camera, but no download folder is set")
            return
        if self.group is None:
            self.group = {"files": [], "deadline": time.monotonic() + GROUP_SECONDS, "shot_time": time.time()}
        self.group["files"].append((folder, name))

    def part_path(self):
        self.part_seq += 1
        return Path(self.download_folder) / f".incoming_cam_{int(time.time() * 1000)}_{self.part_seq}.part"

    def background_files(self):
        """Idle work of the main loop: finish a group of announced files, retry files that stayed in the camera."""
        g = self.group
        if g is not None and time.monotonic() >= g["deadline"]:
            self.group = None
            self.deliver(g["files"], g["shot_time"])
        self.retry_kept()

    def deliver(self, files, shot_time):
        t0 = time.monotonic()
        try:
            stored = self.store_shot(files, self.part_path())
        except _CmdError as e:
            self.emit("error", message=str(e))
            return
        except self.gp.GPhoto2Error as e:
            log.error("download of %s failed: %s", files[0][1], e)
            self.emit("error", message=f"download of {files[0][1]} failed: {e}", code=e.code)
            if e.code in self.io_codes:
                self.lost(f"download: {e}")
            return
        log.info("new file from the camera's shutter: %s (%.2f s)", [r["path"] for r in stored], time.monotonic() - t0)
        self.emit("new_file", files=stored, path=stored[0]["path"], size=sum(r["size"] for r in stored),
                  source="camera", shot_time=shot_time)

    def retry_kept(self):
        if not self.kept or not self.download_folder or time.monotonic() < self.next_retry:
            return
        self.next_retry = time.monotonic() + KEPT_RETRY_SECONDS
        for (folder, name), tries in list(self.kept.items()):
            try:
                r = self.store(folder, name, self.part_path())
            except (_CmdError, self.gp.GPhoto2Error) as e:
                tries += 1
                self.kept[(folder, name)] = tries
                log.warning("retry %d of saving %s/%s failed: %s", tries, folder, name, e)
                if tries >= KEPT_RETRIES:
                    del self.kept[(folder, name)]
                    log.error("giving up on %s/%s", folder, name)
                    self.emit("error", message=f"{name} is no longer in the camera and was not saved")
                continue
            self.kept.pop((folder, name), None)
            log.info("%s, which stayed in the camera, is saved now: %s", name, r["path"])
            self.emit("new_file", files=[r], path=r["path"], size=r["size"], source="kept", shot_time=time.time())

    # ---- connection

    def open_camera(self, tries=4):
        """camera.init() with a few tries (after a killed worker the USB device may need a moment).

        Before every try: `gio mount -s gphoto2`, because GNOME grabs the camera each time it appears on the bus.
        """
        gp = self.gp
        last = None
        for attempt in range(1, tries + 1):
            release_from_gnome()
            camera = gp.Camera()
            try:
                camera.init()
                self.camera = camera
                return
            except gp.GPhoto2Error as e:
                last = e
                if tries > 1:
                    log.warning("camera.init() failed (try %d of %d): %s (code %s)", attempt, tries, e, e.code)
                if attempt < tries:
                    time.sleep(1.0)
        raise last

    def clean_state(self, force_output=False):
        """Undo whatever a killed worker may have left on the camera (all best effort).

        force_output: write `output` = TFT even if it already reads TFT (live_off, rev 1.11: after live view the read can
        say TFT while the camera's screen stays dark; a Reset, which runs this at connect, brought the screen back)."""
        for name, value in (("eosremoterelease", "Release Full"), ("eosremoterelease", "Release Half"),
                            ("cancelautofocus", 1), ("manualfocusdrive", "None"),
                            ("eoszoom", self.profile.zoom_off), ("viewfinder", 0)):
            if name != "eoszoom" or cameras.known(value):
                self.try_set(name, value)
        if force_output or self.read("output") != "TFT":
            self.try_set("output", "TFT", retry=True)

    def configure(self):
        """Capture target Internal RAM (spec 7.3). The image quality is left as the user set it (rev 1.8)."""
        for name, wanted in (("capturetarget", "Internal RAM"),):
            if self.read(name) == wanted:
                continue
            try:
                self.set(name, wanted, retry=True)
                log.info("%s set to %r", name, wanted)
            except self.gp.GPhoto2Error as e:
                log.error("cannot set %s to %r: %s", name, wanted, e)
                self.emit("error", message=f"cannot set {name} to {wanted}: {e}", code=e.code)

    def read_all(self):
        """Every setting of the camera: name -> info dict (first one wins for duplicate names)."""
        gp = self.gp
        types = {gp.GP_WIDGET_TEXT: "TEXT", gp.GP_WIDGET_RANGE: "RANGE", gp.GP_WIDGET_TOGGLE: "TOGGLE",
                 gp.GP_WIDGET_RADIO: "RADIO", gp.GP_WIDGET_MENU: "MENU", gp.GP_WIDGET_BUTTON: "BUTTON",
                 gp.GP_WIDGET_DATE: "DATE"}
        containers = (gp.GP_WIDGET_WINDOW, gp.GP_WIDGET_SECTION)
        out = {}

        def walk(widget, path):
            wtype = widget.get_type()
            here = f"{path}/{widget.get_name()}"
            if wtype in containers:
                for i in range(widget.count_children()):
                    walk(widget.get_child(i), here)
                return
            info = {"name": widget.get_name(), "path": here, "label": widget.get_label(),
                    "type": types.get(wtype, str(wtype)), "readonly": bool(widget.get_readonly()),
                    "value": None, "choices": None}
            if wtype != gp.GP_WIDGET_BUTTON:
                try:
                    info["value"] = widget.get_value()
                except gp.GPhoto2Error:
                    pass
            if wtype in (gp.GP_WIDGET_RADIO, gp.GP_WIDGET_MENU):
                info["choices"] = [widget.get_choice(i) for i in range(widget.count_choices())]
            elif wtype == gp.GP_WIDGET_RANGE:
                info["choices"] = list(widget.get_range())
            out.setdefault(info["name"], info)

        walk(self.camera.get_config(), "")
        return out

    def remember_values(self, settings):
        for name, info in settings.items():
            if info["value"] is not None:
                self.values[name] = str(info["value"])

    def close_camera(self):
        cam, self.camera = self.camera, None
        if cam is not None:
            try:
                cam.exit()
            except self.gp.GPhoto2Error as e:
                log.debug("camera.exit() failed: %s", e)

    def lost(self, reason):
        """The camera is gone (cable pulled, switched off)."""
        if not self.connected:
            return
        log.error("camera lost: %s", reason)
        self.resume_live = self.live
        self.connected = False
        self.live = False
        self.close_camera()
        self.camera = _LostCamera(self.gp)
        self.next_reconnect = time.monotonic() + 2.0
        self.emit("disconnected", reason=reason)

    def try_reconnect(self):
        """After the camera was lost: try again every 2 seconds, one try each time (spec 11.4)."""
        self.next_reconnect = time.monotonic() + 2.0
        try:
            self.cmd_connect(live_view=self.resume_live, tries=1,
                             fps=1.0 / self.min_interval if self.min_interval else None)
            self._claim_told = False
        except Exception as e:
            log.debug("reconnect failed: %s", e)
            if ("claim" in str(e).lower() or "-53" in str(e)) and not getattr(self, "_claim_told", False):
                self._claim_told = True                 # rev 1.13: another program holds the camera: say so once
                self.emit("error", message=str(e), code=-53)

    # ---- commands

    def cmd_connect(self, live_view=True, download_folder=None, position=None, rescue_folder=None, tries=4, fps=None):
        # What the caller gives is kept before anything can fail: when the camera is not ready now, try_reconnect()
        # connects later with none of it, and the photos of the camera's own button still need their folder.
        if download_folder:
            self.download_folder = str(download_folder)
            self.make_folder(self.download_folder, "destination folder")
        if rescue_folder:
            self.rescue_folder = str(rescue_folder)
        if position:
            self.af_position = (int(position[0]), int(position[1]))
        if self.connected:
            settings = self.read_all()
            self.remember_values(settings)
            return {"model": self.model, "already_connected": True}
        self.want_connected = True
        self.resume_live = bool(live_view)
        self.min_interval = (1.0 / fps) if fps else 0.0
        self.open_camera(tries)
        try:
            self.model = self.camera.get_abilities().model
            self.profile = cameras.camera_for(self.model)
            self.clean_state()
            self.configure()
            settings = self.read_all()
        except self.gp.GPhoto2Error:
            self.close_camera()
            raise
        self.remember_values(settings)
        if self.af_position is None:
            self.af_position = self.profile.centre
        self.connected = True
        self.zoom = False
        log.info("connected: %s, %d settings", self.model, len(settings))
        self.emit("connected", model=self.model, settings=settings)
        if live_view:
            self.live_on()
        return {"model": self.model, "settings": len(settings), "live_view": self.live}

    def cmd_ping(self):
        return "pong"

    def cmd_disconnect(self):
        self.want_connected = False
        if self.connected:
            self.live_off(centre_af_point=True)
            self.connected = False
            self.close_camera()
            self.emit("disconnected", reason="requested")
        return {}

    def cmd_shutdown(self):
        try:
            self.cmd_disconnect()
        finally:
            self.stopping = True
        return {}

    def cmd_get_settings(self, names=None):
        self.require_connected()
        if names is None:
            settings = self.read_all()
            self.remember_values(settings)
            return settings
        out = {}
        for name in names:
            w = self.camera.get_single_config(name)
            info = {"name": name, "value": w.get_value(), "choices": None}
            if w.get_type() in (self.gp.GP_WIDGET_RADIO, self.gp.GP_WIDGET_MENU):
                info["choices"] = [w.get_choice(i) for i in range(w.count_choices())]
            out[name] = info
        return out

    def cmd_set_setting(self, name, value, retries=None):
        self.require_connected()
        tries = self.set(name, value, retry=True, attempts=retries)
        return {"name": name, "value": self.read(name), "tries": tries}

    def cmd_live_view(self, on, fps=None):
        self.require_connected()
        self.min_interval = (1.0 / fps) if fps else 0.0
        self.resume_live = bool(on)
        if on and not self.live:
            self.live_on()
        elif not on and self.live:
            self.live_off()
            self.restart_session()
        return {"live_view": self.live}

    def restart_session(self):
        """Close the camera session and open it again, after live view was switched off by the user (rev 1.12).

        Seen: after "Live view: off" the camera's own screen stayed black; closing the app or pressing RESET
        brought it back, but the same clean-up without a new session (rev 1.11) did not. So the screen only returns when the
        session is closed (camera.exit() lets the camera leave its remote mode) and opened again. This is a RESET without the
        worker restart and the USB reset: the settings, the folders and the AF point of the worker stay as they are, nothing is
        sent to the window (the camera is the same, the values are the same). If the camera does not come back the normal
        reconnect takes over (lost())."""
        t0 = time.monotonic()
        self.close_camera()
        try:
            self.open_camera(3)
            self.clean_state(force_output=True)
            self.configure()
        except self.gp.GPhoto2Error as e:
            log.error("restarting the camera session after live view failed: %s", e)
            self.lost(f"restarting the session after live view: {e}")
            return
        self.zoom = False
        log.info("camera session restarted after live view off (%.1f s)", time.monotonic() - t0)

    def make_folder(self, path, what):
        """Make a folder; a failure is reported but never stops the connect (shots are saved in the rescue folder)."""
        try:
            Path(path).mkdir(parents=True, exist_ok=True)
        except OSError as e:
            log.error("%s %s cannot be made: %s", what, path, e)
            self.emit("error", message=f"The {what} {path} cannot be made: {e}")

    def cmd_set_download_folder(self, path, rescue_folder=None):
        self.download_folder = str(path)
        self.make_folder(self.download_folder, "destination folder")
        if rescue_folder:
            self.rescue_folder = str(rescue_folder)
        return {"download_folder": self.download_folder, "rescue_folder": self.rescue_folder}

    def cmd_list_files(self):
        """Read only: the files in the camera's memory (for the tests), and the files that could not be saved yet."""
        self.require_connected()
        out, error = [], None

        def walk(folder, depth):
            for item in self.camera.folder_list_files(folder):
                name = item[0] if isinstance(item, (tuple, list)) else str(item)
                try:
                    size = self.camera_file_size(folder, name)
                except Exception:
                    size = 0
                out.append({"folder": folder, "name": name, "size": size})
            if depth < 3:
                for item in self.camera.folder_list_folders(folder):
                    sub = item[0] if isinstance(item, (tuple, list)) else str(item)
                    walk(folder.rstrip("/") + "/" + sub, depth + 1)

        try:
            walk("/", 0)
        except self.gp.GPhoto2Error as e:
            error = f"{e} (code {e.code})"
        return {"files": out, "kept": [f"{f}/{n}" for f, n in self.kept], "error": error}

    def cmd_set_magnification(self, on):
        self.require_connected()
        value = self.profile.zoom_on if on else self.profile.zoom_off
        if not cameras.known(value) or (on and not self.profile.can_magnify):
            raise _CmdError("the magnified view is not available for this camera")
        self.set("eoszoom", value, retry=True)
        self.zoom = bool(on)
        return {"magnified": self.zoom}

    def cmd_set_position(self, x, y, window=False):
        self.require_connected()
        if not self.profile.can_place:
            raise _CmdError("the AF point cannot be moved on this camera yet")
        self.set("eoszoomposition", f"{int(x)},{int(y)}", retry=True)
        if not window:
            self.af_position = (int(x), int(y))
        return {}

    def cmd_manual_focus(self, direction, size):
        self.require_connected()
        if direction not in ("near", "far") or size not in (1, 2, 3):
            raise _CmdError(f"bad focus step {direction!r} {size!r}")
        self.set("manualfocusdrive", f"{direction.capitalize()} {size}", retry=True)
        self.try_set("manualfocusdrive", "None", retry=True)
        return {}

    def cmd_autofocus(self):
        """AF once (autofocusdrive), finished by the 'Focus Info' event; always followed by cancelautofocus."""
        self.require_connected()
        start_focus = self.focus_info
        t0 = time.monotonic()
        self.set("autofocusdrive", 1, retry=True)
        try:
            done_at = None
            while self.connected and time.monotonic() - t0 < 4.0:
                self.pump_once()
                if self.focus_info > start_focus and done_at is None:
                    done_at = time.monotonic()
                if done_at is not None and time.monotonic() - done_at > 0.3:
                    break
        finally:
            self.set("cancelautofocus", 1, retry=True)
        return {"seconds": time.monotonic() - t0, "focus_events": self.focus_info - start_focus}

    def cmd_capture(self, path, autofocus=True):
        """Shoot and save the file(s) of the shot at `path` (a temporary name) and next to it.

        autofocus=False: no focusing (Press Full MF). The reply has "files": one entry per file the camera made."""
        self.require_connected()
        dest = Path(path)
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            log.warning("%s cannot be made: %s (the rescue folder will be used)", dest.parent, e)
        t0 = time.monotonic()
        shot_time = time.time()
        if autofocus:
            # libgphoto2 does a half-press with AF first, then the shot; the file arrives inside the call
            cp = self.camera.capture(self.gp.GP_CAPTURE_IMAGE)
            files = [(cp.folder, cp.name)]
            files += [f for f in self.more_files() if f != files[0]]
            mode = "af"
        else:
            files = self.capture_without_af()
            mode = "mf"
        stored = self.store_shot(files, dest)
        size = sum(r["size"] for r in stored)
        seconds = time.monotonic() - t0
        log.info("captured %s (%s, %.1f MB, %.2f s)", [r["path"] for r in stored], mode, size / 1e6, seconds)
        self.zoom = False                   # the camera drops the magnification at the shot (findings 12.13)
        return {"path": stored[0]["path"], "size": size, "seconds": seconds, "mode": mode, "files": stored,
                "shot_time": shot_time, "magnified": False}

    def more_files(self):
        """Other files of the same shot that the camera has already announced (no waiting: RAW only gives none)."""
        extra = []
        self.expect_files = extra
        try:
            self.poll_events()
        finally:
            self.expect_files = None
        return extra

    def capture_without_af(self):
        """eosremoterelease 'Press Full MF', wait for the file, release (test 12.11). Returns [(folder, name), ...]."""
        files = []
        self.expect_files = files
        t0 = time.monotonic()
        limit = self.exposure_seconds() + 8.0
        try:
            self.set("eosremoterelease", "Press Full MF", retry=True)
            while self.connected and not files and time.monotonic() - t0 < limit:
                self.pump_once()
            if files:
                self.poll_events()              # a second file of the same shot may be in the same batch
        finally:
            self.expect_files = None
            self.try_set("eosremoterelease", "Release Full", retry=True)
            self.try_set("eosremoterelease", "Release Half", retry=True)
        if not files:
            self.require_connected()
            raise _CmdError(f"no file arrived within {limit:.0f} s")
        return list(files)

    def cmd_test_hang(self):
        """Test only: block forever inside the worker, as a frozen libgphoto2 call would."""
        while True:
            time.sleep(1.0)

    def require_connected(self):
        if not self.connected:
            raise _CmdError("camera is not connected")
