# 1.2
"""Shoot Phase 6, Step 4: checks of the zoom, the AF point and the focus box without a camera (fake client, fake clock).

  A. geometry: conversions at Fit and at 1:1, the edge limits, never 0,0, the box (minimum size, inside the picture,
     stretching from the centre), the part of the box the meter measures
  B. gestures (a fake mapper, no Qt): click versus drag, Ctrl + drag, the handles (moving, stretching from the centre),
     click and Esc with a box, the hidden marker, the wheel, drags at 1:1, nothing while the zoom changes
  C. ViewControl with the fake camera: order of the commands, one in flight and the newest wins, the rate, the AF point
     written again after leaving 1:1, restored after a simulated Reset / live view off / a zoom dropped by the camera, a
     failing camera does not flood it
  D. through ControlLogic: AF and SHOOT at 1:1 go through Fit and come back, a shot in the MF state goes straight ahead
  E. the widget (offscreen Qt): conversions, mouse events, what is drawn, the meter bar

    QT_QPA_PLATFORM=offscreen .venv/bin/python -I tests/16_01_view_fake.py
"""

import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from fake_client import FakeClient, full_read, standard_settings             # noqa: E402

from app import geometry as g                                                 # noqa: E402
from app.camstate import CameraState, StateSync                               # noqa: E402
from app.capture import ShotSaver                                             # noqa: E402
from app.control import ControlLogic                                          # noqa: E402
from app.gestures import CLICK_PIXELS, Gestures                               # noqa: E402
from app.settings import Settings                                             # noqa: E402
from app.viewctl import MIN_GAP, SETTLE, ViewControl                          # noqa: E402

RESULTS = []
TMP = Path(tempfile.mkdtemp(prefix="shoot_16_01_"))


def check(name, ok, detail=""):
    ok = bool(ok)
    RESULTS.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"   [{detail}]" if detail and not ok else ""), flush=True)


def close(a, b, tol=1e-6):
    return abs(a - b) <= tol


def near(p, q, tol=1e-6):
    return close(p[0], q[0], tol) and close(p[1], q[1], tol)


# ============================================================ A. geometry

