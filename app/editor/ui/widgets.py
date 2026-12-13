# 1.1
"""Small widgets of the editor: a collapsible section, a slider with a value field, and helpers."""

import math

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFrame, QHBoxLayout, QLabel, QPushButton,
                               QSizePolicy, QSlider, QVBoxLayout, QWidget)

SLIDER_STEPS = 2000


def button(text, tip="", object_name="histBtn", checkable=False):
    b = QPushButton(text)
    b.setObjectName(object_name)
    b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    b.setCheckable(checkable)
    if tip:
        b.setToolTip(tip)
    return b


def row(*widgets, spacing=4):
    h = QHBoxLayout()
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(spacing)
    for w in widgets:
        if w is None:
            h.addStretch(1)
        else:
            h.addWidget(w)
    return h


class Check(QCheckBox):
    """A check box with room for its whole text (the styled one is otherwise cut by a few pixels)."""

    def sizeHint(self):
        size = super().sizeHint()
        size.setWidth(size.width() + 12)
        return size

    def minimumSizeHint(self):
        return self.sizeHint()


def check(text, tip=""):
    c = Check(text)
    c.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    c.setToolTip(tip)
    return c


def dim_label(text=""):
    label = QLabel(text)
    label.setObjectName("rowName")
    return label


class Section(QFrame):
    """A box with a title that opens and closes it. .body is the layout for its controls (flush: without margins,
    for a panel that brings its own). toggled(open) is sent when the user clicks the title."""

    toggled = Signal(bool)

    def __init__(self, title, parent=None, flush=False):
        super().__init__(parent)
        self.setObjectName("sectionBox")
        self.title = title
        self.held = False                   # its tool is in use: it cannot be closed
        v = QVBoxLayout(self)
        v.setContentsMargins(1, 1, 1, 1)
        v.setSpacing(0)
        self.head = button("", object_name="sectionHead")
        self.head.clicked.connect(self._clicked)
        v.addWidget(self.head)
        self.inner = QWidget()
        self.inner.setObjectName("row")
        self.body = QVBoxLayout(self.inner)
        self.body.setContentsMargins(*((0, 0, 0, 0) if flush else (8, 5, 8, 5)))
        self.body.setSpacing(4)
        v.addWidget(self.inner, 1)
        self.set_open(False)

    def set_open(self, on):
        self.is_open = on
        self.head.setText(("\u25be   " if on else "\u25b8   ") + self.title)
        self.inner.setVisible(on)
        # closed, it takes only the height of its title, whatever room there is
        self.setSizePolicy(QSizePolicy.Policy.Preferred,
                           QSizePolicy.Policy.Preferred if on else QSizePolicy.Policy.Maximum)

    def hold(self, on):
        self.held = on
        if on:
            self.set_open(True)

    def _clicked(self):
        if not self.held:
            self.set_open(not self.is_open)
            self.toggled.emit(self.is_open)


class Combo(QComboBox):
    """A drop-down list that the mouse wheel does not change: the wheel scrolls the panel instead."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def wheelEvent(self, event):
        event.ignore()


class NumberBox(QDoubleSpinBox):
    """A value field: applied with Enter or when the field is left; the mouse wheel is left to the panel."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        self.setKeyboardTracking(False)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setAlignment(Qt.AlignmentFlag.AlignRight)

    def wheelEvent(self, event):
        event.ignore()

    def keyPressEvent(self, event):
        super().keyPressEvent(event)
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Escape):
            event.accept()                  # not passed on: Enter here must not close the tool that is open
            self.clearFocus()

    def setDecimals(self, decimals):
        """Changing the unit must not count as typing: Qt would send the old number as a new value."""
        blocked = self.blockSignals(True)
        super().setDecimals(decimals)
        self.blockSignals(blocked)

    def setRange(self, lo, hi):
        blocked = self.blockSignals(True)
        super().setRange(lo, hi)
        self.blockSignals(blocked)

    def put(self, value):
        """Show a value without sending a signal."""
        self.blockSignals(True)
        self.setValue(value)
        self.blockSignals(False)


class _Slider(QSlider):
    reset = Signal()

    def __init__(self):
        super().__init__(Qt.Orientation.Horizontal)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setRange(0, SLIDER_STEPS)

    def wheelEvent(self, event):
        event.ignore()

    def mouseDoubleClickEvent(self, event):
        self.reset.emit()


class _Name(QLabel):
    reset = Signal()

    def mouseDoubleClickEvent(self, event):
        self.reset.emit()


class ValueSlider(QWidget):
    """Label, value field and slider. changed(value) while the slider moves, committed(value) when a change is finished
    (slider let go, value typed, double-click for the default)."""

    changed = Signal(float)
    committed = Signal(float)

    def __init__(self, label, lo, hi, default=0.0, decimals=0, step=1.0, logarithmic=False, signed=True, suffix="",
                 parent=None):
        super().__init__(parent)
        self.setObjectName("row")
        self.lo, self.hi, self.default, self.decimals, self.log = lo, hi, default, decimals, logarithmic
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.name = _Name(label)
        self.name.setObjectName("rowName")
        self.box = NumberBox()
        self.box.setDecimals(decimals)
        self.box.setRange(lo, hi)
        self.box.setSingleStep(step)
        self.box.setSuffix(suffix)
        if signed and lo < 0:
            self.box.setPrefix("")
        self.box.setFixedWidth(96)
        self.slider = _Slider()
        v.addLayout(row(self.name, None, self.box))
        v.addWidget(self.slider)
        self._value = default
        self._start = None
        self.slider.valueChanged.connect(self._slid)
        self.slider.sliderPressed.connect(self._pressed)
        self.slider.sliderReleased.connect(self._released)
        self.box.valueChanged.connect(self._typed)
        self.slider.reset.connect(self._reset)
        self.name.reset.connect(self._reset)
        self.put(default)

    def value(self):
        return self._value

    def _to_position(self, value):
        if self.log:
            f = (math.log(value) - math.log(self.lo)) / (math.log(self.hi) - math.log(self.lo))
        else:
            f = (value - self.lo) / (self.hi - self.lo)
        return int(round(min(1.0, max(0.0, f)) * SLIDER_STEPS))

    def _to_value(self, position):
        f = position / SLIDER_STEPS
        if self.log:
            v = math.exp(math.log(self.lo) + f * (math.log(self.hi) - math.log(self.lo)))
        else:
            v = self.lo + f * (self.hi - self.lo)
        return round(v, self.decimals) + 0.0

    def put(self, value):
        """Show a value without sending a signal (the edits changed elsewhere)."""
        if self.slider.isSliderDown():
            return
        self._value = value
        self.slider.blockSignals(True)
        self.slider.setValue(self._to_position(value))
        self.slider.blockSignals(False)
        self.box.put(value)

    def _set(self, value):
        self._value = value
        self.box.put(value)

    def _pressed(self):
        self._start = self._value

    def _slid(self, position):
        value = self._to_value(position)
        if value == self._value:
            return
        self._set(value)
        self.changed.emit(value)
        if not self.slider.isSliderDown():          # a click beside the handle or an arrow key
            self.committed.emit(value)

    def _released(self):
        self.committed.emit(self._value)

    def _typed(self, value):
        value = round(value, self.decimals) + 0.0
        self.put(value)
        self.changed.emit(value)
        self.committed.emit(value)

    def _reset(self):
        self.put(self.default)
        self.changed.emit(self.default)
        self.committed.emit(self.default)
