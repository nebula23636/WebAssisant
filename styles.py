"""WebPilot / Relay. Qt widget skin and small vector glyphs, sized in DIPs."""

from functools import lru_cache
from pathlib import Path
from PySide6.QtCore import Qt, QRectF, QSize, QPointF, QTimer
from PySide6.QtGui import QPainter, QPen, QPixmap, QColor, QIcon, QFont, QPolygonF, QTextDocument
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QLabel,
    QToolButton,
    QPushButton,
    QFrame,
    QPlainTextEdit,
    QCheckBox,
    QComboBox,
    QSpinBox,
    QSizePolicy,
)

ASSETS = Path(__file__).resolve().parent / "assets"
# ---------------- 两套配色 ----------------
# dark  = 黑底 + 工业黄（方舟风，默认）
# light = 纸白底 + 深字（明亮主题）
_DARK_QSS = """
QWidget { color:#e6eaeb; font:14px 'Microsoft YaHei UI'; selection-color:#13171a; selection-background-color:#ffdf60; }
QMainWindow,QDialog,QMessageBox,QWidget#panel,QScrollArea,QWidget#surface {background:#1b1e21; border:0;}
QLabel, QCheckBox, QStackedWidget {background:transparent; border:0;}
QLabel#brand {font:700 18px 'Bahnschrift'; color:#f2f4f5;}
QLabel#heading {font:700 23px 'Microsoft YaHei UI';color:#f4f6f7;}
QLabel#micro {font:600 11px 'Bahnschrift';letter-spacing:1.6px;color:#a1a9af;}
QLabel#section {font:600 15px 'Microsoft YaHei UI';color:#eef0f0;}
QLabel#label {font-size:13px;color:#c6cbce;}
QLabel#small, QLabel#counter {font-size:12px; color:#abb2b6;}
QLabel#counter[longText="true"] {color:#ffda42;}
QLabel#status {color:#e0e5e7; font:600 13px 'Microsoft YaHei UI';}
QLabel#status[active="true"] {color:#ffda42;}
QLabel#steps {font:600 16px 'Bahnschrift';color:#edf1f2;}
QLabel#wait {font:600 13px 'Microsoft YaHei UI';color:#ffda42;}
QFrame#led {background:#b0babc;border:0;border-radius:3px;}
QFrame#led[active="true"] {background:#ffda42;}
QFrame#rule {background:#383d41;border:0;}
QWidget#strip {background:#171a1d;border-bottom:1px solid #35393c;}
QWidget#footer {background:#16191b;border-top:1px solid #363b3f;}
QWidget#feed {background:#15181a;}
QWidget#taskPage, QWidget#configPage { background:#1b1e21; }
QSplitter::handle:horizontal {background:#34393c;width:1px;}
QSplitter::handle:hover {background:#ffda42;}
QLineEdit,QPlainTextEdit,QTextEdit,QComboBox,QSpinBox {background:#292d31; border:1px solid #41464a; border-radius:2px; color:#eff1f1; padding:6px 10px;}
QLineEdit,QComboBox,QSpinBox {min-height:20px;}
QPlainTextEdit#taskEdit {font-size:15px; padding:8px 9px; background:#272b2f;border:1px solid #41474c;}
QLineEdit#url {font:14px 'Segoe UI','Microsoft YaHei UI';padding:5px 10px; background:#272b2f; border:1px solid #363b40;}
QLineEdit:hover,QPlainTextEdit:hover,QComboBox:hover,QSpinBox:hover {border-color:#6a7276;}
QLineEdit:focus,QPlainTextEdit:focus,QComboBox:focus,QSpinBox:focus,QPlainTextEdit#taskEdit:focus,QLineEdit#url:focus {border:1px solid #ffda42;}
QComboBox::drop-down {width:26px;border:none;background:transparent;}
QComboBox::down-arrow {image:none;width:0;height:0;}
QComboBox QAbstractItemView, QMenu {background:#2b3034; color:#e9ebec; border:1px solid #51585d;outline:0;selection-background-color:#e7ebed;selection-color:#171a1d;}
QComboBox QAbstractItemView::item, QMenu::item {min-height:28px;padding:3px 12px;}
QMenu::item:selected {background:#eff1f1;color:#171a1d;}
QSpinBox {padding:5px 0;}
QSpinBox::up-button,QSpinBox::down-button {width:0px;height:0px;border:none;}
QSpinBox::up-arrow,QSpinBox::down-arrow {image:none;}
QSpinBox QLineEdit {padding:0;background:transparent;border:0;}
QSpinBox:disabled, QLineEdit:disabled,QComboBox:disabled {background:#202428;color:#8e989e;border-color:#353b40;}
QCheckBox { color:#d3d8db; spacing:9px; font-size:13px; }
QCheckBox:hover,QCheckBox:focus {color:white;}
QCheckBox::indicator {width:15px;height:15px;background:transparent;border:1px solid #7e898f;border-radius:1px;}
QCheckBox::indicator:hover, QCheckBox::indicator:focus {border-color:#ffda42;}
QCheckBox::indicator:checked {background:#ffda42;border-color:#ffda42;}
QPushButton, QToolButton {background:#2b3034; color:#e0e4e7; border:1px solid #43494e; border-radius:2px; padding:6px 12px;}
QPushButton:hover, QToolButton:hover {background:#393f44; color:#fff; border-color:#606a71;}
QPushButton:focus, QToolButton:focus {border-color:#ffda42;}
QPushButton:pressed, QToolButton:pressed {background:#191c1f;}
QPushButton:disabled, QToolButton:disabled,QPushButton#flat:disabled {color:#899195;background:#24282b;border-color:#33383b;}
QToolButton#bare,QPushButton#flat,QPushButton#bottomLink {background:transparent; border:1px solid transparent; color:#c9ced1;padding:2px 5px; font-size:13px;}
QToolButton#bare {padding:0;}
QToolButton#bare:hover,QPushButton#flat:hover,QPushButton#bottomLink:hover {background:#353b3f; color:#fff;}
QToolButton#bare:focus,QPushButton#flat:focus,QPushButton#bottomLink:focus {border-color:#7c878f;}
QToolButton#bare:pressed,QPushButton#flat:pressed {background:#121518;}
QToolButton#bare:disabled {background:transparent;}
QPushButton#bottomLink {padding:4px 6px;text-align:left; font-size:12px;color:#bfc7cc;}
QPushButton#navGo {padding:3px 9px;color:#f2f4f4;border:1px solid #4b5155;background:#303539;}
QPushButton#navGo:hover {background:#43494c;}
QPushButton#tab {font:600 14px 'Microsoft YaHei UI'; padding:0px 1px; border:0; border-bottom:2px solid transparent;border-radius:0;background:transparent; color:#a7afb4;}
QPushButton#tab:checked {color:#f2f4f4; border-bottom:2px solid #ffda42;}
QPushButton#tab:hover,QPushButton#tab:focus {color:#ffda42;}
QPushButton#apply {font-weight:700;background:#e5e9eb; border:0;color:#171a1d;}
QPushButton#apply:hover {background:white;}
QPushButton#stop {background:#393e42;color:#fff;border:1px solid #858d92;font-size:15px;font-weight:600;}
QPushButton#stop:hover {color:#ffb4a3;border-color:#ff9076;}
QTextEdit#logView {font:13px 'Microsoft YaHei UI';background:transparent; border:none; padding:0;}
QTextBrowser {font:14px 'Microsoft YaHei UI';background:#22262a; border:0;padding:12px;}
QProgressBar {background:#3a3f43;border:none;}
QProgressBar::chunk {background:#ffda42;}
QScrollBar:vertical {background:transparent;width:7px;margin:0;}
QScrollBar:horizontal {background:transparent;height:7px;margin:0;}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {background:#535b60;min-height:24px;min-width:24px;border-radius:2px;}
QScrollBar::handle:hover {background:#889196;}
QScrollBar::sub-line:vertical,QScrollBar::add-line:vertical {height:0;}
QScrollBar::sub-line:horizontal,QScrollBar::add-line:horizontal {width:0;}
QScrollBar::add-page,QScrollBar::sub-page {background:transparent;}
QToolTip {font:13px 'Microsoft YaHei UI';background:#30353a;border:1px solid #60686c;padding:5px 7px;color:#f1f2f3;}
QStatusBar {background:#171a1d;border-top:1px solid #3b4044;color:#c3c9ce;font-size:12px;}
QStatusBar::item {border:0;}
QPushButton#bmChip {background:#242a2e; color:#dfe4e7; border:1px solid #3b4247; border-radius:2px; padding:3px 10px; font-size:12px;}
QPushButton#bmChip:hover {border-color:#ffda42; color:#fff;}
QPushButton#bmChip:pressed {background:#121518;}
QPushButton#bmAdd {background:transparent; color:#a1a9ad; border:1px dashed #4a5257; border-radius:2px; padding:3px 9px; font-size:12px;}
QPushButton#bmAdd:hover {color:#ffda42; border-color:#ffda42;}
QScrollArea#bmScroll, QWidget#bmInner {background:transparent; border:0;}
QToolButton#winBtn {background:transparent; border:none; border-radius:2px; color:#cfd6da; font:12px 'Segoe UI Symbol','Microsoft YaHei UI'; padding:0;}
QToolButton#winBtn:hover {background:#2f363b; color:#ffffff;}
QToolButton#winBtn:pressed {background:#23292d;}
QToolButton#winClose {background:transparent; border:none; border-radius:2px; color:#cfd6da; font:12px 'Segoe UI Symbol','Microsoft YaHei UI'; padding:0;}
QToolButton#winClose:hover {background:#e81123; color:#ffffff;}
QToolButton#winClose:pressed {background:#c50f1f; color:#ffffff;}
"""
_LIGHT_QSS = """
QWidget { color:#20282c; font:14px 'Microsoft YaHei UI'; selection-color:#161c21; selection-background-color:#ffe47e; }
QMainWindow, QDialog, QMessageBox, QWidget#panel, QScrollArea, QWidget#surface { background:#fafbfb; border:0; }
QLabel, QCheckBox, QStackedWidget {background:transparent; border:0;}
QLabel#brand {font:700 18px 'Bahnschrift';color:#141b20;}
QLabel#brand[compact="true"] {font-size:15px;}
QLabel#heading {font:700 23px 'Microsoft YaHei UI';color:#151d21;}
QLabel#micro {font:600 11px 'Bahnschrift';letter-spacing:1.6px;color:#56646c;}
QLabel#section {font:600 15px 'Microsoft YaHei UI';color:#1a2328;}
QLabel#label {font-size:13px;color:#3c484f;}
QLabel#small, QLabel#counter {font-size:12px;color:#5a676e;}
QLabel#counter[longText="true"] {color:#855000;}
QLabel#status {color:#313d44;font:600 13px 'Microsoft YaHei UI';}
QLabel#status[active="true"] {color:#785000;}
QLabel#steps {font:600 16px 'Bahnschrift';color:#182125;}
QLabel#wait {font:600 13px 'Microsoft YaHei UI';color:#714d00;}
QFrame#led {background:#67777d;border:0;border-radius:3px;}
QFrame#led[active="true"] {background:#efb400;}
QFrame#rule {background:#d6dcdf;border:0;}
QWidget#strip {background:#ffffff;border-bottom:1px solid #d8dee1;}
QWidget#footer {background:#fff;border-top:1px solid #d7dcde;}
QWidget#feed {background:#f1f4f5;}
QWidget#taskPage, QWidget#configPage {background:#fafbfb;}
QSplitter::handle:horizontal {background:#cdd4d7;width:1px;}
QSplitter::handle:hover {background:#cd9900;}
QLineEdit,QPlainTextEdit,QTextEdit,QComboBox,QSpinBox {background:white; border:1px solid #bfc9cd; border-radius:2px; color:#182126; padding:6px 10px;}
QLineEdit,QComboBox,QSpinBox {min-height:20px;}
QPlainTextEdit#taskEdit {font-size:15px; padding:8px 9px;background:white; border:1px solid #b9c4c9;}
QLineEdit#url {font:14px 'Segoe UI','Microsoft YaHei UI';padding:5px 10px; background:#f0f3f4; border:1px solid #dae0e3;}
QLineEdit:hover,QPlainTextEdit:hover,QComboBox:hover,QSpinBox:hover,QLineEdit#url:hover,QPlainTextEdit#taskEdit:hover {border-color:#829198;}
QLineEdit:focus,QPlainTextEdit:focus,QComboBox:focus,QSpinBox:focus,QPlainTextEdit#taskEdit:focus,QLineEdit#url:focus {border:1px solid #444f55;background:#fff;}
QComboBox::drop-down {width:26px;border:none;background:transparent;}
QComboBox::down-arrow {image:none;width:0;height:0;}
QComboBox QAbstractItemView, QMenu {background:#fff;color:#20272b;border:1px solid #c0c9cd;outline:0;selection-background-color:#ffeb97;selection-color:#161c21;}
QComboBox QAbstractItemView::item, QMenu::item {min-height:28px;padding:3px 12px;}
QMenu::item:selected {background:#ffeb97;color:#161c21;}
QMenu::item:disabled {color:#828d92;}
QSpinBox {padding:5px 0;}
QSpinBox::up-button,QSpinBox::down-button {width:0px;height:0px;border:none;}
QSpinBox::up-arrow,QSpinBox::down-arrow {image:none;}
QSpinBox QLineEdit {padding:0;background:transparent;border:0;}
QSpinBox:disabled, QLineEdit:disabled,QComboBox:disabled {background:#edf0f1;color:#63717a;border-color:#d6dde0;}
QSpinBox QLineEdit:disabled {background:transparent;color:#65727a;border:0;}
QCheckBox {color:#344047;spacing:9px;font-size:13px;}
QCheckBox:hover,QCheckBox:focus {color:#11181b;}
QCheckBox::indicator {width:15px;height:15px;background:white;border:1px solid #859198;border-radius:1px;}
QCheckBox::indicator:hover,QCheckBox::indicator:focus {border-color:#252d33;}
QCheckBox::indicator:checked {background:#ffda34;border-color:#caa324;}
QPushButton, QToolButton {background:#fff; color:#273238; border:1px solid #c3cbd0; border-radius:2px; padding:6px 12px;}
QPushButton:hover, QToolButton:hover {background:#e9edf0;color:#10171c;border-color:#8d9aa1;}
QPushButton:focus, QToolButton:focus {border-color:#434e54;}
QPushButton:pressed, QToolButton:pressed {background:#dbe2e6;}
QPushButton:disabled, QToolButton:disabled,QPushButton#flat:disabled {color:#737f85;background:#edf1f2;border-color:#dae0e3;}
QToolButton#bare,QPushButton#flat,QPushButton#bottomLink {background:transparent; border:1px solid transparent; color:#38444a;padding:2px 5px; font-size:13px;}
QToolButton#bare {padding:0;}
QToolButton#bare:hover,QPushButton#flat:hover,QPushButton#bottomLink:hover {background:#e4eaed;color:#171d20;}
QToolButton#bare:focus,QPushButton#flat:focus,QPushButton#bottomLink:focus {border-color:#808e96;}
QToolButton#bare:pressed,QPushButton#flat:pressed {background:#d5dde0;}
QToolButton#bare:disabled {background:transparent;}
QPushButton#bottomLink {padding:4px 6px;text-align:left;font-size:12px;color:#46545a;}
QPushButton#tab {font:600 14px 'Microsoft YaHei UI'; padding:0px 1px; border:0; border-bottom:3px solid transparent;border-radius:0;background:transparent;color:#5e6a71;}
QPushButton#tab:checked {color:#151c21; border-bottom:3px solid #eab800;}
QPushButton#tab:hover,QPushButton#tab:focus {color:#795200;}
QPushButton#apply {font-weight:700;background:#ffda34; border:0;color:#191f22;}
QPushButton#apply:hover {background:#ffe570;}
QPushButton#apply:pressed {background:#f0c121;}
QPushButton#stop {background:#253037;color:#fff;border:1px solid #253037;font-size:15px;font-weight:600;}
QPushButton#stop:hover {background:#8c3326;color:#fff;border-color:#8c3326;}
QTextEdit#logView {font:13px 'Microsoft YaHei UI';background:transparent;border:none;padding:0;}
QTextBrowser {font:14px 'Microsoft YaHei UI';background:white;border:1px solid #d0dadd;padding:12px;}
QProgressBar {background:#dce2e4;border:none;}
QProgressBar::chunk {background:#d6a500;}
QScrollBar:vertical {background:transparent;width:7px;margin:0;}
QScrollBar:horizontal {background:transparent;height:7px;margin:0;}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {background:#b2bfc5;min-height:24px;min-width:24px;border-radius:2px;}
QScrollBar::handle:hover {background:#819097;}
QScrollBar::sub-line:vertical,QScrollBar::add-line:vertical {height:0;}
QScrollBar::sub-line:horizontal,QScrollBar::add-line:horizontal {width:0;}
QScrollBar::add-page,QScrollBar::sub-page {background:transparent;}
QToolTip {font:13px 'Microsoft YaHei UI';background:white;border:1px solid #b7c1c7;padding:5px 7px;color:#20282c;}
QStatusBar {background:#fff;border-top:1px solid #d8dee1;color:#435056;font-size:12px;}
QStatusBar::item {border:0;}
QPushButton#bmChip {background:#ffffff; color:#28323a; border:1px solid #c3cbd0; border-radius:2px; padding:3px 10px; font-size:12px;}
QPushButton#bmChip:hover {border-color:#b08a1e; background:#fff8e1; color:#151c21;}
QPushButton#bmChip:pressed {background:#ffe9a8;}
QPushButton#bmAdd {background:transparent; color:#5a676e; border:1px dashed #aeb9be; border-radius:2px; padding:3px 9px; font-size:12px;}
QPushButton#bmAdd:hover {color:#7a5600; border-color:#b08a1e; background:#fff8e1;}
QScrollArea#bmScroll, QWidget#bmInner {background:transparent; border:0;}
QToolButton#winBtn {background:transparent; border:none; border-radius:2px; color:#37444b; font:12px 'Segoe UI Symbol','Microsoft YaHei UI'; padding:0;}
QToolButton#winBtn:hover {background:#e4eaed; color:#151c21;}
QToolButton#winBtn:pressed {background:#d5dde0;}
QToolButton#winClose {background:transparent; border:none; border-radius:2px; color:#37444b; font:12px 'Segoe UI Symbol','Microsoft YaHei UI'; padding:0;}
QToolButton#winClose:hover {background:#e81123; color:#ffffff;}
QToolButton#winClose:pressed {background:#c50f1f; color:#ffffff;}
"""

