# 1.0
"""Editor pictures on real photos: the lens profiles, the same picture on screen, in the export and on the CPU, the
export formats with their profile, resolution and camera data, Adobe RGB, and the Instagram copies.

    .venv/bin/python -I tests/30_02_editor_export.py [folder to keep the exported files in]
"""

import io
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from editor_common import R5, R50, check, finish, raw_copy, temp_folder          # noqa: E402

import cv2                                                                       # noqa: E402
import imagecodecs                                                               # noqa: E402
import numpy as np                                                               # noqa: E402
from PIL import Image, ImageCms, JpegImagePlugin                                 # noqa: E402

from app.editor import accel, colour, decode, export, geometry, lens, params, pipeline, tuning   # noqa: E402

Image.MAX_IMAGE_PIXELS = None
TMP = Path(sys.argv[1]) if len(sys.argv) > 1 else temp_folder("30_02")


def open_photo(path, backend, db):
    raw = decode.load(path)
    picture = pipeline.Picture(raw, backend.prepare(raw), db, tuning.load())
    return pipeline.Renderer(backend, picture)


def mean_diff(a, b):
    d = np.abs(a[..., :3].astype(np.int32) - b[..., :3].astype(np.int32))
    return float(d.mean()), float(np.percentile(d, 99)), int(d.max())


def lenses(r, r50):
    print("\n== lens correction")
    info = r.picture.lens_info(params.LENS_DEFAULT)
    check(f"R5 Mark II: the lens is found ({info.description})", info.lens is not None and "35mm" in info.lens.model)
    info50 = r50.picture.lens_info(params.LENS_DEFAULT)
    check(f"R50: the lens is found ({info50.description})", info50.lens is not None and "24-105" in info50.lens.model)

    def shot(**lens_settings):
        e = params.defaults(frame_on=False)
        e["lens"].update(lens_settings)
        return r.render(e, z=0.2)

    on, off = shot(), shot(on=False)
    check("on and off differ (distortion, vignetting)", mean_diff(on, off)[0] > 0.5, str(mean_diff(on, off)))
    zero = shot(distortion_amount=0, vignetting_amount=0, tca=False)
    check("both amounts at 0: the same as off", mean_diff(zero, off)[0] < 0.05, str(mean_diff(zero, off)))
    check("vignetting at 200 % is brighter in the corner than at 100 %",
          shot(vignetting_amount=200)[2:30, 2:30, 1].mean() > on[2:30, 2:30, 1].mean() + 1)
    check("distortion switched off alone changes the picture", mean_diff(shot(distortion=False), on)[0] > 0.3)
    other = shot(profile={"maker": "Canon", "model": "Canon RF 24-105mm F4-7.1 IS STM"})
    check("another profile chosen by hand: another result", mean_diff(other, on)[0] > 0.3, str(mean_diff(other, on)))

    meta = dict(r50.picture.raw.meta, LensModel="Helios 44-2 58mm")
    info = lens.LensInfo(r.picture.lensdb, meta)
    check("a lens without a profile says so by name", info.lens is None and info.description ==
          "No profile for Helios 44-2 58mm", info.description)
    plain = lens.build_grid(info, 800, 600, dict(params.LENS_DEFAULT))
    manual = lens.build_grid(info, 800, 600, dict(params.LENS_DEFAULT, manual=50))
    check("... and offers the manual slider", plain is None and manual is not None)


def same_everywhere(r, cpu):
    print("\n== screen, export, CPU")
    e = params.defaults()
    e.update(exposure=0.3, red=0.25, blue=-0.3, black=-60, contrast=25, clarity=35, structure=30, wb={"mode": "custom", "temp": 4800.0, "tint": 10.0})
    e["crop"]["rect"] = [0.1, 0.05, 0.92, 0.9]
    e["perspective"]["corners"][1] = {"p": [0.9, 0.08], "d": [0.93, 0.05]}
    full = r.render_full(e, colour.SRGB, 8, False)
    for z in (0.25, 1.0):
        if z == 1.0:
            view = r.render(e, z=1.0, rect=(2000, 1500, 1600, 1000))
            m, p99, top = mean_diff(view, full[1500:2500, 2000:3600])
            check(f"at 100 % the screen shows the export's pixels (mean {m:.3f}, max {top})", top <= 2, f"{m} {p99} {top}")
        else:
            view = r.render(e, z=z)
            small = cv2.resize(full[..., :3], None, fx=z, fy=z, interpolation=cv2.INTER_AREA)     # exactly the scale z
            m, p99, _ = mean_diff(view, small[:view.shape[0], :view.shape[1]])
            check(f"at Fit the screen matches the export reduced (mean {m:.2f}, 99 % within {p99:.0f} of 255)",
                  m < 2.0 and p99 < 12, f"{m} {p99}")
    if r.backend.name == "gpu":
        other = cpu.render(e, z=0.25)
        m, p99, top = mean_diff(other, r.render(e, z=0.25))
        check(f"CPU and GPU give the same picture (mean {m:.4f}, max {top} of 255)", top <= 2, f"{m} {p99} {top}")
        other = cpu.render(e, z=1.0, rect=(3000, 2000, 900, 700), bits=16)
        d = np.abs(other.astype(np.int32) - r.render(e, z=1.0, rect=(3000, 2000, 900, 700), bits=16)
                   .astype(np.int32))
        check(f"... also in 16 bit (max {d.max()} of 65535)", d.max() <= 400, str(d.max()))
    else:
        check("a GPU for the comparison", False, r.backend.description)