def check_geometry():
    print("\n== A. geometry")
    check("camera units: the middle is 4096,2732", g.to_units(0.5, 0.5) == (4096, 2732), str(g.to_units(0.5, 0.5)))
    check("Fit: pixel (480, 320) of 960 x 640 is the middle of the picture",
          near(g.frame_to_full(480 / 960, 320 / 640, None, False, (0, 0)), (0.5, 0.5)))
    origin = (0.25, 0.4)
    full = g.frame_to_full(0.5, 0.5, None, True, origin)
    check("1:1: the middle of the magnified frame is the corner plus half the area",
          near(full, (0.25 + g.WINDOW / 2, 0.4 + g.WINDOW / 2)), str(full))
    back = g.full_to_frame(full[0], full[1], True, origin)
    check("1:1: full -> frame -> full gives the same point", near(back, (0.5, 0.5)), str(back))
    check("1:1: the corner of the area is the top-left of the frame", near(g.full_to_frame(0.25, 0.4, True, origin), (0, 0)))
    check("the frame size tells the zoom: 960 x 640 Fit, 1360 x 904 1:1",
          g.kind_of_frame(960, 640) == "fit" and g.kind_of_frame(1360, 904) == "zoom")

    for corner in ((0, 0), (1, 1), (0, 1), (1, 0), (-5, -5), (9, 9)):
        u, v = g.clamp_af(*corner)
        x, y = g.to_units(u, v)
        check(f"AF point near the corner {corner}: inside the margins, never 0,0",
              g.AF_MARGIN[0] <= u <= 1 - g.AF_MARGIN[0] and g.AF_MARGIN[1] <= v <= 1 - g.AF_MARGIN[1] and (x, y) != (0, 0))
    o = g.clamp_origin(0, 0)
    check("the corner of the area is never exactly 0,0 (at least 16 units)",
          g.to_units(*o)[0] >= 16 and g.to_units(*o)[1] >= 16, str(g.to_units(*o)))
    o = g.clamp_origin(2, 2)
    check("the corner is kept so that the whole area is inside the picture",
          close(o[0], 1 - g.WINDOW) and close(o[1], 1 - g.WINDOW))
    check("the area opens centred on the AF point", near(g.origin_around(0.5, 0.5), (0.5 - g.WINDOW / 2, 0.5 - g.WINDOW / 2)))
    check("... and near the edge it is moved inside the picture", g.origin_around(0.98, 0.98)[0] <= 1 - g.WINDOW + 1e-9)

    b = g.Box.from_corners(0.6, 0.7, 0.4, 0.5)
    check("a box drawn from the opposite corner is the same box", near(b.centre, (0.5, 0.6)) and close(b.w, 0.2) and close(b.h, 0.2))
    check("the smallest box is MIN_BOX", close(g.Box(0.5, 0.5, 0, 0).w, g.MIN_BOX[0]) and close(g.Box(0.5, 0.5, 0, 0).h, g.MIN_BOX[1]))
    big = g.Box(0.1, 0.1, 0.9, 0.9)
    u0, v0, u1, v1 = big.rect()
    check("a box that is too big is kept inside the picture", u0 >= -1e-9 and v0 >= -1e-9 and u1 <= 1 + 1e-9 and v1 <= 1 + 1e-9, str(big))
    st = g.Box(0.4, 0.5, 0.2, 0.2).with_half_width(0.15)
    check("stretching works from the centre: the centre stays, both sides move",
          near(st.centre, (0.4, 0.5)) and close(st.w, 0.3) and close(st.h, 0.2))
    st = g.Box(0.4, 0.5, 0.2, 0.2).with_half_height(0.05)
    check("... for the height too", near(st.centre, (0.4, 0.5)) and close(st.h, 0.1) and close(st.w, 0.2))
    check("stretching below the minimum stops at the minimum", close(g.Box(0.4, 0.5, 0.2, 0.2).with_half_width(0.001).w, g.MIN_BOX[0]))
    mv = g.Box(0.5, 0.5, 0.2, 0.2).moved_to(5, 5)
    check("moving the box far outside keeps the centre in the AF margins", near(mv.centre, g.clamp_af(5, 5)) and mv.rect()[2] <= 1 + 1e-9)
    hs = g.Box(0.5, 0.5, 0.2, 0.2).handles()
    check("handles: move top-left, width right-middle, height bottom-middle",
          near(hs["move"], (0.4, 0.4)) and near(hs["width"], (0.6, 0.5)) and near(hs["height"], (0.5, 0.6)))

    box = g.Box(0.5, 0.5, 0.2, 0.2)
    part = g.visible_pixels(box, False, (0, 0), (960, 640))
    check("meter: at Fit the whole box is measured", part == (384, 256, 576, 384), str(part))
    part = g.visible_pixels(box, True, g.origin_around(0.5, 0.5), (1360, 904))
    check("meter: at 1:1 a box bigger than the area is measured as the whole frame", part == (0, 0, 1360, 904), str(part))
    small = g.Box(0.5, 0.5, 0.05, 0.05)
    part = g.visible_pixels(small, True, g.origin_around(0.5, 0.5), (1360, 904))
    check("meter: a small box at 1:1 gets bigger in pixels, centred", part is not None and abs((part[0] + part[2]) / 2 - 680) < 2
          and (part[2] - part[0]) > 300, str(part))
    check("meter: a box outside the magnified area gives nothing", g.visible_pixels(g.Box(0.9, 0.9, 0.05, 0.05), True, (0.1, 0.1), (1360, 904)) is None)


# ============================================================ B. gestures

class Mapper:
    """Widget = frame, one pixel per frame pixel; the shown kind is set by the test."""

    def __init__(self, view):
        self.view = view
        self.kind = "fit"
        self.w, self.h = 960.0, 640.0

    def shown_kind(self):
        return self.kind

    def to_full(self, x, y, clamp=False):
        fx, fy = x / self.w, y / self.h
        if not clamp and not (0 <= fx <= 1 and 0 <= fy <= 1):
            return None
        u0, v0, size = self.view.shown_rect(self.kind)
        return (u0 + g.clamp(fx, 0, 1) * size, v0 + g.clamp(fy, 0, 1) * size)

    def to_widget(self, u, v):
        u0, v0, size = self.view.shown_rect(self.kind)
        return ((u - u0) / size * self.w, (v - v0) / size * self.h)

    def pan_delta(self, dx, dy):
        size = self.view.shown_rect(self.kind)[2]
        return (-dx / self.w * size, -dy / self.h * size)


class Rig:
    """ViewControl + fake client + gestures. step() moves the fake clock, shows a frame of the kind the fake camera is in,
    and ticks the view, so a change of zoom is seen on the 'screen' as it would be."""

    def __init__(self):
        self.t = [100.0]
        actual, choices = standard_settings()
        self.client = FakeClient(actual, choices, lambda: self.t[0])
        self.view = ViewControl(self.client, clock=lambda: self.t[0])
        self.resets = []
        self.changes = 0
        self.view.on_meter_reset = self.resets.append
        self.view.on_change = lambda: setattr(self, "changes", self.changes + 1)
        self.mapper = Mapper(self.view)
        self.gestures = Gestures(self.view, self.mapper)
        self.step(0.5)

    def step(self, seconds=0.05, dt=0.01):
        end = self.t[0] + seconds
        while self.t[0] < end - 1e-9:
            self.t[0] += dt
            size = g.ZOOM_SIZE if self.client.cam_zoom else g.FIT_SIZE
            self.view.frame_seen(*size)
            self.mapper.kind = self.view.frame_kind
            self.view.tick()

    def commands(self, since=0):
        return [(c, a) for _, c, a in self.client.log[since:] if c in ("set_position", "set_magnification")]

    def drag(self, p, q, ctrl=False, steps=6):
        self.gestures.press(p[0], p[1], ctrl)
        for i in range(1, steps + 1):
            self.gestures.move(p[0] + (q[0] - p[0]) * i / steps, p[1] + (q[1] - p[1]) * i / steps)
        self.gestures.release(q[0], q[1])


