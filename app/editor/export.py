# 1.1
"""Export (spec chapter 8): the main file (JPEG, PNG 8 or PNG 16 in sRGB or Adobe RGB), the Instagram copies and the
metadata. No Qt."""

import io
import logging
import os
import shutil
import struct
import subprocess
import zlib
from pathlib import Path

import numpy as np

from app.editor import colour

log = logging.getLogger("shoot.editor")

FORMATS = ("jpeg", "png8", "png16")
FORMAT_NAMES = {"jpeg": "JPEG", "png8": "PNG 8 bit", "png16": "PNG 16 bit"}
JPEG_MAX_SIDE = 65000
DEFAULT_FOLDER = "export"
COPIED_TAGS = ["DateTimeOriginal", "CreateDate", "SubSecTimeOriginal", "OffsetTimeOriginal", "Make", "Model",
               "LensModel", "ExposureTime", "FNumber", "ISO", "FocalLength", "ExposureCompensation", "Artist",
               "Copyright"]

OPTIONS = {"format": "jpeg", "quality": 95, "space": colour.SRGB, "folder": "", "ig": False, "ig_9x16": True,
           "ig_1x1": True}


class ExportError(Exception):
    pass


def clean_options(data, base=None):
    """A complete, safe set of export choices."""
    out = dict(base or OPTIONS)
    if isinstance(data, dict):
        if data.get("format") in FORMATS:
            out["format"] = data["format"]
        q = data.get("quality")
        if isinstance(q, int) and not isinstance(q, bool):
            out["quality"] = max(1, min(100, q))
        if data.get("space") in colour.SPACES:
            out["space"] = data["space"]
        if isinstance(data.get("folder"), str):
            out["folder"] = data["folder"]
        for k in ("beside", "ig", "ig_9x16", "ig_1x1"):     # beside: a session photo stays one, also later
            if isinstance(data.get(k), bool):
                out[k] = data[k]
    return out


def folder_for(raw_path, options):
    if options["folder"]:
        return Path(options["folder"]).expanduser()
    # "beside": a photo of the session folder, whose exports stay with it
    return Path(raw_path).parent if options.get("beside") else Path(raw_path).parent / DEFAULT_FOLDER


def _extension(fmt):
    return ".jpg" if fmt == "jpeg" else ".png"


def targets(raw_path, options, number=1, name=None):
    """[(kind, path)] of everything this export writes. number > 1: "Keep both" adds _2, _3, ... to every name.
    name: instead of the photo's own name (an edit saved under another name)."""
    folder, stem = folder_for(raw_path, options), name or Path(raw_path).stem
    if number > 1:
        stem = f"{stem}_{number}"
    ext = _extension(options["format"])
    out = [("main", folder / (stem + ext))]
    if options["ig"]:
        if options["ig_9x16"]:
            out.append(("9x16", folder / f"{stem}_ig_9x16{ext}"))
        if options["ig_1x1"]:
            out.append(("1x1", folder / f"{stem}_ig_1x1{ext}"))
    return out


def free_number(raw_path, options, name=None):
    n = 2
    while any(p.exists() for _, p in targets(raw_path, options, n, name)):
        n += 1
    return n


# ---------------------------------------------------------------- writing

def _chunk(tag, data):
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)


def png_bytes(pixels, profile, ppi):
    """RGB uint8 or uint16 (h, w, 3) as a PNG with the ICC profile and the resolution."""
    import imagecodecs
    data = imagecodecs.png_encode(np.ascontiguousarray(pixels), level=3)
    end_of_header = 8 + 25                                       # signature + IHDR
    per_metre = max(1, int(round(ppi / 0.0254)))
    extra = (_chunk(b"iCCP", b"ICC profile\0\0" + zlib.compress(profile))
             + _chunk(b"pHYs", struct.pack(">IIB", per_metre, per_metre, 1)))
    return data[:end_of_header] + extra + data[end_of_header:]