THEMES = {
    "dark": {
        "ACCENT": "#ffda42", "INK": "#181b1e", "TEXT": "#e7eaec", "MUTED": "#abb2b6",
        "icon": "#d3d8db", "btn_icon": "#c5cdd1",
        "launch_down": "#daba38", "launch_hover": "#ffe675", "launch_off": "#909595", "launch_text": "#524518",
        "log": {"info": "#d3d8db", "ok": "#e8edf0", "dim": "#a1a9ad",
                "model": "#ccdfe9", "warn": "#ffda55", "err": "#ff937c"},
        "mark": '<path d="M1 2h4.6L9 14.3 12.2 6h4.4L10 22H6.6zM19.4 2H24l-7.6 20H12Z" fill="#ffda42" stroke="none"/>',
        "qss": _DARK_QSS,
    },
    "light": {
        "ACCENT": "#ffda34", "INK": "#171e22", "TEXT": "#20282c", "MUTED": "#52616a",
        "icon": "#344148", "btn_icon": "#43525b",
        "launch_down": "#eac02b", "launch_hover": "#ffe56b", "launch_off": "#d8dfe0", "launch_text": "#494019",
        "log": {"info": "#27363e", "ok": "#1c3538", "dim": "#54616a",
                "model": "#2c505e", "warn": "#795000", "err": "#a73220"},
        "mark": '<path fill="#192226" stroke="none" d="M0 3h4.9l3.8 12 4.2-9h4.6l-7 15H6.2Z"/><path fill="#edb500" stroke="none" d="M19.6 3H24l-7.3 18h-4.4Z"/>',
        "qss": _LIGHT_QSS,
    },
}
CURRENT_THEME = "dark"
ACCENT = THEMES["dark"]["ACCENT"]
INK = THEMES["dark"]["INK"]
TEXT = THEMES["dark"]["TEXT"]
LIGHT = TEXT
MUTED = THEMES["dark"]["MUTED"]
ICON_TONE = THEMES["dark"]["icon"]
BTN_TONE = THEMES["dark"]["btn_icon"]
LAUNCH_DOWN = THEMES["dark"]["launch_down"]
LAUNCH_HOVER = THEMES["dark"]["launch_hover"]
LAUNCH_OFF = THEMES["dark"]["launch_off"]
LAUNCH_TEXT = THEMES["dark"]["launch_text"]
LOG_COLORS = dict(THEMES["dark"]["log"])
QSS = _DARK_QSS


