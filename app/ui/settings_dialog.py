# 2.2
"""The settings dialog (spec chapter 10, Phase 8). Modal, opened by the gear button or Ctrl + ,.

Sections
  Files        Default Folder (folder picker), file name pattern (with a live example and the tokens, app/naming.py),
               "also save the JPEG that the camera makes next to the RAW" (leftover 7)
  Editor       a preset (the installed ones of settings.EDITOR_PRESETS), "None" or a custom command; open after every shot
  Live view    start on connect (used at the next start), frame rate 30 or 15
  Camera       capture target (fixed: Internal RAM), AF method (leftover 21), camera clock (leftover 20)
Rev 2.0: a second column with "Units" and the settings of Shoot's own editor (app/editor/ui/settings_sections.py,
editor spec chapter 9); they are left out if the editor's packages are missing.

OK is only possible while every field is usable (the reason is shown in the warning colour). The dialog knows nothing about the
camera: it is given a `camera` object with
    camera.connected                bool
    camera.afmethod()               (value, [choices]) or None
    camera.clock_text()             one line about the camera's clock
    camera.sync_clock()             sets the camera's clock from this computer, returns a sentence about the result
The clock button acts at once (it is an action, not a setting); everything else is only applied by OK: result_settings() is a
new Settings object, result_afmethod() the chosen AF method or None when it was not changed.
"""

import logging
import shlex
import shutil
from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
                               QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget)

from app import naming
from app.settings import FPS_CHOICES, Settings, available_presets
from app.ui import theme

NO_EDITOR = "none"
CUSTOM = "custom"
MIN_WIDTH = 1500