def tags(path):
    out = subprocess.run(["exiftool", "-j", "-n", str(path)], capture_output=True, text=True).stdout
    return json.loads(out)[0]


def run(r, e, raw, **options):
    opts = export.clean_options(dict({"folder": str(TMP / "out")}, **options))
    result = export.run(r, e, raw, opts, ig_background="#303030")
    return result, result.files[0]


def formats(r, raw):
    print("\n== export")
    e = params.defaults()
    e["scale"].update(width_mm=200.0, ppi=300.0)
    geo = r.geometry(e)
    size = geo.framed_size
    source = tags(raw)

    _, jpg = run(r, e, raw)
    im = Image.open(jpg)
    check("JPEG: size with frame, 4:4:4, profile, 300 ppi", im.size == size and jpg.suffix == ".jpg"
          and JpegImagePlugin.get_sampling(im) == 0 and "Shoot" in ImageCms.getProfileDescription(
              ImageCms.ImageCmsProfile(io.BytesIO(im.info["icc_profile"]))) and round(im.info["dpi"][0]) == 300,
          f"{im.size} {size} {im.info.get('dpi')}")
    pixels = np.asarray(im)
    check("the frame is white and as wide as set", (pixels[: geo.frame_px - 4, ::97] >= 254).all()
          and (pixels[::97, -(geo.frame_px - 4):] >= 254).all() and pixels[geo.frame_px + 30, geo.frame_px + 30, 0] < 200)
    t = tags(jpg)
    keep = ("Make", "Model", "LensModel", "DateTimeOriginal", "ExposureTime", "FNumber", "ISO")
    check("camera, lens, date and exposure copied from the RAW", all(str(t.get(k)) == str(source.get(k)) for k in keep),
          str({k: (t.get(k), source.get(k)) for k in keep if str(t.get(k)) != str(source.get(k))}))
    check("orientation normal, resolution in the metadata", t.get("Orientation") == 1 and t.get("XResolution") == 300,
          f"{t.get('Orientation')} {t.get('XResolution')}")

    _, png8 = run(r, e, raw, format="png8")
    im = Image.open(png8)
    check("PNG 8: profile, resolution, size", im.mode == "RGB" and im.size == size and im.info.get("icc_profile")
          and round(im.info["dpi"][0]) == 300, f"{im.mode} {im.size} {im.info.get('dpi')}")
    _, png16 = run(r, e, raw, format="png16", folder=str(TMP / "out16"))
    deep = imagecodecs.png_decode(png16.read_bytes())
    im = Image.open(png16)
    check("PNG 16: true 16 bit, profile, resolution", deep.dtype == np.uint16 and deep.shape[:2] == size[::-1]
          and len(np.unique(deep[::7, ::7])) > 4000 and im.info.get("icc_profile") and round(im.info["dpi"][0]) == 300,
          f"{deep.dtype} {deep.shape} {len(np.unique(deep[::7, ::7]))}")
    for fmt, png, kind in (("tiff8", png8, np.uint8), ("tiff16", png16, np.uint16)):
        _, tif = run(r, e, raw, format=fmt, folder=str(TMP / fmt))
        a = imagecodecs.tiff_decode(tif.read_bytes())
        im = Image.open(tif)
        t = tags(tif)
        check(f"{export.FORMAT_NAMES[fmt]}: the PNG's pixels, profile, 300 ppi, camera data", tif.suffix == ".tif"
              and a.dtype == kind and np.array_equal(a, imagecodecs.png_decode(png.read_bytes()))
              and "Shoot" in ImageCms.getProfileDescription(ImageCms.ImageCmsProfile(io.BytesIO(im.info["icc_profile"])))
              and t.get("XResolution") == 300 and all(str(t.get(k)) == str(source.get(k)) for k in keep),
              f"{tif.name} {a.dtype} {a.shape} {t.get('XResolution')}")
    result, _ = run(r, e, raw, format="tiff16", ig=True, folder=str(TMP / "tif_ig"))
    names = [f.name for f in result.files]
    check("TIFF with Instagram copies: the copies are JPEG", names == [f"{raw.stem}.tif", f"{raw.stem}_ig_9x16.jpg",
          f"{raw.stem}_ig_1x1.jpg"] and Image.open(result.files[1]).format == "JPEG", str(names))
    check("Keep both: the next free number for every file", export.free_number(raw, export.clean_options(
          {"folder": str(TMP / "out")})) == 2 and export.targets(raw, export.clean_options(
          {"folder": str(TMP / "out"), "ig": True}), 2)[1][1].name.endswith("_2_ig_9x16.jpg"))
    check("the default folder is \"export\" next to the RAW", export.folder_for(raw, export.OPTIONS) ==
          raw.parent / "export")
    check("no temporary files left", not list((TMP / "out").glob(".*")))

    # Adobe RGB: other numbers, the same colours
    s = np.asarray(Image.open(run(r, e, raw, format="png8", folder=str(TMP / "srgb"))[1]))   # PNG: no JPEG noise
    a_im = Image.open(run(r, e, raw, format="png8", space="adobe", folder=str(TMP / "adobe"))[1])
    a = np.asarray(a_im)
    back = ImageCms.profileToProfile(a_im, ImageCms.ImageCmsProfile(io.BytesIO(a_im.info["icc_profile"])),
                                     ImageCms.createProfile("sRGB"), renderingIntent=1, outputMode="RGB")
    inside = (s.min(axis=2) > 12) & (s.max(axis=2) < 243)
    d = np.abs(np.asarray(back).astype(np.int32) - s.astype(np.int32))[inside]
    check(f"Adobe RGB: different numbers, the same colours through its profile (mean {d.mean():.2f} of 255)",
          np.abs(a.astype(int) - s.astype(int)).mean() > 2 and d.mean() < 1.5 and np.percentile(d, 99.5) <= 5,
          f"{d.mean()} {np.percentile(d, 99.5)}")


