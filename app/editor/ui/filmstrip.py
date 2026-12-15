# 1.1
"""The film strip under the picture: the photos in the folder of the one being edited. A click shows a photo beside it
(compare), a double click edits it. The thumbnails are the camera's own previews, so they do not show the edits; a dot
marks a photo that has an edit file."""

import logging
import re
from pathlib import Path

import numpy as np
from PySide6.QtCore import QFileSystemWatcher, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen
from PySide6.QtWidgets import (QAbstractItemView, QListView, QListWidget, QListWidgetItem, QStyle,
                               QStyledItemDelegate)

from app.editor import decode, shots, sidecar
from app.shotinfo import read_shot
from app.ui import theme
from app.ui.right_sidebar import decode_preview

log = logging.getLogger("shoot.editor")

CELL = QSize(138, 104)
THUMB = QSize(112, 76)
HEIGHT = CELL.height() + 14         # and the scroll bar
RESCAN_MS = 400
PATH, PICTURE, EDITED, ROLE = (Qt.ItemDataRole.UserRole + i for i in range(4))     # ROLE: "editing", "compare" or ""

STYLE = f"""
QListWidget {{ background: {theme.PANEL}; border: none; }}
QScrollBar:horizontal {{ background: {theme.PANEL}; height: 10px; margin: 0; border: none; }}
QScrollBar::handle:horizontal {{ background: {theme.BUTTON_HOVER}; min-width: 30px; border-radius: 4px; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; border: none; }}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: none; }}
"""


def short_name(name):
    """The counter of a camera name (…_0007.CR3 -> 0007), otherwise the name itself."""
    stem = Path(name).stem
    match = re.search(r"\d{8}_\d{6}_(\d{3,}(_[a-z])?)$", stem)
    return match.group(1) if match else stem


