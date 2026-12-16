# 1.4
"""The background threads of the editor (spec 5.5: the window never freezes).

RenderThread owns the renderer: it opens files and renders the newest request of every slot (older ones are dropped, so
a dragged slider never queues up). ExportThread writes one export with a renderer of its own."""

import gc
import logging
import threading
import time
from pathlib import Path

import numpy as np
from PySide6.QtCore import QThread, Signal

from app.analysis import histogram_of
from app.editor import accel, card, colour, decode, export, lens, levels, pipeline, sidecar, tuning

log = logging.getLogger("shoot.editor")

# the order in which waiting requests are served
SLOTS = ("loupe", "detail", "base", "around", "before_detail", "before_base", "pick", "levels_measure", "card", "sensor",
         "levels_hist", "eq_map")


class Opened:
    """What the window gets when a file is ready."""

    def __init__(self, path, picture, sha256, size, seconds):
        self.path, self.picture, self.sha256, self.size, self.seconds = path, picture, sha256, size, seconds


class RenderResult:
    def __init__(self, slot, serial, pixels, meta):
        self.slot, self.serial, self.pixels, self.meta = slot, serial, pixels, meta


class RenderThread(QThread):
    opened = Signal(int, object)            # request number, Opened
    open_failed = Signal(int, str)
    rendered = Signal(object)               # RenderResult
    histogram_ready = Signal(int, object)   # file number, HistogramData: after the picture, so it does not wait
    picked = Signal(object)                 # (temperature, tint) or None
    failed = Signal(str)                    # a render went wrong
    card_done = Signal(object)              # the fit of a colour card: {"file", "token", "result" or "error"}
    sensor_done = Signal(object)            # the light sensor: {"file", "values", "bright", "dark"}
    levels_done = Signal(object)            # RGB levels: {"file", "what", "rgb" or "histogram", ...}
    eq_map_done = Signal(object)            # the colour equalizer's map of the picture

    def __init__(self, parent=None, backend=None):
        super().__init__(parent)
        self._condition = threading.Condition()
        self._pending = {}
        self._open = None
        self._stop = False
        self._prefer = backend
        self.lensdb = lens.LensDB()
        self.backend = None
        self.renderer = None
        self.description = ""
        self._monitor = None                # function that turns sRGB pixels into monitor pixels

    # ---- called from the window

    def open(self, serial, path, tuning_overrides, default_ppi):
        with self._condition:
            self._open = (serial, Path(path), dict(tuning_overrides or {}), default_ppi)
            self._pending.clear()
            self._condition.notify()

    def close_picture(self):
        with self._condition:
            self._pending.clear()
            self._open = ("close",)
            self._condition.notify()

    def request(self, slot, job):
        """job: a dict for the slot, the newest replaces the one that is still waiting."""
        with self._condition:
            self._pending[slot] = job
            self._condition.notify()

    def cancel(self, slot):
        with self._condition:
            self._pending.pop(slot, None)

    def stop(self):
        with self._condition:
            self._stop = True
            self._condition.notify()
        self.wait(30000)

    # ---- the thread

    def run(self):
        while True:
            with self._condition:
                while not (self._stop or self._open or self._pending):
                    self._condition.wait()
                if self._stop:
                    break
                job_open, self._open = self._open, None
                slot = job = None
                if job_open is None:
                    for name in SLOTS:
                        if name in self._pending:
                            slot, job = name, self._pending.pop(name)
                            break
            if job_open is not None:
                self._do_open(job_open)
            elif job is not None:
                self._do_render(slot, job)
        self.renderer = None
        gc.collect()

    def _do_open(self, job):
        self.renderer = None
        gc.collect()                        # the pictures of the old file go first
        if job[0] == "close":
            return
        serial, path, overrides, ppi = job
        t0 = time.perf_counter()
        try:
            if self.backend is None:
                self.backend = accel.create(self._prefer)
                self.description = self.backend.description
                log.info("editor renders on the %s", self.description)
                self._monitor = _monitor_transform()
            tune = tuning.load(overrides)
            finger = {}

            def hash_file():
                try:
                    finger["sha"] = sidecar.fingerprint(path)
                    finger["size"] = path.stat().st_size
                except OSError as e:
                    log.warning("fingerprint of %s: %s", path, e)

            hasher = threading.Thread(target=hash_file, daemon=True)
            if path.is_file():
                hasher.start()
            raw = decode.load(path, tune["demosaic"])
            source = self.backend.prepare(raw)
            picture = pipeline.Picture(raw, source, self.lensdb, tune)
            self.lensdb.db()
            picture.lens_info({"profile": None})
            raw.rgb = None                  # the data now live in the source; this frees 270 MB
            hasher.join()
            self.renderer = pipeline.Renderer(self.backend, picture, ppi)
        except decode.DecodeError as e:
            self.open_failed.emit(serial, str(e))
            return
        except Exception as e:
            log.exception("opening %s failed", path)
            self.open_failed.emit(serial, f"{path.name} could not be opened: {e}")
            return
        seconds = time.perf_counter() - t0
        log.info("opened %s in %.2f s", path.name, seconds)
        self.opened.emit(serial, Opened(path, picture, finger.get("sha"), finger.get("size"), seconds))

    def _do_render(self, slot, job):
        r = self.renderer
        if r is None:
            return
        try:
            r.default_ppi = job.get("ppi", r.default_ppi)
            if slot == "pick":
                self.picked.emit(r.pick_white(job["edits"], job["variant"], job["z"], job["rect"]))
                return
            if slot == "card":
                answer = {"file": job["file"], "token": job["token"]}
                try:
                    answer["result"] = r.measure_card(job["edits"], job["points"], job["card"])
                except card.CardError as e:
                    answer["error"] = str(e)
                except Exception as e:
                    log.exception("card calibration failed")
                    answer["error"] = f"The card could not be measured: {e}"
                self.card_done.emit(answer)
                return
            if slot == "sensor":
                values, bright, dark = r.measure_boxes(job["edits"], job["boxes"])
                self.sensor_done.emit({"file": job["file"], "values": values, "bright": bright, "dark": dark})
                return
            if slot in ("levels_hist", "levels_measure"):
                z, rect = job.get("z"), job.get("rect")
                if z is None:                       # the whole picture, small
                    geo = r.geometry(job["edits"], job["variant"])
                    z = min(1.0, 1000 / max(geo.out_w, geo.out_h))
                rgb = r.levels_input(job["edits"], job["variant"], z, rect)
                answer = {"file": job["file"], "what": job["what"]}
                if job["what"] == "histogram":
                    answer["histogram"] = levels.histograms(rgb) if len(rgb) else None
                else:
                    answer["rgb"] = rgb
                self.levels_done.emit(answer)
                return
            if slot == "eq_map":
                self.eq_map_done.emit(dict(r.eq_map(job["edits"], job["variant"]), file=job["file"]))
                return
            t0 = time.perf_counter()
            show = job["edits"].get("_view")        # a picture that explains the colour equalizer
            if show:
                pixels = r.eq_view(job["edits"], job["variant"], job["z"], job.get("rect"), show)
            else:
                pixels = r.render(job["edits"], job["variant"], job["z"], job.get("rect"), colour.SRGB, 8,
                                  outside=job.get("outside", False))
            shown = pixels if self._monitor is None else self._monitor(pixels)
            meta = dict(job["meta"], seconds=time.perf_counter() - t0)
            self.rendered.emit(RenderResult(slot, job["serial"], shown, meta))
            if job.get("histogram") and not show:
                # a sample of about 300 000 pixels is enough for the graph and costs a few milliseconds, not 100
                n = max(1, int(round((pixels.shape[0] * pixels.shape[1] / 300_000) ** 0.5)))
                sample = pixels[::n, ::n]
                inside = sample[sample[..., 3] > 0]
                self.histogram_ready.emit(meta["file"], histogram_of(inside[:, :3].reshape(-1, 1, 3), 1))
        except Exception as e:
            log.exception("render failed (%s)", slot)
            self.failed.emit(f"The picture could not be computed: {e}")


