# 1.0
"""Length and resolution units (spec chapter 9). No Qt. Values are stored in millimetres and pixels per inch; a unit
only changes how they are shown and typed, never the image."""

MM_PER_INCH = 25.4

LENGTH_UNITS = ("mm", "cm", "in", "px")
RESOLUTION_UNITS = ("ppi", "ppcm")
LENGTH_NAMES = {"mm": "Millimetres", "cm": "Centimetres", "in": "Inches", "px": "Pixels"}
RESOLUTION_NAMES = {"ppi": "Pixels per inch", "ppcm": "Pixels per centimetre"}
DECIMALS = {"mm": 1, "cm": 2, "in": 3, "px": 0}


def mm_to_px(mm, ppi):
    return mm * ppi / MM_PER_INCH


def px_to_mm(px, ppi):
    return px * MM_PER_INCH / ppi


def from_mm(mm, unit, ppi):
    """Millimetres as a number in `unit` (pixels need the resolution)."""
    if unit == "mm":
        return mm
    if unit == "cm":
        return mm / 10.0
    if unit == "in":
        return mm / MM_PER_INCH
    return mm_to_px(mm, ppi)


def to_mm(value, unit, ppi):
    if unit == "mm":
        return value
    if unit == "cm":
        return value * 10.0
    if unit == "in":
        return value * MM_PER_INCH
    return px_to_mm(value, ppi)


def ppi_from(value, res_unit):
    """A resolution typed in `res_unit` as pixels per inch."""
    return value * 2.54 if res_unit == "ppcm" else value


def ppi_to(ppi, res_unit):
    return ppi / 2.54 if res_unit == "ppcm" else ppi


def fmt_number(value, decimals):
    text = f"{value:.{decimals}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def fmt_length(mm, unit, ppi):
    return f"{fmt_number(from_mm(mm, unit, ppi), DECIMALS[unit])} {unit}"


def fmt_resolution(ppi, res_unit):
    return f"{fmt_number(ppi_to(ppi, res_unit), 1)} {res_unit}"


def fmt_size(width_px, height_px, ppi, unit, res_unit):
    """'600 x 800 mm   7087 x 9449 px   300 ppi' (pixels once when the unit is pixels)."""
    pixels = f"{width_px} × {height_px} px"
    parts = []
    if unit != "px":
        d = DECIMALS[unit]
        w = fmt_number(from_mm(px_to_mm(width_px, ppi), unit, ppi), d)
        h = fmt_number(from_mm(px_to_mm(height_px, ppi), unit, ppi), d)
        parts.append(f"{w} × {h} {unit}")
    parts += [pixels, fmt_resolution(ppi, res_unit)]
    return "   ".join(parts)
