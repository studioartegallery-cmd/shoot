# 1.2
"""The app's own copy of the zoom, the magnified area, the AF point and the focus box, and what is sent to the camera
(spec 6.6, 6.7, 11.3; Phase 6). No Qt: can be tested from a terminal with a fake client.

What the camera does (findings 12.9, 12.13, 12.14) and what follows from it:
  - It has ONE position. At normal zoom it is the AF point, at 1:1 it is the top-left corner of the magnified area, and
    the magnified area starts exactly at the position written. Neither the position nor the zoom can be read back.
  - So the app keeps the truth itself: self.af (full-picture coordinates, see app/geometry.py), self.box, self.zoom and
    self.origin (the corner of the magnified area). A click in 1:1 only changes the app's AF point; the camera gets it
    when the camera is at Fit again (AF, SHOOT, or leaving 1:1).
  - The camera drops the magnification at every shot (12.13), and AF at 1:1 follows the visible area and can miss
    (12.14). So an AF or a shot in the AF state at 1:1 goes through Fit: zoom off, the AF point, the AF or the shot, then
    1:1 and the corner again (focus_prepare / focus_done / shot_done, called by ControlLogic). A shot in the MF state
    at 1:1 goes straight ahead; afterwards shot_done() puts 1:1 back.

How it is sent: ViewControl keeps a model of what the camera holds (zoom on or off, the register) and tick() sends the
commands that make the camera match what the app wants: at most one batch in flight, at least MIN_GAP apart (25 a
second at most; the camera takes about 30, findings 12.14), and a newer position replaces a waiting one. Going to 1:1:
the corner is written first, then eoszoom (no jumped frame). Leaving 1:1: eoszoom off, then the AF point again.
Everything is sent with wait=False and the replies are looked at on later ticks, so nothing here ever waits.

Restoring (spec 6.6, 11.3): after a reset, a reconnect, or live view switched on again, the model is forgotten
(camera_reconnected / live_view_changed) and the next tick sends the zoom and the position again. The AF point on
connect is the app's own: client.session["position"] is kept up to date here. The model is also corrected from the
frames: the frame size tells whether the camera is magnified (960 x 640 or 1360 x 904), e.g. after a shot with the
camera's own button (frame_seen).

Callbacks: on_change() the picture or the buttons must be redrawn; on_meter_reset(reason) the focus meter must start again
(a new box, a zoom change, Esc, a box moved or stretched, the magnified area moved with a box on the picture).

Rev 1.1: the connected camera's entry in app/cameras.py (self.camera) says what may be done. Without a known position
grid nothing is sent (the box and the focus meter still work, they are computed here); without a known magnification
there is no 1:1.

Zoom levels (rev 1.2): self.scale is None (Fit) or one of LEVELS, where 1.0 is the old 1:1. The camera has at most two
pictures, so the levels are made on screen: a part of the picture is enlarged. For a camera with a known magnified view,
from 1.0 up the camera is magnified too (self.zoom) and a part of that picture is enlarged. For any other camera every
level is made from the normal picture and nothing is sent: that replaces "there is no 1:1" above. What is on screen is
shown_rect(); self.corner is its top-left corner, self.origin stays the corner of the camera's magnified area. Zooming
out is never held back, also when the live picture has stopped.
"""

import logging
import time

from app import cameras
from app import geometry as g
from app.camera import CameraError, CameraTimeout

log = logging.getLogger("shoot.view")

MIN_GAP = 0.04              # seconds between two batches of view commands (at most 25 a second)
SETTLE = 0.6                # seconds after sending, during which the frame size is not trusted (zoom takes ~0.13 s)
BACKOFF = 1.0               # seconds to wait after a command failed
LEVELS = (0.25, 0.33, 0.5, 0.67, 0.8, 1.0, 1.15, 1.3, 1.5, 1.75, 2.0)    # the wheel's steps above Fit


