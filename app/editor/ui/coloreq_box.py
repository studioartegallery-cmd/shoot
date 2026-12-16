# 1.1
"""The colour equalizer box of the right sidebar. It reads the editor's working edits and calls back into the editor."""

from app.editor import coloreq
from app.editor.ui.panels import set_on
from app.editor.ui.tone_graphs import EqGraph
from app.editor.ui.widgets import Combo, Section, ValueSlider, button, check, dim_label, row


class ColourEqBox:
    def __init__(self, editor):
        self.editor = editor
        self.tab = "hue"
        self.sliders_on = False
        s = self.section = Section("Colour equalizer")

        self.on = check("On")
        self.reset_button = button("Reset", "All settings back")
        s.body.addLayout(row(self.on, None, self.reset_button))
        self.presets = Combo()
        self.presets.addItem("Presets…")
        self.presets.addItems(list(coloreq.PRESETS))
        s.body.addWidget(self.presets)
        self.tabs = {tab: button(tab.capitalize()) for tab in coloreq.TABS}
        s.body.addLayout(row(*self.tabs.values()))
        self.graph = EqGraph()
        self.graph.setToolTip("Drag a colour up or down. Wheel: small steps (Ctrl finer, Shift coarser, Alt changes "
                              "tab). Double-click: reset this curve. Middle click or Ctrl+click: sliders. "
                              "Drag the lower edge to resize.")
        s.body.addWidget(self.graph)
        self.adjust = button("Adjust on picture", "Point at a colour on the picture and turn the wheel. "
                                                  "Hold A to zoom with the wheel instead. Esc ends.")
        self.slider_button = button("Sliders", "Show one slider for each colour")
        s.body.addLayout(row(self.adjust, self.slider_button))

        self.node_sliders = {}
        for tab in coloreq.TABS:
            lo, hi, neutral, decimals, unit, step = coloreq.RANGES[tab]
            group = self.node_sliders[tab] = []
            for i, name in enumerate(coloreq.NODES):
                slider = ValueSlider(name, lo, hi, neutral, decimals=decimals, step=step, suffix=unit)
                slider.changed.connect(lambda v, t=tab, n=i: self._node(t, n, v))
                slider.committed.connect(lambda v: self.editor.commit("coloreq", None))
                s.body.addWidget(slider)
                group.append(slider)

        self.option_sliders = {}
        self.shift = self._option(s.body, "shift")
        self.pick_shift = button("Pick node placement", "Click a colour on the picture: the nearest node moves onto it")
        s.body.addWidget(self.pick_shift)

        o = self.options = Section("Options")
        s.body.addWidget(o)
        self._option(o.body, "white")
        self.pick_white = button("Pick white level", "Click the brightest part of the picture, or drag over it")
        o.body.addWidget(self.pick_white)
        self._option(o.body, "smoothing")
        o.body.addWidget(dim_label("Guided filter"))
        self.filter = check("Use guided filter")
        o.body.addWidget(self.filter)
        self._option(o.body, "radius")
        self._option(o.body, "threshold")
        self.show_weight = button("Show weighting", "Which pixels saturation and brightness can change: "
                                                    "blue hardly, red fully")
        o.body.addWidget(self.show_weight)
        self._option(o.body, "contrast")
        self._option(o.body, "effect")
        self.show_change = button("Show changes", "What the selected tab changes: red raised, blue lowered")
        o.body.addWidget(self.show_change)

        self.on.clicked.connect(lambda on: self._apply("Colour equalizer " + ("on" if on else "off"),
                                                       lambda eq: eq.update(on=on)))
        self.reset_button.clicked.connect(
            lambda: self._apply("Colour equalizer reset", lambda eq: eq.update(coloreq.defaults())))
        self.presets.activated.connect(self._preset)
        for tab, b in self.tabs.items():
            b.clicked.connect(lambda checked=False, t=tab: self.set_tab(t))
        self.graph.moved.connect(lambda n, v: self._node(self.tab, n, v))
        self.graph.finished.connect(lambda: self.editor.commit("coloreq", None))
        self.graph.reset.connect(self._reset_tab)
        self.graph.toggle_sliders.connect(self.toggle_sliders)
        self.graph.change_tab.connect(self.step_tab)
        self.slider_button.clicked.connect(self.toggle_sliders)
        self.adjust.clicked.connect(lambda: self.editor.toggle_eq_mode("adjust"))
        self.pick_shift.clicked.connect(lambda: self.editor.toggle_eq_mode("shift"))
        self.pick_white.clicked.connect(lambda: self.editor.toggle_eq_mode("white"))
        self.filter.clicked.connect(
            lambda on: self._apply("Guided filter " + ("on" if on else "off"), lambda eq: eq.update(filter=on)))
        self.show_weight.clicked.connect(lambda: self.editor.toggle_eq_view("weight"))
        self.show_change.clicked.connect(lambda: self.editor.toggle_eq_view("change"))
        self._show_tab()

    def _option(self, layout, name):
        label, lo, hi, default, decimals, unit, step = coloreq.OPTIONS[name]
        slider = self.option_sliders[name] = ValueSlider(label, lo, hi, default, decimals=decimals, step=step,
                                                         suffix=unit, signed=lo < 0)
        slider.changed.connect(lambda v, k=name, d=decimals: self._set_option(k, round(float(v), d)))
        slider.committed.connect(lambda v: self.editor.commit("coloreq", None))
        layout.addWidget(slider)
        return slider

    # ---- changes

    def _apply(self, label, change):
        self.editor.apply("coloreq", label, lambda e: change(e["coloreq"]))

    def _node(self, tab, node, value):
        lo, hi = coloreq.RANGES[tab][:2]
        value = round(float(min(hi, max(lo, value))), 2) + 0.0

        def change(e):
            e["coloreq"][tab][node] = value
            e["coloreq"]["on"] = True
        self.editor.preview(change)

    def _set_option(self, name, value):
        self.editor.preview(lambda e: e["coloreq"].update({name: value}))

    def _reset_tab(self):
        tab = self.tab
        self._apply(None, lambda eq: eq.update({tab: [coloreq.RANGES[tab][2]] * 8}))

    def _preset(self, i):
        if i == 0:
            return
        name = self.presets.itemText(i)
        self.presets.setCurrentIndex(0)
        self.editor.apply("coloreq-preset", f"Preset: {name}", lambda e: e.update(coloreq=coloreq.preset(name)),
                          merge=False)

    def set_tab(self, tab):
        self.tab = tab
        self._show_tab()
        if self.editor.work is not None:
            self.editor.eq_tab_changed()

    def step_tab(self, by):
        self.set_tab(coloreq.TABS[(coloreq.TABS.index(self.tab) + by) % len(coloreq.TABS)])

    def toggle_sliders(self):
        self.sliders_on = not self.sliders_on
        self._show_tab()

    # ---- showing

    def _show_tab(self):
        for tab, b in self.tabs.items():
            set_on(b, tab == self.tab)
        for tab, group in self.node_sliders.items():
            for slider in group:
                slider.setVisible(self.sliders_on and tab == self.tab)
        set_on(self.slider_button, self.sliders_on)

    def update_from(self):
        eq = self.editor.work["coloreq"]
        self.on.setChecked(eq["on"])
        self.filter.setChecked(eq["filter"])
        for tab, group in self.node_sliders.items():
            for slider, value in zip(group, eq[tab]):
                slider.put(value)
        for name, slider in self.option_sliders.items():
            slider.put(eq[name])
        for name in ("radius", "effect"):
            self.option_sliders[name].setEnabled(eq["filter"])
        self.graph.show_state(eq, self.tab)
        mode = self.editor.mode
        what = mode.what if mode is not None and mode.name == "coloreq" else None
        set_on(self.adjust, what == "adjust")
        set_on(self.pick_shift, what == "shift")
        set_on(self.pick_white, what == "white")
        if what not in ("adjust", "shift"):
            self.graph.marker = None
        set_on(self.show_weight, self.editor.eq_view == "weight")
        set_on(self.show_change, self.editor.eq_view == "change")
