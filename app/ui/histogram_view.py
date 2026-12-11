# 1.1
"""The histogram drawing (spec 6.8, Phase 7). Only drawing: the counting is in app/analysis.py (histogram_of).

Modes: "luma" (brightness, grey), "rgb" (the three channels on top of each other, added so overlaps turn light) and
"split" (red, green, blue in three bands). Scales: "lin" (the height follows the count; the two end bins are left out of
the scale so a clipped spike does not flatten the rest, the spike itself is drawn full height) and "log" (every bin
that is not empty is visible). Without data a short text is shown; while the picture is not current (live view off, camera
lost, shot in progress) the graph is dimmed. The channel colours are the only colours in the right sidebar besides the
warning colour (theme.py rev 1.4).
"""

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from app.ui import theme

GRAPH_HEIGHT = 140
MODES = ("luma", "rgb", "split")


class HistogramView(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(GRAPH_HEIGHT)
        self._data = None
        self._mode = "luma"
        self._scale = "lin"
        self._dim = False
        self._text = ""

    def set_data(self, data, text=""):
        """data: a HistogramData or None. text: shown instead of the graph when there is no data."""
        self._data, self._text = data, text
        self.update()

    def set_mode(self, mode):
        if mode != self._mode:
            self._mode = mode
            self.update()

    def set_scale(self, scale):
        if scale != self._scale:
            self._scale = scale
            self.update()

    def set_dim(self, dim):
        if dim != self._dim:
            self._dim = dim
            self.update()

    # ---- drawing

    def _heights(self, counts):
        """256 values 0..1."""
        c = [float(v) for v in counts]
        if self._scale == "log":
            c = [math.log1p(v) for v in c]
            top = max(c) or 1.0
        else:
            top = max(c[1:255]) or max(c) or 1.0       # the end bins do not set the scale
        return [min(1.0, v / top) for v in c]

    def _band(self, p, rect, counts, color, additive):
        h = self._heights(counts)
        n = len(h)
        path = QPainterPath()
        path.moveTo(rect.left(), rect.bottom())
        for i, v in enumerate(h):
            path.lineTo(rect.left() + rect.width() * i / (n - 1), rect.bottom() - rect.height() * v)
        path.lineTo(rect.right(), rect.bottom())
        path.closeSubpath()
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus if additive
                             else QPainter.CompositionMode.CompositionMode_SourceOver)
        p.fillPath(path, color)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        p.fillRect(rect, QColor(theme.IMAGE_BACKGROUND))
        if self._dim:
            p.setOpacity(0.45)
        p.setPen(QPen(QColor(theme.PANEL_BORDER), 1))
        for i in (1, 2, 3):                                       # quarter lines
            x = rect.left() + rect.width() * i / 4.0
            p.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
        if self._data is None:
            p.setPen(QColor(theme.TEXT_DIM))
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, self._text)
        else:
            d = self._data
            if self._mode == "luma":
                self._band(p, rect, d.luma, QColor(theme.HIST_LUMA), False)
            elif self._mode == "rgb":
                for counts, col in ((d.r, theme.HIST_R), (d.g, theme.HIST_G), (d.b, theme.HIST_B)):
                    self._band(p, rect, counts, QColor(col), True)
            else:
                third = rect.height() / 3.0
                for k, (counts, col) in enumerate(((d.r, theme.HIST_R), (d.g, theme.HIST_G), (d.b, theme.HIST_B))):
                    band = QRectF(rect.left(), rect.top() + k * third + 1.0, rect.width(), third - 2.0)
                    self._band(p, band, counts, QColor(col), False)
        p.setOpacity(1.0)
        p.setPen(QPen(QColor(theme.PANEL_BORDER), 1))
        p.drawRect(rect)
