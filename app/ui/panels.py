# 1.1
"""Window parts without content yet (Phase 2): the empty placeholder panels and the "Camera not found" panel."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QLabel, QPushButton, QVBoxLayout, QWidget


class PlaceholderPanel(QFrame):
    """An empty box with a title. Left sidebar, right sidebar, focus meter bar and control box use it until
    their own phase fills them."""

    def __init__(self, title, parent=None):
        super().__init__(parent)
        self.setObjectName("panel")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.title_label = QLabel(title)
        self.title_label.setObjectName("panelTitle")
        layout.addWidget(self.title_label)
        layout.addStretch(1)


class CameraNotFoundPanel(QWidget):
    """Shown in the centre when the camera cannot be used (spec 11.1 to 11.3): what is wrong in plain words, what to do, the
    technical text in small grey, and a Retry button. Rev 1.1 (Phase 9): the texts come from app/errors.py (Explained)."""

    retry = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.addStretch(1)
        self.title_label = QLabel("Camera not found")
        self.title_label.setObjectName("notFoundTitle")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message_label = QLabel("")
        self.message_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message_label.setWordWrap(True)
        self.hint_label = QLabel("")
        self.hint_label.setObjectName("notFoundDetail")
        self.hint_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hint_label.setWordWrap(True)
        self.detail_label = QLabel("")
        self.detail_label.setObjectName("notFoundDetail")
        self.detail_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.detail_label.setWordWrap(True)
        self.button = QPushButton("Retry")
        self.button.clicked.connect(self.retry.emit)
        layout.addWidget(self.title_label)
        layout.addSpacing(6)
        layout.addWidget(self.message_label)
        layout.addWidget(self.hint_label)
        layout.addSpacing(12)
        layout.addWidget(self.button, 0, Qt.AlignmentFlag.AlignCenter)
        layout.addSpacing(18)
        layout.addWidget(self.detail_label)
        layout.addStretch(1)

    def set_problem(self, explained):
        """explained: app.errors.Explained."""
        self.title_label.setText(explained.title)
        self.message_label.setText(explained.message)
        self.hint_label.setText(explained.hint)
        self.hint_label.setVisible(bool(explained.hint))
        self.detail_label.setText(f"Technical: {explained.technical}" if explained.technical else "")
        self.detail_label.setVisible(bool(explained.technical))

    def set_detail(self, text):
        """Older call: only a technical text (shown as it is)."""
        self.detail_label.setText(text)

    def set_busy(self, busy):
        """While a connect attempt runs: the button is off and the text says so."""
        self.button.setEnabled(not busy)
        self.button.setText("Connecting..." if busy else "Retry")
