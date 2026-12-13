# 1.6
"""The left sidebar (spec 6.2, Phase 3): two titled sections, "Camera" and "Metadata", one row per setting.

Rev 1.6: "Session folder" above the gear, with "Change…" and, while one is chosen, "Default".
         In a low window the picture gets smaller, so that every row stays readable.
Rev 1.5: a gear button at the bottom left opens the settings (signal settings_requested).
Rev 1.4: the picture is the "Shoot!" version (assets/logo-560.png); position and size as in 1.3.
Rev 1.3: top left and 2.5 times bigger (280 px).
Rev 1.2 (Phase 9): the program's icon at the top left, above the "Camera" section (LOGO_SIZE pixels, from app/assets.py).

Display only. refresh(state) puts the text of every row from a CameraState; a label is only touched when its text
or style really changes, so a value that does not change never flickers. Warning rows (lens switch on MF, image quality
not RAW, low battery) are drawn in the warning colour, and all values are dimmed while the camera is disconnected.
"""

import math
from pathlib import Path

from PySide6.QtCore import QPointF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from app.assets import logo_file
from app.camstate import CAMERA_ROWS, METADATA_ROWS
from app.ui import theme


LOGO_SIZE = 280
LOGO_LEAST = 80
GEAR_SIZE = 40              # the drawn gear
GEAR_BUTTON = 52            # the area that can be clicked
GEAR_TEETH = 8


def gear_icon(size, color):
    """A gear drawn here, so it looks the same on every system (no icon theme or emoji font needed)."""
    ratio = 3                                                   # drawn larger, sharp on a high-resolution screen
    pix = QPixmap(size * ratio, size * ratio)
    pix.fill(Qt.GlobalColor.transparent)
    c = size * ratio / 2.0
    outline = QPainterPath()
    step = 2 * math.pi / GEAR_TEETH
    for i in range(GEAR_TEETH):                                 # per tooth: up the flank, across the top, down, the gap
        for turn, radius in ((-0.32, 0.72), (-0.18, 0.98), (0.18, 0.98), (0.32, 0.72)):
            a = (i + turn) * step
            point = QPointF(c + c * radius * math.cos(a), c + c * radius * math.sin(a))
            if outline.elementCount():
                outline.lineTo(point)
            else:
                outline.moveTo(point)
    outline.closeSubpath()
    hole = QPainterPath()
    hole.addEllipse(QPointF(c, c), c * 0.32, c * 0.32)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.fillPath(outline.subtracted(hole), QColor(color))
    painter.end()
    return QIcon(pix)