def px(view_u, view_v, kind="fit", origin=(0, 0)):
    fx, fy = g.full_to_frame(view_u, view_v, kind == "zoom", origin)
    return (fx * 960 if kind == "fit" else fx * 960, fy * 640)


def check_gestures():
    print("\n== B. gestures")
    r = Rig()
    v = r.view
    check("start: the AF point is in the middle, the marker is shown, no box, Fit",
          near(v.af, (0.5, 0.5)) and v.marker_shown and v.box is None and not v.zoom and v.interactive())
    r.gestures.press(240, 160)
    r.gestures.release(240, 160)
    check("a click moves the AF point to the click", near(v.af, (0.25, 0.25)), str(v.af))
    r.gestures.press(100, 100)
    r.gestures.move(100 + CLICK_PIXELS, 100)
    r.gestures.release(100 + CLICK_PIXELS, 100)
    check(f"a press that moves {CLICK_PIXELS} px or less is still a click", near(v.af, (104 / 960, 100 / 640)), str(v.af))
    before = v.af
    r.drag((300, 300), (400, 380))
    check("a plain drag at Fit does nothing", v.af == before and v.box is None and not v.zoom)
    r.gestures.press(2000, 2000)
    r.gestures.release(2000, 2000)
    check("a click outside the picture does nothing", v.af == before)
    v.set_marker_shown(False)
    r.gestures.press(600, 400)
    r.gestures.release(600, 400)
    check("with the marker hidden a click does nothing", v.af == before and v.box is None)
    r.drag((200, 200), (400, 360), ctrl=True)
    check("Ctrl + drag draws a box even with the marker hidden, and the AF point goes to its centre",
          v.box is not None and near(v.box.centre, (300 / 960, 280 / 640)) and near(v.af, v.box.centre), str(v.box))
    check("... and the meter is reset", "new box" in r.resets, str(r.resets))
    v.set_marker_shown(True)
    check("the AF point of the camera follows the box centre (session position, used on connect and after a Reset)",
          r.client.session["position"] == g.to_units(*v.box.centre), str(r.client.session["position"]))

    # one box only
    first = v.box
    r.drag((500, 300), (700, 420), ctrl=True)
    check("a new Ctrl + drag replaces the box (there is only one)", v.box is not None and not v.box.same_as(first)
          and near(v.box.centre, (600 / 960, 360 / 640)))
    n = len(r.resets)
    r.gestures.press(480, 320, True)
    r.gestures.release(480, 320)
    check("Ctrl + click without a drag makes no box and changes nothing", v.box is not None and len(r.resets) == n)

    # a click with a box
    r.gestures.press(120, 500)
    r.gestures.release(120, 500)
    check("a click with a box on the picture removes the box and moves the AF point to the click",
          v.box is None and near(v.af, (120 / 960, 500 / 640)), str(v.af))
    check("... and the meter is reset", "click" in r.resets)

    # Esc
    r.drag((300, 300), (500, 420), ctrl=True)
    af = v.af
    n = len(r.resets)
    check("Esc removes the box", v.clear_box() and v.box is None)
    check("... the AF point stays where it was (the old box centre)", v.af == af)
    check("... and the meter goes empty (reset)", len(r.resets) == n + 1 and r.resets[-1] == "esc")
    check("Esc with no box does nothing", v.clear_box() is False)

    # handles
    r.drag((300, 300), (500, 420), ctrl=True)
    box = v.box
    cu, cv = box.centre
    af_before = v.af
    hx, hy = r.mapper.to_widget(*box.handles()["move"])
    r.gestures.press(hx + 2, hy + 1)
    check("a press on the move handle starts a move", r.gestures.mode == "move")
    r.gestures.move(hx + 52, hy + 31)
    check("while moving, a preview is shown and the AF point is not touched yet",
          r.gestures.preview_box is not None and v.af == af_before and v.box is box)
    r.gestures.release(hx + 102, hy + 61)
    check("the box moves by the mouse movement when the button is released",
          near(v.box.centre, (cu + 100 / 960, cv + 60 / 640), 1e-6) and close(v.box.w, box.w), str(v.box))
    check("... and the AF point follows the box centre", v.af == v.box.centre)
    check("... and the meter is reset (the picture inside the box changed)", r.resets[-1] == "box moved")

    box = v.box
    hx, hy = r.mapper.to_widget(*box.handles()["width"])
    r.gestures.press(hx, hy)
    check("a press on the width handle starts a stretch", r.gestures.mode == "width")
    r.gestures.move(hx + 40, hy)
    r.gestures.release(hx + 40, hy + 30)
    check("stretching the width works from the centre (both sides move), the height and the centre stay",
          near(v.box.centre, box.centre) and close(v.box.w, box.w + 2 * 40 / 960, 1e-6) and close(v.box.h, box.h), f"{box} -> {v.box}")
    check("... and the AF point stays where it was", v.af == box.centre)
    box = v.box
    hx, hy = r.mapper.to_widget(*box.handles()["height"])
    r.gestures.press(hx, hy)
    r.gestures.move(hx, hy - 20)
    r.gestures.release(hx, hy - 20)
    check("stretching the height works from the centre, too", near(v.box.centre, box.centre)
          and close(v.box.h, box.h - 2 * 20 / 640, 1e-6) and close(v.box.w, box.w), f"{box} -> {v.box}")
    box = v.box
    hx, hy = r.mapper.to_widget(*box.handles()["width"])
    r.drag((hx, hy), (r.mapper.to_widget(*box.centre)[0], hy))
    check("a stretch cannot go below the minimum size", close(v.box.w, g.MIN_BOX[0]), str(v.box))
    box = v.box
    hx, hy = r.mapper.to_widget(*box.handles()["width"])
    r.drag((hx, hy), (5000, hy))
    u0, v0, u1, v1 = v.box.rect()
    check("... or beyond the picture", u0 >= -1e-9 and u1 <= 1 + 1e-9, str(v.box))
    box = v.box
    hx, hy = r.mapper.to_widget(*box.handles()["move"])
    r.drag((hx, hy), (-300, -300))
    u0, v0, u1, v1 = v.box.rect()
    check("moving the box outside the picture keeps the whole box inside", u0 >= -1e-9 and v0 >= -1e-9 and u1 <= 1 + 1e-9, str(v.box))
    # a press near, but not on, a handle is a click
    box = v.box
    hx, hy = r.mapper.to_widget(*box.handles()["width"])
    r.gestures.press(hx + 30, hy)
    r.gestures.release(hx + 30, hy)
    check("a press well away from the handles is a click: the box goes", v.box is None)

    # the wheel and the zoom at 1:1
    v.click(0.3, 0.6)
    n = len(r.client.log)
    seen = []
    for _ in range(5):
        r.gestures.wheel(120)
        seen.append(v.scale)
        r.step(0.1)
    check("the wheel steps from Fit towards 1:1", seen == [0.25, 0.33, 0.5, 0.67, 0.8], str(seen))
    check("... without switching the camera", not v.zoom and not any(c == "set_magnification" for c, _ in r.commands(n)))
    check("... around the AF point", near(v.corner, (g.clamp(0.3 - v.size / 2, 0, 1), 0.6 - v.size / 2)), str(v.corner))
    check("half a notch does nothing, the second half makes the step", not r.gestures.wheel(60) and r.gestures.wheel(60) and v.scale == 1.0)
    check("... opened around the AF point", near(v.origin, g.origin_around(0.3, 0.6)), str(v.origin))
    check("... and the meter is reset (a zoom change)", r.resets[-1] == "zoom")
    r.step(1.0)
    check("the camera is magnified after the commands were sent", r.client.cam_zoom and r.mapper.kind == "zoom")
    o0 = v.origin
    r.drag((500, 400), (440, 340))
    check("a plain drag at 1:1 moves the magnified area (the picture follows the mouse)",
          near(v.origin, (o0[0] + 60 / 960 * g.WINDOW, o0[1] + 60 / 640 * g.WINDOW), 1e-6), str(v.origin))
    r.step(0.5)
    check("... and the camera has the new corner", r.client.cam_reg == g.to_units(*v.origin), str(r.client.cam_reg))
    af = v.af
    r.drag((100, 100), (-9000, -9000))
    check("the area is kept inside the picture", v.origin[0] <= 1 - g.WINDOW + 1e-9 and v.origin[0] >= 0 and v.origin[1] >= 0)
    r.step(0.5)
    r.gestures.press(480, 320)
    r.gestures.release(480, 320)
    check("a plain click at 1:1 moves the AF point (full-picture coordinates)",
          near(v.af, g.frame_to_full(0.5, 0.5, None, True, v.origin)) and v.af != af, str(v.af))
    r.step(1.0)
    up = []
    for _ in range(6):
        r.gestures.wheel(120)
        up.append(v.scale)
    check("above 1:1 the steps go to 200% and stop there", up == [1.15, 1.3, 1.5, 1.75, 2.0, 2.0], str(up))
    check("at 200% half the camera's area is shown, inside it",
          abs(v.size - g.WINDOW / 2) < 1e-9 and all(o <= c <= o + g.WINDOW - v.size + 1e-9 for c, o in zip(v.corner, v.origin)))
    v.pan_to(2, 2)
    check("dragged to the end at 200%, the corner of the picture is reached", near(v.corner, (1 - v.size, 1 - v.size)), str(v.corner))
    r.step(0.5)
    for _ in range(11):
        r.gestures.wheel(-120)
        r.step(0.7)
    check("the wheel back goes all the way to Fit", v.scale is None and not v.zoom and v.corner == (0.0, 0.0))
    r.step(0.5)
    check("a wheel step the other way does nothing", r.gestures.wheel(-120) is False and not v.zoom)
    r.step(0.2)

    # nothing while the zoom is changing
    v.set_zoom(True)
    v.frame_seen(*g.FIT_SIZE)                               # the commands are on their way, the frames are still at Fit
    r.mapper.kind = "fit"
    before = v.af
    r.gestures.press(300, 300)
    r.gestures.release(300, 300)
    check("a click while the zoom is changing (the shown frame is not what the view wants) does nothing",
          v.af == before and not v.interactive())
    r.step(1.0)
    check("... and works again when the frames match", v.interactive())


