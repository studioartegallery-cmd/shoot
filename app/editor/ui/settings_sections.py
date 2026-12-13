# 1.0
"""The sections of the settings dialog that belong to the editor (spec chapter 9): "Units" and "Shoot editor".
Sizes are kept in millimetres and pixels per inch whatever unit is shown."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (QColorDialog, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QPushButton, QSpinBox, QVBoxLayout, QWidget)

from app.editor import colour, export, units
from app.editor.ui.widgets import check


def _title(text):
    label = QLabel(text)
    label.setObjectName("sectionTitle")
    return label


def _form():
    form = QFormLayout()
    form.setContentsMargins(4, 4, 4, 6)
    form.setHorizontalSpacing(14)
    form.setVerticalSpacing(6)
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
    return form


def _line(*widgets):
    h = QHBoxLayout()
    h.setSpacing(8)
    for w in widgets:
        h.addWidget(w)
    h.addStretch(1)
    return h


def _combo(items, current):
    c = QComboBox()
    for key, text in items:
        c.addItem(text, key)
    c.setCurrentIndex(max(0, c.findData(current)))
    return c


class ColourButton(QPushButton):
    def __init__(self, color):
        super().__init__()
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.clicked.connect(self._choose)
        self.set_color(color)

    def set_color(self, color):
        self.color = color
        swatch = QPixmap(16, 16)
        swatch.fill(QColor(color))
        self.setIcon(QIcon(swatch))
        self.setText(color)

    def _choose(self):
        picked = QColorDialog.getColor(QColor(self.color), self, "Colour")
        if picked.isValid():
            self.set_color(picked.name())


class EditorSections(QWidget):
    def __init__(self, settings, parent=None):
        super().__init__(parent)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)
        self._ppi = settings.default_ppi
        self._frame_mm = settings.frame_width_mm
        self._unit, self._res = settings.length_unit, settings.resolution_unit

        v.addWidget(_title("Units"))
        form = _form()
        self.length = _combo([(u, units.LENGTH_NAMES[u]) for u in units.LENGTH_UNITS], self._unit)
        self.resolution_unit = _combo([(u, units.RESOLUTION_NAMES[u]) for u in units.RESOLUTION_UNITS], self._res)
        self.ppi = QDoubleSpinBox()
        self.ppi.setDecimals(1)
        self.ppi.setRange(1, 20000)
        self.ppi.setFixedWidth(140)
        form.addRow("Length", self.length)
        form.addRow("Resolution", self.resolution_unit)
        form.addRow("Default resolution", _line(self.ppi))
        v.addLayout(form)

        v.addWidget(_title("Shoot editor: new photos"))
        form = _form()
        self.lens = check("Lens correction on")
        self.lens.setChecked(settings.lens_correction_on)
        form.addRow("", self.lens)
        self.frame = check("Frame on")
        self.frame.setChecked(settings.frame_on)
        form.addRow("", self.frame)
        self.frame_width = QDoubleSpinBox()
        self.frame_width.setFixedWidth(140)
        self.frame_color = ColourButton(settings.frame_color)
        form.addRow("Frame width", _line(self.frame_width, self.frame_color))
        v.addLayout(form)

        v.addWidget(_title("Shoot editor: export"))
        form = _form()
        self.format = _combo([(f, export.FORMAT_NAMES[f]) for f in export.FORMATS], settings.export_format)
        form.addRow("Format", self.format)
        self.quality = QSpinBox()
        self.quality.setRange(1, 100)
        self.quality.setValue(settings.jpeg_quality)
        self.quality.setFixedWidth(100)
        form.addRow("JPEG quality", _line(self.quality))
        self.space = _combo([(colour.SRGB, "sRGB"), (colour.ADOBE, "Adobe RGB (1998)")], settings.export_space)
        form.addRow("Colour space", self.space)
        self.folder_rule = _combo([("sub", "An \"export\" folder next to the RAW"), ("fixed", "Always this folder:")],
                                  "fixed" if settings.export_folder else "sub")
        form.addRow("Folder", self.folder_rule)
        self.folder = QLineEdit(settings.export_folder)
        browse = QPushButton("Browse...")
        browse.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        browse.clicked.connect(self._browse)
        line = QHBoxLayout()
        line.addWidget(self.folder, 1)
        line.addWidget(browse)
        self.folder_browse = browse
        form.addRow("", line)
        note = QLabel("Photos of a session folder are always exported into it.")
        note.setObjectName("rowName")
        form.addRow("", note)
        v.addLayout(form)

        v.addWidget(_title("Shoot editor: Instagram copies"))
        form = _form()
        self.ig = check("Make Instagram copies")
        self.ig.setChecked(settings.instagram_on)
        form.addRow("", self.ig)
        self.ig_boxes = {}
        for key, label, on, size in (("9x16", "9:16", settings.instagram_9x16, settings.instagram_size_9x16),
                                     ("1x1", "1:1", settings.instagram_1x1, settings.instagram_size_1x1)):
            box = check(f"Make the {label} copy")
            box.setChecked(on)
            pair = []
            for value in size:
                spin = QSpinBox()
                spin.setRange(16, 16000)
                spin.setValue(value)
                spin.setFixedWidth(100)
                pair.append(spin)
            self.ig_boxes[key] = (box, pair)
            form.addRow("", box)
            form.addRow(f"{label} size (px)", _line(pair[0], QLabel("×"), pair[1]))
        self.background = ColourButton(settings.instagram_background)
        form.addRow("Background", _line(self.background))
        v.addLayout(form)
        v.addStretch(1)

        self._show_values()
        self.length.currentIndexChanged.connect(self._units_changed)
        self.resolution_unit.currentIndexChanged.connect(self._units_changed)
        self.ppi.valueChanged.connect(self._ppi_typed)
        self.frame_width.valueChanged.connect(self._frame_typed)
        self.folder_rule.currentIndexChanged.connect(self._folder_rule)
        self._folder_rule()

    def _show_values(self):
        for w in (self.ppi, self.frame_width):
            w.blockSignals(True)
        self.ppi.setSuffix(f" {self._res}")
        self.ppi.setValue(units.ppi_to(self._ppi, self._res))
        self.frame_width.setDecimals(units.DECIMALS[self._unit])
        self.frame_width.setRange(0, units.from_mm(1000.0, self._unit, self._ppi))
        self.frame_width.setSuffix(f" {self._unit}")
        self.frame_width.setValue(units.from_mm(self._frame_mm, self._unit, self._ppi))
        for w in (self.ppi, self.frame_width):
            w.blockSignals(False)

    def _units_changed(self, *_):
        self._unit, self._res = self.length.currentData(), self.resolution_unit.currentData()
        self._show_values()                     # the same sizes, shown in the other unit

    def _ppi_typed(self, value):
        self._ppi = min(20000.0, max(1.0, units.ppi_from(value, self._res)))
        self._show_values()

    def _frame_typed(self, value):
        self._frame_mm = min(1000.0, max(0.0, units.to_mm(value, self._unit, self._ppi)))

    def _folder_rule(self, *_):
        fixed = self.folder_rule.currentData() == "fixed"
        self.folder.setEnabled(fixed)
        self.folder_browse.setEnabled(fixed)

    def _browse(self):
        folder = QFileDialog.getExistingDirectory(self, "Export folder", self.folder.text())
        if folder:
            self.folder.setText(folder)

    def apply(self, s):
        """Put the values of the dialog into the settings object s."""
        s.length_unit, s.resolution_unit, s.default_ppi = self._unit, self._res, float(self._ppi)
        s.lens_correction_on, s.frame_on = self.lens.isChecked(), self.frame.isChecked()
        s.frame_width_mm, s.frame_color = float(self._frame_mm), self.frame_color.color
        s.export_format, s.jpeg_quality = self.format.currentData(), self.quality.value()
        s.export_space = self.space.currentData()
        s.export_folder = self.folder.text().strip() if self.folder_rule.currentData() == "fixed" else ""
        s.instagram_on = self.ig.isChecked()
        s.instagram_9x16, s.instagram_1x1 = (self.ig_boxes[k][0].isChecked() for k in ("9x16", "1x1"))
        s.instagram_size_9x16, s.instagram_size_1x1 = ([sp.value() for sp in self.ig_boxes[k][1]]
                                                       for k in ("9x16", "1x1"))
        s.instagram_background = self.background.color