GLYPHS = {
    "back": '<path d="M20 12H4m7-7-7 7 7 7"/>',
    "forward": '<path d="M4 12h16m-7-7 7 7-7 7"/>',
    "down": '<path d="m5 9 7 7 7-7"/>',
    "refresh": '<path d="M20 5v6h-6M20 11a8 8 0 1 0-1.2 5"/>',
    "home": '<path d="M3 11 12 3l9 8M5 10v10h5v-6h4v6h5V10"/>',
    "globe": '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a15 15 0 0 1 0 18 15 15 0 0 1 0-18Z"/>',
    "panel": '<rect x="3" y="4" width="18" height="16" rx="1"/><path d="M14 4v16m3.5-11.5v7"/>',
    "plus": '<path d="M4 12h16M12 4v16"/>',
    "minus": '<path d="M4 12h16"/>',
    "sliders": '<path d="M3 6h4m4 0h10M3 12h10m4 0h4M3 18h4m4 0h10"/><circle cx="9" cy="6" r="2"/><circle cx="15" cy="12" r="2"/><circle cx="9" cy="18" r="2"/>',
    "settings": '<path d="m10 3-1 2.2-2 .9-2.2-.7-2 3.5L4.5 11v2l-1.7 2.1 2 3.5L7 18l2 .8 1 2.2h4l1-2.2 2-.8 2.2.6 2-3.5-1.7-2.1v-2l1.7-2.1-2-3.5-2.2.7-2-.9L14 3Z"/><circle cx="12" cy="12" r="3.3"/>',
    "folder": '<path d="M3 19V5h7l2 2h8v3M3 19h16l3-9H6Z"/>',
    "help": '<circle cx="12" cy="12" r="9"/><path d="M9 9a3 3 0 1 1 5 2.3c-1 .8-2 .8-2 2.7m0 2.5v.1"/>',
    "dots": '<circle cx="4" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="20" cy="12" r="1"/>',
    "square": '<rect x="6" y="6" width="12" height="12" fill="#e8ebec" stroke="none"/>',
    "check": '<path stroke-width="2.8" d="m4.2 12.6 5 5L20 6"/>',
    "chip": '<rect x="5" y="5" width="14" height="14" rx="1"/><path d="M9 9h6v6H9zM9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3M19 9h3m-3 6h3"/>',
    "book": '<path d="M5 4h14v16H5zm4 0v16m3-12h4"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M4.9 4.9l1.4 1.4m11.4 11.4 1.4 1.4M19.1 4.9l-1.4 1.4M6.3 17.7l-1.4 1.4"/>',
    "moon": '<path d="M20 14.5A8.5 8.5 0 1 1 9.5 4a7 7 0 0 0 10.5 10.5Z"/>',
    "mark": '<path d="M1 2h4.6L9 14.3 12.2 6h4.4L10 22H6.6zM19.4 2H24l-7.6 20H12Z" fill="#ffda42" stroke="none"/>',
}


