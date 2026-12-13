# 1.0
"""One running copy (editor spec 3 and 7.5): a second start hands its file to the copy that runs and ends.

No Qt here: run.sh calls "python -m app.instance [file]" (exit code 0: handed over) and main.py uses the same functions.
The running copy listens on a socket in the user's runtime folder (see app/main.py)."""

import json
import os
import socket
import sys
from pathlib import Path


def socket_path():
    name = os.environ.get("SHOOT_INSTANCE", "shoot")         # the tests use a name of their own
    folder = os.environ.get("XDG_RUNTIME_DIR") or str(Path.home() / ".cache" / "shoot")
    return str(Path(folder) / f"{name}.sock")


def message(path, token=None):
    return (json.dumps({"file": None if path is None else str(Path(path).absolute()), "token": token}) + "\n").encode()


def hand_over(path=None, address=None):
    """True when a running copy took the file (or, without a file, came to the front)."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(10.0)
            s.connect(address or socket_path())
            s.sendall(message(path, os.environ.get("XDG_ACTIVATION_TOKEN")))
            return s.recv(16).startswith(b"ok")
    except OSError:
        return False


def file_argument(argv):
    """The file of the command line (the first word that is not an option), or None."""
    for a in argv:
        if a and not a.startswith("-"):
            return Path(a[7:] if a.startswith("file://") else a).absolute()
    return None


if __name__ == "__main__":
    sys.exit(0 if hand_over(file_argument(sys.argv[1:])) else 1)
