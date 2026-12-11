# 1.3
"""Shoot Phase 7: the right sidebar without a camera.

  A. histogram_of: counts, clipping figures, the two warning limits, speed
  B. shotinfo: a synthetic CR3 (boxes + TIFF built here), the exposure text, orientation, a damaged file, count_shots;
     and, if the 8 December files are still there, the real CR3 against exiftool's values
  C. the sidebar widget (offscreen Qt): source / mode / scale buttons, live throttle, last shot (thumbnail, text, preview
     histogram, turned preview), clipping figures in the warning colour, a file without preview, the signals
  D. the main window (not started, no camera): a good save shows the last shot, the day count, the editor request without
     an editor, the window's own live frame path

    QT_QPA_PLATFORM=offscreen .venv/bin/python -I tests/17_01_right_sidebar.py
"""

import io
import os
import struct
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np                                                            # noqa: E402
from PIL import Image                                                         # noqa: E402
from PySide6.QtGui import QImage                                              # noqa: E402
from PySide6.QtWidgets import QApplication                                    # noqa: E402

from app import analysis                                                      # noqa: E402
from app.capture import Saved                                                 # noqa: E402
from app.settings import Settings                                             # noqa: E402
from app.shotinfo import CANON_UUID, PREVIEW_UUID, count_shots, fmt_exposure, read_shot   # noqa: E402

RESULTS = []
TMP = Path(tempfile.mkdtemp(prefix="shoot_17_01_"))
REAL = Path.home() / "Pictures" / "Canon RAW" / "2026-12-08"


def check(name, ok, detail=""):
    ok = bool(ok)
    RESULTS.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"   [{detail}]" if detail and not ok else ""), flush=True)


def jpeg_bytes(w, h, rgb, quality=90):
    buf = io.BytesIO()
    Image.new("RGB", (w, h), rgb).save(buf, "JPEG", quality=quality)
    return buf.getvalue()


def box(typ, payload):
    return struct.pack(">I4s", 8 + len(payload), typ) + payload


def tiff(exposure=(1, 125), fnumber=(56, 10), iso=400, taken="2026:12:09 10:11:12", orientation=None):
    """Little-endian TIFF with one IFD (the shape of the CMT2 box)."""
    entries = []
    extra = b""
    base = 8 + 2 + 12 * 5 + 4 + (12 if orientation else 0) * 0

    def rat(v):
        nonlocal extra
        off = base + len(extra)
        extra += struct.pack("<II", *v)
        return off

    def asc(t):
        nonlocal extra
        off = base + len(extra)
        extra += t.encode() + b"\0"
        return off

    entries.append(struct.pack("<HHII", 0x829A, 5, 1, rat(exposure)))
    entries.append(struct.pack("<HHII", 0x829D, 5, 1, rat(fnumber)))
    entries.append(struct.pack("<HHIHH", 0x8827, 3, 1, iso, 0))
    entries.append(struct.pack("<HHII", 0x9003, 2, len(taken) + 1, asc(taken)))
    entries.append(struct.pack("<HHIHH", 0x0112, 3, 1, orientation or 1, 0))
    entries.sort(key=lambda e: struct.unpack("<H", e[:2])[0])
    return b"II*\0" + struct.pack("<I", 8) + struct.pack("<H", len(entries)) + b"".join(entries) + struct.pack("<I", 0) + extra


def fake_cr3(path, preview, **kw):
    t = tiff(**kw)
    canon = CANON_UUID + box(b"CMT2", t) + box(b"CMT1", tiff(**kw))
    moov = box(b"moov", box(b"uuid", canon))
    prvw = box(b"uuid", PREVIEW_UUID + b"\0" * 8 + box(b"PRVW", b"\0" * 12 + preview))
    Path(path).write_bytes(box(b"ftyp", b"crx \0\0\0\1crx isom") + moov + prvw + box(b"mdat", b"\0" * 5000))
    return Path(path)


# ============================================================ A

