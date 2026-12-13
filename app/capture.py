# 1.1
"""Naming and saving the photos (spec 5.5, 7.1, 7.2, chapter 8; Phase 5). No Qt, no gphoto2.

The camera worker (camera.py rev 1.8) downloads every file of a shot under a hidden temporary name in the destination
folder (".incoming_<time>_<n>.part") and deletes it from the camera only after the write worked. This module gives the
files their final names, moves them into today's folder and hands the RAW to the editor.

Two ways in
  App shot:      shot = saver.begin()                       temporary path for client.capture()
                 saved = saver.finish(shot, capture_reply)  final names, hand-off, returns Saved
  Camera button: saved = saver.camera_files(event_data)     the same for the new_file event of the worker

Names (spec 8.3): <date>_<time>_<counter><EXT>, for example 20261208_103512_0001.CR3, in <destination>/<YYYY-MM-DD>/, or
directly in the session folder when one is chosen.
Rev 1.1 (Phase 8): the part before the extension follows the file name pattern of the settings (app/naming.py; the default
is the one above); reconfigure() takes a changed destination or pattern; with "save_jpeg" off the JPEG that the camera makes
next to a RAW (also a late one) is thrown away, a JPEG-only shot is always kept; last_had_jpeg / on_jpeg tell the window
whether the last shot came with a JPEG (the camera reports RAW + JPEG as plain RAW, leftover 7).
  - date and time are those of the shot (the computer's clock when SHOOT was pressed, or when the camera announced
    the file), so a shot after midnight goes into the new day's folder with counter 0001;
  - the counter is the highest counter already in that folder plus one, looked up for every shot, so it continues
    after a restart;
  - the extension is the one the camera gives, in capitals;
  - two files of one shot (RAW + JPEG, only if the camera is set that way) share the name and counter;
  - a file is never overwritten: the temporary file is moved with a hard link, which fails if the name exists, and
    then the counter goes up.
A late file that arrives alone up to PAIR_SECONDS after a saved shot and is not a RAW (the JPEG of a RAW+JPEG shot that
the worker announced separately) joins that shot's name.

Only a RAW (.CR3 and the other RAW extensions) goes to the editor.

When saving does not work (spec 11, Phase 5 brief): the worker already tries the rescue folder
(~/.local/share/shoot/rescue) when the destination fails; here the same fallback is used when the move into the day
folder fails. A warning (saver.warning, on_warning) stays until the next good save. If everything fails the temporary
file stays where it is (and is not deleted by clean_stale() for 24 hours) and SaveError is raised.
"""

import logging
import os
import shutil
import time
from datetime import datetime
from pathlib import Path

from app import naming

log = logging.getLogger("shoot.capture")

RAW_EXTENSIONS = {".CR3", ".CR2", ".CRW", ".DNG"}
NAME_RE = naming.regex(naming.DEFAULT_PATTERN)     # the default pattern; ShotNamer uses the pattern of the settings
JPEG_EXTENSIONS = {".JPG", ".JPEG", ".HIF", ".HEIF"}
PART_PREFIX = ".incoming_"
PART_SUFFIX = ".part"
STALE_SECONDS = 24 * 3600          # a temporary file older than this is a leftover of a killed worker
PAIR_SECONDS = 3.0
RESCUE_FOLDER = Path.home() / ".local" / "share" / "shoot" / "rescue"


class SaveError(Exception):
    """The photo could not be put in its final place."""


class Shot:
    """What begin() gives for an app shot."""

    def __init__(self, when, temp, number):
        self.when = when                # datetime of the shot
        self.temp = Path(temp)          # where client.capture() writes the first file
        self.number = number


class Saved:
    """The result of a good save."""

    def __init__(self, files, raw, counter, when, rescued=False, source="app"):
        self.files = [Path(f) for f in files]
        self.raw = Path(raw) if raw else None       # the RAW file, or None (JPEG only, late JPEG)
        self.counter = counter
        self.when = when
        self.rescued = rescued
        self.source = source                        # "app", "camera" (its own shutter button), "kept" (stayed in the camera)

    @property
    def main(self):
        return self.raw or self.files[0]

    @property
    def label(self):
        """For the status line: the full name, and the other extensions of the shot."""
        others = [f.suffix for f in self.files if f != self.main]
        return self.main.name + (f" (+ {', '.join(others)})" if others else "")