# ============================================================ C. ViewControl with the fake camera

def check_viewctl():
    print("\n== C. ViewControl and the commands")
    r = Rig()
    v, c = r.view, r.client
    n = len(c.log)
    v.set_zoom(True)
    r.step(0.5)
    cmds = r.commands(n)
    check("going to 1:1: the corner is written first (as a corner), then the zoom",
          [x[0] for x in cmds] == ["set_position", "set_magnification"] and cmds[0][1]["window"] is True and cmds[1][1]["on"] is True,
          str(cmds))
    check("... the camera is magnified with the corner centred on the AF point",
          c.cam_zoom and c.cam_reg == g.to_units(*g.origin_around(0.5, 0.5)), str((c.cam_zoom, c.cam_reg)))
    check("... and the remembered AF point (connect, Reset) is still the AF point, not the corner",
          c.session["position"] == (4096, 2732), str(c.session["position"]))

    n = len(c.log)
    v.click(0.2, 0.3)
    r.step(0.5)
    check("a click at 1:1 changes only the app's AF point: nothing is sent to the camera", r.commands(n) == [], str(r.commands(n)))
    check("... but the remembered AF point follows", c.session["position"] == g.to_units(0.2, 0.3))
    n = len(c.log)
    v.set_zoom(False)
    r.step(0.5)
    cmds = r.commands(n)
    check("leaving 1:1: the zoom goes off, then the AF point is written (not as a corner)",
          [x[0] for x in cmds] == ["set_magnification", "set_position"] and cmds[0][1]["on"] is False
          and cmds[1][1]["window"] is False and (cmds[1][1]["x"], cmds[1][1]["y"]) == g.to_units(0.2, 0.3), str(cmds))
    check("... the camera is at Fit with the app's AF point", not c.cam_zoom and c.cam_reg == g.to_units(0.2, 0.3))

    # newest wins, one in flight
    v.set_zoom(True)
    r.step(0.5)
    c.hold = True
    n = len(c.log)
    for i in range(5):
        v.pan_to(0.1 + 0.05 * i, 0.2)
        r.step(0.05)
    sent = r.commands(n)
    check("one command at a time: while the first has no reply no further one is sent", len(sent) == 1, str(sent))
    c.release()
    r.step(0.2)
    sent = r.commands(n)
    check("... then the newest position goes out and the ones in between never do",
          len(sent) == 2 and sent[-1][1]["x"] == g.to_units(*v.origin)[0], str(sent))
    check("the camera ends at the newest corner", c.cam_reg == g.to_units(*v.origin))

    # the rate
    n = len(c.log)
    t0 = r.t[0]
    k = 0
    while r.t[0] - t0 < 2.0:
        k += 1
        v.pan_to(0.1 + (k % 40) * 0.01, 0.2 + (k % 30) * 0.01)
        r.step(0.005, 0.005)
    r.step(0.3)
    sent = len(r.commands(n))
    check("dragging for 2 s sends at most 25 positions a second", sent <= 2 * 25 + 3, str(sent))
    check("... but does send them (at least 10 a second)", sent >= 20, str(sent))
    check("... and the last position is the final one", c.cam_reg == g.to_units(*v.origin), str((c.cam_reg, v.origin)))

    # never 0,0
    v.set_zoom(False)
    r.step(0.5)
    v.click(0, 0)
    r.step(0.5)
    check("a click in the very corner writes an AF point that is not 0,0", c.cam_reg != (0, 0) and c.cam_reg[0] > 0 and c.cam_reg[1] > 0,
          str(c.cam_reg))
    v.set_zoom(True)
    r.step(0.5)
    v.pan_to(-1, -1)
    r.step(0.5)
    check("the magnified area dragged to the corner is not written as 0,0", c.cam_reg != (0, 0) and min(c.cam_reg) >= 16, str(c.cam_reg))

    # a box
    v.set_zoom(False)
    r.step(0.5)
    n = len(c.log)
    v.set_box(g.Box(0.7, 0.3, 0.1, 0.1), "new box")
    r.step(0.3)
    check("a new box writes its centre as the AF point at Fit", c.cam_reg == g.to_units(0.7, 0.3) and not c.cam_zoom, str(c.cam_reg))
    v.set_zoom(True)
    check("with a box 1:1 opens around the box centre", near(v.origin, g.origin_around(0.7, 0.3)), str(v.origin))
    r.step(0.5)

    # restoring
    v.set_zoom(True)
    v.click(0.4, 0.45)
    v.set_marker_shown(True)
    r.step(0.5)
    v.pan_to(0.55, 0.35)
    r.step(0.3)
    origin_units = g.to_units(*v.origin)
    af_units = g.to_units(*v.af)
    c.begin_reset()
    v.reset_started()
    c.reset_ticks_needed = 2
    while c.resetting:
        c.reset_tick()
    check("after a Reset the camera is at Fit with the app's AF point, not the middle (the connect carries it)",
          not c.cam_zoom and c.cam_reg == af_units, str((c.cam_zoom, c.cam_reg, af_units)))
    v.camera_reconnected()
    r.step(1.0)
    check("... and the zoom and the corner of the area are sent again", c.cam_zoom and c.cam_reg == origin_units,
          str((c.cam_zoom, c.cam_reg, origin_units)))
    check("... and the AF point is still the app's", c.session["position"] == af_units)

    c.cam_zoom = False                                          # the camera drops the magnification by itself
    r.step(1.5)
    check("a zoom dropped by the camera is noticed from the frame size and put back", c.cam_zoom and c.cam_reg == origin_units)
    c.live_view_on = False
    v.live_view_changed(False)
    r.step(0.5)
    n = len(c.log)
    c.live_view_on = True
    c.cam_zoom, c.cam_reg = False, af_units                    # the worker starts live view at Fit with its AF point
    v.live_view_changed(True)
    r.step(1.0)
    check("live view off and on again: the zoom and the area come back", c.cam_zoom and c.cam_reg == origin_units)
    c.live_view_on = False
    n = len(c.log)
    v.pan_to(0.3, 0.3)
    r.step(0.5)
    check("nothing is sent while live view is off", r.commands(n) == [])
    c.live_view_on = True

    # a failing camera
    v.set_zoom(False)
    r.step(1.0)
    c.position_fails = True
    n = len(c.log)
    v.click(0.6, 0.6)
    r.step(4.0)
    sent = len(r.commands(n))
    check("a camera that refuses the commands is not flooded (a pause after each failure)", 1 <= sent <= 6, str(sent))
    c.position_fails = False
    r.step(2.0)
    check("... and when it works again the position arrives", c.cam_reg == g.to_units(0.6, 0.6))


