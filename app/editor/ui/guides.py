# 1.1
"""Perspective mode (spec 6.3): rulers, up to two horizontal and two vertical guides, the four target points where they
cross, and putting the artwork's corners onto them while the picture bends: a click on a corner sends it to its
crossing and opens a magnifying frame there, in which the arrow keys move the picture pixel by pixel. While a crossing
is missing, a corner is dragged instead.

The mode works on the editor's working copy of the edits; OK keeps it, Esc throws it away."""

import copy
import math

import numpy as np

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen

from app.editor import geometry, units
from app.ui import theme

RULER = 24                  # width of the rulers, logical pixels
GUIDE_GRAB = 6
SNAP = 12                   # screen pixels (spec 6.3.4)
CLICK = 3                   # a press that moves less is not a drag


class PerspectiveMode:
    name = "perspective"
    zoom_out = True         # the wheel goes further out than Fit, to reach corners pushed past the edges
    margin = 56             # room around the picture for the rulers and for corners pulled outwards

    def __init__(self, editor):
        self.editor = editor
        self.drag = None            # ("guide", "h"|"v", index, press position or None) or ("corner", ...)
        self.pinned = None          # the corner whose magnifying frame is open
        self.before = None          # (index, corner, last corner) as they were before the frame opened, for Esc
        self.last_corner = None
        self.mouse = None

    # ---- helpers

    @property
    def pers(self):
        return self.editor.work["perspective"]

    def _fraction(self, canvas, pos):
        ix, iy = canvas.to_image(pos)
        return ix / canvas.image_w, iy / canvas.image_h

    def _screen(self, canvas, u, v):
        return canvas.to_widget(u * canvas.image_w, v * canvas.image_h)

    def _source_point(self, u, v):
        """The point of the unbent picture (fractions) that is now shown at (u, v), or None where there is none."""
        geo = self.editor.geometry("nocrop")
        w, h = geo.canvas_w, geo.canvas_h
        matrix, _ = geometry.perspective_matrix(self.pers, w, h)
        back = np.linalg.inv(matrix)
        if back[2] @ (u * w, v * h, 1.0) <= 0:                  # beyond the horizon
            return None
        x, y = geometry.apply_matrix(back, u * w, v * h)
        inside = -0.01 <= x / w <= 1.01 and -0.01 <= y / h <= 1.01
        return [x / w, y / h] if inside else None

    def _changed(self):
        self.editor.work_changed()

    def _set_pers(self, new):
        """Take a changed perspective if the picture can be computed from it."""
        geo = self.editor.geometry("nocrop")
        _, ok = geometry.perspective_matrix(new, geo.canvas_w, geo.canvas_h)
        if ok:
            self.editor.work["perspective"] = new
            self._changed()
        return ok

    def guide_at(self, canvas, pos):
        rect = canvas.image_rect()
        best = None
        for kind, values in (("h", self.pers["guides_h"]), ("v", self.pers["guides_v"])):
            for i, value in enumerate(values):
                if value is None:
                    continue
                if kind == "h":
                    d = abs(pos.y() - (rect.y() + value * rect.height()))
                else:
                    d = abs(pos.x() - (rect.x() + value * rect.width()))
                if d <= GUIDE_GRAB and (best is None or d < best[0]):
                    best = (d, kind, i)
        return None if best is None else best[1:]

    def set_guide(self, kind, index, value):
        new = copy.deepcopy(self.pers)
        new["guides_h" if kind == "h" else "guides_v"][index] = value
        geo = self.editor.geometry("nocrop")
        if value is not None:               # a removed guide stays removed, also with a real size entered
            new = geometry.apply_real_size(new, geo.canvas_w, geo.canvas_h)
        if not self._set_pers(new):
            # the guides themselves may always move; only the bending waits for a usable position
            self.editor.work["perspective"] = new
            self._changed()

    def place_guides(self):
        new = copy.deepcopy(self.pers)
        new["guides_h"], new["guides_v"] = [0.1, 0.9], [0.1, 0.9]
        geo = self.editor.geometry("nocrop")
        new = geometry.apply_real_size(new, geo.canvas_w, geo.canvas_h)
        self.editor.work["perspective"] = new
        self._changed()

    def set_real_size(self, size):
        new = copy.deepcopy(self.pers)
        new["real_size"] = size
        geo = self.editor.geometry("nocrop")
        new = geometry.apply_real_size(new, geo.canvas_w, geo.canvas_h)
        self.editor.work["perspective"] = new
        self._changed()

    def close_frame(self):
        self.pinned = None
        self.editor.loupe_hide()

    def _state_of(self, index):
        return index, copy.deepcopy(self.pers["corners"][index]), self.last_corner

    def undo_frame(self):
        """Esc: the corner as it was before its frame opened, and the frame closed."""
        index, corner, last = self.before
        self.close_frame()
        self.last_corner = last
        new = copy.deepcopy(self.pers)
        new["corners"][index] = corner
        self._set_pers(new)

    def reset(self):
        self.close_frame()
        new = copy.deepcopy(self.pers)
        new["corners"] = [None, None, None, None]
        self.last_corner = None
        self.editor.work["perspective"] = new
        self._changed()

    def nudge(self, dx, dy):
        """Move the picture under the open corner (or the last placed one) by whole pixels of the photo."""
        index = self.pinned if self.pinned is not None else self.last_corner
        if index is None or self.pers["corners"][index] is None:
            return
        geo = self.editor.geometry("nocrop")
        if self.pinned is None:                 # the arrows open the frame again: Esc returns to here
            self.before = self._state_of(index)
        new = copy.deepcopy(self.pers)
        c = new["corners"][index]
        c["p"] = [c["p"][0] - dx / geo.canvas_w, c["p"][1] - dy / geo.canvas_h]    # the picture goes (dx, dy)
        self.pinned = index
        if not self._set_pers(new):
            self.editor.show_loupe_at_corner(index)

    def pick_corner(self, canvas, pos):
        """A click on a corner whose two guides are there: it goes to their crossing and the frame opens."""
        u, v = self._fraction(canvas, pos)
        index = geometry.corner_area(u, v)
        target = geometry.guide_target(self.pers, index)
        corner = self.pers["corners"][index]
        t = self._screen(canvas, *target)
        placed = corner is not None and corner.get("d") is None
        before = self.before if self.pinned == index else self._state_of(index)     # clicked again: the first state
        if not (placed and math.hypot(pos.x() - t.x(), pos.y() - t.y()) <= SNAP):     # on its circle: only reopen
            source = self._source_point(u, v)
            if source is None:                                  # no picture under the mouse
                return
            new = copy.deepcopy(self.pers)
            new["corners"][index] = {"p": source, "d": None}
            opened, self.pinned = self.pinned, None
            if not self._set_pers(new):                         # nothing changes, an open frame stays
                self.pinned = opened
                self.editor.message("That spot cannot be used for this corner.", warn=True)
                return
        self.before = before
        self.pinned = self.last_corner = index
        self.editor.show_loupe_at_corner(index)

    def click_in_frame(self, canvas, pos):
        """A click in the open frame: that spot of the picture goes onto the dashed lines."""
        if self.pinned is None or canvas.loupe is None or canvas.loupe[4] is None or not canvas.loupe[4].contains(pos):
            return False
        frame = canvas.loupe[4]
        corner = self.pers["corners"][self.pinned]
        target = corner.get("d") or geometry.guide_target(self.pers, self.pinned)
        geo = self.editor.geometry("nocrop")
        each = frame.width() / self.editor.frame_pixels                         # logical pixels per photo pixel
        gx, gy = target[0] * geo.out_w, target[1] * geo.out_h
        n = self.editor.frame_pixels
        cross_x = frame.left() + (gx - round(gx - n / 2)) * each
        cross_y = frame.top() + (gy - round(gy - n / 2)) * each
        self.nudge(round((cross_x - pos.x()) / each), round((cross_y - pos.y()) / each))
        return True

    # ---- mouse

    def press(self, canvas, pos):
        self.mouse = pos
        if self.click_in_frame(canvas, pos):
            return True
        for kind, key, along, across in (("h", "guides_h", pos.y(), pos.x()), ("v", "guides_v", pos.x(), pos.y())):
            if along < RULER <= across:                         # a new guide pulled out of a ruler
                values = self.pers[key]
                if None in values:
                    self.close_frame()
                    self.drag = ("guide", kind, values.index(None), None)
                return True
        hit = self.guide_at(canvas, pos)
        if hit:
            self.drag = ("guide",) + hit + (pos,)               # moves only once the mouse does
            return True
        u, v = self._fraction(canvas, pos)
        out = canvas.current_zoom() < canvas.fit_zoom() * 0.999
        if not (out or (-0.15 <= u <= 1.15 and -0.15 <= v <= 1.15)):
            return False
        index = geometry.corner_area(u, v)
        if geometry.guide_target(self.pers, index) is not None:
            self.pick_corner(canvas, pos)
            return True
        previous = copy.deepcopy(self.pers["corners"][index])
        self.close_frame()
        source = self._source_point(u, v)
        if source is None:
            return True
        self.drag = ("corner", index, pos, previous, source)
        self.editor.loupe_follow(pos)
        return True

    def move(self, canvas, pos):
        self.mouse = pos
        if self.drag is None:
            return
        u, v = self._fraction(canvas, pos)
        if self.drag[0] == "guide":
            _, kind, index, start = self.drag
            if start is not None:
                if math.hypot(pos.x() - start.x(), pos.y() - start.y()) < CLICK:
                    return
                self.drag = ("guide", kind, index, None)
                self.close_frame()
            value = v if kind == "h" else u
            self.set_guide(kind, index, min(1.0, max(0.0, value)))
        else:
            _, index, start, _, source = self.drag
            if math.hypot(pos.x() - start.x(), pos.y() - start.y()) >= CLICK:
                new = copy.deepcopy(self.pers)
                new["corners"][index] = {"p": source, "d": [u, v]}
                self._set_pers(new)
            self.editor.loupe_follow(pos)

    def release(self, canvas, pos):
        drag, self.drag = self.drag, None
        if drag is None:
            return
        if drag[0] == "guide":
            _, kind, index, start = drag
            if start is not None:           # a click on a guide, not a drag: a corner that lies right on it
                u, v = self._fraction(canvas, pos)
                target = geometry.guide_target(self.pers, geometry.corner_area(u, v))
                if target is not None:
                    t = self._screen(canvas, *target)
                    if math.hypot(pos.x() - t.x(), pos.y() - t.y()) <= 3 * SNAP:
                        self.pick_corner(canvas, pos)
            elif (kind == "h" and pos.y() < RULER) or (kind == "v" and pos.x() < RULER):
                self.set_guide(kind, index, None)
            return
        _, index, start, previous, source = drag
        u, v = self._fraction(canvas, pos)
        new = copy.deepcopy(self.pers)
        if math.hypot(pos.x() - start.x(), pos.y() - start.y()) >= CLICK:
            new["corners"][index] = {"p": source, "d": [u, v]}
        else:
            new["corners"][index] = previous
        if self._set_pers(new) and new["corners"][index] is not None:
            self.last_corner = index
        self.editor.loupe_follow(pos)

    def hover(self, canvas, pos):
        self.mouse = pos
        hit = self.guide_at(canvas, pos)
        frame = canvas.loupe[4] if self.pinned is not None and canvas.loupe else None
        if frame is not None and frame.contains(pos):
            canvas.setCursor(Qt.CursorShape.CrossCursor)
            return
        if pos.y() < RULER or (hit and hit[0] == "h"):
            canvas.setCursor(Qt.CursorShape.SplitVCursor)
        elif pos.x() < RULER or (hit and hit[0] == "v"):
            canvas.setCursor(Qt.CursorShape.SplitHCursor)
        else:
            canvas.setCursor(Qt.CursorShape.CrossCursor)
        if self.pinned is not None:
            return                          # the open frame stays where it is
        if pos.x() >= RULER and pos.y() >= RULER and not hit:
            self.editor.loupe_follow(pos)
        else:
            self.editor.loupe_hide()

    def leave(self, canvas):
        if self.pinned is None:
            self.editor.loupe_hide()

    def key(self, canvas, event):
        key = event.key()
        arrows = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0), Qt.Key.Key_Up: (0, -1), Qt.Key.Key_Down: (0, 1)}
        if key in arrows:
            mods = event.modifiers()
            step = (20 if mods & Qt.KeyboardModifier.ControlModifier else
                    10 if mods & Qt.KeyboardModifier.ShiftModifier else 1)
            self.nudge(arrows[key][0] * step, arrows[key][1] * step)
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.pinned is not None:
            self.close_frame()
        elif key == Qt.Key.Key_Escape and self.pinned is not None:
            self.undo_frame()
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.editor.finish_mode(True)
        elif key == Qt.Key.Key_Escape:
            self.editor.finish_mode(False)
        else:
            return False
        return True

    # ---- drawing

    def paint(self, p, canvas):
        rect = canvas.image_rect()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        for kind, values in (("h", self.pers["guides_h"]), ("v", self.pers["guides_v"])):
            for value in values:
                if value is None:
                    continue
                if kind == "h":
                    y = rect.y() + value * rect.height()
                    a, b = QPointF(RULER, y), QPointF(canvas.width(), y)
                else:
                    x = rect.x() + value * rect.width()
                    a, b = QPointF(x, RULER), QPointF(x, canvas.height())
                p.setPen(QPen(QColor(theme.OVERLAY_DARK), 3))
                p.drawLine(a, b)
                p.setPen(QPen(QColor(theme.OVERLAY_LIGHT), 1))
                p.drawLine(a, b)
        for i in range(4):
            target = geometry.guide_target(self.pers, i)
            if target is None:
                continue
            c = self._screen(canvas, *target)
            corner = self.pers["corners"][i]
            snapped = corner is not None and corner.get("d") is None
            for color, width in ((theme.OVERLAY_DARK, 4), (theme.OVERLAY_LIGHT, 2)):
                p.setPen(QPen(QColor(color), width))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(c, 7, 7)
            if snapped:
                p.setBrush(QColor(theme.OVERLAY_LIGHT))
                p.setPen(Qt.PenStyle.NoPen)
                p.drawEllipse(c, 2.5, 2.5)
        for corner in self.pers["corners"]:
            if corner is not None and corner.get("d") is not None:
                c = self._screen(canvas, *corner["d"])
                for color, width in ((theme.OVERLAY_DARK, 4), (theme.OVERLAY_LIGHT, 2)):
                    p.setPen(QPen(QColor(color), width))
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawRect(QRectF(c.x() - 5, c.y() - 5, 10, 10))
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        self._rulers(p, canvas)

    def _rulers(self, p, canvas):
        """Rulers in the length unit of the settings, measured on the picture at its resolution."""
        unit, ppi = self.editor.settings.length_unit, self.editor.ruler_ppi()
        per_unit_px = units.to_mm(1.0, unit, ppi) / 25.4 * ppi          # picture pixels in one unit
        screen = per_unit_px * canvas.current_zoom() / canvas.dpr()     # logical pixels in one unit
        if screen <= 0:
            return
        step = 1.0
        for candidate in (1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000):
            step = candidate
            if candidate * screen >= 64:
                break
        o = canvas.to_widget(0, 0)
        small = p.font()
        small.setPixelSize(11)
        p.setFont(small)
        for horizontal in (True, False):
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
