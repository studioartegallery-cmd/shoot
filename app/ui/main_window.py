# 4.9
"""The Shoot main window (spec 6.1, Phase 2 to 5).

Layout: left sidebar | centre (live image, focus meter bar, control box) | right sidebar, status line below.
The left sidebar shows the camera settings and metadata (Phase 3, display only). The control box (Phase 4) has the
quick selectors, SHOOT, AF, the focus buttons, the AF / MF indicator, live view on/off and RESET; its behaviour is
in app/control.py. The focus meter bar is Phase 6; the right sidebar (Phase 7) has the histogram and the last shot.

The window owns the CameraClient. A timer asks the client for the newest live frame (never blocks) and for camera
events. The connect command is sent without waiting and its reply is looked at on each tick, so the window never
freezes while the camera is being found. Closing switches live view off and disconnects through the client (the worker
applies the exit rules), then stops the worker, with a time limit on every step.

Camera settings (Phase 3): the CameraState (app/camstate.py) holds the values, a StateSync keeps it up to date from the
`connected` event (full read), the setting events and its own re-reads. The sidebar and the status line (battery,
warnings) redraw when the state tells them something changed.

Control box (Phase 4): ControlLogic sends every command without waiting and looks at the replies on each tick. The
keys (spec 6.5) are window shortcuts: Ctrl + Space shoots (Space alone in the spec; changed
so a stray Space cannot shoot), F is autofocus once, M toggles AM / MF (rev 3.0; before, F was the toggle), Left / Right, Ctrl + Left / Right and
Ctrl + Shift + Left / Right are the small, medium and large focus steps (spec 6.5 has it on the buttons only). No widget of the control box takes keyboard focus (the Kelvin box only while the user types), so the keys
never change a selector. RESET is never disabled and never waits: camera.py's begin_reset() / reset_tick().

Zoom, AF point, focus box and focus meter (Phase 6): the ViewControl (app/viewctl.py) keeps the app's own copy of the zoom,
the magnified area, the AF point and the box and sends them to the camera; the live image widget draws them and turns the
mouse into gestures (app/gestures.py); the control box has Fit, 1:1 and AFp; Esc removes the box. The meter bar under the
image shows the sharpness inside the box (app/analysis.py), measured on the frame that is shown, only when what is shown
matches what the view wants, never during a shot or a reset, and skipping frames (never lagging) if measuring ever takes
more than METER_MAX_COST. The view is told about every (re)connection and about live view on/off, so zoom and AF
point are sent again after a Reset.

Right sidebar (Phase 7): every shown live frame is offered to the sidebar (it measures at most 10 times a second); every
good save (SHOOT or the camera's own button) shows the photo as the last shot (the preview inside the CR3, app/shotinfo.py).
The thumbnail and "Open" use HandOff.open_now(), "Show folder" the desktop's file manager; both go through signals of the
sidebar, so the sidebar knows nothing about files or the editor.

Settings (Phase 8): the gear in the left sidebar (or Ctrl + ,) opens app/ui/settings_dialog.py. OK writes ~/.config/shoot/settings.json
and applies the change at once: the Settings object is changed in place (the saver and the editor hand-off hold it), the saver
gets new names, the worker the new download folder and the frame rate (15 or no limit; 30 is the camera's own rate); the
AF method is sent to the camera and its answer looked at on the timer. "Start live view on connect" is read when the window is
built. The camera's clock is read and set from the dialog through _CameraAccess. A shot that comes with a JPEG (the camera
reports RAW + JPEG as plain RAW) shows as "RAW + JPEG" in the sidebar (CameraState.jpeg_with_raw).

Errors (Phase 9, app/errors.py): the "Camera not found" panel says in plain words what is wrong (not found, in use by another
program, no answer, not back after a reset) with the technical text in small grey; the status line shows the same kind of
plain note for error events of the worker. A note about failing live view (the camera's menu is open) goes away by itself when
a frame arrives again, and every note of the worker goes when the camera connects. An empty (0 byte) live frame is skipped
silently.

Timer interval: 10 ms, not 33 ms. The camera delivers a frame every 33.3 ms; a 33 ms timer drifts against that and every
few seconds two frames arrive between two ticks, so one is never shown (fps display went 20 to 30, measured). A tick
without a new frame costs almost nothing; decoding and painting a frame about 2 ms.

Rev 4.0 (the editor): the window shows either Shoot or the editor
(app/editor/ui/editor_view.py). While the editor is shown: live view is off, Shoot's shortcuts are off, shots from the
camera are saved but not opened anywhere, and messages wait. File > Open and Open recent in Shoot's menu bar.

Rev 4.3: the light sensor. The sidebar's button puts the boxes of app/lightsensor.py on the live image; the widget reads
them, the sidebar shows the result, and where the boxes were left goes into the settings file.

Rev 4.4: "Calibrate" under the sensor takes six shots of the white in the boxes (app/sensorcal.py) and keeps the
camera's tone curve for this model and picture style. While it runs the control box waits (control.locked).
Rev 4.6: "Box size" under the sensor's readings, 1 to 10, remembered with the boxes.
"""

import logging
import subprocess
import time

import numpy as np
from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication, QImage, QKeySequence, QShortcut
from PySide6.QtWidgets import (QDialog, QFileDialog, QHBoxLayout, QLabel, QMainWindow, QMessageBox, QStackedWidget, QVBoxLayout,
                               QWidget)

from datetime import datetime
from pathlib import Path

from app import geometry as geo
from app.analysis import FocusMeter
from app import cameras
from app.editor import sidecar, recent
from app import lightsensor, sensorcal
from app.camera import SHORT_RETRIES, CameraClient, CameraError, CameraTimeout
from app.camstate import CameraState, StateSync
from app.capture import SaveError, ShotSaver
from app.control import ControlLogic
from app.errors import explain, explain_event
from app.focusdistance import distance_label
from app.handoff import HandOff
from app.lightsensor import LightSensor
from app.settings import load as load_settings
from app.settings import save as save_settings
from app.shotinfo import count_shots, read_shot, recall_shot, remember_shot
from app.ui import theme
from app.ui.control_box import ControlBox
from app.ui.live_view import LiveImageWidget
from app.ui.meter_bar import FocusMeterBar
from app.ui.panels import CameraNotFoundPanel
from app.ui.right_sidebar import RightSidebar, qimage_rgb
from app.ui.session_dialog import SessionNotice
from app.ui.settings_dialog import SettingsDialog
from app.ui.sidebar import SettingsSidebar
from app.viewctl import ViewControl

