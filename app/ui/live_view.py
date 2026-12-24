# 2.6
"""The live image widget (spec 6.6, 6.7; Phase 2, 4, 6).

Paints the frame itself, scaled to fit, aspect ratio kept, centred on grey. It scales by the size of the frame it
receives (960 x 640 at Fit, 1360 x 904 when magnified), so the same code serves both. It is a plain QWidget with its own
paintEvent, not a QLabel, because the AF point marker, the focus box and its handles are drawn on it.

Rev 1.1 (Phase 4): set_overlay(text) draws a short note on top of the frame ("Shooting..."), and a click on the image
takes the keyboard focus (click focus policy), so a click also lets go of the Kelvin box.

Rev 2.0 (Phase 6): the AF marker, the focus box with its three handles, and the mouse. The widget draws and converts
coordinates; the rules (click, drag, Ctrl + drag, handles, wheel) are in app/gestures.py and the state (AF point, box,
zoom) in app/viewctl.py, so both can be tested without a display. The widget is the "mapper" of Gestures:
shown_kind(), to_full(), to_widget(), pan_delta() convert between widget pixels and the full-picture coordinates of
app/geometry.py, using image_rect() and the size of the frame that is shown (the overlay always follows the frame
that is on screen, also while the zoom is changing). The marker, the box and the handles are thin, light grey with a
dark edge, no colour, so the colours of the picture can still be judged.

Rev 2.1: set_distance(text) writes the focus distance in the bottom right corner (the window gives a text only in manual
focus). The AF marker is drawn only for a camera that is told the AF point (app/cameras.py).

Rev 2.2: zoom levels. Only the part of the frame given by ViewControl.shown_rect() is painted, and the level is written
in the bottom right corner (not at Fit), with the focus distance left of it.

Rev 2.3: the light sensor (app/lightsensor.py). set_sensor() puts its five boxes on the picture; each is dragged with
the mouse (a press inside a box does not reach the gestures). They are read from every frame of the whole picture and
the reading goes out with sensor_read; sensor_moved says a box was let go. A double-click on the middle box switches it
off (drawn faint and dashed) or on again, also reported with sensor_moved.

Rev 2.6: the grid (set_grid), two horizontal and two vertical lines across the picture, to square the camera to the
artwork. They stay put on the screen at every zoom. Each is dragged with the mouse (a press on a line does not reach
the gestures); a double-click on one puts all four back.
"""

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from app import geometry as g
from app.gestures import Gestures
from app.lightsensor import MIDDLE
from app.ui import sensor_view, theme
from app.ui.right_sidebar import qimage_rgb

MARKER_GAP = 4.0            # pixels: the marker is a cross with an empty middle
MARKER_ARM = 13.0
HANDLE_SIZE = 9.0
GRID_LINES = (0.1, 0.9)     # where the grid's lines start, as fractions of the picture (the same as perspective's guides)
GRID_GRAB = 5


