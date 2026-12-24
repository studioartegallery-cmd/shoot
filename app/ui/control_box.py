# 1.9
"""The control box under the live image (spec 6.3, Phase 4). Only drawing and signals: the behaviour is in
app/control.py. refresh(view) takes the plain data of ControlLogic.view().

Two rows. Top: the quick selectors (mode, shutter, aperture, ISO, exposure compensation, white balance, Kelvin, AF
operation), each a small label over a drop-down. Bottom: SHOOT, AF, the six focus buttons (near: L M S, far: S M L,
matching the Left and Right keys), the AF / MF indicator, live view on/off, and RESET at the far end, set apart.

Keyboard: no widget here takes keyboard focus, except the Kelvin box while the user types in it, so Ctrl + Space, F and the
arrow keys (shortcuts of the main window) never change a selector. After a choice, or Enter or Escape in the Kelvin
box, the focus is let go again. A click on the live image takes it too (LiveImageWidget has a click focus policy).

Rev 1.3 (Phase 6): the zoom and AF point group after the live view button: Fit, 1:1 (the current one shows as on) and AFp
(shows or hides the AF point marker on the live image; shown = on). refresh_view(zoom, marker, enabled) draws them.

Rev 1.4 (Phase 8): a Settings button before RESET opens the settings dialog (signal settings_requested; spec 6.3).
Rev 1.5: that button is gone from here; it is now the gear at the bottom of the left sidebar. 1:1 and AFp are disabled
for a camera that cannot do them (app/cameras.py).
Rev 1.6: zoom levels. 1:1 works on every camera (on screen where the camera has no magnified view); only AFp can be
disabled.
Rev 1.7: the AF / MF state is shown as AM (assisted manual) / MF and its key is M; F is the AF button's key.

Rev 1.9: Show grid, after AFp (signal grid_toggled): the lines on the live image. It works without a camera too.

A drop-down only emits `chosen` when the user chooses (QComboBox.activated); redrawing it from the state never does,
so the state can never send a set command back to the camera.
"""

import time

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QIntValidator
from PySide6.QtWidgets import (QApplication, QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout,
                               QWidget)

SELECTOR_ORDER = ["mode", "shutter", "aperture", "iso", "expcomp", "wb", "kelvin", "afop"]
COMMIT_GUARD = 0.25         # seconds: Enter in the Kelvin box can give two signals; the second one is dropped


def release_focus():
    """Give keyboard focus back to the window (no widget has it afterwards; the window shortcuts keep working)."""
    w = QApplication.focusWidget()
    if w is not None:
        w.clearFocus()


class SelectorBox(QWidget):
    """A small label over a drop-down. `chosen(value)` only comes from the user."""

    chosen = Signal(object)

    def __init__(self, label, editable=False, parent=None):
        super().__init__(parent)
        self._editable = editable
        self._sig = None
        self._last_commit = (None, 0.0)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(1)
        self.label = QLabel(label)
        self.label.setObjectName("selLabel")
        self.combo = QComboBox()
        self.combo.setMinimumWidth(80)
        if editable:
            self.combo.setEditable(True)
            self.combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
            self.combo.lineEdit().setValidator(QIntValidator(0, 99999, self))
            self.combo.lineEdit().setMaxLength(6)
            self.combo.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
            self.combo.lineEdit().setFocusPolicy(Qt.FocusPolicy.ClickFocus)
            self.combo.lineEdit().returnPressed.connect(self._commit_text)
            self.combo.activated.connect(lambda _i: self._commit_text())
            self.combo.lineEdit().installEventFilter(self)
        else:
            self.combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.combo.activated.connect(self._activated)
        layout.addWidget(self.label)
        layout.addWidget(self.combo)

    # ---- from the user

    def _activated(self, index):
        self._sig = None                    # the next refresh draws the state again, whatever the user's choice was
        self.chosen.emit(self.combo.itemData(index))
        release_focus()

    def _commit_text(self):
        text = self.combo.currentText().strip()
        now = time.monotonic()
        if text and not (text == self._last_commit[0] and now - self._last_commit[1] < COMMIT_GUARD):
            self._last_commit = (text, now)
            self._sig = None
            self.chosen.emit(text)
        release_focus()

    def eventFilter(self, obj, event):
        # Escape in the Kelvin box: forget what was typed, give the focus back (the next refresh restores the text)
        if obj is self.combo.lineEdit() and event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
            self._sig = None
            release_focus()
            return True
        return super().eventFilter(obj, event)

    # ---- from the state

    def update_view(self, sel):
        self.setVisible(sel["visible"])
        self.combo.setEnabled(sel["enabled"])
        items, current, text = list(sel["items"]), sel["value"], sel["text"]
        if current is not None and not any(v == current for _, v in items):
            items.insert(0, (text, current))        # a value the camera has but the box does not offer, shown as it is
        if not items:
            items = [("-", None)]
        sig = (tuple(items), current, text)
        if sig == self._sig:
            return
        if self.combo.view().isVisible():
            return                                   # the list is open: redraw it at the next refresh
        if self._editable and self.combo.lineEdit().hasFocus():
            return                                   # the user is typing
        self._sig = sig
        self.combo.blockSignals(True)
        self.combo.clear()
        for t, v in items:
            self.combo.addItem(t, v)
        index = next((i for i, (_, v) in enumerate(items) if v == current), 0)
        self.combo.setCurrentIndex(index)
        if self._editable:
            self.combo.setEditText(text)
        self.combo.blockSignals(False)


