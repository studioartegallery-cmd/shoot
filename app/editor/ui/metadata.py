# 1.0
"""The metadata of the open photo, in the left sidebar above Export: first what one usually looks for, then everything
exiftool finds, by its group. exiftool runs beside the window (QProcess), so a large file does not hold it up. The text
can be selected and copied."""

import html
import json
import logging
import re
import shutil

from PySide6.QtCore import QProcess
from PySide6.QtGui import QTextOption
from PySide6.QtWidgets import QLabel, QTextBrowser, QVBoxLayout, QWidget

from app.ui import theme

log = logging.getLogger("shoot.editor")

# label, the tags it may come from (the first that is there)
SUMMARY = (("File", ("FileName",)), ("Type", ("FileType",)), ("Image size", ("ImageSize",)),
           ("File size", ("FileSize",)), ("Taken", ("SubSecDateTimeOriginal", "DateTimeOriginal", "CreateDate")),
           ("Changed", ("FileModifyDate",)), ("Make", ("Make",)), ("Camera", ("Model",)),
           ("Lens", ("LensModel", "LensID", "Lens")), ("Focal length", ("FocalLength",)),
           ("Shutter", ("ExposureTime", "ShutterSpeed")), ("Aperture", ("FNumber", "Aperture")), ("ISO", ("ISO",)),
           ("Exposure comp.", ("ExposureCompensation",)), ("White balance", ("WhiteBalance",)),
           ("Colour", ("ProfileDescription", "ColorSpace")), ("Resolution", ("XResolution",)),
           ("Software", ("Software",)), ("Artist", ("Artist", "By-line", "Creator")),
           ("Copyright", ("Copyright", "Rights")), ("Title", ("Title", "ObjectName", "Headline")),
           ("Description", ("Description", "ImageDescription", "Caption-Abstract")), ("Keywords", ("Keywords", "Subject")),
           ("Comment", ("Comment", "UserComment")))
SKIPPED_GROUPS = ("ExifTool", "ICC-", "ICC_Profile")    # the insides of the colour profile say nothing of the photo
SKIPPED_TAGS = ("Directory", "FilePermissions", "FileAccessDate", "FileInodeChangeDate")
LONGEST = 4000                                          # characters of one value


def _text(value):
    if isinstance(value, list):
        value = ", ".join(_text(v) for v in value)
    elif isinstance(value, dict):
        value = json.dumps(value, ensure_ascii=False)
    text = str(value).strip()
    return text if len(text) <= LONGEST else text[:LONGEST] + "…"


def sections(data):
    """[(heading, [(name, value)])] from exiftool's -j -G1 dictionary."""
    groups, first = {}, {}
    for key, value in data.items():
        group, _, tag = key.partition(":")
        if not tag or group.startswith(SKIPPED_GROUPS) and tag != "ProfileDescription":
            continue
        text = _text(value)
        if not text or text.startswith("(Binary data") or tag in SKIPPED_TAGS:
            continue
        first.setdefault(tag, text)
        if not group.startswith(SKIPPED_GROUPS):
            groups.setdefault(group, []).append((tag, text))
    summary = []
    for label, tags in SUMMARY:
        for tag in tags:
            if tag in first:
                summary.append((label, first[tag]))
                break
    return [("Photo", summary)] + [(name, rows) for name, rows in groups.items()]


def as_html(parts):
    def breakable(text):                                # a long word without spaces must not widen the panel
        text = re.sub(r"(\S{24})(?=\S)", "\\1\u200b", text)
        return html.escape(text).replace("\n", "<br>")

    out = []
    for heading, rows in parts:
        if not rows:
            continue
        out.append(f"<p style='margin:8px 0 3px 0; color:{theme.TEXT}'><b>{html.escape(heading)}</b></p>"
                   "<table width='100%' cellspacing='0' cellpadding='1'>")
        out += [f"<tr><td width='38%' style='color:{theme.TEXT_DIM}'>{breakable(name)}</td>"
                f"<td style='color:{theme.TEXT}'>{breakable(value)}</td></tr>" for name, value in rows]
        out.append("</table>")
    return "".join(out)


class MetadataPanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("row")
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        title = QLabel("Metadata")
        title.setObjectName("sectionTitle")
        v.addWidget(title)
        self.view = QTextBrowser()
        self.view.setOpenLinks(False)
        self.view.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.view.setStyleSheet(f"QTextBrowser {{ background: {theme.PANEL}; border: none; padding: 0 4px; "
                                "font-size: 12px; }")
        self.view.setMinimumHeight(120)
        v.addWidget(self.view, 1)
        self.parts = []
        self._process = None

    def clear(self):
        process, self._process = self._process, None
        if process is not None:
            process.finished.disconnect()
            process.kill()
            process.waitForFinished(1000)
            process.deleteLater()
        self.parts = []
        self.view.clear()

    def show_file(self, path):
        self.clear()
        exe = shutil.which("exiftool")
        if exe is None:
            self.view.setPlainText("exiftool is not installed, so the metadata cannot be read.")
            return
        process = self._process = QProcess(self)
        process.finished.connect(lambda *args: self._read(process))
        process.start(exe, ["-j", "-G1", "-api", "largefilesupport=1", str(path)])

    def _read(self, process):
        if process is not self._process:
            return
        self._process = None
        try:
            data = json.loads(bytes(process.readAllStandardOutput()).decode("utf-8", "replace"))[0]
        except (ValueError, IndexError) as e:
            log.warning("metadata cannot be shown: %s", e)
            self.view.setPlainText("No metadata could be read.")
            return
        finally:
            process.deleteLater()
        self.parts = sections(data)
        self.view.setHtml(as_html(self.parts))
