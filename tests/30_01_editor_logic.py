# 1.0
"""Editor without a window: units and Scale, the real size, history, the .sht file, and the geometry on a drawn picture
(perspective exact within 1 pixel, one resampling only, crop / rotate / frame sizes).

    .venv/bin/python -I tests/30_01_editor_logic.py
"""

import runpy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from editor_common import check, finish, temp_folder                    # noqa: E402

import cv2                                                              # noqa: E402
import numpy as np                                                      # noqa: E402

from app.editor import accel, colour, decode, geometry, history, lens, params, pipeline, sidecar, tuning, units  # noqa


def units_and_scale():
    print("\n== units and Scale")
    for unit in units.LENGTH_UNITS:
        for mm in (0.5, 20.0, 600.0, 1234.5):
            back = units.to_mm(units.from_mm(mm, unit, 300), unit, 300)
            if abs(back - mm) > 1e-9:
                check(f"there and back in {unit}", False, f"{mm} -> {back}")
    check("every length unit converts there and back exactly; ppcm too",
          abs(units.ppi_from(units.ppi_to(300, "ppcm"), "ppcm") - 300) < 1e-9)
    e = params.defaults()
    e["frame"]["inside"] = False
    e["scale"].update(width_mm=600.0, height_mm=800.0, ppi=300.0)
    g = geometry.Geometry(3000, 4000, e)
    check("600 x 800 mm at 300 ppi = 7087 x 9449 px", (g.out_w, g.out_h) == (7087, 9449), f"{g.out_w}x{g.out_h}")
    check("frame 20 mm at 300 ppi = 236 px on every side", g.frame_px == 236 and g.framed_size == (7559, 9921))
    e["scale"].update(height_mm=None)
    g = geometry.Geometry(3000, 2000, e)
    check("linked: the height follows the picture's shape", (g.out_w, g.out_h) == (7087, 4724), f"{g.out_w}x{g.out_h}")
    e["scale"].update(height_mm=800.0, linked=False)
    g = geometry.Geometry(3000, 2000, e)
    check("unlinked: width and height as typed (stretched)", (g.out_w, g.out_h) == (7087, 9449))
    e["scale"].update(resample=False, height_mm=None, linked=True)
    g = geometry.Geometry(3000, 2000, e)
    check("resample off: the pixels stay, the resolution follows", (g.out_w, g.out_h) == (3000, 2000)
          and abs(g.ppi - 127.0) < 0.01, f"{g.out_w}x{g.out_h} {g.ppi}")
    paper = params.defaults()                                   # the frame inside the size: 380 x 565 mm with 20 mm
    paper["scale"].update(width_mm=380.0, height_mm=565.0, linked=False, ppi=300.0)
    g = geometry.Geometry(3000, 4000, paper)
    check("frame inside: the whole is the typed size", all(abs(px / 300 * 25.4 - mm) < 0.2 for px, mm in
          zip(g.framed_size, (380, 565))) and g.size == g.framed_size, str(g.framed_size))
    paper["scale"].update(resample=False, height_mm=None, linked=True)
    g = geometry.Geometry(3000, 4000, paper)
    check("frame inside, resample off: the photo's pixels, the whole is 380 mm", (g.out_w, g.out_h) == (3000, 4000)
          and abs(g.framed_size[0] / g.ppi * 25.4 - 380) < 0.2, f"{g.framed_size} {g.ppi}")
    g = geometry.Geometry(3000, 4000, params.defaults())
    for w, h in ((3000, 4000), (4000, 3000), (2000, 2000)):
        g = geometry.Geometry(w, h, params.defaults())
        fw, fh = g.framed_size
        check(f"frame inside, no size typed, {w} x {h}: the whole stays within it", fw <= w + 1 and fh <= h + 1
              and (abs(fw - w) <= 1 or abs(fh - h) <= 1) and abs(g.out_w / g.out_h - w / h) < 0.001, f"{fw}x{fh}")
    old = params.clean({"frame": {"on": True, "width_mm": 20.0, "color": "#ffffff"}})
    check("an edit file from before keeps the frame outside", old["frame"]["inside"] is False)
    check("no scaling: the pixels and the default resolution", geometry.scaled_size(3000, 2000, params.SCALE_DEFAULT,
          300.0) == (3000, 2000, 300.0))
    pers = dict(params.PERSPECTIVE_DEFAULT, guides_h=[0.1, 0.9], guides_v=[0.2, 0.8], real_size=[600, 800])
    for W, H in ((8192, 5464), (5464, 8192)):
        p = geometry.apply_real_size(pers, W, H)
        r = geometry.guide_rect(p)
        ratio = (r[2] - r[0]) * W / ((r[3] - r[1]) * H)
        check(f"real size keeps the guides at the artwork's shape ({W} x {H})", abs(ratio - 0.75) < 1e-3
              and 0 <= r[1] and r[3] <= 1, f"{ratio} {r}")


