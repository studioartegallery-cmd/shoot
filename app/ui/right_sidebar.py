# 1.4
"""The right sidebar (spec 6.8, 6.4, Phase 7): the histogram and the last shot.

Histogram
  - source: "Live" (the live image, measured at most 10 times a second) or "Last shot" (the camera's preview inside the
    last saved photo, measured once when the photo arrives). The preview is the camera's rendering, not the sensor data:
    it says how the camera rendered the shot, which is what the live image shows too;
  - mode: Brightness, RGB (on top of each other) or R G B (three bands); scale: Lin or Log (app/ui/histogram_view.py);
  - two clipping figures under the graph (percent of pixels with a channel at 250 or more; with every channel at 5 or
    less), in the warning colour from 0.5 % (highlights) and 2 % (shadows). Both read the picture that the graph shows.
Last shot
  - the preview as a thumbnail (a click opens the photo in the editor), the file name, the time, the exposure the camera
    wrote into the file (shutter, aperture, ISO: exact, also with ISO Auto), buttons "Open in editor" and "Show in folder"
    and the number of shots in today's folder.

Rev 1.4: the button "Edit" next to "Open" (signal edit_requested): the last shot in Shoot's own editor.

No camera, no files and no settings are touched here: the window feeds frames (feed_live), saved shots (show_saved) and
the day count (set_shots_today), and reacts to the signals open_requested and folder_requested.
"""

import logging
import time
from datetime import datetime

import numpy as np
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QSize, Qt, Signal
from PySide6.QtGui import QImage, QImageReader, QPixmap, QTransform
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from app.analysis import histogram_of
from app.ui import theme
from app.ui.histogram_view import HistogramView

log = logging.getLogger("shoot.ui")

LIVE_INTERVAL = 0.1             # seconds between two histograms of the live image
THUMB_SIZE = QSize(318, 212)    # 3 : 2, fits the 340 px sidebar
PREVIEW_MAX = 1620              # a larger JPEG (the camera's own JPEG file) is decoded at this width
ROTATE = {3: 180, 6: 90, 8: 270}    # EXIF orientation -> clockwise degrees (the preview inside a CR3 is unrotated)


def qimage_rgb(image):
    """A QImage as an (h, w, 3) uint8 array in RGB order (a copy of the pixels, valid after the image is gone)."""
    img = image.convertToFormat(QImage.Format.Format_RGB888)
    w, h = img.width(), img.height()
    arr = np.frombuffer(img.constBits(), np.uint8).reshape(h, img.bytesPerLine())[:, :w * 3]
    return arr.reshape(h, w, 3).copy()


def decode_preview(jpeg, orientation=1):
    """The preview bytes as a QImage turned upright (None if they cannot be decoded). A JPEG file is turned by Qt itself."""
    buf = QBuffer()
    buf.setData(QByteArray(jpeg))
    buf.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buf)
    reader.setAutoTransform(True)
    size = reader.size()
    if size.isValid() and size.width() > PREVIEW_MAX:
        reader.setScaledSize(QSize(PREVIEW_MAX, round(PREVIEW_MAX * size.height() / size.width())))
    img = reader.read()
    if img.isNull():
        return None
    if orientation in ROTATE:
        img = img.transformed(QTransform().rotate(ROTATE[orientation]), Qt.TransformationMode.SmoothTransformation)
    return img


