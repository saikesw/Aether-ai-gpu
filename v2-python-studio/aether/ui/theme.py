"""AETHER visual language: deep-space glass, ion-cyan energy, typographic precision."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QColor, QFont, QFontDatabase
from PySide6.QtWidgets import QApplication

from ..config import ROOT

# Core palette --------------------------------------------------------------
BG = "#050810"
TEXT = "#EAF4FF"
TEXT_SOFT = "#C1D3E6"
SUB = "#8CA4BF"
MUTED = "#5C7591"
CYAN = "#36E7FF"
CYAN_SOFT = "#8CF3FF"
BLUE = "#4C8DFF"
VIOLET = "#9B7BFF"
MAGENTA = "#F06CFF"
GREEN = "#4AF2B3"
AMBER = "#FFC56E"
ROSE = "#FF6B8A"
BORDER = "#20364D"

FONT_DIR = ROOT / "assets" / "fonts"
_LOADED_FAMILIES: list[str] = []


def load_fonts() -> list[str]:
    if _LOADED_FAMILIES:
        return list(_LOADED_FAMILIES)
    for name in ("SpaceGrotesk.ttf", "Manrope.ttf", "JetBrainsMono.ttf"):
        path = FONT_DIR / name
        if path.is_file():
            ident = QFontDatabase.addApplicationFont(str(path))
            if ident >= 0:
                _LOADED_FAMILIES.extend(QFontDatabase.applicationFontFamilies(ident))
    return list(_LOADED_FAMILIES)


def make_font(size: int, weight: int = 400, family: str = "Manrope", spacing: float = 0.0) -> QFont:
    fallbacks = ["Microsoft YaHei UI", "Segoe UI"]
    if family == "mono":
        families = ["JetBrains Mono", "Space Grotesk", "Consolas"] + fallbacks
    elif family == "display":
        families = ["Space Grotesk", "Manrope"] + fallbacks
    elif family == "Manrope":
        families = ["Manrope", "Microsoft YaHei UI", "Segoe UI"]
    elif family == "Space Grotesk":
        families = ["Space Grotesk", "Manrope", "Microsoft YaHei UI"]
    elif family == "JetBrains Mono":
        families = ["JetBrains Mono", "Space Grotesk", "Consolas"]
    else:
        families = [family] + fallbacks
    font = QFont(families[0])
    font.setFamilies(families)
    font.setPixelSize(int(size))
    font.setWeight(QFont.Weight(int(weight)))
    font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    if spacing:
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, float(spacing))
    return font


def qcolor(hex_value: str, alpha: int = 255) -> QColor:
    c = QColor(hex_value)
    c.setAlpha(alpha)
    return c


STYLESHEET = r"""
* { outline: none; }
QWidget {
    color: #E6F1FF;
    font-family: "Manrope", "Microsoft YaHei UI", "Segoe UI";
    font-size: 13px;
}
QToolTip {
    color: #E9F8FF;
    background-color: #0B182B;
    border: 1px solid #2B5978;
    border-radius: 8px;
    padding: 6px 9px;
    font-size: 12px;
}
QLabel { background: transparent; }

