# 1.1
"""The two graphs of the tone tools: the histogram with the black, grey and white handles of RGB levels, and the curve
over the eight colours of the colour equalizer. Both only show and report; the panels in levels_box.py and
coloreq_box.py hold the settings. The lower edge of a graph can be dragged to make it taller."""

import colorsys

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from app.editor import colour, coloreq, levels
from app.ui import theme

GRIP = 7                                # the lower edge that resizes
MIN_HEIGHT, MAX_HEIGHT = 90, 420
MARGIN = 7                              # room for a handle at the very edge
FINE, COARSE = 0.1, 10.0                # wheel with Ctrl / Shift
CHANNEL_COLOURS = (theme.HIST_R, theme.HIST_G, theme.HIST_B)


def wheel_steps(event):
    """Notches of the wheel, scaled by Ctrl (finer) or Shift (coarser). Some desktops turn it sideways with a key."""
    delta = event.angleDelta()
    steps = (delta.y() or delta.x()) / 120.0
    mods = event.modifiers()
    if mods & Qt.KeyboardModifier.ControlModifier:
        steps *= FINE
    elif mods & Qt.KeyboardModifier.ShiftModifier:
        steps *= COARSE
    return steps


class _Graph(QWidget):
    def __init__(self, height, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setFixedHeight(height)
        self._resize_from = None

    def plot(self):
        return QRectF(MARGIN, 2, self.width() - 2 * MARGIN, self.height() - GRIP - 9)

    def _grip_press(self, event):
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() >= self.height() - GRIP:
            self._resize_from = (event.globalPosition().y(), self.height())
            return True
        return False

    def _grip_move(self, event):
        if self._resize_from is not None:
            y, height = self._resize_from
            self.setFixedHeight(int(min(MAX_HEIGHT, max(MIN_HEIGHT, height + event.globalPosition().y() - y))))
            return True
        if event.position().y() >= self.height() - GRIP:
            self.setCursor(Qt.CursorShape.SizeVerCursor)
            return True
        return False

    def _grip_release(self):
        done, self._resize_from = self._resize_from is not None, None
        return done

    def _paint_grip(self, p):
        p.setPen(QPen(QColor(theme.TEXT_DIM), 1))
        x = self.width() / 2
        for y in (self.height() - 4, self.height() - 2):
            p.drawLine(QPointF(x - 12, y), QPointF(x + 12, y))


class LevelsGraph(_Graph):
    moved = Signal(int, float)          # handle (0 black, 1 grey, 2 white), new value: while it is being made
    finished = Signal()
    reset = Signal()

    def __init__(self, parent=None):
        super().__init__(150, parent)
        self.points = list(levels.NEUTRAL)
        self.histogram = None           # (3, bins) counts
        self.channel = None             # None: all three colours (linked)
        self.active = None              # the handle under the mouse
        self._dragging = False

    def show_state(self, points, channel):
        self.points, self.channel = list(points), channel
        self.update()

    def set_histogram(self, counts):
        self.histogram = counts
        self.update()

    def _x(self, value):
        r = self.plot()
        return r.left() + value * r.width()

    def _value(self, x):
        r = self.plot()
        return min(1.0, max(0.0, (x - r.left()) / r.width()))

    def _nearest(self, x):
        return min(range(3), key=lambda i: abs(self._x(self.points[i]) - x))

    def mousePressEvent(self, event):
        if self._grip_press(event) or event.button() != Qt.MouseButton.LeftButton:
            return
        self.active = self._nearest(event.position().x())       # it moves with the drag; a click alone does nothing
        self._dragging = True
        self.update()

    def mouseMoveEvent(self, event):
        if self._dragging:
            self.moved.emit(self.active, self._value(event.position().x()))
            return
        if self._grip_move(event):
            return
        self.unsetCursor()
        nearest = self._nearest(event.position().x())
        if nearest != self.active:
            self.active = nearest
            self.update()

    def mouseReleaseEvent(self, event):
        if self._grip_release():
            return
        if self._dragging:
            self._dragging = False
            self.finished.emit()

    def mouseDoubleClickEvent(self, event):
        self._dragging = False
        self.reset.emit()

    def leaveEvent(self, event):
        if not self._dragging:
            self.active = None
            self.update()

    def wheelEvent(self, event):
        event.accept()
        steps = wheel_steps(event)
        if not steps or not self.isEnabled():
            return
        self.active = self._nearest(event.position().x())
        self.moved.emit(self.active, self.points[self.active] + 0.002 * steps)
        self.finished.emit()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.plot()
        p.fillRect(r, QColor(theme.IMAGE_BACKGROUND))
        p.setPen(QPen(QColor(theme.PANEL_BORDER), 1))
        for i in (1, 2, 3):
            x = r.left() + r.width() * i / 4
            p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
        if self.histogram is not None:
            shown = (0, 1, 2) if self.channel is None else (self.channel,)
            top = max(1.0, float(np.percentile(self.histogram, 99.5)))
            for c in shown:
                counts = np.minimum(self.histogram[c] / top, 1.0)
                path = QPainterPath(QPointF(r.left(), r.bottom()))
                for i, h in enumerate(counts):
                    path.lineTo(r.left() + r.width() * (i + 0.5) / len(counts), r.bottom() - h * r.height())
                path.lineTo(r.right(), r.bottom())
                fill = QColor(CHANNEL_COLOURS[c])
                fill.setAlpha(90)
                p.fillPath(path, fill)
        greys = ("#000000", "#808080", "#ffffff")
        for i, value in enumerate(self.points):
            x = self._x(value)
            line = QColor(theme.OVERLAY_LIGHT if i == self.active else theme.TEXT_DIM)
            p.setPen(QPen(line, 2 if i == self.active else 1))
            p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
            y = r.bottom()
            p.setBrush(QColor(greys[i]))
            p.setPen(QPen(line, 1.5))
            p.drawPolygon(QPolygonF([QPointF(x, y - 2), QPointF(x - 6, y + 8), QPointF(x + 6, y + 8)]))
        self._paint_grip(p)


def _node_colour(hue, lightness=0.72, chroma=0.14):
    """The colour of an OKLab hue as it looks on the screen."""
    lab = np.array([lightness, chroma * np.cos(np.radians(hue)), chroma * np.sin(np.radians(hue))], np.float32)
    linear = coloreq.from_lab(lab) @ colour.from_working(colour.SRGB).T
    r, g, b = colour.encode(linear, colour.SRGB)
    return QColor.fromRgbF(float(r), float(g), float(b))


class EqGraph(_Graph):
    """The curve of one tab over all hues. The Red node is the first; the graph starts half a node before it."""

    moved = Signal(int, float)          # node, new value: while it is being made
    finished = Signal()
    reset = Signal()
    toggle_sliders = Signal()
    change_tab = Signal(int)            # Alt + wheel
    selected = Signal(int)

    START = coloreq.FIRST_HUE - 22.5

    def __init__(self, parent=None):
        super().__init__(190, parent)
        self.eq = coloreq.defaults()
        self.tab = "hue"
        self.node = None
        self.marker = None              # the hue under the pointer on the picture
        self.pinned = None              # the hue clicked to place the nodes: it stays marked
        self._dragging = False
        self._ramp = [_node_colour(self.START + i * 5.0) for i in range(73)]

    def show_state(self, eq, tab):
        self.eq, self.tab = eq, tab
        self.update()

    def set_marker(self, hue):
        self.marker = hue
        self.update()

    def set_pinned(self, hue):
        self.pinned = hue
        self.update()

    def marked(self):
        return self.marker if self.marker is not None else self.pinned

    def _x(self, hue):
        r = self.plot()
        return r.left() + ((hue - self.START) % 360.0) / 360.0 * r.width()

    def _span(self):
        """(value at the bottom, value at the top) of the graph."""
        return (-45.0, 45.0) if self.tab == "hue" and max(map(abs, self.eq["hue"])) <= 45 else \
            coloreq.RANGES[self.tab][:2]

    def _y(self, value):
        r, (lo, hi) = self.plot(), self._span()
        return r.bottom() - (min(hi, max(lo, value)) - lo) / (hi - lo) * r.height()

    def _value(self, y):
        r, (lo, hi) = self.plot(), self._span()
        return lo + min(1.0, max(0.0, (r.bottom() - y) / r.height())) * (hi - lo)

    def _nearest(self, x):
        hues = coloreq.node_hues(self.eq["shift"])
        return min(range(8), key=lambda i: abs(self._x(hues[i]) - x))

    def _select(self, x):
        node = self._nearest(x)
        if node != self.node:
            self.node = node
            self.selected.emit(node)
            self.update()

    def mousePressEvent(self, event):
        if self._grip_press(event):
            return
        if (event.button() == Qt.MouseButton.MiddleButton
                or (event.button() == Qt.MouseButton.LeftButton
                    and event.modifiers() & Qt.KeyboardModifier.ControlModifier)):
            self.toggle_sliders.emit()
        elif event.button() == Qt.MouseButton.LeftButton:
            self._select(event.position().x())
            self._dragging = True
            # the drag goes on from where the node is, so a click alone changes nothing
            self._from = (event.position().y(), self._y(self.eq[self.tab][self.node]))

    def mouseMoveEvent(self, event):
        if self._dragging:
            y, start = self._from
            self.moved.emit(self.node, self._value(start + event.position().y() - y))
        elif not self._grip_move(event):
            self.unsetCursor()
            self._select(event.position().x())

    def mouseReleaseEvent(self, event):
        if self._grip_release():
            return
        if self._dragging:
            self._dragging = False
            self.finished.emit()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and not event.modifiers():
            self._dragging = False
            self.reset.emit()

    def wheelEvent(self, event):
        event.accept()
        if not self.isEnabled():
            return
        if event.modifiers() & Qt.KeyboardModifier.AltModifier:
            delta = event.angleDelta().y() or event.angleDelta().x()
            if delta:
                self.change_tab.emit(-1 if delta > 0 else 1)
            return
        steps = wheel_steps(event)
        if not steps:
            return
        self._select(event.position().x())
        self.moved.emit(self.node, self.eq[self.tab][self.node] + coloreq.RANGES[self.tab][5] * steps)
        self.finished.emit()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.plot()
        p.fillRect(r, QColor(theme.IMAGE_BACKGROUND))
        ramp = QLinearGradient(r.left(), 0, r.right(), 0)
        for i, c in enumerate(self._ramp):
            ramp.setColorAt(i / (len(self._ramp) - 1), c)
        p.fillRect(QRectF(r.left(), r.bottom() + 1, r.width(), 5), QBrush(ramp))
        p.setPen(QPen(QColor(theme.PANEL_BORDER), 1))
        neutral = coloreq.RANGES[self.tab][2]
        p.drawLine(QPointF(r.left(), self._y(neutral)), QPointF(r.right(), self._y(neutral)))
        hues = coloreq.node_hues(self.eq["shift"])
        for i, hue in enumerate(hues):
            p.setPen(QPen(QColor(theme.PANEL_BORDER), 1))
            p.drawLine(QPointF(self._x(hue), r.top()), QPointF(self._x(hue), r.bottom()))
        xs = np.linspace(0, 1, 241)
        values = coloreq.tab_curve(self.eq, self.tab, self.START + xs * 360.0)
        path = QPainterPath()
        for i, (f, v) in enumerate(zip(xs, values)):
            point = QPointF(r.left() + f * r.width(), self._y(v))
            path.lineTo(point) if i else path.moveTo(point)
        p.setPen(QPen(QColor(theme.OVERLAY_LIGHT), 1.6))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        for i, hue in enumerate(hues):
            centre = QPointF(self._x(hue), self._y(self.eq[self.tab][i]))
            p.setPen(QPen(QColor(theme.OVERLAY_LIGHT if i == self.node else theme.OVERLAY_DARK), 1.5))
            p.setBrush(_node_colour(hue))
            p.drawEllipse(centre, 6 if i == self.node else 5, 6 if i == self.node else 5)
        marked = self.marked()
        if marked is not None:
            x = self._x(marked)
            p.setPen(QPen(QColor(theme.OVERLAY_LIGHT), 1, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
            p.setPen(QColor(theme.TEXT))            # how far the marked colour is from the closest node
            p.drawText(r.adjusted(5, 2, -5, -3), Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignRight,
                       coloreq.distance_text(marked, self.eq["shift"]))
        if self.node is not None:
            tint = coloreq.RANGES[self.tab]
            text = f"{coloreq.NODES[self.node]}  {self.eq[self.tab][self.node]:.{tint[3]}f}{tint[4]}"
            p.setPen(QColor(theme.TEXT))
            p.drawText(r.adjusted(5, 2, -5, -2), Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft, text)
        self._paint_grip(p)