def _monitor_transform():
    path, note = colour.monitor_profile()
    log.info("canvas colour: %s", note)
    if path is None:
        return None
    try:
        import io

        from PIL import Image, ImageCms
        transform = ImageCms.buildTransform(ImageCms.ImageCmsProfile(io.BytesIO(colour.icc_profile(colour.SRGB))),
                                            ImageCms.ImageCmsProfile(path), "RGB", "RGB")
    except Exception as e:
        log.warning("the monitor profile %s cannot be used: %s", path, e)
        return None

    def apply(rgba):
        rgb = Image.fromarray(np.ascontiguousarray(rgba[..., :3]), "RGB")
        out = rgba.copy()
        out[..., :3] = np.asarray(ImageCms.applyTransform(rgb, transform))
        return out

    return apply


class ExportThread(QThread):
    progress = Signal(float, str)
    done = Signal(object)                   # export.Result
    failed = Signal(str)

    def __init__(self, picture, backend_name, job, parent=None):
        super().__init__(parent)
        self.picture, self.backend_name, self.job = picture, backend_name, job

    def run(self):
        t0 = time.perf_counter()
        job = self.job
        try:
            renderer = pipeline.Renderer(accel.create(self.backend_name), self.picture, job["ppi"])
            result = export.run(renderer, job["edits"], job["raw_path"], job["options"], job["number"],
                                job["ig_sizes"], job["ig_background"], self.progress.emit, job.get("name"))
        except export.ExportError as e:
            self.failed.emit(str(e))
        except MemoryError:
            self.failed.emit("Not enough memory for a picture of this size. Choose a smaller size in Scale.")
        except Exception as e:
            log.exception("export failed")
            self.failed.emit(f"Export failed: {e}")
        else:
            result.seconds = time.perf_counter() - t0
            log.info("exported %d files in %.1f s", len(result.files), result.seconds)
            self.done.emit(result)
        finally:
            gc.collect()