class ClickLabel(QLabel):
    clicked = Signal()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class RightSidebar(QFrame):
    open_requested = Signal(object)         # Path of the photo to open in the editor
    folder_requested = Signal(object)       # Path of the folder to show
    edit_requested = Signal(object)         # Path of the photo for Shoot's own editor

    def __init__(self, parent=None, clock=time.monotonic):
        super().__init__(parent)
        self.setObjectName("panel")
        self._clock = clock
        self._source = "live"               # "live" or "last"
        self._live = None                   # HistogramData of the live image
        self._last = None                   # HistogramData of the last shot
        self._live_at = -1e9
        self._live_active = True
        self._shot = None                   # {"path", "folder", "name"} of the last shot
        self._buttons = {}
        self._values = {}
        self._names = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 8)
        layout.setSpacing(0)

        layout.addWidget(self._title("Histogram"))
        box = QWidget()
        box.setObjectName("row")
        v = QVBoxLayout(box)
        v.setContentsMargins(8, 6, 8, 2)
        v.setSpacing(4)
        v.addLayout(self._button_row(("live", "Live"), ("last", "Last shot"), ("lin", "Lin"), ("log", "Log")))
        v.addLayout(self._button_row(("luma", "Brightness"), ("rgb", "RGB"), ("split", "R G B")))
        self.graph = HistogramView()
        v.addWidget(self.graph)
        self.caption = QLabel("")
        self.caption.setObjectName("rowName")
        v.addWidget(self.caption)
        layout.addWidget(box)
        layout.addWidget(self._value_row("highlights", "Highlights clipped"))
        layout.addWidget(self._value_row("shadows", "Shadows clipped"))

        layout.addWidget(self._title("Last shot"))
        shot = QWidget()
        shot.setObjectName("row")
        s = QVBoxLayout(shot)
        s.setContentsMargins(8, 6, 8, 2)
        s.setSpacing(4)
        self.thumb = ClickLabel("No shot yet")
        self.thumb.setObjectName("thumb")
        self.thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumb.setFixedSize(THUMB_SIZE)
        self.thumb.setStyleSheet(f"background-color: {theme.IMAGE_BACKGROUND}; color: {theme.TEXT_DIM};")
        self.thumb.clicked.connect(self._open)
        s.addWidget(self.thumb, 0, Qt.AlignmentFlag.AlignHCenter)
        self.name_label = QLabel("")
        self.name_label.setObjectName("rowValue")
        self.name_label.setWordWrap(True)
        self.name_label.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        self.exposure_label = QLabel("")
        self.exposure_label.setObjectName("rowName")
        s.addWidget(self.name_label)
        s.addWidget(self.exposure_label)
        row = QHBoxLayout()
        row.setSpacing(4)
        self.open_button = QPushButton("Open")
        self.open_button.setObjectName("histBtn")
        self.open_button.setToolTip("Open the last shot in the editor")
        self.open_button.clicked.connect(self._open)
        self.edit_button = QPushButton("Edit")
        self.edit_button.setObjectName("histBtn")
        self.edit_button.setToolTip("Edit the last shot here")
        self.edit_button.clicked.connect(self._edit)
        self.folder_button = QPushButton("Show folder")
        self.folder_button.setObjectName("histBtn")
        self.folder_button.setToolTip("Show the folder of the last shot")
        self.folder_button.clicked.connect(self._folder)
        row.addWidget(self.open_button)
        row.addWidget(self.edit_button)
        row.addWidget(self.folder_button)
        s.addLayout(row)
        layout.addWidget(shot)
        layout.addWidget(self._value_row("today", "Shots today"))
        layout.addStretch(1)

        self._set_pressed("live", True)
        self._set_pressed("lin", True)
        self._set_pressed("luma", True)
        self._show_last_shot_buttons(False)
        self._set_value("today", "-")
        self._show_histogram()

    # ---- building

    @staticmethod
    def _title(text):
        label = QLabel(text)
        label.setObjectName("sectionTitle")
        return label

    def _button_row(self, *items):
        row = QHBoxLayout()
        row.setSpacing(4)
        for key, text in items:
            b = QPushButton(text)
            b.setObjectName("histBtn")
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(lambda checked=False, k=key: self._choose(k))
            self._buttons[key] = b
            row.addWidget(b)
        return row

    def _value_row(self, key, label):
        widget = QWidget()
        widget.setObjectName("row")
        h = QHBoxLayout(widget)
        h.setContentsMargins(8, 3, 8, 3)
        name = QLabel(label)
        name.setObjectName("rowName")
        value = QLabel("-")
        value.setObjectName("rowValue")
        value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        h.addWidget(name)
        h.addWidget(value, 1)
        self._values[key] = value
        self._names[key] = name
        return widget

    def _set_value(self, key, text, warn=False, dim=False):
        label = self._values[key]
        style = f"color: {theme.WARNING};" if warn else (f"color: {theme.TEXT_DIM};" if dim else "")
        if label.text() != text:
            label.setText(text)
        if label.styleSheet() != style:
            label.setStyleSheet(style)

    def _set_pressed(self, key, on):
        b = self._buttons[key]
        if bool(b.property("on")) != on:
            b.setProperty("on", on)
            b.style().unpolish(b)
            b.style().polish(b)

    # ---- choices

    def _choose(self, key):
        if key in ("live", "last"):
            self._source = key
            self._set_pressed("live", key == "live")
            self._set_pressed("last", key == "last")
            self._show_histogram()
        elif key in ("lin", "log"):
            self.graph.set_scale(key)
            self._set_pressed("lin", key == "lin")
            self._set_pressed("log", key == "log")
        else:
            self.graph.set_mode(key)
            for k in ("luma", "rgb", "split"):
                self._set_pressed(k, k == key)

    @property
    def source(self):
        return self._source

    # ---- the histogram

    def set_live_active(self, active):
        """False while the live image is not current (live view off, camera lost, reset, shot): the live graph is dimmed."""
        if active != self._live_active:
            self._live_active = active
            self._show_histogram()

    def feed_live(self, image):
        """A new live frame (QImage). Measured at most every LIVE_INTERVAL seconds, and only while the live graph is shown."""
        if self._source != "live":
            return
        now = self._clock()
        if now - self._live_at < LIVE_INTERVAL:
            return
        self._live_at = now
        self._live = histogram_of(qimage_rgb(image))
        self._show_histogram()

    def _show_histogram(self):
        live = self._source == "live"
        data = self._live if live else self._last
        if live:
            text = "Waiting for the live image..."
            caption = "Live image"
        else:
            text = "No preview in the file" if self._shot else "No shot yet"
            caption = "Camera preview of the last shot" if self._shot else "Last shot"
        self.graph.set_data(data, text)
        self.graph.set_dim(live and not self._live_active)
        self.caption.setText(caption)
        stale = live and not self._live_active
        if data is None:
            self._set_value("highlights", "-", dim=True)
            self._set_value("shadows", "-", dim=True)
        else:
            self._set_value("highlights", f"{data.highlights:.1f} %", warn=data.highlights_warn and not stale, dim=stale)
            self._set_value("shadows", f"{data.shadows:.1f} %", warn=data.shadows_warn and not stale, dim=stale)

    # ---- the last shot

    def show_saved(self, saved, info, shots_today=None):
        """A photo was saved. saved: capture.Saved; info: shotinfo.ShotInfo of its files."""
        main = saved.main
        self._shot = {"path": main, "folder": main.parent, "name": main.name}
        self.name_label.setText(main.name)
        if saved.when.date() == datetime.now().date():
            time_text = f"{saved.when:%H:%M:%S}"
        else:                                       # a shot remembered from an earlier day: say which one
            time_text = f"{saved.when.day} {saved.when:%b %Y, %H:%M}"
        line = info.exposure_line()
        self.exposure_label.setText(f"{time_text}   {line}" if line else time_text)
        self._show_last_shot_buttons(True)
        image = decode_preview(info.jpeg, info.orientation) if info.jpeg else None
        if image is None:
            self.thumb.setPixmap(QPixmap())
            self.thumb.setText("No preview in the file")
            self._last = None
            log.warning("last shot: no preview for %s", main.name)
        else:
            self.thumb.setText("")
            self.thumb.setPixmap(QPixmap.fromImage(image).scaled(
                THUMB_SIZE, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            self._last = histogram_of(qimage_rgb(image))
        if shots_today is not None:
            self.set_shots_today(shots_today)
        self._show_histogram()

    def set_count_label(self, text):
        self._names["today"].setText(text)

    def set_shots_today(self, n):
        self._set_value("today", str(n))

    def _show_last_shot_buttons(self, on):
        self.open_button.setEnabled(on)
        self.edit_button.setEnabled(on)
        self.folder_button.setEnabled(on)
        self.thumb.setCursor(Qt.CursorShape.PointingHandCursor if on else Qt.CursorShape.ArrowCursor)

    def _open(self):
        if self._shot:
            self.open_requested.emit(self._shot["path"])

    def _edit(self):
        if self._shot:
            self.edit_requested.emit(self._shot["path"])

    def _folder(self):
        if self._shot:
            self.folder_requested.emit(self._shot["folder"])
