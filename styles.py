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
ACCENT = "#ffda42"
INK = "#181b1e"
LIGHT = "#e7eaec"
MUTED = "#abb2b6"
LOG_COLORS = {
    "info": "#d3d8db",
    "ok": "#e8edf0",
    "dim": "#a1a9ad",
    "model": "#ccdfe9",
    "warn": "#ffda55",
    "err": "#ff937c",
}

QSS = """
QWidget { color:#e6eaeb; font:14px 'Microsoft YaHei UI'; selection-color:#13171a; selection-background-color:#ffdf60; }
QMainWindow,QDialog,QMessageBox,QWidget#panel,QScrollArea,QWidget#surface {background:#1b1e21; border:0;}
QLabel, QCheckBox, QStackedWidget {background:transparent; border:0;}
QLabel#brand {font:700 19px 'Bahnschrift'; color:#f2f4f5;}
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
"""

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
    "mark": '<path d="M1 2h4.6L9 14.3 12.2 6h4.4L10 22H6.6zM19.4 2H24l-7.6 20H12Z" fill="#ffda42" stroke="none"/>',
}


@lru_cache(maxsize=96)
def icon(name, color=MUTED):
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
    b.setIcon(icon(glyph, "#d3d8db"))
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
        b.setIcon(icon(glyph, "#c5cdd1"))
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
        icon("down", "#d3d8db").paint(p, self.width() - 25, (self.height() - 15) // 2, 15, 15)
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
        p.setBrush(QColor("#daba38" if self.isDown() else "#ffe675" if self.underMouse() else ACCENT))
        if not self.isEnabled():
            p.setBrush(QColor("#909595"))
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
        p.setPen(QColor("#524518"))
        p.drawText(QRectF(0, 0, w - 19, h), Qt.AlignRight | Qt.AlignVCenter, "Ctrl + Enter")
        if self.hasFocus() and self.focusPolicy() != Qt.NoFocus:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(INK), 1, Qt.DotLine))
            p.drawRect(4, 4, w - 11, h - 10)
        p.end()