# ============================================================ D. through ControlLogic

class ControlRig:
    def __init__(self, name):
        self.t = [100.0]
        actual, choices = standard_settings()
        self.client = FakeClient(actual, choices, lambda: self.t[0])
        self.cam = CameraState()
        self.sync = StateSync(self.client, self.cam, clock=lambda: self.t[0])
        base = TMP / name
        self.client.session["download_folder"] = str(base / "photos")
        self.view = ViewControl(self.client, clock=lambda: self.t[0])
        self.saver = ShotSaver(Settings(destination=base / "photos", editor="none"), handoff=None, rescue_folder=base / "rescue")
        self.control = ControlLogic(self.client, self.cam, self.sync, clock=lambda: self.t[0], saver=self.saver, view=self.view)
        self.messages = []
        self.control.on_message = lambda text, kind: self.messages.append((text, kind))
        self.sync.on_connected(full_read(actual, choices))
        self.step(0.5)

    def step(self, seconds, dt=0.01):
        end = self.t[0] + seconds
        while self.t[0] < end - 1e-9:
            self.t[0] += dt
            self.view.frame_seen(*(g.ZOOM_SIZE if self.client.cam_zoom else g.FIT_SIZE))
            self.sync.tick()
            self.control.tick()
            self.view.tick()


def check_control():
    print("\n== D. AF and shots through ControlLogic")
    r = ControlRig("d_af")
    v, c = r.view, r.client
    v.click(0.3, 0.6)
    v.set_zoom(True)
    r.step(1.0)
    origin_units = g.to_units(*v.origin)
    af_units = g.to_units(0.3, 0.6)
    check("at 1:1: magnified, the corner centred on the AF point", c.cam_zoom and c.cam_reg == origin_units)
    r.control.af()
    r.step(0.05)
    check("the AF button at 1:1 goes through Fit: when the AF ran the camera was at Fit with the AF point",
          c.af_log == [(False, af_units)], str(c.af_log))
    r.step(1.0)
    check("... then 1:1 and the corner are back", c.cam_zoom and c.cam_reg == origin_units and not v.suspended,
          str((c.cam_zoom, c.cam_reg, v.suspended)))

    r.control.toggle_af_mf()                                    # MF state
    r.control.toggle_af_mf()                                    # AF state again
    r.control.shoot()
    r.step(0.05)
    check("SHOOT in the AF state at 1:1: the camera was at Fit with the AF point at the shot", c.shot_log == [(False, af_units, True)], str(c.shot_log))
    r.step(1.5)
    check("... afterwards 1:1 and the corner are back (the camera dropped the magnification at the shot)",
          c.cam_zoom and c.cam_reg == origin_units, str((c.cam_zoom, c.cam_reg)))

    r.control.toggle_af_mf()
    check("(now the MF state)", r.cam.af_mf == "MF")
    n_before = len(c.log)
    r.control.shoot()
    r.step(0.05)
    upto = next(i for i, e in enumerate(c.log[n_before:]) if e[1] == "capture")        # only what was sent before the shot
    shot_cmds = [c_ for _, c_, a in c.log[n_before:n_before + upto] if c_ in ("set_magnification", "set_position")]
    check("SHOOT in the MF state at 1:1 goes straight ahead: still magnified at the shot, no zoom commands before it",
          c.shot_log[-1] == (True, origin_units, False) and shot_cmds == [], str((c.shot_log[-1], shot_cmds)))
    r.step(1.5)
    check("... and 1:1 is put back afterwards", c.cam_zoom and c.cam_reg == origin_units)

    r.control.toggle_af_mf()                                    # AF state
    c.af_fails = True
    r.control.shoot()
    r.step(2.0)
    check("an AF that fails at 1:1: no photo, and the view still comes back to 1:1",
          c.cam_zoom and c.cam_reg == origin_units and not v.suspended, str((c.cam_zoom, c.cam_reg, v.suspended)))
    c.af_fails = False

    v.set_zoom(False)
    r.step(1.0)
    n = len(c.shot_log)
    r.control.shoot()
    r.step(1.0)
    check("SHOOT at Fit: the AF point is where it was and nothing is suspended",
          c.shot_log[n:] == [(False, af_units, True)] and not v.suspended and not c.cam_zoom, str(c.shot_log[n:]))

    # reset in the middle of an AF at 1:1
    v.set_zoom(True)
    r.step(1.0)
    c.hold = True
    r.control.af()
    r.step(0.05)
    check("(an AF waits for the camera at 1:1: the view is at Fit for it)", v.suspended)
    c.hold = False
    r.control.reset()
    check("a RESET during it: the view is not left suspended", not v.suspended)
    c.reset_ticks_needed = 2
    while c.resetting:
        r.client.reset_tick()
    v.camera_reconnected()
    r.step(1.5)
    check("... and after the Reset the zoom and the corner are back", c.cam_zoom and c.cam_reg == g.to_units(*v.origin))


