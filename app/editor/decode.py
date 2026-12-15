# 1.2
"""Decoding and metadata (spec 5.1): RAW files, and JPEG, PNG, WebP and TIFF. No Qt.

LibRaw (rawpy) demosaics once, with the camera's own white balance, no colour conversion, no brightening and no
clipping of the channels above green ("unclipped" highlights). The result stays camera RGB; the pipeline does white
balance and colour. The camera's orientation is applied later, when the data are moved to the processor that renders.

A JPEG, PNG, WebP or TIFF is a finished picture ("developed"): its values are turned back into linear light in the colours of
its own profile and handed to the same pipeline, which then leaves out the base look, so that without edits it comes out
as it went in. Transparent parts become white."""

import io
import json
import logging
import shutil
import subprocess
import time
from pathlib import Path

import numpy as np

from app.editor import colour
from app.editor.sidecar import IMAGE_SUFFIXES

log = logging.getLogger("shoot.editor")

META_TAGS = ["Make", "Model", "LensModel", "LensID", "FocalLength", "FNumber", "ExposureTime", "ISO",
             "FocusDistanceUpper", "FocusDistanceLower", "DateTimeOriginal", "Artist", "Copyright", "InteropIndex"]
MAX_PIXELS = 500_000_000          # a large export of this editor can be opened again
D50 = np.array([0.96422, 1.0, 0.82521])


class DecodeError(Exception):
    pass


class RawData:
    """One decoded file.

    rgb        uint16 (rows, cols, 3), camera RGB as LibRaw gives it, not yet cropped or turned
    crop       (x, y, w, h) of the camera's picture inside rgb
    flip       LibRaw's orientation: 0 none, 3 upside down, 5 90 degrees counter-clockwise, 6 90 degrees clockwise
    mul        as-shot white balance multipliers (green = 1), already applied to rgb
    norm       factor from the uint16 numbers to "1.0 = green at sensor saturation"
    clip       fraction of full scale where the camera's readings stop being reliable
    cam_xyz    the camera's colour matrix (XYZ -> camera)
    meta       exiftool's values
    developed  a finished picture (JPEG, PNG, WebP, TIFF): no highlight handling, no base look"""

    def __init__(self, path, rgb, crop, flip, mul, norm, clip, cam_xyz, meta, developed=False):
        self.path, self.rgb, self.crop, self.flip = Path(path), rgb, crop, flip
        self.mul, self.norm, self.clip, self.cam_xyz, self.meta = mul, norm, clip, cam_xyz, meta
        self.developed = developed

    @property
    def size(self):
        """(width, height) of the upright picture."""
        w, h = self.crop[2], self.crop[3]
        return (h, w) if self.flip in (5, 6) else (w, h)


def start_metadata(path):
    """exiftool in the background, or None when it is not installed."""
    exe = shutil.which("exiftool")
    if exe is None:
        log.warning("exiftool is not installed: no lens information and no metadata in exports")
        return None
    return subprocess.Popen([exe, "-j", "-n"] + [f"-{t}" for t in META_TAGS] + [str(path)],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)


def finish_metadata(proc):
    if proc is None:
        return {}
    try:
        out = proc.communicate(timeout=20)[0]
        return json.loads(out.decode("utf-8", "replace"))[0]
    except (subprocess.TimeoutExpired, ValueError, IndexError) as e:
        proc.kill()
        log.warning("metadata could not be read: %s", e)
        return {}


