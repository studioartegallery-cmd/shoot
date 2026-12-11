# 1.0
"""The focus distance shown on the live image in manual focus. No Qt.

The camera gives only a lens position over USB (0 near to 100 far, app/camera.py), not metres. CALIBRATION turns it
into the distance range the camera writes into a photo (EXIF Focus Distance Lower / Upper), measured with photos at
known positions, per lens: a list of (position, nearer metres, farther metres), farther None = infinity. A lens that
is not in the table shows the position number only.
"""

# Measured 10 December 2026: one photo per position, the distance read from the CR3 (position 93 gave two
# neighbouring ranges in two runs, so it holds both). Between two points the values are interpolated in 1/distance.
CALIBRATION = {
    "RF35mm F1.8 MACRO IS STM": [
        (1, 0.17, 0.17), (9, 0.17, 0.17), (20, 0.18, 0.18), (28, 0.19, 0.19), (37, 0.20, 0.21), (48, 0.22, 0.23),
        (55, 0.24, 0.25), (62, 0.28, 0.30), (67, 0.30, 0.33), (73, 0.33, 0.37), (74, 0.37, 0.42), (79, 0.42, 0.48),
        (82, 0.48, 0.54), (83, 0.54, 0.63), (86, 0.63, 0.72), (87, 0.72, 0.83), (88, 0.72, 0.83), (89, 0.83, 0.95),
        (90, 0.95, 1.09), (93, 1.43, 2.00), (94, 2.00, 2.51), (95, 2.51, 3.12), (98, None, None),
    ],
}


def distance_range(lens, position):
    """(nearer, farther) in metres at this position, None for a value = infinity. None if the lens is not known."""
    table = CALIBRATION.get(lens)
    if not table or position is None:
        return None
    below = [row for row in table if row[0] <= position]
    above = [row for row in table if row[0] >= position]
    a, b = (below[-1] if below else table[0]), (above[0] if above else table[-1])
    t = 0.0 if a[0] == b[0] else (position - a[0]) / (b[0] - a[0])
    result = []
    for i in (1, 2):
        ia, ib = (0.0 if v is None else 1.0 / v for v in (a[i], b[i]))
        inv = ia + (ib - ia) * t
        result.append(1.0 / inv if inv > 1e-6 else None)
    return tuple(result)


def distance_label(lens, position):
    """The text for the live image, "" when the position is not known."""
    if position is None:
        return ""
    found = distance_range(lens, position)
    if found is None:
        return f"focus {position}"
    near, far = found
    if near is None:
        metres = "\u221e"
    elif far is None:
        metres = f"{near:.2f} m \u2013 \u221e"
    elif f"{near:.2f}" == f"{far:.2f}":
        metres = f"{near:.2f} m"
    else:
        metres = f"{near:.2f}\u2013{far:.2f} m"
    return f"{metres} ({position})"
