# 1.0
"""The focus meter bar under the live image (spec 6.7, Phase 6). Only drawing: the measuring and the smoothing are in
app/analysis.py (FocusMeter), the box is kept by app/viewctl.py.

A thin bar: a dark track, a light fill that grows as the picture inside the box gets sharper, and a marker that stays at
the highest value reached. Without a box (or after a reset of the meter, before the first frame) the bar is empty and a
short hint says how to draw a box. While the live image is frozen (a shot) or the zoom is changing the bar keeps its
last picture, dimmed. Neutral greys only, like everything on and around the image (Phase 2 rule).
"""

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QFrame

from app.ui import theme

HINT = "Focus meter: Ctrl + drag on the live image to draw a box"


class FocusMeterBar(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("panel")
        self._active = False        # there is a box and a value
        self._fraction = 0.0
        self._peak = 0.0
        self._paused = False

    def set_state(self, active, fraction=0.0, peak=0.0, paused=False):
        """Redraws only when something changed."""
        fraction = round(float(fraction), 3)
        peak = round(float(peak), 3)
        if (active, fraction, peak, paused) == (self._active, self._fraction, self._peak, self._paused):
            return
        self._active, self._fraction, self._peak, self._paused = active, fraction, peak, paused
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        margin, height = 10.0, 10.0
        track = QRectF(margin, (self.height() - height) / 2.0, self.width() - 2 * margin, height)
        if not self._active:
            p.setPen(QColor(theme.TEXT_DIM))
            p.drawText(QRectF(margin, 0, self.width() - 2 * margin, self.height()),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, HINT)
            return
        p.fillRect(track, QColor(theme.METER_TRACK))
        fill = QColor(theme.METER_FILL)
        peak = QColor(theme.METER_PEAK)
        if self._paused:
            fill.setAlpha(110)
            peak.setAlpha(110)
        p.fillRect(QRectF(track.left(), track.top(), track.width() * self._fraction, track.height()), fill)
        x = track.left() + track.width() * self._peak
        p.fillRect(QRectF(x - 1.0, track.top() - 3.0, 2.0, track.height() + 6.0), peak)
