# 1.6
"""The tools of the right sidebar (spec chapter 6), in the order one works (rev 1.4): check the picture and the
light, then shape it, then colour and tone. Only the order: every tool can be used at any time. The panel reads the editor's
working edits and calls back into the editor; it holds no state of its own about the photo."""

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QColorDialog, QLabel, QVBoxLayout, QWidget

from app.editor import card, geometry, params, units
from app.editor.ui.coloreq_box import ColourEqBox
from app.editor.ui.levels_box import LevelsBox
from app.editor.ui.panels import set_on
from app.editor.ui.widgets import Combo, NumberBox, Section, ValueSlider, button, check, dim_label, row
from app.ui import sensor_view, theme

RATIOS = (("free", "Free"), ("original", "Original"), ("1:1", "1 : 1"), ("4:5", "4 : 5"), ("3:2", "3 : 2"),
          ("2:3", "2 : 3"), ("16:9", "16 : 9"))


def chain_icon(linked):
    pix = QPixmap(48, 28)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(QColor(theme.TEXT), 3))
    if linked:
        p.drawRoundedRect(QRectF(5, 8, 22, 12), 6, 6)
        p.drawRoundedRect(QRectF(21, 8, 22, 12), 6, 6)
    else:
        p.drawRoundedRect(QRectF(2, 8, 17, 12), 6, 6)
        p.drawRoundedRect(QRectF(29, 8, 17, 12), 6, 6)
        p.drawLine(QPointF(22, 3), QPointF(26, 9))
        p.drawLine(QPointF(22, 25), QPointF(26, 19))
    p.end()
    return QIcon(pix)


def heading(text):
    label = QLabel(text)
    label.setObjectName("panelTitle")
    return label


def _box(decimals, lo, hi, width=92):
    b = NumberBox()
    b.setDecimals(decimals)
    b.setRange(lo, hi)
    b.setFixedWidth(width)
    return b


def _plain():
    w = QWidget()
    w.setObjectName("row")
    v = QVBoxLayout(w)
    v.setContentsMargins(0, 0, 0, 0)
    v.setSpacing(4)
    return w, v


