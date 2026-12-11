# 1.2
"""Geometry of the live image, the AF point, the focus box and the magnified area (spec 6.6, 6.7; Phase 6). No Qt.

The app keeps everything in FULL-PICTURE coordinates (u, v): 0 to 1 over the whole picture, left to right and top to
bottom. So the AF point, the box and the magnified area survive a switch between Fit and 1:1 and are drawn correctly in
either view. Conversions:

    Fit frame (960 x 640 px)      u = x / 960,  v = y / 640
    1:1 frame (1360 x 904 px)     u = u0 + (x / 1360) * WINDOW,  v = v0 + (y / 904) * WINDOW     (u0, v0 = corner of the
                                  magnified area; the area is 1/6 of the picture on both axes, findings 12.9)
    camera units (8192 x 5464)    x = u * 8192,  y = v * 5464   (eoszoomposition; findings 12.9, 12.10)

The camera has ONE position: at normal zoom it is the AF point (centre of the AF frame), at 1:1 it is the top-left corner
of the magnified area, and the magnified area starts exactly at the position written (findings 12.14). A corner of
exactly 0,0 is never written (the AF point must never be 0,0; the camera clamps a corner by itself).

Rev 1.1: the frame sizes, the magnified area and the grid come from the camera library (app/cameras.lib): use(camera).
The numbers above are the R5 Mark II's, which are also in force until a camera is connected. For a value a camera's
entry does not have, the R5 Mark II's stays for drawing on screen; nothing made from it is sent to that camera.
"""

from app.cameras import known

# the R5 Mark II's numbers: in force until a camera is connected, and for drawing where a camera's value is not known
DEFAULTS = {"fit_size": (960, 640), "zoom_size": (1360, 904), "position_grid": (8192, 5464), "zoom_window": 1.0 / 6.0}
FIT_SIZE, ZOOM_SIZE = DEFAULTS["fit_size"], DEFAULTS["zoom_size"]
GRID = DEFAULTS["position_grid"]
WINDOW = DEFAULTS["zoom_window"]    # the magnified area, as a fraction of the picture, on both axes
AF_MARGIN = (0.03, 0.045)           # the AF point stays this far (fraction of the picture) from the edges; to be checked
                                    # against the camera at the corners (Phase 6, check C)
MIN_BOX = (0.03, 0.045)             # smallest focus box (width, height), about 29 x 29 px of the Fit frame
CORNER_MIN_UNITS = 16               # the corner of the magnified area is at least this many camera units from 0


def clamp(value, low, high):
    return low if value < low else high if value > high else value


def use(camera):
    """Take the numbers of this camera (an entry of the library, app/cameras.py)."""
    global FIT_SIZE, ZOOM_SIZE, GRID, WINDOW
    pick = lambda name: getattr(camera, name) if known(getattr(camera, name)) else DEFAULTS[name]
    FIT_SIZE, ZOOM_SIZE = pick("fit_size"), pick("zoom_size")
    GRID, WINDOW = pick("position_grid"), pick("zoom_window")


# ---- AF point and magnified area

def clamp_af(u, v):
    """The nearest AF point the app sends: inside the margins, so never 0,0 and never at the very edge."""
    return (clamp(u, AF_MARGIN[0], 1.0 - AF_MARGIN[0]), clamp(v, AF_MARGIN[1], 1.0 - AF_MARGIN[1]))


def clamp_origin(u0, v0):
    """The corner of the magnified area, kept so that the whole area is inside the picture (the camera does the same)."""
    return (clamp(u0, CORNER_MIN_UNITS / GRID[0], 1.0 - WINDOW), clamp(v0, CORNER_MIN_UNITS / GRID[1], 1.0 - WINDOW))


def origin_around(u, v):
    """The corner of a magnified area centred on (u, v)."""
    return clamp_origin(u - WINDOW / 2.0, v - WINDOW / 2.0)


def to_units(u, v):
    """Full-picture coordinates -> camera units (integers)."""
    return (int(round(u * GRID[0])), int(round(v * GRID[1])))


def from_units(x, y):
    return (x / GRID[0], y / GRID[1])


# ---- frames