# ---------------------------------------------------------------- moving without overwriting

def _move_no_overwrite(src, dst):
    """Move src to dst. Raises FileExistsError if dst exists (never overwrites). Other failures raise OSError."""
    src, dst = Path(src), Path(dst)
    try:
        os.link(src, dst)                       # atomic, and fails if dst exists
    except FileExistsError:
        raise
    except OSError:
        # no hard links on this file system (or another device): copy under a temporary name, then rename
        if dst.exists():
            raise FileExistsError(str(dst))
        tmp = dst.with_name(f".{dst.name}{PART_SUFFIX}")
        try:
            shutil.copyfile(src, tmp)
            os.replace(tmp, dst)
        except OSError:
            try:
                tmp.unlink()
            except OSError:
                pass
            raise
    try:
        src.unlink()
    except OSError as e:
        log.warning("capture: %s is saved, but the temporary file %s could not be removed: %s", dst, src, e)


# ---------------------------------------------------------------- names

class ShotNamer:
    """Day folders and counters inside one destination folder. daily=False (a session folder): no day folders."""

    def __init__(self, destination, pattern=naming.DEFAULT_PATTERN, daily=True):
        self.destination = Path(destination)
        self.daily = daily
        ok, why = naming.validate(pattern)
        if not ok:
            log.warning("capture: file name pattern %r cannot be used (%s), using the default", pattern, why)
            pattern = naming.DEFAULT_PATTERN
        self.pattern = pattern
        self.regex = naming.regex(pattern)
        self._used = {}                 # folder -> highest counter handed out in this run

    def day_folder(self, when):
        return self.destination / f"{when:%Y-%m-%d}" if self.daily else self.destination

    def highest_in(self, folder):
        """The highest counter in the names of a folder (0 if there is none or the folder does not exist)."""
        best = 0
        try:
            with os.scandir(folder) as it:
                for entry in it:
                    m = self.regex.match(entry.name)
                    if m:
                        best = max(best, int(m.group("counter")))
        except OSError:
            pass
        return best

    def next_counter(self, folder):
        return max(self.highest_in(folder), self._used.get(str(folder), 0)) + 1

    def note(self, folder, counter):
        self._used[str(folder)] = max(self._used.get(str(folder), 0), counter)

    def names(self, when, counter, exts):
        """File names of one shot. The same extension twice gets _b, _c ... (not expected)."""
        seen, out = {}, []
        for ext in exts:
            n = seen.get(ext, 0)
            seen[ext] = n + 1
            suffix = "" if n == 0 else "_" + chr(ord("a") + n)
            out.append(naming.render(self.pattern, when, counter, suffix) + ext)
        return out

    def place(self, temps, exts, when, counter=None):
        """Move the temporary files into the day folder under their final names. Returns (counter, [final paths]).

        Raises OSError (folder cannot be made, move failed). Skips counters whose names exist."""
        folder = self.day_folder(when)
        folder.mkdir(parents=True, exist_ok=True)
        start = counter or self.next_counter(folder)
        for attempt in range(200):
            c = start + attempt
            finals = [folder / n for n in self.names(when, c, exts)]
            if any(f.exists() for f in finals):
                continue
            moved = []
            try:
                for t, f in zip(temps, finals):
                    _move_no_overwrite(t, f)
                    moved.append((t, f))
            except FileExistsError:
                self._undo(moved)               # somebody took a name between the check and the move
                continue
            except OSError:
                self._undo(moved)
                raise
            self.note(folder, c)
            return c, finals
        raise OSError(f"no free counter in {folder}")

    @staticmethod
    def _undo(moved):
        for t, f in moved:
            try:
                os.replace(f, t)
            except OSError as e:
                log.error("capture: could not put %s back to %s: %s", f, t, e)


# ---------------------------------------------------------------- the saver

