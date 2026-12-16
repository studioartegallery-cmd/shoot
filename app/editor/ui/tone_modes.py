# 1.1
"""What the mouse does on the picture for the tone tools: the pickers of RGB levels and of the colour equalizer, and
the equalizer's "Adjust on picture". None of them holds an unfinished change, so the rest of the editor stays usable
(`passive`)."""

import math

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPen

from app.editor import coloreq
from app.editor.ui.tone_graphs import wheel_steps
from app.ui import theme


def _rectangle(canvas, start, end, smallest=6):
    """The dragged rectangle in pixels of the picture; a click gives a small square around it."""
    ax, ay = canvas.to_image(start)
    bx, by = canvas.to_image(end)
    x0, x1 = sorted((ax, bx))
    y0, y1 = sorted((ay, by))
    if x1 - x0 < smallest and y1 - y0 < smallest:
        r = max(4.0, 4.0 * canvas.dpr() / canvas.current_zoom())
        x0, x1, y0, y1 = ax - r, ax + r, ay - r, ay + r
    return max(0.0, x0), max(0.0, y0), min(canvas.image_w, x1), min(canvas.image_h, y1)


def _outline(p, shape, draw):
    p.setBrush(Qt.BrushStyle.NoBrush)
    for color, width in ((theme.OVERLAY_DARK, 3), (theme.OVERLAY_LIGHT, 1)):
        p.setPen(QPen(QColor(color), width))
        draw(shape)


class _RectMode:
    """Click, or drag a rectangle: `done(rect)` once."""

    margin = None
    passive = True
    cancel_on_right = True

    def __init__(self, editor):
        self.editor = editor
        self.start = self.end = None

    def press(self, canvas, pos):
        ix, iy = canvas.to_image(pos)
        if not (0 <= ix < canvas.image_w and 0 <= iy < canvas.image_h):
            return False
        self.start = self.end = pos
        return True

    def move(self, canvas, pos):
        self.end = pos
        canvas.update()

    def release(self, canvas, pos):
        if self.start is None:
            return
        rect = _rectangle(canvas, self.start, pos)
        self.start = self.end = None
        self.done(rect)

    def hover(self, canvas, pos):
        canvas.setCursor(Qt.CursorShape.CrossCursor)

    def leave(self, canvas):
        pass

    def key(self, canvas, event):
        if event.key() == Qt.Key.Key_Escape:
            self.editor.finish_mode(False)
            return True
        return False

    def paint(self, p, canvas):
        if self.start is not None and self.end is not None:
            _outline(p, QRectF(self.start, self.end).normalized(), p.drawRect)


class LevelsPickMode(_RectMode):
    """which: 0 black, 1 grey, 2 white, or "region" (auto levels from the rectangle)."""

    name = "levels"

    def __init__(self, editor, which):
        super().__init__(editor)
        self.which = which

    def done(self, rect):
        which = self.which
        self.editor.finish_mode(False)
        self.editor.levels_measure(which, rect)


