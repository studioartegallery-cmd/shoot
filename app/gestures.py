# 1.2
"""Mouse gestures on the live image (spec 6.6, 6.7; Phase 6). No Qt: the widget (app/ui/live_view.py) turns its Qt
events into press / move / release / wheel calls, in widget pixels, and draws what this class says (preview_box).
That way every rule below can be tested from a terminal.

What a press means (decided when the button goes down, in this order):
    Ctrl held                           draw a box (the old box is replaced when the button is released)
    on a handle of the box              move the box ('move' handle), or stretch it from the centre ('width', 'height')
    anything else                       undecided until the mouse has moved more than CLICK_PIXELS:
                                          not moved  -> a click: moves the AF point (ViewControl.click)
                                          moved, zoomed -> the picture is dragged (the picture follows the mouse)
                                          moved, Fit -> nothing (a plain drag does nothing at Fit)
A press is only taken when what is shown is what the app wants (view.interactive()), so nothing happens while the
zoom is changing. The wheel steps through the zoom levels. Moving or stretching the box shows a preview and sends the AF point
when the button is released, not continuously (ViewControl.set_box).

The mapper (given by the widget, or by the tests) converts between widget pixels and full-picture coordinates:
    shown_kind()                   'fit' or 'zoom': what the frames on screen are
    to_full(x, y, clamp=False)     (u, v), or None when the point is outside the picture (clamp=True: nearest point inside)
    to_widget(u, v)                (x, y) in widget pixels; may be outside the picture
    pan_delta(dx, dy)              the change of the corner of the magnified area when the mouse moves (dx, dy) pixels
"""

import math

from app import geometry as g

CLICK_PIXELS = 4        # a press that moves less than this is a click
HANDLE_PIXELS = 9       # how close to a handle counts as on it
WHEEL_NOTCH = 120       # Qt's wheel units per notch; touchpads send many small parts of it


class Gestures:
    def __init__(self, view, mapper):
        self.view = view
        self.mapper = mapper
        self.mode = None                # None, 'draw', 'move', 'width', 'height', 'undecided', 'pan', 'ignored'
        self.preview_box = None         # the box to draw while one is being drawn, moved or stretched
        self._start = (0, 0)
        self._start_full = None
        self._origin0 = None
        self._grab = (0.0, 0.0)         # box centre minus the pointer, in full coordinates, for the move handle
        self._wheel = 0                 # wheel movement not yet used up (a notch is WHEEL_NOTCH)

    # ---- events

    def press(self, x, y, ctrl=False):
        self.mode, self.preview_box = None, None
        if not self.view.interactive() or self.mapper.shown_kind() is None:
            return
        self._start = (x, y)
        if ctrl:
            full = self.mapper.to_full(x, y, clamp=True)
            if full is None:
                return
            self._start_full = full
            self.mode = "draw"
            return
        handle = self._handle_at(x, y)
        if handle is not None:
            self.mode = handle
            self.preview_box = self.view.box
            pointer = self.mapper.to_full(x, y, clamp=True)
            if handle == "move" and pointer is not None:
                self._grab = (self.view.box.cx - pointer[0], self.view.box.cy - pointer[1])
            return
        self.mode = "undecided"

    def move(self, x, y):
        mode = self.mode
        if mode is None or mode == "ignored":
            return
        if mode == "undecided":
            if math.hypot(x - self._start[0], y - self._start[1]) <= CLICK_PIXELS:
                return
            if self.view.scale is not None:
                self.mode = "pan"
                self._origin0 = self.view.corner
            else:
                self.mode = "ignored"           # a plain drag does nothing at Fit
                return
            mode = "pan"
        if mode == "pan":
            du, dv = self.mapper.pan_delta(x - self._start[0], y - self._start[1])
            self.view.pan_to(self._origin0[0] + du, self._origin0[1] + dv)
            return
        pointer = self.mapper.to_full(x, y, clamp=True)
        if pointer is None:
            return
        if mode == "draw":
            self.preview_box = g.Box.from_corners(self._start_full[0], self._start_full[1], pointer[0], pointer[1])
        elif mode == "move":
            self.preview_box = self.view.box.moved_to(pointer[0] + self._grab[0], pointer[1] + self._grab[1])
        elif mode == "width":
            self.preview_box = self.view.box.with_half_width(abs(pointer[0] - self.view.box.cx))
        elif mode == "height":
            self.preview_box = self.view.box.with_half_height(abs(pointer[1] - self.view.box.cy))

    def release(self, x, y):
        if self.mode in ("draw", "move", "width", "height"):
            self.move(x, y)                         # the release position counts, also if no move event came before it
        mode, self.mode = self.mode, None
        preview, self.preview_box = self.preview_box, None
        if mode == "undecided":                     # not moved: a click
            full = self.mapper.to_full(x, y)
            if full is not None:
                self.view.click(full[0], full[1])
        elif mode == "draw":
            if preview is not None and math.hypot(x - self._start[0], y - self._start[1]) > CLICK_PIXELS:
                self.view.set_box(preview, "new box")
        elif mode in ("move", "width", "height"):
            if preview is not None and not preview.same_as(self.view.box):
                self.view.set_box(preview, "box moved" if mode == "move" else "box stretched")
        # 'pan' and 'ignored': nothing more to do (the last position was sent while moving)

    def cancel(self):
        self.mode, self.preview_box = None, None

    def wheel(self, delta):
        """delta > 0: wheel forward (up). Returns True if the zoom changed."""
        if self.mode is not None or self.view.frame_kind is None:
            return False
        if delta * self._wheel < 0:
            self._wheel = 0                     # turned the other way: start again
        self._wheel += delta
        changed = False
        while abs(self._wheel) >= WHEEL_NOTCH:
            step = 1 if self._wheel > 0 else -1
            self._wheel -= step * WHEEL_NOTCH
            changed = self.view.wheel(step) or changed
        return changed

    # ---- inside

    def _handle_at(self, x, y):
        """The handle of the box under the pixel (x, y), or None. Only handles that are on the picture count."""
        box = self.view.box
        if box is None:
            return None
        best, best_d = None, HANDLE_PIXELS + 1
        for name, (u, v) in box.handles().items():
            wx, wy = self.mapper.to_widget(u, v)
            if self.mapper.to_full(wx, wy) is None:        # the handle is off the picture (1:1): not usable
                continue
            d = math.hypot(x - wx, y - wy)
            if d <= HANDLE_PIXELS and d < best_d:
                best, best_d = name, d
        return best