class ShotSaver:
    def __init__(self, settings, handoff=None, clock=datetime.now, rescue_folder=RESCUE_FOLDER, mono=time.monotonic):
        self.settings = settings
        self.handoff = handoff              # handoff.HandOff or None
        self.clock = clock                  # fn() -> datetime (a fake clock in the tests)
        self.mono = mono
        self.namer = ShotNamer(settings.shot_folder, settings.file_name_pattern, not settings.in_session)
        self.rescue_namer = ShotNamer(rescue_folder, settings.file_name_pattern)
        self.rescue_folder = Path(rescue_folder)
        self.on_jpeg = None                 # fn(bool)     the last shot did / did not come with a JPEG
        self.last_had_jpeg = False
        self.on_saved = None                # fn(Saved)    every good save, from the app or the camera's button
        self.on_warning = None              # fn(text)     a saving problem; "" when the next save is good
        self.warning = ""
        self.last = None                    # {"mono", "when", "counter", "has_raw", "exts"} for pairing
        self._seq = 0
        self.clean_stale()

    def reconfigure(self):
        """The folder or the file name pattern of the settings changed: new namers (counters are looked up again)."""
        self.namer = ShotNamer(self.settings.shot_folder, self.settings.file_name_pattern, not self.settings.in_session)
        self.rescue_namer = ShotNamer(self.rescue_folder, self.settings.file_name_pattern)
        log.info("capture: destination %s, pattern %s", self.namer.destination, self.namer.pattern)
        self.clean_stale()

    def _set_jpeg_seen(self, value):
        if value != self.last_had_jpeg:
            self.last_had_jpeg = value
            if self.on_jpeg:
                self.on_jpeg(value)

    # ---- app shots

    def begin(self):
        """Start a shot: the time and the temporary path for client.capture()."""
        self._seq += 1
        when = self.clock()
        dest = self.settings.shot_folder
        try:
            dest.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            log.warning("capture: destination %s cannot be made: %s (the worker will use the rescue folder)", dest, e)
        return Shot(when, dest / f"{PART_PREFIX}{when:%Y%m%d_%H%M%S}_{self._seq}{PART_SUFFIX}", self._seq)

    def finish(self, shot, result):
        """The capture reply arrived: name and place the files. Returns Saved, raises SaveError."""
        files = (result or {}).get("files")
        if not files:
            files = [{"path": (result or {}).get("path") or str(shot.temp), "ext": ".CR3", "rescued": False}]
        return self._save(files, shot.when, "app")

    def discard(self, shot):
        """The capture failed: remove what the worker may have left under the shot's temporary names."""
        stem = shot.temp.stem
        try:
            for entry in os.scandir(shot.temp.parent):
                if entry.name.startswith(stem) and entry.name.endswith(PART_SUFFIX):
                    os.unlink(entry.path)
        except OSError:
            pass

    def report_failure(self, text):
        """A save problem found elsewhere (the worker could not write the file and keeps it in the camera)."""
        self._warn(text)

    # ---- the camera's own shutter button

    def camera_files(self, data):
        """The new_file event: {"files": [{path, name, ext, size, rescued}], "shot_time": seconds, ...}."""
        files = data.get("files") or []
        if not files and data.get("path"):
            files = [{"path": data["path"], "ext": Path(data["path"]).suffix, "rescued": False}]
        if not files:
            return None
        shot_time = data.get("shot_time")
        when = datetime.fromtimestamp(shot_time) if shot_time else self.clock()
        return self._save(files, when, data.get("source") or "camera", pair=True)

    # ---- placing

    def _save(self, files, when, source, pair=False):
        paths = [Path(f["path"]) for f in files]
        exts = [(f.get("ext") or Path(f["path"]).suffix or ".CR3").upper() for f in files]
        rescued = any(f.get("rescued") for f in files)
        for p in paths:
            if not p.exists():
                text = f"Could not save the photo: {p.name} is missing"
                self._warn(text)
                raise SaveError(text)
        has_raw = any(e in RAW_EXTENSIONS for e in exts)
        jpegs = [i for i, e in enumerate(exts) if e in JPEG_EXTENSIONS]
        late = bool(pair and not rescued and self._is_late_pair(exts))
        if has_raw or (late and jpegs):
            self._set_jpeg_seen(bool(jpegs))
        if jpegs and not rescued and not self.settings.save_jpeg and (has_raw or late):
            for i in jpegs:                     # only the camera's JPEG next to a RAW is dropped, never a JPEG-only shot
                try:
                    paths[i].unlink()
                    log.info("capture: the JPEG %s is not kept (setting: save the JPEG off)", paths[i].name)
                except OSError as e:
                    log.warning("capture: cannot remove the JPEG %s: %s", paths[i], e)
            paths = [p for i, p in enumerate(paths) if i not in jpegs]
            exts = [e for i, e in enumerate(exts) if i not in jpegs]
            if not paths:
                return None
        counter = None
        if rescued:
            final = paths                       # the worker could not write to the destination: already in rescue
            saved = Saved(final, self._pick_raw(final, exts), None, when, True, source)
            self._warn(f"The photo folder did not work: photo saved in {Path(final[0]).parent}")
            return self._done(saved, exts)
        counter_hint = None
        if late:
            when, counter_hint = self.last["when"], self.last["counter"]
        try:
            counter, final = self.namer.place(paths, exts, when, counter_hint)
        except OSError as e:
            log.error("capture: cannot move %s into %s: %s", [p.name for p in paths], self.namer.day_folder(when), e)
            try:
                counter, final = self.rescue_namer.place(paths, exts, when)
                rescued = True
            except OSError as e2:
                text = (f"Could not save the photo ({e}). It is still here: {paths[0]} "
                        f"(or in the camera if it was not deleted)")
                self._warn(text)
                raise SaveError(text) from e2
        saved = Saved(final, self._pick_raw(final, exts), counter, when, rescued, source)
        if rescued:
            self._warn(f"The photo folder did not work: photo saved in {Path(final[0]).parent}")
        return self._done(saved, exts)

    @staticmethod
    def _pick_raw(paths, exts):
        for p, ext in zip(paths, exts):
            if ext in RAW_EXTENSIONS:
                return p
        return None

    def _is_late_pair(self, exts):
        """A group without a RAW, soon after a saved shot that had one, and with extensions that shot does not have."""
        last = self.last
        if not last or not last["has_raw"] or self.mono() - last["mono"] > PAIR_SECONDS:
            return False
        return not any(e in RAW_EXTENSIONS or e in last["exts"] for e in exts)

    def _done(self, saved, exts):
        names = [f.name for f in saved.files]
        log.info("capture: saved %s%s", names, " (rescue folder)" if saved.rescued else "")
        if saved.counter:
            if self.last and saved.raw is None and self.last["counter"] == saved.counter:
                self.last["exts"].update(exts)     # a late file joined the last shot: keep that shot's data
            else:
                self.last = {"mono": self.mono(), "when": saved.when, "counter": saved.counter,
                             "has_raw": saved.raw is not None, "exts": set(exts)}
        if not saved.rescued:
            self._ok()
        if self.on_saved:
            try:
                self.on_saved(saved)
            except Exception:
                log.exception("on_saved callback failed")
        if saved.raw and self.handoff is not None and self.settings.hands_off:
            self.handoff.submit(saved.raw)
        return saved

    # ---- warnings and clean-up

    def _warn(self, text):
        log.warning("capture: %s", text)
        self.warning = text
        if self.on_warning:
            self.on_warning(text)

    def _ok(self):
        if self.warning:
            self.warning = ""
            if self.on_warning:
                self.on_warning("")

    def clean_stale(self):
        """Remove temporary files of a killed worker (older than STALE_SECONDS) from the destination folder."""
        now = time.time()
        try:
            for entry in os.scandir(self.settings.shot_folder):
                if entry.name.startswith(PART_PREFIX) and entry.name.endswith(PART_SUFFIX) and entry.is_file():
                    if now - entry.stat().st_mtime > STALE_SECONDS:
                        os.unlink(entry.path)
                        log.info("capture: removed the old temporary file %s", entry.name)
        except OSError:
            pass
