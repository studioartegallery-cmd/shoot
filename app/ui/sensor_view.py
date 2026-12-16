# 1.1
"""How the light sensor looks, shared by the live view (app/ui/live_view.py, app/ui/right_sidebar.py) and the editor
(app/editor/ui/sensor.py): paint() draws the boxes on a picture, Readout lists their values, SizeSlider sets how
large they are."""

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QSlider, QVBoxLayout, QWidget

from app.lightsensor import COUNT, GOOD_STOPS, MIDDLE, SIZE_DEFAULT, SIZE_STEPS, box_text
from app.ui import theme

CELLS = ((0, 0), (0, 2), (2, 0), (2, 2), (1, 1))     # (row, column) of the boxes 1 to 5 in the readout
EXPOSURE_ADVICE = {"bright": "too bright: close the aperture or use a faster shutter",
                   "dark": "too dark: open the aperture or use a slower shutter"}


def _outline(painter, box, pens):
    painter.setBrush(Qt.BrushStyle.NoBrush)
    for color, width, style in pens:
        pen = QPen(QColor(color))
        pen.setWidthF(width)
        pen.setStyle(style)
        painter.setPen(pen)
        painter.drawRect(box)


def paint(painter, bounds, sensor, aspect, to_widget):
    """The boxes of `sensor` (lightsensor.LightSensor) on a picture of this aspect, each with its number and, when there
    is a reading, its stops. bounds: the QRectF to stay inside; to_widget(u, v) gives (x, y) in widget pixels."""
    reading = sensor.reading
    metrics = painter.fontMetrics()
    solid, dashed = Qt.PenStyle.SolidLine, Qt.PenStyle.DashLine
    painter.save()
    painter.setClipRect(bounds)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    for i in range(COUNT):
        u0, v0, u1, v1 = sensor.box(i, aspect)
        x0, y0 = to_widget(u0, v0)
        x1, y1 = to_widget(u1, v1)
        off = i == MIDDLE and not sensor.middle_on
        if off:                                     # faint and dashed: there, but not counting
            pens = ((theme.OVERLAY_DARK, 2.0, dashed), (theme.TEXT_DIM, 1.0, dashed))
        else:
            pens = ((theme.OVERLAY_DARK, 3.0, solid), (theme.OVERLAY_LIGHT, 1.2, solid))
        _outline(painter, QRectF(x0, y0, x1 - x0, y1 - y0), pens)
        text = str(i + 1) if reading is None else f"{i + 1}   {box_text(reading, i)}"
        colour = theme.OVERLAY_LIGHT
        if off:
            text, colour = f"{i + 1}   off", theme.TEXT_DIM
        elif reading is not None and (i in reading.too_bright or i in reading.too_dark):
            colour = theme.WARNING
        elif reading is not None and reading.good:
            colour = theme.SENSOR_OK
        w, h = metrics.horizontalAdvance(text) + 12, metrics.height() + 6
        top = y0 - h - 3 if y0 - h - 3 >= bounds.top() else y1 + 3
        label = QRectF(min(max((x0 + x1 - w) / 2, bounds.left()), bounds.right() - w), top, w, h)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 185))
        painter.drawRoundedRect(label, 4, 4)
        painter.setPen(QColor(colour))
        painter.drawText(label, Qt.AlignmentFlag.AlignCenter, text)
    painter.restore()


def _put(label, text, colour):
    if label.text() != text:
        label.setText(text)
    style = f"color: {colour};"
    if label.styleSheet() != style:
        label.setStyleSheet(style)


SLIDER_STYLE = f"""
QSlider {{ background: transparent; }}
QSlider::groove:horizontal {{ height: 4px; background: {theme.METER_TRACK}; border-radius: 2px; }}
QSlider::handle:horizontal {{ width: 10px; margin: -6px 0; background: {theme.TEXT}; border: 1px solid
    {theme.OVERLAY_DARK}; border-radius: 3px; }}
QSlider::handle:horizontal:disabled {{ background: {theme.BUTTON_HOVER}; }}
"""


class _Slider(QSlider):
    reset = Signal()

    def wheelEvent(self, event):
        event.ignore()                      # the wheel passing over the sidebar must not resize the boxes

    def mouseDoubleClickEvent(self, event):
        self.reset.emit()


