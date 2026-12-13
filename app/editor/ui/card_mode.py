# 1.0
"""Calibrate mode (spec 6.11): the centres of the four corner patches are clicked (and dragged), the sample squares are
drawn over all patches, and after the fit the poor ones carry one or two diagonals."""

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPen, QPolygonF

from app.editor import card, params
from app.ui import theme

GRAB = 12


class CardMode:
    name = "card"
    margin = None

    def __init__(self, editor, card_name):
        self.editor = editor
        self.card = card_name
        self.points = []            # fractions of the picture, as clicked
        self.result = None          # card.fit's answer for these points
        self.error = ""
        self.token = 0              # of the newest fit asked for
        self.drag = None
        # the card is shown whole and as photographed: lens correction and rotation only
        editor.work["perspective"] = dict(params.PERSPECTIVE_DEFAULT, guides_h=[None, None], guides_v=[None, None],
                                          corners=[None] * 4)
        editor.work["crop"] = dict(params.CROP_DEFAULT)
        editor.work["scale"] = dict(params.SCALE_DEFAULT)

    def set_card(self, name):
        self.card = name
        self.solve()

    def solve(self):
        """Ask for a new fit when all four points are there."""
        self.result, self.error = None, ""
        self.token += 1
        if len(self.points) == 4:
            self.editor.request_card_fit(self)
        self.editor.card_state_changed()

    def can_apply(self):
        return self.result is not None and not any(self.result["clipped"])

    # ---- mouse

    def _screen(self, canvas, f):
        return canvas.to_widget(f[0] * canvas.image_w, f[1] * canvas.image_h)

    def _fraction(self, canvas, pos):
        ix, iy = canvas.to_image(pos)
        return [min(1.0, max(0.0, ix / canvas.image_w)), min(1.0, max(0.0, iy / canvas.image_h))]

    def _near(self, canvas, pos):
        for i, p in enumerate(self.points):
            d = self._screen(canvas, p) - pos
            if d.x() * d.x() + d.y() * d.y() <= GRAB * GRAB:
                return i
        return None

    def press(self, canvas, pos):
        i = self._near(canvas, pos)
        if i is None:
            ix, iy = canvas.to_image(pos)
            if len(self.points) == 4 or not (0 <= ix < canvas.image_w and 0 <= iy < canvas.image_h):
                return False                    # the canvas pans
            self.points.append(self._fraction(canvas, pos))
            i = len(self.points) - 1
        self.drag = i
        self.result, self.error = None, ""
        self.token += 1                         # a fit still being made is for other points
        canvas.update()
        return True

    def move(self, canvas, pos):
        if self.drag is not None:
            self.points[self.drag] = self._fraction(canvas, pos)
            canvas.update()

    def release(self, canvas, pos):
        if self.drag is not None:
            self.drag = None
            self.solve()
            canvas.update()

    def hover(self, canvas, pos):
        canvas.setCursor(Qt.CursorShape.SizeAllCursor if self._near(canvas, pos) is not None
                         else Qt.CursorShape.CrossCursor)

    def leave(self, canvas):
        pass

    def key(self, canvas, event):
        if event.key() == Qt.Key.Key_Escape:
            self.editor.finish_mode(False)
            return True
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.editor.apply_card()
            return True
        if event.key() == Qt.Key.Key_Backspace and self.points:
            self.points.pop()
            self.solve()
            canvas.update()
            return True
        return False

    # ---- drawing

    def _squares(self, canvas):
        """The sample squares as fractions: those that were measured, or a first idea of them."""
        if self.result is not None:
            return self.result["squares"]
        if len(self.points) != 4:
            return []
        W, H = canvas.image_w, canvas.image_h
        try:
            centres, half = card.patches(card.turns([(x * W, y * H) for x, y in self.points])[0])
        except card.CardError:
            return []
        return [[[(x + dx * r) / W, (y + dy * r) / H] for dx, dy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
                for (x, y), r in zip(centres, half)]

    def paint(self, p, canvas):
        dark, light = QPen(QColor(theme.OVERLAY_DARK), 3), QPen(QColor(theme.OVERLAY_LIGHT), 1)

        def lines(a, b):
            for pen in (dark, light):
                p.setPen(pen)
                p.drawLine(a, b)

        for i, square in enumerate(self._squares(canvas)):
            c = [self._screen(canvas, f) for f in square]
            p.setBrush(Qt.BrushStyle.NoBrush)
            for pen in (dark, light):
                p.setPen(pen)
                p.drawPolygon(QPolygonF(c))
            if self.result is None:
                continue
            if self.result["clipped"][i]:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(theme.WARNING))
                p.drawPolygon(QPolygonF(c))
                continue
            if self.result["de"][i] > card.GOOD:
                lines(c[0], c[2])
            if self.result["de"][i] > 2 * card.GOOD:
                lines(c[1], c[3])
        p.setBrush(Qt.BrushStyle.NoBrush)
        for f in self.points:
            at = self._screen(canvas, f)
            for pen in (dark, light):
                p.setPen(pen)
                p.drawEllipse(at, 7.0, 7.0)
            lines(at + QPointF(-3, 0), at + QPointF(3, 0))
            lines(at + QPointF(0, -3), at + QPointF(0, 3))