def load(path, demosaic="DHT"):
    """Decode a RAW file, a JPEG, a PNG, a WebP or a TIFF. Raises DecodeError with a sentence for the user."""
    path = Path(path)
    t0 = time.perf_counter()
    if not path.is_file():
        raise DecodeError(f"The file {path} does not exist.")
    if path.suffix.lower() in IMAGE_SUFFIXES:
        return load_image(path)
    try:
        import rawpy
    except ImportError as e:
        raise DecodeError(f"rawpy is not installed, so RAW files cannot be read ({e}).") from e
    meta_proc = start_metadata(path)
    try:
        with rawpy.imread(str(path)) as raw:
            s = raw.sizes
            wb = list(raw.camera_whitebalance)[:3]
            if min(wb) <= 0:
                wb = list(raw.daylight_whitebalance)[:3]
            if min(wb) <= 0:
                wb = [1.0, 1.0, 1.0]
            white = float(raw.white_level)
            black = float(np.mean(raw.black_level_per_channel[:3]))
            cam_white = raw.camera_white_level_per_channel
            cam_xyz = np.array(raw.rgb_xyz_matrix, np.float64)[:3, :3]
            flip = int(s.flip)
            algorithm = getattr(rawpy.DemosaicAlgorithm, str(demosaic).upper(), rawpy.DemosaicAlgorithm.DHT)
            if not algorithm.isSupported:
                algorithm = rawpy.DemosaicAlgorithm.AHD
            rgb = raw.postprocess(gamma=(1, 1), no_auto_bright=True, output_bps=16, use_camera_wb=True,
                                  output_color=rawpy.ColorSpace.raw, user_flip=0, demosaic_algorithm=algorithm,
                                  highlight_mode=rawpy.HighlightMode.Ignore)
    except rawpy.LibRawError as e:
        finish_metadata(meta_proc)
        raise DecodeError(f"{path.name} cannot be read as a RAW file ({e}).") from e
    if rgb.ndim != 3 or rgb.shape[2] != 3:
        finish_metadata(meta_proc)
        raise DecodeError(f"{path.name} is not a colour RAW file.")

    rows, cols = rgb.shape[:2]
    cx = max(0, int(getattr(s, "crop_left_margin", s.left_margin)) - int(s.left_margin))
    cy = max(0, int(getattr(s, "crop_top_margin", s.top_margin)) - int(s.top_margin))
    cw, ch = int(getattr(s, "crop_width", 0)), int(getattr(s, "crop_height", 0))
    if cw <= 0 or ch <= 0 or cx + cw > cols or cy + ch > rows:
        cx, cy, cw, ch = 0, 0, cols, rows
    mul = np.array(wb, np.float64) / wb[1]
    norm = float(max(mul.max(), 1.0)) / 65535.0
    clip = 1.0
    if cam_white is not None and min(cam_white[:3]) > black:
        clip = min(1.0, (float(min(cam_white[:3])) - black) / max(1.0, white - black))
    meta = finish_metadata(meta_proc)
    log.info("decoded %s: %dx%d, flip %d, %.2f s", path.name, cw, ch, flip, time.perf_counter() - t0)
    return RawData(path, rgb, (cx, cy, cw, ch), flip, mul, norm, clip, cam_xyz, meta)


# ---------------------------------------------------------------- JPEG, PNG, WebP, TIFF

def _trc(data):
    """A tone curve of an ICC profile ("curv" or "para") as a function from encoded to linear values, both 0..1."""
    kind = data[:4]
    if kind == b"curv":
        n = int.from_bytes(data[8:12], "big")
        if n == 0:
            return lambda v: v
        if n == 1:
            gamma = int.from_bytes(data[12:14], "big") / 256.0
            return lambda v: np.power(v, gamma)
        table = np.frombuffer(data, ">u2", n, 12).astype(np.float64) / 65535.0
        return lambda v: np.interp(v, np.linspace(0.0, 1.0, n), table)
    if kind == b"para":
        form = int.from_bytes(data[8:10], "big")
        count = (1, 3, 4, 5, 7)[form]
        p = [int.from_bytes(data[12 + 4 * i:16 + 4 * i], "big", signed=True) / 65536.0 for i in range(count)]
        g, a, b, c, d, e, f = p + [None] * (7 - count)
        if form == 0:
            return lambda v: np.power(v, g)
        if form == 1:
            return lambda v: np.where(v >= -b / a, np.power(np.maximum(a * v + b, 0), g), 0.0)
        if form == 2:
            return lambda v: np.where(v >= -b / a, np.power(np.maximum(a * v + b, 0), g) + c, c)
        if form == 3:
            return lambda v: np.where(v >= d, np.power(np.maximum(a * v + b, 0), g), c * v)
        return lambda v: np.where(v >= d, np.power(np.maximum(a * v + b, 0), g) + e, c * v + f)
    raise ValueError("unknown tone curve")