def check_histogram():
    print("\n== A. histogram")
    a = np.zeros((100, 200, 3), np.uint8)
    a[:, :100] = (255, 255, 255)           # half white
    a[:, 100:] = (10, 10, 10)
    h = analysis.histogram_of(a, step=1)
    check("pixel count and the two spikes", h.pixels == 20000 and h.luma[255] == 10000 and h.luma[10] == 10000,
          f"{h.pixels} {h.luma[255]} {h.luma[10]}")
    check("highlights 50 %, shadows 0 %", abs(h.highlights - 50) < 1e-9 and h.shadows == 0.0)
    b = np.full((100, 100, 3), 3, np.uint8)
    h = analysis.histogram_of(b, step=1)
    check("all dark: shadows 100 %, highlights 0 %", h.shadows == 100.0 and h.highlights == 0.0)
    c = np.zeros((100, 100, 3), np.uint8)
    c[:, :, 0] = 255                       # pure red: one channel at the top counts as a highlight
    h = analysis.histogram_of(c, step=1)
    check("one channel at 255 counts as highlight; channel bins are separate",
          h.highlights == 100.0 and h.r[255] == 10000 and h.g[0] == 10000 and h.shadows == 0.0)
    gray = np.full((100, 100, 3), 128, np.uint8)
    h = analysis.histogram_of(gray, step=2)
    check("mid grey, every second pixel: 2500 pixels, brightness bin 127 or 128, no warnings",
          h.pixels == 2500 and (h.luma[127] + h.luma[128]) == 2500 and not h.highlights_warn and not h.shadows_warn)
    d = np.full((200, 200, 3), 100, np.uint8)
    d[:2, :] = 255                         # 1 % of the rows
    h = analysis.histogram_of(d, step=1)
    check("1 % highlights is a warning (limit 0.5 %), 0 % shadows is not", h.highlights_warn and not h.shadows_warn)
    e = np.full((200, 200, 3), 100, np.uint8)
    e[:2, :] = 0                           # 1 % shadows: below the shadow limit of 2 %
    check("1 % shadows is no warning (limit 2 %)", not analysis.histogram_of(e, step=1).shadows_warn)
    frame = np.random.default_rng(1).integers(0, 256, (640, 960, 3), dtype=np.uint8)
    t0 = time.perf_counter()
    for _ in range(10):
        analysis.histogram_of(frame)
    ms = (time.perf_counter() - t0) / 10 * 1000
    check("a live frame (960 x 640) takes under 10 ms", ms < 10, f"{ms:.1f} ms")


# ============================================================ B

def check_shotinfo():
    print("\n== B. shotinfo")
    check("shutter texts: 1/125, 0.3\", 1\", 30\", 1/8000",
          [fmt_exposure(x) for x in ((1, 125), (3, 10), (1, 1), (30, 1), (1, 8000))] == ["1/125", '0.3"', '1"', '30"', "1/8000"],
          str([fmt_exposure(x) for x in ((1, 125), (3, 10), (1, 1), (30, 1), (1, 8000))]))
    prev = jpeg_bytes(162, 108, (200, 100, 50))
    p = fake_cr3(TMP / "a.CR3", prev)
    info = read_shot([p])
    check("synthetic CR3: preview bytes found and equal", info.jpeg == prev)
    check("exposure, aperture, ISO, time from the Exif box", info.exposure_line() == "1/125 s   f/5.6   ISO 400"
          and info.taken == datetime(2026, 12, 9, 10, 11, 12), info.exposure_line())
    check("orientation default 1; 6 is read", info.orientation == 1
          and read_shot([fake_cr3(TMP / "b.CR3", prev, orientation=6)]).orientation == 6)
    bad = TMP / "bad.CR3"
    bad.write_bytes(b"\0\0\0\x10ftypcrx \0\0\0\1" + b"junk" * 10)
    i2 = read_shot([bad])
    check("a damaged CR3 gives no preview and no error", i2.jpeg is None and i2.exposure_line() == "")
    check("a missing file gives no error", read_shot([TMP / "nothing.CR3"]).jpeg is None)
    (TMP / "day").mkdir()
    for n in ("20261209_101010_0001.CR3", "20261209_101010_0001.JPG", "20261209_101112_0002.CR3", ".incoming_x.part", "other.txt"):
        (TMP / "day" / n).write_bytes(b"x")
    check("count_shots counts RAW + JPEG once", count_shots(TMP / "day") == 2 and count_shots(TMP / "none") == 0)
    if REAL.exists():
        f = REAL / "20261208_150437_0016.CR3"
        if f.exists():
            i = read_shot([f])
            check("real CR3 (8 Dec, 0016): exiftool says 1/15, f/2.5, ISO 2500, 15:04:43, preview 1620 x 1080",
                  i.exposure_line() == "1/15 s   f/2.5   ISO 2500" and i.taken == datetime(2026, 12, 8, 15, 4, 43)
                  and Image.open(io.BytesIO(i.jpeg)).size == (1620, 1080), i.exposure_line())
    else:
        print("      (the 8 December test photos are gone: real-file check skipped)")


