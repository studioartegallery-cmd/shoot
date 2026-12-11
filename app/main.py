# 1.1
"""Shoot start-up (Phase 2).

Run from the project folder:  python -m app.main   (run.sh does this).

IMPORTANT: this module must not import Qt at the top level. The camera worker is started with the "spawn" method,
which imports this module again inside the worker process (as __mp_main__). Everything Qt is imported inside main(),
and the `if __name__ == "__main__":` guard keeps the worker from starting a second window.
"""

import logging
import signal
import sys


def main():
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from app.camera import setup_logging
    from app.ui.main_window import MainWindow
    from app.ui.theme import apply_theme

    setup_logging()
    log = logging.getLogger("shoot.ui")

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
    window.show()
    window.start()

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
