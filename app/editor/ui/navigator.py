# 1.0
"""The navigator (spec 4.3): the whole picture small, with the visible part as a rectangle that can be dragged."""

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

from app.ui import theme

HEIGHT = 220


class Navigator(QWidget):
    def __init__(self, canvas, parent=None):
        super().__init__(parent)
        self.canvas = canvas
        self.image = None
        self.setFixedHeight(HEIGHT)
        self._grab = None
        canvas.view_changed.connect(self.update)

    def set_image(self, image):
        self.image = image
        self.update()

    def _picture_rect(self):
        """Where the framed picture is drawn."""
        c = self.canvas
        w, h = c.image_w + 2 * c.frame_px, c.image_h + 2 * c.frame_px
        k = min((self.width() - 12) / w, (self.height() - 12) / h)
        return QRectF((self.width() - w * k) / 2, (self.height() - h * k) / 2, w * k, h * k), k

    def _inner(self):
        rect, k = self._picture_rect()
        f = self.canvas.frame_px * k
        return rect.adjusted(f, f, -f, -f)

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(theme.IMAGE_BACKGROUND))
        if self.image is None or not self.canvas.has_picture:
            return
        rect, _ = self._picture_rect()
        if self.canvas.frame_px:
            p.fillRect(rect, self.canvas.frame_color)
        inner = self._inner()
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawImage(inner, self.image)
        if self.canvas.is_zoomed():
            x0, y0, x1, y1 = self.canvas.visible_rect()
            view = QRectF(inner.x() + x0 * inner.width(), inner.y() + y0 * inner.height(),
                          (x1 - x0) * inner.width(), (y1 - y0) * inner.height())
            for color, width in ((theme.OVERLAY_DARK, 3), (theme.OVERLAY_LIGHT, 1)):
                p.setPen(QPen(QColor(color), width))
                p.drawRect(view)

    def _go(self, pos):
        inner = self._inner()
        if inner.width() > 0 and inner.height() > 0:
            self.canvas.set_center((pos.x() - inner.x()) / inner.width() - self._grab[0],
                                   (pos.y() - inner.y()) / inner.height() - self._grab[1])

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or not self.canvas.is_zoomed():
            return
        inner = self._inner()
        fx = (event.position().x() - inner.x()) / inner.width()
        fy = (event.position().y() - inner.y()) / inner.height()
        x0, y0, x1, y1 = self.canvas.visible_rect()
        if x0 <= fx <= x1 and y0 <= fy <= y1:               # taken where it is
            self._grab = (fx - self.canvas.center.x(), fy - self.canvas.center.y())
        else:                                               # a press elsewhere jumps there
            self._grab = (0.0, 0.0)
        self._go(event.position())

    def mouseMoveEvent(self, event):
        if self._grab is not None:
            self._go(event.position())

    def mouseReleaseEvent(self, event):
        self._grab = None