def instagram(r, raw):
    print("\n== Instagram copies")
    e = params.defaults()
    geo = r.geometry(e)
    fw, fh = geo.framed_size
    result, main = run(r, e, raw, ig=True, format="png16", space="adobe", folder=str(TMP / "ig"))
    names = [f.name for f in result.files]
    check("main file and the two copies, named after the RAW", names == [f"{raw.stem}.png", f"{raw.stem}_ig_9x16.png",
          f"{raw.stem}_ig_1x1.png"], str(names))
    for path, (W, H) in zip(result.files[1:], ((1080, 1920), (1080, 1080))):
        im = Image.open(path)
        a = np.asarray(im.convert("RGB"))
        k = min(W / fw, H / fh)
        tw, th = round(fw * k), round(fh * k)
        x, y = (W - tw) // 2, (H - th) // 2
        border = np.ones((H, W), bool)
        border[y:y + th, x:x + tw] = False
        icc = ImageCms.getProfileDescription(ImageCms.ImageCmsProfile(io.BytesIO(im.info["icc_profile"])))
        check(f"{W} x {H}: 8 bit, sRGB, background 48, the whole framed picture touching two edges",
              im.size == (W, H) and imagecodecs.png_decode(path.read_bytes()).dtype == np.uint8 and "sRGB" in icc
              and (a[border] == 48).all() and (tw == W or th == H)
              and (a[y + 2, x + 2] > 240).all() and (a[y + th - 3, x + tw - 3] > 240).all(),
              f"{im.size} {icc} {tw}x{th} {a[y + 2, x + 2]}")

    e["frame"]["color"] = "#c02020"
    e["perspective"]["corners"][0] = {"p": [0.03, 0.04], "d": [0.09, 0.11]}
    result, main = run(r, e, raw, folder=str(TMP / "blank"), format="png8")
    a = np.asarray(Image.open(main))
    f = r.geometry(e).frame_px
    check("places without picture are filled with the frame colour, and the export says so",
          result.blank and tuple(a[f + 3, f + 3]) == (192, 32, 32), f"{result.blank} {a[f + 3, f + 3]}")


if __name__ == "__main__":
    db = lens.LensDB()
    backend = accel.create()
    print("renders on the", backend.description)
    raw = raw_copy(TMP, R5)
    r = open_photo(raw, backend, db)
    r50 = open_photo(raw_copy(TMP, R50), backend, db)
    before = raw.read_bytes()
    lenses(r, r50)
    cpu = accel.create("cpu")
    same_everywhere(r, pipeline.Renderer(cpu, pipeline.Picture(r.picture.raw if r.picture.raw.rgb is not None
                    else decode.load(raw), cpu.prepare(decode.load(raw)), db, tuning.load())))
    formats(r, raw)
    instagram(r, raw)
    check("the RAW file is byte for byte unchanged", raw.read_bytes() == before)
    print("files in", TMP)
    finish()