class SettingsDialog(QDialog):
    def __init__(self, settings, camera, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setModal(True)
        self.setMinimumWidth(MIN_WIDTH)
        self._settings = settings
        self._camera = camera
        self._af_start = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 12, 14, 12)
        outer.setSpacing(6)
        columns = QHBoxLayout()
        columns.setSpacing(28)
        outer.addLayout(columns)
        root = QVBoxLayout()                    # the left column: Shoot
        root.setSpacing(6)
        columns.addLayout(root, 3)

        # ---- files
        root.addWidget(self._title("Files"))
        form = self._form()
        self.dest_edit = QLineEdit(str(settings.destination))
        browse = QPushButton("Browse...")
        browse.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        browse.clicked.connect(self._browse)
        row = QHBoxLayout()
        row.addWidget(self.dest_edit, 1)
        row.addWidget(browse)
        form.addRow("Default Folder", row)
        self.pattern_edit = QLineEdit(settings.file_name_pattern)
        form.addRow("File name pattern", self.pattern_edit)
        self.example_label = QLabel("")
        self.example_label.setObjectName("rowName")
        form.addRow("", self.example_label)
        for line in (f"Tokens: {naming.TOKEN_LIST}", "{counter} is needed once. The extension is added by the program.",
                     "Without a session folder, photos go into one folder per day (YYYY-MM-DD) in it."):
            help_label = QLabel(line)
            help_label.setObjectName("rowName")
            form.addRow("", help_label)
        self.jpeg_box = QCheckBox("Also save the camera's JPEG next to the RAW (camera set to RAW + JPEG)")
        self.jpeg_box.setChecked(settings.save_jpeg)
        form.addRow("", self.jpeg_box)
        root.addLayout(form)

        # ---- editor
        root.addWidget(self._title("Editor"))
        form = self._form()
        self.editor_combo = QComboBox()
        for label, cmd in available_presets():
            self.editor_combo.addItem(label, cmd)
        self.editor_combo.addItem("None (only save the photos)", NO_EDITOR)
        self.editor_combo.addItem("Custom command", CUSTOM)
        self.custom_edit = QLineEdit()
        self.custom_edit.setPlaceholderText("for example: /usr/bin/darktable   (the photo is added at the end)")
        form.addRow("Editor", self.editor_combo)
        form.addRow("Command", self.custom_edit)
        self.open_box = QCheckBox("Open every photo in the editor after the shot")
        self.open_box.setChecked(settings.open_after_shot)
        form.addRow("", self.open_box)
        root.addLayout(form)
        self._select_editor(settings.editor)

        # ---- live view
        root.addWidget(self._title("Live view"))
        form = self._form()
        self.live_box = QCheckBox("Start live view when the camera connects (used at the next start)")
        self.live_box.setChecked(settings.live_view_on_connect)
        form.addRow("", self.live_box)
        self.fps_combo = QComboBox()
        for fps in FPS_CHOICES:
            self.fps_combo.addItem(f"{fps} frames per second" + (" (default)" if fps == 30 else ""), fps)
        self.fps_combo.setCurrentIndex(max(0, self.fps_combo.findData(settings.live_view_fps)))
        form.addRow("Frame rate", self.fps_combo)
        root.addLayout(form)

        # ---- camera
        root.addWidget(self._title("Camera"))
        form = self._form()
        target = QLabel("Internal RAM (fixed in this version)")
        target.setObjectName("rowName")
        form.addRow("Capture target", target)
        self.remind_box = QCheckBox("Remind me to switch off the camera when Shoot closes")
        self.remind_box.setChecked(settings.remind_camera_off)
        form.addRow("", self.remind_box)
        self.hdmi_box = QCheckBox("Camera HDMI (SHOOT is off while live view is on)")
        self.hdmi_box.setChecked(settings.camera_hdmi)
        form.addRow("", self.hdmi_box)
        self.af_combo = QComboBox()
        info = camera.afmethod() if camera.connected else None
        if info:
            value, choices = info
            for c in choices:
                self.af_combo.addItem(c, c)
            i = self.af_combo.findData(value)
            if i < 0:
                self.af_combo.addItem(value, value)
                i = self.af_combo.count() - 1
            self.af_combo.setCurrentIndex(i)
            self._af_start = value
        else:
            self.af_combo.addItem("Camera not connected" if not camera.connected else "not readable")
            self.af_combo.setEnabled(False)
        form.addRow("AF method", self.af_combo)
        af_help = QLabel("Live and LiveSpotAF follow the AF point best. Applied when you press OK.")
        af_help.setObjectName("rowName")
        form.addRow("", af_help)
        self.clock_label = QLabel(camera.clock_text() if camera.connected else "Camera not connected")
        self.clock_button = QPushButton("Set the camera clock from this computer")
        self.clock_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.clock_button.setEnabled(bool(camera.connected))
        self.clock_button.clicked.connect(self._sync_clock)
        form.addRow("Camera clock", self.clock_label)
        form.addRow("", self.clock_button)
        root.addLayout(form)
        root.addStretch(1)

        # ---- the editor's own settings, in a second column
        self.editor_sections = None
        try:
            from app.editor.ui.settings_sections import EditorSections
            self.editor_sections = EditorSections(settings)
            columns.addWidget(self.editor_sections, 2)
        except Exception:
            logging.getLogger("shoot.ui").exception("the editor's settings cannot be shown")

        # ---- message and buttons
        self.message = QLabel("")
        self.message.setWordWrap(True)
        outer.addWidget(self.message)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        outer.addWidget(self.buttons)

        self.dest_edit.textChanged.connect(self._check)
        self.pattern_edit.textChanged.connect(self._check)
        self.custom_edit.textChanged.connect(self._check)
        self.editor_combo.currentIndexChanged.connect(self._check)
        self._check()

    # ---- building helpers

    @staticmethod
    def _title(text):
        label = QLabel(text)
        label.setObjectName("sectionTitle")
        return label

    @staticmethod
    def _form():
        form = QFormLayout()
        form.setContentsMargins(4, 4, 4, 6)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(6)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        return form

    def _select_editor(self, editor):
        text = (editor or "").strip()
        if not text or text.lower() == NO_EDITOR:
            self.editor_combo.setCurrentIndex(self.editor_combo.findData(NO_EDITOR))
            return
        i = self.editor_combo.findData(text)
        if i >= 0:
            self.editor_combo.setCurrentIndex(i)
        else:
            self.editor_combo.setCurrentIndex(self.editor_combo.findData(CUSTOM))
            self.custom_edit.setText(text)

    # ---- actions

    def _browse(self):
        start = self.dest_edit.text().strip() or str(self._settings.destination)
        folder = QFileDialog.getExistingDirectory(self, "Default Folder", start)
        if folder:
            self.dest_edit.setText(folder)

    def _sync_clock(self):
        self.clock_button.setEnabled(False)
        text = self._camera.sync_clock()
        self.clock_label.setText(text)
        self.clock_button.setEnabled(bool(self._camera.connected))

    # ---- checking the fields

    def editor_command(self):
        data = self.editor_combo.currentData()
        if data == CUSTOM:
            return self.custom_edit.text().strip()
        return data

    def _check(self):
        problems, notes = [], []
        ok, why = naming.validate(self.pattern_edit.text())
        if ok:
            example = naming.render(self.pattern_edit.text(), datetime.now(), 7) + ".CR3"
            self.example_label.setText(f"Example: {example}")
        else:
            self.example_label.setText("")
            problems.append(f"File name pattern: {why}.")
        if not self.dest_edit.text().strip():
            problems.append("The Default Folder is empty.")
        custom = self.editor_combo.currentData() == CUSTOM
        self.custom_edit.setEnabled(custom)
        self.open_box.setEnabled(self.editor_combo.currentData() != NO_EDITOR)
        if custom:
            cmd = self.custom_edit.text().strip()
            if not cmd:
                problems.append("The custom editor command is empty.")
            else:
                try:
                    argv = shlex.split(cmd)
                except ValueError as e:
                    argv = []
                    problems.append(f"The editor command cannot be read ({e}).")
                if argv and shutil.which(argv[0]) is None:
                    notes.append(f"The program {argv[0]} was not found; the photos will be saved but not opened.")
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(not problems)
        text = " ".join(problems + notes)
        self.message.setText(text)
        self.message.setStyleSheet(f"color: {theme.WARNING};" if text else "")

    # ---- results (after exec() returned Accepted)

    def result_settings(self):
        s = Settings(path=self._settings.path)
        s.update_from(self._settings)           # what the dialog does not show stays as it is
        if self.editor_sections is not None:
            self.editor_sections.apply(s)
        s.destination = type(self._settings.destination)(self.dest_edit.text().strip()).expanduser()
        s.editor = self.editor_command() or NO_EDITOR
        s.open_after_shot = self.open_box.isChecked()
        s.file_name_pattern = self.pattern_edit.text()
        s.save_jpeg = self.jpeg_box.isChecked()
        s.remind_camera_off = self.remind_box.isChecked()
        s.camera_hdmi = self.hdmi_box.isChecked()
        s.live_view_on_connect = self.live_box.isChecked()
        s.live_view_fps = int(self.fps_combo.currentData())
        return s

    def result_afmethod(self):
        """The AF method chosen, or None if it was not changed (or could not be read)."""
        if self._af_start is None or not self.af_combo.isEnabled():
            return None
        value = self.af_combo.currentData()
        return value if value and value != self._af_start else None