def kind_of_frame(width, height):
    """'zoom' for the magnified frame (1360 x 904), 'fit' for the normal one (960 x 640). The camera does not report its
    zoom state, so this is how it is judged (findings 12.9)."""
    return "zoom" if width >= ZOOM_SIZE[0] - 160 else "fit"


def frame_to_full(fx, fy, frame_size, zoomed, origin):
    """A point of a frame, as a fraction (fx, fy) of the frame width and height, -> full-picture coordinates."""
    if not zoomed:
        return (fx, fy)
    return (origin[0] + fx * WINDOW, origin[1] + fy * WINDOW)


def full_to_frame(u, v, zoomed, origin):
    """Full-picture coordinates -> a point of the frame as a fraction of its width and height (may be outside 0..1)."""
    if not zoomed:
        return (u, v)
    return ((u - origin[0]) / WINDOW, (v - origin[1]) / WINDOW)


def visible_pixels(box, zoomed, origin, frame_size, minimum=8):
    """The part of the box that is inside the frame, as pixels (x0, y0, x1, y1) of that frame, or None if there is
    less than `minimum` pixels in either direction (the focus meter measures this part)."""
    u0, v0, u1, v1 = box.rect()
    ax, ay = full_to_frame(u0, v0, zoomed, origin)
    bx, by = full_to_frame(u1, v1, zoomed, origin)
    x0, x1 = clamp(ax, 0.0, 1.0) * frame_size[0], clamp(bx, 0.0, 1.0) * frame_size[0]
    y0, y1 = clamp(ay, 0.0, 1.0) * frame_size[1], clamp(by, 0.0, 1.0) * frame_size[1]
    x0, y0, x1, y1 = int(x0), int(y0), int(x1), int(y1)
    if x1 - x0 < minimum or y1 - y0 < minimum:
        return None
    return (x0, y0, x1, y1)


# ---- the focus box

class Box:
    """The focus box: centre (cx, cy) and size (w, h) in full-picture coordinates. Immutable; every change gives a new box.

    The centre is the AF point, so it keeps the AF margins; the box always lies inside the picture and is never smaller
    than MIN_BOX."""

    def __init__(self, cx, cy, w, h):
        cx, cy = clamp_af(cx, cy)
        w = clamp(w, MIN_BOX[0], 2.0 * min(cx, 1.0 - cx))
        h = clamp(h, MIN_BOX[1], 2.0 * min(cy, 1.0 - cy))
        self.cx, self.cy, self.w, self.h = cx, cy, w, h

    @classmethod
    def from_corners(cls, u1, v1, u2, v2):
        """The box drawn from one corner to the opposite one (any order)."""
        return cls((u1 + u2) / 2.0, (v1 + v2) / 2.0, abs(u2 - u1), abs(v2 - v1))

    def rect(self):
        """(u0, v0, u1, v1)"""
        return (self.cx - self.w / 2.0, self.cy - self.h / 2.0, self.cx + self.w / 2.0, self.cy + self.h / 2.0)

    @property
    def centre(self):
        return (self.cx, self.cy)

    def moved_to(self, cx, cy):
        """The same size, with the centre at (cx, cy) (the centre is clamped; the box stays inside the picture)."""
        return Box(cx, cy, self.w, self.h)

    def with_half_width(self, half):
        """Stretched from the centre: both sides move together, the centre stays."""
        return Box(self.cx, self.cy, 2.0 * half, self.h)

    def with_half_height(self, half):
        return Box(self.cx, self.cy, self.w, 2.0 * half)

    def handles(self):
        """Where the three handles are: 'move' at the top-left corner, 'width' in the middle of the right edge, 'height'
        in the middle of the bottom edge."""
        u0, v0, u1, v1 = self.rect()
        return {"move": (u0, v0), "width": (u1, self.cy), "height": (self.cx, v1)}

    def same_as(self, other, tolerance=1e-9):
        return (other is not None and abs(self.cx - other.cx) <= tolerance and abs(self.cy - other.cy) <= tolerance
                and abs(self.w - other.w) <= tolerance and abs(self.h - other.h) <= tolerance)

    def __repr__(self):
        return f"Box(cx={self.cx:.4f}, cy={self.cy:.4f}, w={self.w:.4f}, h={self.h:.4f})"
