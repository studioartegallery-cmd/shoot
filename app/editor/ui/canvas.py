# 1.7
"""The image area of the editor (spec 4.1, 4.6, 4.7): the picture on neutral dark grey, zoom with the wheel up to 200 %,
panning, the frame, the checkerboard where there is no picture, the Before / After split and the loupe.

Coordinates
  image    pixels of the finished picture without frame (0..image_w); the frame lies outside, at negative values
  zoom     physical screen pixels per image pixel: 1.0 = 100 %
  widget   Qt's logical pixels

What is drawn are "layers" rendered by the worker: a small one of the whole picture and, when zoomed in, a sharp one of
the visible part. A tool mode (perspective, crop, white-balance picker) may draw on top and take the mouse and keys;
without one, the light sensor (app/editor/ui/sensor.py) may draw its boxes and take the drags on them.

Rulers (app/editor/ui/rulers.py) run along the top and the left whatever tool is on; `ruler` tells their unit and the
picture's resolution.

On the compare screen there are two canvases; `navigated`, `panned` and `follow` keep their zoom the same and their
places together."""

import json
import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QWidget

from app.editor.ui import rulers
from app.ui import theme

MAX_ZOOM = 2.0
MIN_OUT = 0.25                  # of Fit: how far a tool with `zoom_out` may step back from the picture
WHEEL_STEP = 1.2
SPLIT_GRAB = 9
DROP = "drop"                   # wanted(): this slot is not needed
MARGIN = 30                     # room around the picture at Fit, enough for the rulers


class Layer:
    """image: QImage of the rectangle (x, y, w, h) of the picture rendered at scale z; size: (w, h) of the whole picture
    at scale 1 when it was rendered; serial: the request it answers."""

    def __init__(self, image, z, x, y, size, serial=0):
        self.image, self.z, self.x, self.y, self.size, self.serial = image, z, x, y, size, serial

    def fractions(self):
        """The covered part of the picture, as fractions."""
        w, h = self.size
        return (self.x / (w * self.z), self.y / (h * self.z),
                self.image.width() / (w * self.z), self.image.height() / (h * self.z))


def qimage_of(pixels):
    """(h, w, 4) uint8 RGBA as a QImage that owns its data."""
    h, w = pixels.shape[:2]
    return QImage(pixels.tobytes(), w, h, 4 * w, QImage.Format.Format_RGBA8888).copy()


def _checkerboard():
    tile = QPixmap(16, 16)
    tile.fill(QColor("#5a5a5a"))
    p = QPainter(tile)
    p.fillRect(0, 0, 8, 8, QColor("#7a7a7a"))
    p.fillRect(8, 8, 8, 8, QColor("#7a7a7a"))
    p.end()
    return QBrush(tile)