@lru_cache(maxsize=96)
def icon(name, color=""):
    if not color:
        color = ICON_TONE
    body = GLYPHS[name]
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">{body}</svg>'
    pix = QPixmap(96, 96)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    QSvgRenderer(svg.encode()).render(p)
    p.end()
    return QIcon(pix)


def label(text, name="label"):
    a = QLabel(text)
    a.setObjectName(name)
    a.setTextFormat(Qt.PlainText)
    return a


def tool(glyph, title, slot=None, side=32, size=18):
    b = QToolButton()
    b.setObjectName("bare")
    b.setAccessibleName(title)
    b.setToolTip(title)
    b.setProperty("glyph", glyph)
    b.setIcon(icon(glyph, ICON_TONE))
    b.setIconSize(QSize(size, size))
    b.setFixedSize(side, side)
    b.setCursor(Qt.PointingHandCursor)
    if slot:
        b.clicked.connect(slot)
    return b


def button(text, slot=None, glyph="", name="flat", h=32):
    b = QPushButton(text)
    b.setObjectName(name)
    b.setCursor(Qt.PointingHandCursor)
    if glyph:
        b.setProperty("glyph", glyph)
        b.setIcon(icon(glyph, BTN_TONE))
        b.setIconSize(QSize(17, 17))
    b.setFixedHeight(h)
    if slot:
        b.clicked.connect(slot)
    return b


