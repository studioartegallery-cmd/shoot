# 1.0
"""Every internal number that shapes the look (spec 5.7). No Qt.

Defaults live here. Single values can be overridden in the "tuning" object of ~/.config/shoot/settings.json, for
example {"tuning": {"clarity_radius": 0.02}}. A name that is unknown or a value of the wrong kind is ignored."""

import logging

log = logging.getLogger("shoot.editor")

DEFAULTS = {
    # ---- base look (spec 5.4): camera-linear value (1.0 = green at sensor saturation) -> display linear value.
    # Fitted to the camera's own JPEG of the R5 Mark II and R50 files of 8 to 11 December 2026, with a softer shoulder.
    "base_curve": [[0.0, 0.0], [0.003, 0.0018], [0.008, 0.0050], [0.015, 0.0118], [0.03, 0.040], [0.055, 0.105],
                   [0.10, 0.250], [0.14, 0.375], [0.20, 0.530], [0.28, 0.665], [0.42, 0.810], [0.60, 0.905],
                   [0.80, 0.955], [1.00, 0.978], [1.60, 0.995], [3.00, 1.0]],
    "base_exposure": 0.0,           # EV added to every photo before the base curve
    "base_saturation": 0.93,        # takes back the little saturation that a contrast curve adds
    "black_range": 0.015,           # camera-linear value added (or taken away) at Blacks +100 (-100)
    # ---- contrast (spec 6.9): an S-curve in stops around middle grey
    "middle_grey": 0.075,           # camera-linear value that the base curve turns into middle grey (0.18)
    "contrast_strength": 1.0,       # stops added at the ends at +100
    "contrast_width": 1.6,          # stops: how wide the steep middle part is
    # ---- clarity (spec 6.10): local contrast at a broad scale
    "clarity_radius": 0.015,        # of the long side
    "clarity_edge": 0.7,            # stops: edges much stronger than this are left alone (no halos)
    "clarity_strength": 1.0,        # detail added at +100 (1.0 = doubled)
    "clarity_soften": 0.6,          # detail removed at -100
    "clarity_protect_low": -5.0,    # stops from middle grey below which shadows are left alone
    "clarity_protect_high": 2.2,    # stops above which highlights are left alone
    # ---- structure (spec 6.10): local contrast at a fine scale
    "structure_radius": 0.0006,     # of the long side (about 5 pixels on a 45 MP photo)
    "structure_edge": 0.35,         # stops
    "structure_noise": 0.06,        # stops: detail weaker than this is treated as noise and hardly boosted
    "structure_strength": 1.4,
    "structure_soften": 0.8,
    # ---- white balance
    "wb_tint_scale": 3000.0,        # tint units per 1.0 of distance from the black-body line (CIE 1960 uv)
    # ---- Instagram copies (spec 8.4)
    "ig_sharpen_amount": 0.45,      # 0 turns the output sharpening off
    "ig_sharpen_radius": 0.7,       # pixels of the copy
    # ---- demosaicing: a LibRaw method name (DHT, AHD, PPG, LINEAR, DCB, AAHD)
    "demosaic": "DHT",
}


def load(overrides=None):
    """DEFAULTS with the usable overrides."""
    t = dict(DEFAULTS)
    for key, value in (overrides or {}).items():
        if key not in DEFAULTS:
            log.warning("tuning: unknown name %r ignored", key)
            continue
        d = DEFAULTS[key]
        if key == "base_curve":
            try:
                pts = [[float(x), float(y)] for x, y in value]
                ok = (len(pts) >= 3 and pts[0][0] >= 0 and all(b[0] > a[0] and b[1] >= a[1]
                                                              for a, b in zip(pts, pts[1:])))
            except (TypeError, ValueError):
                ok = False
            if ok:
                t[key] = pts
            else:
                log.warning("tuning: base_curve must be rising [in, out] pairs, ignored")
        elif isinstance(d, str):
            if isinstance(value, str):
                t[key] = value
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            t[key] = float(value)
        else:
            log.warning("tuning: %r is not a number, ignored", key)
    return t