# ============================================================ C

def qimage_of(arr):
    h, w, _ = arr.shape
    return QImage(arr.tobytes(), w, h, 3 * w, QImage.Format.Format_RGB888).copy()


def check_widget():
    print("\n== C. the sidebar widget")
    from app.ui import theme
    from app.ui.right_sidebar import THUMB_SIZE, RightSidebar, decode_preview
    app = QApplication.instance() or QApplication([])
    app.setStyleSheet(theme.STYLESHEET)
    now = [100.0]
    sb = RightSidebar(clock=lambda: now[0])
    sb.resize(260, 640)
    sb.show()
    check("starts on Live with no data: waiting text and dashes", sb.source == "live" and sb._live is None
          and sb._values["highlights"].text() == "-")
    img = qimage_of(np.full((640, 960, 3), 128, np.uint8))
    sb.feed_live(img)
    check("a live frame gives a histogram and 0.0 % clipping", sb._live is not None and sb._values["highlights"].text() == "0.0 %")
    first = sb._live
    now[0] += 0.05
    sb.feed_live(qimage_of(np.full((640, 960, 3), 255, np.uint8)))
    check("a frame 50 ms later is not measured (10 per second at most)", sb._live is first)
    now[0] += 0.06
    sb.feed_live(qimage_of(np.full((640, 960, 3), 255, np.uint8)))
    check("a frame 110 ms after the first is measured: 100 % highlights in the warning colour",
          sb._values["highlights"].text() == "100.0 %" and theme.WARNING in sb._values["highlights"].styleSheet())
    sb.set_live_active(False)
    check("live not current: the figures are dimmed, not amber", theme.WARNING not in sb._values["highlights"].styleSheet()
          and sb.graph._dim)
    sb.set_live_active(True)

    opened, folders = [], []
    sb.open_requested.connect(opened.append)
    sb.folder_requested.connect(folders.append)
    check("buttons of the last shot are off before any shot", not sb.open_button.isEnabled())

    # a shot with a bright orange preview (landscape file, orientation 6 = turned to portrait)
    prev = jpeg_bytes(324, 216, (250, 140, 30))
    p = fake_cr3(TMP / "20261209_101010_0001.CR3", prev, exposure=(1, 15), fnumber=(25, 10), iso=2500, orientation=6)
    older = Saved([p], p, 1, datetime(2026, 11, 9, 10, 10, 10))
    sb.show_saved(older, read_shot(older.files), 7)
    check("a shot of an earlier day shows its date",
          sb.exposure_label.text() == "9 Nov 2026, 10:10   1/15 s   f/2.5   ISO 2500", sb.exposure_label.text())
    saved = Saved([p], p, 1, datetime.now().replace(hour=10, minute=10, second=10, microsecond=0))
    sb.show_saved(saved, read_shot(saved.files), 7)
    check("last shot: name, time and exposure line", sb.name_label.text() == p.name
          and sb.exposure_label.text() == "10:10:10   1/15 s   f/2.5   ISO 2500", sb.exposure_label.text())
    check("shots today shown", sb._values["today"].text() == "7")
    pm = sb.thumb.pixmap()
    check("thumbnail is turned upright (orientation 6): taller than wide, inside the box",
          pm is not None and pm.height() > pm.width() and pm.height() <= THUMB_SIZE.height() and pm.width() <= THUMB_SIZE.width(), f"{pm.width()}x{pm.height()}")
    check("still on Live: the live graph is shown", sb.source == "live" and sb.caption.text() == "Live image")
    sb._buttons["last"].click()
    check("Last shot: caption says camera preview; the preview is bright orange so 'highlights' (red channel 250) reads 100 %",
          "preview" in sb.caption.text() and sb._values["highlights"].text() == "100.0 %", sb.caption.text())
    check("Last shot button is shown pressed and Live is not", sb._buttons["last"].property("on") is True
          and sb._buttons["live"].property("on") is False)
    sb._buttons["rgb"].click()
    sb._buttons["log"].click()
    check("mode and scale buttons reach the graph", sb.graph._mode == "rgb" and sb.graph._scale == "log"
          and sb._buttons["log"].property("on") is True and sb._buttons["lin"].property("on") is False)
    pix = sb.grab()                                 # all three modes paint without an error
    for k in ("split", "luma"):
        sb._buttons[k].click()
        sb.grab()
    check("all graph modes paint", not pix.isNull())
    # Last shot selected: live frames are not measured
    before = sb._live
    now[0] += 1
    sb.feed_live(img)
    check("with Last shot selected the live frames are not measured", sb._live is before)
    sb.thumb.clicked.emit()
    sb.open_button.click()
    sb.folder_button.click()
    check("thumbnail click and Open send the file, Show folder sends the folder",
          opened == [p, p] and folders == [p.parent], f"{opened} {folders}")
    # no preview
    q = TMP / "20261209_101011_0002.CR3"
    q.write_bytes(b"\0" * 100)
    s2 = Saved([q], q, 2, datetime(2026, 12, 9, 10, 10, 11))
    sb.show_saved(s2, read_shot(s2.files), 8)
    check("a file without preview: text on the thumbnail, no histogram, no crash",
          sb.thumb.text() == "No preview in the file" and sb._last is None and sb.graph._data is None
          and sb._values["highlights"].text() == "-")
    big = TMP / "big.jpg"
    Image.new("RGB", (4000, 2667), (10, 10, 10)).save(big, "JPEG")
    im = decode_preview(big.read_bytes())
    check("a large JPEG is decoded at 1620 px wide", im is not None and im.width() == 1620, str(im and im.width()))
    sb.close()