def rule():
    r = QFrame()
    r.setObjectName("rule")
    r.setFixedHeight(1)
    return r


def state(widget, prop, value):
    if widget.property(prop) != value:
        widget.setProperty(prop, value)
        widget.style().unpolish(widget)
        widget.style().polish(widget)
        widget.update()


class Combo(QComboBox):
    def __init__(self, items=()):
        super().__init__()
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(36)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setMinimumWidth(84)
        for text, data in items:
            self.addItem(text, data)
        self.currentTextChanged.connect(self.setToolTip)

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        icon("down", ICON_TONE).paint(p, self.width() - 25, (self.height() - 15) // 2, 15, 15)
        p.end()

    def wheelEvent(self, event):
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()


class Check(QCheckBox):
    def __init__(self, title, checked=False):
        super().__init__(title)
        self.setChecked(checked)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(24)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.isChecked():
            p = QPainter(self)
            icon("check", INK).paint(p, 1, (self.height() - 15) // 2, 15, 15)
            p.end()


class Number(QSpinBox):
    def __init__(self, low, high, value, suffix, step=1):
        super().__init__()  # Keep UpDownArrows: Qt 6.12 NoButtons can collapse the editor to one pixel.
        self.setRange(low, high)
        self.setValue(value)
        self.setSuffix(suffix)
        self.setSingleStep(step)
        self.setFixedHeight(36)
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumWidth(118)
        self.less = tool("minus", "减少", self.stepDown, 26, 14)
        self.more = tool("plus", "增加", self.stepUp, 26, 14)
        for b in (self.less, self.more):
            b.setParent(self)
            b.setFocusPolicy(Qt.NoFocus)
            b.setAutoRepeat(True)
        self.lineEdit().setTextMargins(23, 0, 23, 0)
        self.lineEdit().setFrame(False)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "less"):
            self.less.move(3, (self.height() - 26) // 2)
            self.more.move(self.width() - 29, (self.height() - 26) // 2)

    def wheelEvent(self, event):
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()


class TaskText(QPlainTextEdit):
    def __init__(self):
        super().__init__()
        self.setObjectName("taskEdit")
        self.setTabChangesFocus(True)
        self.setFixedHeight(112)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.textChanged.connect(self.fit)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.oldSize().width() != event.size().width():
            QTimer.singleShot(0, self.fit)

    def fit(self):
        doc = QTextDocument()
        doc.setDefaultFont(self.font())
        doc.setPlainText(self.toPlainText())
        doc.setTextWidth(max(200, self.viewport().width() - 4))
        height = max(112, min(172, int(doc.size().height()) + 23))
        if self.height() != height:
            self.setFixedHeight(height)


class Launch(QPushButton):
    """Always keep a real button: keyboard, focus and accessible name work natively."""

    def __init__(self):
        super().__init__("开始执行")
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(50)
        self.setToolTip("开始执行  Ctrl + Enter")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(LAUNCH_DOWN if self.isDown() else LAUNCH_HOVER if self.underMouse() else ACCENT))
        if not self.isEnabled():
            p.setBrush(QColor(LAUNCH_OFF))
        p.drawPolygon(
            QPolygonF([QPointF(0, 0), QPointF(w, 0), QPointF(w, h - 8), QPointF(w - 8, h), QPointF(0, h)])
        )
        p.setBrush(QColor(INK))
        p.drawPolygon(QPolygonF([QPointF(19, 17), QPointF(19, 33), QPointF(32, 25)]))
        f = QFont("Microsoft YaHei UI")
        f.setPixelSize(17)
        f.setBold(True)
        f.setLetterSpacing(QFont.AbsoluteSpacing, 1.3)
        p.setFont(f)
        p.setPen(QColor(INK))
        p.drawText(QRectF(44, 0, 142, h), Qt.AlignVCenter | Qt.AlignLeft, self.text())
        f = QFont("Bahnschrift")
        f.setPixelSize(13)
        p.setFont(f)
        p.setPen(QColor(LAUNCH_TEXT))
        p.drawText(QRectF(0, 0, w - 19, h), Qt.AlignRight | Qt.AlignVCenter, "Ctrl + Enter")
        if self.hasFocus() and self.focusPolicy() != Qt.NoFocus:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(INK), 1, Qt.DotLine))
            p.drawRect(4, 4, w - 11, h - 10)
        p.end()


def set_theme(theme: str = "light") -> str:
    """切换整套配色（QSS / 颜色常量 / 图标色 / 日志色 / logo），清描边图标缓存。返回生效名。"""
    global CURRENT_THEME, ACCENT, INK, TEXT, LIGHT, MUTED, QSS
    global ICON_TONE, BTN_TONE, LAUNCH_DOWN, LAUNCH_HOVER, LAUNCH_OFF, LAUNCH_TEXT
    key = "light" if str(theme).lower() == "light" else "dark"
    t = THEMES[key]
    CURRENT_THEME = key
    ACCENT, INK, TEXT, MUTED = t["ACCENT"], t["INK"], t["TEXT"], t["MUTED"]
    LIGHT = TEXT
    QSS = t["qss"]
    ICON_TONE, BTN_TONE = t["icon"], t["btn_icon"]
    LAUNCH_DOWN, LAUNCH_HOVER, LAUNCH_OFF, LAUNCH_TEXT = (
        t["launch_down"], t["launch_hover"], t["launch_off"], t["launch_text"])
    LOG_COLORS.clear()
    LOG_COLORS.update(t["log"])
    GLYPHS["mark"] = t["mark"]
    icon.cache_clear()
    return key