class ViewControl:
    def __init__(self, client, clock=time.monotonic):
        self.client = client
        self.clock = clock
        self.camera = cameras.R5_MARK_II     # until a camera is connected
        g.use(self.camera)
        self.scale = None                    # the user's choice: None = Fit, else one of LEVELS
        self.corner = (0.0, 0.0)             # top-left corner of what is shown (full-picture coordinates)
        self._centre = (0.5, 0.5)            # what the wheel zooms around: the AF point, or where the picture was dragged to
        self.origin = g.origin_around(0.5, 0.5)     # corner of the magnified area (full-picture coordinates)
        self.af = (0.5, 0.5)                 # the AF point, full-picture coordinates (starts in the middle, every start)
        self.marker_shown = True             # the AFp button
        self.box = None                      # the focus box (g.Box) or None; with a box, self.af is its centre
        self.suspended = False               # at Fit for an AF or a shot that started at 1:1
        self.frame_kind = None               # 'fit' or 'zoom': what the frames really show
        self.on_change = None
        self.on_meter_reset = None
        self._cam_zoom = None                # what the camera holds: True, False, or None = unknown
        self._cam_reg = None                 # the camera's position (units), or None = unknown
        self._inflight = []                  # cids of view commands without a reply yet
        self._sent_at = -1e9
        self._block_until = 0.0
        self.sent_count = 0                  # batches sent (for the tests)
        self._remember()

    # ---- what the window needs

    @property
    def zoom(self):
        """Is the camera's magnified picture needed (1:1 and above, on a camera that has one)."""
        return self.camera.can_magnify and self.scale is not None and self.scale >= 1.0

    @property
    def size(self):
        """The width and height of what is shown, as a fraction of the picture."""
        return 1.0 if self.scale is None else g.WINDOW / self.scale

    def shown_rect(self, kind):
        """(u0, v0, size) of what is on screen when the frame is of this kind ('fit' or 'zoom'). A magnified frame holds
        only the camera's area, so while the zoom is changing the rectangle is kept inside it."""
        if kind != "zoom":
            return (self.corner[0], self.corner[1], self.size)
        size = min(self.size, g.WINDOW)
        u0, v0 = (g.clamp(c, o, o + g.WINDOW - size) for c, o in zip(self.corner, self.origin))
        return (u0, v0, size)

    @property
    def wanted_zoom(self):
        """Should the camera be magnified right now (the choice, unless an AF or a shot is going through Fit)."""
        return self.zoom and not self.suspended

    @property
    def wanted_kind(self):
        return "zoom" if self.wanted_zoom else "fit"

    def interactive(self):
        """Mouse input counts only when what is shown is what the app wants (not during a change of zoom)."""
        return self.frame_kind is not None and self.frame_kind == self.wanted_kind

    def state(self):
        return {"fit": self.scale is None, "one": self.scale == 1.0, "marker": self.marker_visible, "box": self.box is not None,
                "can_magnify": self.camera.can_magnify, "can_place": self.camera.can_place}

    @property
    def marker_visible(self):
        """The AF point marker is drawn only where the camera is told the point."""
        return self.marker_shown and self.camera.can_place

    # ---- changes made by the user

    def set_zoom(self, on):
        """The Fit (False) and 1:1 (True) buttons."""
        return self.set_scale(1.0 if on else None)

    def set_scale(self, scale):
        """Fit (None) or a level. Leaving Fit opens around the AF point (the box centre when there is a box)."""
        if scale == self.scale:
            return False
        magnified, origin = self.zoom, self.origin
        if self.scale is None:
            self._centre = self.af
        self.scale = scale
        self._place()
        if self.zoom != magnified:
            self._meter_reset("zoom")
        elif self.zoom and self.origin != origin and self.box is not None:
            self._meter_reset("pan")
        self._changed()
        self._reconcile()
        return True

    def wheel(self, step):
        """One notch of the mouse wheel: up is the next level, down the one before (Fit at the end). A step that switches
        the camera to its magnified picture waits until the last switch is on screen; zooming out never waits."""
        if not step:
            return False
        stops = (None,) + LEVELS
        scale = stops[g.clamp(stops.index(self.scale) + (1 if step > 0 else -1), 0, len(stops) - 1)]
        if self.camera.can_magnify and scale is not None and scale >= 1.0 and not self.zoom and not self.interactive():
            return False
        return self.set_scale(scale)

    def pan_to(self, u0, v0):
        """Move what is shown (not at Fit): (u0, v0) is its new top-left corner. It stays inside the picture."""
        if self.scale is None:
            return False
        size = self.size
        before, origin = self.corner, self.origin
        self._centre = (g.clamp(u0, 0.0, 1.0 - size) + size / 2.0, g.clamp(v0, 0.0, 1.0 - size) + size / 2.0)
        self._place()
        if self.corner == before and self.origin == origin:
            return False
        if self.zoom and self.origin != origin and self.box is not None:
            self._meter_reset("pan")
        self._changed()
        self._reconcile()
        return True

    def click(self, u, v):
        """A plain click on the picture. With the marker hidden it does nothing (a stray click must not move the focus
        point, not even to remove a box: that is Esc). Otherwise the box (if any) goes and the AF point moves."""
        if not self.marker_shown:
            return False
        if self.box is not None:
            self.box = None
            self._meter_reset("click")
        self.af = self._centre = g.clamp_af(u, v)
        self._remember()
        self._changed()
        self._reconcile()
        return True

    def set_box(self, box, reason="box"):
        """A new, moved or stretched box. Its centre is the AF point."""
        self.box = box
        self.af = self._centre = box.centre
        self._remember()
        self._meter_reset(reason)
        self._changed()
        self._reconcile()

    def clear_box(self):
        """Esc: the box goes, the AF point stays, the meter goes empty."""
        if self.box is None:
            return False
        self.box = None
        self._meter_reset("esc")
        self._changed()
        return True

    def set_marker_shown(self, shown):
        shown = bool(shown)
        if shown != self.marker_shown:
            self.marker_shown = shown
            self._changed()

    # ---- AF and shots (called by ControlLogic)

    def focus_prepare(self):
        """Before an AF, or a shot in the AF state: at 1:1 go to Fit first (zoom off + the AF point are sent at once, ahead
        of the AF command). Returns True when it did."""
        if not self.zoom or self.suspended:
            return False
        self.suspended = True
        self._changed()
        self._reconcile(force=True)
        return True

    def focus_done(self):
        """The AF (or a shot that failed) is over: back to 1:1 if that is what the user chose."""
        if self.suspended:
            self.suspended = False
            self._changed()
            self._reconcile()

    def shot_done(self):
        """A shot was taken: the camera dropped the magnification, and the position is unknown. Put 1:1 back."""
        self._cam_zoom = False
        self._cam_reg = None
        self.suspended = False
        self._changed()
        self._reconcile()

    # ---- the camera (re)connected, live view switched, reset

    def reset_started(self):
        self.suspended = False
        self._forget()

    def camera_reconnected(self):
        """After a (re)connect or a Reset: the camera starts at Fit with the AF point the connect command carried."""
        self._forget()
        self._block_until = 0.0
        self.use_camera(self.client.model)

    def use_camera(self, model):
        """Take the library entry of the connected camera."""
        camera = cameras.camera_for(model)
        if camera == self.camera:
            return
        log.info("view: camera library entry '%s' for %r", camera.name, model)
        self.camera = camera
        g.use(camera)
        self.suspended = False
        self.origin = g.origin_around(*self.af)
        self._place()
        self._remember()
        self._meter_reset("camera")
        self._changed()

    def camera_lost(self):
        self._forget()

    def live_view_changed(self, on):
        """Live view off clears the zoom in the worker; live view on writes its own AF point. Either way: forget."""
        self._forget()

    def _forget(self):
        self._cam_zoom = None
        self._cam_reg = None
        self._inflight.clear()

    # ---- from the window's timer

    def frame_seen(self, width, height):
        """Every live frame that is shown: the frame size tells whether the camera is magnified."""
        self.frame_kind = g.kind_of_frame(width, height)
        if self._inflight or self.suspended or self.clock() - self._sent_at < SETTLE:
            return
        zoomed = self.frame_kind == "zoom"
        if self._cam_zoom is not None and self._cam_zoom != zoomed:
            log.info("view: the camera is %s, the app thought %s: corrected",
                     "magnified" if zoomed else "at Fit", "magnified" if self._cam_zoom else "at Fit")
            self._cam_zoom = zoomed
            self._cam_reg = None
        elif self._cam_zoom is None:
            self._cam_zoom = zoomed

    def tick(self):
        self._collect()
        self._reconcile()

    # ---- inside

    def _changed(self):
        if self.on_change:
            self.on_change()

    def _meter_reset(self, why):
        if self.on_meter_reset:
            self.on_meter_reset(why)

    def _place(self):
        """Put what is shown around self._centre, inside the picture; from 1:1 up, the camera's area around it."""
        size = self.size
        corner = tuple(g.clamp(c - size / 2.0, 0.0, 1.0 - size) for c in self._centre)
        if self.zoom:
            self.origin = g.clamp_origin(*(c + (size - g.WINDOW) / 2.0 for c in corner))
            corner = tuple(g.clamp(c, o, o + g.WINDOW - size) for c, o in zip(corner, self.origin))
        self.corner = corner

    def _remember(self):
        """What a connect, a Reset or the worker's own reconnect writes: the app's AF point."""
        self.client.session["position"] = g.to_units(*self.af)

    def _ready(self):
        c = self.client
        return bool(c.connected and c.live_view_on and not c.resetting)

    def _collect(self):
        for cid in list(self._inflight):
            try:
                self.client.wait(cid, 0)
            except CameraTimeout:
                continue
            except CameraError as e:
                log.warning("view command failed: %s", e)
                self._forget()
                self._block_until = self.clock() + BACKOFF
                return
            self._inflight.remove(cid)

    def _reconcile(self, force=False):
        """Send what is needed to make the camera match what the app wants. Returns True if something was sent."""
        if not self._ready() or not self.camera.can_place:
            return False
        now = self.clock()
        if not force and (self._inflight or now - self._sent_at < MIN_GAP or now < self._block_until):
            return False
        want_zoom = self.wanted_zoom
        want_reg = g.to_units(*(self.origin if want_zoom else self.af))
        steps = []
        if self._cam_zoom != want_zoom:
            if want_zoom:
                if self._cam_reg != want_reg:
                    steps.append(("pos", want_reg, True))
                steps.append(("zoom", True))
            else:
                steps.append(("zoom", False))
                steps.append(("pos", want_reg, False))
        elif self._cam_reg != want_reg:
            steps.append(("pos", want_reg, want_zoom))
        if not steps:
            return False
        sent = []
        try:
            for step in steps:
                if step[0] == "zoom":
                    sent.append(self.client.set_magnification(step[1], wait=False))
                else:
                    sent.append(self.client.set_position(step[1][0], step[1][1], wait=False, window=step[2]))
        except CameraError as e:
            log.warning("view command not sent: %s", e)
            self._block_until = now + BACKOFF
            return False
        self._inflight.extend(sent)
        self._sent_at = now
        self._cam_zoom = want_zoom
        self._cam_reg = want_reg
        self.sent_count += 1
        return True
