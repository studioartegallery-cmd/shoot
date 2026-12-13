# 1.0
"""The small notice at the start of the program: which folder the photos of this session go to, the default folder when no
session folder is chosen. "Change…" chooses another one right there."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QVBoxLayout

from app.ui import theme


class SessionNotice(QDialog):
    def __init__(self, settings, change, parent=None):
        """change: function() that lets the user choose a session folder."""
        super().__init__(parent)
        self.setWindowTitle("Session folder")
        self.setModal(True)
        self.setMinimumWidth(560)
        self._settings = settings
        v = QVBoxLayout(self)
        v.setContentsMargins(20, 18, 20, 14)
        v.setSpacing(8)
        self.heading = QLabel("")
        self.heading.setObjectName("rowName")
        self.folder = QLabel("")
        self.folder.setStyleSheet("font-size: 22px; font-weight: bold;")
        self.path = QLabel("")
        self.path.setObjectName("rowName")
        self.path.setWordWrap(True)
        self.note = QLabel("")
        self.note.setWordWrap(True)
        self.note.setStyleSheet(f"color: {theme.WARNING};")
        for w in (self.heading, self.folder, self.path, self.note):
            w.setTextFormat(Qt.TextFormat.PlainText)
            v.addWidget(w)
        buttons = QDialogButtonBox()
        self.change_button = buttons.addButton("Change…", QDialogButtonBox.ButtonRole.ActionRole)
        self.ok_button = buttons.addButton(QDialogButtonBox.StandardButton.Ok)
        self.change_button.setAutoDefault(False)
        self.ok_button.setDefault(True)
        self.change_button.clicked.connect(lambda: (change(), self.show_folder()))
        buttons.accepted.connect(self.accept)
        v.addWidget(buttons)
        self.show_folder()
        self.ok_button.setFocus()

    def show_folder(self):
        s = self._settings
        self.heading.setText("Current session folder" if s.in_session else "No session folder. Photos go to the default folder:")
        self.folder.setText(s.shot_folder.name or str(s.shot_folder))
        self.path.setText(str(s.shot_folder) + ("" if s.in_session else "   (one folder per day inside it)"))
        self.note.setText(f"The session folder {s.session_folder} is not there (is its drive plugged in?)."
                          if s.session_missing else "")
        self.note.setVisible(s.session_missing)