class SizeSlider(QWidget):
    """"Box size" 1 to 10 in one line. changed(size) while it moves, committed(size) when the change is finished;
    a double-click goes back to 5."""

    changed = Signal(int)
    committed = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("row")
        h = QHBoxLayout(self)
        h.setContentsMargins(8, 0, 8, 0)
        h.setSpacing(8)
        name = QLabel("Box size")
        name.setObjectName("rowName")
        self.slider = _Slider(Qt.Orientation.Horizontal)
        self.slider.setRange(*SIZE_STEPS)
        self.slider.setPageStep(1)
        self.slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)      # the arrow keys stay with the focus steps
        self.slider.setStyleSheet(SLIDER_STYLE)
        self.slider.setToolTip("How large the five boxes are (5 is the usual size). Double-click: back to 5.")
        self.number = QLabel("")
        self.number.setObjectName("rowValue")
        self.number.setFixedWidth(22)
        self.number.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        h.addWidget(name)
        h.addWidget(self.slider, 1)
        h.addWidget(self.number)
        self.slider.valueChanged.connect(self._moved)
        self.slider.sliderReleased.connect(lambda: self.committed.emit(self.slider.value()))
        self.slider.reset.connect(lambda: self.slider.setValue(SIZE_DEFAULT))
        self.put(SIZE_DEFAULT)

    def put(self, size):
        """Show a size without sending a signal."""
        self.slider.blockSignals(True)
        self.slider.setValue(size)
        self.slider.blockSignals(False)
        self.number.setText(str(size))

    def _moved(self, size):
        self.number.setText(str(size))
        self.changed.emit(size)
        if not self.slider.isSliderDown():          # a click beside the handle
            self.committed.emit(size)


class Readout(QWidget):
    """The five values laid out like the boxes' first places, the spread and one line of advice."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("row")
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(2)
        grid = QGridLayout()
        grid.setContentsMargins(8, 2, 8, 2)
        grid.setVerticalSpacing(0)
        self.values = []
        for row, column in CELLS:
            label = QLabel("")
            label.setObjectName("rowValue")
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            grid.addWidget(label, row, column)
            grid.setColumnStretch(column, 1)
            self.values.append(label)
        v.addLayout(grid)
        self.spread = QLabel("")
        self.spread.setObjectName("rowValue")
        self.note = QLabel("")
        self.note.setObjectName("rowName")
        self.note.setWordWrap(True)
        for label in (self.spread, self.note):
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            v.addWidget(label)

    def put(self, reading, waiting, stale="", advice=EXPOSURE_ADVICE, extra=""):
        """reading: a lightsensor.Reading, or None and then `waiting` says why. stale: why the reading is an old one (it
        is shown grey), "" when it is current. extra: a second line under the note."""
        colour = theme.TEXT_DIM if stale or reading is None else (theme.SENSOR_OK if reading.good else theme.TEXT)
        for i, label in enumerate(self.values):
            own = colour
            if reading is not None and not stale and (i in reading.too_bright or i in reading.too_dark):
                own = theme.WARNING
            elif reading is not None and i in reading.off:
                own = theme.TEXT_DIM
            _put(label, f"{i + 1}:  " + ("-" if reading is None else box_text(reading, i)), own)
        if reading is None:
            spread, text = "-", waiting
        else:
            spread = f"Brightest to darkest: {reading.spread:.2f} stop"
            if reading.too_bright or reading.too_dark:
                spread = "Brightest to darkest: -"
            if stale:
                text = stale
            elif reading.too_bright:
                text = f"Box {reading.too_bright[0] + 1} is {advice['bright']}"
            elif reading.too_dark:
                text = f"Box {reading.too_dark[0] + 1} is {advice['dark']}"
            elif reading.good:
                text = f"Even (within {GOOD_STOPS} stop)"
            else:
                text = f"Brightest: box {reading.brightest + 1}.  Darkest: box {reading.darkest + 1}."
        _put(self.spread, spread, colour)
        _put(self.note, f"{text}\n{extra}" if extra else text, theme.TEXT_DIM)