class ControlBox(QFrame):
    selector_chosen = Signal(str, object)       # key, value
    shoot = Signal()
    autofocus = Signal()
    focus = Signal(str, int)                    # 'near' or 'far', size 1 to 3
    toggle_af_mf = Signal()
    toggle_live_view = Signal()
    zoom_fit = Signal()
    zoom_1to1 = Signal()
    toggle_marker = Signal()
    grid_toggled = Signal(bool)
    reset = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("panel")
        self._mode_shown = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 8)
        layout.setSpacing(6)

        top = QHBoxLayout()
        top.setSpacing(6)
        self.selectors = {}
        for key, label in (("mode", "Mode"), ("shutter", "Shutter"), ("aperture", "Aperture"), ("iso", "ISO"),
                           ("expcomp", "Exp. comp."), ("wb", "White balance"), ("kelvin", "Kelvin"),
                           ("afop", "AF operation")):
            box = SelectorBox(label, editable=(key == "kelvin"))
            box.chosen.connect(lambda value, k=key: self.selector_chosen.emit(k, value))
            self.selectors[key] = box
            top.addWidget(box, 1)
        layout.addLayout(top)

        bottom = QHBoxLayout()
        bottom.setSpacing(6)
        self.shoot_button = self._button("SHOOT", "Shoot (Ctrl + Space)", "shoot")
        self.shoot_button.clicked.connect(self.shoot.emit)
        self.af_button = self._button("F", "Autofocus once (F)")
        self.af_button.clicked.connect(self.autofocus.emit)
        bottom.addWidget(self.shoot_button)
        bottom.addWidget(self.af_button)
        bottom.addSpacing(10)
        self.focus_buttons = []
        for direction, sizes in (("near", ("large", "medium", "small")), ("far", ("small", "medium", "large"))):
            for name in sizes:
                size = {"small": 1, "medium": 2, "large": 3}[name]
                b = self._button(name[0].upper(), f"Focus {direction}, {name} step" +
                                 (" (arrow key)" if name == "small" else " (Ctrl + arrow key)" if name == "medium"
                                  else " (Ctrl + Shift + arrow key)"), "focusStep")
                b.clicked.connect(lambda _c=False, d=direction, s=size: self.focus.emit(d, s))
                self.focus_buttons.append(b)
                bottom.addWidget(b)
            if direction == "near":
                sep = QLabel("near | far")
                sep.setObjectName("selLabel")
                sep.setAlignment(Qt.AlignmentFlag.AlignCenter)
                bottom.addWidget(sep)
        bottom.addSpacing(10)
        self.afmf_button = self._button("AM", "AM (assisted manual) or MF (M)", "afmf")
        self.afmf_button.clicked.connect(self.toggle_af_mf.emit)
        self.live_button = self._button("Live view: on", "Switch live view on or off")
        self.live_button.clicked.connect(self.toggle_live_view.emit)
        bottom.addWidget(self.afmf_button)
        bottom.addWidget(self.live_button)
        bottom.addSpacing(10)
        self.fit_button = self._button("Fit", "Show the whole picture", "viewBtn")
        self.fit_button.clicked.connect(self.zoom_fit.emit)
        self.one_button = self._button("1:1", "100% (mouse wheel: Fit to 200%)", "viewBtn")
        self.one_button.clicked.connect(self.zoom_1to1.emit)
        self.marker_button = self._button("AFp", "Show or hide the AF point marker (clicks do nothing while it is hidden)",
                                          "viewBtn")
        self.marker_button.clicked.connect(self.toggle_marker.emit)
        bottom.addWidget(self.fit_button)
        bottom.addWidget(self.one_button)
        bottom.addWidget(self.marker_button)
        self.grid_button = self._button("Show grid", "Lines to square the camera to the artwork (drag them; "
                                        "double-click one to put them back)", "viewBtn")
        self.grid_button.setCheckable(True)
        self.grid_button.toggled.connect(self._grid_toggled)
        bottom.addWidget(self.grid_button)
        bottom.addStretch(1)
        bottom.addSpacing(24)
        self.reset_button = self._button("RESET", "Reset the camera connection", "reset")
        self.reset_button.clicked.connect(self.reset.emit)
        bottom.addWidget(self.reset_button)
        layout.addLayout(bottom)

    def _grid_toggled(self, on):
        self.grid_button.setProperty("on", on)
        self.grid_button.style().unpolish(self.grid_button)
        self.grid_button.style().polish(self.grid_button)
        self.grid_toggled.emit(on)

    def _button(self, text, tip, name=None):
        b = QPushButton(text)
        b.setToolTip(tip)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        if name:
            b.setObjectName(name)
        return b

    def refresh(self, view):
        """Draw the data of ControlLogic.view(). Touches a widget only when something changed."""
        for key in SELECTOR_ORDER:
            self.selectors[key].update_view(view["selectors"][key])
        self._set_enabled(self.shoot_button, view["shoot"])
        self._set_enabled(self.af_button, view["af"])
        for b in self.focus_buttons:
            self._set_enabled(b, view["focus"])
        self._set_enabled(self.live_button, view["live_view"])
        self._set_enabled(self.afmf_button, view["toggle_af_mf"])
        text = f"Live view: {'on' if view['live_on'] else 'off'}"
        if self.live_button.text() != text:
            self.live_button.setText(text)
        mode = view["af_mf"]
        if self._mode_shown != mode:
            self._mode_shown = mode
            self.afmf_button.setText("AM" if mode == "AF" else mode)       # inside the app the state stays "AF"
            self.afmf_button.setProperty("mode", mode)
            self.afmf_button.style().unpolish(self.afmf_button)
            self.afmf_button.style().polish(self.afmf_button)
        reset_text = "Resetting..." if view["resetting"] else "RESET"
        if self.reset_button.text() != reset_text:
            self.reset_button.setText(reset_text)

    def refresh_view(self, fit, one, marker, enabled, can_magnify=True, can_place=True):
        """Fit / 1:1 / AFp: which one is on, and whether they can be used (live view on and the camera usable, and the
        camera can do it)."""
        for button, able, otherwise in (
                (self.one_button, can_magnify, "100%, enlarged from the preview: no extra detail on this camera yet"),
                (self.marker_button, can_place, "Not available for this camera yet")):
            if button.property("tip") is None:
                button.setProperty("tip", button.toolTip())
            button.setToolTip(button.property("tip") if able else otherwise)
        for button, on in ((self.fit_button, fit), (self.one_button, one), (self.marker_button, marker)):
            if bool(button.property("on")) != on:
                button.setProperty("on", on)
                button.style().unpolish(button)
                button.style().polish(button)
            self._set_enabled(button, enabled and (can_place or button is not self.marker_button))

    @staticmethod
    def _set_enabled(widget, enabled):
        if widget.isEnabled() != bool(enabled):
            widget.setEnabled(bool(enabled))
