# 2.5
"""The editor screen (spec chapters 3 and 4): menu bar, navigator, history and export on the left, the image in the
middle (a film strip under it; a click on another photo there puts it beside this one to compare), tools and
histogram on the right, and its own status bar.

The view holds the state of one photo (history, working edits, save state) and asks the background threads of
app/editor/ui/workers.py for every picture. The window around it only switches between Shoot and this view."""

import copy
import json
import logging
import math
from datetime import datetime
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QImage, QKeySequence
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QInputDialog, QLabel, QMenuBar, QScrollArea, QStackedWidget,
                               QVBoxLayout, QWidget)

from app.editor import card, coloreq, export, geometry, history, levels, params, recent, shots, sidecar, units
from app.editor.ui import dialogs
from app.editor.ui.canvas import DROP, MARGIN, Canvas, Layer, qimage_of
from app.editor.ui.card_mode import CardMode
from app.editor.ui.compare import Column, Compare
from app.editor.ui.sensor import ADVICE, SensorOverlay
from app.editor.ui.crop import CropMode, PickerMode
from app.editor.ui.filmstrip import Filmstrip
from app.editor.ui.guides import PerspectiveMode
from app.editor.ui.metadata import MetadataPanel
from app.editor.ui.navigator import Navigator
from app.editor.ui.panels import ExportPanel, HistogramBox, HistoryPanel, StatusBar, set_on
from app.editor.ui.tone_modes import EqMode, LevelsPickMode
from app.editor.ui.tools import ToolsPanel
from app.editor.ui.widgets import Section, button
from app.editor.ui.workers import ExportThread, RenderThread
from app.settings import SETTINGS_PATH
from app.settings import save as save_settings
from app.shotinfo import read_shot
from app.ui import theme

log = logging.getLogger("shoot.editor")

LEFT_WIDTH, RIGHT_WIDTH = 300, 360
LOUPE_SIZE = 220                # logical pixels
LOUPE_MAGNIFY = 4.0             # times the present view (spec 6.3.5)
FRAME_SIZE = 320                # logical pixels: the frame that stays open on a clicked corner
FRAME_PIXEL = 3                 # there one pixel of the photo is at least this many screen pixels
MESSAGE_MS = 10000
NO_MARGIN_CHANGE = None


# only for the editor screen: grey sliders and scroll bars (nothing coloured near the image)
STYLE = f"""
QCheckBox {{ background: transparent; }}
QSlider {{ background: transparent; }}
QSlider::groove:horizontal {{ height: 4px; background: {theme.METER_TRACK}; border-radius: 2px; }}
QSlider::handle:horizontal {{ width: 10px; margin: -6px 0; background: {theme.TEXT}; border: 1px solid
    {theme.OVERLAY_DARK}; border-radius: 3px; }}
QSlider::handle:horizontal:disabled {{ background: {theme.BUTTON_HOVER}; }}
QScrollBar:vertical {{ background: {theme.PANEL}; width: 10px; margin: 0; border: none; }}
QScrollBar::handle:vertical {{ background: {theme.BUTTON_HOVER}; min-height: 30px; border-radius: 4px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; border: none; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: none; }}
"""


def label_for(tool, edits):
    """The name of a history step: the tool and its value (spec 4.3)."""
    if tool == "exposure":
        return f"Exposure {edits['exposure']:+.2f} EV"
    if tool in params.CHANNELS:
        return f"{tool.capitalize()} {edits[tool]:+.2f} EV"
    if tool == "black":
        return f"Blacks {edits[tool]:+d}"
    if tool in ("contrast", "clarity", "structure"):
        return f"{tool.capitalize()} {edits[tool]:+d}"
    if tool == "wb":
        wb = edits["wb"]
        if wb["mode"] != "custom":
            return "White balance as shot"
        return f"White balance {wb['temp']:.0f} K, tint {wb['tint']:+.0f}"
    if tool == "scale":
        return "Scale"
    if tool == "frame":
        return f"Frame {units.fmt_number(edits['frame']['width_mm'], 1)} mm" if edits["frame"]["on"] else "Frame off"
    return {"levels": "RGB levels", "coloreq": "Colour equalizer", "lens": "Lens correction", "lens-amount": "Lens correction", "perspective": "Perspective",
            "crop": "Crop"}.get(tool, tool.capitalize())


