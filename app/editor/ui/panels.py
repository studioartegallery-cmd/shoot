# 1.0
"""The panels around the image (spec 4.3, 4.5, chapter 8): history, export, histogram and the status bar."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (QComboBox, QFileDialog, QFrame, QLabel, QListWidget, QListWidgetItem,
                               QProgressBar, QSizePolicy, QVBoxLayout, QHBoxLayout, QWidget)

from app.editor import colour, export
from app.editor.ui.histogram_drag import DragHistogram
from app.editor.ui.widgets import NumberBox, button, check, dim_label, row
from app.ui import theme


def title(text):
    label = QLabel(text)
    label.setObjectName("sectionTitle")
    return label


def box():
    w = QWidget()
    w.setObjectName("row")
    v = QVBoxLayout(w)
    v.setContentsMargins(8, 5, 8, 4)
    v.setSpacing(4)
    return w, v


def set_on(b, on):
    if bool(b.property("on")) != on:
        b.setProperty("on", on)
        b.style().unpolish(b)
        b.style().polish(b)


class HistoryPanel(QWidget):
    step_chosen = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("row")
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        v.addWidget(title("History"))
        self.list = QListWidget()
        self.list.setObjectName("history")
        self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setStyleSheet(
            f"QListWidget {{ background: {theme.PANEL}; border: none; }}"
            f"QListWidget::item {{ padding: 2px 8px; }}"
            f"QListWidget::item:selected {{ background: {theme.BUTTON_HOVER}; color: {theme.TEXT}; }}")
        self.list.itemClicked.connect(lambda item: self.step_chosen.emit(self.list.row(item)))
        v.addWidget(self.list, 1)

    def show_history(self, history):
        self.list.clear()
        if history is None:
            return
        for i, step in enumerate(history.steps):
            item = QListWidgetItem(step["label"])
            if i > history.index:
                item.setForeground(QBrush(QColor(theme.BUTTON_DISABLED_TEXT)))
            self.list.addItem(item)
        self.list.setCurrentRow(history.index)
        self.list.scrollToItem(self.list.item(history.index))


class ExportPanel(QWidget):
    export_requested = Signal()
    show_requested = Signal()
    options_changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("row")
        self.options = dict(export.OPTIONS)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 6)
        outer.setSpacing(0)
        outer.addWidget(title("Export"))
        w, v = box()
        outer.addWidget(w)

        self.format = QComboBox()
        for key in export.FORMATS:
            self.format.addItem(export.FORMAT_NAMES[key], key)
        self.format.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        v.addLayout(row(dim_label("Format"), None, self.format))
        self.quality_row = QWidget()
        self.quality_row.setObjectName("row")
        q = QHBoxLayout(self.quality_row)
        q.setContentsMargins(0, 0, 0, 0)
        self.quality = NumberBox()
        self.quality.setDecimals(0)
        self.quality.setRange(1, 100)
        self.quality.setFixedWidth(60)
        q.addWidget(dim_label("JPEG quality"))
        q.addStretch(1)
        q.addWidget(self.quality)
        v.addWidget(self.quality_row)
        self.space = QComboBox()
        for key in colour.SPACES:
            self.space.addItem("sRGB" if key == colour.SRGB else "Adobe RGB (1998)", key)
        self.space.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        v.addLayout(row(dim_label("Colour space"), None, self.space))
        self.ig = check("Instagram copies")
        self.ig_9x16 = check("9:16")
        self.ig_1x1 = check("1:1")
        v.addWidget(self.ig)
        v.addLayout(row(dim_label("   "), self.ig_9x16, self.ig_1x1, None, spacing=14))
        self.folder_label = dim_label("")
        self.folder_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.folder_button = button("Change…", "Choose the export folder")
        self.folder_default = button("Default", "Next to the photo: with it in the session folder, otherwise in an \"export\" folder")
        v.addLayout(row(dim_label("Folder"), None, self.folder_default, self.folder_button))
        v.addWidget(self.folder_label)
        self.export_button = button("Export", "Ctrl+E")
        self.show_button = button("Show in folder")
        v.addLayout(row(self.export_button, self.show_button))
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(8)
        v.addWidget(self.progress)
        self.progress.hide()
        self.show_button.hide()
        self.default_folder = ""

        self.format.currentIndexChanged.connect(self._read)
        self.space.currentIndexChanged.connect(self._read)
        self.quality.valueChanged.connect(self._read)
        for c in (self.ig, self.ig_9x16, self.ig_1x1):
            c.toggled.connect(self._read)
        self.folder_button.clicked.connect(self._choose_folder)
        self.folder_default.clicked.connect(lambda: self._folder(""))
        self.export_button.clicked.connect(self.export_requested.emit)
        self.show_button.clicked.connect(self.show_requested.emit)

    def set_options(self, options, raw_path=None):
        self.options = dict(options)
        widgets = (self.format, self.space, self.quality, self.ig, self.ig_9x16, self.ig_1x1)
        for w in widgets:
            w.blockSignals(True)
        self.format.setCurrentIndex(self.format.findData(options["format"]))
        self.space.setCurrentIndex(self.space.findData(options["space"]))
        self.quality.setValue(options["quality"])
        self.ig.setChecked(options["ig"])
        self.ig_9x16.setChecked(options["ig_9x16"])
        self.ig_1x1.setChecked(options["ig_1x1"])
        for w in widgets:
            w.blockSignals(False)
        if raw_path is not None:
            self.default_folder = str(export.folder_for(raw_path, dict(options, folder="")))
        self._shown()

    def _shown(self):
        self.quality_row.setVisible(self.options["format"] == "jpeg")
        self.ig_9x16.setEnabled(self.options["ig"])
        self.ig_1x1.setEnabled(self.options["ig"])
        folder = self.options["folder"] or self.default_folder
        metrics = self.folder_label.fontMetrics()
        self.folder_label.setText(metrics.elidedText(folder, Qt.TextElideMode.ElideLeft, 250))
        self.folder_label.setToolTip(folder)
        self.folder_default.setVisible(bool(self.options["folder"]))

    def _read(self, *_):
        self.options.update(format=self.format.currentData(), space=self.space.currentData(),
                            quality=int(self.quality.value()), ig=self.ig.isChecked(),
                            ig_9x16=self.ig_9x16.isChecked(), ig_1x1=self.ig_1x1.isChecked())
        self._shown()
        self.options_changed.emit()

    def _folder(self, folder):
        self.options["folder"] = folder
        self._shown()
        self.options_changed.emit()

    def _choose_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Export folder", self.options["folder"] or self.default_folder)
        if folder:
            self._folder(folder)

    def set_busy(self, busy):
        self.export_button.setEnabled(not busy)
        self.progress.setVisible(busy)
        if busy:
            self.progress.setValue(0)
            self.show_button.hide()

    def set_progress(self, fraction):
        self.progress.setValue(int(fraction * 1000))

    def set_done(self, ok):
        self.set_busy(False)
        self.show_button.setVisible(ok)


class HistogramBox(QWidget):
    """The histogram of Shoot's right sidebar, for the picture in the editor (without the frame)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("row")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(title("Histogram"))
        w, v = box()
        outer.addWidget(w)
        self.buttons = {}
        for items in ((("luma", "Brightness"), ("rgb", "RGB"), ("split", "R G B")), (("lin", "Lin"), ("log", "Log"))):
            line = []
            for key, text in items:
                b = button(text)
                b.clicked.connect(lambda checked=False, k=key: self.choose(k))
                self.buttons[key] = b
                line.append(b)
            v.addLayout(row(*line))
        self.graph = DragHistogram()
        v.addWidget(self.graph)
        self.values = {}
        for key, text in (("highlights", "Highlights clipped"), ("shadows", "Shadows clipped")):
            value = QLabel("-")
            value.setObjectName("rowValue")
            self.values[key] = value
            v.addLayout(row(dim_label(text), None, value))
        set_on(self.buttons["luma"], True)
        set_on(self.buttons["lin"], True)
        self.set_data(None)

    def choose(self, key):
        if key in ("lin", "log"):
            self.graph.set_scale(key)
            for k in ("lin", "log"):
                set_on(self.buttons[k], k == key)
        else:
            self.graph.set_mode(key)
            for k in ("luma", "rgb", "split"):
                set_on(self.buttons[k], k == key)

    def set_data(self, data):
        self.data = data
        self.graph.set_data(data, "No picture")
        for key, label in self.values.items():
            if data is None:
                label.setText("-")
                label.setStyleSheet(f"color: {theme.TEXT_DIM};")
            else:
                warn = data.highlights_warn if key == "highlights" else data.shadows_warn
                label.setText(f"{getattr(data, key):.1f} %")
                label.setStyleSheet(f"color: {theme.WARNING};" if warn else "")


class StatusBar(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("panel")
        h = QHBoxLayout(self)
        h.setContentsMargins(10, 3, 6, 3)
        h.setSpacing(18)
        self.file = QLabel("")
        self.size = dim_label("")
        self.warning = QLabel("")
        self.warning.setStyleSheet(f"color: {theme.WARNING};")
        self.message = QLabel("")
        self.message.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setTextVisible(False)
        self.progress.setFixedSize(140, 8)
        self.progress.hide()
        self.zoom = dim_label("")
        self.fit_button = button("Fit", "The whole picture")
        self.before_button = button("Before / after", "B")
        h.addWidget(self.file)
        h.addWidget(self.size)
        h.addWidget(self.warning)
        h.addWidget(self.message, 1)
        h.addWidget(self.progress)
        h.addWidget(self.zoom)
        h.addWidget(self.fit_button)
        h.addWidget(self.before_button)