class Canvas(QWidget):
    view_changed = Signal()                 # zoom, pan or size: other renders may be needed
    zoom_changed = Signal()
    navigated = Signal()                    # zoomed or fitted by the user or the program, not just resized
    panned = Signal(object)                 # moved: by how much, as fractions of the picture (0 where it could not)
    double_clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(400, 300)
        self.image_w, self.image_h, self.frame_px = 1, 1, 0
        self.frame_color = QColor("#ffffff")
        self.margin = MARGIN
        self.ruler = None                   # () -> (length unit, pixels per inch of the picture)
        self.zoom = None                    # None = Fit
        self.center = QPointF(0.5, 0.5)     # the point of the picture in the middle, as fractions
        self.has_picture = False
        self.base = self.detail = None
        self.before_base = self.before_detail = None
        self.around = None                  # what the perspective has pushed past the picture's edges
        self.split = False
        self.split_at = 0.5                 # fraction of the widget width
        self.mode = None
        self.sensor = None                  # SensorOverlay while the light sensor is on
        self.loupe = None                   # (QImage or None, widget position, size, guide lines, fixed box or None)
        self.message = ""
        self._drag = None
        self._checker = _checkerboard()

    # ---- the picture

    def set_picture_shape(self, w, h, frame_px, frame_color):
        changed = (w, h, frame_px) != (self.image_w, self.image_h, self.frame_px)
        self.image_w, self.image_h, self.frame_px = max(1, w), max(1, h), frame_px
        self.frame_color = QColor(frame_color)
        self.has_picture = True
        if changed and self.zoom is not None:
            if self.min_zoom() * 0.999 > self.zoom or abs(self.zoom / self.fit_zoom() - 1) <= 0.001:
                self.zoom = None
            self._clamp()
        self.update()

    def clear(self):
        self.has_picture = False
        self.base = self.detail = self.before_base = self.before_detail = self.around = None
        self.loupe = None
        self.zoom = None
        self.center = QPointF(0.5, 0.5)
        self.update()

    # ---- coordinates

    def dpr(self):
        return self.devicePixelRatioF()

    def fit_zoom(self):
        w, h = self.image_w + 2 * self.frame_px, self.image_h + 2 * self.frame_px
        aw = max(50, self.width() - 2 * self.margin) * self.dpr()
        ah = max(50, self.height() - 2 * self.margin) * self.dpr()
        return min(aw / w, ah / h)

    def current_zoom(self):
        return self.fit_zoom() if self.zoom is None else self.zoom

    def max_zoom(self):
        return max(MAX_ZOOM, self.fit_zoom())

    def min_zoom(self):
        return self.fit_zoom() * (MIN_OUT if getattr(self.mode, "zoom_out", False) else 1.0)

    def is_zoomed(self):
        return self.zoom is not None

    def origin(self):
        """Widget position of image pixel (0, 0), on a whole physical pixel."""
        z, d = self.current_zoom(), self.dpr()
        cx = 0.5 if self.zoom is None else self.center.x()
        cy = 0.5 if self.zoom is None else self.center.y()
        return QPointF(round(self.width() * d / 2 - cx * self.image_w * z) / d,
                       round(self.height() * d / 2 - cy * self.image_h * z) / d)

    def to_widget(self, ix, iy):
        o, k = self.origin(), self.current_zoom() / self.dpr()
        return QPointF(o.x() + ix * k, o.y() + iy * k)

    def to_image(self, pos):
        o, k = self.origin(), self.current_zoom() / self.dpr()
        return (pos.x() - o.x()) / k, (pos.y() - o.y()) / k

    def image_rect(self):
        return QRectF(self.to_widget(0, 0), self.to_widget(self.image_w, self.image_h))

    def visible_rect(self):
        """(x0, y0, x1, y1) of the picture that is on the screen, as fractions."""
        ax, ay = self.to_image(QPointF(0, 0))
        bx, by = self.to_image(QPointF(self.width(), self.height()))
        return (max(0.0, ax / self.image_w), max(0.0, ay / self.image_h),
                min(1.0, bx / self.image_w), min(1.0, by / self.image_h))

    # ---- zoom and pan

    def fit(self):
        self.zoom = None
        self.center = QPointF(0.5, 0.5)
        self._moved(True)
        self.navigated.emit()

    def set_zoom(self, zoom, anchor=None):
        """Zoom keeping the picture point under `anchor` (widget position) where it is."""
        fit = self.fit_zoom()
        before = self.current_zoom()
        zoom = min(self.max_zoom(), max(self.min_zoom(), zoom))
        if anchor is None:
            anchor = QPointF(self.width() / 2, self.height() / 2)
        ix, iy = self.to_image(anchor)
        if abs(zoom / fit - 1) <= 0.001 or (before < fit * 0.999 and zoom > fit):     # Fit is a stop on the way in
            self.fit()
            return
        self.zoom = zoom
        d = self.dpr()
        self.center = QPointF((ix - (anchor.x() - self.width() / 2) * d / zoom) / self.image_w,
                              (iy - (anchor.y() - self.height() / 2) * d / zoom) / self.image_h)
        self._clamp()
        self._moved(True)
        self.navigated.emit()

    def set_center(self, fx, fy):
        if self.zoom is None:
            return
        before = QPointF(self.center)
        self.center = QPointF(fx, fy)
        self._clamp()
        self._moved(False)
        self.panned.emit(self.center - before)

    def follow(self, other, shift=None):
        """The zoom and place of another canvas: 100 % is 100 % on both, and Fit stays Fit. The place is the same
        fraction of the picture, or, with a shift (lined up by hand), the other's place plus so many pixels of the
        picture, which holds at every zoom."""
        if not self.has_picture:
            return
        zoom = None if other.zoom is None else min(self.max_zoom(), other.zoom)
        if zoom is not None and zoom <= self.fit_zoom() * 1.001:
            zoom = None
        self.zoom = zoom
        if zoom is None:
            self.center = QPointF(0.5, 0.5)
        elif shift is None:
            self.center = QPointF(other.center)
        else:
            self.center = QPointF((other.center.x() * other.image_w + shift.x()) / self.image_w,
                                  (other.center.y() * other.image_h + shift.y()) / self.image_h)
        self._clamp()
        self._moved(True)

    # ---- what to render

    def wanted(self, slot, edits, geo, variant, previous):
        """What to ask a render thread for this slot ("…base": the whole picture, "…detail": the visible part,
        sharp). previous: what was asked before, (key, covered rectangle). None: that will do; DROP: the slot is
        not needed; otherwise (key, covered rectangle, scale, rectangle)."""
        detail = slot.endswith("detail")
        base = min(1.0, self.fit_zoom())
        rect = have = None
        if detail:
            z = min(1.0, self.current_zoom())
            if not self.is_zoomed() or z <= base * 1.02:
                return DROP
        else:
            z = base
        key = json.dumps([edits, variant, z, geo.out_w, geo.out_h], sort_keys=True)
        if not detail:
            return None if previous and previous[0] == key else (key, have, z, rect)
        x0, y0, x1, y1 = self.visible_rect()
        W, H = max(1, int(round(geo.out_w * z))), max(1, int(round(geo.out_h * z)))
        need = (math.floor(x0 * W), math.floor(y0 * H), math.ceil(x1 * W), math.ceil(y1 * H))
        if previous and previous[0] == key:
            old = previous[1]
            if old[0] <= need[0] and old[1] <= need[1] and old[2] >= need[2] and old[3] >= need[3]:
                return None
        mx, my = int((need[2] - need[0]) * 0.15) + 8, int((need[3] - need[1]) * 0.15) + 8
        have = (max(0, need[0] - mx), max(0, need[1] - my), min(W, need[2] + mx), min(H, need[3] + my))
        rect = (have[0], have[1], have[2] - have[0], have[3] - have[1])
        return key, have, z, rect

    def _clamp(self):
        if self.zoom is None:
            return
        d, f = self.dpr(), self.frame_px

        def axis(value, view, size):
            half = view * d / 2 / self.zoom                     # half the screen, in image pixels
            lo, hi = (-f + half) / size, (size + f - half) / size
            return 0.5 if lo >= hi else min(hi, max(lo, value))

        self.center = QPointF(axis(self.center.x(), self.width(), self.image_w),
                              axis(self.center.y(), self.height(), self.image_h))

    def _moved(self, zoomed):
        self.update()
        self.view_changed.emit()
        if zoomed:
            self.zoom_changed.emit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.zoom is not None:
            self._clamp()
        self._moved(True)

    # ---- drawing

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(theme.IMAGE_BACKGROUND))
        if not self.has_picture or self.base is None:
            p.setPen(QColor(theme.TEXT_DIM))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.message)
            return
        if self.frame_px:
            outer = QRectF(self.to_widget(-self.frame_px, -self.frame_px),
                           self.to_widget(self.image_w + self.frame_px, self.image_h + self.frame_px))
            p.fillRect(outer, self.frame_color)
        rect = self.image_rect()
        if self.around is not None:                 # dimmed, so the picture's own edge stays clear
            p.save()
            p.setOpacity(0.55)
            self._draw_layer(p, self.around)
            p.restore()
        p.save()
        p.setBrushOrigin(rect.topLeft())
        p.fillRect(rect, self._checker)
        p.restore()
        if self.split:
            x = round(self.split_at * self.width())
            p.save()
            p.setClipRect(QRectF(0, 0, x, self.height()))
            self._layers(p, self.before_base, self.before_detail)
            p.setClipRect(QRectF(x, 0, self.width() - x, self.height()))
            self._layers(p, self.base, self.detail)
            p.restore()
            self._split_line(p, x)
        else:
            self._layers(p, self.base, self.detail)
        if self.mode is not None:
            p.save()
            self.mode.paint(p, self)
            p.restore()
        elif self.sensor is not None:
            self.sensor.paint(p, self)
        if self.ruler is not None:
            p.save()
            rulers.paint(p, self, *self.ruler())
            p.restore()
        if self.loupe is not None:
            self._paint_loupe(p)
        if self.message:
            self._tag(p, self.message, self.width() / 2, self.height() - 30)

    def _layers(self, p, base, detail):
        rect = self.image_rect()
        z = self.current_zoom()
        for layer in (base, detail):
            if layer is None:
                continue
            if layer is detail and (z <= self.base.z * 1.02 or layer.size != (self.image_w, self.image_h)
                                    or abs(layer.z - min(1.0, z)) > 1e-6):
                continue                        # an old detail of another zoom or another crop
            self._draw_layer(p, layer)

    def _draw_layer(self, p, layer):
        rect, z = self.image_rect(), self.current_zoom()
        fx, fy, fw, fh = layer.fractions()
        target = QRectF(rect.x() + fx * rect.width(), rect.y() + fy * rect.height(),
                        fw * rect.width(), fh * rect.height())
        # above 100 % the pixels are shown as they are, below it the reduction is smoothed
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, z / layer.z < 1.5)
        p.drawImage(target, layer.image)

    def _split_line(self, p, x):
        p.setPen(QPen(QColor(theme.OVERLAY_DARK), 3))
        p.drawLine(QPointF(x, 0), QPointF(x, self.height()))
        p.setPen(QPen(QColor(theme.OVERLAY_LIGHT), 1))
        p.drawLine(QPointF(x, 0), QPointF(x, self.height()))
        self._tag(p, "Before", x - 46, rulers.RULER + 16)
        self._tag(p, "After", x + 42, rulers.RULER + 16)

    def _tag(self, p, text, cx, cy):
        metrics = p.fontMetrics()
        w, h = metrics.horizontalAdvance(text) + 18, metrics.height() + 6
        box = QRectF(cx - w / 2, cy - h / 2, w, h)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(20, 20, 20, 200))
        p.drawRoundedRect(box, 3, 3)
        p.setPen(QColor(theme.OVERLAY_LIGHT))
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)

    def _paint_loupe(self, p):
        image, pos, size, lines, box = self.loupe
        fixed = box is not None                     # a frame on a corner: only the guides, nothing over the middle
        if not fixed:
            x, y = pos.x() + 40, pos.y() + 40
            if x + size > self.width():
                x = pos.x() - 40 - size
            if y + size > self.height():
                y = pos.y() - 40 - size
            box = QRectF(x, y, size, size)
        p.fillRect(box, QColor(theme.IMAGE_BACKGROUND))
        if image is not None:
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
            p.drawImage(box, image)
        for kind, f in lines:                       # the guides that run through this part
            if kind == "h":
                a, b = QPointF(box.left(), box.top() + f * size), QPointF(box.right(), box.top() + f * size)
            else:
                a, b = QPointF(box.left() + f * size, box.top()), QPointF(box.left() + f * size, box.bottom())
            for color, width in ((theme.OVERLAY_LIGHT, 5), (theme.OVERLAY_DARK, 3)):   # black with a white edge
                p.setPen(QPen(QColor(color), width))
                p.drawLine(a, b)
        c = box.center()
        p.setBrush(Qt.BrushStyle.NoBrush)
        for color, width in ((theme.OVERLAY_DARK, 3), (theme.OVERLAY_LIGHT, 1)):
            p.setPen(QPen(QColor(color), width))
            if fixed:
                p.drawRect(box)
                continue
            p.drawLine(QPointF(c.x() - 16, c.y()), QPointF(c.x() - 4, c.y()))
            p.drawLine(QPointF(c.x() + 4, c.y()), QPointF(c.x() + 16, c.y()))
            p.drawLine(QPointF(c.x(), c.y() - 16), QPointF(c.x(), c.y() - 4))
            p.drawLine(QPointF(c.x(), c.y() + 4), QPointF(c.x(), c.y() + 16))
            p.drawRect(box)

    # ---- mouse and keys

    def wheelEvent(self, event):
        if not self.has_picture:
            return
        if self.mode is not None and hasattr(self.mode, "wheel") and self.mode.wheel(self, event):
            event.accept()
            return
        steps = event.angleDelta().y() / 120.0
        if steps:
            self.set_zoom(self.current_zoom() * WHEEL_STEP ** steps, event.position())
        event.accept()

    def mousePressEvent(self, event):
        self.setFocus()
        if not self.has_picture:
            return
        pos = event.position()
        if (self.split and event.button() == Qt.MouseButton.LeftButton
                and abs(pos.x() - self.split_at * self.width()) <= SPLIT_GRAB):
            self._drag = ("split",)
            return
        if event.button() == Qt.MouseButton.RightButton and getattr(self.mode, "cancel_on_right", False):
            self.mode.editor.finish_mode(False)
            return
        on_ruler = self._on_ruler(pos)                  # no tool starts anything there
        if event.button() == Qt.MouseButton.LeftButton and not on_ruler and self.mode is not None and self.mode.press(self, pos):
            self._drag = ("mode",)
            return
        if (event.button() == Qt.MouseButton.LeftButton and not on_ruler and self.mode is None and self.sensor is not None
                and self.sensor.press(self, pos)):
            self._drag = ("sensor",)
            return
        if event.button() in (Qt.MouseButton.LeftButton, Qt.MouseButton.MiddleButton) and self.zoom is not None:
            self._drag = ("pan", pos, QPointF(self.center))
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def _on_ruler(self, pos):
        return self.ruler is not None and (pos.x() < rulers.RULER or pos.y() < rulers.RULER)

    def mouseDoubleClickEvent(self, event):
        if (event.button() == Qt.MouseButton.LeftButton and self.has_picture and self.mode is None
                and self.sensor is not None and self.sensor.double(self, event.position())):
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self.double_clicked.emit()
        super().mouseDoubleClickEvent(event)

    def mouseMoveEvent(self, event):
        if not self.has_picture:
            return
        pos = event.position()
        if self._drag is None:
            if self.split and abs(pos.x() - self.split_at * self.width()) <= SPLIT_GRAB:
                self.setCursor(Qt.CursorShape.SplitHCursor)
            elif self._on_ruler(pos):
                self.setCursor(Qt.CursorShape.ArrowCursor)
                if self.mode is not None:
                    self.mode.leave(self)               # a magnifier that follows the mouse goes away
            elif self.mode is not None:
                self.mode.hover(self, pos)
            elif self.sensor is not None and self.sensor.over(self, pos):
                pass
            else:
                self.setCursor(Qt.CursorShape.OpenHandCursor if self.zoom is not None
                               else Qt.CursorShape.ArrowCursor)
        elif self._drag[0] == "split":
            self.split_at = min(0.98, max(0.02, pos.x() / max(1, self.width())))
            self.update()
        elif self._drag[0] == "mode":
            self.mode.move(self, pos)
        elif self._drag[0] == "sensor":
            if self.sensor is not None:
                self.sensor.move(self, pos)
        else:
            _, start, center = self._drag
            k = self.current_zoom() / self.dpr()
            self.set_center(center.x() - (pos.x() - start.x()) / k / self.image_w,
                            center.y() - (pos.y() - start.y()) / k / self.image_h)

    def mouseReleaseEvent(self, event):
        drag, self._drag = self._drag, None
        if drag and drag[0] == "mode" and self.mode is not None:
            self.mode.release(self, event.position())
        elif drag and drag[0] == "sensor" and self.sensor is not None:
            self.sensor.release(self, event.position())
        elif drag and drag[0] == "pan":
            self.unsetCursor()

    def leaveEvent(self, event):
        if self.mode is not None and self._drag is None:
            self.mode.leave(self)

    def keyPressEvent(self, event):
        if self.mode is not None and self.mode.key(self, event):
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if self.mode is not None and hasattr(self.mode, "key_release"):
            self.mode.key_release(self, event)
        super().keyReleaseEvent(event)