QPushButton {
    border: none;
    outline: none;
    font-family: "Manrope", "Microsoft YaHei UI";
    font-size: 13px;
    font-weight: 700;
}
QPushButton[variant="primary"] {
    color: #031420;
    border-radius: 13px;
    border: 1px solid rgba(211, 250, 255, 190);
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #66F2FF, stop:0.40 #36E4FF, stop:1 #4C91FF);
    padding: 0 14px;
    font-size: 14px;
    font-weight: 800;
}
QPushButton[variant="primary"]:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #91F8FF, stop:0.42 #58EDFF, stop:1 #6BA6FF);
    border: 1px solid rgba(240, 254, 255, 240);
}
QPushButton[variant="primary"]:pressed {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #20B7D4, stop:1 #3471E0);
}
QPushButton[variant="primary"]:disabled {
    color: #607A93;
    background: rgba(26, 46, 67, 170);
    border: 1px solid rgba(103, 147, 180, 62);
}
QPushButton[variant="secondary"] {
    color: #DDF6FF;
    background: rgba(23, 57, 83, 185);
    border: 1px solid rgba(70, 181, 224, 125);
    border-radius: 11px;
    padding: 0 13px;
}
QPushButton[variant="secondary"]:hover {
    background: rgba(34, 91, 126, 205);
    border: 1px solid rgba(92, 229, 255, 200);
    color: #FFFFFF;
}
QPushButton[variant="secondary"]:pressed { background: rgba(22, 73, 103, 220); }
QPushButton[variant="secondary"]:disabled {
    color: #536E86; background: rgba(18, 32, 48, 150); border: 1px solid rgba(69, 102, 130, 65);
}
QPushButton[variant="danger"] {
    color: #FF9CAE;
    background: rgba(255, 91, 117, 28);
    border: 1px solid rgba(255, 107, 138, 118);
    border-radius: 11px;
    padding: 0 13px;
}
QPushButton[variant="danger"]:hover {
    color: #FFD6DD;
    background: rgba(255, 91, 117, 54);
    border: 1px solid rgba(255, 130, 153, 200);
}
QPushButton[variant="danger"]:pressed { background: rgba(255, 91, 117, 82); }
QPushButton[variant="danger"]:disabled {
    color: #664B58; background: rgba(52, 30, 42, 100); border: 1px solid rgba(112, 70, 88, 65);
}
QPushButton[variant="quiet"] {
    color: #B6CCE0;
    background: rgba(16, 32, 52, 170);
    border: 1px solid rgba(55, 86, 117, 130);
    border-radius: 10px;
    padding: 0 8px;
    font-size: 12px;
    font-weight: 600;
}
QPushButton[variant="quiet"]:hover {
    color: #ECFBFF;
    background: rgba(24, 54, 81, 210);
    border: 1px solid rgba(61, 166, 207, 165);
}
QPushButton[variant="quiet"]:pressed { background: rgba(27, 72, 104, 220); }
QPushButton[variant="quiet"]:disabled { color: #4C647C; border-color: rgba(48, 70, 94, 85); background: rgba(14, 26, 42, 120); }
QPushButton[variant="loader"] {
    color: #B9D3E8;
    background: rgba(15, 31, 50, 172);
    border: 1px solid rgba(55, 87, 118, 135);
    border-radius: 10px;
    padding: 0 5px;
    font-size: 12px;
    font-weight: 600;
}
QPushButton[variant="loader"]:hover {
    color: #F0FBFF;
    background: rgba(23, 55, 83, 215);
    border: 1px solid rgba(61, 176, 216, 175);
}
QPushButton[variant="loader"]:pressed { background: rgba(26, 70, 102, 220); }
QPushButton[variant="loader"]:disabled { color: #4D6680; border-color: rgba(48, 72, 96, 85); background: rgba(13, 25, 41, 125); }
QPushButton[variant="segment"] {
    color: #829BB6;
    background: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 0 8px;
    font-size: 12px;
    font-weight: 600;
}
QPushButton[variant="segment"]:hover { color: #D7EDFF; background: rgba(53, 95, 132, 70); }
QPushButton[variant="segment"]:checked {
    color: #E8FCFF;
    background: rgba(54, 231, 255, 34);
    border: 1px solid rgba(66, 225, 250, 135);
}
QPushButton[variant="path"] {
    text-align: left;
    color: #8FAAC5;
    background: rgba(6, 13, 25, 175);
    border: 1px solid rgba(42, 69, 96, 140);
    border-radius: 9px;
    padding: 0 10px;
    font-family: "JetBrains Mono", "Microsoft YaHei UI";
    font-size: 10px;
    font-weight: 500;
}
QPushButton[variant="path"]:hover { color: #D7F3FF; border: 1px solid rgba(65, 180, 221, 155); background: rgba(10, 25, 43, 200); }
QPushButton[variant="path"]:disabled { color: #6D88A3; background: rgba(6, 13, 25, 140); border: 1px solid rgba(42, 69, 96, 100); }
QPushButton[variant="chip"] {
    color: #B6D7EC;
    background: rgba(16, 43, 64, 170);
    border: 1px solid rgba(64, 127, 164, 120);
    border-radius: 14px;
    padding: 5px 12px;
    font-size: 11px;
    font-weight: 600;
}
QPushButton[variant="chip"]:hover { color: #F1FDFF; border-color: rgba(85, 219, 248, 190); background: rgba(22, 69, 95, 200); }

QComboBox {
    color: #ECF7FF;
    background: rgba(6, 14, 26, 195);
    border: 1px solid #223C56;
    border-radius: 10px;
    padding: 0 34px 0 12px;
    min-height: 36px;
    font-family: "Manrope", "JetBrains Mono", "Microsoft YaHei UI";
    font-size: 12px;
    font-weight: 600;
    selection-background-color: #123B55;
    selection-color: #F2FDFF;
}
QComboBox:hover { border: 1px solid #3A789E; background: rgba(9, 22, 38, 215); }
QComboBox:focus { border: 1px solid rgba(54, 231, 255, 180); }
QComboBox:disabled { color: #56728B; background: rgba(10, 20, 34, 150); border-color: #1B2F45; }
QComboBox::drop-down { border: none; width: 30px; background: transparent; }
QComboBox::down-arrow { image: none; width: 0; height: 0; }
QComboBox QAbstractItemView {
    background-color: #0A172A;
    color: #D9E9F9;
    border: 1px solid #284964;
    border-radius: 8px;
    padding: 6px;
    outline: none;
    selection-background-color: #143D59;
    selection-color: #F3FDFF;
    font-family: "Manrope", "Microsoft YaHei UI";
    font-size: 12px;
}
QComboBox QAbstractItemView::item { min-height: 30px; padding-left: 8px; border-radius: 6px; }
QComboBox QAbstractItemView::item:hover { background-color: #12334C; }

QSlider::groove:horizontal { height: 5px; background: #172A3F; border-radius: 2px; }
QSlider::sub-page:horizontal {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #36E7FF, stop:1 #5A9CFF);
    border-radius: 2px;
}
QSlider::add-page:horizontal { background: #172A3F; border-radius: 2px; }
QSlider::handle:horizontal {
    width: 16px; height: 16px; margin: -6px 0; border-radius: 9px;
    background: #F0FDFF; border: 2px solid #39DFF8;
}
QSlider::handle:horizontal:hover { background: #FFFFFF; border: 3px solid #67EEFF; }
QSlider::handle:horizontal:pressed { background: #8CF3FF; border: 2px solid #FFFFFF; }
QSlider::sub-page:horizontal:disabled { background: #344B62; }
QSlider::handle:horizontal:disabled { background: #7B91A7; border: 2px solid #4B6279; }

QLineEdit, QTextEdit, QSpinBox, QDoubleSpinBox {
    color: #EAF5FF;
    background: rgba(6, 14, 27, 205);
    border: 1px solid #223C56;
    border-radius: 10px;
    padding: 0 11px;
    selection-background-color: #1A6485;
    selection-color: #FFFFFF;
    font-family: "Manrope", "Microsoft YaHei UI";
    font-size: 12px;
    font-weight: 500;
}
QLineEdit { min-height: 36px; }
QTextEdit { padding: 10px 12px; }
QLineEdit:hover, QTextEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover { border: 1px solid #3A789E; }
QLineEdit:focus, QTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus { border: 1px solid rgba(54, 231, 255, 185); background: rgba(8, 20, 35, 225); }
QLineEdit:disabled { color: #58728C; background: rgba(10, 20, 34, 140); }
QSpinBox, QDoubleSpinBox { min-height: 34px; padding-right: 24px; }
QSpinBox::up-button, QDoubleSpinBox::up-button {
    subcontrol-origin: border; subcontrol-position: top right; width: 22px; border: none; background: transparent;
}
QSpinBox::down-button, QDoubleSpinBox::down-button {
    subcontrol-origin: border; subcontrol-position: bottom right; width: 22px; border: none; background: transparent;
}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {
    image: url(__SPIN_UP__); width: 11px; height: 11px;
}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {
    image: url(__SPIN_DOWN__); width: 11px; height: 11px;
}

QScrollArea { background: transparent; border: none; }
QScrollBar:vertical { background: transparent; width: 7px; margin: 2px 0; }
QScrollBar::handle:vertical { background: rgba(91, 137, 176, 130); border-radius: 3px; min-height: 28px; }
QScrollBar::handle:vertical:hover { background: rgba(95, 200, 229, 190); }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; background: transparent; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QScrollBar:horizontal { background: transparent; height: 7px; margin: 0 2px; }
QScrollBar::handle:horizontal { background: rgba(91, 137, 176, 130); border-radius: 3px; min-width: 28px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; background: transparent; }
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: transparent; }
QAbstractScrollArea { background: transparent; }
QScrollArea > QWidget > QWidget { background: transparent; }
"""


def apply_theme(app: QApplication) -> None:
    load_fonts()
    global STYLESHEET
    icon_dir = (ROOT / "assets" / "icons").as_posix()
    STYLESHEET = STYLESHEET.replace("__SPIN_UP__", f"{icon_dir}/spin-up.svg").replace("__SPIN_DOWN__", f"{icon_dir}/spin-down.svg")
    app.setFont(make_font(12, 500))
    app.setStyleSheet(STYLESHEET)
