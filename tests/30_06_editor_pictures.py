# 1.0
"""JPEG, PNG and WebP in the editor, and the metadata panel: without edits a picture comes out as it went in (8 and 16 bit,
transparency, orientation, Adobe RGB), the tone tools keep black and white, graphics card and processor agree, the .sht
has its own name, the export never writes over the photo. Works on drawn pictures and on copies of photos in ~/Pictures."""

import io
import json
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from editor_common import check, finish, idle, pump, qt, temp_folder                        # noqa: E402

import numpy as np                                                                          # noqa: E402
from PIL import Image, ImageCms                                                             # noqa: E402
from PIL.PngImagePlugin import PngInfo                                                      # noqa: E402

from app.editor import accel, colour, decode, export, lens, params, pipeline, recent, sidecar, tuning   # noqa: E402
from app.editor.ui import filmstrip                                                      # noqa: E402

TMP = temp_folder("30_06")


def drawn():
    """600 x 400: all greys, the primaries and soft colours."""
    x = np.linspace(0, 255, 600)
    a = np.zeros((400, 600, 3), np.uint8)
    a[:100] = x[None, :, None]
    for k, col in enumerate(((255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255), (0, 0, 0), (200, 150, 100))):
        a[100:300, k * 100:(k + 1) * 100] = col
    a[300:] = np.dstack([np.tile(x, (100, 1)), np.tile(x[::-1], (100, 1)), np.full((100, 600), 90)])
    return a


def renderer(path, backend, db):
    raw = decode.load(path)
    return pipeline.Renderer(backend, pipeline.Picture(raw, backend.prepare(raw), db, tuning.load()))


def untouched():
    edits = params.defaults(False, False)
    return edits


def off(out, expected):
    return int(np.abs(out[..., :3].astype(np.int32) - expected.astype(np.int32)).max())