def history_and_cleaning():
    print("\n== history")
    base = params.defaults()
    h = history.History(base)
    e = h.edits
    e["exposure"] = 0.2
    h.add("exposure", "Exposure +0.20 EV", e)
    e["exposure"] = 0.35
    h.add("exposure", "Exposure +0.35 EV", e)
    check("two changes to one tool are one step with the last value",
          [s["label"] for s in h.steps] == ["Original", "Exposure +0.35 EV"] and h.edits["exposure"] == 0.35)
    e["contrast"] = 10
    h.add("contrast", "Contrast +10", e)
    check("undo, redo, go to a step", h.undo() and h.edits["contrast"] == 0 and h.redo() and h.edits["contrast"] == 10
          and h.go(0) and h.edits == base and not h.undo())
    e2 = h.edits
    e2["clarity"] = 5
    h.add("clarity", "Clarity +5", e2)
    check("a change from an earlier step removes the later ones", [s["label"] for s in h.steps] ==
          ["Original", "Clarity +5"] and not h.can_redo())
    again = history.History.from_json(h.to_json(), h.edits, base)
    check("the history survives saving and loading", again.steps == h.steps and again.index == h.index)
    broken = history.History.from_json({"steps": "x"}, h.edits, base)
    check("a damaged history: Original and the current edits", len(broken.steps) == 2 and broken.edits == h.edits)
    bad = params.clean({"exposure": 99, "contrast": "x", "rotation": 7, "crop": {"rect": [1, 1, 0, 0]}}, base)
    check("unusable values of a .sht fall back to safe ones", bad["exposure"] == 3 and bad["contrast"] == 0
          and bad["rotation"] == 0 and bad["crop"]["rect"] is None)


def sht_files():
    print("\n== the .sht file")
    tmp = temp_folder("30_01")
    raw = tmp / "photo.CR3"
    raw.write_bytes(b"pretend RAW " * 1000)
    before = raw.read_bytes()
    sht = sidecar.path_for(raw)
    base = params.defaults()
    edits = params.clean({"exposure": 0.5, "crop": {"rect": [0.1, 0.1, 0.9, 0.9], "ratio": "free"}}, base)
    h = history.History(base)
    h.add("exposure", "Exposure +0.50 EV", edits)
    data = sidecar.document(sidecar.raw_record(raw, sht), edits, h.to_json(), None)
    sidecar.write(sht, data)
    read = sidecar.read(sht)
    check("written and read back identical", read == data and params.clean(read["edits"], base) == edits)
    check("the fields of the specification", set(read) == {"format", "format_version", "shoot_version", "raw",
          "created", "modified", "edits", "history", "last_export"} and set(read["raw"]) == {"name", "size", "sha256"})
    check("the RAW file is unchanged, no temporary file left", raw.read_bytes() == before
          and sorted(p.name for p in tmp.iterdir()) == ["photo.CR3", "photo.sht"])
    moved = tmp / "elsewhere"
    moved.mkdir()
    sht.rename(moved / "photo.sht")
    check("RAW not next to the .sht and not remembered: not found", sidecar.find_raw(moved / "photo.sht", read) is None)
    record = sidecar.raw_record(raw, moved / "photo.sht")
    check("saved away from the RAW, the .sht remembers where it is",
          sidecar.find_raw(moved / "photo.sht", {"raw": record}) == raw.resolve())
    check("another file has another fingerprint", sidecar.matches(read, raw.stat().st_size, sidecar.fingerprint(raw))
          and not sidecar.matches(read, raw.stat().st_size, "0" * 64))
    for text in ("{ not json", '{"format": "other"}', '{"format": "shoot-edit", "format_version": 9}'):
        sht.write_text(text)
        try:
            sidecar.read(sht)
            check(f"damaged file refused: {text}", False)
        except sidecar.SidecarError as e:
            check(f"damaged file refused with a sentence: {text[:28]}", "cannot be read" in str(e))
    sidecar.write(sht, data, keep_damaged=True)
    check("saving over a damaged file keeps a copy of it", (tmp / "photo.sht.damaged").exists() and sidecar.read(sht))


def fake_raw(rgb):
    H, W = rgb.shape[:2]
    return decode.RawData("drawn.CR3", rgb, (0, 0, W, H), 0, np.ones(3), 1.0 / 65535.0, 1.0,
                          np.linalg.inv(colour.SRGB_XYZ), {})


def crossing(line, level):
    """Where a row of pixels crosses `level`, in continuous coordinates (pixel i has its centre at i + 0.5)."""
    above = line > level
    i = int(np.nonzero(above[1:] != above[:-1])[0][0])
    return i + (level - line[i]) / (line[i + 1] - line[i]) + 0.5


