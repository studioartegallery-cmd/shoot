# 2.0
"""Shoot start-up (Phase 2).

Run from the project folder:  python -m app.main [file.CR3 | file.sht]   (run.sh does this).

Rev 2.0 (the editor): a file argument opens straight in the editor (the camera is not touched until the editor is left);
a second start hands its file to the copy that runs (app/instance.py) and ends.

IMPORTANT: this module must not import Qt at the top level. The camera worker is started with the "spawn" method,
which imports this module again inside the worker process (as __mp_main__). Everything Qt is imported inside main(),
and the `if __name__ == "__main__":` guard keeps the worker from starting a second window.
"""

import json
import logging
import os
import signal
import sys


def serve(app, window):
    """Listen for a second start (editor spec 3): it sends its file, this copy opens it and comes to the front."""
    from PySide6.QtCore import QTimer
    from PySide6.QtNetwork import QLocalServer

    from app import instance

    log = logging.getLogger("shoot.ui")
    server = QLocalServer(app)
    server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
    address = instance.socket_path()
    QLocalServer.removeServer(address)              # left over by a copy that did not end properly
    if not server.listen(address):
        log.warning("a second start cannot reach this copy: %s", server.errorString())

    def read(conn):
        if not conn.canReadLine():
            return
        try:
            data = json.loads(bytes(conn.readLine()).decode())
            path, token = data.get("file"), data.get("token")
        except (ValueError, AttributeError) as e:
            log.warning("unreadable request of a second start: %s", e)
            conn.abort()
            return
        conn.write(b"ok\n")
        conn.flush()
        conn.disconnectFromServer()
        if token:
            os.environ["XDG_ACTIVATION_TOKEN"] = token      # lets the window come to the front on Wayland
        QTimer.singleShot(0, lambda: window.handover(path))

    def connected():
        while server.hasPendingConnections():
            conn = server.nextPendingConnection()
            conn.readyRead.connect(lambda c=conn: read(c))
            read(conn)

    server.newConnection.connect(connected)
    return server


def main():
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from app import instance
    from app.camera import setup_logging
    from app.ui.main_window import MainWindow
    from app.ui.theme import apply_theme

    setup_logging()
    log = logging.getLogger("shoot.ui")
    path = instance.file_argument(sys.argv[1:])
    if instance.hand_over(path):
        log.info("a copy is already running: handed over %s", path or "(no file)")
        return 0

    def log_exception(exc_type, exc, tb):
        log.error("uncaught exception", exc_info=(exc_type, exc, tb))
        sys.__excepthook__(exc_type, exc, tb)

    sys.excepthook = log_exception

    app = QApplication(sys.argv)
    app.setApplicationName("Shoot")
    app.setDesktopFileName("shoot")            # ties the window to the menu entry and its icon (Phase 9, install_desktop.sh)
    from PySide6.QtGui import QIcon
    from app.assets import icon_files
    icon = QIcon()
    for f in icon_files():
        icon.addFile(str(f))
    if not icon.isNull():
        app.setWindowIcon(icon)
    apply_theme(app)

    window = MainWindow()
    server = serve(app, window)
    window.show()
    if path is None:
        window.start()
        window.show_session_notice()
    else:
        window.open_in_editor_view(path)        # straight into the editor; the camera starts when it is left

    # Ctrl+C or a terminate signal in the terminal closes the window the normal way (so the camera is released).
    signal.signal(signal.SIGINT, lambda *args: window.close())
    signal.signal(signal.SIGTERM, lambda *args: window.close())
    wake = QTimer()                     # lets Python run its signal handlers while Qt is in its event loop
    wake.start(200)
    wake.timeout.connect(lambda: None)

    log.info("Shoot started")
    code = app.exec()
    log.info("Shoot ended, exit code %s", code)
    return code


if __name__ == "__main__":
    sys.exit(main())