def jpeg_bytes(pixels, profile, ppi, quality):
    from PIL import Image
    h, w = pixels.shape[:2]
    if max(w, h) > JPEG_MAX_SIDE:
        raise ExportError(f"A JPEG cannot be wider or taller than {JPEG_MAX_SIDE} pixels; choose PNG or a smaller size.")
    buf = io.BytesIO()
    dpi = max(1, min(65535, int(round(ppi))))
    Image.fromarray(pixels, "RGB").save(buf, "JPEG", quality=int(quality), subsampling=0, icc_profile=profile,
                                        dpi=(dpi, dpi))
    return buf.getvalue()


def write_metadata(path, raw_path, ppi):
    """Date, camera, lens, exposure, artist and copyright from the RAW; orientation normal; the resolution.
    Returns "" or a sentence."""
    exe = shutil.which("exiftool")
    if exe is None:
        return "exiftool is not installed, so the camera data were not copied"
    value = f"{ppi:.4f}".rstrip("0").rstrip(".")
    cmd = [exe, "-q", "-overwrite_original", "-TagsFromFile", str(raw_path)] + [f"-{t}" for t in COPIED_TAGS]
    # the same resolution in the EXIF block (unit 2 = inch) and, in a JPEG, in its JFIF header (unit 1 = inch)
    cmd += ["-Orientation#=1", f"-EXIF:XResolution={value}", f"-EXIF:YResolution={value}", "-EXIF:ResolutionUnit#=2"]
    if Path(path).suffix.lower() == ".jpg":
        cmd += [f"-JFIF:XResolution={value}", f"-JFIF:YResolution={value}", "-JFIF:ResolutionUnit#=1"]
    cmd.append(str(path))
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.SubprocessError) as e:
        return f"the camera data could not be written ({e})"
    if done.returncode != 0:
        log.warning("exiftool: %s", done.stderr.strip()[-500:])
        return "the camera data could not be written (see the log)"
    return ""


def png_with_metadata(data, raw_path, ppi, part):
    """The camera data for a PNG. exiftool rewrites the whole file to add them (10 s for a large 16 bit picture), so it
    writes them into a one pixel PNG and their chunks are moved into the picture. Returns (data, note)."""
    part.write_bytes(png_bytes(np.zeros((1, 1, 3), np.uint8), colour.icc_profile(colour.SRGB), ppi))
    note = write_metadata(part, raw_path, ppi)
    small, i, chunks = part.read_bytes(), 8, []
    while i + 12 <= len(small):
        length = struct.unpack(">I", small[i:i + 4])[0]
        if small[i + 4:i + 8] in (b"eXIf", b"tEXt", b"zTXt", b"iTXt"):
            chunks.append(small[i:i + 12 + length])
        i += 12 + length
    end_of_header = 8 + 25
    return b"".join([memoryview(data)[:end_of_header], *chunks, memoryview(data)[end_of_header:]]), note


def _store(path, data, raw_path, ppi):
    """Write through a temporary file in the same folder, add the metadata, rename."""
    tmp = path.with_name(f".{path.stem}.part{path.suffix}")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.suffix.lower() == ".png":
            data, note = png_with_metadata(data, raw_path, ppi, tmp)
            tmp.write_bytes(data)
        else:
            tmp.write_bytes(data)
            note = write_metadata(tmp, raw_path, ppi)
        os.replace(tmp, path)
    except OSError as e:
        raise ExportError(f"{path.name} could not be written: {e.strerror or e}") from e
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass
    return note


# ---------------------------------------------------------------- the pictures

def add_frame(rgba, frame_px, color, space):
    """(RGB picture with frame, True if there were places without picture). Those places get the frame colour."""
    top = np.iinfo(rgba.dtype).max
    fill = np.round(colour.hex_in_space(color, space) * top).astype(rgba.dtype)
    h, w = rgba.shape[:2]
    out = np.empty((h + 2 * frame_px, w + 2 * frame_px, 3), rgba.dtype)
    if frame_px:
        out[:] = fill
    inner = out[frame_px:frame_px + h, frame_px:frame_px + w]
    inner[:] = rgba[..., :3]
    blank = rgba[..., 3] == 0
    had_blank = bool(blank.any())
    if had_blank:
        inner[blank] = fill
    return out, had_blank