def drawn_geometry():
    print("\n== geometry on a drawn picture")
    W, H = 1600, 1200
    quad = np.array([[300, 210], [1310, 260], [1240, 1010], [360, 930]], np.float64)
    rgb = np.full((H, W, 3), 1500, np.uint16)
    # drawn with 4 x 4 samples per pixel: pixel i covers i to i + 1, as in the editor
    fine = np.zeros((H * 4, W * 4), np.uint8)
    cv2.fillConvexPoly(fine, np.round(quad * 4 - 0.5).astype(np.int32), 255)
    cover = fine.reshape(H, 4, W, 4).mean(axis=(1, 3), dtype=np.float32) / 255.0
    rgb = np.repeat(np.round(1500 + cover * 28500).astype(np.uint16)[..., None], 3, axis=2)
    edits = params.defaults(frame_on=False)
    edits["lens"]["on"] = False
    pers = edits["perspective"]
    pers["guides_h"], pers["guides_v"] = [0.15, 0.85], [0.2, 0.8]
    pers["corners"] = [{"p": [float(x / W), float(y / H)], "d": None} for x, y in quad]
    targets = [(0.2 * W, 0.15 * H), (0.8 * W, 0.15 * H), (0.8 * W, 0.85 * H), (0.2 * W, 0.85 * H)]
    for prefer in ("cpu", "gpu"):
        backend = accel.create(prefer)
        picture = pipeline.Picture(fake_raw(rgb), backend.prepare(fake_raw(rgb)), lens.LensDB(), tuning.load())
        r = pipeline.Renderer(backend, picture)
        out = r.render(edits)
        grey = out[..., 1].astype(np.float32)
        half = np.full((H, W, 3), 15750, np.uint16)         # half covered, through the same tone curve
        flat = pipeline.Picture(fake_raw(half), backend.prepare(fake_raw(half)), lens.LensDB(), tuning.load())
        level = float(pipeline.Renderer(backend, flat).render(dict(edits, perspective=params.defaults()["perspective"]),
                                                             rect=(W // 2, H // 2, 1, 1))[0, 0, 1])
        worst = 0.0
        for tx, ty in targets:                      # fit the two edges near each corner and cross them
            inx, iny = (1 if tx < W / 2 else -1), (1 if ty < H / 2 else -1)
            xs = tx + inx * np.arange(8, 120, 4)
            ys = ty + iny * np.arange(8, 120, 4)
            top = [crossing(grey[int(ty) - 8:int(ty) + 8, int(x)], level) + int(ty) - 8 for x in xs]
            side = [crossing(grey[int(y), int(tx) - 8:int(tx) + 8], level) + int(tx) - 8 for y in ys]
            a1, b1 = np.polyfit(np.floor(xs) + 0.5, top, 1)         # y = a1 x + b1
            a2, b2 = np.polyfit(np.floor(ys) + 0.5, side, 1)        # x = a2 y + b2
            x = (a2 * b1 + b2) / (1 - a2 * a1)
            worst = max(worst, float(np.hypot(x - tx, a1 * x + b1 - ty)))
        check(f"{prefer}: the four corners land on the guide crossings within 1 pixel ({worst:.2f} px)",
              worst <= 1.0, f"{worst} {backend.name}")

        # one resampling: nothing to do = the source itself; a quarter turn = the same pixels turned
        plain = params.defaults(frame_on=False)
        plain["lens"]["on"] = False
        noise = np.random.default_rng(1).integers(0, 30000, (H, W, 3), np.uint16)
        picture = pipeline.Picture(fake_raw(noise), backend.prepare(fake_raw(noise)), lens.LensDB(), tuning.load())
        r = pipeline.Renderer(backend, picture)
        a = r.render(plain, bits=16)
        turned = r.render(geometry.rotate_edits(plain, True), bits=16)
        diff = np.abs(np.rot90(a, -1).astype(np.int32) - turned.astype(np.int32))
        check(f"{prefer}: a quarter turn moves the pixels without softening them", turned.shape[:2] == (W, H)
              and diff.max() <= 64, f"{turned.shape} {diff.max()}")
        crop = dict(plain, crop={"rect": [0.25, 0.25, 0.75, 0.75], "ratio": "free"})
        part = r.render(crop, bits=16)
        diff = np.abs(part.astype(np.int32) - a[300:900, 400:1200].astype(np.int32))
        check(f"{prefer}: a crop is exactly that part of the picture", part.shape[:2] == (600, 800) and diff.max() <= 64,
              f"{part.shape} {diff.max()}")


if __name__ == "__main__":
    units_and_scale()
    history_and_cleaning()
    sht_files()
    drawn_geometry()
    finish()