class EditorView(QWidget):
    quit_requested = Signal()
    settings_requested = Signal()
    folder_requested = Signal(object)
    title_changed = Signal(str)
    export_finished = Signal()

    def __init__(self, settings, backend=None, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.worker = RenderThread(self, backend)
        self.worker.opened.connect(self._opened)
        self.worker.open_failed.connect(self._open_failed)
        self.worker.rendered.connect(self._rendered)
        self.worker.histogram_ready.connect(self._histogram_ready)
        self.worker.picked.connect(self._picked)
        self.worker.card_done.connect(self._card_done)
        self.worker.sensor_done.connect(self._sensor_done)
        self.worker.levels_done.connect(self._levels_done)
        self.worker.eq_map_done.connect(self._eq_map_done)
        self.worker.failed.connect(self.message)
        self.worker.start()
        self.exporter = None
        self._serial = 0
        self._file = 0                      # counts opened files; late results of an earlier one are dropped
        self._reset_state()
        self._build()
        self._message_timer = QTimer(self)
        self._message_timer.setSingleShot(True)
        self._message_timer.timeout.connect(lambda: self.status.message.setText(""))
        self._sync()

    def _reset_state(self):
        self.picture = None
        self.path = self.sht_path = None
        self.history = None
        self.work = None
        self.mode = None
        self.opening = False
        self._sidecar = None                # the dictionary read from the .sht
        self._keep_damaged = False
        self._saved_edits = None
        self._sha = None
        self._created = None
        self.last_export = None
        self._asked = {}                    # slot -> what was asked for last
        self._shown = {}                    # slot -> serial of the layer on the screen
        self._exported = []
        self._loupe_at = None
        self._sensor_asked = None           # what the light sensor was last asked to read
        self._shot = None                   # shutter, aperture, ISO of the open photo (for compare)
        self.frame_pixels = 1
        self.eq_view = None                 # "weight" or "change": the picture explains the colour equalizer
        self.eq_map = None                  # hue and brightness of every place, for pointing at the picture
        self._eq_map_asked = None
        self._levels_asked = None           # what the histogram of RGB levels was made for
        self._levels_wanted = None          # a picker or Auto that is waiting for its measurement

    # ================================================================ building

    def _build(self):
        self.setStyleSheet(STYLE)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)
        v.addWidget(self._menu())
        h = QHBoxLayout()
        h.setContentsMargins(4, 0, 4, 0)
        h.setSpacing(4)
        v.addLayout(h, 1)

        self.canvas = Canvas()
        self.canvas.ruler = self.ruler
        self.canvas.view_changed.connect(self._view_changed)
        self.canvas.zoom_changed.connect(self._update_status)

        left = QFrame()
        left.setObjectName("panel")
        left.setFixedWidth(LEFT_WIDTH)
        lv = QVBoxLayout(left)
        lv.setContentsMargins(4, 4, 4, 4)
        lv.setSpacing(4)
        self.navigator = Navigator(self.canvas)
        self.history_panel = HistoryPanel()
        self.history_panel.step_chosen.connect(self.go_to_step)
        self.metadata = MetadataPanel()
        self.export_panel = ExportPanel()
        self.export_panel.export_requested.connect(self.export_now)
        self.export_panel.show_requested.connect(self._show_export_folder)
        self.left_sections = {}
        for name, widget in (("Navigator", self.navigator), ("History", self.history_panel),
                             ("Metadata", self.metadata), ("Export", self.export_panel)):
            section = self.left_sections[name] = Section(name, flush=True)
            section.body.addWidget(widget)
            lv.addWidget(section)
        self.left_filler = QWidget()
        self.left_filler.setObjectName("row")
        lv.addWidget(self.left_filler)
        h.addWidget(left)

        self.column = Column(self.canvas)
        self.compare = Compare(self)
        self.compare.column.close_button.clicked.connect(self.close_compare)
        self.canvas.navigated.connect(lambda: self._link(self.canvas, self.compare.canvas))
        self.canvas.panned.connect(lambda delta: self._link(self.canvas, self.compare.canvas))
        self.compare.canvas.navigated.connect(lambda: self._link(self.compare.canvas, self.canvas))
        self.compare.canvas.panned.connect(self._line_up)
        self.compare.canvas.double_clicked.connect(self._undo_line_up)
        self._linking = False
        pictures = QWidget()
        ph = QHBoxLayout(pictures)
        ph.setContentsMargins(0, 0, 0, 0)
        ph.setSpacing(4)
        ph.addWidget(self.column, 1)
        ph.addWidget(self.compare.column, 1)
        self.centre = QStackedWidget()
        self.centre.addWidget(pictures)
        self.centre.addWidget(self._error_page())
        self.filmstrip = Filmstrip()
        self.filmstrip.chosen.connect(self.open_compare)
        self.filmstrip.edit_requested.connect(self.edit_from_strip)
        middle = QVBoxLayout()
        middle.setSpacing(4)
        middle.addWidget(self.centre, 1)
        middle.addWidget(self.filmstrip)
        h.addLayout(middle, 1)

        right = QFrame()
        right.setObjectName("panel")
        right.setFixedWidth(RIGHT_WIDTH)
        rv = QVBoxLayout(right)
        rv.setContentsMargins(1, 1, 1, 6)
        rv.setSpacing(2)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setStyleSheet(f"QScrollArea, QScrollArea > QWidget > QWidget {{ background: {theme.PANEL}; }}")
        self.tools = ToolsPanel(self)
        self.scroll.setWidget(self.tools)
        rv.addWidget(self.scroll, 1)
        self.histogram = HistogramBox()
        self.histogram.graph.value_of = lambda key: self.work[key]
        self.histogram.graph.changed.connect(self.tools._tone)
        self.histogram.graph.committed.connect(lambda key: self.commit(key, None))
        self.histogram_section = Section("Histogram", flush=True)
        self.histogram_section.body.addWidget(self.histogram)
        line = QHBoxLayout()
        line.setContentsMargins(4, 0, 4, 0)
        line.addWidget(self.histogram_section)
        rv.addLayout(line)
        self.reset_button = button("Reset all", "All edits back to those of a new photo")
        self.reset_button.clicked.connect(self.reset_all)
        line = QHBoxLayout()
        line.setContentsMargins(8, 4, 8, 0)
        line.addWidget(self.reset_button)
        rv.addLayout(line)
        h.addWidget(right)
        self.left_panel, self.right_panel = left, right

        self._build_sections()

        self.sensor = SensorOverlay(Path(self.settings.path or SETTINGS_PATH).parent / "editor_light_sensor.json",
                                    self._sensor_changed, self._sensor_released)
        self.sensor_on = False
        self.tools.sensor_size.put(self.sensor.sensor.size)

        self.status = StatusBar()
        self.status.fit_button.clicked.connect(self.canvas.fit)
        self.status.before_button.clicked.connect(lambda: self.set_before(not self.canvas.split))
        v.addWidget(self.status)

    # ---- the boxes of the two sidebars, which remember whether they are open

    def _build_sections(self):
        tools = self.tools
        self.sections = {s.title: s for s in (*self.left_sections.values(), tools.lens_section, tools.rotate_section,
                                              tools.perspective_section, tools.crop_section, tools.scale_section,
                                              tools.frame_section, tools.card_section, tools.wb_section, tools.tone, tools.sensor_section,
                                              tools.levels.section, tools.coloreq.section,
                                              self.histogram_section)}
        try:
            opened = set(json.loads(self.sections_path().read_text()))
        except (OSError, ValueError, TypeError):
            opened = set()                  # the first start: all closed
        for name, section in self.sections.items():
            section.set_open(name in opened)
            section.toggled.connect(lambda on, s=section: self._section_toggled(s))
        self._share_left()

    def close_right_boxes(self):
        """The editor is opened with every box of the right sidebar closed. Those of the left one stay as they were."""
        left = set(self.left_sections.values())
        for section in self.sections.values():
            if section.is_open and section not in left and not section.held:
                section.set_open(False)
                self._section_toggled(section)
        self.scroll.verticalScrollBar().setValue(0)

    def sections_path(self):
        return Path(self.settings.path or SETTINGS_PATH).parent / "editor_sections.json"

    def _section_toggled(self, section):
        if section is self.tools.sensor_section and not section.is_open and self.sensor_on:
            self.set_sensor_on(False)                   # a closed box leaves nothing on the photo
        if section in (self.tools.levels.section, self.tools.coloreq.section):
            self._tone_box_toggled(section)
        self._share_left()
        try:
            path = self.sections_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps([name for name, s in self.sections.items() if s.is_open]))
        except OSError as e:
            log.warning("the open boxes could not be remembered: %s", e)
        if section.is_open and self.tools.isAncestorOf(section):
            QTimer.singleShot(50, lambda: self._reveal(section))

    def _share_left(self):
        """History and Metadata share the room that is free in the left sidebar while they are open."""
        layout = self.left_panel.layout()
        grow = {"History": 1, "Metadata": 2}
        for name, section in self.left_sections.items():
            layout.setStretchFactor(section, grow.get(name, 0) if section.is_open else 0)
        free = not any(self.left_sections[name].is_open for name in grow)
        self.left_filler.setVisible(free)
        layout.setStretchFactor(self.left_filler, 1 if free else 0)

    def _reveal(self, section):
        """Scroll until the box just opened is in view, keeping its title on the screen."""
        bar = self.scroll.verticalScrollBar()
        needed = section.y() + section.height() - self.scroll.viewport().height()
        if needed > bar.value():
            bar.setValue(min(needed, section.y()))

    def _error_page(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.addStretch(1)
        self.error_label = QLabel("")
        self.error_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.error_label.setWordWrap(True)
        v.addWidget(self.error_label)
        back = button("Back to Shoot")
        back.clicked.connect(self.quit_requested.emit)
        line = QHBoxLayout()
        line.addStretch(1)
        line.addWidget(back)
        line.addStretch(1)
        v.addLayout(line)
        v.addStretch(1)
        self.back_button = back
        return page

    def _menu(self):
        bar = QMenuBar()
        bar.setNativeMenuBar(False)
        self.menubar = bar

        def act(menu, text, slot, keys=None, checkable=False):
            a = QAction(text, self)
            if keys:
                a.setShortcut(QKeySequence(keys))
            a.setCheckable(checkable)
            a.triggered.connect(slot)
            menu.addAction(a)
            return a

        m = bar.addMenu("File")
        self.act_open = act(m, "Open…", lambda: self.open_dialog(), "Ctrl+O")
        self.recent_menu = m.addMenu("Open recent")
        self.recent_menu.aboutToShow.connect(self.fill_recent)
        self.act_save = act(m, "Save", lambda: self.save(), "Ctrl+S")
        self.act_save_as = act(m, "Save As…", lambda: self.save_as(), "Ctrl+Shift+S")
        self.act_export = act(m, "Export", lambda: self.export_now(), "Ctrl+E")
        m.addSeparator()
        act(m, "Settings…", lambda: self.settings_requested.emit())
        m.addSeparator()
        self.act_quit = act(m, "Quit editor", lambda: self.quit_requested.emit(), "Ctrl+Q")
        m = bar.addMenu("Edit")
        self.act_undo = act(m, "Undo", lambda: self.undo(), "Ctrl+Z")
        self.act_redo = act(m, "Redo", lambda: self.redo(), "Ctrl+Shift+Z")
        m.addSeparator()
        self.act_reset = act(m, "Reset all edits", lambda: self.reset_all())
        m = bar.addMenu("View")
        self.act_fit = act(m, "Fit", lambda: self.canvas.fit())
        self.act_before = act(m, "Before / after", lambda on: self.set_before(on), "B", checkable=True)
        return bar

    def fill_recent(self):
        self.recent_menu.clear()
        items = recent.load(self.recent_path())
        for p in items:
            a = self.recent_menu.addAction(f"{recent.shown(p).name}   —   {p.parent}")
            a.triggered.connect(lambda checked=False, path=p: self.open_file(path))
        if not items:
            self.recent_menu.addAction("No files yet").setEnabled(False)
        else:
            self.recent_menu.addSeparator()
            self.recent_menu.addAction("Clear list").triggered.connect(lambda: recent.clear(self.recent_path()))

    def recent_path(self):
        return Path(self.settings.path or SETTINGS_PATH).parent / "recent.json"

    # ================================================================ opening

    def open_dialog(self):
        folder = self.path.parent if self.path else self.settings.shot_folder
        name = dialogs.open_file(self, folder)
        if name:
            self.open_file(Path(name))

    def ask_unsaved(self):
        return dialogs.unsaved(self, self.shown_name())

    def confirm_leave(self):
        """Before the photo goes away: True when there is nothing to lose (or the user saved or discarded)."""
        if self.mode is not None:
            self.finish_mode(False)
        if not self.is_dirty():
            return True
        answer = self.ask_unsaved()
        if answer == "save":
            return self.save()
        return answer == "discard"

    def open_file(self, path):
        """Open a photo (RAW, JPEG, PNG, WebP, TIFF) or a .sht file, asking about unsaved changes first. False when the user cancelled."""
        path = Path(path).absolute()
        if not self.confirm_leave():
            return False
        self.close_file(keep_compare=True)
        self.centre.setCurrentIndex(0)
        sht, data, raw = None, None, path
        note = ""
        if sidecar.is_sidecar(path):
            sht = path
            try:
                data = sidecar.read(path)
            except sidecar.SidecarError as e:
                self._keep_damaged = True
                note = f"{e} The photo is opened without edits."
            raw = sidecar.find_raw(path, data)
            if raw is None and path.exists():
                chosen = dialogs.find_raw(self, path)
                if chosen is None:
                    self._open_failed(self._file, f"The photo of {path.name} was not found.")
                    return True
                raw = Path(chosen)
                self._relocated = True
            if raw is None:
                self._open_failed(self._file, f"The file {path} does not exist.")
                return True
        else:
            sht = sidecar.path_for(path)
            if sht.exists():
                try:
                    data = sidecar.read(sht)
                except sidecar.SidecarError as e:
                    self._keep_damaged = True
                    note = f"{e} The photo is opened without edits."
        if not Path(raw).is_file():
            self._open_failed(self._file, f"The file {raw} does not exist.")
            return True
        if note:
            dialogs.warn(self, "Edit file", note)
        self.path, self.sht_path, self._sidecar = Path(raw), sht, data
        self.opening = True
        if self.compare.path == self.path:
            self.close_compare()
        self.compare.set_shift(None)            # it was lined up with the photo before
        self._shot = read_shot([self.path])
        self.column.name.setText(f"{self.path.name} — editing")
        self.column.show_info([])
        self.filmstrip.show_folder_of(self.path)
        self.filmstrip.set_compared(self.compare.path)
        self.metadata.show_file(self.path)
        self.canvas.message = f"Opening {self.path.name}…"
        self.canvas.update()
        self._file += 1
        self.worker.open(self._file, self.path, self.settings.tuning, self.settings.default_ppi)
        self._sync()
        return True

    def close_file(self, keep_compare=False):
        """Forget the photo (the caller has asked about unsaved changes). keep_compare: another photo is about to
        be opened, so the one beside it stays, and the strip too."""
        if not keep_compare:
            self.close_compare()
            self.filmstrip.clear_strip()
        self._file += 1
        self.worker.close_picture()
        self._reset_state()
        self._relocated = False
        self.canvas.mode = None
        self.canvas.margin = MARGIN
        self.canvas.split = False
        self.canvas.message = ""
        self.canvas.clear()
        self.sensor.sensor.reset()
        self._show_sensor()
        self.navigator.set_image(None)
        self.metadata.clear()
        self.histogram.set_data(None)
        self.tools.levels.graph.set_histogram(None)
        self.tools.coloreq.graph.set_marker(None)
        self.tools.coloreq.graph.set_pinned(None)
        self.export_panel.set_done(False)
        if self.exporter is not None:
            self.export_panel.set_busy(True)
        self.status.message.setText("")
        self.centre.setCurrentIndex(0)
        self._sync()

    def _open_failed(self, serial, text):
        if serial != self._file:
            return
        log.warning("editor: %s", text)
        self.close_file()
        self.error_label.setText(text)
        self.centre.setCurrentIndex(1)

    def new_edits(self, developed=None):
        s = self.settings
        if developed is None:
            developed = self.picture is not None and self.picture.developed
        # a JPEG, PNG, WebP or TIFF is a finished picture: no lens correction and no frame unless asked for
        return params.defaults(s.lens_correction_on and not developed, s.frame_on and not developed,
                               s.frame_width_mm, s.frame_color)

    def new_export_options(self):
        s = self.settings
        options = export.clean_options({"format": s.export_format, "quality": s.jpeg_quality, "space": s.export_space,
                                        "folder": s.export_folder, "ig": s.instagram_on, "ig_9x16": s.instagram_9x16,
                                        "ig_1x1": s.instagram_1x1})
        if self.of_session():
            options.update(folder="", beside=True)      # photo, .sht and exports together in the session folder
        return options

    def of_session(self):
        """True for a photo that lies in the session folder."""
        s = self.settings
        return self.path is not None and s.in_session and self.path.parent.resolve() == s.shot_folder.resolve()

    def _opened(self, serial, opened):
        if serial != self._file:
            return
        data = self._sidecar
        if data is not None and opened.sha256 and not sidecar.matches(data, opened.size, opened.sha256):
            if not dialogs.other_raw(self):
                self._open_failed(serial, "This edit file was made for a different RAW file.")
                return
        self.picture, self._sha, self.opening = opened.picture, opened.sha256, False
        base = self.new_edits()
        options = self.new_export_options()
        if data is not None:
            current = params.clean(data.get("edits"), base)
            self.history = history.History.from_json(data.get("history"), current, base)
            self._created = data.get("created")
            last = data.get("last_export")
            if isinstance(last, dict):
                self.last_export = last
                options = export.clean_options(last.get("options"), options)
        else:
            self.history = history.History(base)
        self.work = self.history.edits
        self._saved_edits = self.history.edits
        self.export_panel.set_options(options, self.path)
        self.export_panel.set_busy(self.exporter is not None)
        self.canvas.message = ""
        self.canvas.fit()
        opened_as = self.path
        if self.sht_path is not None and (self.sht_path.parent != self.path.parent or self.other_name()):
            opened_as = self.sht_path
            if getattr(self, "_relocated", False) and data is not None:
                self.save()                             # remember where the RAW is now (spec 7.3)
        recent.add(self.recent_path(), opened_as)
        self._sync()
        self._link(self.canvas, self.compare.canvas)
        log.info("editor: %s ready", self.path.name)

    # ================================================================ the film strip and compare

    def open_compare(self, path):
        """Show this photo beside the one being edited (a click on the film strip)."""
        path = Path(path).absolute()
        if self.path is None or path == self.path:
            return
        if not path.is_file():
            self.filmstrip.scan()
            return
        if self.compare.path is None:
            self.set_before(False)
            self.canvas.setMinimumSize(200, 200)
            self.column.set_compare(True)
            self.compare.column.set_compare(True)
            self.compare.column.show()
        self.compare.show(path)
        self.filmstrip.set_compared(path)
        self.act_before.setEnabled(False)
        self.status.before_button.setEnabled(False)
        self.show_compare_info()

    def close_compare(self):
        """Back to the normal editing screen."""
        if self.compare.path is None:
            return
        self.compare.close()
        self.compare.column.hide()
        self.column.set_compare(False)
        self.canvas.setMinimumSize(400, 300)
        self.filmstrip.set_compared(None)
        ready = self.picture is not None and self.history is not None
        self.act_before.setEnabled(ready)
        self.status.before_button.setEnabled(ready)

    def edit_from_strip(self, path):
        """A double click on the film strip: edit that photo."""
        if Path(path) != self.path:
            self.open_file(path)

    def _link(self, source, other):
        """Zoom and place of one canvas go to the other (compare), keeping them lined up."""
        if self._linking or self.compare.path is None or not source.has_picture:
            return
        self._linking = True
        shift = self.compare.shift
        if shift is not None and source is self.compare.canvas:
            shift = -shift
        other.follow(source, shift)
        self._linking = False

    def _line_up(self, delta):
        """The compared picture was dragged: it moved alone, and keeps this place beside the other from now on.
        delta: how far it moved, as fractions; a direction in which it could not move keeps what it had."""
        left, right = self.canvas, self.compare.canvas
        moved_x, moved_y = abs(delta.x()) > 1e-12, abs(delta.y()) > 1e-12
        if self.compare.path is None or not (left.has_picture and right.has_picture) or not (moved_x or moved_y):
            return

        def pixels(canvas, center):
            return QPointF(center.x() * canvas.image_w, center.y() * canvas.image_h)

        mine, now = pixels(left, left.center), pixels(right, right.center)
        shift = self.compare.shift
        shift = pixels(right, right.center - delta) - mine if shift is None else QPointF(shift)
        if moved_x:
            shift.setX(now.x() - mine.x())
        if moved_y:
            shift.setY(now.y() - mine.y())
        self.compare.set_shift(shift)

    def _undo_line_up(self):
        if self.compare.shift is not None:
            self.compare.set_shift(None)
            self._link(self.canvas, self.compare.canvas)

    def show_compare_info(self):
        """The settings under both pictures, with what differs standing out."""
        if self.compare.path is None:
            return
        mine, theirs = [], self.compare.settings()
        if self.picture is not None and self.work is not None:
            geo = self.geometry("final")
            mine = shots.settings(self.work, self._shot, self.as_shot(), geo.size)
        differing = set()
        if mine and theirs:
            differing = {a[0] for a, b in zip(mine, theirs) if a[1] != b[1]}
        self.column.show_info(mine, differing)
        self.compare.column.show_info(theirs or [], differing)

    # ================================================================ edits and history

    def geometry(self, variant="final"):
        return geometry.Geometry(self.picture.W, self.picture.H, self.work, self.settings.default_ppi, variant)

    def ruler_ppi(self):
        return self.geometry("final").ppi

    def ruler(self):
        """What the canvas's rulers need: the unit, the resolution and, in a tool that shows the picture before
        cropping and scaling, how many of its pixels make one of the finished picture."""
        geo = self.geometry("final")
        factor, border = (1.0, 1.0), geo.frame_px if geo.inside else 0
        if self._variant() == "nocrop":                 # no frame is drawn there
            factor, border = (geo.crop[2] / geo.out_w, geo.crop[3] / geo.out_h), 0
        return self.settings.length_unit, geo.ppi, factor, border

    def original_aspect(self):
        w, h = geometry.rotated_size(self.picture.W, self.picture.H, self.work["rotation"])
        return w / h

    def as_shot(self):
        """(temperature, tint) the White balance tool starts at: the camera's, or the card profile's."""
        profile = self.work.get("card") if self.work else None
        if profile and not self.picture.developed:
            return self.picture.wb.from_mul(profile["mul"])
        return self.picture.as_shot

    def preview(self, change):
        """A change while it is being made: shown, not yet in the history."""
        if self.picture is None:
            return
        change(self.work)
        self.tools.update_from()
        self.refresh()

    def commit(self, tool, label=None, merge=True):
        """The working edits become a step of the history."""
        if self.picture is None or self.history is None:
            return
        self.history.add(tool, label or label_for(tool, self.work), self.work, merge)
        self.work = self.history.edits
        self._sync()

    def apply(self, tool, label, change, merge=True):
        if self.picture is None:
            return
        change(self.work)
        self.commit(tool, label, merge)

    def rotate(self, clockwise):
        if self.picture is None or self.mode is not None:
            return
        self.work = geometry.rotate_edits(self.work, clockwise)
        self.commit("rotate", "Rotate right" if clockwise else "Rotate left", merge=False)
        self.canvas.fit()

    def work_changed(self):
        """A tool mode has changed the working edits."""
        self.tools.update_from()
        self.refresh()
        if self.mode is not None and self.mode.name == "perspective" and self.mode.pinned is not None:
            self.show_loupe_at_corner(self.mode.pinned)
        self.canvas.update()

    def _blocking_mode(self):
        """A tool that holds an unfinished change is open."""
        return self.mode is not None and not getattr(self.mode, "passive", False)

    def _move(self, move):
        if self.history is None or self._blocking_mode():
            return
        if move():
            self.work = self.history.edits
            self._sync()

    def undo(self):
        self._move(lambda: self.history.undo())

    def redo(self):
        self._move(lambda: self.history.redo())

    def go_to_step(self, index):
        self._move(lambda: self.history.go(index))

    def reset_all(self):
        if self.picture is None:
            return
        if self.mode is not None:
            self.finish_mode(False)
        self.work = self.new_edits()
        self.commit("reset", "Reset all edits")

    def settings_changed(self):
        """The settings dialog was applied."""
        self.canvas.update()
        self.compare.canvas.update()            # the rulers: the length unit may have changed
        if self.picture is not None:
            self._asked.clear()
            self._sync()

    def choose_lens(self):
        info = self.picture.lens_info(self.work["lens"])
        dialog = dialogs.LensDialog(info, self.work["lens"]["profile"], self)
        if dialog.exec():
            profile = dialog.result_profile
            self.apply("lens", "Lens profile", lambda e: e["lens"].update(profile=profile, on=True))

    # ================================================================ tool modes

    # ---- the light sensor

    def set_sensor_on(self, on):
        self.sensor_on = bool(on)
        self.canvas.sensor = self.sensor if self.sensor_on else None
        set_on(self.tools.sensor_button, self.sensor_on)
        self.tools.sensor_readout.setVisible(self.sensor_on)
        self.tools.sensor_size.setVisible(self.sensor_on)
        self.sensor.sensor.reset()
        self._sensor_asked = None
        self._show_sensor()
        self._ask_sensor()
        self.canvas.update()

    def set_sensor_size(self, size):
        self.sensor.sensor.set_size(size)
        self._sensor_changed()
        self.canvas.update()

    def _ask_sensor(self):
        """Have the boxes read again when they, or what they lie on, have changed."""
        if not self.sensor_on or self.picture is None or self.work is None or self.mode is not None:
            return
        if self.picture.developed:
            self._show_sensor()
            return
        sensor, geo = self.sensor.sensor, self.geometry("final")
        aspect = geo.out_w / geo.out_h
        boxes = [sensor.box(i, aspect) for i in range(len(sensor.positions))]
        e = self.work
        key = json.dumps([self._file, boxes, e["lens"], e["rotation"], e["perspective"], e["crop"], e["scale"]],
                         sort_keys=True)
        if key == self._sensor_asked:
            return
        self._sensor_asked = key
        self.worker.request("sensor", {"edits": copy.deepcopy(e), "boxes": boxes, "file": self._file,
                                       "ppi": self.settings.default_ppi})

    def _sensor_changed(self):
        self._ask_sensor()
        self._show_sensor()

    def _sensor_released(self):
        self.sensor.save()

    def _sensor_done(self, answer):
        if not self.sensor_on or answer["file"] != self._file or self.picture is None:
            return
        self.sensor.sensor.set_values(answer["values"], answer["bright"], answer["dark"])
        self._show_sensor()
        self.canvas.update()

    def _show_sensor(self):
        if not self.sensor_on:
            return
        waiting, extra = "Reading the RAW...", ""
        if self.picture is None:
            waiting = "No photo open"
        elif self.picture.developed:
            waiting = "Only for RAW files"
        else:
            lens = self.work["lens"]
            has_profile = self.picture.lens_info(lens).lens is not None
            if not (lens["on"] and lens["vignetting"] and has_profile):
                extra = "Lens vignetting is not corrected: the corners read darker than the light is."
        self.tools.sensor_readout.put(self.sensor.sensor.reading, waiting, advice=ADVICE, extra=extra)

    # ---- colour card (spec 6.11)

    def card_folder(self):
        return Path(self.settings.path or SETTINGS_PATH).parent / "card_profiles"

    def saved_cards(self):
        return card.saved(self.card_folder())

    def use_card(self, profile):
        """Use a profile (None: the camera's own colour) for this photo."""
        if self.picture is None or self.picture.developed or profile == self.work["card"]:
            return
        if profile is None:
            self.apply("card", "Colour card off",
                       lambda e: e.update(card=None, exposure=0.0, wb=dict(params.WB_DEFAULT)), merge=False)
            return
        camera = str(self.picture.raw.meta.get("Model", ""))
        if profile["camera"] != camera:
            self.message(f"{profile['name']} was made with the {profile['camera'] or 'unknown camera'}, this photo "
                         f"with the {camera or 'unknown camera'}: not applied.", warn=True)
            self.tools.update_from()
            return
        exposure, difference = card.exposure_for(profile, self.picture.raw.meta)
        self.apply("card", f"Colour card: {profile['name']}",
                   lambda e: e.update(card=copy.deepcopy(profile), exposure=exposure, wb=dict(params.WB_DEFAULT)),
                   merge=False)
        if difference:
            self.message(f"Shutter, aperture or ISO differ from the card shot: exposure corrected by "
                         f"{difference:+.2f} EV.")

    def set_card_type(self, name):
        if self.mode is not None and self.mode.name == "card":
            self.mode.set_card(name)

    def request_card_fit(self, mode):
        self.worker.request("card", {"edits": copy.deepcopy(self.work), "points": copy.deepcopy(mode.points),
                                     "card": mode.card, "file": self._file, "token": mode.token})

    def card_state_changed(self):
        self.tools.update_from()
        self.canvas.update()
        if self.mode is not None and self.mode.name == "card":
            self._show_card_box()

    def _show_card_box(self):
        """The report and the buttons must be on the screen; after the panel has taken its new height."""
        QTimer.singleShot(50, lambda: self.scroll.ensureWidgetVisible(self.tools.card_apply, 0, 12))

    def _card_done(self, answer):
        mode = self.mode
        if (answer["file"] != self._file or mode is None or mode.name != "card" or answer["token"] != mode.token):
            return
        mode.result, mode.error = answer.get("result"), answer.get("error", "")
        self.card_state_changed()

    def ask_card_name(self, suggested):
        name, ok = QInputDialog.getText(self, "Card profile", "Name of the profile:", text=suggested)
        return name.strip() if ok else ""

    def apply_card(self):
        """Save the profile of the calibration and use it on this photo."""
        mode = self.mode
        if mode is None or mode.name != "card" or not mode.can_apply():
            return False
        short = card.CARDS[mode.card]["name"].split(" (")[0]
        name = self.ask_card_name(f"{datetime.now():%Y-%m-%d %H.%M} {short}")
        if not name or self.mode is not mode:
            return False
        meta = self.picture.raw.meta
        try:
            name = card.free_name(self.card_folder(), name)
            profile = card.make(name, mode.card, str(meta.get("Model", "")), meta, mode.result)
            card.save(self.card_folder(), profile)
        except card.CardError as e:
            dialogs.warn(self, "Colour card", str(e))
            return False
        self.finish_mode(False)
        self.use_card(profile)
        return True

    def rename_card(self):
        current = self.work["card"] if self.work else None
        if not current:
            return
        name = self.ask_card_name(current["name"])
        if not name or name == current["name"]:
            return
        try:
            name = card.rename(self.card_folder(), current["name"], name)
        except card.CardError as e:
            dialogs.warn(self, "Colour card", str(e))
            return
        profile = next((p for p in self.saved_cards() if p["name"] == name), None)
        if profile:
            self.apply("card", f"Colour card: {name}", lambda e: e.update(card=profile), merge=False)

    def delete_card(self):
        current = self.work["card"] if self.work else None
        if not current:
            return
        try:
            card.delete(self.card_folder(), current["name"])
        except card.CardError as e:
            dialogs.warn(self, "Colour card", str(e))
            return
        self.message(f"Deleted the saved profile {current['name']}. This photo keeps its copy.")
        self.tools.update_from()

    def start_mode(self, name):
        if self.picture is None or self.mode is not None and self.mode.name == name:
            return
        self.eq_view = None
        if name == "card" and self.picture.developed:
            return
        if self.mode is not None:
            self.finish_mode(False)
        self.set_before(False)
        if name == "perspective":
            self.mode = PerspectiveMode(self)
        elif name == "crop":
            self.mode = CropMode(self)
            self.tools.fill_ratios(self.mode.ratio, self.work["perspective"]["real_size"])
        elif name == "card":
            self.mode = CardMode(self, self.tools.card_type.currentData())
        else:
            self.mode = PickerMode(self)
        self.canvas.mode = self.mode
        if self.mode.margin is not None:
            self.canvas.margin = self.mode.margin
            self.canvas.fit()
        self.canvas.setFocus()
        if name == "card":
            self.canvas.fit()
        self._sync()
        if name == "crop":
            self.update_crop_info()
        elif name == "card":
            self._show_card_box()

    def toggle_picker(self):
        if self.mode is not None and self.mode.name == "wb":
            self.finish_mode(False)
        else:
            self.start_mode("wb")

    def finish_mode(self, keep):
        mode, self.mode = self.mode, None
        if mode is None:
            return
        self.canvas.mode = None
        self.canvas.loupe = None
        self._loupe_at = None
        self._drop_around()
        self.canvas.unsetCursor()
        if mode.name == "card":
            self.worker.cancel("card")
        if mode.margin is not None:
            self.canvas.margin = MARGIN
        if keep and mode.name == "perspective":
            mode.keep()
            self._crop_to_guides()
            self.commit("perspective")
        elif keep and mode.name == "crop":
            self.commit("crop")
        else:
            self.work = self.history.edits
        if mode.margin is not None or mode.name == "card":
            self.canvas.fit()
        self._sync()

    def _crop_to_guides(self):
        pers = self.work["perspective"]
        rect = geometry.guide_rect(pers)
        previous = geometry.guide_rect(self.history.edits["perspective"])
        placed = any(c is not None for c in pers["corners"])
        if pers["crop_to_guides"] and rect and placed:
            self.work["crop"] = {"rect": rect, "ratio": "artwork" if pers["real_size"] else "free"}
        elif previous and self.work["crop"]["rect"] == previous:        # the crop came from the guides
            self.work["crop"] = {"rect": None, "ratio": "free"}

    def update_crop_info(self):
        if self.mode is None or self.mode.name != "crop":
            return
        geo = self.geometry("final")
        unit, res = self.settings.length_unit, self.settings.resolution_unit
        self.tools.crop_info.setText(units.fmt_size(geo.crop[2], geo.crop[3], geo.ppi, unit, res))

    # ---- RGB levels and the colour equalizer

    def _passive_mode(self, mode):
        """Put a picker (or the equalizer's adjusting) on the picture."""
        if self.mode is not None:
            self.finish_mode(False)
        self.set_before(False)
        self.mode = mode
        self.canvas.mode = mode
        self.canvas.setFocus()
        self._sync()

    def toggle_levels_picker(self, which):
        if self.picture is None:
            return
        if self.mode is not None and self.mode.name == "levels" and self.mode.which == which:
            self.finish_mode(False)
        else:
            self._passive_mode(LevelsPickMode(self, which))

    def toggle_eq_mode(self, what):
        if self.picture is None:
            return
        if self.mode is not None and self.mode.name == "coloreq" and self.mode.what == what:
            self.finish_mode(False)
        else:
            self._passive_mode(EqMode(self, what))

    def levels_auto(self):
        if self.picture is None:
            return
        self.levels_measure("auto", None)

    def levels_measure(self, which, rect):
        """which: 0, 1, 2 (a picker), "region" or "auto"; rect in pixels of the picture, or None for all of it."""
        geo = self.geometry("final")
        z = box = None
        if rect is not None:
            z = min(1.0, max(self.canvas.current_zoom(), 800.0 / max(geo.out_w, geo.out_h)))
            x0, y0, x1, y1 = rect
            box = (int(x0 * z), int(y0 * z), max(2, int(round((x1 - x0) * z))), max(2, int(round((y1 - y0) * z))))
        self._levels_wanted = (which, self.tools.levels.used_channel())
        self.worker.request("levels_measure", {"edits": copy.deepcopy(self.work), "variant": "final", "z": z,
                                               "rect": box, "file": self._file, "what": "measure",
                                               "ppi": self.settings.default_ppi})

    def _levels_done(self, answer):
        if answer["file"] != self._file or self.picture is None:
            return
        if answer["what"] == "histogram":
            self.tools.levels.graph.set_histogram(answer["histogram"])
            return
        wanted, self._levels_wanted = self._levels_wanted, None
        rgb = answer["rgb"]
        if wanted is None or not len(rgb):
            self.message("Nothing can be measured there.")
            return
        which, channel = wanted

        def change(e):
            lv = e["levels"]
            if which in ("auto", "region"):
                lv["points"] = levels.auto(lv, channel, rgb)
            else:
                lv["points"][channel] = levels.picked(lv, channel, which, rgb.mean(axis=0))
            lv["on"] = True
        label = {"auto": "Auto levels", "region": "Auto levels from a region"}.get(which)
        self.apply("levels", label, change, merge=label is None)

    def eq_marker(self, hue):
        self.tools.coloreq.graph.set_marker(hue)

    def eq_picked(self, what, box):
        """box: (u0, v0, u1, v1) fractions of the picture, for the node placement or white level picker."""
        data = self.eq_map
        if data is None:
            return
        h, w = data["hue"].shape
        x0, y0 = min(w - 1, int(box[0] * w)), min(h - 1, int(box[1] * h))
        x1, y1 = max(x0 + 1, int(math.ceil(box[2] * w))), max(y0 + 1, int(math.ceil(box[3] * h)))
        valid = data["valid"][y0:y1, x0:x1]
        if not valid.any():
            self.message("Nothing can be measured there.")
            return
        if what == "white":
            top = float(data["y"][y0:y1, x0:x1][valid].max())
            lo, hi = coloreq.OPTIONS["white"][1:3]
            value = round(min(hi, max(lo, math.log2(max(top, 1e-6)))), 2)
            self.apply("coloreq", "White level picked", lambda e: e["coloreq"].update(white=value), merge=False)
            return
        angle = np.radians(data["hue"][y0:y1, x0:x1][valid])
        hue = math.degrees(math.atan2(np.sin(angle).mean(), np.cos(angle).mean())) % 360.0
        lightness = max(float(data["y"][y0:y1, x0:x1][valid].mean()), 0.0) ** (1 / 3)
        if data["chroma"][y0:y1, x0:x1][valid].mean() < coloreq.GREY * lightness:
            self.message("That spot is grey: there is no colour to place a node on.")
            return
        self.tools.coloreq.graph.set_pinned(hue)
        offset = (hue - coloreq.FIRST_HUE + 22.5) % 45.0 - 22.5          # from the nearest node's home
        value = round(min(23.0, max(-23.0, offset)), 1)
        self.apply("coloreq", "Node placement picked", lambda e: e["coloreq"].update(shift=value), merge=False)

    def toggle_eq_view(self, what):
        self.eq_view = None if self.eq_view == what else what
        self.tools.update_from()
        self.refresh()

    def eq_tab_changed(self):
        self.tools.coloreq.update_from()
        self.refresh()
        self.canvas.update()

    def _tone_box_toggled(self, section):
        if not section.is_open:
            own = "levels" if section is self.tools.levels.section else "coloreq"
            if self.mode is not None and self.mode.name == own:
                self.finish_mode(False)
            if own == "coloreq":
                self.eq_view = None
                self.tools.coloreq.graph.set_pinned(None)
        if self.picture is not None:
            self.tools.update_from()
            self.refresh()

    def _ask_tone_data(self):
        """The histogram of RGB levels and the equalizer's map, while their boxes are open and when what they are
        made from has changed."""
        w = self.work
        if self.tools.levels.section.is_open:
            key = json.dumps({k: v for k, v in w.items() if k not in ("levels", "frame")}, sort_keys=True)
            if key != self._levels_asked:
                self._levels_asked = key
                self.worker.request("levels_hist", {"edits": copy.deepcopy(w), "variant": "final", "file": self._file,
                                                    "what": "histogram", "ppi": self.settings.default_ppi})
        if self.tools.coloreq.section.is_open:
            eq = w["coloreq"]
            key = json.dumps([w[k] for k in ("lens", "rotation", "perspective", "crop", "scale", "wb", "card",
                                             "exposure", "black")] + [eq["radius"], eq["filter"]], sort_keys=True)
            if key != self._eq_map_asked:
                self._eq_map_asked = key
                self.tools.coloreq.graph.set_pinned(None)       # the colours of the picture have changed
                self.worker.request("eq_map", {"edits": copy.deepcopy(w), "variant": "final", "file": self._file,
                                               "ppi": self.settings.default_ppi})

    def _eq_map_done(self, data):
        if data["file"] == self._file and self.picture is not None:
            self.eq_map = data

    def pick_white(self, rect):
        """rect: (x0, y0, x1, y1) in pixels of the picture on the screen."""
        geo = self.geometry("final")
        z = min(1.0, max(self.canvas.current_zoom(), 800.0 / max(geo.out_w, geo.out_h)))
        x0, y0, x1, y1 = rect
        box = (int(x0 * z), int(y0 * z), max(2, int(round((x1 - x0) * z))), max(2, int(round((y1 - y0) * z))))
        self.worker.request("pick", {"edits": copy.deepcopy(self.work), "variant": "final", "z": z, "rect": box})

    def _picked(self, result):
        if self.picture is None:
            return
        if self.mode is not None and self.mode.name == "wb":
            self.finish_mode(False)
        if result is None:
            self.message("No white balance can be taken there.")
            return
        temp, tint = result
        self.apply("wb", None, lambda e: e["wb"].update(mode="custom", temp=float(round(temp)),
                                                          tint=float(round(tint))))

    # ================================================================ pictures

    def _variant(self):
        return "nocrop" if self.mode is not None and self.mode.name in ("perspective", "crop", "card") else "final"

    def refresh(self):
        """Ask for every picture the screen needs; what is already there is not asked again."""
        if self.picture is None or self.work is None:
            return
        variant = self._variant()
        geo = self.geometry(variant)
        frame = self.work["frame"]
        self.canvas.set_picture_shape(geo.out_w, geo.out_h, geo.frame_px, frame["color"])
        shown = self.work
        if self.eq_view and variant == "final":
            tab = self.tools.coloreq.tab
            shown = dict(self.work, _view="weight" if self.eq_view == "weight" else tab)
        self._ask("base", shown, geo, variant)
        self._ask("detail", shown, geo, variant)
        if variant == "final":
            self._ask_tone_data()
        self._ask_around(geo)
        self._ask_sensor()
        if self.canvas.split:
            before = params.without_tone(self.work)
            self._ask("before_base", before, geo, variant)
            self._ask("before_detail", before, geo, variant)
        self.navigator.update()
        self._update_status()

    def _ask(self, slot, edits, geo, variant):
        want = self.canvas.wanted(slot, edits, geo, variant, self._asked.get(slot))
        if want is DROP:
            self.worker.cancel(slot)
            self._asked.pop(slot, None)
            return
        if want is None:
            return
        key, have, z, rect = want
        self._asked[slot] = (key, have)
        self._serial += 1
        meta = {"file": self._file, "z": z, "x": rect[0] if rect else 0, "y": rect[1] if rect else 0,
                "size": (geo.out_w, geo.out_h)}
        self.worker.request(slot, {"edits": copy.deepcopy(edits), "variant": variant, "z": z, "rect": rect,
                                   "ppi": self.settings.default_ppi, "serial": self._serial, "meta": meta,
                                   "histogram": slot == "base"})

    def _ask_around(self, geo):
        """In perspective mode, at Fit or further out: what lies past the picture's edges, as far as the screen goes."""
        canvas = self.canvas
        if (self.mode is None or self.mode.name != "perspective" or canvas.current_zoom() > canvas.fit_zoom() * 1.001
                or all(c is None for c in self.work["perspective"]["corners"])):
            self._drop_around()
            return
        z = min(1.0, canvas.current_zoom())
        ax, ay = canvas.to_image(QPointF(0, 0))
        bx, by = canvas.to_image(QPointF(canvas.width(), canvas.height()))
        rect = (math.floor(ax * z), math.floor(ay * z), math.ceil((bx - ax) * z), math.ceil((by - ay) * z))
        key = json.dumps([self.work, z, rect], sort_keys=True)
        if self._asked.get("around", (None,))[0] == key:
            return
        self._asked["around"] = (key, None)
        self._serial += 1
        meta = {"file": self._file, "z": z, "x": rect[0], "y": rect[1], "size": (geo.out_w, geo.out_h)}
        self.worker.request("around", {"edits": copy.deepcopy(self.work), "variant": "nocrop", "z": z, "rect": rect,
                                       "outside": True, "ppi": self.settings.default_ppi, "serial": self._serial,
                                       "meta": meta})

    def _drop_around(self):
        self.worker.cancel("around")
        self._asked.pop("around", None)
        self.canvas.around = None
        self._shown["around"] = self._serial        # a picture still being made is not wanted any more

    def _rendered(self, result):
        meta = result.meta
        if meta["file"] != self._file or self.picture is None:
            return
        if result.slot == "loupe":
            self._loupe_arrived(result)
            return
        if result.serial <= self._shown.get(result.slot, 0):
            return
        self._shown[result.slot] = result.serial
        layer = Layer(qimage_of(result.pixels), meta["z"], meta["x"], meta["y"], meta["size"], result.serial)
        setattr(self.canvas, result.slot, layer)
        if result.slot == "base":
            self.navigator.set_image(layer.image)
        self.canvas.update()

    def _histogram_ready(self, file, data):
        if file == self._file and self.picture is not None:
            self.histogram.set_data(data)

    def _view_changed(self):
        if self.picture is not None:
            self.refresh()
            if self.mode is not None and self.mode.name == "perspective" and self.mode.pinned is not None:
                self.show_loupe_at_corner(self.mode.pinned)

    def set_before(self, on):
        on = (bool(on) and self.picture is not None and self.compare.path is None
              and (self.mode is None or self.mode.name == "wb" or not self._blocking_mode()))
        self.act_before.setChecked(on)
        set_on(self.status.before_button, on)
        if on == self.canvas.split:
            return
        self.canvas.split = on
        if on:
            self.canvas.split_at = 0.5
        else:
            self.canvas.before_base = self.canvas.before_detail = None
            for slot in ("before_base", "before_detail"):
                self.worker.cancel(slot)
                self._asked.pop(slot, None)
        self.refresh()
        self.canvas.update()

    # ---- the loupe

    def loupe_follow(self, pos):
        """The loupe shows the picture around this widget position, about four times larger."""
        if self.picture is None or self.mode is None or self.mode.name != "perspective":
            return
        canvas = self.canvas
        ix, iy = canvas.to_image(pos)
        view = canvas.current_zoom()
        z = min(1.0, LOUPE_MAGNIFY * view)
        covered = LOUPE_SIZE * canvas.dpr() / (LOUPE_MAGNIFY * view)        # picture pixels in the loupe
        n = max(8, int(round(covered * z)))
        want = (int(round(ix * z - n / 2)), int(round(iy * z - n / 2)))
        self._loupe_at = (QPointF(pos), ix, iy, covered)
        image = canvas.loupe[0] if canvas.loupe else None
        left, top = want[0] / z, want[1] / z                                # what the loupe really shows
        lines = self._loupe_lines(left, top, n / z)
        canvas.loupe = (image, QPointF(pos), LOUPE_SIZE, lines, None)
        canvas.update()
        self._ask_loupe(z, want, n)

    def _ask_loupe(self, z, want, n):
        self._serial += 1
        meta = {"file": self._file, "n": n}
        self.worker.request("loupe", {"edits": copy.deepcopy(self.work), "variant": "nocrop", "z": z,
                                      "rect": (want[0], want[1], n, n), "outside": True, "serial": self._serial,
                                      "meta": meta})

    def _loupe_lines(self, left, top, covered):
        """The guides that cross the loupe, which shows `covered` picture pixels from (left, top):
        ("h" or "v", position in the loupe as a fraction)."""
        pers = self.work["perspective"]
        lines = []
        for kind, values, size, first in (("h", pers["guides_h"], self.canvas.image_h, top),
                                          ("v", pers["guides_v"], self.canvas.image_w, left)):
            for value in values:
                if value is not None:
                    f = (value * size - first) / covered
                    if 0 <= f <= 1:
                        lines.append((kind, f))
        return lines

    def _loupe_arrived(self, result):
        if self._loupe_at is None or self.canvas.loupe is None:
            return
        n = result.meta["n"]
        out = np.zeros((n, n, 4), np.uint8)
        out[...] = (30, 30, 30, 255)                        # where there is no picture
        part = result.pixels[:n, :n]
        out[...] = np.where(part[..., 3:] > 0, part, out)
        self.canvas.loupe = (qimage_of(out),) + self.canvas.loupe[1:]
        self.canvas.update()

    def loupe_hide(self):
        self._loupe_at = None
        self.canvas.loupe = None
        self.worker.cancel("loupe")
        self.canvas.update()

    def show_loupe_at_corner(self, index):
        """The frame that stays open on a corner: the guides' crossing (or the free point) in the middle, one pixel of
        the photo at least FRAME_PIXEL screen pixels, beside the corner and towards the middle of the picture."""
        corner = self.work["perspective"]["corners"][index]
        target = corner and (corner.get("d") or geometry.guide_target(self.work["perspective"], index))
        if not target:
            self.mode.pinned = None
            self.loupe_hide()
            return
        geo, canvas, dpr = self.geometry("nocrop"), self.canvas, self.canvas.dpr()
        each = max(FRAME_PIXEL, int(round(LOUPE_MAGNIFY * canvas.current_zoom())))     # screen pixels per pixel
        n = max(8, int(round(FRAME_SIZE * dpr / each)))
        size = n * each / dpr
        gx, gy = target[0] * geo.out_w, target[1] * geo.out_h
        want = (int(round(gx - n / 2)), int(round(gy - n / 2)))
        at = canvas.to_widget(target[0] * canvas.image_w, target[1] * canvas.image_h)
        x = at.x() + 40 if index in (0, 3) else at.x() - 40 - size
        y = at.y() + 40 if index in (0, 1) else at.y() - 40 - size
        frame = QRectF(min(max(0.0, x), canvas.width() - size), min(max(0.0, y), canvas.height() - size), size, size)
        image = canvas.loupe[0] if canvas.loupe else None
        self._loupe_at = index
        self.frame_pixels = n
        canvas.loupe = (image, at, size, self._loupe_lines(want[0], want[1], n), frame)
        canvas.update()
        self._ask_loupe(1.0, want, n)

    # ================================================================ saving and exporting

    def is_dirty(self):
        return self.history is not None and self.history.edits != self._saved_edits

    def save(self):
        """Write the .sht next to the RAW (or where it was opened from). True when it worked."""
        if self.history is None or self.path is None:
            return False
        if self.mode is not None:
            self.finish_mode(True)
        record = sidecar.raw_record(self.path, self.sht_path, self._sha)
        last = dict(self.last_export or {}, options=dict(self.export_panel.options))
        data = sidecar.document(record, self.history.edits, self.history.to_json(), last, self._created)
        try:
            sidecar.write(self.sht_path, data, self._keep_damaged)
        except sidecar.SidecarError as e:
            dialogs.warn(self, "Save", str(e))
            return False
        self._keep_damaged = False
        self._created, self._sidecar, self.last_export = data["created"], data, data["last_export"]
        self._saved_edits = self.history.edits
        self.message(f"Saved {self.sht_path.name}")
        self._update_status()
        return True

    def other_name(self):
        """The name of an edit file that is not named after its photo ("Save As"), without .sht; otherwise None."""
        if self.sht_path is None or self.path is None or self.sht_path.name == sidecar.path_for(self.path).name:
            return None
        name = self.sht_path.stem
        return Path(name).stem if Path(name).suffix.lower() in sidecar.IMAGE_SUFFIXES else name

    def shown_name(self):
        return self.sht_path.name if self.other_name() else self.path.name

    def ask_save_as(self):
        suggested = self.sht_path.with_name(f"{self.other_name() or self.path.stem}_2{sidecar.EXTENSION}")
        return dialogs.save_as(self, suggested)

    def save_as(self):
        """Write the edits to a new .sht and go on with that one; the earlier file stays as it was saved."""
        if self.history is None or self.path is None:
            return False
        name = self.ask_save_as()
        if not name:
            return False
        target = Path(name).absolute()
        if target.suffix.lower() != sidecar.EXTENSION:
            target = target.with_name(target.name + sidecar.EXTENSION)
        before = self.sht_path, self._keep_damaged, self._created
        if target != self.sht_path:
            self.sht_path, self._keep_damaged, self._created = target, False, None
        if not self.save():
            self.sht_path, self._keep_damaged, self._created = before
            return False
        recent.add(self.recent_path(), self.sht_path)
        return True

    def ask_overwrite(self, names):
        return dialogs.overwrite(self, names)

    def export_now(self):
        if self.picture is None or self.exporter is not None or self.history is None:
            return False
        if self.mode is not None:
            self.finish_mode(True)
        options = dict(self.export_panel.options)
        name = self.other_name()
        existing = [p.name for _, p in export.targets(self.path, options, name=name)
                    if p.exists() and not p.samefile(self.path)]
        number = 1
        if existing:
            answer = self.ask_overwrite(existing)
            if answer == "cancel":
                return False
            if answer == "keep":
                number = export.free_number(self.path, options, name)
        if any(p.exists() and p.samefile(self.path) for _, p in export.targets(self.path, options, number, name)):
            number = export.free_number(self.path, options, name)          # the photo itself is never written over
        files = [p for _, p in export.targets(self.path, options, number, name)]
        self.last_export = {"options": options, "time": datetime.now().isoformat(timespec="seconds"),
                            "files": [str(p) for p in files]}
        self.save()                             # exporting also saves the edits (spec 7.3)
        self._remember_choices(options)
        s = self.settings
        job = {"edits": copy.deepcopy(self.history.edits), "raw_path": self.path, "options": options,
               "number": number, "name": name, "ppi": s.default_ppi, "ig_background": s.instagram_background,
               "ig_sizes": {"9x16": tuple(s.instagram_size_9x16), "1x1": tuple(s.instagram_size_1x1)}}
        self.exporter = ExportThread(self.picture, self.worker.backend.name, job, self)
        self.exporter.progress.connect(self._export_progress)
        self.exporter.done.connect(self._export_done)
        self.exporter.failed.connect(self._export_failed)
        self.export_panel.set_busy(True)
        self.status.progress.setValue(0)
        self.status.progress.show()
        self.exporter.start()
        return True

    def _remember_choices(self, o):
        """The export choices become the defaults for new photos (spec chapter 8)."""
        s = self.settings
        s.export_format, s.jpeg_quality, s.export_space = o["format"], o["quality"], o["space"]
        if not self.of_session():                       # the folder chosen for other photos is left as it is
            s.export_folder = o["folder"]
        s.instagram_on = o["ig"]
        s.instagram_9x16, s.instagram_1x1 = o["ig_9x16"], o["ig_1x1"]
        save_settings(s)

    def _export_progress(self, fraction, text):
        self.export_panel.set_progress(fraction)
        self.status.progress.setValue(int(fraction * 1000))
        self.status.message.setText(f"Export: {text}…" if fraction < 1 else "")

    def _export_end(self):
        thread, self.exporter = self.exporter, None
        if thread is not None:
            thread.wait()
            thread.deleteLater()
        self.status.progress.hide()

    def _export_done(self, result):
        self._export_end()
        self._exported = result.files
        self.export_panel.set_done(bool(result.files))
        text = f"Exported {result.files[0].name}" + (f" and {len(result.files) - 1} more"
                                                     if len(result.files) > 1 else "")
        text += f" in {result.seconds:.1f} s"
        if result.blank:
            text += " — places without picture were filled with the frame colour"
        if result.notes:
            text += " — " + "; ".join(result.notes)
        self.message(text, warn=bool(result.blank or result.notes))
        self.export_finished.emit()

    def _export_failed(self, text):
        self._export_end()
        self.export_panel.set_done(False)
        self.status.message.setText("")
        dialogs.warn(self, "Export", text)
        self.export_finished.emit()

    def _show_export_folder(self):
        if self._exported:
            self.folder_requested.emit(self._exported[0].parent)

    def busy_exporting(self):
        return self.exporter is not None

    def shutdown(self):
        """The application is closing: wait for the threads."""
        if self.exporter is not None:
            self.exporter.wait()
        self.metadata.clear()
        self.compare.stop()
        self.worker.stop()

    # ================================================================ what the screen says

    def message(self, text, warn=False):
        self.status.message.setStyleSheet(f"color: {theme.WARNING};" if warn else "")
        self.status.message.setText(text)
        self.status.message.setToolTip(text)
        self._message_timer.start(MESSAGE_MS)

    def title(self):
        if self.path is None:
            return "Shoot editor"
        return f"Shoot editor: {self.shown_name()}" + ("*" if self.is_dirty() else "")

    def _update_status(self):
        s = self.status
        self.title_changed.emit(self.title())
        self.show_compare_info()
        if self.picture is None or self.history is None:
            s.file.setText(self.shown_name() if self.path else "")
            for label in (s.size, s.zoom, s.warning):
                label.setText("")
            return
        if self.is_dirty():
            state = "not saved"
        elif self._sidecar is not None:
            state = "saved"
        else:
            state = "no changes"
        photo = f" ({self.path.name})" if self.other_name() else ""
        s.file.setText(f"{self.shown_name()}{photo} — {state}")
        geo = self.geometry("final")
        unit, res = self.settings.length_unit, self.settings.resolution_unit
        text = units.fmt_size(*geo.size, geo.ppi, unit, res)
        if geo.frame_px and geo.inside:
            text += "   (frame included)"
        elif geo.frame_px:
            fw, fh = geo.framed_size
            text += f"   (with frame {fw} × {fh} px)"
        s.size.setText(text)
        s.zoom.setText(f"{self.canvas.current_zoom() * 100:.0f} %")
        s.warning.setText("Parts without picture" if self._has_blank() else "")

    def _has_blank(self):
        """True when the perspective or the lens leaves places inside the picture that no part of the photo covers."""
        pers = self.work["perspective"]
        if all(c is None for c in pers["corners"]):
            return False
        geo = self.geometry(self._variant())
        M = geo.out_to_base()
        t = np.linspace(0.0, 1.0, 33)
        w, h = geo.out_w, geo.out_h
        u = np.concatenate([t * w, t * w, np.zeros_like(t), np.full_like(t, w)])
        v = np.concatenate([np.zeros_like(t), np.full_like(t, h), t * h, t * h])
        p = M @ np.stack([u, v, np.ones_like(u)])
        x, y = p[0] / p[2], p[1] / p[2]
        return bool((x < -1.5).any() or (y < -1.5).any() or (x > self.picture.W + 1.5).any()
                    or (y > self.picture.H + 1.5).any())

    def _sync(self):
        """Everything on the screen follows the state."""
        ready = self.picture is not None and self.history is not None
        busy_mode = self._blocking_mode() or (self.mode is not None and self.mode.name == "wb")
        self.tools.setEnabled(ready)
        self.export_panel.setEnabled(ready)
        self.reset_button.setEnabled(ready)
        self.history_panel.setEnabled(ready and not busy_mode)
        self.history_panel.show_history(self.history)
        for action in (self.act_save, self.act_save_as, self.act_export, self.act_reset, self.act_fit, self.act_before):
            action.setEnabled(ready)
        self.act_undo.setEnabled(ready and not busy_mode and self.history.can_undo())
        self.act_redo.setEnabled(ready and not busy_mode and self.history.can_redo())
        self.status.fit_button.setEnabled(ready)
        self.act_before.setEnabled(ready and self.compare.path is None)
        self.status.before_button.setEnabled(ready and self.compare.path is None)
        if ready:
            self.tools.update_from()
            self.refresh()
            self.canvas.update()
        self._update_status()

    def keyPressEvent(self, event):
        if self.mode is not None:
            if self.mode.name == "perspective" and self.mode.pinned is not None and self.mode.key(self.canvas, event):
                return                  # an open corner frame takes Enter and Esc wherever the focus is
            if event.key() == Qt.Key.Key_Escape:
                self.finish_mode(False)
                return
            if self.mode.name == "card" and self.mode.key(self.canvas, event):
                return
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.mode.name != "wb":
                self.finish_mode(True)
                return
        elif event.key() == Qt.Key.Key_Escape and self.compare.path is not None:
            self.close_compare()
            return
        super().keyPressEvent(event)
