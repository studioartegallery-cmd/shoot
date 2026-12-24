# 1.4
"""The compare screen: a second photo beside the one being edited, with the edits of its .sht, and under both the
settings. The second photo is only looked at. It has its own canvas and its own render thread; the editor view keeps
the zoom the same on both canvases and moves them together. Dragging this one moves it alone, to line it up (shift)."""

import copy
import logging
from pathlib import Path

from PySide6.QtCore import QObject, Qt
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from app.editor import geometry, params, shots, sidecar
from app.editor.ui.canvas import DROP, Canvas, Layer, qimage_of
from app.editor.ui.widgets import button
from app.editor.ui.workers import RenderThread
from app.shotinfo import read_shot
from app.ui import theme

log = logging.getLogger("shoot.editor")

PAIRS = 3           # "label value" pairs in one line of the settings


def _label(text="", colour=theme.TEXT_DIM):
    label = QLabel(text)
    label.setStyleSheet(f"color: {colour}; font-size: 12px; background: transparent;")
    # a long name must not widen its column, which would make the two pictures different in size
    label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    return label


class Column(QWidget):
    """One side of the centre: a line with the name, the canvas, the settings. Name and settings show only while
    comparing."""

    def __init__(self, canvas, closable=False, parent=None):
        super().__init__(parent)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(2)
        self.header = QFrame()
        self.header.setObjectName("panel")
        self.header.setFixedHeight(30)
        h = QHBoxLayout(self.header)
        h.setContentsMargins(8, 2, 3, 2)
        self.name = _label(colour=theme.TEXT)
        h.addWidget(self.name, 1)
        self.close_button = None
        if closable:
            self.close_button = button("✕", "Close the comparison (Esc)")
            self.close_button.setFixedSize(30, 24)
            self.close_button.setStyleSheet("padding: 0;")
            self.close_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            h.addWidget(self.close_button)
        v.addWidget(self.header)
        v.addWidget(canvas, 1)
        self.info = QFrame()
        self.info.setObjectName("panel")
        self.grid = QGridLayout(self.info)
        self.grid.setContentsMargins(8, 4, 8, 4)
        self.grid.setHorizontalSpacing(6)
        self.grid.setVerticalSpacing(1)
        for i in range(PAIRS):
            self.grid.setColumnStretch(2 * i, 2)
            self.grid.setColumnStretch(2 * i + 1, 3)
        v.addWidget(self.info)
        self.cells = []             # (label, value)
        self.values = {}            # label -> text shown
        self.differing = set()
        self.set_compare(False)

    def set_compare(self, on):
        self.header.setVisible(on)
        self.info.setVisible(on)

    def show_info(self, rows, differing=()):
        """rows: [(label, text)]; the labels in `differing` stand out."""
        if dict(rows) == self.values and set(differing) == self.differing:
            return                  # called at every zoom step: nothing to restyle
        while len(self.cells) < len(rows):
            n = len(self.cells)
            name, value = _label(), _label()
            name.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)     # never cut
            self.grid.addWidget(name, n // PAIRS, 2 * (n % PAIRS))
            self.grid.addWidget(value, n // PAIRS, 2 * (n % PAIRS) + 1)
            self.cells.append((name, value))
        self.values, self.differing = dict(rows), set(differing)
        for (name, value), (label, text) in zip(self.cells, rows):
            name.setText(label)
            value.setText(text)
            value.setToolTip(text)
            value.setStyleSheet("font-size: 12px; background: transparent; "
                                + ("color: #ffffff; font-weight: bold;" if label in self.differing
                                   else f"color: {theme.TEXT_DIM};"))
        for i, (name, value) in enumerate(self.cells):
            name.setVisible(i < len(rows))
            value.setVisible(i < len(rows))


class Compare(QObject):
    """The second photo. view: the EditorView."""

    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self.canvas = Canvas()
        self.canvas.setMinimumSize(200, 200)
        self.canvas.ruler = self._ruler
        self.canvas.view_changed.connect(self.refresh)
        self.column = Column(self.canvas, closable=True)
        self.column.hide()
        self.worker = None          # started with the first comparison
        self.path = None
        self._serial = 0            # counts opened photos; late results of an earlier one are dropped
        self._render = 0
        self._reset()

    def _ruler(self):
        geo = self.geometry()
        return self.view.settings.length_unit, geo.ppi, (1.0, 1.0), geo.frame_px if geo.inside else 0

    def _reset(self):
        self.picture = self.edits = self.shot = self._data = None
        self._note = ""
        self._asked = {}
        self._shown = {}
        self.shift = None           # lined up by hand: (this place) - (the other's), in pixels of the picture

    def set_shift(self, shift):
        self.shift = shift
        self.show_name()

    def show_name(self):
        if self.path is None:
            return
        notes = [n for n in (self._note, "lined up by hand, double-click to undo" if self.shift is not None else "")
                 if n]
        self.column.name.setText(" — ".join([self.path.name] + notes))

    def show(self, path):
        """Put this photo on the right."""
        path = Path(path)
        if path == self.path:
            return
        if self.worker is None:
            backend = self.view.worker.backend
            self.worker = RenderThread(self, backend.name if backend else None)
            self.worker.opened.connect(self._opened)
            self.worker.open_failed.connect(self._failed)
            self.worker.rendered.connect(self._rendered)
            self.worker.failed.connect(self.view.message)
            self.worker.start()
        self._serial += 1
        self._reset()
        self.path = path
        sht = sidecar.path_for(path)
        if sht.exists():
            try:
                self._data = sidecar.read(sht)
            except sidecar.SidecarError:
                self._note = "its edit file cannot be read, shown without edits"
        else:
            self._note = "not edited yet"
        self.shot = read_shot([path])
        self.canvas.clear()
        self.canvas.message = f"Opening {path.name}…"
        self.show_name()
        self.column.name.setToolTip(str(path))
        self.column.show_info([])
        s = self.view.settings
        self.worker.open(self._serial, path, s.tuning, s.default_ppi)

    def close(self):
        """Forget the second photo."""
        self._serial += 1
        if self.worker is not None:
            self.worker.close_picture()
        self.path = None
        self._reset()
        self.canvas.clear()
        self.canvas.message = ""

    def stop(self):
        if self.worker is not None:
            self.worker.stop()

    def ready(self):
        return self.picture is not None

    def _opened(self, serial, opened):
        if serial != self._serial:
            return
        self.picture = opened.picture
        base = self.view.new_edits(self.picture.developed)
        data = self._data
        if data is not None and opened.sha256 and not sidecar.matches(data, opened.size, opened.sha256):
            data, self._note = None, "its edit file is for another photo, shown without edits"
        self.edits = params.clean(data.get("edits"), base) if data is not None else base
        self.show_name()
        self.refresh()
        self.canvas.follow(self.view.canvas)
        self.view.show_compare_info()

    def _failed(self, serial, text):
        if serial != self._serial:
            return
        log.warning("compare: %s", text)
        self.canvas.message = text
        self.canvas.update()

    def geometry(self):
        return geometry.Geometry(self.picture.W, self.picture.H, self.edits, self.view.settings.default_ppi, "final")

    def settings(self):
        """The rows for under the picture, None while the photo is being opened."""
        if self.picture is None:
            return None
        as_shot = self.picture.as_shot
        card = self.edits.get("card")
        if card and not self.picture.developed:
            as_shot = self.picture.wb.from_mul(card["mul"])
        geo = self.geometry()
        return shots.settings(self.edits, self.shot, as_shot, geo.size)

    def refresh(self):
        if self.picture is None:
            return
        geo = self.geometry()
        self.canvas.set_picture_shape(geo.out_w, geo.out_h, geo.frame_px, self.edits["frame"]["color"])
        for slot in ("base", "detail"):
            want = self.canvas.wanted(slot, self.edits, geo, "final", self._asked.get(slot))
            if want is DROP:
                self.worker.cancel(slot)
                self._asked.pop(slot, None)
            elif want is not None:
                key, have, z, rect = want
                self._asked[slot] = (key, have)
                self._render += 1
                meta = {"file": self._serial, "z": z, "x": rect[0] if rect else 0, "y": rect[1] if rect else 0,
                        "size": (geo.out_w, geo.out_h)}
                self.worker.request(slot, {"edits": copy.deepcopy(self.edits), "variant": "final", "z": z,
                                           "rect": rect, "ppi": self.view.settings.default_ppi,
                                           "serial": self._render, "meta": meta})

    def _rendered(self, result):
        meta = result.meta
        if meta["file"] != self._serial or self.picture is None:
            return
        if result.serial <= self._shown.get(result.slot, 0):
            return
        self._shown[result.slot] = result.serial
        setattr(self.canvas, result.slot, Layer(qimage_of(result.pixels), meta["z"], meta["x"], meta["y"],
                                                meta["size"], result.serial))
        if result.slot == "base":
            self.canvas.message = ""
        self.canvas.update()
