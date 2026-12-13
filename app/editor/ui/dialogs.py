# 1.0
"""The questions the editor asks. Each returns a plain value, so the editor's logic does not depend on the widgets."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFileDialog, QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QPushButton, QVBoxLayout)

from app.editor import sidecar



def _choice(parent, title, text, buttons, default, escape):
    """buttons: [(key, label, role)]. Returns the key."""
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setText(text)
    made = {}
    for key, label, role in buttons:
        made[box.addButton(label, role)] = key
        if key == default:
            box.setDefaultButton(list(made)[-1])
        if key == escape:
            box.setEscapeButton(list(made)[-1])
    box.exec()
    return made.get(box.clickedButton(), escape)


def unsaved(parent, name):
    """"save", "discard" or "cancel"."""
    role = QMessageBox.ButtonRole
    return _choice(parent, "Unsaved changes", f"Save the changes to {name}?",
                   [("save", "Save", role.AcceptRole), ("discard", "Discard", role.DestructiveRole),
                    ("cancel", "Cancel", role.RejectRole)], "save", "cancel")


def overwrite(parent, names):
    """"overwrite", "keep" or "cancel"."""
    role = QMessageBox.ButtonRole
    listed = "\n".join(names)
    return _choice(parent, "Export", f"These files already exist:\n{listed}",
                   [("overwrite", "Overwrite", role.DestructiveRole), ("keep", "Keep both", role.AcceptRole),
                    ("cancel", "Cancel", role.RejectRole)], "keep", "cancel")


def other_raw(parent):
    """True: open anyway."""
    role = QMessageBox.ButtonRole
    return _choice(parent, "Edit file", "This edit file was made for a different photo.",
                   [("open", "Open anyway", role.AcceptRole), ("cancel", "Cancel", role.RejectRole)],
                   "cancel", "cancel") == "open"


def warn(parent, title, text):
    QMessageBox.warning(parent, title, text)


def find_raw(parent, sht_path):
    name, _ = QFileDialog.getOpenFileName(
        parent, f"Where is the photo of {sht_path.name}?", str(sht_path.parent),
        "Photos (" + " ".join(f"*{s} *{s.upper()}" for s in sidecar.RAW_SUFFIXES + sidecar.IMAGE_SUFFIXES)
        + ");;All files (*)")
    return name or None


def save_as(parent, suggested):
    """The name of a new edit file, or None."""
    box = QFileDialog(parent, "Save As", str(suggested.parent), "Shoot edit (*.sht)")
    box.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
    box.setDefaultSuffix("sht")                 # before it asks about a file that is there
    box.selectFile(suggested.name)
    return box.selectedFiles()[0] if box.exec() else None


def open_file(parent, folder):
    name, _ = QFileDialog.getOpenFileName(parent, "Open", str(folder), sidecar.file_filter())
    return name or None


class LensDialog(QDialog):
    """The profiles for this camera. result: {"maker", "model"}, None for the detected lens; rejected: no change."""

    def __init__(self, info, current, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Lens profile")
        self.resize(620, 640)
        self.result_profile = current
        v = QVBoxLayout(self)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Search")
        self.list = QListWidget()
        v.addWidget(self.filter)
        v.addWidget(self.list, 1)
        for maker, model in info.db.profiles(info.camera):
            item = QListWidgetItem(model)
            item.setData(Qt.ItemDataRole.UserRole, {"maker": maker, "model": model})
            self.list.addItem(item)
            if info.lens is not None and (maker, model) == (info.lens.maker, info.lens.model):
                self.list.setCurrentItem(item)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        detected = info.detected.model if info.detected else "none"
        self.auto = QPushButton(f"Detected lens ({detected})")
        self.buttons.addButton(self.auto, QDialogButtonBox.ButtonRole.ResetRole)
        v.addWidget(self.buttons)
        self.filter.textChanged.connect(self._filter)
        self.list.itemDoubleClicked.connect(lambda item: self.accept())
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.auto.clicked.connect(self._auto)

    def _filter(self, text):
        words = text.lower().split()
        for i in range(self.list.count()):
            item = self.list.item(i)
            item.setHidden(not all(w in item.text().lower() for w in words))

    def _auto(self):
        self.list.setCurrentItem(None)
        self.result_profile = None
        super().accept()

    def accept(self):
        item = self.list.currentItem()
        if item is not None:
            self.result_profile = item.data(Qt.ItemDataRole.UserRole)
        super().accept()
