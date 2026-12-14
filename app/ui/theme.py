# 1.8
"""Shoot look (Phase 2, 3, 4): neutral dark grey around the image, light grey text, nothing coloured near the image,
so colours in the picture can be judged. The only colour is the warning colour, used for warnings.
Rev 1.2 (Phase 4): drop-downs, the Kelvin line edit, the large SHOOT button, the AF / MF indicator (MF drawn with a
light frame, no colour) and RESET, set apart by a lighter outline.
Rev 1.3 (Phase 6): the Fit / 1:1 / AFp buttons show "on" the same way (a light frame, property on="true"); the colours of
the AF marker, the focus box and its handles, and of the focus meter bar are here too, all neutral light grey with a dark
edge (no colour on the image).
Rev 1.4 (Phase 7): the histogram of the right sidebar: grey for brightness and muted red, green and blue for the channels (the
only colours besides the warning colour, and only inside the histogram graph, not on the image), and the small buttons of
the right sidebar.
Rev 1.6 (Phase 8): check boxes and line edits of the settings dialog.
Rev 1.8: menus and the number fields of the dialog (both new with the editor), grey like everything else.
Rev 1.5: bigger text (13 px to 16 px as the base, the other sizes in proportion) for a large screen."""

BACKGROUND = "#262626"      # window and the area around the live image
PANEL = "#2e2e2e"           # sidebars, meter bar, control box
PANEL_BORDER = "#3c3c3c"
IMAGE_BACKGROUND = "#1e1e1e"
TEXT = "#c8c8c8"
TEXT_DIM = "#8c8c8c"
WARNING = "#e0a030"         # warnings only (low battery, image quality not RAW, lens switch on MF)
BUTTON = "#3a3a3a"
BUTTON_HOVER = "#464646"
BUTTON_DISABLED_TEXT = "#6a6a6a"
OVERLAY_LIGHT = "#e6e6e6"       # AF marker, focus box and handles: light grey with a dark edge
OVERLAY_DARK = "#141414"
SENSOR_OK = "#64c878"         # the light sensor when the light is even
METER_TRACK = "#3a3a3a"         # the focus meter bar
METER_FILL = "#b4b4b4"
METER_PEAK = "#f0f0f0"
HIST_LUMA = "#b4b4b4"         # histogram of the right sidebar (Phase 7)
HIST_R = "#b43c3c"
HIST_G = "#3cb43c"
HIST_B = "#4a6ee0"

