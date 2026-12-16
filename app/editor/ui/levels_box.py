# 1.0
"""The RGB levels box of the right sidebar. It reads the editor's working edits and calls back into the editor."""

from app.editor import levels
from app.editor.ui.panels import set_on
from app.editor.ui.tone_graphs import LevelsGraph
from app.editor.ui.widgets import Combo, Section, button, check, dim_label, row

PICKERS = (("Black", "pick black point from image"), ("Grey", "pick medium grey point from image"),
           ("White", "pick white point from image"))


class LevelsBox:
    def __init__(self, editor):
        self.editor = editor
        self.channel = 0                    # the tab, with independent channels
        s = self.section = Section("RGB levels")

        self.on = check("On")
        self.reset_button = button("Reset", "All points back")
        s.body.addLayout(row(self.on, None, self.reset_button))
        self.mode = Combo()
        for key, text in levels.MODES:
            self.mode.addItem(text, key)
        self.mode.setToolTip("Choose between linked and independent channels")
        s.body.addWidget(self.mode)
        self.tabs = [button(name[0], name) for name in levels.CHANNEL_NAMES]
        s.body.addLayout(row(*self.tabs))
        self.graph = LevelsGraph()
        self.graph.setToolTip("Drag the handles to set the black, grey and white points. Wheel: fine steps (Ctrl finer, "
                              "Shift coarser). Double-click: reset. Drag the lower edge to resize.")
        s.body.addWidget(self.graph)
        self.values = dim_label("")
        s.body.addWidget(self.values)
        self.pickers = [button(name, tip) for name, tip in PICKERS]
        s.body.addWidget(dim_label("Pick from the picture"))
        s.body.addLayout(row(*self.pickers))
        self.auto = button("Auto", "Apply auto levels")
        self.region = button("Auto region", "Apply auto levels based on a region: drag over it on the picture; "
                                            "right-click cancels")
        s.body.addLayout(row(self.auto, self.region))
        self.preserve_label = dim_label("Preserve colours")
        self.preserve = Combo()
        for key, text in levels.PRESERVE:
            self.preserve.addItem(text, key)
        self.preserve.setToolTip("How the colours are kept while the levels change the tones")
        s.body.addLayout(row(self.preserve_label, None, self.preserve))

        self.on.clicked.connect(lambda on: self._apply("RGB levels " + ("on" if on else "off"),
                                                       lambda lv: lv.update(on=on)))
        self.reset_button.clicked.connect(
            lambda: self._apply("RGB levels reset", lambda lv: lv.update(levels.defaults())))
        self.mode.activated.connect(self._mode_chosen)
        self.preserve.activated.connect(
            lambda i: self._apply(None, lambda lv: lv.update(preserve=self.preserve.itemData(i))))
        for i, b in enumerate(self.tabs):
            b.clicked.connect(lambda checked=False, c=i: self._tab(c))
        self.graph.moved.connect(self._moved)
        self.graph.finished.connect(lambda: self.editor.commit("levels", None))
        self.graph.reset.connect(self._reset_channel)
        for which, b in enumerate(self.pickers):
            b.clicked.connect(lambda checked=False, w=which: self.editor.toggle_levels_picker(w))
        self.auto.clicked.connect(lambda: self.editor.levels_auto())
        self.region.clicked.connect(lambda: self.editor.toggle_levels_picker("region"))

    # ---- changes

    def used_channel(self):
        return 0 if self.editor.work["levels"]["mode"] == "linked" else self.channel

    def _apply(self, label, change):
        self.editor.apply("levels", label, lambda e: change(e["levels"]))

    def _mode_chosen(self, i):
        self.channel = 0
        self._apply(None, lambda lv: lv.update(mode=self.mode.itemData(i)))

    def _tab(self, channel):
        self.channel = channel
        self.update_from()

    def _moved(self, which, value):
        c = self.used_channel()

        def change(e):
            lv = e["levels"]
            lv["points"][c] = levels.move(lv["points"][c], which, value)
            lv["on"] = True
        self.editor.preview(change)

    def _reset_channel(self):
        c = self.used_channel()

        def change(lv):
            lv["points"][c] = list(levels.NEUTRAL)
        self._apply(None, change)

    # ---- showing

    def update_from(self):
        lv = self.editor.work["levels"]
        linked = lv["mode"] == "linked"
        self.on.setChecked(lv["on"])
        self.mode.setCurrentIndex(self.mode.findData(lv["mode"]))
        self.preserve.setCurrentIndex(self.preserve.findData(lv["preserve"]))
        self.preserve.setVisible(linked)
        self.preserve_label.setVisible(linked)
        for i, b in enumerate(self.tabs):
            b.setVisible(not linked)
            set_on(b, i == self.channel)
        points = lv["points"][self.used_channel()]
        self.graph.show_state(points, None if linked else self.channel)
        self.values.setText("Black {:.3f}    Grey {:.3f}    White {:.3f}".format(*points))
        mode = self.editor.mode
        active = mode.which if mode is not None and mode.name == "levels" else None
        for which, b in enumerate(self.pickers):
            set_on(b, active == which)
        set_on(self.region, active == "region")