def instagram_copy(finished, size, background, tuning):
    """The finished picture (sRGB, uint16, frame included) filling `size` = (w, h) as far as its shape allows, centred,
    never cropped; high-quality downscaling and light sharpening. Returns uint8."""
    import cv2
    W, H = size
    h, w = finished.shape[:2]
    k = min(W / w, H / h)
    tw, th = max(1, min(W, int(round(w * k)))), max(1, min(H, int(round(h * k))))
    linear = colour.decode(finished.astype(np.float32) / 65535.0, colour.SRGB).astype(np.float32)
    small = cv2.resize(linear, (tw, th), interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_LANCZOS4)
    enc = colour.encode(small, colour.SRGB).astype(np.float32)
    amount = tuning.get("ig_sharpen_amount", 0.0)
    if amount > 0 and k < 1:
        luma = enc @ np.array([0.2126, 0.7152, 0.0722], np.float32)
        detail = luma - cv2.GaussianBlur(luma, (0, 0), max(0.3, tuning.get("ig_sharpen_radius", 0.7)))
        enc = np.clip(enc + amount * detail[..., None], 0, 1)
    fill = np.array([int(background[i:i + 2], 16) for i in (1, 3, 5)], np.uint8)
    out = np.empty((H, W, 3), np.uint8)
    out[:] = fill
    x, y = (W - tw) // 2, (H - th) // 2
    out[y:y + th, x:x + tw] = np.floor(enc * 255 + 0.5).astype(np.uint8)
    return out


class Result:
    def __init__(self):
        self.files = []
        self.blank = False          # the picture had places without image (perspective), filled with the frame colour
        self.notes = []


def run(renderer, edits, raw_path, options, number=1, ig_sizes=None, ig_background="#303030", progress=None,
        name=None):
    """Write everything. renderer: a pipeline.Renderer used by this thread only. Raises ExportError."""
    say = progress or (lambda fraction, text: None)
    ig_sizes = ig_sizes or {"9x16": (1080, 1920), "1x1": (1080, 1080)}
    geo = renderer.geometry(edits)
    frame = edits["frame"]
    space = options["space"]
    bits = 16 if options["format"] == "png16" else 8
    result = Result()
    todo = targets(raw_path, options, number, name)
    copies = [t for t in todo if t[0] != "main"]
    share = 0.6 if copies else 1.0

    say(0.02, "Rendering")
    rgba = renderer.render_full(edits, space, bits, bits == 8,
                                lambda f: say(0.02 + 0.45 * share * f, "Rendering"))
    picture, result.blank = add_frame(rgba, geo.frame_px, frame["color"], space)
    del rgba
    say(0.5 * share, "Writing")
    path = todo[0][1]
    profile = colour.icc_profile(space)
    if options["format"] == "jpeg":
        data = jpeg_bytes(picture, profile, geo.ppi, options["quality"])
    else:
        data = png_bytes(picture, profile, geo.ppi)
    note = _store(path, data, raw_path, geo.ppi)
    result.files.append(path)
    if note:
        result.notes.append(note)
    del data, picture
    say(share, "Writing")

    if copies:
        say(0.65, "Instagram copies")
        rgba = renderer.render_full(edits, colour.SRGB, 16, False)
        finished, _ = add_frame(rgba, geo.frame_px, frame["color"], colour.SRGB)
        del rgba
        srgb = colour.icc_profile(colour.SRGB)
        for i, (kind, path) in enumerate(copies):
            small = instagram_copy(finished, ig_sizes[kind], ig_background, renderer.picture.tuning)
            data = (jpeg_bytes(small, srgb, 72, options["quality"]) if options["format"] == "jpeg"
                    else png_bytes(small, srgb, 72))
            note = _store(path, data, raw_path, 72)
            result.files.append(path)
            if note and note not in result.notes:
                result.notes.append(note)
            say(0.65 + 0.35 * (i + 1) / len(copies), "Instagram copies")
    say(1.0, "Done")
    return result
