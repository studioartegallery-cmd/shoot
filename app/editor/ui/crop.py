# 1.0
"""Crop mode (spec 6.4) and the white-balance picker (spec 6.7)."""

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPen

from app.editor import geometry
from app.ui import theme

GRAB = 10
MIN_PIXELS = 16


class CropMode:
    name = "crop"
    margin = 30

    def __init__(self, editor):
        self.editor = editor
        rect = editor.work["crop"]["rect"]
        self.rect = list(rect) if rect else [0.0, 0.0, 1.0, 1.0]
        self.ratio = editor.work["crop"]["ratio"]
        self.drag = None

    # ---- the ratio

    def _canvas_size(self):
        geo = self.editor.geometry("nocrop")
        return geo.canvas_w, geo.canvas_h

    def aspect(self):
        """Width / height of the rectangle in fractions that gives the chosen ratio in pixels, or None for free."""
        w, h = self._canvas_size()
        value = geometry.ratio_value(self.ratio, self.editor.original_aspect(),
                                     self.editor.work["perspective"]["real_size"])
        return None if value is None else value * h / w

    def set_ratio(self, name):
        """The largest rectangle of the new shape inside the present one, around its middle."""
        self.ratio = name
        a = self.aspect()
        if a is not None:
            x0, y0, x1, y1 = self.rect
            w, h = x1 - x0, y1 - y0
            if w / h > a:
                w = h * a
            else:
                h = w / a
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            self.rect = [cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2]
        self._changed()

    def _changed(self):
        self.editor.work["crop"] = {"rect": None if self.rect == [0.0, 0.0, 1.0, 1.0] else list(self.rect),
                                    "ratio": self.ratio}
        self.editor.canvas.update()
        self.editor.update_crop_info()

    # ---- mouse

    def _screen_rect(self, canvas):
        r = canvas.image_rect()
        x0, y0, x1, y1 = self.rect
        return QRectF(r.x() + x0 * r.width(), r.y() + y0 * r.height(), (x1 - x0) * r.width(), (y1 - y0) * r.height())

    def _fraction(self, canvas, pos):
        ix, iy = canvas.to_image(pos)
        return min(1.0, max(0.0, ix / canvas.image_w)), min(1.0, max(0.0, iy / canvas.image_h))

    def _hit(self, canvas, pos):
        """(horizontal edge, vertical edge) as -1 / 0 / 1, (0, 0) for inside, None for outside."""
        r = self._screen_rect(canvas)
        if not r.adjusted(-GRAB, -GRAB, GRAB, GRAB).contains(pos):
            return None
        hx = -1 if abs(pos.x() - r.left()) <= GRAB else 1 if abs(pos.x() - r.right()) <= GRAB else 0
        hy = -1 if abs(pos.y() - r.top()) <= GRAB else 1 if abs(pos.y() - r.bottom()) <= GRAB else 0
        return hx, hy

    def press(self, canvas, pos):
        hit = self._hit(canvas, pos)
        u, v = self._fraction(canvas, pos)
        if hit is None:
            self.drag = ("new", u, v)
        elif hit == (0, 0):
            self.drag = ("move", u, v, list(self.rect))
        else:
            self.drag = ("size", hit, list(self.rect))
        return True

    def move(self, canvas, pos):
        if self.drag is None:
            return
        u, v = self._fraction(canvas, pos)
        w, h = self._canvas_size()
        mx, my = MIN_PIXELS / w, MIN_PIXELS / h
        a = self.aspect()
        kind = self.drag[0]
        if kind == "move":
            _, u0, v0, (x0, y0, x1, y1) = self.drag
            dx = min(1 - x1, max(-x0, u - u0))
            dy = min(1 - y1, max(-y0, v - v0))
            self.rect = [x0 + dx, y0 + dy, x1 + dx, y1 + dy]
        elif kind == "new":
            _, u0, v0 = self.drag
            if abs(u - u0) < mx or abs(v - v0) < my:
                return
            self.rect = self._from_anchor(u0, v0, u, v, a)
        else:
            _, (hx, hy), (x0, y0, x1, y1) = self.drag
            if hx and hy:                                       # a corner: the opposite one stays
                ax = x1 if hx < 0 else x0
                ay = y1 if hy < 0 else y0
                u = min(u, ax - mx) if hx < 0 else max(u, ax + mx)
                v = min(v, ay - my) if hy < 0 else max(v, ay + my)
                self.rect = self._from_anchor(ax, ay, u, v, a)
            elif hx:
                x0, x1 = (min(u, x1 - mx), x1) if hx < 0 else (x0, max(u, x0 + mx))
                if a is not None:
                    cy = (y0 + y1) / 2
                    height = min((x1 - x0) / a, 2 * min(cy, 1 - cy))
                    width = height * a
                    x0, x1 = (x1 - width, x1) if hx < 0 else (x0, x0 + width)
                    y0, y1 = cy - height / 2, cy + height / 2
                self.rect = [x0, y0, x1, y1]
            else:
                y0, y1 = (min(v, y1 - my), y1) if hy < 0 else (y0, max(v, y0 + my))
                if a is not None:
                    cx = (x0 + x1) / 2
                    width = min((y1 - y0) * a, 2 * min(cx, 1 - cx))
                    height = width / a
                    y0, y1 = (y1 - height, y1) if hy < 0 else (y0, y0 + height)
                    x0, x1 = cx - width / 2, cx + width / 2
                self.rect = [x0, y0, x1, y1]
        self._changed()

    @staticmethod
    def _from_anchor(ax, ay, u, v, a):
        """The rectangle from the fixed corner (ax, ay) towards (u, v), of shape a, inside the picture."""
        w, h = abs(u - ax), abs(v - ay)
        sx, sy = 1 if u >= ax else -1, 1 if v >= ay else -1
        if a is not None:
            if w / max(h, 1e-9) > a:
                h = w / a
            else:
                w = h * a
            k = min(1.0, (1 - ax if sx > 0 else ax) / max(w, 1e-9), (1 - ay if sy > 0 else ay) / max(h, 1e-9))
            w, h = w * k, h * k
        x, y = ax + sx * w, ay + sy * h
        return [max(0.0, min(ax, x)), max(0.0, min(ay, y)), min(1.0, max(ax, x)), min(1.0, max(ay, y))]

    def release(self, canvas, pos):
        self.drag = None
        canvas.update()

    def hover(self, canvas, pos):
        hit = self._hit(canvas, pos)
        shapes = {(0, 0): Qt.CursorShape.SizeAllCursor, (-1, 0): Qt.CursorShape.SizeHorCursor,
                  (1, 0): Qt.CursorShape.SizeHorCursor, (0, -1): Qt.CursorShape.SizeVerCursor,
                  (0, 1): Qt.CursorShape.SizeVerCursor, (-1, -1): Qt.CursorShape.SizeFDiagCursor,
                  (1, 1): Qt.CursorShape.SizeFDiagCursor, (1, -1): Qt.CursorShape.SizeBDiagCursor,
                  (-1, 1): Qt.CursorShape.SizeBDiagCursor}
        canvas.setCursor(shapes.get(hit, Qt.CursorShape.CrossCursor))

    def leave(self, canvas):
        pass

    def key(self, canvas, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.editor.finish_mode(True)
        elif event.key() == Qt.Key.Key_Escape:
            self.editor.finish_mode(False)
        else:
            return False
        return True

    def paint(self, p, canvas):
        image = canvas.image_rect()
        r = self._screen_rect(canvas)
        shade = QColor(0, 0, 0, 150)
        p.fillRect(QRectF(image.left(), image.top(), image.width(), r.top() - image.top()), shade)
        p.fillRect(QRectF(image.left(), r.bottom(), image.width(), image.bottom() - r.bottom()), shade)
        p.fillRect(QRectF(image.left(), r.top(), r.left() - image.left(), r.height()), shade)
        p.fillRect(QRectF(r.right(), r.top(), image.right() - r.right(), r.height()), shade)
        if self.drag is not None:                               # the rule-of-thirds grid while dragging
            p.setPen(QPen(QColor(230, 230, 230, 160), 1))
            for i in (1, 2):
                x, y = r.left() + r.width() * i / 3, r.top() + r.height() * i / 3
                p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
                p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(theme.OVERLAY_DARK), 3))
        p.drawRect(r)
        p.setPen(QPen(QColor(theme.OVERLAY_LIGHT), 1))
        p.drawRect(r)
        p.setPen(QPen(QColor(theme.OVERLAY_DARK), 1))
        p.setBrush(QColor(theme.OVERLAY_LIGHT))
        for fx in (0.0, 0.5, 1.0):
            for fy in (0.0, 0.5, 1.0):
                if fx == 0.5 and fy == 0.5:
                    continue
                p.drawRect(QRectF(r.left() + r.width() * fx - 4, r.top() + r.height() * fy - 4, 8, 8))


class PickerMode:
    """Click on something neutral, or drag a small rectangle over it."""

    name = "wb"
    margin = None           # the view stays as it is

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
        ax, ay = canvas.to_image(self.start)
        bx, by = canvas.to_image(pos)
        x0, x1 = sorted((ax, bx))
        y0, y1 = sorted((ay, by))
        if x1 - x0 < 6 and y1 - y0 < 6:                         # a click: a small square around it
            r = max(4.0, 4.0 * canvas.dpr() / canvas.current_zoom())
            x0, x1, y0, y1 = ax - r, ax + r, ay - r, ay + r
        self.start = self.end = None
        self.editor.pick_white((max(0.0, x0), max(0.0, y0), min(canvas.image_w, x1), min(canvas.image_h, y1)))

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
            r = QRectF(self.start, self.end).normalized()
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(theme.OVERLAY_DARK), 3))
            p.drawRect(r)
            p.setPen(QPen(QColor(theme.OVERLAY_LIGHT), 1))
            p.drawRect(r)