class LiveImageWidget(QWidget):
    sensor_read = Signal(object, str)       # lightsensor.Reading or None, and why there is none ("", "zoom", "wait")
    sensor_moved = Signal()                 # a sensor box was let go after a drag, or the middle one switched

    def __init__(self, parent=None):
        super().__init__(parent)
        self._image = None          # QImage of the newest frame
        self._dimmed = False
        self._hint = "Waiting for the live image..."
        self._overlay = ""
        self._distance = ""
        self._view = None           # app.viewctl.ViewControl
        self.gestures = None
        self._sensor = None         # app.lightsensor.LightSensor while the light sensor is on
        self._drag = None           # (box number, du, dv) while a sensor box is dragged
        self._grid_on = False
        self._grid = {"h": list(GRID_LINES), "v": list(GRID_LINES)}
        self._grid_drag = None      # ("h" or "v", line number) while a grid line is dragged
        self.setMouseTracking(True)         # the cursor shows that a grid line can be dragged
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(320, 213)
        self.setAutoFillBackground(False)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)

    # ---- API

    def set_view(self, view):
        """The ViewControl whose AF point, box and zoom this widget draws and changes with the mouse."""
        self._view = view
        self.gestures = Gestures(view, self)

    def set_frame(self, image):
        """Show a new frame (a QImage). Repaints."""
        if image is None or image.isNull():
            return
        self._image = image
        self._read_sensor()
        self.update()

    def clear(self):
        self._image = None
        self._drag = None
        if self._sensor is not None:
            self._sensor.reset()
            self.sensor_read.emit(None, "wait")
        self.update()

    def set_dimmed(self, dimmed):
        """Dim the last frame (used while the camera is disconnected)."""
        if dimmed != self._dimmed:
            self._dimmed = dimmed
            self.update()

    def set_hint(self, text):
        self._hint = text
        self.update()

    def set_overlay(self, text):
        """A note over the frame (empty text removes it)."""
        if text != self._overlay:
            self._overlay = text
            self.update()

    def set_distance(self, text):
        """The focus distance, bottom right (empty text removes it)."""
        if text != self._distance:
            self._distance = text
            self.update()

    def set_grid(self, on):
        """Show or hide the grid. The lines stay where they were left."""
        self._grid_on, self._grid_drag = on, None
        if not on:
            self.unsetCursor()
        self.update()

    def set_sensor(self, sensor):
        """Put the light sensor's boxes on the picture, or take them away (None)."""
        self._sensor, self._drag = sensor, None
        if sensor is not None:
            sensor.reset()
            if self._image is None:
                self.sensor_read.emit(None, "wait")
            else:
                self._read_sensor()
        self.update()

    def sensor_resized(self):
        """The boxes have another size: draw them and read them again."""
        self._read_sensor()
        self.update()

    def _read_sensor(self, only=None):
        if self._sensor is None or self._image is None:
            return
        if self.shown_kind() != "fit":              # the camera's magnified picture does not hold all the boxes
            self._sensor.reset()
            self.sensor_read.emit(None, "zoom")
            return
        image = self._image
        reading = self._sensor.feed(lambda x, y, w, h: qimage_rgb(image.copy(x, y, w, h)),
                                    image.width(), image.height(), only)
        self.sensor_read.emit(reading, "" if reading is not None else "wait")

    def _aspect(self):
        return self._image.width() / self._image.height()

    def frame(self):
        """The newest frame (a QImage), or None."""
        return self._image

    def has_frame(self):
        return self._image is not None

    def image_rect(self):
        """Where the image is painted, in widget coordinates (a QRectF), or None without a frame."""
        if self._image is None:
            return None
        iw, ih = self._image.width(), self._image.height()
        scale = min(self.width() / iw, self.height() / ih)
        w, h = iw * scale, ih * scale
        return QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)

    # ---- the mapper of Gestures (widget pixels <-> full-picture coordinates)

    def shown_kind(self):
        """'fit' or 'zoom' (what the frame on screen is), None without a frame."""
        if self._image is None:
            return None
        return g.kind_of_frame(self._image.width(), self._image.height())

    def _shown(self):
        """(u0, v0, size) of what is on screen, in full-picture coordinates."""
        if self._view is None:
            return (0.0, 0.0, 1.0)
        return self._view.shown_rect(self.shown_kind())

    def _source_rect(self):
        """The part of the frame that is painted, in frame pixels."""
        u0, v0, size = self._shown()
        fu, fv, whole = 0.0, 0.0, 1.0
        if self.shown_kind() == "zoom" and self._view is not None:
            (fu, fv), whole = self._view.origin, g.WINDOW
        iw, ih = self._image.width(), self._image.height()
        return QRectF((u0 - fu) / whole * iw, (v0 - fv) / whole * ih, size / whole * iw, size / whole * ih)

    def to_full(self, x, y, clamp=False):
        rect = self.image_rect()
        if rect is None:
            return None
        fx, fy = (x - rect.x()) / rect.width(), (y - rect.y()) / rect.height()
        tol = 0.5 / rect.width()                                # half a pixel: a point on the border counts as inside
        if not clamp and (fx < -tol or fx > 1.0 + tol or fy < -tol or fy > 1.0 + tol):
            return None
        fx, fy = g.clamp(fx, 0.0, 1.0), g.clamp(fy, 0.0, 1.0)
        u0, v0, size = self._shown()
        return (u0 + fx * size, v0 + fy * size)

    def to_widget(self, u, v):
        rect = self.image_rect()
        u0, v0, size = self._shown()
        return (rect.x() + (u - u0) / size * rect.width(), rect.y() + (v - v0) / size * rect.height())

    def pan_delta(self, dx, dy):
        """The picture follows the mouse: moving the mouse right moves the corner of what is shown to the left."""
        rect = self.image_rect()
        size = self._shown()[2]
        return (-dx / rect.width() * size, -dy / rect.height() * size)

    # ---- the mouse

    def _grab_sensor(self, x, y):
        """Start dragging the sensor box under the pixel (x, y). False when there is none."""
        if self._sensor is None or self._dimmed or self.shown_kind() != "fit":
            return False
        full = self.to_full(x, y)
        if full is None:
            return False
        i = self._sensor.hit(full[0], full[1], self._aspect())
        if i is None:
            return False
        u, v = self._sensor.positions[i]
        self._drag = (i, u - full[0], v - full[1])
        return True

    def _drag_sensor(self, x, y):
        full = self.to_full(x, y, clamp=True)
        if full is None or self._sensor is None:
            return
        i, du, dv = self._drag
        self._sensor.move(i, full[0] + du, full[1] + dv, self._aspect())
        self._read_sensor(only=i)
        self.update()

    def _grid_at(self, x, y):
        """("h" or "v", line number) of the grid line under the pixel (x, y), or None."""
        rect = self.image_rect()
        if not self._grid_on or self._dimmed or rect is None or not rect.contains(QPointF(x, y)):
            return None
        near = [(abs(y - rect.y() - f * rect.height()), "h", i) for i, f in enumerate(self._grid["h"])]
        near += [(abs(x - rect.x() - f * rect.width()), "v", i) for i, f in enumerate(self._grid["v"])]
        distance, kind, i = min(near)
        return (kind, i) if distance <= GRID_GRAB else None

    def _drag_grid(self, x, y):
        rect = self.image_rect()
        if rect is None:
            return
        kind, i = self._grid_drag
        f = (y - rect.y()) / rect.height() if kind == "h" else (x - rect.x()) / rect.width()
        self._grid[kind][i] = g.clamp(f, 0.0, 1.0)
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._grab_sensor(event.position().x(), event.position().y()):
            super().mousePressEvent(event)
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self._grid_drag = self._grid_at(event.position().x(), event.position().y())
            if self._grid_drag is not None:
                super().mousePressEvent(event)
                return
        if event.button() == Qt.MouseButton.LeftButton and self.gestures is not None:
            ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
            self.gestures.press(event.position().x(), event.position().y(), ctrl)
            self.update()
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._grab_sensor(event.position().x(), event.position().y()):
            i, self._drag = self._drag[0], None
            if i == MIDDLE:
                self._sensor.toggle_middle()
                self._read_sensor()
                self.sensor_moved.emit()
                self.update()
                return
        if (event.button() == Qt.MouseButton.LeftButton
                and self._grid_at(event.position().x(), event.position().y()) is not None):
            self._grid, self._grid_drag = {"h": list(GRID_LINES), "v": list(GRID_LINES)}, None
            self.update()
            return
        super().mouseDoubleClickEvent(event)            # anywhere else: an ordinary press, as before

    def mouseMoveEvent(self, event):
        if self._drag is not None:
            self._drag_sensor(event.position().x(), event.position().y())
            return
        if self._grid_drag is not None:
            self._drag_grid(event.position().x(), event.position().y())
            return
        if not event.buttons():
            line = self._grid_at(event.position().x(), event.position().y())
            if line is None:
                self.unsetCursor()
            else:
                self.setCursor(Qt.CursorShape.SplitVCursor if line[0] == "h" else Qt.CursorShape.SplitHCursor)
        if self.gestures is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.gestures.move(event.position().x(), event.position().y())
            self.update()

    def mouseReleaseEvent(self, event):
        if self._drag is not None and event.button() == Qt.MouseButton.LeftButton:
            self._drag_sensor(event.position().x(), event.position().y())
            self._drag = None
            self.sensor_moved.emit()
            return
        if self._grid_drag is not None and event.button() == Qt.MouseButton.LeftButton:
            self._drag_grid(event.position().x(), event.position().y())
            self._grid_drag = None
            return
        if event.button() == Qt.MouseButton.LeftButton and self.gestures is not None:
            self.gestures.release(event.position().x(), event.position().y())
            self.update()

    def wheelEvent(self, event):
        if self.gestures is not None and self.gestures.wheel(event.angleDelta().y()):
            event.accept()
            self.update()
        else:
            event.ignore()

    # ---- painting

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(theme.IMAGE_BACKGROUND))
        rect = self.image_rect()
        if rect is None:
            painter.setPen(QColor(theme.TEXT_DIM))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self._hint)
            return
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawImage(rect, self._image, self._source_rect())
        if self._dimmed:
            painter.fillRect(rect, QColor(0, 0, 0, 140))
        else:
            self._paint_grid(painter, rect)
            self._paint_marks(painter, rect)
            self._paint_sensor(painter, rect)
            self._paint_corner(painter, rect)
        if self._overlay:
            metrics = painter.fontMetrics()
            w = metrics.horizontalAdvance(self._overlay) + 24
            h = metrics.height() + 12
            box = QRectF(rect.center().x() - w / 2, rect.top() + 12, w, h)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(0, 0, 0, 170))
            painter.drawRoundedRect(box, 4, 4)
            painter.setPen(QColor(theme.TEXT))
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, self._overlay)

    def _paint_corner(self, painter, rect):
        """Bottom right: the zoom level (not at Fit) and, left of it, the focus distance."""
        texts = []
        if self._view is not None and self._view.scale is not None:
            texts.append(f"{round(self._view.scale * 100)}%")
        if self._distance:
            texts.append(self._distance)
        metrics = painter.fontMetrics()
        right = rect.right() - 8
        for text in texts:
            w, h = metrics.horizontalAdvance(text) + 16, metrics.height() + 8
            box = QRectF(right - w, rect.bottom() - h - 8, w, h)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(0, 0, 0, 170))
            painter.drawRoundedRect(box, 4, 4)
            painter.setPen(QColor(theme.TEXT))
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
            right -= w + 6

    def _paint_marks(self, painter, rect):
        """The focus box with its handles, and the AF marker. Only what lies inside the picture on screen is drawn."""
        view = self._view
        if view is None:
            return
        painter.save()
        painter.setClipRect(rect)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        preview = self.gestures.preview_box if self.gestures is not None else None
        box = preview if preview is not None else view.box
        if box is not None:
            u0, v0, u1, v1 = box.rect()
            x0, y0 = self.to_widget(u0, v0)
            x1, y1 = self.to_widget(u1, v1)
            self._stroke(painter, lambda: painter.drawRect(QRectF(x0, y0, x1 - x0, y1 - y0)))
            if view.interactive():
                for u, v in box.handles().values():
                    x, y = self.to_widget(u, v)
                    self._handle(painter, x, y)
        if view.marker_visible:
            x, y = self.to_widget(*view.af)
            self._stroke(painter, lambda: self._cross(painter, x, y))
        painter.restore()

    def _paint_grid(self, painter, rect):
        if not self._grid_on:
            return
        painter.save()
        lines = [(QPointF(rect.left(), rect.y() + f * rect.height()), QPointF(rect.right(), rect.y() + f * rect.height()))
                 for f in self._grid["h"]]
        lines += [(QPointF(rect.x() + f * rect.width(), rect.top()), QPointF(rect.x() + f * rect.width(), rect.bottom()))
                  for f in self._grid["v"]]
        for a, b in lines:
            self._stroke(painter, lambda: painter.drawLine(a, b))
        painter.restore()

    def _paint_sensor(self, painter, rect):
        if self._sensor is not None and self.shown_kind() == "fit":
            sensor_view.paint(painter, rect, self._sensor, self._aspect(), self.to_widget)

    @staticmethod
    def _stroke(painter, draw):
        """Draw twice: a wide dark line, then a thin light one over it, so it shows on any picture."""
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for color, width in ((theme.OVERLAY_DARK, 3.0), (theme.OVERLAY_LIGHT, 1.2)):
            pen = QPen(QColor(color))
            pen.setWidthF(width)
            pen.setCapStyle(Qt.PenCapStyle.FlatCap)
            painter.setPen(pen)
            draw()

    @staticmethod
    def _cross(painter, x, y):
        a, b = MARKER_GAP, MARKER_ARM
        painter.drawLine(QPointF(x - b, y), QPointF(x - a, y))
        painter.drawLine(QPointF(x + a, y), QPointF(x + b, y))
        painter.drawLine(QPointF(x, y - b), QPointF(x, y - a))
        painter.drawLine(QPointF(x, y + a), QPointF(x, y + b))

    @staticmethod
    def _handle(painter, x, y):
        half = HANDLE_SIZE / 2.0
        pen = QPen(QColor(theme.OVERLAY_DARK))
        pen.setWidthF(1.5)
        painter.setPen(pen)
        painter.setBrush(QColor(theme.OVERLAY_LIGHT))
        painter.drawRect(QRectF(x - half, y - half, HANDLE_SIZE, HANDLE_SIZE))