class EqMode(_RectMode):
    """what: "adjust" (wheel over the picture), "shift" (node placement) or "white" (white level)."""

    name = "coloreq"

    def __init__(self, editor, what):
        super().__init__(editor)
        self.what = what
        self.pos = None
        self.zoom_key = False               # A is held: the wheel zooms

    # ---- the place under the pointer

    def _sample(self, canvas, pos):
        """(hue, chroma) at this widget position from the editor's map of the picture, or None."""
        data = self.editor.eq_map
        ix, iy = canvas.to_image(pos)
        u, v = ix / canvas.image_w, iy / canvas.image_h
        if data is None or not (0 <= u < 1 and 0 <= v < 1):
            return None
        h, w = data["hue"].shape
        x, y = int(u * w), int(v * h)
        if not data["valid"][y, x]:
            return None
        x0, x1, y0, y1 = max(0, x - 1), min(w, x + 2), max(0, y - 1), min(h, y + 2)
        angle = np.radians(data["hue"][y0:y1, x0:x1])
        hue = math.degrees(math.atan2(np.sin(angle).mean(), np.cos(angle).mean())) % 360.0
        chroma = float(data["chroma"][y0:y1, x0:x1].mean())
        lightness = max(float(data["y"][y0:y1, x0:x1].mean()), 0.0) ** (1 / 3)      # as in OKLab
        return hue, chroma, chroma < coloreq.GREY * lightness

    def _node(self, hue):
        return coloreq.nearest(hue, self.editor.work["coloreq"]["shift"])[0]

    def hover(self, canvas, pos):
        if self.what == "white":
            super().hover(canvas, pos)
            return
        self.pos = pos
        canvas.setCursor(Qt.CursorShape.CrossCursor)
        sample = self._sample(canvas, pos)
        grey = self.what == "shift" and sample is not None and sample[2]
        self.editor.eq_marker(sample[0] if sample and not grey else None)
        canvas.update()

    def leave(self, canvas):
        self.pos = None
        self.editor.eq_marker(None)
        canvas.update()

    def press(self, canvas, pos):
        return False if self.what == "adjust" else super().press(canvas, pos)     # adjusting: a drag still pans

    def done(self, rect):
        data = self.editor.eq_map
        what = self.what
        self.editor.finish_mode(False)
        if data is not None:
            canvas = self.editor.canvas
            self.editor.eq_picked(what, (rect[0] / canvas.image_w, rect[1] / canvas.image_h,
                                         rect[2] / canvas.image_w, rect[3] / canvas.image_h))

    def wheel(self, canvas, event):
        """True when the turn has changed a colour; otherwise the canvas zooms."""
        if self.what != "adjust" or self.zoom_key:
            return False
        if event.modifiers() & Qt.KeyboardModifier.AltModifier:
            delta = event.angleDelta().y() or event.angleDelta().x()
            if delta:
                self.editor.tools.coloreq.step_tab(-1 if delta > 0 else 1)
            return True
        sample = self._sample(canvas, event.position())
        steps = wheel_steps(event)
        if sample is None or not steps:
            return False
        box = self.editor.tools.coloreq
        tab, node = box.tab, self._node(sample[0])
        step = coloreq.RANGES[tab][5]
        box.graph.node = node
        box._node(tab, node, self.editor.work["coloreq"][tab][node] + step * steps)
        self.editor.commit("coloreq", None)
        self.pos = event.position()
        canvas.update()
        return True

    def key(self, canvas, event):
        if event.key() == Qt.Key.Key_A and not event.modifiers():
            self.zoom_key = True
            return True
        return super().key(canvas, event)

    def key_release(self, canvas, event):
        if event.key() == Qt.Key.Key_A and not event.isAutoRepeat():
            self.zoom_key = False

    def paint(self, p, canvas):
        super().paint(p, canvas)
        if self.what == "white" or self.pos is None:
            return
        sample = self._sample(canvas, self.pos)
        if sample is None:
            return
        if self.what == "shift":
            shift = self.editor.work["coloreq"]["shift"]
            text = "Grey: no colour here" if sample[2] else coloreq.distance_text(sample[0], shift)
            canvas._tag(p, text, self.pos.x(), self.pos.y() + 38)
            return
        box = self.editor.tools.coloreq
        node = self._node(sample[0])
        lo, hi, neutral, decimals, unit, _ = coloreq.RANGES[box.tab]
        value = self.editor.work["coloreq"][box.tab][node]
        c = self.pos
        _outline(p, c, lambda at: p.drawEllipse(at, 14, 14))
        span = max(hi - neutral, neutral - lo) if box.tab != "hue" else 45.0
        angle = max(-1.0, min(1.0, (value - neutral) / span)) * 180          # how far this colour is changed
        if angle:
            p.setPen(QPen(QColor(theme.OVERLAY_LIGHT), 4))
            p.drawArc(QRectF(c.x() - 19, c.y() - 19, 38, 38), 90 * 16, int(-angle * 16))
        canvas._tag(p, f"{coloreq.NODES[node]}  {box.tab} {value:.{decimals}f}{unit}", c.x(), c.y() + 38)
