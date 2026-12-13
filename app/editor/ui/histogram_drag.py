# 1.0
"""The editor's histogram can be dragged. In Brightness and RGB, as in darktable: sideways in the left fifth changes the
blacks, in the rest the exposure. In R G B each band changes the exposure of its own colour. The wheel steps the same
value, a double click puts it back to zero, Ctrl drags finely.
The Shoot window keeps the plain HistogramView."""

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter

from app.editor.params import CHANNELS
from app.ui import theme
from app.ui.histogram_view import HistogramView

BLACK_REGION = 0.2                      # of the width, from the left (darktable's figure)
# key: label, lowest, highest, change over the whole width, one wheel notch, decimals
RANGES = {"exposure": ("Exposure", -3.0, 3.0, 4.0, 0.1, 2), "black": ("Blacks", -100, 100, 200, 2, 0),
          "red": ("Red", -2.0, 2.0, 2.0, 0.05, 2), "green": ("Green", -2.0, 2.0, 2.0, 0.05, 2),
          "blue": ("Blue", -2.0, 2.0, 2.0, 0.05, 2)}
FINE = 0.2                              # with Ctrl


class DragHistogram(HistogramView):
    changed = Signal(str, float)        # key, value: while it is being made
    committed = Signal(str)             # key: the change is finished

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setToolTip("Drag sideways: exposure, at the left edge blacks. In R G B each band changes its own colour. "
                        "Wheel: small steps. Double click: zero.")
        self.value_of = None            # function(key) -> the present value; set by the editor
        self._over = None               # the key under the mouse
        self._drag = None               # [key, last x, value not rounded, changed]

    def _usable(self):
        return self._data is not None and self.value_of is not None and self.isEnabled()

    def _key_at(self, pos):
        if self._mode == "split":
            return CHANNELS[min(2, max(0, int(3 * pos.y() / max(1, self.height()))))]
        return "black" if pos.x() < BLACK_REGION * self.width() else "exposure"

    def set_mode(self, mode):
        self._over = self._drag = None
        super().set_mode(mode)

    def _set(self, key, value):
        """Send the value, clamped and rounded, if it is a new one. True when it was."""
        _, lo, hi, _, _, decimals = RANGES[key]
        value = round(min(hi, max(lo, value)), decimals) + 0.0
        if value == self.value_of(key):
            return False
        self.changed.emit(key, value)
        self.update()
        return True

    def set_data(self, data, text=""):
        super().set_data(data, text)
        if data is None:
            self._over = self._drag = None
            self.unsetCursor()

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or not self._usable():
            return
        key = self._key_at(event.position())
        self._drag = [key, event.position().x(), float(self.value_of(key)), False]
        self._over = key
        self.update()

    def mouseMoveEvent(self, event):
        if not self._usable():
            return
        if self._drag is None:
            self._over = self._key_at(event.position())
            self.setCursor(Qt.CursorShape.SizeHorCursor)
            self.update()
            return
        key, last, value, changed = self._drag
        _, lo, hi, span, _, _ = RANGES[key]
        fine = FINE if event.modifiers() & Qt.KeyboardModifier.ControlModifier else 1.0
        x = event.position().x()
        value = min(hi, max(lo, value + (x - last) / max(1, self.width()) * span * fine))
        changed = self._set(key, value) or changed
        self._drag = [key, x, value, changed]

    def mouseReleaseEvent(self, event):
        drag, self._drag = self._drag, None
        if drag and drag[3]:
            self.committed.emit(drag[0])
        if not self.rect().contains(event.position().toPoint()):
            self._over = None
            self.update()

    def mouseDoubleClickEvent(self, event):
        if self._usable():
            key = self._key_at(event.position())
            if self._set(key, 0):
                self.committed.emit(key)

    def wheelEvent(self, event):
        notches = event.angleDelta().y() / 120.0
        if not notches or not self._usable():
            return
        key = self._key_at(event.position())
        if self._set(key, self.value_of(key) + notches * RANGES[key][4]):
            self.committed.emit(key)
        event.accept()

    def leaveEvent(self, event):
        if self._drag is None:
            self._over = None
            self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self._over is None or not self._usable():
            return
        p = QPainter(self)
        edge = BLACK_REGION * self.width()
        third = self.height() / 3.0
        if self._over in CHANNELS:
            area = QRectF(0, CHANNELS.index(self._over) * third, self.width(), third)
        elif self._over == "black":
            area = QRectF(0, 0, edge, self.height())
        else:
            area = QRectF(edge, 0, self.width() - edge, self.height())
        p.fillRect(area, QColor(255, 255, 255, 28))
        label, _, _, _, _, decimals = RANGES[self._over]
        value = self.value_of(self._over)
        text = f"{label} {value:+.{decimals}f}" + ("" if self._over == "black" else " EV")
        box = QRectF(4, area.top() + 3, p.fontMetrics().horizontalAdvance(text) + 10, p.fontMetrics().height() + 2)
        p.fillRect(box, QColor(20, 20, 20, 200))
        p.setPen(QColor(theme.TEXT))
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
