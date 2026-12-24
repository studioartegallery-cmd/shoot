# 1.2
"""The rulers along the top and the left of the editor's picture, drawn by the canvas under every tool. They measure the size set
under Scale, from the frame's outer edge when the frame is inside that size, also in the tools that show the picture before cropping and scaling."""

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor

from app.editor import units
from app.ui import theme

RULER = 24                  # width of the rulers, logical pixels


def paint(p, canvas, unit, ppi, factor=(1.0, 1.0), border=0):
    """factor: pixels of the picture on screen for one pixel of the finished picture, across and down.
    border: screen-picture pixels before the picture at which zero lies (a frame inside the size)."""
    """Rulers in the length unit of the settings, measured on the picture at its resolution."""
    per_unit_px = units.to_mm(1.0, unit, ppi) / 25.4 * ppi          # picture pixels in one unit
    o = canvas.to_widget(-border, -border)
    small = p.font()
    small.setPixelSize(11)
    p.setFont(small)
    for horizontal in (True, False):
        screen = per_unit_px * factor[0 if horizontal else 1] * canvas.current_zoom() / canvas.dpr()   # one unit
        if screen <= 0:
            continue
        step = 1.0
        for candidate in (1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000):
            step = candidate
            if candidate * screen >= 64:
                break
        length = canvas.width() if horizontal else canvas.height()
        band = QRectF(0, 0, length, RULER) if horizontal else QRectF(0, 0, RULER, length)
        p.fillRect(band, QColor(theme.PANEL))
        start = o.x() if horizontal else o.y()
        first = math.floor((RULER - start) / (step * screen))
        last = math.ceil((length - start) / (step * screen))
        for i in range(first, last + 1):
            for k in range(5):
                at = start + (i + k / 5.0) * step * screen
                if at < RULER or at > length:
                    continue
                size = 9 if k == 0 else 4
                p.setPen(QColor(theme.TEXT_DIM))
                if horizontal:
                    p.drawLine(QPointF(at, RULER - size), QPointF(at, RULER))
                else:
                    p.drawLine(QPointF(RULER - size, at), QPointF(RULER, at))
                if k == 0:
                    label = units.fmt_number(i * step, 0)
                    p.setPen(QColor(theme.TEXT))
                    if horizontal:
                        p.drawText(QPointF(at + 3, 12), label)
                    else:
                        p.save()
                        p.translate(12, at - 3)
                        p.rotate(-90)
                        p.drawText(QPointF(0, 0), label)
                        p.restore()
    p.fillRect(QRectF(0, 0, RULER, RULER), QColor(theme.PANEL))
    p.setPen(QColor(theme.TEXT_DIM))
    p.drawText(QRectF(0, 0, RULER, RULER), Qt.AlignmentFlag.AlignCenter, unit)