# ============================================================ D

def check_window():
    print("\n== D. the main window (not started)")
    from app.ui import theme
    from app.ui.main_window import MainWindow
    app = QApplication.instance() or QApplication([])
    app.setStyleSheet(theme.STYLESHEET)
    dest = TMP / "dest"
    settings = Settings(destination=dest, editor="none", open_after_shot=False)
    win = MainWindow(settings=settings, rescue_folder=TMP / "rescue")
    win.show()
    check("the right sidebar is the new one and the day count starts at 0", win.right_panel.__class__.__name__ == "RightSidebar"
          and win.right_panel._values["today"].text() == "0")
    day = dest / datetime.now().strftime("%Y-%m-%d")
    day.mkdir(parents=True)
    when = datetime.now()
    p = fake_cr3(day / f"{when:%Y%m%d_%H%M%S}_0001.CR3", jpeg_bytes(324, 216, (90, 90, 90)), exposure=(1, 60), iso=200)
    saved = Saved([p], p, 1, when)
    win._on_shot_saved(saved)
    check("a good save shows the last shot, the status line file and the count",
          win.right_panel.name_label.text() == p.name and win.right_panel._values["today"].text() == "1"
          and p.name in win.file_label.text())
    win._open_in_editor(p)
    check("open request with editor 'none': a warning in the status line, nothing started", "No editor" in win.note_label.text()
          and win.handoff.pending == 0)
    settings.editor = "/bin/true"
    win._open_in_editor(p)
    check("with an editor set the request is queued even though open after every shot is off", win.handoff.pending == 1)
    # a damaged file must not stop the window
    bad = day / f"{when:%Y%m%d_%H%M%S}_0002.CR3"
    bad.write_bytes(b"x")
    win._on_shot_saved(Saved([bad], bad, 2, when))
    check("a damaged file does not raise", win.right_panel.thumb.text() == "No preview in the file")
    win.timer.stop()
    win.hide()
    win.client.stop(timeout=1.0)


if __name__ == "__main__":
    check_histogram()
    check_shotinfo()
    check_widget()
    check_window()
    print(f"\n{sum(RESULTS)} of {len(RESULTS)} passed")
    sys.exit(0 if all(RESULTS) else 1)