class ToolsPanel(QWidget):
    def __init__(self, editor, parent=None):
        super().__init__(parent)
        self.editor = editor
        self.setObjectName("row")
        v = QVBoxLayout(self)
        v.setContentsMargins(4, 0, 4, 8)
        v.setSpacing(4)
        v.addWidget(heading("Check"))
        for build in (self._build_rotate, self._build_lens, self._build_sensor):
            v.addWidget(build())
        v.addWidget(heading("Geometry"))
        for build in (self._build_perspective, self._build_crop, self._build_scale, self._build_frame):
            v.addWidget(build())
        v.addWidget(heading("Tone"))
        v.addWidget(self._build_card())
        v.addWidget(self._build_wb())
        self.tone = Section("Exposure and tone")
        self.exposure = ValueSlider("Exposure", -3.0, 3.0, 0.0, decimals=2, step=0.1, suffix=" EV")
        self.black = ValueSlider("Blacks", -100, 100, 0)
        self.contrast = ValueSlider("Contrast", -100, 100, 0)
        self.clarity = ValueSlider("Clarity", -100, 100, 0)
        self.structure = ValueSlider("Structure", -100, 100, 0)
        for key, slider, label in (("exposure", self.exposure, "Exposure"), ("black", self.black, "Blacks"),
                                   ("contrast", self.contrast, "Contrast"),
                                   ("clarity", self.clarity, "Clarity"), ("structure", self.structure, "Structure")):
            slider.changed.connect(lambda value, k=key: self._tone(k, value))
            slider.committed.connect(lambda value, k=key, t=label: self._tone_done(k, t))
            self.tone.body.addWidget(slider)
        self.channels = {}
        for key, label in zip(params.CHANNELS, ("Red", "Green", "Blue")):
            slider = self.channels[key] = ValueSlider(label, -2.0, 2.0, 0.0, decimals=2, step=0.05, suffix=" EV")
            slider.changed.connect(lambda value, k=key: self._tone(k, value))
            slider.committed.connect(lambda value, k=key, t=label: self._tone_done(k, t))
            self.tone.body.addWidget(slider)
        v.addWidget(self.tone)
        self.levels = LevelsBox(editor)
        self.coloreq = ColourEqBox(editor)
        v.addWidget(self.levels.section)
        v.addWidget(self.coloreq.section)
        v.addStretch(1)

    # ---------------------------------------------------------- lens

    def _build_lens(self):
        s = self.lens_section = Section("Lens correction")
        self.lens_on = check("On")
        self.lens_change = button("Change…", "Choose the lens profile")
        s.body.addLayout(row(self.lens_on, None, self.lens_change))
        self.lens_name = dim_label("")
        self.lens_name.setWordWrap(True)
        s.body.addWidget(self.lens_name)
        self.lens_box, v = _plain()
        self.distortion = check("Distortion")
        self.vignetting = check("Vignetting")
        self.tca = check("Chromatic aberration")
        v.addLayout(row(self.distortion, self.vignetting, None, spacing=14))
        v.addWidget(self.tca)
        self.distortion_amount = ValueSlider("Distortion amount", 0, 200, 100, signed=False, suffix=" %")
        self.vignetting_amount = ValueSlider("Vignetting amount", 0, 200, 100, signed=False, suffix=" %")
        v.addWidget(self.distortion_amount)
        v.addWidget(self.vignetting_amount)
        s.body.addWidget(self.lens_box)
        self.manual = ValueSlider("Manual distortion", -100, 100, 0)
        s.body.addWidget(self.manual)
        self.lens_on.clicked.connect(
            lambda on: self.editor.apply("lens", "Lens correction " + ("on" if on else "off"),
                                         lambda e: e["lens"].update(on=on)))
        self.lens_change.clicked.connect(self.editor.choose_lens)
        for key, box, label in (("distortion", self.distortion, "distortion"), ("vignetting", self.vignetting,
                                "vignetting"), ("tca", self.tca, "chromatic aberration")):
            box.clicked.connect(
                lambda on, k=key, t=label: self.editor.apply("lens", f"Lens {t} " + ("on" if on else "off"),
                                                             lambda e: e["lens"].update({k: on})))
        for key, slider in (("distortion_amount", self.distortion_amount),
                            ("vignetting_amount", self.vignetting_amount), ("manual", self.manual)):
            slider.changed.connect(lambda value, k=key: self.editor.preview(lambda e: e["lens"].update({k: value})))
            slider.committed.connect(lambda value: self.editor.commit("lens-amount", "Lens correction"))
        return s

    # ---------------------------------------------------------- rotate

    def _build_rotate(self):
        s = self.rotate_section = Section("Rotate")
        self.left = button("Rotate left", "90° anticlockwise")
        self.right = button("Rotate right", "90° clockwise")
        self.left.clicked.connect(lambda: self.editor.rotate(False))
        self.right.clicked.connect(lambda: self.editor.rotate(True))
        s.body.addLayout(row(self.left, self.right))
        return s

    # ---------------------------------------------------------- perspective

    def _build_perspective(self):
        s = self.perspective_section = Section("Perspective")
        self.perspective_button = button("Perspective", "Straighten the artwork with guides")
        self.perspective_button.clicked.connect(lambda: self.editor.start_mode("perspective"))
        s.body.addWidget(self.perspective_button)
        self.perspective_box, v = _plain()
        self.place_guides = button("Place guides", "All four guides 10 % from the edges")
        self.place_guides.clicked.connect(lambda: self.editor.mode.place_guides())
        v.addWidget(self.place_guides)
        help_text = dim_label("Drag guides out of the rulers. Then click on a corner of the artwork: it goes to its "
                              "circle and a magnifying frame opens. The arrow keys move the picture one pixel at a "
                              "time (Shift: ten, Ctrl: twenty) until the corner sits on the black lines. A click in the frame "
                              "moves that spot onto the lines. Enter keeps the corner, Esc undoes it. A corner pushed past the "
                              "edge: turn the wheel to step back, then click on it.")
        help_text.setWordWrap(True)
        v.addWidget(help_text)
        v.addWidget(dim_label("Real size of the artwork (optional)"))
        self.real_w = _box(3, 0, 1e6)
        self.real_h = _box(3, 0, 1e6)
        for b in (self.real_w, self.real_h):
            b.setSpecialValueText("—")
            b.valueChanged.connect(self._real_size)
        self.real_w_label, self.real_h_label = dim_label("Width"), dim_label("Height")
        v.addLayout(row(self.real_w_label, None, self.real_w))
        v.addLayout(row(self.real_h_label, None, self.real_h))
        self.crop_to_guides = check("Crop to guides")
        self.crop_to_guides.clicked.connect(self._crop_to_guides)
        v.addWidget(self.crop_to_guides)
        self.perspective_warning = QLabel("These points cannot be used together.")
        self.perspective_warning.setStyleSheet(f"color: {theme.WARNING};")
        self.perspective_warning.setWordWrap(True)
        v.addWidget(self.perspective_warning)
        self.perspective_reset = button("Reset perspective", "Forget the corners")
        self.perspective_reset.clicked.connect(lambda: self.editor.mode.reset())
        v.addWidget(self.perspective_reset)
        self.perspective_ok = button("OK", "Enter")
        self.perspective_cancel = button("Cancel", "Esc")
        self.perspective_ok.clicked.connect(lambda: self.editor.finish_mode(True))
        self.perspective_cancel.clicked.connect(lambda: self.editor.finish_mode(False))
        v.addLayout(row(self.perspective_ok, self.perspective_cancel))
        s.body.addWidget(self.perspective_box)
        return s

    def _real_size(self, _value):
        unit, ppi = self.editor.settings.length_unit, self.editor.ruler_ppi()
        w, h = self.real_w.value(), self.real_h.value()
        size = [units.to_mm(w, unit, ppi), units.to_mm(h, unit, ppi)] if w > 0 and h > 0 else None
        self.editor.mode.set_real_size(size)

    def _crop_to_guides(self, on):
        self.editor.work["perspective"]["crop_to_guides"] = on

    # ---------------------------------------------------------- crop

    def _build_crop(self):
        s = self.crop_section = Section("Crop")
        self.crop_button = button("Crop")
        self.crop_button.clicked.connect(lambda: self.editor.start_mode("crop"))
        s.body.addWidget(self.crop_button)
        self.crop_box, v = _plain()
        self.ratio = Combo()
        self.ratio.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.ratio.currentIndexChanged.connect(
            lambda i: self.editor.mode and self.editor.mode.set_ratio(self.ratio.itemData(i)))
        v.addLayout(row(dim_label("Ratio"), None, self.ratio))
        self.crop_info = dim_label("")
        self.crop_info.setWordWrap(True)
        v.addWidget(self.crop_info)
        self.crop_reset = button("Reset crop")
        self.crop_reset.clicked.connect(self._reset_crop)
        v.addWidget(self.crop_reset)
        self.crop_ok = button("OK", "Enter")
        self.crop_cancel = button("Cancel", "Esc")
        self.crop_ok.clicked.connect(lambda: self.editor.finish_mode(True))
        self.crop_cancel.clicked.connect(lambda: self.editor.finish_mode(False))
        v.addLayout(row(self.crop_ok, self.crop_cancel))
        s.body.addWidget(self.crop_box)
        return s

    def _reset_crop(self):
        self.editor.mode.rect = [0.0, 0.0, 1.0, 1.0]
        self.ratio.setCurrentIndex(0)
        self.editor.mode.set_ratio("free")

    def fill_ratios(self, current, artwork):
        self.ratio.blockSignals(True)
        self.ratio.clear()
        for key, text in RATIOS:
            self.ratio.addItem(text, key)
        if artwork:
            self.ratio.addItem("Artwork", "artwork")
        i = self.ratio.findData(current)
        self.ratio.setCurrentIndex(max(0, i))
        self.ratio.blockSignals(False)

    # ---------------------------------------------------------- scale

    def _build_scale(self):
        s = self.scale_section = Section("Scale")
        self.scale_info = dim_label("")
        self.scale_info.setWordWrap(True)
        s.body.addWidget(self.scale_info)
        self.width_box = _box(1, 0.001, 1e6)
        self.height_box = _box(1, 0.001, 1e6)
        self.width_label, self.height_label = dim_label("Width"), dim_label("Height")
        self.link = button("", "Width and height linked (unlink to stretch)", checkable=True)
        self.link.setFixedWidth(46)
        fields = QVBoxLayout()
        fields.setSpacing(4)
        fields.addLayout(row(self.width_label, None, self.width_box))
        fields.addLayout(row(self.height_label, None, self.height_box))
        holder = row(spacing=8)
        holder.addLayout(fields, 1)
        holder.addWidget(self.link, 0, Qt.AlignmentFlag.AlignVCenter)
        s.body.addLayout(holder)
        self.resolution = _box(1, 1, 20000)
        self.resolution_label = dim_label("Resolution")
        s.body.addLayout(row(self.resolution_label, None, self.resolution))
        self.resample = check("Resample", "On: the pixels change. Off: only the resolution changes.")
        s.body.addWidget(self.resample)
        self.artwork_size = button("Use artwork size", "The real size entered in Perspective")
        self.scale_reset = button("Reset scale")
        s.body.addWidget(self.artwork_size)
        s.body.addWidget(self.scale_reset)
        self.width_box.valueChanged.connect(lambda v: self._size_typed("width", v))
        self.height_box.valueChanged.connect(lambda v: self._size_typed("height", v))
        self.resolution.valueChanged.connect(self._resolution_typed)
        self.link.clicked.connect(self._link)
        self.resample.clicked.connect(self._resample)
        self.artwork_size.clicked.connect(self._artwork_size)
        self.scale_reset.clicked.connect(self._reset_scale)
        return s

    def _scale_commit(self, change):
        def fn(e):
            change(e["scale"])
        self.editor.apply("scale", None, fn)

    def _size_typed(self, side, value):
        geo = self.editor.geometry("final")
        mm = units.to_mm(value, self.editor.settings.length_unit, geo.ppi)
        other = "height" if side == "width" else "width"

        def change(scale):
            scale[side + "_mm"] = mm
            if scale["linked"] or not scale["resample"]:
                scale[other + "_mm"] = None
        self._scale_commit(change)

    def _resolution_typed(self, value):
        ppi = units.ppi_from(value, self.editor.settings.resolution_unit)

        def change(scale):
            scale["ppi"] = ppi
            if not scale["resample"]:
                scale["width_mm"] = scale["height_mm"] = None
        self._scale_commit(change)

    def _link(self):
        geo = self.editor.geometry("final")

        def change(scale):
            scale["linked"] = not scale["linked"]
            if scale["linked"]:
                if scale["width_mm"]:
                    scale["height_mm"] = None
            else:
                scale["width_mm"] = units.px_to_mm(geo.out_w, geo.ppi)
                scale["height_mm"] = units.px_to_mm(geo.out_h, geo.ppi)
        self._scale_commit(change)

    def _resample(self, on):
        geo = self.editor.geometry("final")

        def change(scale):
            scale["resample"] = on
            if not on:                              # the pixels go back to the photo's; the size on paper stays
                if scale["width_mm"] or scale["height_mm"]:
                    scale["width_mm"] = units.px_to_mm(geo.out_w, geo.ppi)
                    scale["height_mm"] = None
                scale["linked"] = True
            else:
                scale["ppi"] = geo.ppi
        self._scale_commit(change)

    def _artwork_size(self):
        real = self.editor.work["perspective"]["real_size"]
        if real:
            self._scale_commit(lambda s: s.update(width_mm=real[0], height_mm=real[1] if s["resample"] else None,
                                                  linked=True))

    def _reset_scale(self):
        self._scale_commit(lambda s: s.update(width_mm=None, height_mm=None, ppi=None, resample=True, linked=True))

    # ---------------------------------------------------------- frame

    def _build_frame(self):
        s = self.frame_section = Section("Frame")
        self.frame_on = check("On")
        self.frame_colour = button("Colour")
        s.body.addLayout(row(self.frame_on, None, self.frame_colour))
        self.frame_width = _box(1, 0, 1e5)
        self.frame_width_label = dim_label("Width")
        s.body.addLayout(row(self.frame_width_label, None, self.frame_width))
        self.frame_on.clicked.connect(
            lambda on: self.editor.apply("frame", None, lambda e: e["frame"].update(on=on)))
        self.frame_width.valueChanged.connect(self._frame_width)
        self.frame_colour.clicked.connect(self._frame_colour)
        return s

    def _frame_width(self, value):
        mm = units.to_mm(value, self.editor.settings.length_unit, self.editor.geometry("final").ppi)
        self.editor.apply("frame", None, lambda e: e["frame"].update(width_mm=float(mm), on=True))

    def _frame_colour(self):
        current = QColor(self.editor.work["frame"]["color"])
        color = QColorDialog.getColor(current, self, "Frame colour")
        if color.isValid():
            self.editor.apply("frame", None, lambda e: e["frame"].update(color=color.name(), on=True))

    # ---------------------------------------------------------- colour card

    def _build_card(self):
        s = self.card_section = Section("Colour card")
        self._profiles = []                 # what the list shows below "None"
        self.card_profile = Combo()
        self.card_profile.setToolTip("The card profile used for this photo")
        self.card_profile.activated.connect(
            lambda i: self.editor.use_card(None if i == 0 else self._profiles[i - 1]))
        s.body.addWidget(self.card_profile)
        self.card_info = dim_label("")
        self.card_info.setWordWrap(True)
        s.body.addWidget(self.card_info)
        self.card_rename = button("Rename…")
        self.card_delete = button("Delete", "Delete this saved profile; photos that use it keep their copy")
        self.card_rename.clicked.connect(lambda: self.editor.rename_card())
        self.card_delete.clicked.connect(lambda: self.editor.delete_card())
        s.body.addLayout(row(self.card_rename, self.card_delete))
        self.card_type = Combo()
        for name, ref in card.CARDS.items():
            self.card_type.addItem(ref["name"], name)
        self.card_type.activated.connect(lambda i: self.editor.set_card_type(self.card_type.itemData(i)))
        s.body.addWidget(self.card_type)
        self.card_calibrate = button("Calibrate…", "Make a profile from the card in this photo")
        self.card_calibrate.clicked.connect(lambda: self.editor.start_mode("card"))
        s.body.addWidget(self.card_calibrate)
        self.card_box, v = _plain()
        help_text = dim_label("Click the centres of the four corner patches, going round the card. Points can be "
                              "dragged. One line on a patch: a visible difference, two lines: a large one. "
                              "A filled patch is too bright.")
        help_text.setWordWrap(True)
        v.addWidget(help_text)
        self.card_report = QLabel("")
        self.card_report.setWordWrap(True)
        v.addWidget(self.card_report)
        self.card_apply = button("Apply", "Save the profile and use it (Enter)")
        self.card_cancel = button("Cancel")
        self.card_apply.clicked.connect(lambda: self.editor.apply_card())
        self.card_cancel.clicked.connect(lambda: self.editor.finish_mode(False))
        v.addLayout(row(self.card_apply, self.card_cancel))
        s.body.addWidget(self.card_box)
        return s

    def _update_card(self, current, mode):
        ed = self.editor
        calibrating = mode == "card"
        saved = ed.saved_cards()
        profiles = list(saved)
        if current and current not in saved:            # renamed, deleted or changed since: the photo keeps its copy
            profiles.insert(0, current)
        names = ["None"] + [p["name"] if p in saved else f"{p['name']} (in this photo)" for p in profiles]
        self._profiles = profiles
        if [self.card_profile.itemText(i) for i in range(self.card_profile.count())] != names:
            self.card_profile.clear()
            self.card_profile.addItems(names)
        self.card_profile.setCurrentIndex(profiles.index(current) + 1 if current else 0)
        self.card_profile.setVisible(not calibrating)
        info = ""
        if current:
            de = current["de"]
            info = (f"{card.CARDS.get(current['card'], {}).get('name', current['card'])}\n"
                    f"Card fit ΔE: average {de.get('average', 0):.2f}, largest {de.get('largest', 0):.2f}")
        self.card_info.setText(info)
        self.card_info.setVisible(bool(info) and not calibrating)
        for b in (self.card_rename, self.card_delete):
            b.setVisible(current in saved and not calibrating)
        self.card_calibrate.setVisible(not calibrating)
        self.card_box.setVisible(calibrating)
        if calibrating:
            self._card_report(ed.mode)

    def _card_report(self, mode):
        r = mode.result
        if mode.error:
            text = mode.error
        elif r is None:
            text = f"{len(mode.points)} of 4 points" if len(mode.points) < 4 else "Measuring…"
        else:
            de, before = r["de"], r["before"]
            if any(r["clipped"]):
                verdict = "Too bright: take the card shot again with less exposure."
            elif de.mean() <= card.GOOD:
                verdict = "Good."
            else:
                verdict = "Check glare, even light and the four points."
            text = (f"{verdict}\nBefore: average ΔE {before.mean():.2f}, largest {before.max():.2f}\n"
                    f"After: average ΔE {de.mean():.2f}, largest {de.max():.2f}\n"
                    f"Exposure {r['exposure']:+.2f} EV")
        self.card_report.setText(text)
        self.card_apply.setEnabled(mode.can_apply())

    # ---------------------------------------------------------- white balance

    def _build_wb(self):
        s = self.wb_section = Section("White balance")
        self.as_shot = button("As shot")
        self.picker = button("Picker", "Click something neutral, or drag a rectangle over it")
        self.as_shot.clicked.connect(
            lambda: self.editor.apply("wb", "White balance as shot",
                                      lambda e: e["wb"].update(mode="asshot", temp=None, tint=None)))
        self.picker.clicked.connect(lambda: self.editor.toggle_picker())
        s.body.addLayout(row(self.as_shot, self.picker))
        self.temperature = ValueSlider("Temperature", 2000, 20000, 5500, logarithmic=True, step=50, suffix=" K")
        self.tint = ValueSlider("Tint", -150, 150, 0)
        s.body.addWidget(self.temperature)
        s.body.addWidget(self.tint)
        self.temperature.changed.connect(lambda v: self._wb("temp", v))
        self.tint.changed.connect(lambda v: self._wb("tint", v))
        for slider in (self.temperature, self.tint):
            slider.committed.connect(lambda v: self.editor.commit("wb", None))
        return s

    def _wb(self, key, value):
        temp, tint = self.editor.as_shot()

        def change(e):
            wb = e["wb"]
            if wb["mode"] != "custom":
                wb.update(mode="custom", temp=float(round(temp)), tint=float(round(tint)))
            wb[key] = float(value)
        self.editor.preview(change)

    # ---------------------------------------------------------- tone

    def _tone(self, key, value):
        value = round(float(value), 2) if key == "exposure" or key in params.CHANNELS else int(value)
        self.editor.preview(lambda e: e.update({key: value}))

    def _tone_done(self, key, label):
        self.editor.commit(key, None)

    # ---------------------------------------------------------- light sensor

    def _build_sensor(self):
        s = self.sensor_section = Section("Light sensor")
        self.sensor_button = button("Show boxes", "Five boxes on the photo that compare the light on a white surface, "
                                                    "read from the RAW.\nDouble-click box 5 to switch it off or on.")
        self.sensor_button.clicked.connect(lambda: self.editor.set_sensor_on(not self.editor.sensor_on))
        s.body.addWidget(self.sensor_button)
        self.sensor_size = sensor_view.SizeSlider()
        self.sensor_size.setVisible(False)
        self.sensor_size.changed.connect(lambda size: self.editor.set_sensor_size(size))
        self.sensor_size.committed.connect(lambda size: self.editor.sensor.save())
        s.body.addWidget(self.sensor_size)
        self.sensor_readout = sensor_view.Readout()
        self.sensor_readout.setVisible(False)
        s.body.addWidget(self.sensor_readout)
        return s

    # ---------------------------------------------------------- showing the edits

    def update_from(self):
        ed = self.editor
        if ed.picture is None:
            return
        e, mode = ed.work, ed.mode.name if ed.mode else None
        unit, res = ed.settings.length_unit, ed.settings.resolution_unit
        geo = ed.geometry("final")

        # while a tool is open, the others wait
        for section, own in ((self.lens_section, None), (self.rotate_section, None),
                             (self.perspective_section, "perspective"), (self.crop_section, "crop"),
                             (self.scale_section, None), (self.frame_section, None), (self.card_section, "card"),
                             (self.wb_section, "wb"), (self.tone, None), (self.levels.section, "levels"),
                             (self.coloreq.section, "coloreq")):
            section.hold(own is not None and mode == own)
            section.setEnabled(mode is None or mode == own or getattr(ed.mode, "passive", False)
                               or (mode == "wb" and own is None))
        self.sensor_section.setEnabled(mode is None and not ed.picture.developed)
        # it drags two of the tone values
        ed.histogram.graph.setEnabled(mode in (None, "wb", "levels", "coloreq"))
        self.perspective_button.setVisible(mode != "perspective")
        self.perspective_box.setVisible(mode == "perspective")
        self.crop_button.setVisible(mode != "crop")
        self.crop_box.setVisible(mode == "crop")

        lens = e["lens"]
        info = ed.picture.lens_info(lens)
        has_profile = info.lens is not None
        self.lens_on.setChecked(lens["on"])
        self.lens_name.setText(info.description)
        self.lens_change.setEnabled(info.camera is not None)
        self.lens_box.setVisible(has_profile)
        self.manual.setVisible(not has_profile)
        self.lens_box.setEnabled(lens["on"])
        self.manual.setEnabled(lens["on"])
        self.distortion.setChecked(lens["distortion"])
        self.vignetting.setChecked(lens["vignetting"])
        self.tca.setChecked(lens["tca"])
        self.distortion_amount.put(lens["distortion_amount"])
        self.vignetting_amount.put(lens["vignetting_amount"])
        self.manual.put(lens["manual"])

        pers = e["perspective"]
        self.crop_to_guides.setChecked(pers["crop_to_guides"])
        self.real_w_label.setText(f"Width ({unit})")
        self.real_h_label.setText(f"Height ({unit})")
        if pers["real_size"]:
            for box, mm in zip((self.real_w, self.real_h), pers["real_size"]):
                box.setDecimals(units.DECIMALS[unit])
                box.put(units.from_mm(mm, unit, ed.ruler_ppi()))
        self.perspective_warning.setVisible(not ed.geometry("nocrop").perspective_ok)

        scale = e["scale"]
        self.scale_info.setText(units.fmt_size(geo.out_w, geo.out_h, geo.ppi, unit, res))
        for box, label, text, px in ((self.width_box, self.width_label, "Width", geo.out_w),
                                     (self.height_box, self.height_label, "Height", geo.out_h)):
            label.setText(f"{text} ({unit})")
            box.setDecimals(units.DECIMALS[unit])
            box.put(units.from_mm(units.px_to_mm(px, geo.ppi), unit, geo.ppi))
            box.setEnabled(scale["resample"] or unit != "px")
        self.resolution_label.setText(f"Resolution ({res})")
        self.resolution.put(units.ppi_to(geo.ppi, res))
        linked = scale["linked"] or not scale["resample"]
        self.link.setIcon(chain_icon(linked))
        self.link.setChecked(linked)
        self.link.setEnabled(scale["resample"])
        self.resample.setChecked(scale["resample"])
        self.artwork_size.setEnabled(bool(pers["real_size"]))

        frame = e["frame"]
        self.frame_on.setChecked(frame["on"])
        self.frame_width_label.setText(f"Width ({unit})")
        self.frame_width.setDecimals(units.DECIMALS[unit])
        self.frame_width.put(units.from_mm(frame["width_mm"], unit, geo.ppi))
        swatch = QPixmap(16, 16)
        swatch.fill(QColor(frame["color"]))
        self.frame_colour.setIcon(QIcon(swatch))

        self.card_section.setEnabled(self.card_section.isEnabled() and not ed.picture.developed)
        self._update_card(e["card"], mode)
        self.as_shot.setText("Card" if e["card"] else "As shot")

        wb = e["wb"]
        temp, tint = (wb["temp"], wb["tint"]) if wb["mode"] == "custom" else ed.as_shot()
        self.temperature.default, self.tint.default = (round(v) for v in ed.as_shot())
        self.temperature.put(round(temp))
        self.tint.put(round(tint))
        set_on(self.as_shot, wb["mode"] == "asshot")
        set_on(self.picker, mode == "wb")
        self.exposure.put(e["exposure"])
        self.black.put(e["black"])
        self.contrast.put(e["contrast"])
        self.clarity.put(e["clarity"])
        self.structure.put(e["structure"])
        for key, slider in self.channels.items():
            slider.put(e[key])
        self.levels.update_from()
        self.coloreq.update_from()