def matrix_profile(icc):
    """(3x3 linear RGB -> XYZ D65, three tone curves) of an RGB matrix profile; ValueError for any other kind."""
    if len(icc) < 132 or icc[16:20] != b"RGB ":
        raise ValueError("not an RGB profile")
    tags = {}
    for i in range(int.from_bytes(icc[128:132], "big")):
        entry = icc[132 + 12 * i:144 + 12 * i]
        offset, size = int.from_bytes(entry[4:8], "big"), int.from_bytes(entry[8:12], "big")
        tags[entry[:4]] = icc[offset:offset + size]
    if b"A2B0" in tags or not all(t in tags for t in (b"rXYZ", b"gXYZ", b"bXYZ", b"rTRC", b"gTRC", b"bTRC")):
        raise ValueError("not a matrix profile")
    cols = np.array([[int.from_bytes(tags[t][8 + 4 * i:12 + 4 * i], "big", signed=True) / 65536.0 for i in range(3)]
                     for t in (b"rXYZ", b"gXYZ", b"bXYZ")]).T
    bradford = np.array([[0.8951, 0.2664, -0.1614], [-0.7502, 1.7135, 0.0367], [0.0389, -0.0685, 1.0296]])
    d65 = colour.SRGB_XYZ.sum(axis=1)
    adapt = np.linalg.inv(bradford) @ np.diag((bradford @ d65) / (bradford @ D50)) @ bradford
    return adapt @ cols, [_trc(tags[t]) for t in (b"rTRC", b"gTRC", b"bTRC")]


def _turned(a, orientation):
    """The array upright, from the EXIF orientation 1 to 8."""
    if orientation in (5, 6, 7, 8):
        a = a.swapaxes(0, 1)
        orientation = {5: 1, 6: 2, 7: 3, 8: 4}[orientation]
    if orientation == 2:
        return a[:, ::-1]
    if orientation == 3:
        return a[::-1, ::-1]
    if orientation == 4:
        return a[::-1]
    return a


def _deep_tiff(path, tags):
    """A 16 bit grey or RGB TIFF as (h, w, 3 or 4) uint16, as stored (Pillow would cut it to 8 bit)."""
    import imagecodecs
    a = imagecodecs.tiff_decode(path.read_bytes())
    if a.ndim == 2:
        a = a[..., None]
    elif tags.get(284, 1) == 2:                         # the colours stored one after the other
        a = np.moveaxis(a, 0, -1)
    colours = 1 if tags.get(262) == 1 else 3
    alpha = a[..., colours:colours + 1]
    kind = int(np.atleast_1d(tags.get(338, 0))[0]) if alpha.shape[2] else 0     # 1 multiplied in, 2 separate, 0 neither
    rgb = a[..., :colours]
    if colours == 1:
        rgb = rgb.repeat(3, 2)
    if kind == 1:                                       # the colours carry the transparency already: over white
        rgb = np.clip(rgb.astype(np.int32) + 65535 - alpha, 0, 65535).astype(np.uint16)
    return np.dstack([rgb, alpha]) if kind == 2 else np.ascontiguousarray(rgb)