STYLESHEET = f"""
QWidget {{
    background-color: {BACKGROUND};
    color: {TEXT};
    font-size: 16px;
}}
QMainWindow, QStatusBar {{
    background-color: {BACKGROUND};
}}
QStatusBar {{
    border-top: 1px solid {PANEL_BORDER};
}}
QStatusBar::item {{
    border: none;
}}
QStatusBar QLabel {{
    padding: 2px 8px;
}}
QFrame#panel {{
    background-color: {PANEL};
    border: 1px solid {PANEL_BORDER};
    border-radius: 3px;
}}
QFrame#panel QLabel, QFrame#panel QWidget#row {{
    background-color: transparent;
}}
QLabel#panelTitle {{
    color: {TEXT_DIM};
    font-size: 14px;
    padding: 6px 8px;
}}
QFrame#sectionBox {{
    border: 1px solid {PANEL_BORDER};
    border-radius: 4px;
}}
QFrame#panel QPushButton#sectionHead {{
    border: none;
    text-align: left;
    padding: 4px 8px;
}}
QFrame#panel QPushButton#sectionHead:disabled {{
    color: {BUTTON_DISABLED_TEXT};
}}
QLabel#sectionTitle {{
    color: {TEXT_DIM};
    font-size: 14px;
    padding: 8px 8px 2px 8px;
    border-bottom: 1px solid {PANEL_BORDER};
}}
QLabel#rowName {{
    color: {TEXT_DIM};
}}
QLabel#rowValue {{
    color: {TEXT};
}}
QLabel#notFoundTitle {{
    font-size: 26px;
    background-color: transparent;
}}
QLabel#notFoundDetail {{
    color: {TEXT_DIM};
    background-color: transparent;
}}
QPushButton {{
    background-color: {BUTTON};
    color: {TEXT};
    border: 1px solid {PANEL_BORDER};
    border-radius: 3px;
    padding: 6px 22px;
}}
QPushButton:hover {{
    background-color: {BUTTON_HOVER};
}}
QPushButton:disabled {{
    color: {BUTTON_DISABLED_TEXT};
}}
QFrame#panel QPushButton {{
    padding: 4px 10px;
    min-height: 24px;
}}
QFrame#panel QPushButton#shoot {{
    font-size: 21px;
    font-weight: bold;
    padding: 8px 26px;
    min-height: 32px;
}}
QFrame#panel QPushButton#focusStep {{
    padding: 4px 0px;
    min-width: 30px;
}}
QFrame#panel QPushButton#afmf {{
    min-width: 36px;
    font-weight: bold;
}}
QFrame#panel QPushButton#afmf[mode="MF"] {{
    border: 2px solid {TEXT};
    background-color: {BUTTON_HOVER};
}}
QFrame#panel QPushButton#viewBtn {{
    min-width: 34px;
}}
QFrame#panel QPushButton[on="true"] {{
    border: 2px solid {TEXT};
    background-color: {BUTTON_HOVER};
}}
QFrame#panel QPushButton#reset {{
    border: 1px solid {TEXT_DIM};
    padding: 4px 14px;
}}
QFrame#panel QPushButton#gear {{
    padding: 0px;
    min-height: 52px;
    min-width: 52px;
    border: none;
    background-color: transparent;
}}
QFrame#panel QPushButton#gear:hover {{
    background-color: {BUTTON_HOVER};
}}
QFrame#panel QPushButton#histBtn {{
    padding: 2px 4px;
    min-height: 22px;
    font-size: 14px;
}}
QFrame#panel QPushButton#histBtn[big="true"] {{
    min-height: 34px;
}}
QLabel#selLabel {{
    color: {TEXT_DIM};
    font-size: 13px;
    background-color: transparent;
}}
QComboBox {{
    background-color: {BUTTON};
    color: {TEXT};
    border: 1px solid {PANEL_BORDER};
    border-radius: 3px;
    padding: 3px 6px;
    min-height: 22px;
}}
QComboBox:hover {{
    background-color: {BUTTON_HOVER};
}}
QComboBox:disabled {{
    color: {BUTTON_DISABLED_TEXT};
}}
QComboBox QAbstractItemView {{
    background-color: {PANEL};
    color: {TEXT};
    selection-background-color: {BUTTON_HOVER};
    selection-color: {TEXT};
    border: 1px solid {PANEL_BORDER};
    outline: none;
}}
QLineEdit {{
    background-color: {BUTTON};
    color: {TEXT};
    border: none;
    selection-background-color: {BUTTON_HOVER};
}}
QDialog QLineEdit {{
    border: 1px solid {PANEL_BORDER};
    padding: 4px 6px;
}}
QLineEdit:disabled {{
    color: {BUTTON_DISABLED_TEXT};
}}
QCheckBox {{
    spacing: 8px;
}}
QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border: 1px solid {TEXT_DIM};
    background-color: {BUTTON};
}}
QCheckBox::indicator:checked {{
    background-color: {TEXT};
    border: 3px solid {BUTTON};
}}
QCheckBox:disabled {{
    color: {BUTTON_DISABLED_TEXT};
}}
QDialog QLabel {{
    background-color: transparent;
}}
QDialog QSpinBox, QDialog QDoubleSpinBox {{
    background-color: {BUTTON};
    border: 1px solid {PANEL_BORDER};
    padding: 3px 6px;
}}
QMenuBar::item {{
    background: transparent;
    padding: 4px 12px;
}}
QMenuBar::item:selected {{
    background: {BUTTON_HOVER};
}}
QMenu {{
    background-color: {PANEL};
    border: 1px solid {PANEL_BORDER};
    padding: 4px 0px;
}}
QMenu::item {{
    padding: 5px 40px 5px 28px;
    background: transparent;
}}
QMenu::item:selected {{
    background: {BUTTON_HOVER};
}}
QMenu::item:disabled {{
    color: {BUTTON_DISABLED_TEXT};
}}
QMenu::separator {{
    height: 1px;
    background: {PANEL_BORDER};
    margin: 4px 8px;
}}
"""


def apply_theme(app):
    """Fusion style plus the stylesheet above."""
    app.setStyle("Fusion")
    app.setStyleSheet(STYLESHEET)