# ============================================================ E. the widget (Qt, offscreen)

def check_widget():
    print("\n== E. the widget")
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtGui import QColor, QImage
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from app.ui import theme
    from app.ui.live_view import LiveImageWidget
    from app.ui.meter_bar import FocusMeterBar

    app = QApplication.instance() or QApplication([])
    theme.apply_theme(app)
    r = Rig()
    v = r.view
    w = LiveImageWidget()
    w.set_view(v)
    w.resize(960, 640)
    w.show()
    img = QImage(960, 640, QImage.Format.Format_RGB32)
    img.fill(QColor(90, 90, 90))
    w.set_frame(img)
    v.frame_seen(960, 640)
    app.processEvents()
    check("the widget at 960 x 640 shows the Fit frame one to one", w.image_rect().width() == 960 and w.shown_kind() == "fit")
    u, vv = w.to_full(480, 320)
    check("widget pixel -> full picture at Fit", near((u, vv), (0.5, 0.5)))
    check("full picture -> widget pixel at Fit", near(w.to_widget(0.25, 0.75), (240, 480)))
    check("a point outside the picture is None, with clamp the nearest inside", w.to_full(-30, 10) is None and near(w.to_full(-30, 10, True), (0, 10 / 640)))
    w.resize(1280, 960)                                      # letterboxed: the image is 1280 x 853, centred
    app.processEvents()
    rect = w.image_rect()
    check("letterboxed: pixels above the image are outside", w.to_full(100, rect.top() - 5) is None and w.to_full(100, rect.top() + 5) is not None)
    check("letterboxed: the centre of the widget is the middle of the picture", near(w.to_full(640, 480), (0.5, 0.5), 1e-3))
    w.resize(960, 640)
    app.processEvents()

    # the mouse
    QTest.mouseClick(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(240, 160))
    check("a real mouse click moves the AF point", near(v.af, (0.25, 0.25), 0.002), str(v.af))
    QTest.mousePress(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier, QPoint(300, 200))
    QTest.mouseMove(w, QPoint(400, 260))
    QTest.mouseMove(w, QPoint(500, 320))
    QTest.mouseRelease(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier, QPoint(500, 320))
    check("a real Ctrl + drag draws the box", v.box is not None and near(v.box.centre, (400 / 960, 260 / 640), 0.003), str(v.box))
    app.processEvents()

    def pixel(x, y):
        return w.grab().toImage().pixelColor(x, y)

    # the box edge (left edge, x = 300) is light, the picture is dark grey; the marker at the centre (400, 260) has a gap
    edge = pixel(300, 260)
    check("the box outline is drawn (light grey on the dark grey picture)", edge.red() > 150 and abs(edge.red() - edge.green()) < 8, str(edge.getRgb()))
    arm = pixel(400 - 9, 260)
    check("the AF marker is drawn at the box centre", arm.red() > 150, str(arm.getRgb()))
    v.set_marker_shown(False)
    app.processEvents()
    check("with the marker hidden it is not drawn, the box still is", pixel(400 - 9, 260).red() < 120 and pixel(300, 260).red() > 150)
    v.set_marker_shown(True)
    handle = pixel(int(w.to_widget(*v.box.handles()["width"])[0]), int(w.to_widget(*v.box.handles()["width"])[1]))
    check("the handles are drawn", handle.red() > 150, str(handle.getRgb()))
    check("nothing but grey tones is drawn on the picture (no colour)",
          all(abs(c.red() - c.green()) < 10 and abs(c.green() - c.blue()) < 10 for c in (edge, arm, handle)))
    v.clear_box()
    v.click(0.5, 0.5)
    app.processEvents()
    check("after Esc and a click the box is gone, only the marker", pixel(300, 260).red() < 120 and pixel(480 - 9, 320).red() > 150)

    # the wheel
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QWheelEvent
    ev = QWheelEvent(QPointF(480, 320), QPointF(480, 320), QPoint(0, 0), QPoint(0, 120), Qt.MouseButton.NoButton,
                     Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(w, ev)
    check("the real wheel event goes to the first level", v.scale == 0.25)
    app.processEvents()
    check("at 25% the widget maps by the part that is shown", near(w.to_full(0, 0, True), v.corner, 0.002)
          and near(w.to_full(959, 639, True), (v.corner[0] + v.size, v.corner[1] + v.size), 0.002))
    v.set_zoom(True)
    r.step(1.0)
    big = QImage(1360, 904, QImage.Format.Format_RGB32)
    big.fill(QColor(90, 90, 90))
    w.set_frame(big)
    v.frame_seen(1360, 904)
    app.processEvents()
    check("at 1:1 the widget maps by the corner of the area", w.shown_kind() == "zoom"
          and near(w.to_full(0, 0, True), v.origin, 0.002) and near(w.to_full(959, 639, True), (v.origin[0] + g.WINDOW, v.origin[1] + g.WINDOW), 0.002))
    v.click(0.1, 0.1)                                        # an AF point outside the area: not drawn
    app.processEvents()
    check("an AF point outside the magnified area is not drawn", w.to_widget(*v.af)[0] < 0)

    bar = FocusMeterBar()
    bar.resize(800, 28)
    bar.show()
    bar.set_state(False)
    app.processEvents()
    empty = bar.grab().toImage()
    bar.set_state(True, 0.5, 0.8)
    app.processEvents()
    filled = bar.grab().toImage()
    check("the meter bar draws: empty (hint) and with a value", empty != filled)
    x_fill = filled.pixelColor(10 + int(780 * 0.25), 14)
    x_empty = filled.pixelColor(10 + int(780 * 0.7), 14)
    x_peak = filled.pixelColor(10 + int(780 * 0.8), 14)
    check("the fill reaches 50 %, and the peak marker is at 80 %", x_fill.red() > 140 and x_empty.red() < 90 and x_peak.red() > 200,
          f"{x_fill.getRgb()} {x_empty.getRgb()} {x_peak.getRgb()}")
    w.close()
    bar.close()


def main():
    check_geometry()
    check_gestures()
    check_viewctl()
    check_control()
    check_widget()
    print(f"\n{sum(RESULTS)} of {len(RESULTS)} passed   (files in {TMP})")
    return 0 if all(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
