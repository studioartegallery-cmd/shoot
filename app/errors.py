# 1.1
"""Plain words for camera problems (spec chapter 11, Phase 9). No Qt.

explain(text, code, context) turns what libgphoto2 or the camera layer says (for example "[-105] Unknown model") into
a title, a sentence, a hint and the technical text, for the "Camera not found" panel. The raw text always stays available
(technical, and in the log).
  context "connect": the start-up or a Retry; "reset": a RESET or an automatic reset that did not bring the camera back.
explain_event(message, code) does the same for the short notes of the status line (error events of the worker) and says
which kind of note it is, so the window can take a note away again when the problem is gone (kind "live_fail": live view
frames fail; the note goes when a frame arrives again).
"""

from collections import namedtuple

Explained = namedtuple("Explained", "kind title message hint technical")

CLAIM = ("could not claim", "[-53]", "claim the usb")
NOT_FOUND = ("unknown model", "[-105]", "no camera found", "could not find any device", "-105")
GONE = ("no device", "[-52]", "could not find the requested device", "worker process ended", "worker ended")
SILENT = ("timeout", "[-10]", "not ready", "0xa102", "no reply", "no answer", "frozen", "did not finish", "worker is silent")


def _has(text, words):
    t = text.lower()
    return any(w in t for w in words)


def explain(text, code=None, context="connect"):
    text = str(text or "").strip()
    if _has(text, CLAIM) or code == -53:
        return Explained("in_use", "The camera is in use by another program",
                         "Another program has the camera, so Shoot cannot use it. Close that program, then press Retry.",
                         "Close the camera window of GNOME Files, darktable's camera import or tethering, Canon EOS Utility "
                         "and any other copy of this app.", text)
    if context == "reset":
        return Explained("reset_failed", "The camera did not come back after the reset",
                         "Switch the camera off and on, then press Retry.",
                         "If it still does not come back, unplug the USB cable and plug it in again.", text)
    if _has(text, NOT_FOUND) or code == -105:
        return Explained("not_found", "Camera not found",
                         "Switch the camera on and check the USB cable, then press Retry.",
                         "The camera must be switched on and connected with a data cable. If it was on a moment ago, "
                         "switch it off and on.", text)
    if _has(text, GONE) or code == -52:
        return Explained("gone", "The camera was disconnected",
                         "Check the USB cable and the camera's power, then press Retry.",
                         "Shoot reconnects by itself when the camera comes back.", text)
    if _has(text, SILENT) or code == -10:
        return Explained("silent", "The camera does not answer",
                         "Switch the camera off and on, then press Retry.",
                         "A menu on the camera or a long exposure can also keep it from answering for a while.", text)
    return Explained("other", "The camera cannot be used",
                     "Press Retry. If it keeps failing, switch the camera off and on.", "", text)


def explain_event(message, code=None):
    """(text for the status line, kind). kind: "live_fail", "in_use" or "" (the message is used as it is)."""
    message = str(message or "").strip()
    low = message.lower()
    if "live view keeps failing" in low:
        # the camera answers "not ready" or "unspecified error" while its own menu is open: whatever the code, say so (rev 1.1)
        detail = message.split(":", 1)[-1].strip()
        return (f"Live view paused: the camera is not answering ({detail}). If a menu is open on the camera, close it; "
                "live view goes on by itself.", "live_fail")
    if _has(message, CLAIM) or code == -53:
        return ("The camera is in use by another program: close it (GNOME Files, darktable's camera import, Canon EOS "
                "Utility).", "in_use")
    return message, ""