class SettingsSidebar(QFrame):
    settings_requested = Signal()
    session_change_requested = Signal()
    session_default_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("panel")
        self._rows = {}             # key -> (row widget, value label)
        self._styles = {}           # key -> style text last applied
        self._texts = {}
        self._shown = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 2)
        layout.setSpacing(0)
        self._logo = self._logo_pix = None
        logo_path = logo_file()                         # a larger file, scaled down smoothly (sharp on a high-resolution screen)
        if logo_path is not None:
            logo = QLabel()
            logo.setObjectName("logo")
            pix = QPixmap(str(logo_path)).scaled(LOGO_SIZE, LOGO_SIZE, Qt.AspectRatioMode.KeepAspectRatio,
                                                 Qt.TransformationMode.SmoothTransformation)
            logo.setPixmap(pix)
            logo.setFixedSize(pix.size())
            self._logo, self._logo_pix = logo, pix
            top = QHBoxLayout()
            top.setContentsMargins(8, 6, 8, 2)
            top.addWidget(logo)
            top.addStretch(1)
            layout.addLayout(top)
        for title, rows in (("Camera", CAMERA_ROWS), ("Metadata", METADATA_ROWS)):
            head = QLabel(title)
            head.setObjectName("sectionTitle")
            layout.addWidget(head)
            for row in rows:
                layout.addWidget(self._make_row(row))
        layout.addStretch(1)
        self._add_session(layout)
        self.settings_button = QPushButton()
        self.settings_button.setObjectName("gear")
        self.settings_button.setIcon(gear_icon(GEAR_SIZE, theme.TEXT))
        self.settings_button.setIconSize(QSize(GEAR_SIZE, GEAR_SIZE))
        self.settings_button.setFixedSize(GEAR_BUTTON, GEAR_BUTTON)
        self.settings_button.setToolTip("Settings (Ctrl + ,)")
        self.settings_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.settings_button.clicked.connect(self.settings_requested.emit)
        bottom = QHBoxLayout()
        bottom.setContentsMargins(8, 0, 8, 0)
        bottom.addWidget(self.settings_button)
        bottom.addStretch(1)
        layout.addLayout(bottom)
        self.refresh(None)

    def _fit_logo(self):
        """The picture takes what the rows leave of the height, at most LOGO_SIZE."""
        if self._logo is None:
            return
        self.layout().activate()
        rest = self.layout().totalMinimumSize().height() - self._logo.height()
        size = max(LOGO_LEAST, min(LOGO_SIZE, self.height() - rest))
        if size != self._logo.height():
            self._logo.setPixmap(self._logo_pix.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio,
                                                       Qt.TransformationMode.SmoothTransformation))
            self._logo.setFixedSize(size, size)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_logo()

    def _add_session(self, layout):
        head = QLabel("Session folder")
        head.setObjectName("sectionTitle")
        layout.addWidget(head)
        box = QWidget()
        box.setObjectName("row")
        v = QVBoxLayout(box)
        v.setContentsMargins(8, 3, 8, 3)
        v.setSpacing(1)
        self.session_name = QLabel("-")
        self.session_name.setObjectName("rowValue")
        self.session_place = QLabel("")
        self.session_place.setObjectName("rowName")
        for label in (self.session_name, self.session_place):
            label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            v.addWidget(label)
        line = QHBoxLayout()
        line.setContentsMargins(0, 2, 0, 0)
        self.session_change = QPushButton("Change…")
        self.session_change.setToolTip("Choose the folder for this session")
        self.session_default = QPushButton("Default")
        self.session_default.setToolTip("No session folder: back to the Default Folder")
        for button, signal in ((self.session_change, self.session_change_requested),
                               (self.session_default, self.session_default_requested)):
            button.setObjectName("histBtn")
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.clicked.connect(signal.emit)
            line.addWidget(button)
        v.addLayout(line)
        layout.addWidget(box)

    def set_session(self, settings):
        """The folder new photos go to: its name, and below it where it is."""
        folder = settings.shot_folder
        name = folder.name or str(folder)
        place = str(folder.parent).replace(str(Path.home()), "~", 1)
        if settings.session_missing:
            missing = Path(settings.session_folder).name
            name, place = f"{name}  (default)", f"{missing} is not there"
        elif not settings.in_session:
            name = f"{name}  (default)"
        for label, text in ((self.session_name, name), (self.session_place, place)):
            label.setText(label.fontMetrics().elidedText(text, Qt.TextElideMode.ElideMiddle, 300))
        tip = settings.session_folder if settings.session_missing else str(folder)
        self.session_name.setToolTip(tip)
        self.session_place.setToolTip(tip)
        self.session_place.setStyleSheet(f"color: {theme.WARNING};" if settings.session_missing else "")
        self.session_default.setVisible(bool(settings.session_folder))
        self._fit_logo()

    def _make_row(self, row):
        widget = QWidget()
        widget.setObjectName("row")
        h = QHBoxLayout(widget)
        h.setContentsMargins(8, 3, 8, 3)
        h.setSpacing(8)
        name = QLabel(row.label)
        name.setObjectName("rowName")
        name.setMinimumWidth(125)
        value = QLabel("-")
        value.setObjectName("rowValue")
        value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        value.setWordWrap(True)
        value.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        h.addWidget(name, 0, Qt.AlignmentFlag.AlignTop)
        h.addWidget(value, 1)
        self._rows[row.key] = (widget, value)
        return widget

    def refresh(self, state):
        """Update every row from the CameraState (None = nothing read yet: all dashes, no Kelvin row)."""
        rows_changed = False
        for key, (widget, value) in self._rows.items():
            if state is None:
                text, visible, style = "-", key != "kelvin", f"color: {theme.TEXT_DIM};"
            else:
                text = state.text(key)
                visible = state.is_visible(key)
                if state.stale:
                    style = f"color: {theme.TEXT_DIM};"
                elif state.is_warning(key):
                    style = f"color: {theme.WARNING};"
                else:
                    style = ""
            if self._shown.get(key) != visible:
                self._shown[key] = visible
                widget.setVisible(visible)
                rows_changed = True
            if self._texts.get(key) != text:
                self._texts[key] = text
                value.setText(text)
            if self._styles.get(key) != style:
                self._styles[key] = style
                value.setStyleSheet(style)
        if rows_changed and self.isVisible():
            self._fit_logo()