def _pixels(path):
    """(h, w, 3 or 4) uint8 or uint16 RGB(A) as stored, the ICC profile or None, the EXIF orientation."""
    from PIL import Image, ImageCms
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    with Image.open(path) as img:
        icc = img.info.get("icc_profile")
        with open(path, "rb") as f:
            head = f.read(26)
        deep = head[:8] == b"\x89PNG\r\n\x1a\n" and head[24] == 16        # Pillow would cut 16 bit to 8
        if deep:
            import imagecodecs
            a = imagecodecs.png_decode(path.read_bytes())
            orientation = img.getexif().get(274, 1)
            if a.ndim == 2:
                a, icc = a[..., None].repeat(3, 2), None
            elif a.shape[2] == 2:
                a, icc = np.dstack([a[..., :1].repeat(3, 2), a[..., 1:]]), None
            return a, icc, orientation
        tags = img.tag_v2 if img.format == "TIFF" else {}
        if max(np.atleast_1d(tags.get(258, 8))) == 16 and tags.get(262) in (1, 2):         # grey or RGB
            a = _deep_tiff(path, tags)
            return a, icc if tags.get(262) == 2 else None, img.getexif().get(274, 1)
        img.load()                                                   # Pillow turns a TIFF upright here itself
        orientation = img.getexif().get(274, 1)
        alpha = img.mode in ("RGBA", "RGBa", "LA", "PA") or "transparency" in img.info
        if img.mode == "CMYK" and icc:
            img = ImageCms.profileToProfile(img, ImageCms.ImageCmsProfile(io.BytesIO(icc)),
                                            ImageCms.createProfile("sRGB"), outputMode="RGB")
            icc = None
        if img.mode.startswith(("L", "I", "1")) or img.mode == "CMYK":
            icc = None                                  # a grey or CMYK profile does not describe RGB values
        if img.mode.startswith(("I", "F")):
            a = np.asarray(img)
            a = (a if a.max() > 255 else a * 257).astype(np.uint16)
            return a[..., None].repeat(3, 2), icc, orientation
        return np.asarray(img.convert("RGBA" if alpha else "RGB")), icc, orientation


def _linear(a, icc, adobe):
    """(uint16 linear RGB, 3x3 linear RGB -> XYZ D65) of the stored values, transparency over white."""
    top = np.iinfo(a.dtype).max
    if a.shape[2] == 4:
        alpha = a[..., 3:].astype(np.float32) / top
        a = np.round(a[..., :3] * alpha + top * (1 - alpha)).astype(a.dtype)
    matrix = curves = None
    if icc:
        try:
            matrix, curves = matrix_profile(icc)
        except (ValueError, IndexError, KeyError) as e:
            log.info("profile converted to sRGB (%s)", e)
            try:
                from PIL import Image, ImageCms
                eight = a if a.dtype == np.uint8 else (a >> 8).astype(np.uint8)
                a = np.asarray(ImageCms.profileToProfile(
                    Image.fromarray(np.ascontiguousarray(eight[..., :3]), "RGB"),
                    ImageCms.ImageCmsProfile(io.BytesIO(icc)), ImageCms.createProfile("sRGB"), outputMode="RGB"))
                top = 255
            except Exception as e:                          # a broken profile: the values are taken as sRGB
                log.warning("the colour profile cannot be used: %s", e)
    if matrix is None:
        space = colour.ADOBE if adobe and not icc else colour.SRGB
        matrix = colour.ADOBE_XYZ if space == colour.ADOBE else colour.SRGB_XYZ
        curves = [lambda v, s=space: colour.decode(v, s)] * 3
    values = np.arange(top + 1) / top
    out = np.empty(a.shape[:2] + (3,), np.uint16)
    for k, curve in enumerate(curves):
        lut = np.round(np.clip(curve(values), 0, 1) * 65535).astype(np.uint16)
        out[..., k] = lut[a[..., k]]
    return out, matrix


def load_image(path):
    path = Path(path)
    t0 = time.perf_counter()
    meta_proc = start_metadata(path)
    try:
        a, icc, orientation = _pixels(path)
        meta = finish_metadata(meta_proc)
        meta_proc = None
        rgb, matrix = _linear(_turned(a, orientation), icc, str(meta.get("InteropIndex", "")).startswith("R03"))
    except MemoryError as e:
        raise DecodeError(f"{path.name} is too large to be opened.") from e
    except Exception as e:
        log.warning("%s: %s", path, e)
        raise DecodeError(f"{path.name} cannot be read as a picture ({e}).") from e
    finally:
        finish_metadata(meta_proc)
    rgb = np.ascontiguousarray(rgb)
    h, w = rgb.shape[:2]
    log.info("decoded %s: %dx%d, %.2f s", path.name, w, h, time.perf_counter() - t0)
    return RawData(path, rgb, (0, 0, w, h), 0, np.ones(3), 1.0 / 65535.0, 1.0, np.linalg.inv(matrix), meta,
                   developed=True)