log = logging.getLogger("shoot.ui")

TICK_MS = 10                    # frame and event timer (see the module text)
HEALTH_INTERVAL = 0.5           # seconds between worker health checks
FPS_INTERVAL = 1.0              # seconds over which the displayed frame rate is measured
CONTROL_REFRESH = 0.25          # seconds between redraws of the control box (it also redraws when something changes)
MESSAGE_SECONDS = 10.0          # how long a message of the control box stays in the status line
SIDEBAR_WIDTH = 340             # was 260 (rev 2.1: bigger sidebars and fonts on a large screen)
METER_HEIGHT = 34               # focus meter bar (Phase 6)
METER_MAX_COST = 0.012          # seconds: if measuring the box takes longer than this on average, every second frame is skipped
CONTROL_HEIGHT = 176            # control box (Phase 4)
MIN_WIDTH, MIN_HEIGHT = 1800, 1040   # at this width the centre column is 1096 px wide: the control box needs that much with the 16 px text
CONNECT_TRIES = 2               # camera.init() tries for the start-up and Retry connects (about 1 s when no camera)
CLOSE_DISCONNECT_WAIT = 4.0     # seconds to wait for the worker to switch live view off when closing
CLOSE_STOP_WAIT = 2.0           # seconds to wait for the worker to end after the shutdown command
SIDE_TIMEOUT = 20.0             # seconds to wait for the answer to a command of the settings dialog (the AF method)
CLOCK_TIMEOUT = 4.0             # seconds to wait for the camera's clock when the dialog opens
CLOCK_TOLERANCE = 3.0           # seconds: a camera clock this close to the computer's counts as set



def _clock_difference(seconds):
    """'matches this computer', '7 s ahead of this computer', '1 h 2 min behind this computer'."""
    n = abs(round(seconds))
    if n < 2:
        return "matches this computer"
    text = f"{n} s" if n < 120 else (f"{n // 60} min {n % 60} s" if n < 3600 else f"{n // 3600} h {(n % 3600) // 60} min")
    return f"{text} {'ahead of' if seconds > 0 else 'behind'} this computer"


# connection states
CONNECTING, CONNECTED, LOST, NOT_FOUND, RESETTING, CLOSING = (
    "connecting", "connected", "lost", "not_found", "resetting", "closing")