def main():
    qt()
    a = drawn()
    Image.fromarray(a).save(TMP / "d.png")
    Image.fromarray(a).save(TMP / "d.webp", lossless=True)
    Image.fromarray(a).save(TMP / "d.jpg", quality=100, subsampling=0)
    import imagecodecs
    deep = (a.astype(np.uint16) * 257)
    deep[:100, :, :] = np.linspace(0, 65535, 600).astype(np.uint16)[None, :, None]
    (TMP / "deep.png").write_bytes(imagecodecs.png_encode(deep))
    rgba = np.dstack([a, np.full(a.shape[:2], 255, np.uint8)])
    rgba[:50, :50, 3] = 0
    Image.fromarray(rgba, "RGBA").save(TMP / "alpha.png")
    exif = Image.Exif()
    exif[274] = 6                                           # to be turned a quarter clockwise
    exif[271], exif[272] = "Drawn", "By the test"
    Image.fromarray(a).save(TMP / "turned.jpg", quality=100, subsampling=0, exif=exif)
    Image.fromarray(a).save(TMP / "adobe.png", icc_profile=colour.icc_profile(colour.ADOBE))
    Image.fromarray(a).convert("L").save(TMP / "grey.png")
    Image.fromarray(a).convert("CMYK").save(TMP / "cmyk.jpg", quality=95)
    Image.fromarray(a).convert("P", palette=Image.Palette.ADAPTIVE).save(TMP / "palette.png")

    backend, db = accel.create(), lens.LensDB()
    cpu = accel.create("cpu")
    print("renders on the", backend.description)

    print("\n== without edits: out as in")
    for name, kind in (("d.png", "PNG"), ("d.webp", "WebP")):
        out = renderer(TMP / name, backend, db).render(untouched())
        check(f"{kind}: the same pixels (at most {off(out, a)} of 255)", off(out, a) <= 1, str(off(out, a)))
    out = renderer(TMP / "d.jpg", backend, db).render(untouched())
    stored = np.asarray(Image.open(TMP / "d.jpg").convert("RGB"))
    check(f"JPEG: the same pixels (at most {off(out, stored)} of 255)", off(out, stored) <= 1)
    r = renderer(TMP / "deep.png", backend, db)
    out = r.render(untouched(), bits=16)
    check(f"16 bit PNG keeps 16 bit (at most {off(out, deep)} of 65535)", off(out, deep) <= 200
          and len(np.unique(out[50, :, 0])) > 500, f"{off(out, deep)} {len(np.unique(out[50, :, 0]))}")
    out = renderer(TMP / "alpha.png", backend, db).render(untouched())
    check("transparent parts are white", (out[:50, :50, :3] == 255).all() and (out[..., 3] == 255).all())
    out = renderer(TMP / "turned.jpg", backend, db).render(untouched())
    stored = np.rot90(np.asarray(Image.open(TMP / "turned.jpg").convert("RGB")), -1)
    check("a JPEG with an orientation stands upright", out.shape[:2] == (600, 400) and off(out, stored) <= 1,
          str(out.shape))
    out = renderer(TMP / "adobe.png", backend, db).render(untouched(), space=colour.ADOBE)
    check(f"Adobe RGB profile: exported as Adobe RGB it has the same values (at most {off(out, a)})", off(out, a) <= 2)
    srgb = renderer(TMP / "adobe.png", backend, db).render(untouched())
    to = ImageCms.buildTransform(ImageCms.ImageCmsProfile(io.BytesIO(colour.icc_profile(colour.ADOBE))),
                                 ImageCms.ImageCmsProfile(io.BytesIO(colour.icc_profile(colour.SRGB))), "RGB", "RGB")
    want = np.asarray(ImageCms.applyTransform(Image.fromarray(a), to))
    inside = ((want > 0) & (want < 255)).all(axis=2)        # sRGB cannot show the rest; it is brought in gently
    d = np.abs(srgb[..., :3].astype(int) - want.astype(int))[inside]
    check(f"... and on the screen the colours of that profile (mean {d.mean():.2f})", inside.sum() > 20000
          and d.mean() < 1.0 and d.max() <= 3, f"{inside.sum()} {d.mean()} {d.max()}")
    for name in ("grey.png", "cmyk.jpg", "palette.png"):
        out = renderer(TMP / name, backend, db).render(untouched())
        check(f"{name} opens", out.shape == (400, 600, 4))

    print("\n== TIFF")
    def jpg_like(out, want):
        return off(out, want) <= 1
    Image.fromarray(a).save(TMP / "d.tif")
    Image.fromarray(a).save(TMP / "zip.tiff", compression="tiff_adobe_deflate")
    for name in ("d.tif", "zip.tiff"):
        out = renderer(TMP / name, backend, db).render(untouched())
        check(f"{name}, 8 bit: the same pixels (at most {off(out, a)} of 255)", off(out, a) <= 1, str(off(out, a)))
    for name, data in (("deep.tif", export.tiff_bytes(deep, colour.icc_profile(colour.SRGB), 300)),
                       ("deepzip.tif", imagecodecs.tiff_encode(deep, compression="deflate", predictor=True))):
        (TMP / name).write_bytes(data)
        out = renderer(TMP / name, backend, db).render(untouched(), bits=16)
        check(f"{name} keeps 16 bit (at most {off(out, deep)} of 65535)", off(out, deep) <= 200
              and len(np.unique(out[50, :, 0])) > 500, f"{off(out, deep)} {len(np.unique(out[50, :, 0]))}")
    for name, pixels in (("turned8.tif", a), ("turned16.tif", deep)):
        (TMP / name).write_bytes(export.tiff_bytes(pixels, colour.icc_profile(colour.SRGB), 300))
        subprocess.run(["exiftool", "-q", "-overwrite_original", "-Orientation#=6", str(TMP / name)], check=True)
        out = renderer(TMP / name, backend, db).render(untouched())
        want = np.rot90(a if pixels is a else (deep >> 8).astype(np.uint8), -1)
        check(f"{name} with an orientation stands upright", out.shape[:2] == (600, 400) and off(out, want) <= 2,
              f"{out.shape} {off(out, want) if out.shape[:2] == want.shape[:2] else ''}")
    (TMP / "adobe.tif").write_bytes(export.tiff_bytes(a, colour.icc_profile(colour.ADOBE), 300))
    out = renderer(TMP / "adobe.tif", backend, db).render(untouched(), space=colour.ADOBE)
    check(f"a TIFF's own profile is used (at most {off(out, a)})", off(out, a) <= 2)
    Image.fromarray(a).convert("CMYK").save(TMP / "cmyk.tif")
    Image.fromarray(a).convert("L").save(TMP / "grey.tif")
    (TMP / "grey16.tif").write_bytes(imagecodecs.tiff_encode(deep[..., 0]))
    Image.fromarray(rgba, "RGBA").save(TMP / "alpha.tif")
    for name in ("cmyk.tif", "grey.tif", "grey16.tif", "alpha.tif"):
        out = renderer(TMP / name, backend, db).render(untouched())
        check(f"{name} opens", out.shape == (400, 600, 4))
    check("transparent parts of a TIFF are white",
          (renderer(TMP / "alpha.tif", backend, db).render(untouched())[:50, :50, :3] == 255).all())
    for name in ("d.tif", "deep.tif", "turned16.tif"):
        image = filmstrip.thumbnail(TMP / name)
        check(f"film strip: a picture for {name}", image is not None and not image.isNull()
              and (image.height() > image.width()) == name.startswith("turned"),
              "none" if image is None else f"{image.width()} x {image.height()}")
    check("the edit file of a TIFF keeps its ending",
          sidecar.path_for(TMP / "d.tif").name == "d.tif.sht")

    print("\n== the tools on a finished picture")
    r = renderer(TMP / "d.png", backend, db)
    temp, tint = r.picture.as_shot
    check(f"white balance as shot reads as daylight ({temp:.0f} K, tint {tint:.0f})", 6000 < temp < 7000)
    e = untouched()
    e["contrast"] = 100
    out = r.render(e)
    ramp = out[50, :, 0].astype(int)
    check("contrast +100 keeps white white and black black, without cutting the lights off",
          ramp[0] == 0 and ramp[-1] == 255 and (ramp == 255).sum() < 12 and (np.diff(ramp) >= 0).all(),
          f"{ramp[0]} {ramp[-1]} {(ramp == 255).sum()}")
    e.update(exposure=0.4, black=30, clarity=40, structure=40, wb={"mode": "custom", "temp": 5000.0, "tint": 5.0})
    gpu = r.render(e)
    other = renderer(TMP / "d.png", cpu, db).render(e)
    check(f"CPU and GPU give the same picture (max {off(other, gpu[..., :3])})", off(other, gpu[..., :3]) <= 2)

    print("\n== the .sht and the export")
    check("photo.jpg has photo.jpg.sht, photo.CR3 keeps photo.sht",
          sidecar.path_for(TMP / "photo.jpg").name == "photo.jpg.sht"
          and sidecar.path_for(TMP / "photo.CR3").name == "photo.sht")
    shutil.copy(TMP / "d.jpg", TMP / "pair.jpg")
    (TMP / "pair.CR3").write_bytes(b"x")
    check("... each .sht finds its own photo",
          sidecar.find_raw(TMP / "pair.jpg.sht", {}).name == "pair.jpg"
          and sidecar.find_raw(TMP / "pair.sht", {}).name == "pair.CR3")

    from app.editor.ui import dialogs
    from app.editor.ui.editor_view import EditorView
    from app.settings import load

    settings = load(TMP / "cfg" / "settings.json")
    settings.destination = TMP
    view = EditorView(settings)
    view.resize(1800, 1100)
    view.show()

    def open_(path):
        view.open_file(path)
        pump(lambda: view.picture is not None or view.centre.currentIndex() == 1, 60)
        idle(view, 0.4)
        pump(lambda: view.metadata._process is None, 20)

    def shown():
        return {name: dict(rows) for name, rows in view.metadata.parts}

    info = PngInfo()
    info.add_text("parameters", "a long prompt " * 20 + "x" * 200)
    info.add_text("Title", "A drawn <picture> & more")
    Image.fromarray(a).save(TMP / "told.png", pnginfo=info)
    open_(TMP / "told.png")
    check("the editor opens a PNG; no frame, no lens correction", view.picture is not None
          and not view.work["frame"]["on"] and not view.work["lens"]["on"])
    data = shown()
    check("metadata: the summary and the file's own text", data["Photo"]["File"] == "told.png"
          and data["Photo"]["Image size"] == "600x400" and data["Photo"]["Title"] == "A drawn <picture> & more"
          and any("Parameters" in rows for rows in data.values()), str(data.get("Photo")))
    check("... shown as text, and no wider than the panel", "A drawn <picture> & more" in
          view.metadata.view.toPlainText().replace("​", "")
          and view.metadata.view.horizontalScrollBar().maximum() == 0,
          str(view.metadata.view.horizontalScrollBar().maximum()))
    view.grab().save(str(TMP / "png.png"))

    open_(TMP / "turned.jpg")
    check("metadata of a JPEG: camera", shown()["Photo"]["Make"] == "Drawn"
          and shown()["Photo"]["Camera"] == "By the test")

    open_(TMP / "d.jpg")
    before = (TMP / "d.jpg").read_bytes()
    view.apply("exposure", None, lambda e: e.update(exposure=0.5))
    view.save()
    check("saving writes d.jpg.sht", (TMP / "d.jpg.sht").is_file())
    check("Open recent names it", recent.shown(TMP / "d.jpg").name == "d.jpg.sht")
    view.export_panel.options.update(folder=str(TMP), format="jpeg")
    view.ask_overwrite = lambda names: "overwrite"
    view.export_now()
    pump(lambda: view.exporter is None, 60)
    check("exporting into the photo's own folder never writes over the photo",
          (TMP / "d.jpg").read_bytes() == before and (TMP / "d_2.jpg").is_file())
    open_(TMP / "d.jpg.sht")
    check("the .sht opens the JPEG with its edits", view.path == TMP / "d.jpg" and view.work["exposure"] == 0.5)
    print("\n== Save As")
    view.ask_overwrite = lambda names: "overwrite"
    first = (TMP / "d.jpg.sht").read_bytes()
    view.apply("contrast", None, lambda e: e.update(contrast=20))
    check("Ctrl+Shift+S is Save As", view.act_save_as.shortcut().toString() == "Ctrl+Shift+S"
          and view.act_save_as.isEnabled())
    view.ask_save_as = lambda: None
    check("cancelled: nothing is written", not view.save_as() and view.sht_path == TMP / "d.jpg.sht")
    view.ask_save_as = lambda: str(TMP / "d warmer")
    view.save_as()
    check("Save As writes the new .sht and leaves the first one alone",
          (TMP / "d warmer.sht").is_file() and (TMP / "d.jpg.sht").read_bytes() == first and not view.is_dirty())
    check("the title and the status bar name it", view.title() == "Shoot editor: d warmer.sht"
          and view.status.file.text().startswith("d warmer.sht (d.jpg)"), view.status.file.text())
    view.apply("contrast", None, lambda e: e.update(contrast=30))
    view.save()
    check("Ctrl+S now writes the new one", json.loads((TMP / "d warmer.sht").read_text())["edits"]["contrast"] == 30
          and (TMP / "d.jpg.sht").read_bytes() == first)
    view.export_panel.options.update(folder=str(TMP / "out"), format="jpeg")
    view.export_now()
    pump(lambda: view.exporter is None, 60)
    check("its export carries its name", (TMP / "out" / "d warmer.jpg").is_file(),
          str(sorted(p.name for p in (TMP / "out").iterdir())))
    open_(TMP / "d.jpg")
    check("the photo itself still opens its first edits", view.work["contrast"] == 0)
    open_(TMP / "d warmer.sht")
    check("the new .sht opens the photo with its own", view.path == TMP / "d.jpg" and view.work["contrast"] == 30,
          view.error_label.text())
    check("Open recent lists it under its name", recent.shown(recent.load(view.recent_path())[0]).name
          == "d warmer.sht")
    (TMP / "moved").mkdir()
    shutil.copy(TMP / "d warmer.sht", TMP / "moved")
    shutil.copy(TMP / "d.jpg", TMP / "moved")
    check("moved together with the photo it still finds it",
          sidecar.find_raw(TMP / "moved" / "d warmer.sht", sidecar.read(TMP / "moved" / "d warmer.sht"))
          == TMP / "moved" / "d.jpg")

    (TMP / "broken.jpg").write_bytes(b"not a picture")
    view.save()
    open_(TMP / "broken.jpg")
    check("a broken file is reported", view.picture is None and "cannot be read" in view.error_label.text(),
          view.error_label.text())
    check("the Open dialog offers the new kinds", all(s in sidecar.file_filter() for s in ("*.jpg", "*.PNG", "*.webp")))

    print("\n== photos from ~/Pictures (copies)")
    done = 0
    pictures = Path.home() / "Pictures"
    for suffix in (".jpg", ".png", ".webp"):
        found = sorted((p for p in pictures.rglob("*") if p.suffix.lower() == suffix), key=lambda p: p.stat().st_size)
        for p in found[:1] + found[-1:] if len(found) > 1 else found:
            copy_ = TMP / f"real{done}{suffix}"
            shutil.copy2(p, copy_)
            open_(copy_)
            done += 1
            check(f"{suffix} of {p.stat().st_size // 1000} kB opens, with metadata",
                  view.picture is not None and bool(view.metadata.parts), view.error_label.text())
            view.grab().save(str(TMP / f"real{done}{suffix}.screen.png"))
    view.shutdown()
    print(f"files in {TMP}")


main()
finish()