def tiff_thumbnail(path):
    """A TIFF has no preview to take and Qt cannot always read one: the picture itself, every n-th pixel."""
    try:
        a, _, orientation = decode._pixels(Path(path))
    except Exception as e:                              # a broken or unusual file: an empty cell
        log.warning("film strip: %s: %s", Path(path).name, e)
        return None
    a = decode._turned(a, orientation)
    step = max(1, max(a.shape[:2]) // (THUMB.width() * 4))
    a = a[::step, ::step, :3]
    a = np.ascontiguousarray(a >> 8 if a.dtype == np.uint16 else a, np.uint8)
    h, w = a.shape[:2]
    return QImage(a.data, w, h, 3 * w, QImage.Format.Format_RGB888).copy()


def thumbnail(path):
    """The camera's preview (or the picture itself) as a small QImage, None when there is none."""
    if Path(path).suffix.lower() in (".tif", ".tiff"):
        image = tiff_thumbnail(path)
        return None if image is None else image.scaled(THUMB * 2, Qt.AspectRatioMode.KeepAspectRatio,
                                                       Qt.TransformationMode.SmoothTransformation)
    try:
        if Path(path).suffix.lower() in (".png", ".webp"):
            jpeg, orientation = Path(path).read_bytes(), 1
        else:
            info = read_shot([path])
            jpeg, orientation = info.jpeg, info.orientation
        image = decode_preview(jpeg, orientation) if jpeg else None
    except OSError as e:
        log.warning("film strip: %s: %s", Path(path).name, e)
        return None
    if image is None:
        return None
    return image.scaled(THUMB * 2, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)


class Delegate(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return CELL

    def paint(self, p, option, index):
        p.save()
        cell = option.rect.adjusted(3, 3, -3, -3)
        role = index.data(ROLE)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        p.fillRect(cell, QColor(theme.BUTTON_HOVER if hover else theme.IMAGE_BACKGROUND))
        area = QRect(cell.x() + 3, cell.y() + 3, cell.width() - 6, cell.height() - 23)
        image = index.data(PICTURE)
        picture = area
        if isinstance(image, QImage):
            size = image.size().scaled(area.size(), Qt.AspectRatioMode.KeepAspectRatio)
            picture = QRect(area.center().x() - size.width() // 2, area.center().y() - size.height() // 2,
                            size.width(), size.height())
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.drawImage(picture, image)
        if index.data(EDITED):
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(QPen(QColor(theme.OVERLAY_DARK), 1.5))
            p.setBrush(QColor(theme.OVERLAY_LIGHT))
            p.drawEllipse(QPointF(picture.right() - 5, picture.top() + 6), 3.5, 3.5)
        text = short_name(index.data(PATH))
        if role:
            text += f" · {role}"
        label = QRect(cell.x() + 3, cell.bottom() - 19, cell.width() - 6, 18)
        p.setPen(QColor(theme.TEXT if role else theme.TEXT_DIM))
        p.drawText(label, Qt.AlignmentFlag.AlignCenter,
                   p.fontMetrics().elidedText(text, Qt.TextElideMode.ElideMiddle, label.width()))
        if role:                        # the one being edited has a full frame, the compared one a dashed frame
            pen = QPen(QColor(theme.OVERLAY_LIGHT), 2)
            if role == "compare":
                pen.setStyle(Qt.PenStyle.DashLine)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(QRectF(cell).adjusted(1, 1, -1, -1))
        p.restore()


class Filmstrip(QListWidget):
    chosen = Signal(object)             # a click: compare with this one
    edit_requested = Signal(object)     # a double click: edit this one

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setStyleSheet(STYLE)
        self.setFlow(QListView.Flow.LeftToRight)
        self.setWrapping(False)
        self.setUniformItemSizes(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)         # the editor's keys stay where they were
        self.setMouseTracking(True)
        self.setFixedHeight(HEIGHT)
        self.setItemDelegate(Delegate(self))
        self.itemClicked.connect(lambda item: self.chosen.emit(Path(item.data(PATH))))
        self.itemDoubleClicked.connect(lambda item: self.edit_requested.emit(Path(item.data(PATH))))
        self.folder = self.editing = self.compared = None
        self._cache = {}                # (path, time, size) -> thumbnail
        self._waiting = []
        self._loader = QTimer(self)     # one thumbnail at a time, so the window stays quick
        self._loader.timeout.connect(self._load_one)
        self._rescan = QTimer(self)
        self._rescan.setSingleShot(True)
        self._rescan.timeout.connect(self.scan)
        self._watcher = QFileSystemWatcher(self)
        self._watcher.directoryChanged.connect(lambda _: self._rescan.start(RESCAN_MS))
        self.hide()

    def show_folder_of(self, path):
        """Show the folder of the photo being edited and mark it."""
        path = Path(path)
        new_folder = path.parent != self.folder
        if new_folder:
            self.clear_strip()
            self.folder = path.parent
            self._watcher.addPath(str(self.folder))
        self.editing = path
        self.scan()
        self.show()
        QTimer.singleShot(0, lambda: self._reveal(self.editing))

    def set_compared(self, path):
        self.compared = None if path is None else Path(path)
        self._mark()

    def clear_strip(self):
        self._loader.stop()
        self._rescan.stop()
        if self._watcher.directories():
            self._watcher.removePaths(self._watcher.directories())
        self.folder = self.editing = self.compared = None
        self._waiting = []
        self._cache = {}
        self.clear()
        self.hide()

    def paths(self):
        return [Path(self.item(i).data(PATH)) for i in range(self.count())]

    def item_of(self, path):
        return next((self.item(i) for i in range(self.count()) if Path(self.item(i).data(PATH)) == path), None)

    def scan(self):
        """Bring the strip in step with the folder; what is already there stays."""
        if self.folder is None:
            return
        found = shots.photos(self.folder, keep=(self.editing, self.compared))
        at_end = self.horizontalScrollBar().value() >= self.horizontalScrollBar().maximum()
        grew = False
        self._waiting = []
        for i in range(self.count() - 1, -1, -1):
            if Path(self.item(i).data(PATH)) not in found:
                self.takeItem(i)
        for i, path in enumerate(found):
            item = self.item(i)
            if item is None or Path(item.data(PATH)) != path:
                item = QListWidgetItem()
                item.setData(PATH, str(path))
                item.setToolTip(f"{path.name}\nClick: compare.  Double click: edit.")
                self.insertItem(i, item)
                grew = True
            item.setData(EDITED, sidecar.path_for(path).is_file())
            try:
                stat = path.stat()
                key = (str(path), stat.st_mtime_ns, stat.st_size)
            except OSError:
                continue
            if key in self._cache:
                item.setData(PICTURE, self._cache[key])
            else:
                self._waiting.append((i, key))
        self._mark()
        if self._waiting:
            self._loader.start(0)
        if grew and at_end:                 # a new shot comes into view
            QTimer.singleShot(0, lambda: self.horizontalScrollBar().setValue(self.horizontalScrollBar().maximum()))

    def busy(self):
        return bool(self._waiting) or self._rescan.isActive()

    def _mark(self):
        for i in range(self.count()):
            item = self.item(i)
            path = Path(item.data(PATH))
            item.setData(ROLE, "editing" if path == self.editing else "compare" if path == self.compared else "")

    def _reveal(self, path):
        item = self.item_of(path)
        if item is not None:
            self.scrollToItem(item, QAbstractItemView.ScrollHint.EnsureVisible)

    def _load_one(self):
        if not self._waiting:
            self._loader.stop()
            return
        # the ones on the screen first
        view = self.viewport().rect()
        n = next((n for n, (i, _) in enumerate(self._waiting)
                  if i < self.count() and self.visualItemRect(self.item(i)).intersects(view)), 0)
        _, key = self._waiting.pop(n)
        item = self.item_of(Path(key[0]))
        if item is not None:
            self._cache[key] = thumbnail(key[0])
            item.setData(PICTURE, self._cache[key])

    def wheelEvent(self, event):
        """The wheel moves along the strip."""
        delta = event.angleDelta().y() or event.angleDelta().x()
        bar = self.horizontalScrollBar()
        bar.setValue(bar.value() - delta)
        event.accept()