class MainWindow(QMainWindow):
    def __init__(self, settings=None, rescue_folder=None):
        super().__init__()
        self.setWindowTitle("Shoot!")
        self.resize(1400, 850)
        self.setMinimumSize(MIN_WIDTH, MIN_HEIGHT)

        self.client = CameraClient()
        self.client.on_event = self._on_camera_event     # called from every poll(), also inside health() and wait()
        self.cam = CameraState()                         # the camera settings (not the connection state below)
        self.sync = StateSync(self.client, self.cam)
        self.settings = settings if settings is not None else load_settings()       # settings.json (Phase 5)
        log.info("settings: %s", self.settings)
        self.handoff = HandOff(self.settings)                                       # opens saved RAWs in the editor
        self.handoff.on_result = self._on_handoff_result
        saver_args = {} if rescue_folder is None else {"rescue_folder": rescue_folder}
        self.saver = ShotSaver(self.settings, handoff=self.handoff, **saver_args)   # names and saves every shot
        self.saver.on_saved = self._on_shot_saved
        self.saver.on_warning = self._on_save_warning
        # the worker writes every file of the camera into the destination folder (temporary names) and keeps the rescue
        # folder for when that fails; the session values are also used after a Reset
        self.client.session["download_folder"] = str(self.settings.shot_folder)
        self.client.session["rescue_folder"] = str(self.saver.rescue_folder)
        self.client.session["live_view"] = bool(self.settings.live_view_on_connect)       # Phase 8
        self.client.session["fps"] = self._fps_limit()
        self.saver.on_jpeg = lambda value: self.cam.set_jpeg_with_raw(value)
        self._side = []                                                             # answers to wait for: the AF method
        self.view = ViewControl(self.client)                                        # zoom, AF point, focus box (Phase 6)
        self.view.on_change = self._on_view_changed
        self.view.on_meter_reset = self._reset_meter
        self.meter = FocusMeter()
        self._meter_cost = 0.0
        self._meter_skip = False
        self.control = ControlLogic(self.client, self.cam, self.sync, saver=self.saver, view=self.view)
        self.control.camera_hdmi = self.settings.camera_hdmi
        self.control.on_message = self._on_control_message
        self.control.on_change = self._refresh_control
        self.control.on_reset_failed = self._on_reset_failed
        self.state = CONNECTING                          # the connection state
        self._connect_id = None
        self._health_problem = ""
        self._event_note = ""
        self._ctl_note = ""
        self._ctl_kind = "info"
        self._ctl_until = 0.0
        self._save_warning = ""                          # a saving problem, stays until the next good save
        self._live_off_shown = False
        self._live_note = False                          # the status line shows "live view paused" (taken away by the next frame)
        self._frames_shown = 0
        self._fps_since = time.monotonic()
        self._last_health = 0.0
        self._last_refresh = 0.0
        self.editor = None                               # the editor screen, made when first wanted
        self.editing = False                             # True while it is shown
        self._live_before_editor = True
        self._started = False                            # start() has run (not yet when started with a file)
        self._close_after_export = False

        self._build_ui()
        self.cam.add_listener(self._on_cam_changed)
        self._refresh_control()
        self._show_shot_count()
        self._show_remembered_shot()
        if self.settings.problems:
            self._on_control_message("Settings file: " + "; ".join(self.settings.problems), "warning")
        if cameras.PROBLEMS:
            self._on_control_message("Camera library: " + "; ".join(cameras.PROBLEMS), "warning")

        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.setInterval(TICK_MS)
        self.timer.timeout.connect(self._tick)

    # ---- layout (spec 6.1)

    def _build_ui(self):
        self.left_panel = SettingsSidebar()
        self.left_panel.setFixedWidth(SIDEBAR_WIDTH)
        self.left_panel.settings_requested.connect(self._open_settings)
        self.left_panel.session_change_requested.connect(self.choose_session_folder)
        self.left_panel.session_default_requested.connect(lambda: self.set_session_folder(""))
        self.left_panel.set_session(self.settings)
        self.right_panel = RightSidebar()
        self.right_panel.setFixedWidth(SIDEBAR_WIDTH)
        self.right_panel.open_requested.connect(self._open_in_editor)
        self.right_panel.folder_requested.connect(self._show_folder)
        self.right_panel.edit_requested.connect(self.open_in_editor_view)
        self.meter_panel = FocusMeterBar()
        self.meter_panel.setFixedHeight(METER_HEIGHT)
        self.control_panel = ControlBox()
        self.control_panel.setFixedHeight(CONTROL_HEIGHT)
        self.control_panel.selector_chosen.connect(self._on_selector_chosen)
        self.control_panel.shoot.connect(lambda: self._do(self.control.shoot))
        self.control_panel.autofocus.connect(lambda: self._do(self.control.af))
        self.control_panel.focus.connect(lambda d, s: self._do(self.control.focus, d, s))
        self.control_panel.toggle_af_mf.connect(lambda: self._do(self.control.toggle_af_mf))
        self.control_panel.toggle_live_view.connect(lambda: self._do(self.control.toggle_live_view))
        self.control_panel.reset.connect(self._on_reset)
        self.control_panel.zoom_fit.connect(lambda: self._do(self.view.set_zoom, False))
        self.control_panel.zoom_1to1.connect(lambda: self._do(self.view.set_zoom, True))
        self.control_panel.toggle_marker.connect(lambda: self._do(self._toggle_marker))

        self.live_view = LiveImageWidget()
        self.live_view.set_view(self.view)
        self.control_panel.grid_toggled.connect(self.live_view.set_grid)
        self.sensor = LightSensor(self.settings.light_sensor_boxes, middle_on=self.settings.light_sensor_middle,
                                  size=self.settings.light_sensor_size)
        self.right_panel.size_slider.put(self.sensor.size)
        self.right_panel.size_slider.changed.connect(self._on_sensor_size)
        self.right_panel.size_slider.committed.connect(lambda size: self._save_sensor())
        self.right_panel.sensor_toggled.connect(
            lambda on: self.live_view.set_sensor(self.sensor if on else None))
        self.live_view.sensor_read.connect(self.right_panel.show_sensor)
        self.live_view.sensor_moved.connect(self._save_sensor)
        self.right_panel.calibrate_requested.connect(self._on_calibrate)
        self.calibrator = None
        self.curves = sensorcal.CurveStore(None if self.settings.path is None
                                           else Path(self.settings.path).with_name("sensor_curves.json"))
        self._curve_key = None                           # (model, picture style) of the curve the sensor uses
        self.not_found = CameraNotFoundPanel()
        self.not_found.retry.connect(self._on_retry)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.live_view)
        self.stack.addWidget(self.not_found)

        centre = QVBoxLayout()
        centre.setContentsMargins(0, 0, 0, 0)
        centre.setSpacing(6)
        centre.addWidget(self.stack, 1)
        centre.addWidget(self.meter_panel)
        centre.addWidget(self.control_panel)

        root = QHBoxLayout()
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)
        root.addWidget(self.left_panel)
        root.addLayout(centre, 1)
        root.addWidget(self.right_panel)

        holder = QWidget()
        holder.setLayout(root)
        self.pages = QStackedWidget()                    # Shoot, and later the editor
        self.pages.addWidget(holder)
        self.setCentralWidget(self.pages)

        menu = self.menuBar().addMenu("File")
        self.open_action = menu.addAction("Open…")
        self.open_action.setShortcut(QKeySequence("Ctrl+O"))
        self.open_action.triggered.connect(lambda: self._open_file_dialog())
        self.recent_menu = menu.addMenu("Open recent")
        self.recent_menu.aboutToShow.connect(self._fill_recent)

        self.conn_label = QLabel("Connecting...")
        self.note_label = QLabel("")
        self.file_label = QLabel("")
        self.warn_label = QLabel("")
        self.battery_label = QLabel("Battery -")
        self.fps_label = QLabel("")
        bar = self.statusBar()
        bar.setSizeGripEnabled(False)
        bar.addWidget(self.conn_label)
        bar.addWidget(self.note_label, 1)
        bar.addPermanentWidget(self.file_label)
        bar.addPermanentWidget(self.warn_label)
        bar.addPermanentWidget(self.battery_label)
        bar.addPermanentWidget(self.fps_label)

        # keyboard (spec 6.5): shortcuts of the whole window, never taken by a selector
        self._shortcuts = []
        for keys, fn, args in (("Ctrl+Space", self.control.shoot, ()),
                               ("F", self.control.af, ()),
                               ("M", self.control.toggle_af_mf, ()),
                               ("Left", self.control.focus, ("near", 1)),
                               ("Right", self.control.focus, ("far", 1)),
                               ("Ctrl+Left", self.control.focus, ("near", 2)),
                               ("Ctrl+Right", self.control.focus, ("far", 2)),
                               ("Ctrl+Shift+Left", self.control.focus, ("near", 3)),
                               ("Ctrl+Shift+Right", self.control.focus, ("far", 3))):
            sc = QShortcut(QKeySequence(keys), self)
            sc.setContext(Qt.ShortcutContext.WindowShortcut)
            sc.activated.connect(lambda fn=fn, args=args: self._do(fn, *args))
            self._shortcuts.append(sc)
        sc = QShortcut(QKeySequence("Ctrl+,"), self)         # the Settings dialog
        sc.setContext(Qt.ShortcutContext.WindowShortcut)
        sc.activated.connect(self._open_settings)
        self._shortcuts.append(sc)
        esc = QShortcut(QKeySequence("Esc"), self)          # removes the focus box; the AF point stays (spec 6.7, Phase 6)
        esc.setContext(Qt.ShortcutContext.WindowShortcut)
        esc.activated.connect(lambda: self._do(self.view.clear_box))
        self._shortcuts.append(esc)

    def _do(self, fn, *args):
        """Run a control action from a key or a button, then redraw the control box."""
        if self.state == CLOSING:
            return
        fn(*args)
        self._refresh_control()

    def _on_selector_chosen(self, key, value):
        self._do(self.control.request, key, value)

    def _on_reset(self):
        if self.state == CLOSING:
            return
        if self.control.reset():
            self._set_state(RESETTING)
        self._refresh_control()

    def _on_reset_failed(self, text):
        self._enter_not_found(text, context="reset")

    # ---- start

    def start(self):
        """Start the worker, connect, begin the timer. Call after show()."""
        self._started = True
        self.live_view.set_hint("Connecting...")
        try:
            self.client.start()
        except Exception as e:
            log.exception("cannot start the camera worker")
            self._enter_not_found(f"cannot start the camera worker: {e}")
            self.timer.start()
            return
        self._begin_connect()
        self.timer.start()

    def _begin_connect(self):
        self._set_state(CONNECTING)
        try:
            self._connect_id = self.client.connect(wait=False, tries=CONNECT_TRIES)
        except CameraError as e:
            self._connect_id = None
            self._enter_not_found(str(e), code=e.code)

    def _on_retry(self):
        log.info("Retry pressed")
        self.not_found.set_busy(True)
        self._begin_connect()

    # ---- connection state

    def _set_state(self, state):
        self.state = state
        self._live_off_shown = False
        if state == CONNECTING:
            self.conn_label.setText("Connecting...")
            self.fps_label.setText("")
            if self.stack.currentWidget() is self.live_view:
                self.live_view.set_hint("Connecting...")
        elif state == CONNECTED:
            self.conn_label.setText(f"Connected: {self.client.model or 'camera'}")
            self.live_view.set_dimmed(False)
            self.live_view.set_hint("Waiting for the live image...")
            self.stack.setCurrentWidget(self.live_view)
            self.not_found.set_busy(False)
        elif state == LOST:
            self.conn_label.setText("Disconnected - waiting for the camera")
            self.fps_label.setText("")
            self.live_view.set_dimmed(True)
            self.stack.setCurrentWidget(self.live_view)
        elif state == RESETTING:
            self.conn_label.setText("Resetting...")
            self.fps_label.setText("")
            self.live_view.set_dimmed(True)
            self.live_view.set_hint("Resetting...")
            self.stack.setCurrentWidget(self.live_view)
        elif state == NOT_FOUND:
            self.conn_label.setText("Camera not found")
            self.fps_label.setText("")
        elif state == CLOSING:
            self.conn_label.setText("Closing...")
            self.fps_label.setText("")
        self._update_live_overlay()

    def _enter_not_found(self, detail, context="connect", code=None):
        log.warning("camera not connected (%s): %s", context, detail)
        self.live_view.clear()
        explained = explain(detail, code, context)
        self.not_found.set_problem(explained)
        self.not_found.set_busy(False)
        self.stack.setCurrentWidget(self.not_found)
        self._set_state(NOT_FOUND)
        self.conn_label.setText(explained.title)                 # "Camera not found", "The camera is in use by another program" ...

    # ---- camera settings changed: sidebar, status line, control box

    def _on_cam_changed(self, names, source):
        self.left_panel.refresh(self.cam)
        self._use_sensor_curve()
        self._update_status_labels()

    def _update_status_labels(self):
        cam = self.cam
        p = cam.battery_percent
        self.battery_label.setText(f"Battery {p}%" if p is not None else "Battery -")
        if cam.stale:
            self.battery_label.setStyleSheet(f"color: {theme.TEXT_DIM};")
        elif cam.is_warning("battery"):
            self.battery_label.setStyleSheet(f"color: {theme.WARNING};")
        else:
            self.battery_label.setStyleSheet("")
        warnings = [] if cam.stale else cam.warnings()
        self.warn_label.setText("   |   ".join(warnings))
        self.warn_label.setStyleSheet(f"color: {theme.WARNING};" if warnings else "")

    def _refresh_control(self):
        """Redraw the control box (and the notes on the live image) from the control logic."""
        self._last_refresh = time.monotonic()
        self.control_panel.refresh(self.control.view())
        self._refresh_view_buttons()
        self.right_panel.set_live_active(self.state == CONNECTED and self.control.live_on() and not self.control.capturing())
        self._update_live_overlay()

    def _update_live_overlay(self):
        lv = self.live_view
        if self.calibrator is not None:
            lv.set_overlay(self.calibrator.progress_text())
        else:
            lv.set_overlay("Capturing..." if self.control.capturing() else "")
        off = self.state == CONNECTED and not self.client.session.get("live_view", True)
        if off != self._live_off_shown:
            self._live_off_shown = off
            if off:
                lv.clear()
                lv.set_hint("Live view off")
            else:
                lv.set_hint("Waiting for the live image...")

    def _update_distance(self):
        """The focus distance on the live image: only in manual focus (the app's MF or the lens switch)."""
        text = ""
        if self.state == CONNECTED and self.control.live_on() and (self.cam.af_mf == "MF" or self.cam.lens_switch_on_mf):
            text = distance_label(self.cam.values.get("lensname"), self.client.focus_position)
        self.live_view.set_distance(text)

    # ---- zoom, AF point, focus box and focus meter (Phase 6)

    def _refresh_view_buttons(self):
        st = self.view.state()
        self.control_panel.refresh_view(st["fit"], st["one"], st["marker"], self.control.usable() and self.control.live_on(),
                                        st["can_magnify"], st["can_place"])

    def _toggle_marker(self):
        self.view.set_marker_shown(not self.view.marker_shown)

    def _on_view_changed(self):
        """The view (zoom, marker, box, AF point) changed: redraw the image marks and the buttons."""
        self.live_view.update()
        if self.state != CLOSING:
            self._refresh_view_buttons()

    def _reset_meter(self, why=""):
        """The meter starts again (new box, zoom change, Esc, box moved or stretched)."""
        self.meter.reset()
        self._update_meter_bar(False)

    def _update_meter_bar(self, paused):
        active = self.view.box is not None and self.meter.has_value
        self.meter_panel.set_state(active, self.meter.fraction, self.meter.peak_fraction, paused)

    def _feed_meter(self, image):
        """Measure the sharpness inside the box on the frame that was just shown (spec 6.7).

        Nothing is measured without a box, while a shot or a reset is going on, or while what is shown does not match what
        the view wants (a change of zoom): the bar then keeps its last picture, dimmed. If measuring ever takes longer
        than METER_MAX_COST on average, every second frame is skipped, so the meter never lags behind the picture."""
        if self.view.box is None:
            return
        if self.control.capturing() or self.client.resetting or not self.view.interactive():
            self._update_meter_bar(True)
            return
        if self._meter_skip:
            self._meter_skip = False
            return
        t0 = time.perf_counter()
        part = geo.visible_pixels(self.view.box, self.view.frame_kind == "zoom", self.view.origin,
                                  (image.width(), image.height()))
        if part is None:                                    # the box is outside the magnified area
            self._update_meter_bar(True)
            return
        x0, y0, x1, y1 = part
        sub = image.copy(x0, y0, x1 - x0, y1 - y0).convertToFormat(QImage.Format.Format_Grayscale8)
        w, h = sub.width(), sub.height()
        grey = np.frombuffer(sub.constBits(), np.uint8).reshape(h, sub.bytesPerLine())[:, :w]
        self.meter.feed(grey)
        self._update_meter_bar(False)
        self._meter_cost = 0.8 * self._meter_cost + 0.2 * (time.perf_counter() - t0)
        self._meter_skip = self._meter_cost > METER_MAX_COST

    # ---- settings dialog (Phase 8)

    def _fps_limit(self):
        """The frame rate limit for the worker: 15 when chosen, otherwise None (the camera's own 30 frames per second)."""
        return 15 if self.settings.live_view_fps == 15 else None

    def _open_settings(self):
        if self.state == CLOSING:
            return
        dlg = SettingsDialog(self.settings.copy(), _CameraAccess(self), self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        self._apply_settings(dlg.result_settings(), dlg.result_afmethod())

    def _apply_settings(self, new, afmethod=None):
        """Write the new settings to the file and use them now. A file that cannot be written is only a warning."""
        old = self.settings.copy()
        self.settings.update_from(new)
        problem = save_settings(self.settings)
        log.info("settings: now %s", self.settings)
        self.control.camera_hdmi = self.settings.camera_hdmi
        self._refresh_control()
        self._follow_folder(old)
        if new.live_view_fps != old.live_view_fps:
            self.client.session["fps"] = self._fps_limit()
            if self.state == CONNECTED:
                try:
                    self.client.live_view(bool(self.client.session.get("live_view", True)), wait=False)
                except CameraError as e:
                    log.warning("the new frame rate could not be sent to the worker: %s", e)
        if afmethod and self.state == CONNECTED:
            try:
                self._side.append({"cid": self.client.set_setting("afmethod", afmethod, wait=False, retries=SHORT_RETRIES),
                                   "what": "AF method", "value": afmethod, "sent": time.monotonic()})
            except CameraError as e:
                self._on_control_message(f"AF method not sent: {e}", "warning")
        if self.editor is not None:
            self.editor.settings_changed()
        if problem:
            self._on_control_message(problem, "warning")
        else:
            self._on_control_message("Settings saved", "info")

    def _on_sensor_size(self, size):
        self.sensor.set_size(size)
        self.live_view.sensor_resized()

    def _save_sensor(self):
        """Remember where the light sensor's boxes were left, how large they are and whether the middle one is on."""
        self.settings.light_sensor_boxes = [list(p) for p in self.sensor.positions]
        self.settings.light_sensor_middle = self.sensor.middle_on
        self.settings.light_sensor_size = self.sensor.size
        problem = save_settings(self.settings)
        if problem:
            self._on_control_message(problem, "warning")

    # ---- the tone curve of the light sensor

    def _use_sensor_curve(self, again=False):
        """The sensor reads with the curve of the connected camera and its picture style."""
        model, style = self.client.model, self.cam.values.get("picturestyle")
        if not model or not style:
            return
        if (model, style) == self._curve_key and not again:
            return
        self._curve_key = (model, style)
        entry = self.curves.get(model, style)
        name = f"{sensorcal.camera_name(model)}, {style}"
        self.sensor.set_curve(entry["stops"] if entry else None)
        if entry:
            text, warn = f"Calibrated: {name} ({entry.get('date', '')})", False
        elif (model, style) == sensorcal.BUILT_IN:
            text, warn = f"Built-in curve: {name}", False
        else:
            text, warn = f"Not calibrated for {name}: the readings are approximate", True
        self.right_panel.set_curve_text(text, warn)

    def _ask_calibrate(self):
        box = QMessageBox(self)
        box.setWindowTitle("Calibrate the light sensor")
        box.setText("Shoot will take six shots at different shutter speeds, then put your shutter speed back. "
                    "The shots are not kept.")
        box.setInformativeText("First put every box on something white. Turn Auto Lighting Optimizer off, and do not "
                               "move the camera, the lights or the white until it has finished.")
        go = box.addButton("Calibrate", QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        return box.clickedButton() is go

    def _on_calibrate(self):
        if self.calibrator is not None:
            self.calibrator.cancel()
            return
        why = self._why_not_calibrate()
        if why:
            self._on_control_message(why, "warning")
            return
        if not self._ask_calibrate() or self._why_not_calibrate():
            return
        sensor, image = self.sensor, self.live_view.frame()
        aspect = image.width() / image.height()
        on = [i for i in range(len(sensor.positions)) if sensor.middle_on or i != lightsensor.MIDDLE]
        top = 0.0
        for i in on:                                     # the brightest colour of the white now
            x, y, w, h = sensor.pixels(i, image.width(), image.height())
            top = max(top, float(np.median(qimage_rgb(image.copy(x, y, w, h)).reshape(-1, 3), axis=0).max()))
        try:
            shutters = sensorcal.shutter_choices(self.cam, top, sensor.curve)
        except sensorcal.CalibrationError as e:
            self._on_control_message(str(e), "warning")
            return
        self.calibrator = sensorcal.Calibrator(self.client, self.cam, [sensor.box(i, aspect) for i in on], shutters,
                                               Path.home() / ".cache" / "shoot" / "calibration")
        self.calibrator.on_progress = lambda text: self._on_control_message(text, "info")
        self.control.locked = "Calibrating the light sensor, please wait"
        self.right_panel.set_calibrating(True)
        log.info("calibration: shutter speeds %s", ", ".join(shutters))
        self._refresh_control()

    def _why_not_calibrate(self):
        if self.state != CONNECTED or not self.control.idle() or not self.control.live_on():
            return "Calibration needs the camera connected, live view on and nothing else running."
        if self.sensor.reading is None or self.live_view.frame() is None:
            return "Calibration needs the boxes on the live image (zoomed out)."
        return sensorcal.why_not(self.cam)

    def _tick_calibration(self):
        cal = self.calibrator
        if cal is None:
            return
        if self.state != CONNECTED:
            cal.abort("The calibration was stopped: check the camera's shutter speed.")
        else:
            cal.tick()
        if not cal.done:
            self.live_view.set_overlay(cal.progress_text())
            return
        self.calibrator = None
        self.control.locked = ""
        self.right_panel.set_calibrating(False)
        self.live_view.set_overlay("")
        if cal.error:
            self._on_control_message(cal.error, "warning")
        else:
            stops, residual = cal.result
            model, style = self.client.model, self.cam.values.get("picturestyle")
            problem = self.curves.put(model, style, stops, residual)
            if problem:
                self._on_control_message(problem, "warning")
            else:
                self._use_sensor_curve(again=True)
                self._on_control_message(f"Calibrated for {sensorcal.camera_name(model)}, {style}", "info")
            log.info("calibration: %s, residual %.4f stop", stops, residual)
        self._refresh_control()

    # ---- the folder the photos go to

    def _follow_folder(self, old):
        """The folder or the name pattern of the settings may have changed: the saver, the worker and the sidebars follow."""
        new = self.settings
        moved = (new.shot_folder, new.in_session) != (old.shot_folder, old.in_session)
        self.left_panel.set_session(new)
        if moved or new.file_name_pattern != old.file_name_pattern:
            self.saver.reconfigure()
            self._show_shot_count()
        if moved:
            self.client.session["download_folder"] = str(new.shot_folder)
            try:
                self.client.set_download_folder(new.shot_folder, self.saver.rescue_folder, wait=False)
            except CameraError as e:
                log.warning("the new photo folder could not be sent to the worker: %s", e)

    def _ask_session_folder(self):
        return QFileDialog.getExistingDirectory(self, "Session folder", str(self.settings.shot_folder))

    def choose_session_folder(self):
        if self.control.capturing():
            self._on_control_message("Wait for the shot to finish, then change the folder", "warning")
            return
        folder = self._ask_session_folder()
        if folder:
            self.set_session_folder(folder)

    def set_session_folder(self, folder):
        """folder: the session's folder; "" or the default folder itself: no session, one folder per day again."""
        if self.control.capturing():
            self._on_control_message("Wait for the shot to finish, then change the folder", "warning")
            return
        old = self.settings.copy()
        self.settings.set_session("" if folder and Path(folder) == self.settings.destination else folder)
        problem = save_settings(self.settings)
        self._follow_folder(old)
        if problem:
            self._on_control_message(problem, "warning")
        else:
            self._on_control_message(f"Photos now go to {self.settings.shot_folder}", "info")

    def show_session_notice(self):
        """At the start of the program: which folder this session uses."""
        self.session_notice = SessionNotice(self.settings, self.choose_session_folder, self)
        self.session_notice.open()

    def _show_shot_count(self):
        in_session = self.settings.in_session
        self.right_panel.set_count_label("Shots in session" if in_session else "Shots today")
        self.right_panel.set_shots_today(self._shots_today())

    def _collect_side(self):
        """Look at the answers of commands sent by the settings dialog (without waiting)."""
        now = time.monotonic()
        for item in list(self._side):
            try:
                result = self.client.wait(item["cid"], 0)
            except CameraTimeout:
                if now - item["sent"] > SIDE_TIMEOUT:
                    self._side.remove(item)
                    self._on_control_message(f"{item['what']}: no answer from the camera", "warning")
                continue
            except CameraError as e:
                self._side.remove(item)
                self._on_control_message(f"{item['what']} not changed: {e}", "warning")
                continue
            self._side.remove(item)
            value = (result or {}).get("value", item["value"])
            self.cam.apply_set("afmethod", value)
            self._on_control_message(f"{item['what']}: {value}", "info")

    # ---- messages and files of the control box

    def _on_control_message(self, text, kind):
        self._ctl_note = text
        self._ctl_kind = kind
        self._ctl_until = time.monotonic() + MESSAGE_SECONDS
        self._show_note()

    def _on_shot_saved(self, saved):
        """Every good save, from SHOOT or from the camera's own shutter button."""
        self.file_label.setText(f"Last file: {saved.main.name}")
        self._show_last_shot(saved)
        if self._last_shot_path() is not None:
            remember_shot(self._last_shot_path(), saved)
        if saved.source == "camera":
            self._on_control_message(f"Saved {saved.label} (camera's shutter button)", "info")
        elif saved.source == "kept":
            self._on_control_message(f"Saved {saved.label} (it had stayed in the camera)", "info")

    def _last_shot_path(self):
        """Where the last shot is remembered: next to the settings file (None: settings without a file, in the tests)."""
        return None if self.settings.path is None else Path(self.settings.path).with_name("last_shot.json")

    def _show_remembered_shot(self):
        """At the start: the last shot of an earlier run in the right sidebar."""
        if self._last_shot_path() is None:
            return
        saved = recall_shot(self._last_shot_path(), self.settings.shot_folder)
        if saved is not None:
            self._show_last_shot(saved)

    def _shots_today(self):
        return count_shots(self.saver.namer.day_folder(datetime.now()), self.saver.namer.regex)

    def _show_last_shot(self, saved):
        """Right sidebar: thumbnail, exposure and histogram of the photo that was just saved. Never lets a damaged file stop the window."""
        try:
            info = read_shot(saved.files)
            self.right_panel.show_saved(saved, info, self._shots_today())
        except Exception:
            log.exception("showing the last shot failed")

    def _open_in_editor(self, path):
        if not self.handoff.open_now(Path(path)):
            self._on_control_message("No editor is set (editor in ~/.config/shoot/settings.json)", "warning")

    # ---- the editor (editor spec chapter 3)

    def _recent_path(self):
        return None if self.settings.path is None else Path(self.settings.path).with_name("recent.json")

    def _fill_recent(self):
        self.recent_menu.clear()
        items = [] if self._recent_path() is None else recent.load(self._recent_path())
        for p in items:
            action = self.recent_menu.addAction(f"{recent.shown(p).name}   —   {p.parent}")
            action.triggered.connect(lambda checked=False, path=p: self.open_in_editor_view(path))
        if not items:
            self.recent_menu.addAction("No files yet").setEnabled(False)
        else:
            self.recent_menu.addSeparator()
            self.recent_menu.addAction("Clear list").triggered.connect(lambda: recent.clear(self._recent_path()))

    def _ask_file(self):
        name, _ = QFileDialog.getOpenFileName(
            self, "Open", str(self.settings.shot_folder), sidecar.file_filter())
        return name

    def _open_file_dialog(self):
        name = self._ask_file()
        if name:
            self.open_in_editor_view(Path(name))

    def _make_editor(self):
        if self.editor is not None:
            return True
        try:
            from app.editor.ui.editor_view import EditorView
            editor = EditorView(self.settings)
        except Exception as e:                           # a missing package: Shoot keeps working without the editor
            log.exception("the editor cannot start")
            self._on_control_message(f"The editor cannot start: {e}", "warning")
            return False
        editor.quit_requested.connect(self.leave_editor)
        editor.settings_requested.connect(self._open_settings)
        editor.folder_requested.connect(self._show_folder)
        editor.title_changed.connect(self._editor_title)
        editor.export_finished.connect(self._on_export_finished)
        self.pages.addWidget(editor)
        self.editor = editor
        return True

    def _editor_title(self, title):
        if self.editing:
            self.setWindowTitle(title)

    def open_in_editor_view(self, path):
        """The photo (RAW, JPEG, PNG, WebP, TIFF or .sht) in Shoot's own editor, from the Edit button, the menu or a second start."""
        if self.state == CLOSING or not self._make_editor():
            return
        if not self.editing:
            self._enter_editor()
        self.editor.open_file(path)

    def _enter_editor(self):
        if self.calibrator is not None:
            self.calibrator.cancel("Calibration cancelled: the editor was opened.")
        self.editing = True
        self.handoff.paused = True
        self._live_before_editor = bool(self.client.session.get("live_view", True))
        self.client.session["live_view"] = False         # also for a camera that connects meanwhile
        if self.state == CONNECTED and self.client.live_view_on:
            self._send_live_view(False)
        for sc in self._shortcuts:
            sc.setEnabled(False)
        self.open_action.setEnabled(False)
        self.menuBar().hide()
        self.statusBar().hide()
        self.editor.close_right_boxes()
        self.pages.setCurrentWidget(self.editor)
        self.setWindowTitle(self.editor.title())
        log.info("editor shown")

    def leave_editor(self):
        """File > Quit editor: back to Shoot (asks about unsaved changes)."""
        if not self.editing or not self.editor.confirm_leave():
            return
        self.editor.close_file()
        self.editing = False
        self.handoff.paused = False
        for sc in self._shortcuts:
            sc.setEnabled(True)
        self.open_action.setEnabled(True)
        self.pages.setCurrentIndex(0)
        self.menuBar().show()
        self.statusBar().show()
        self.setWindowTitle("Shoot!")
        if self._ctl_note:
            self._ctl_until = time.monotonic() + MESSAGE_SECONDS
        self.client.session["live_view"] = self._live_before_editor
        if self.state == CONNECTED and self._live_before_editor:
            self._send_live_view(True)
        if not self._started:
            self.start()
        self._refresh_control()
        log.info("editor left")

    def _send_live_view(self, on):
        try:
            self.client.live_view(on, wait=False)
        except CameraError as e:
            log.warning("live view %s not sent: %s", "on" if on else "off", e)

    def handover(self, path):
        """A second start of the program: come to the front, open its file."""
        if self.state == CLOSING:
            return
        self.setWindowState((self.windowState() & ~Qt.WindowState.WindowMinimized) | Qt.WindowState.WindowActive)
        self.show()
        self.raise_()
        self.activateWindow()
        if path:
            self.open_in_editor_view(Path(path))

    def _on_export_finished(self):
        if self._close_after_export:
            self.close()
        elif not self.editing:                           # the editor was left while it wrote the files
            text = self.editor.status.message.text()
            if text:
                self._on_control_message(text, "info")

    def _show_folder(self, folder):
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
            self._on_control_message(f"Could not open the folder {folder}", "warning")

    def _on_save_warning(self, text):
        self._save_warning = text
        self._show_note()

    def _on_handoff_result(self, ok, text, path):
        """The editor's answer for one file. Only a failure is shown; a success is in the log."""
        if not ok:
            self._on_control_message(f"Editor: {text} ({path.name} is saved)", "warning")

    def _on_new_file(self, data):
        try:
            self.saver.camera_files(data)
        except SaveError as e:
            self._on_control_message(f"Photo NOT saved: {e}", "warning")
        except Exception:
            log.exception("saving a file from the camera failed")
            self._on_control_message("Saving a file from the camera failed (see the log)", "warning")

    def _show_note(self):
        if self._health_problem:
            text, warn = self._health_problem, True
        elif self._ctl_note:
            text, warn = self._ctl_note, self._ctl_kind == "warning"
        elif self._save_warning:
            text, warn = self._save_warning, True
        else:
            text, warn = self._event_note, self._live_note
        self.note_label.setText(text)
        self.note_label.setStyleSheet(f"color: {theme.WARNING};" if warn and text else "")

    # ---- camera events (called from CameraClient.poll())

    def _on_camera_event(self, ev):
        if self.state == CLOSING:
            return
        name, data = ev["name"], ev["data"]
        if name == "connected":
            self._event_note, self._live_note = "", False       # an old problem of the worker is over
            self._show_note()
            self.view.camera_reconnected()
            self._set_state(CONNECTED)
            self.sync.on_connected(data.get("settings", {}))
            self._refresh_control()
        elif name == "disconnected":
            if data.get("reason") != "requested":
                log.warning("camera disconnected: %s", data.get("reason"))
                if self.state != RESETTING:
                    self._set_state(LOST)
                self.view.camera_lost()
                self.sync.on_disconnected()
                self._refresh_control()
        elif name == "setting_changed":
            self.sync.on_setting_event(data["name"], data["value"])
        elif name == "new_file":
            self._on_new_file(data)
        elif name == "error":
            raw = data.get("message", "")
            self._event_note, kind = explain_event(raw, data.get("code"))
            self._live_note = kind == "live_fail"
            log.warning("camera error: %s", raw)
            self._show_note()
        elif name == "live_view":
            log.info("live view %s", "on" if data.get("on") else "off")
            if data.get("on") and self.editing:          # it was being switched on when the editor opened
                self._send_live_view(False)
            self.view.live_view_changed(bool(data.get("on")))
            self._refresh_control()

    # ---- timer

    def _tick(self):
        if self.state == CLOSING:
            return
        now = time.monotonic()

        frame = self.client.latest_frame()
        wanted_live = self.client.session.get("live_view", True)
        if frame is not None and self.state in (CONNECTED, CONNECTING) and wanted_live:
            image = QImage.fromData(frame[2], "JPEG") if frame[2] else QImage()
            if not frame[2]:
                log.debug("an empty live frame skipped")
            elif not image.isNull():
                self.live_view.set_frame(image)
                self._frames_shown += 1
                self.view.frame_seen(image.width(), image.height())
                self._feed_meter(image)
                self.right_panel.feed_live(image)
                if self._live_note:                       # live view works again
                    self._live_note, self._event_note = False, ""
                    self._show_note()
            else:
                log.warning("a live frame could not be decoded (%d bytes)", len(frame[2]))

        self.client.poll()
        self._update_distance()
        self.cam.set_focal_length(self.client.focal_length)
        self._check_connect_reply()
        self.sync.tick()
        self.control.tick()
        self._tick_calibration()
        self.view.tick()
        self.handoff.tick()
        if self._side:
            self._collect_side()

        if now - self._fps_since >= FPS_INTERVAL:
            fps = self._frames_shown / (now - self._fps_since)
            self._frames_shown = 0
            self._fps_since = now
            if self.state == CONNECTED:
                self.fps_label.setText(f"{fps:.1f} fps")

        if now - self._last_health >= HEALTH_INTERVAL:
            self._last_health = now
            problem = "" if self.client.resetting else (self.client.health() or "")
            if problem != self._health_problem:
                self._health_problem = problem
                if problem:
                    log.warning("camera layer: %s", problem)
                self._show_note()

        if self._ctl_note and now > self._ctl_until and not self.editing:
            self._ctl_note = ""
            self._show_note()
        if now - self._last_refresh >= CONTROL_REFRESH:
            self._refresh_control()

    def _check_connect_reply(self):
        """Look at the reply of the connect command without waiting."""
        if self._connect_id is None:
            return
        try:
            self.client.wait(self._connect_id, 0)
        except CameraTimeout:
            return                      # no reply yet
        except CameraError as e:
            self._connect_id = None
            if self.state != CONNECTED:  # the worker may have connected by itself in the meantime
                self._enter_not_found(str(e), code=e.code)
            return
        self._connect_id = None
        if self.state not in (CONNECTED, CLOSING):
            self._set_state(CONNECTED)

    # ---- closing

    def closeEvent(self, event):
        if self.state == CLOSING:
            event.accept()
            return
        if self.editing and not self.editor.confirm_leave():
            event.ignore()
            return
        if self.editor is not None and self.editor.busy_exporting():
            self._close_after_export = True
            self.editor.message("Closing when the export is finished…")
            self._on_control_message("Closing when the export is finished…", "info")
            event.ignore()
            return
        if self.editing:
            self.editor.close_file()                     # nothing is asked a second time
        if self.editor is not None:
            self.editor.shutdown()
        log.info("closing")
        if self.calibrator is not None:
            self.calibrator.abort("closed", restore=True)
        t0 = time.monotonic()
        if self.state == CONNECTED and self.settings.remind_camera_off:
            remind_camera_off()
        self._set_state(CLOSING)
        self.timer.stop()
        self.hide()                     # looks closed at once; the camera is switched back during this call
        try:
            if self.client.is_alive():
                cid = self.client.disconnect(wait=False)
                self.client.wait(cid, CLOSE_DISCONNECT_WAIT)
        except CameraTimeout:
            log.warning("closing: the worker did not finish disconnecting within %.0f s, going on anyway",
                        CLOSE_DISCONNECT_WAIT)
        except CameraError as e:
            log.warning("closing: disconnect failed: %s", e)
        try:
            self.client.stop(timeout=CLOSE_STOP_WAIT)
        except Exception:
            log.exception("closing: stopping the worker failed")
        log.info("closed after %.1f s", time.monotonic() - t0)
        event.accept()


def remind_camera_off():
    """A desktop message that stays up after Shoot has closed; the closing does not wait for it."""
    if QGuiApplication.platformName() == "offscreen":       # the tests
        return
    try:
        subprocess.Popen(["notify-send", "-u", "critical", "-a", "Shoot", "Switch the camera off",
                          "It is still on. Switched off, it saves its battery, and may charge over the cable."],
                         start_new_session=True)
    except OSError as e:
        log.warning("the reminder to switch the camera off could not be shown: %s", e)


class _CameraAccess:
    """What the settings dialog may ask of the camera (see app/ui/settings_dialog.py)."""

    def __init__(self, window):
        self.w = window

    @property
    def connected(self):
        w = self.w
        return w.state == CONNECTED and w.client.is_alive() and not w.client.resetting and not w.control.capturing()

    def afmethod(self):
        value, choices = self.w.cam.values.get("afmethod"), self.w.cam.choices.get("afmethod")
        return (value, list(choices)) if value and choices else None

    def _read_clock(self):
        """The camera's clock as the camera reports it (`datetimeutc`), in seconds. Raises CameraError, KeyError, TypeError, ValueError."""
        info = self.w.client.get_settings(["datetimeutc"], timeout=CLOCK_TIMEOUT)
        return float(info["datetimeutc"]["value"])

    def clock_text(self):
        try:
            camera = self._read_clock()
        except (CameraError, KeyError, TypeError, ValueError) as e:
            log.info("the camera's clock could not be read: %s", e)
            return "Clock not readable"
        return f"{datetime.fromtimestamp(camera):%Y-%m-%d %H:%M:%S}, {_clock_difference(camera - time.time())}"

    def sync_clock(self):
        """Set the camera's clock to this computer's local time and check it by reading it back.

        The camera's own sync action ("syncdatetime") gave UTC instead of the local time on this system (9 December 2026:
        the camera showed 08:39 while the computer said 15:39), so the clock is written as a value (`datetimeutc`) and read
        back; if the answer is off by more than CLOCK_TOLERANCE seconds the written value is corrected by exactly that
        difference and written once more. The action is only the fallback when the value cannot be written."""
        client = self.w.client
        try:
            target = time.time()
            delta = 0.0
            for attempt in (1, 2):
                client.set_setting("datetimeutc", int(round(target)), timeout=10.0)
                delta = self._read_clock() - time.time()
                log.info("camera clock written (attempt %d, value %d): now %+.1f s from the computer", attempt, round(target), delta)
                if abs(delta) <= CLOCK_TOLERANCE:
                    return "Clock set. " + self.clock_text()
                target -= delta
            return f"The clock was written but is still {_clock_difference(delta)}. " + self.clock_text()
        except (CameraError, KeyError, TypeError, ValueError) as e:
            log.warning("writing the camera's clock failed (%s), trying the camera's own sync action", e)
        try:
            client.set_setting("syncdatetime", 1, timeout=10.0)
        except CameraError as e:
            log.warning("setting the camera's clock failed: %s", e)
            return f"The clock could not be set: {e}"
        return "Clock set with the camera's own action (it may use UTC). " + self.clock_text()
