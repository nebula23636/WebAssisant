"""WebAssistant — stand-alone desktop workspace, PySide6 + WebView2."""

from __future__ import annotations
import os, sys, ctypes, time, json
import ctypes.wintypes
from pathlib import Path
from urllib.parse import quote_plus, urlsplit
from PySide6.QtCore import QEvent, Qt, QSize, QTimer, QUrl, QPoint, QSignalBlocker
from PySide6.QtGui import (
    QIcon,
    QPalette,
    QColor,
    QDesktopServices,
    QShortcut,
    QKeySequence,
    QTextCursor,
    QTextBlockFormat,
    QTextCharFormat,
    QFont,
    QPixmap,
    QTextOption,
)
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QLabel,
    QPushButton,
    QToolButton,
    QStackedWidget,
    QProgressBar,
    QSizePolicy,
    QHBoxLayout,
    QVBoxLayout,
    QFrame,
    QLineEdit,
    QTextEdit,
    QMessageBox,
    QSplitter,
    QScrollArea,
    QButtonGroup,
    QInputDialog,
    QMenu,
    QDialog,
    QTextBrowser,
    QFileDialog,
)
import styles as _st
from styles import (
    ASSETS,
    ACCENT,
    LIGHT,
    LOG_COLORS,
    icon,
    label,
    tool,
    button,
    rule,
    state,
    Combo,
    Number,
    Check,
    TaskText,
    Launch,
)
from browser import BrowserView
from paths import HOME, PROFILE, SETTINGS, RUNS, CONFIG_FILE, APP_DIR, DATA_DIR, COOKIES
from core import Agent, AgentConfig, fmt_clock
import shutil
import threading

try:
    from updater import APP_VERSION
except Exception:  # pragma: no cover - updater.py 缺失时仍可启动
    APP_VERSION = "0.0.0"

SEEN_VERSION_MARK = HOME / ".seen_version"
DEFAULT_BOOKMARKS = [
    {"name": "百度", "url": "https://www.baidu.com/"},
    {"name": "必应", "url": "https://cn.bing.com/"},
]
WHATS_NEW_TEXT = """【本次更新 · v1.3.3 · 反检测与拟人操作（在 1.3.2 基础上）】
1. 恢复并加强了反检测：隐藏 window.chrome.webview、去掉 UA-CH 里的 WebView2 品牌（JS 与 Sec-CH-UA 请求头都换成普通 Edge 品牌表）、
   补出 outerWidth/outerHeight 并把 getter 的 toString 伪装为原生（不再露出 JS 源码）；页面注入的全局名改为每次启动随机后缀、不可枚举。
2. 虚拟鼠标拟人化：贝塞尔弧线（随机弧度/偶发过冲回弹/偶发停顿）、到位后悬停再按下、按压 60~130ms 且按中带 1~2px 轻移、滚轮先移后分段滚。
3. 空闲微动改为稀疏触发（9~26 秒、约一半时机不动），不再固定节奏抖动；步骤兜底等待在 0.7~1.35 倍之间随机。
4. 保留 1.3.2 的全部功能：window.open 垫片（开始答题等新窗口按钮）、Edge 登录同步/历史合并、无边框圆角窗口、自动更新等。"""


def load_dotenv_key(var: str) -> str:
    """API Key：先看环境变量，再找 .env（数据目录 / hermes / ~/.deepseek）。"""
    v = os.environ.get(var, "").strip()
    if v:
        return v
    for p in (
        HOME / ".env",
        Path(os.environ.get("LOCALAPPDATA", "")) / "hermes" / ".env",
        Path.home() / ".deepseek" / ".env",
    ):
        try:
            if p.exists():
                for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
                    if line.strip().startswith(var + "="):
                        val = line.split("=", 1)[1].strip().strip('"').strip("'")
                        if val:
                            return val
        except Exception:
            pass
    return ""


class _RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class _NCCALC(ctypes.Structure):
    _fields_ = [("rgrc", _RECT * 3), ("lppos", ctypes.c_void_p)]


class _MONINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_ulong), ("rcMonitor", _RECT),
                ("rcWork", _RECT), ("dwFlags", ctypes.c_ulong)]


def normalize_bookmark_url(text: str) -> str:
    """把用户输入的收藏网址规范化：补 https://；不像网址就返回空字符串。"""
    text = (text or "").strip()
    if not text:
        return ""
    low = text.lower()
    if low.startswith(("http://", "https://")):
        u = QUrl(text)
        if u.isValid() and u.host():
            return u.toString(QUrl.FullyEncoded)
        return ""
    if any(c.isspace() for c in text):
        return ""
    if "." in text.split("/")[0]:
        return normalize_bookmark_url("https://" + text)
    return ""


def ensure_dirs():
    """建数据目录；默认目录不存在而改名前的 WebPilot 目录在时，整块搬过来。"""
    try:
        from paths import source as _src, legacy_dir
        _old = legacy_dir()
        if _src() == "default" and not HOME.exists() and _old.exists():
            try:
                shutil.move(str(_old), str(HOME))
            except Exception:
                shutil.copytree(_old, HOME, dirs_exist_ok=True)
    except Exception:
        pass
    HOME.mkdir(parents=True, exist_ok=True)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    RUNS.mkdir(parents=True, exist_ok=True)

# 接口提供商：显示名, key, base_url, 环境变量, 默认模型
PROVIDERS = [
    ("DeepSeek 官方", "deepseek", "https://api.deepseek.com", "DEEPSEEK_API_KEY", "deepseek-flash"),
    (
        "OpenCode Go",
        "opencode-go",
        "https://opencode.ai/zen/go/v1",
        "OPENCODE_GO_API_KEY",
        "deepseek-v4.1-flash",
    ),
    (
        "OpenCode Zen",
        "opencode-zen",
        "https://opencode.ai/zen/v1",
        "OPENCODE_ZEN_API_KEY",
        "deepseek-v4.1-flash",
    ),
    ("自定义", "custom", "", "", ""),
]

START = ASSETS / "start.html"
START_URL = QUrl.fromLocalFile(str(START)).toString(QUrl.FullyEncoded)
MODES = [("混合视觉", "hybrid"), ("视觉标注", "annotated"), ("元素列表", "dom"), ("纯视觉", "pure")]


def resolve(text):
    text = text.strip()
    if not text:
        return START_URL
    low = text.lower()
    if low.startswith(("http://", "https://")):
        url = QUrl(text)
        if not url.isValid() or not url.host() or url.userName() or url.password():
            raise ValueError("请检查网址格式。")
        return url.toString(QUrl.FullyEncoded)
    if "://" in text or low.startswith(("javascript:", "data:", "file:", "about:")):
        raise ValueError("仅支持 HTTP 和 HTTPS 网址。")
    if not any(c.isspace() for c in text):
        if low.startswith(("127.", "localhost:", "localhost/", "[::1]")) or low == "localhost":
            return resolve("http://" + text)
        if "." in text.split("/")[0]:
            return resolve("https://" + text)
    return "https://cn.bing.com/search?q=" + quote_plus(text)


def is_start(s):
    return (
        not s
        or s == "about:blank"
        or QUrl(s).toLocalFile().replace(chr(92), "/").casefold() == START.as_posix().casefold()
    )


def col(w=None, margin=(0, 0, 0, 0), space=0):
    v = QVBoxLayout(w)
    v.setContentsMargins(*margin)
    v.setSpacing(space)
    return v


def row(*items, gap=8):
    h = QHBoxLayout()
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(gap)
    for a in items:
        if isinstance(a, tuple):
            h.addWidget(a[0], a[1])
        elif a is None:
            h.addStretch()
        elif isinstance(a, int):
            h.addSpacing(a)
        elif isinstance(a, QVBoxLayout):
            h.addLayout(a, 1)
        else:
            h.addWidget(a)
    return h


def area(page):
    scroll = QScrollArea()
    scroll.setFrameShape(QFrame.NoFrame)
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    scroll.setWidget(page)
    return scroll


def apply_skin(theme: str = "light") -> str:
    """应用主题（dark=方舟黑黄 / light=明亮纸白）：整套 QSS + 调色板。返回生效主题名。"""
    key = _st.set_theme(theme)
    app = QApplication.instance()
    app.setStyle("Fusion")
    if key == "light":
        pal = app.style().standardPalette()
        rows = (
            (QPalette.Window, "#fafbfb"), (QPalette.Base, "#ffffff"),
            (QPalette.Text, _st.TEXT), (QPalette.AlternateBase, "#f1f4f5"),
            (QPalette.ToolTipBase, "#ffffff"), (QPalette.ToolTipText, _st.TEXT),
            (QPalette.Link, "#2e505e"), (QPalette.Button, "#f4f6f7"),
            (QPalette.ButtonText, _st.TEXT), (QPalette.WindowText, _st.TEXT),
            (QPalette.PlaceholderText, "#65737b"), (QPalette.Highlight, _st.ACCENT),
            (QPalette.HighlightedText, "#191b1e"),
        )
    else:
        pal = app.palette()
        rows = (
            (QPalette.Window, "#1b1e21"), (QPalette.Base, "#292d31"),
            (QPalette.Text, _st.TEXT), (QPalette.Button, "#2e3438"),
            (QPalette.ButtonText, _st.TEXT), (QPalette.WindowText, _st.TEXT),
            (QPalette.PlaceholderText, "#9ba4a9"), (QPalette.Highlight, _st.ACCENT),
            (QPalette.HighlightedText, "#191b1e"),
        )
    for role, color in rows:
        pal.setColor(role, QColor(color))
    app.setPalette(pal)
    app.setStyleSheet(_st.QSS)
    return key


class Thumb(QLabel):
    def __init__(self):
        super().__init__("执行后在这里查看最近一步的截图")
        self.setObjectName("small")
        self.image = None
        self.setAlignment(Qt.AlignCenter)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.setMinimumHeight(64)

    def set_image(self, path):
        self.image = path
        self.raw = QPixmap(path)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("点击打开原图")
        self.render_image()

    def reset(self):
        self.image = None
        self.setText("执行后在这里查看最近一步的截图")
        self.unsetCursor()
        self.setToolTip("")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.render_image()

    def render_image(self):
        if self.image and not self.raw.isNull():
            ratio = self.devicePixelRatioF()
            p = self.raw.scaled(self.size() * ratio, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            p.setDevicePixelRatio(ratio)
            self.setPixmap(p)

    def mousePressEvent(self, event):
        if self.image and event.button() == Qt.LeftButton:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.image)))


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self._selftest = "--selftest" in sys.argv
        self.agent = None
        self.last_ok = None
        self.last_run_dir = None
        self._shutting_down = False
        self.setWindowTitle("WebAssistant")
        self.setWindowIcon(QIcon(str(ASSETS / "app.ico")))
        self.setMinimumSize(800, 550)
        available = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1460, available.width() - 48), min(866, available.height() - 78))
        ensure_dirs()
        try:
            data = json.loads(SETTINGS.read_text(encoding="utf-8"))
            self.settings = data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            self.settings = {}
        self._theme = apply_skin("dark" if str(self.settings.get("theme", "light")).lower() == "dark" else "light")
        self._log_entries = []
        self.bookmarks = []
        self._upd_timer = QTimer(self)
        self._upd_timer.setInterval(300)
        self._upd_timer.timeout.connect(self._poll_update)
        self._upd_state = None
        self._edge_sync_running = False
        self._edge_state = None
        self._edge_ack = None
        self._edge_sync_timer = QTimer(self)
        self._edge_sync_timer.setInterval(500)
        self._edge_sync_timer.timeout.connect(self._poll_edge_sync)
        # 启动时把本机浏览器（Edge/Chrome）的 cookie / 历史同步进来：画像更真实，也省去反复登录
        self._cookie_sync = None
        try:
            from localcookies import sync as _sync_cookies
            self._cookie_sync = _sync_cookies(COOKIES)
        except Exception as exc:
            self._cookie_sync = {"error": str(exc)[:80]}
        self._history_sync = None
        try:
            from localcookies import sync_history as _sync_history
            self._history_sync = _sync_history(PROFILE / "EBWebView" / "Default" / "History")
        except Exception as exc:
            self._history_sync = {"error": str(exc)[:80]}
        self.split = QSplitter(Qt.Horizontal)
        self.split.setChildrenCollapsible(False)
        self.setCentralWidget(self.split)
        self.split.addWidget(self._build_browser())
        self.panel = self._build_panel()
        self.split.addWidget(self.panel)
        self.split.setStretchFactor(0, 1)
        self.split.setStretchFactor(1, 0)
        self.split.setHandleWidth(1)
        width = int(self.settings.get("sidebar", 398))
        self.split.setSizes([self.width() - width - 1, width])
        self._shortcuts = []
        for seq, slot in [
            ("Ctrl+L", self.focus_url),
            ("Ctrl+Return", self.start_run),
            ("Ctrl+Enter", self.start_run),
            ("F5", self.btn_refresh.click),
            ("Alt+Left", self.btn_back.click),
            ("Alt+Right", self.btn_forward.click),
            ("Alt+Home", self.go_home),
            ("Ctrl+B", self.toggle_panel),
            ("Ctrl+,", self.open_settings),
            ("F1", self.show_guide),
        ]:
            sc = QShortcut(QKeySequence(seq), self)
            sc.activated.connect(slot)
            self._shortcuts.append(sc)
        self.browser.ready.connect(self.engine_ready)
        self.browser.failed.connect(self.engine_error)
        self.browser.load_started.connect(self.load_started)
        self.browser.load_finished.connect(self.load_finished)
        self.browser.url_changed.connect(self.show_address)
        self.browser.title_changed.connect(self.page_title)
        self.browser.navigate(START_URL)
        self.setFocus(Qt.OtherFocusReason)
        QTimer.singleShot(900, self._startup_dialogs)
        QTimer.singleShot(2500, self._maybe_auto_update)

    # ---------------- 无边框窗口（自绘标题栏按钮 / 拖拽 / 圆角） ----------------

    def nativeEvent(self, eventType, message):
        """WM_NCCALCSIZE：把客户区扩到整个窗口（去掉系统标题栏，但保留系统缩放/阴影/圆角）。"""
        if sys.platform == "win32" and eventType == b"windows_generic_MSG":
            try:
                msg = ctypes.wintypes.MSG.from_address(int(message))
                if msg.message == 0x0084:                     # WM_NCHITTEST：自己做边缘缩放
                    if not self.isMaximized():
                        try:
                            x = ctypes.c_short(msg.lParam & 0xFFFF).value
                            y = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value
                            u = ctypes.windll.user32
                            u.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
                            r = _RECT()
                            u.GetWindowRect(msg.hWnd, ctypes.byref(r))
                            m = 7                     # 边缘热区（物理像素）
                            left = x < r.left + m
                            right = x >= r.right - m
                            top = y < r.top + m
                            bottom = y >= r.bottom - m
                            if top and left:
                                return True, 13   # HTTOPLEFT
                            if top and right:
                                return True, 14   # HTTOPRIGHT
                            if bottom and left:
                                return True, 16   # HTBOTTOMLEFT
                            if bottom and right:
                                return True, 17   # HTBOTTOMRIGHT
                            if left:
                                return True, 10   # HTLEFT
                            if right:
                                return True, 11   # HTRIGHT
                            if top:
                                return True, 12   # HTTOP
                            if bottom:
                                return True, 15   # HTBOTTOM
                        except Exception:
                            pass
                if msg.message == 0x0083 and msg.wParam:      # WM_NCCALCSIZE (TRUE)
                    hwnd = msg.hWnd
                    u = ctypes.windll.user32
                    u.IsZoomed.argtypes = [ctypes.c_void_p]
                    u.MonitorFromWindow.argtypes = [ctypes.c_void_p, ctypes.c_uint]
                    u.MonitorFromWindow.restype = ctypes.c_void_p
                    u.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
                    params = ctypes.cast(msg.lParam, ctypes.POINTER(_NCCALC)).contents
                    if u.IsZoomed(hwnd):
                        # 最大化时窗口矩形会比工作区大一圈（隐形边框），客户区要收回工作区
                        mon = u.MonitorFromWindow(hwnd, 2)     # MONITOR_DEFAULTTONEAREST
                        mi = _MONINFO()
                        mi.cbSize = ctypes.sizeof(_MONINFO)
                        u.GetMonitorInfoW(mon, ctypes.byref(mi))
                        params.rgrc[0] = mi.rcWork
                    # 非最大化：rgrc[0] 本身就是系统给的“新窗口矩形”，不动它 → 客户区 = 窗口矩形
                    return True, 0
            except Exception:
                pass
        return super().nativeEvent(eventType, message)

    def _win_button(self, text, tip, slot, obj_name="winBtn"):
        b = QToolButton()
        b.setObjectName(obj_name)
        b.setText(text)
        b.setToolTip(tip)
        b.setFixedSize(30, 24)
        b.setCursor(Qt.PointingHandCursor)
        b.setFocusPolicy(Qt.NoFocus)
        b.clicked.connect(slot)
        return b

    def _win_min(self):
        self.showMinimized()

    def _toggle_max(self):
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def _win_close(self):
        self.close()

    def _install_drag(self, *widgets):
        self._drag_targets = list(getattr(self, "_drag_targets", [])) + list(widgets)
        self._drag_off = None
        for w in widgets:
            if w is not None:
                w.installEventFilter(self)

    @staticmethod
    def _cursor_xy():
        pt = ctypes.wintypes.POINT()
        ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
        return pt.x, pt.y

    def eventFilter(self, obj, ev):
        if obj in getattr(self, "_drag_targets", ()):
            et = ev.type()
            if et == QEvent.MouseButtonDblClick and ev.button() == Qt.LeftButton:
                self._toggle_max()
                return True
            if et == QEvent.MouseButtonPress and ev.button() == Qt.LeftButton:
                if not self.isMaximized():
                    try:
                        hwnd = int(self.winId())
                        u = ctypes.windll.user32
                        u.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int,
                                                   ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
                        r = ctypes.wintypes.RECT()
                        u.GetWindowRect(hwnd, ctypes.byref(r))
                        cx, cy = self._cursor_xy()
                        self._drag_off = (cx - r.left, cy - r.top, hwnd)   # 物理像素偏移
                    except Exception:
                        self._drag_off = None
                return True
            if et == QEvent.MouseMove and (ev.buttons() & Qt.LeftButton):
                if self._drag_off is not None and not self.isMaximized():
                    try:
                        dx, dy, hwnd = self._drag_off
                        cx, cy = self._cursor_xy()
                        ctypes.windll.user32.SetWindowPos(hwnd, None, cx - dx, cy - dy, 0, 0,
                                                          0x0001 | 0x0004)   # NOSIZE | NOZORDER
                    except Exception:
                        pass
                return True
            if et == QEvent.MouseButtonRelease:
                self._drag_off = None
                return True
        return super().eventFilter(obj, ev)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.WindowStateChange and hasattr(self, "btn_win_max"):
            self.btn_win_max.setText("❐" if self.isMaximized() else "□")
            self.btn_win_max.setToolTip("还原" if self.isMaximized() else "最大化")

    def showEvent(self, event):
        super().showEvent(event)
        self._apply_titlebar()

    def _apply_titlebar(self):
        """标题栏跟随主题（Win11/10 2004+ 的 immersive dark mode）。"""
        if sys.platform == "win32" and QApplication.platformName() == "windows":
            try:
                fn = ctypes.windll.dwmapi.DwmSetWindowAttribute
                rows = ([(20, 1), (35, 0x1D1A17), (33, 2)] if getattr(self, "_theme", "dark") == "dark"
                        else [(20, 0), (35, 0xFFFFFF), (36, 0x25201A), (33, 2)])
                for attr, n in rows:
                    val = ctypes.c_int(n)
                    fn(int(self.winId()), attr, ctypes.byref(val), 4)
            except (OSError, AttributeError):
                pass

    def _toggle_theme(self):
        new = "light" if getattr(self, "_theme", "dark") == "dark" else "dark"
        self._theme = apply_skin(new)
        self._apply_titlebar()
        self._refresh_theme_icons()
        self._rerender_log()
        if hasattr(self, "btn_theme"):
            self.btn_theme.setToolTip("切换到明亮主题" if new == "dark" else "切换到暗色主题（方舟风）")
            self.btn_theme.setIcon(icon("sun" if new == "dark" else "moon", _st.ICON_TONE))
        self.append_log("主题切换为：" + ("明亮" if new == "light" else "暗色"), "dim")
        try:
            self.persist()
        except Exception:
            pass

    def _refresh_theme_icons(self):
        """换主题后把图标、logo 按新配色重画（QSS 覆盖不到的 QIcon / QPixmap）。"""
        try:
            for b in self.findChildren(QToolButton):
                g = b.property("glyph")
                if g and b is not getattr(self, "btn_theme", None):
                    b.setIcon(icon(g, _st.ICON_TONE if b.objectName() == "bare" else _st.BTN_TONE))
            for b in self.findChildren(QPushButton):
                g = b.property("glyph")
                if g:
                    b.setIcon(icon(g, _st.BTN_TONE))
            if hasattr(self, "brand_mark"):
                self.brand_mark.setPixmap(icon("mark").pixmap(QSize(25, 25), self.devicePixelRatioF()))
            if hasattr(self, "act_globe"):
                self.act_globe.setIcon(icon("globe", _st.ICON_TONE))
            if hasattr(self, "btn_go"):
                self.btn_go.setIcon(icon("forward", _st.BTN_TONE))
        except Exception:
            pass

    def _build_browser(self):
        left = QWidget()
        left.setMinimumWidth(373)
        outer = col(left)
        self.view = BrowserView(PROFILE)
        self.browser = self.view.browser
        bar = QWidget()
        bar.setObjectName("strip")
        bar.setFixedHeight(58)
        r = QHBoxLayout(bar)
        r.setContentsMargins(15, 0, 13, 0)
        r.setSpacing(3)
        self.btn_back = tool("back", "后退  Alt + ←", self.browser.back)
        self.btn_forward = tool("forward", "前进  Alt + →", self.browser.forward)
        self.btn_refresh = tool("refresh", "刷新  F5", self.browser.reload)
        self.btn_home = tool("home", "起始页  Alt + Home", self.go_home)
        for b in (self.btn_back, self.btn_forward, self.btn_refresh, self.btn_home):
            r.addWidget(b)
            b.setEnabled(False)
        self.url_edit = QLineEdit()
        self.url_edit.setObjectName("url")
        self.url_edit.setPlaceholderText("输入网址或搜索内容")
        self.url_edit.setAccessibleName("地址栏")
        self.url_edit.setFixedHeight(35)
        self.act_globe = self.url_edit.addAction(icon("globe", _st.ICON_TONE), QLineEdit.LeadingPosition)
        self.url_edit.returnPressed.connect(self.navigate)
        self.url_edit.setMinimumWidth(82)
        self.btn_go = self.url_edit.addAction(icon("forward", _st.BTN_TONE), QLineEdit.TrailingPosition)
        self.btn_go.setToolTip("前往")
        self.btn_go.triggered.connect(self.navigate)
        r.addSpacing(9)
        r.addWidget(self.url_edit, 1)
        r.addSpacing(6)
        self.btn_panel = tool("panel", "收起或展开任务面板  Ctrl + B", self.toggle_panel, 32, 19)
        r.addWidget(self.btn_panel)
        outer.addWidget(bar)
        outer.addWidget(self.view, 1)
        return left

    def focus_url(self):
        self.url_edit.setFocus()
        self.url_edit.selectAll()

    def toggle_panel(self):
        self.panel.setVisible(not self.panel.isVisible())

    def go_home(self):
        self.url_edit.clear()
        self.browser.navigate(START_URL)

    def navigate(self):
        try:
            dest = resolve(self.url_edit.text())
            self.url_edit.clearFocus()
            self.browser.navigate(dest)
        except Exception as exc:
            self.append_log(str(exc), "warn")

    def show_address(self, url):
        if not (self.url_edit.hasFocus() and self.url_edit.isModified()):
            self.url_edit.setText("" if is_start(url) else url)
            self.url_edit.setCursorPosition(0)

    def page_title(self, title):
        title = str(title or "").strip()
        self.url_edit.setToolTip(title[:180])
        self.setWindowTitle("WebAssistant · %s" % title[:40] if title and not is_start(self.browser.current_url())
                            else "WebAssistant")

    def engine_ready(self):
        for b in (self.btn_back, self.btn_forward, self.btn_refresh, self.btn_home):
            b.setEnabled(True)
        self.append_log("浏览器已就绪", "ok")

    def engine_error(self, reason):
        self.append_log("浏览器异常：" + reason, "err")
        self.hint("浏览器未就绪")

    def load_started(self):
        self.btn_refresh.setEnabled(False)
        if not self.busy():
            self.hint("正在加载网页…")

    def load_finished(self, ok):
        self.btn_refresh.setEnabled(True)
        if not self.busy():
            self.hint("就绪" if ok else "加载失败")
        if not ok:
            self.append_log("网页加载失败，请检查网址或网络。", "warn")
        elif not is_start(self.browser.current_url()):
            self.append_log(
                "已打开 " + (urlsplit(self.browser.current_url()).hostname or "本地页面"), "dim"
            )

    def _build_panel(self):
        panel = QWidget()
        panel.setObjectName("panel")
        panel.setMinimumWidth(346)
        panel.setMaximumWidth(580)
        outer = col(panel)
        top = QWidget()
        top.setObjectName("strip")
        top.setFixedHeight(58)
        t = QHBoxLayout(top)
        t.setContentsMargins(18, 0, 10, 0)
        t.setSpacing(5)
        self.brand_mark = QLabel()
        self.brand_mark.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.brand_mark.setPixmap(icon("mark").pixmap(QSize(25, 25), self.devicePixelRatioF()))
        t.addWidget(self.brand_mark)
        self.brand_text = label("WebAssistant", "brand")
        self.brand_text.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        t.addWidget(self.brand_text)
        t.addStretch()
        _dark_now = getattr(self, "_theme", "dark") == "dark"
        self.btn_theme = tool("sun" if _dark_now else "moon",
                              "切换到明亮主题" if _dark_now else "切换到暗色主题（方舟风）",
                              self._toggle_theme, 28, 17)
        t.addWidget(self.btn_theme)
        self.btn_help = tool("help", "使用说明  F1", self.show_guide, 28, 17)
        self.btn_settings = tool("settings", "设置  Ctrl + ,", self.open_settings, 28, 18)
        t.addWidget(self.btn_help)
        t.addWidget(self.btn_settings)
        self.btn_win_min = self._win_button("—", "最小化", self._win_min)
        self.btn_win_max = self._win_button("□", "最大化", self._toggle_max)
        self.btn_win_close = self._win_button("✕", "关闭", self._win_close, "winClose")
        for b in (self.btn_win_min, self.btn_win_max, self.btn_win_close):
            t.addWidget(b)
        self._title_strip = top
        self._install_drag(top, self.brand_mark, self.brand_text)
        outer.addWidget(top)
        outer.addWidget(self._bookmark_bar())
        self.pages = QStackedWidget()
        outer.addWidget(self.pages, 1)
        self.pages.addWidget(self._task_page())
        self.pages.addWidget(self._settings_page())
        self._load_settings()
        self._count()
        self.update_budget()
        self.model_name()
        return panel

    def _task_page(self):
        shell = QWidget()
        shell.setObjectName("surface")
        layout = col(shell)
        page = QWidget()
        page.setObjectName("taskPage")
        self.task_scroll = area(page)
        layout.addWidget(self.task_scroll, 1)
        stack = col(page)
        zone = QWidget()
        v = col(zone, (23, 22, 23, 20))
        stack.addWidget(zone)
        self.combo_profile = Combo()
        self.combo_profile.setAccessibleName("配置方案")
        self.combo_profile.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.combo_profile.setFixedWidth(125)
        self.combo_profile.currentIndexChanged.connect(self._on_profile_changed)
        self.more = tool("dots", "管理任务方案", self.profile_menu, 27, 17)
        title = label("任务面板", "heading")
        v.addLayout(row(title, None, self.combo_profile, self.more, gap=5))
        v.addSpacing(22)
        self.task_count = label("0 字", "counter")
        v.addLayout(row(label("任务指令", "section"), None, self.task_count))
        v.addSpacing(9)
        self.task_edit = TaskText()
        self.task_edit.setAccessibleName("任务指令")
        self.task_edit.setPlaceholderText(
            "描述要在当前网页完成的任务，例如：\n提取文章要点，整理成三条摘要。"
        )
        self.task_edit.textChanged.connect(self._count)
        v.addWidget(self.task_edit)
        v.addSpacing(16)
        self.combo_mode = Combo(MODES)
        self.combo_mode.setAccessibleName("识别模式")
        self.spin_steps = Number(1, 300, 20, " 步")
        self.spin_steps.setAccessibleName("步数上限")
        self.spin_steps.valueChanged.connect(self.update_budget)
        a = col(space=8)
        a.addWidget(label("识别模式"))
        a.addWidget(self.combo_mode)
        b = col(space=8)
        b.addWidget(label("步数上限"))
        b.addWidget(self.spin_steps)
        v.addLayout(row(a, b, gap=13))
        v.addSpacing(13)
        self.chk_confirm = Check("点击和输入前确认")
        self.chk_confirm.setToolTip("每次点击或输入前先征得你的确认")
        self.more_run = button("执行设置", self.execution_settings, "sliders")
        v.addLayout(row(self.chk_confirm, None, self.more_run, gap=4))
        v.addSpacing(15)
        self.buttons = QStackedWidget()
        self.buttons.setFixedHeight(50)
        self.btn_start = Launch()
        self.btn_start.clicked.connect(self.start_run)
        self.buttons.addWidget(self.btn_start)
        self.btn_stop = button("停止执行", self.stop_run, "square", "stop", 50)
        self.buttons.addWidget(self.btn_stop)
        v.addWidget(self.buttons)
        v.addSpacing(17)
        self.status_label = label("就绪", "status")
        self.status_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.step_label = label("00 / 20", "steps")
        self.step_label.setToolTip("已执行步数 / 步数上限")
        self.indicator = QFrame()
        self.indicator.setFixedSize(7, 7)
        self.indicator.setObjectName("led")
        v.addLayout(
            row(self.indicator, (self.status_label, 1), label("步数", "small"), self.step_label, gap=8)
        )
        v.addSpacing(10)
        self.step_bar = self.progress(3)
        v.addWidget(self.step_bar)
        self.wait_area = QWidget()
        wait = col(self.wait_area, (0, 9, 0, 0), 6)
        self.wait_label = label("", "wait")
        wait.addWidget(self.wait_label)
        self.wait_bar = self.progress(3)
        wait.addWidget(self.wait_bar)
        self.wait_area.hide()
        v.addWidget(self.wait_area)
        stack.addWidget(rule())
        stack.addWidget(self._feed(), 1)
        foot = QWidget()
        foot.setObjectName("footer")
        foot.setFixedHeight(46)
        f = QHBoxLayout(foot)
        f.setContentsMargins(16, 0, 15, 0)
        f.setSpacing(4)
        self.model_label = button("", self.open_settings, "chip", "bottomLink")
        self.model_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.btn_open_dir = button("运行目录", self.open_run_dir, "folder", "bottomLink")
        f.addWidget(self.model_label, 1)
        f.addSpacing(10)
        f.addWidget(self.btn_open_dir)
        layout.addWidget(foot)
        return shell

    def progress(self, h):
        w = QProgressBar()
        w.setRange(0, 1000)
        w.setValue(0)
        w.setFixedHeight(h)
        w.setTextVisible(False)
        return w

    def _feed(self):
        feed = QWidget()
        feed.setObjectName("feed")
        feed.setMinimumHeight(143)
        v = col(feed, (23, 10, 19, 14), 10)
        self.tab_log = button("运行日志", lambda: self.monitor.setCurrentIndex(0), name="tab", h=36)
        self.tab_preview = button("步骤截图", lambda: self.monitor.setCurrentIndex(1), name="tab", h=36)
        self.tabs = QButtonGroup(self)
        for b in (self.tab_log, self.tab_preview):
            b.setCheckable(True)
            self.tabs.addButton(b)
        self.tab_log.setChecked(True)
        self.clear_log = button("清空", self.clear_feed)
        v.addLayout(row(self.tab_log, 14, self.tab_preview, None, self.clear_log, gap=4))
        self.monitor = QStackedWidget()
        self.monitor.currentChanged.connect(lambda i: self.clear_log.setVisible(i == 0))
        self.log_view = QTextEdit()
        self.log_view.setObjectName("logView")
        self.log_view.setReadOnly(True)
        self.log_view.setMinimumHeight(60)
        self.log_view.setWordWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        self.log_view.document().setDocumentMargin(0)
        self.log_view.document().setMaximumBlockCount(1500)
        self.log_view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.log_view.setPlaceholderText("暂无运行记录")
        bar = self.log_view.verticalScrollBar()
        bar.rangeChanged.connect(lambda *_: bar.setValue(bar.maximum()) if self._follow_log else None)
        self._follow_log = True
        self.thumb = Thumb()
        self.monitor.addWidget(self.log_view)
        self.monitor.addWidget(self.thumb)
        v.addWidget(self.monitor, 1)
        return feed

    def _settings_page(self):
        host = QWidget()
        host.setObjectName("surface")
        outside = col(host)
        page = QWidget()
        page.setObjectName("configPage")
        self.config_scroll = area(page)
        outside.addWidget(self.config_scroll, 1)
        l = col(page, (23, 17, 23, 18))
        self.btn_return = tool("back", "返回任务面板", self.return_to_task)
        l.addLayout(row(self.btn_return, label("设置", "heading"), None))
        l.addSpacing(21)
        l.addLayout(row(label("模型服务", "section"), None, label("MODEL", "micro")))
        l.addSpacing(15)

        def form(name, widget):
            widget.setAccessibleName(name)
            widget.setFixedHeight(36)
            lab = label(name)
            lab.setFixedWidth(68)
            l.addLayout(row(lab, (widget, 1), gap=7))
            l.addSpacing(11)

        self.combo_provider = Combo([(p[0], p[1]) for p in PROVIDERS])
        form("服务商", self.combo_provider)
        self.base_edit = QLineEdit()
        form("接口地址", self.base_edit)
        self.model_edit = QLineEdit()
        form("模型名称", self.model_edit)
        self.key_edit = QLineEdit()
        self.key_edit.setEchoMode(QLineEdit.Password)
        form("API Key", self.key_edit)
        self.key_hint = label("密钥仅在本次打开期间有效。", "small")
        self.key_hint.setWordWrap(True)
        l.addWidget(self.key_hint)
        self.combo_provider.currentIndexChanged.connect(self.provider_changed)
        self.model_edit.textChanged.connect(self.model_name)
        l.addSpacing(21)
        l.addWidget(rule())
        l.addSpacing(19)
        self.timing_title = label("执行设置", "section")
        l.addLayout(row(self.timing_title, None, label("EXECUTION", "micro")))
        l.addSpacing(14)
        self.combo_think = Combo([("自动选择", "auto"), ("始终开启", "on"), ("始终关闭", "off")])
        form("深度思考", self.combo_think)
        self.spin_replay = Number(0, 6, 2, " 张")
        form("回放截图", self.spin_replay)
        self.spin_delay = Number(200, 6000, 900, " ms", 100)
        form("动作间隔", self.spin_delay)
        self.chk_auto_wait = Check("由模型决定等待时长", True)
        self.chk_auto_wait.toggled.connect(self.spin_delay.setDisabled)
        self.spin_delay.setDisabled(True)
        l.addWidget(self.chk_auto_wait)
        l.addSpacing(6)
        self.chk_keep_controls = Check("保持视频控制栏可见")
        self.chk_keep_controls.toggled.connect(self.browser.set_keep_controls)
        l.addWidget(self.chk_keep_controls)
        l.addSpacing(18)
        l.addWidget(rule())
        l.addSpacing(16)
        l.addLayout(row(label("本地数据", "section"), None, label("STORAGE", "micro")))
        l.addSpacing(8)
        self.data_path = label("", "small")
        self.data_path.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.data_path.setToolTip(str(HOME))
        self.data_path.setText("设置、浏览器数据和运行记录")
        l.addWidget(self.data_path)
        l.addSpacing(8)
        l.addLayout(
            row(
                button("打开目录", lambda: self.open_folder(HOME), "folder"),
                button("更改位置", self.change_directory),
                None,
            )
        )
        l.addSpacing(18)
        l.addWidget(rule())
        l.addSpacing(16)
        l.addLayout(row(label("浏览器登录同步", "section"), None, label("LOGIN", "micro")))
        l.addSpacing(8)
        tip = label(
            "一键从 Edge 同步 cookie：会临时关闭 Edge 的 App-Bound 加密并自动打开 Edge，"
            "让你确认登录后点「读完了」，程序读出 cookie 并合并，最后自动还原策略。\n"
            "该功能可能不稳定，如遇浏览器插件异常请停用。",
            "small",
        )
        tip.setWordWrap(True)
        l.addWidget(tip)
        l.addSpacing(10)
        self.btn_sync = button("从 Edge 同步登录", self._sync_from_edge, "globe")
        l.addLayout(row(self.btn_sync, None))
        l.addSpacing(18)
        l.addWidget(rule())
        l.addSpacing(16)
        l.addLayout(row(label("软件更新", "section"), None, label("UPDATE", "micro")))
        l.addSpacing(14)
        self.combo_channel = Combo([("xget 加速（默认）", "xget"), ("GitHub 直连", "github")])
        form("更新渠道", self.combo_channel)
        self.chk_update = Check("启动时自动检查更新", True)
        l.addWidget(self.chk_update)
        l.addSpacing(10)
        self.btn_update = button("检查更新", self._check_update_clicked, "refresh")
        l.addLayout(row(self.btn_update, None))
        l.addStretch()
        bottom = QWidget()
        b = col(bottom, (23, 13, 23, 17))
        self.save_btn = button("保存并返回", self.return_to_task, name="apply", h=42)
        b.addWidget(self.save_btn)
        outside.addWidget(bottom)
        return host

    def open_settings(self):
        if hasattr(self, "panel"):
            self.panel.show()
        if self.busy():
            self.append_log("请先停止执行，再修改设置。", "warn")
            return
        self.pages.setCurrentIndex(1)
        self.config_scroll.verticalScrollBar().setValue(0)
        self.btn_settings.setVisible(False)

    def execution_settings(self):
        self.open_settings()
        QTimer.singleShot(0, lambda: self.config_scroll.ensureWidgetVisible(self.spin_delay, 15, 70))

    def return_to_task(self):
        self.pages.setCurrentIndex(0)
        self.btn_settings.show()
        self.model_name()
        if not self._selftest:
            self.persist()

    def _bookmark_bar(self):
        bar = QWidget()
        bar.setObjectName("bmBar")
        bar.setFixedHeight(40)
        h = QHBoxLayout(bar)
        h.setContentsMargins(16, 3, 14, 3)
        h.setSpacing(6)
        self.bm_scroll = QScrollArea()
        self.bm_scroll.setObjectName("bmScroll")
        self.bm_scroll.setFrameShape(QFrame.NoFrame)
        self.bm_scroll.setWidgetResizable(True)
        self.bm_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.bm_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.bm_inner = QWidget()
        self.bm_inner.setObjectName("bmInner")
        self.bm_layout = QHBoxLayout(self.bm_inner)
        self.bm_layout.setContentsMargins(0, 0, 0, 0)
        self.bm_layout.setSpacing(6)
        self.bm_layout.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.bm_scroll.setWidget(self.bm_inner)
        h.addWidget(self.bm_scroll, 1)
        self.btn_bm_add = QPushButton("＋ 收藏")
        self.btn_bm_add.setObjectName("bmAdd")
        self.btn_bm_add.setToolTip("把当前网页或任意网址加入收藏")
        self.btn_bm_add.setCursor(Qt.PointingHandCursor)
        self.btn_bm_add.clicked.connect(self._add_bookmark)
        h.addWidget(self.btn_bm_add)
        return bar

    def _refresh_bookmarks(self):
        lay = getattr(self, "bm_layout", None)
        if lay is None:
            return
        while lay.count():
            item = lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        for b in getattr(self, "bookmarks", []):
            url = b.get("url") or ""
            name = b.get("name") or url
            if not url:
                continue
            btn = QPushButton(name[:24])
            btn.setObjectName("bmChip")
            btn.setToolTip(url)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setContextMenuPolicy(Qt.CustomContextMenu)
            btn.clicked.connect(lambda _=False, _u=url, _n=name: self._open_bookmark(_u, _n))
            btn.customContextMenuRequested.connect(
                lambda pos, _b=btn, _u=url, _n=name: self._bookmark_menu(_u, _n, _b, pos))
            lay.addWidget(btn)
        lay.addStretch(1)

    def _open_bookmark(self, url, name=""):
        try:
            self.browser.navigate(url)
            self.append_log("打开收藏：%s" % (name or url), "info")
        except Exception as exc:
            self.append_log("打开收藏失败：%s" % exc, "warn")

    def _bookmark_menu(self, url, name, btn, pos):
        menu = QMenu(self)
        menu.addAction("打开", lambda: self._open_bookmark(url, name))
        menu.addAction("删除收藏「%s」" % name, lambda: self._del_bookmark(url, name))
        menu.exec(btn.mapToGlobal(pos))

    def _del_bookmark(self, url, name):
        self.bookmarks = [b for b in getattr(self, "bookmarks", []) if b.get("url") != url]
        self._refresh_bookmarks()
        self.append_log("已删除收藏：%s" % name, "dim")
        try:
            self.persist()
        except Exception:
            pass

    def _add_bookmark(self):
        cur = ""
        try:
            c = self.browser.current_url()
            if c and c.startswith(("http://", "https://")) and not is_start(c):
                cur = c
        except Exception:
            pass
        dlg = QDialog(self)
        dlg.setWindowTitle("添加网页收藏")
        dlg.setMinimumWidth(400)
        v = col(dlg, (22, 18, 22, 16), 8)
        v.addWidget(label("名称", "section"))
        name_edit = QLineEdit()
        name_edit.setFixedHeight(36)
        name_edit.setPlaceholderText("例如：智慧树（留空则用域名）")
        v.addWidget(name_edit)
        v.addSpacing(4)
        v.addWidget(label("网址", "section"))
        url_edit = QLineEdit()
        url_edit.setFixedHeight(36)
        url_edit.setPlaceholderText("https://example.com")
        url_edit.setText(cur)
        v.addWidget(url_edit)
        hint = label("保存后收藏栏会出现对应按钮，点一下就直接打开这个网页；右键按钮可删除。", "small")
        hint.setWordWrap(True)
        v.addSpacing(2)
        v.addWidget(hint)
        v.addSpacing(6)
        v.addLayout(row(None, button("取消", dlg.reject), button("保存", dlg.accept, name="apply", h=34), gap=8))
        url_edit.setFocus()
        if dlg.exec() != QDialog.Accepted:
            return
        url = normalize_bookmark_url(url_edit.text())
        if not url:
            QMessageBox.information(self, "添加网页收藏",
                                    "网址填写有误：请填 https:// 开头的完整地址，或像 example.com 这样的域名。")
            return
        name = name_edit.text().strip()[:24] or (urlsplit(url).hostname or url)[:24]
        self.bookmarks = [b for b in self.bookmarks if b.get("url") != url]
        self.bookmarks.append({"name": name, "url": url})
        self._refresh_bookmarks()
        self.append_log("已添加网页收藏：%s（%s）" % (name, url), "ok")
        try:
            self.persist()
        except Exception:
            pass

    def _load_settings(self):
        s = self.settings
        idx = self.combo_provider.findData(s.get("provider", "deepseek"))
        with QSignalBlocker(self.combo_provider):
            self.combo_provider.setCurrentIndex(max(0, idx))
        self.provider_changed()
        self.base_edit.setText(s.get("base_url") or self.base_edit.text())
        self.model_edit.setText(s.get("model") or self.model_edit.text())
        self.profiles = s.get("profiles") or {"默认方案": {}}
        self.active_profile = s.get("active_profile")
        if self.active_profile not in self.profiles:
            self.active_profile = next(iter(self.profiles))
        self._refresh_profiles()
        self._restore(self.profiles[self.active_profile])
        with QSignalBlocker(self.combo_channel):
            i = self.combo_channel.findData(s.get("update_channel", "xget"))
            self.combo_channel.setCurrentIndex(max(0, i))
        self.chk_update.setChecked(bool(s.get("update_check", True)))
        bms = s.get("bookmarks")
        if isinstance(bms, list):
            self.bookmarks = [b for b in bms if isinstance(b, dict) and b.get("url")]
        else:
            self.bookmarks = [dict(b) for b in DEFAULT_BOOKMARKS]
        self._refresh_bookmarks()

    def provider_changed(self, *_):
        name, code, url, env, model = PROVIDERS[self.combo_provider.currentIndex()]
        self.base_edit.setText(url)
        self.model_edit.setText(model)
        self.key_edit.clear()
        self.base_edit.setReadOnly(code != "custom")
        self.base_edit.setCursorPosition(0)
        self.base_edit.setToolTip(
            "选择自定义服务商后可修改地址" if code != "custom" else "兼容 OpenAI 的接口根地址"
        )
        self.key_edit.setPlaceholderText("本次使用，不保存到磁盘")
        self.key_hint.setText(
            ("留空使用系统环境变量 " + env + "。") if env else "自定义接口请单独填写密钥。"
        )

    def model_name(self, *_):
        text = self.model_edit.text().strip() or "选择模型"
        self.model_label.setText(self.model_label.fontMetrics().elidedText(text, Qt.ElideRight, 148))
        self.model_label.setToolTip("模型服务 · " + text)

    def _snapshot(self):
        return dict(
            task=self.task_edit.toPlainText(),
            vision_mode_v2=self.combo_mode.currentData(),
            max_steps=self.spin_steps.value(),
            auto_wait=self.chk_auto_wait.isChecked(),
            step_delay_ms=self.spin_delay.value(),
            thinking=self.combo_think.currentData(),
            replay_images=self.spin_replay.value(),
            confirm_each=self.chk_confirm.isChecked(),
            keep_controls=self.chk_keep_controls.isChecked(),
        )

    def _restore(self, data):
        self.task_edit.setPlainText(data.get("task", ""))
        self.task_edit.fit()
        self.combo_mode.setCurrentIndex(
            max(0, self.combo_mode.findData(data.get("vision_mode_v2", "hybrid")))
        )
        self.combo_think.setCurrentIndex(max(0, self.combo_think.findData(data.get("thinking", "auto"))))
        self.spin_steps.setValue(int(data.get("max_steps", 20)))
        self.spin_replay.setValue(int(data.get("replay_images", 2)))
        self.spin_delay.setValue(int(data.get("step_delay_ms", 900)))
        self.chk_auto_wait.setChecked(bool(data.get("auto_wait", True)))
        self.chk_confirm.setChecked(bool(data.get("confirm_each", False)))
        self.chk_keep_controls.setChecked(bool(data.get("keep_controls", False)))
        self.update_budget()
        self._count()

    def persist(self):
        self.profiles[self.active_profile] = self._snapshot()
        self.settings = {
            "profiles": self.profiles,
            "active_profile": self.active_profile,
            "provider": self.combo_provider.currentData(),
            "base_url": self.base_edit.text().strip(),
            "model": self.model_edit.text().strip(),
            "sidebar": self.panel.width() if hasattr(self, "panel") else 398,
            "update_channel": self.combo_channel.currentData() or "xget",
            "update_check": self.chk_update.isChecked(),
            "theme": getattr(self, "_theme", "dark"),
            "bookmarks": [dict(b) for b in getattr(self, "bookmarks", [])],
        }
        try:
            f = SETTINGS.with_suffix(".tmp")
            f.write_text(json.dumps(self.settings, ensure_ascii=False, indent=2), encoding="utf-8")
            f.replace(SETTINGS)
        except OSError as e:
            self.append_log("设置保存失败：" + str(e), "warn")

    def profile_menu(self):
        menu = QMenu(self)
        menu.addAction("新建方案…", self._profile_new)
        menu.addAction("删除当前方案…", self._profile_del).setEnabled(len(self.profiles) > 1)
        menu.exec(self.more.mapToGlobal(QPoint(0, self.more.height())))

    def _on_profile_changed(self, _idx):
        if getattr(self, "_prof_busy", False):
            return
        name = self.combo_profile.currentData()
        if not name or name == self.active_profile:
            return
        self.profiles[self.active_profile] = self._snapshot()  # 先把旧方案存下来
        self.active_profile = name
        self._prof_busy = True
        try:
            self._restore(self.profiles.get(name) or {})
        finally:
            self._prof_busy = False
        self.append_log("已切换配置方案：%s" % name, "info")

    def _profile_new(self):
        name, ok = QInputDialog.getText(self, "新建配置方案", "方案名称：")
        name = (name or "").strip()
        if not ok or not name:
            return
        self.profiles[self.active_profile] = self._snapshot()
        if name in self.profiles:
            self.append_log("该方案名称已存在。", "warn")
            return
        self.profiles[name] = self._snapshot()
        self.active_profile = name
        self._refresh_profiles()
        self.append_log("已新建配置方案：%s" % name, "ok")

    def _profile_del(self):
        if len(self.profiles) <= 1:
            self.append_log("至少保留一个配置方案", "warn")
            return
        name = self.active_profile
        from PySide6.QtWidgets import QMessageBox

        if QMessageBox.question(self, "删除方案", "确定删除配置方案「%s」？" % name) != QMessageBox.Yes:
            return
        self.profiles.pop(name, None)
        self.active_profile = next(iter(self.profiles))
        self._refresh_profiles()
        self._prof_busy = True
        try:
            self._restore(self.profiles[self.active_profile])
        finally:
            self._prof_busy = False
        self.append_log("已删除配置方案：%s" % name, "warn")

    def _refresh_profiles(self):
        self._prof_busy = True
        try:
            self.combo_profile.clear()
            for n in self.profiles:
                self.combo_profile.addItem(n, n)
            i = self.combo_profile.findData(self.active_profile)
            if i >= 0:
                self.combo_profile.setCurrentIndex(i)
        finally:
            self._prof_busy = False

    def update_budget(self, *_):
        if not hasattr(self, "step_label") or self.busy():
            return
        self.step_label.setText("00 / %02d" % self.spin_steps.value())
        self.step_bar.setValue(0)

    def _count(self):
        count = len(self.task_edit.toPlainText())
        self.task_count.setText(f"{count} 字")
        state(self.task_count, "longText", count > 1500)
        self.task_count.setToolTip("长任务会消耗更多上下文" if count > 1500 else "当前字数")

    def busy(self):
        return bool(self.agent and self.agent.running)

    def hint(self, text, active=False):
        self.status_label.setToolTip(text)
        self.status_label.setText(
            self.status_label.fontMetrics().elidedText(
                text, Qt.ElideRight, max(155, self.status_label.width() - 3)
            )
        )
        state(self.status_label, "active", active)
        state(self.indicator, "active", active)

    def clear_feed(self):
        self.log_view.clear()

    def append_log(self, text, level="info"):
        ts = time.strftime("%H:%M:%S")
        if not hasattr(self, "_log_entries"):
            self._log_entries = []
        self._log_entries.append((ts, str(text), level))
        if len(self._log_entries) > 1500:
            self._log_entries = self._log_entries[-1200:]
        self._append_log_line(ts, str(text), level)
        if self.last_run_dir:
            try:
                with (self.last_run_dir / "agent.log").open("a", encoding="utf-8") as log:
                    log.write(f"{ts} [{level}] {text}\n")
            except OSError:
                pass

    def _append_log_line(self, ts, text, level):
        view = self.log_view
        bar = view.verticalScrollBar()
        self._follow_log = bar.maximum() - bar.value() <= 6
        cursor = QTextCursor(view.document())
        cursor.movePosition(QTextCursor.End)
        if not view.document().isEmpty():
            cursor.insertBlock()
        bf = QTextBlockFormat()
        bf.setBottomMargin(8)
        cursor.setBlockFormat(bf)
        stamp = QTextCharFormat()
        font = QFont("Consolas")
        font.setPixelSize(12)
        stamp.setFont(font)
        stamp.setForeground(QColor("#929da3" if getattr(self, "_theme", "dark") == "dark" else "#54636b"))
        cursor.insertText(ts + "   ", stamp)
        msg = QTextCharFormat()
        msg.setForeground(QColor(LOG_COLORS.get(level, LIGHT)))
        cursor.insertText(str(text), msg)
        if self._follow_log:
            bar.setValue(bar.maximum())

    def _rerender_log(self):
        """换主题后按新配色重画已有日志。"""
        try:
            self.log_view.clear()
            for ts, text, level in list(getattr(self, "_log_entries", [])):
                self._append_log_line(ts, text, level)
        except Exception:
            pass

    def open_folder(self, path):
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            self.append_log("无法打开目录：" + str(path), "warn")

    def open_run_dir(self):
        self.open_folder(self.last_run_dir or RUNS)

    def change_directory(self):
        if os.environ.get("WEBASSISTANT_DATA_DIR") or os.environ.get("WEBPILOT_DATA_DIR"):
            QMessageBox.information(self, "数据目录", "已通过环境变量指定数据目录，界面里改不了。")
            return
        path = QFileDialog.getExistingDirectory(self, "选择空文件夹", str(HOME))
        if not path:
            return
        try:
            dest = Path(path).resolve()
            if dest == HOME:
                return
            if any(dest.iterdir()):
                QMessageBox.warning(self, "数据目录", "请选空文件夹，以免覆盖其他程序的数据。")
                return
            if (
                QMessageBox.question(
                    self,
                    "数据目录",
                    "下次启动时改用新目录，并复制当前设置？原有记录和浏览器数据保留在原处。",
                )
                != QMessageBox.Yes
            ):
                return
            self.persist()
            (dest / "settings.json").write_bytes(SETTINGS.read_bytes())
            CONFIG_FILE.write_text(str(dest), encoding="utf-8")
            QMessageBox.information(self, "数据目录", "已保存，重启后生效。")
        except OSError as exc:
            QMessageBox.warning(self, "无法更改", str(exc))

    def show_guide(self):
        guide = QDialog(self)
        guide.setWindowTitle("WebPilot · 使用说明")
        guide.resize(528, 454)
        v = col(guide, (22, 20, 22, 20), 16)
        v.addWidget(label("快速上手", "heading"))
        desc = QTextBrowser()
        desc.setHtml(
            "<h3>01　打开网页</h3><p>在左侧输入网址或搜索内容。需要登录时，请直接在网页上登录。按 Ctrl + L 可选中地址栏。</p>"
            "<h3>02　配置模型</h3><p>点齿轮选择服务商、模型，按需填写 API Key。密钥只在本次启动期间使用，不写入方案。运行时会将当前页面的截图、文字和任务指令交给所选模型，请勿在敏感页面执行。</p>"
            "<h3>03　执行任务</h3><p>在任务面板描述目标。按 Ctrl + Enter 开始，点停止执行可中止。重要操作建议勾选确认。日志和步骤截图保存在运行目录。</p>"
            "<p>Ctrl + B 可收起或展开面板。切换配置方案可保留多组任务和执行设置。</p>"
        )
        v.addWidget(desc, 1)
        v.addLayout(
            row(
                button("打开完整说明", self.open_doc, "book"),
                None,
                button("关闭", guide.accept, name="apply", h=35),
            )
        )
        guide.exec()

    def open_doc(self):
        for path in (APP_DIR / "使用说明.txt", APP_DIR.parent / "使用说明.txt"):
            if path.exists():
                self.open_folder(path)
                return
        QMessageBox.information(self, "使用说明", "说明文件不在程序目录中。")

    # ---------------- 启动弹窗 / 更新公告 / 自动更新 / Edge 同步 ----------------

    def _startup_dialogs(self):
        self.maybe_show_whats_new()
        self._report_local_sync()

    def _report_local_sync(self):
        try:
            cs = self._cookie_sync or {}
            if cs.get("error"):
                self.append_log("同步本机 cookie 失败：%s" % cs["error"], "dim")
            elif cs.get("locked"):
                self.append_log("本机浏览器（Edge/Chrome）正在运行，cookie 库被锁；关掉再开可自动同步", "warn")
            elif cs.get("added"):
                self.append_log("已从本机浏览器同步 %d 条 cookie（只补缺，不覆盖已有）" % cs["added"], "ok")
            hs = self._history_sync or {}
            if hs.get("added_urls"):
                self.append_log("已同步浏览历史 %d 条 URL / %d 次访问" % (
                    hs["added_urls"], hs.get("added_visits") or 0), "ok")
        except Exception:
            pass

    def maybe_show_whats_new(self):
        if self._selftest:
            return
        try:
            seen = SEEN_VERSION_MARK.read_text(encoding="utf-8").strip() if SEEN_VERSION_MARK.exists() else ""
        except Exception:
            seen = ""
        if seen == APP_VERSION:
            return
        box = QMessageBox(self)
        box.setWindowTitle("更新公告 · v%s" % APP_VERSION)
        box.setIcon(QMessageBox.Information)
        box.setText("WebAssistant 已更新到 v%s" % APP_VERSION if seen else "欢迎使用 WebAssistant v%s" % APP_VERSION)
        box.setInformativeText(WHATS_NEW_TEXT)
        box.setStandardButtons(QMessageBox.Ok)
        box.button(QMessageBox.Ok).setText("知道了")
        box.exec()
        try:
            SEEN_VERSION_MARK.write_text(APP_VERSION, encoding="utf-8")
        except Exception:
            pass
        self.append_log("更新公告 v%s 已确认" % APP_VERSION, "dim")

    def _maybe_auto_update(self):
        try:
            if self.chk_update.isChecked() and not getattr(self, "_selftest", False):
                self._check_update(manual=False)
        except Exception:
            pass

    def _check_update_clicked(self):
        self._check_update(manual=True)

    def _check_update(self, manual: bool = False):
        if self._upd_state and self._upd_state.get("busy"):
            return
        import updater
        self._upd_state = {
            "busy": True, "stage": "check", "manual": manual,
            "channel": self.combo_channel.currentData() or "xget",
            "info": None, "file": None, "done": 0, "total": 0, "error": "",
        }
        if manual:
            self.append_log("正在检查更新（渠道：%s）…" % self._upd_state["channel"], "dim")
            self.btn_update.setText("检查中…")
        st = self._upd_state

        def job():
            try:
                res = updater.check_latest()
                st["info"] = res
                if not res.get("ok"):
                    st.update(stage="check_err", error=res.get("error") or "查询失败", busy=False)
                    return
                st["newer"] = updater.ver_tuple(res.get("version", "0")) > updater.ver_tuple(updater.APP_VERSION)
                st["stage"] = "checked"
            except Exception as exc:
                st.update(stage="check_err", error=str(exc)[:120])
            st["busy"] = False

        threading.Thread(target=job, daemon=True).start()
        self._upd_timer.start()

    def _poll_update(self):
        st = self._upd_state
        if not st:
            self._upd_timer.stop()
            return
        stage = st.get("stage")
        if stage == "check":
            return
        if stage == "check_err":
            self._upd_timer.stop()
            self._upd_state = None
            self.btn_update.setText("检查更新")
            self.append_log("检查更新失败：%s" % st.get("error"), "dim")
            if st.get("manual"):
                QMessageBox.information(self, "检查更新", "检查更新失败：%s" % st.get("error"))
            return
        if stage == "checked":
            self._upd_timer.stop()
            if not st.get("newer"):
                self._upd_state = None
                self.btn_update.setText("检查更新")
                if st.get("manual"):
                    self.append_log("已是最新版本 v%s" % APP_VERSION, "ok")
                    QMessageBox.information(self, "检查更新", "已是最新版本 v%s。" % APP_VERSION)
                return
            ver = st["info"].get("version")
            self.append_log("发现新版本 v%s（当前 v%s）" % (ver, APP_VERSION), "ok")
            if QMessageBox.question(
                self, "发现新版本",
                "发现新版本 v%s（当前 v%s）。\n\n是否下载更新？" % (ver, APP_VERSION),
                QMessageBox.Yes | QMessageBox.No,
            ) != QMessageBox.Yes:
                self._upd_state = None
                self.btn_update.setText("检查更新")
                return
            self._download_update()
            self._upd_timer.start()
            return
        if stage == "downloading":
            done, total = st.get("done", 0), st.get("total", 0)
            if total:
                self.btn_update.setText("下载 %d%%" % (done * 100 // total))
            return
        if stage == "dl_err":
            self._upd_timer.stop()
            self._upd_state = None
            self.btn_update.setText("检查更新")
            self.append_log("下载更新失败：%s" % st.get("error"), "warn")
            QMessageBox.information(self, "检查更新", "下载更新失败：%s" % st.get("error"))
            return
        if stage == "downloaded":
            self._upd_timer.stop()
            self.btn_update.setText("检查更新")
            if QMessageBox.question(
                self, "更新已下载", "新版本已下载完成。\n\n是否立即重启并更新？",
                QMessageBox.Yes | QMessageBox.No,
            ) != QMessageBox.Yes:
                self._upd_state = None
                return
            import updater
            try:
                new_dir = updater.prepare(Path(st["file"]))
                updater.spawn_apply(new_dir, updater.install_dir())
                self.append_log("已启动更新程序，正在重启…", "ok")
            except Exception as exc:
                self._upd_state = None
                self.append_log("应用更新失败：%s" % exc, "warn")
                return
            self._upd_state = None
            QTimer.singleShot(300, self.close)

    def _download_update(self):
        import updater
        st = self._upd_state
        info = st["info"]
        asset = updater.pick_asset(info)
        if not asset:
            st.update(stage="dl_err", error="Release 里没有 zip 资产")
            return
        url = updater.asset_url(asset, info.get("tag") or "", st.get("channel") or "xget")
        dest = updater.update_dir() / asset["name"]
        st.update(stage="downloading", done=0, total=asset.get("size") or 0)
        self.append_log("开始下载 %s …" % asset["name"], "dim")

        def job():
            try:
                updater.download(url, dest, progress=lambda d, t: st.update(done=d, total=t or st.get("total") or 0))
                st.update(stage="downloaded", file=str(dest))
            except Exception as exc:
                st.update(stage="dl_err", error=str(exc)[:120])

        threading.Thread(target=job, daemon=True).start()

    def _sync_from_edge(self):
        """一键：临时关 App-Bound → 打开 Edge 让你登录 → 读 v10 cookie → 合并 → 恢复策略。"""
        if self._edge_sync_running:
            return
        text = (
            "从 Edge 同步登录（一键）\n\n"
            "流程：\n"
            "1) 关闭 Edge（先温柔关窗，再清后台进程）；\n"
            "2) 临时关闭 Edge 的 App-Bound 加密（会弹一次 UAC，写 HKCU 策略）；\n"
            "3) 自动打开 Edge，你在里面登录/刷新要同步的站点；\n"
            "4) 点「读完了」，程序关掉 Edge、读出变成 v10 的 cookie 并合并进来；\n"
            "5) 自动删掉那条策略（再弹一次 UAC），恢复原样。\n\n"
            "注意：已经存在的 v20 cookie 不会自动变；只有这次会话里站点重新下发\n"
            "（通常是重新登录）的 cookie 才会变成可解的 v10。\n\n"
            "现在开始吗？"
        )
        if QMessageBox.question(self, "从 Edge 同步登录", text, QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
            return
        self._edge_sync_running = True
        self._edge_state = {"stage": "start", "msg": "", "err": ""}
        self._edge_ack = threading.Event()
        self.btn_sync.setEnabled(False)
        threading.Thread(target=self._edge_worker, daemon=True).start()
        self._edge_sync_timer.start()

    def _edge_worker(self):
        st = self._edge_state
        import localcookies as lc
        try:
            import edgecookies as ec
        except Exception as exc:
            st.update(stage="done", err="导入 edgecookies 失败：%s" % exc)
            return
        try:
            st["msg"] = "关闭 Edge…"
            ec.close_edge_graceful()
            st["msg"] = "关闭 App-Bound 加密（等 UAC 确认）…"
            if not ec.set_abe_policy(0):
                st.update(stage="done", err="写入策略失败（UAC 被取消？）")
                return
            st["msg"] = "启动 Edge…"
            url = self.browser.current_url()
            if not url or url.startswith("file:") or is_start(url):
                url = "about:blank"
            ec.launch_edge(url)
            st.update(stage="wait_user", msg="")
            self._edge_ack.wait(timeout=1200)
            st["msg"] = "关闭 Edge 并读取 cookie…"
            ec.close_edge_graceful()
            cookies, stats = lc.collect()
            if not cookies:
                st.update(stage="done", err="没读到可解的 cookie（%s）" % (stats,))
                return
            allowed = ("name", "value", "domain", "path", "secure", "httpOnly", "sameSite", "expires", "priority")
            clean = [{k: c[k] for k in allowed if k in c} for c in cookies if c.get("name")]
            added = lc.merge_into(COOKIES, clean)
            try:
                self.browser._run(lambda: self.browser._thread.cdp("Network.setCookies", {"cookies": clean}))
            except Exception:
                pass
            st.update(stage="done", ok=True, count=len(clean), added=added)
        except Exception as exc:
            st.update(stage="done", err="%s: %s" % (type(exc).__name__, str(exc)[:100]))
        finally:
            try:
                ec.close_edge_graceful()
            except Exception:
                pass
            try:
                ec.set_abe_policy(None)
            except Exception:
                pass
            st["policy_restored"] = (ec.get_abe_policy() is None)
            if st.get("stage") != "done":
                st["stage"] = "done"

    def _poll_edge_sync(self):
        st = getattr(self, "_edge_state", None)
        if not st:
            return
        if st.get("stage") == "wait_user" and not st.get("asked"):
            st["asked"] = True
            box = QMessageBox(self)
            box.setWindowTitle("从 Edge 同步登录")
            box.setText(
                "Edge 已经打开，并且已临时关闭 App-Bound 加密。\n\n"
                "请在 Edge 里打开你要同步的站点（已自动打开当前网址），\n"
                "重新登录/刷新让它重新下发 cookie，然后回到这里点「读完了」。"
            )
            box.setStandardButtons(QMessageBox.Ok)
            box.button(QMessageBox.Ok).setText("读完了")
            box.exec()
            self._edge_ack.set()
            return
        if st.get("stage") != "done":
            if st.get("msg"):
                self.append_log("  · " + st["msg"], "dim")
                st["msg"] = ""
            return
        self._edge_sync_timer.stop()
        self._edge_sync_running = False
        self.btn_sync.setEnabled(True)
        err = st.get("err")
        if err:
            self.append_log("从 Edge 同步失败：%s" % err, "warn")
            QMessageBox.information(self, "从 Edge 同步登录", "没同步到：%s" % err)
        else:
            self.append_log("从 Edge 同步到 %d 条 cookie（新增 %d 条，已应用）" % (
                st.get("count", 0), st.get("added", 0)), "ok")
        if not st.get("policy_restored", True):
            self.append_log("注意：策略值可能没删干净，请检查 HKCU\\Software\\Policies\\Microsoft\\Edge", "warn")
        self._edge_state = None

    def start_run(self):
        if self.busy() or self.pages.currentIndex() != 0:
            return
        if hasattr(self, "panel"):
            self.panel.show()
        task = self.task_edit.toPlainText().strip()
        if not task:
            self.task_edit.setFocus()
            self.append_log("请先填写任务指令。", "warn")
            return
        if not self.browser.is_ready() or self.browser.is_loading():
            self.append_log("请等待网页加载完成。", "warn")
            return
        if is_start(self.browser.current_url()):
            self.focus_url()
            self.append_log("请先在左侧打开要操作的网页。", "warn")
            return
        provider = PROVIDERS[self.combo_provider.currentIndex()]
        base = self.base_edit.text().strip().rstrip("/") if provider[1] == "custom" else provider[2]
        model = self.model_edit.text().strip()
        key = self.key_edit.text().strip() or (load_dotenv_key(provider[3]) if provider[3] else "")
        address = QUrl(base)
        if (
            not (
                address.isValid()
                and address.host()
                and (
                    address.scheme() == "https"
                    or address.scheme() == "http"
                    and address.host() in {"localhost", "127.0.0.1", "::1"}
                )
            )
            or not model
        ):
            self.open_settings()
            self.base_edit.setFocus()
            self.key_hint.setText("请填写 HTTPS 接口地址和模型名称。")
            return
        if not key:
            self.open_settings()
            self.key_edit.setFocus()
            self.key_hint.setText("请先填写 API Key，再返回任务面板。")
            return
        if not self._selftest:
            self.persist()
        opt = self._snapshot()
        self.last_run_dir = RUNS / (time.strftime("%Y%m%d_%H%M%S") + "_" + str(time.time_ns() % 1000000))
        self.last_run_dir.mkdir(parents=True, exist_ok=True)
        cfg = AgentConfig(
            api_key=key,
            base_url=base,
            model=model,
            max_steps=opt["max_steps"],
            step_delay_ms=opt["step_delay_ms"],
            auto_wait=opt["auto_wait"],
            thinking={"on": True, "off": False}.get(opt["thinking"]),
            replay_images=opt["replay_images"],
            vision_mode=opt["vision_mode_v2"],
            confirm_each=opt["confirm_each"],
            run_dir=self.last_run_dir,
        )
        self.thumb.reset()
        self.tab_log.click()
        self._on_wait_end()
        self.last_ok = None
        if self.agent:
            self.agent.deleteLater()
        self.agent = Agent(self.browser, self)
        self.agent.log.connect(self.append_log)
        self.agent.status.connect(self.update_status)
        self.agent.step_changed.connect(self.show_step)
        self.agent.preview.connect(self.thumb.set_image)
        self.agent.wait_started.connect(self._on_wait_started)
        self.agent.wait_tick.connect(self._on_wait_tick)
        self.agent.wait_end.connect(self._on_wait_end)
        self.agent.finished.connect(self.finished)
        self.set_running(True)
        self.agent.start(task, cfg)

    def update_status(self, msg):
        self.hint(msg.split("：", 1)[-1] if msg.startswith("第") else msg, True)

    def set_running(self, on):
        self.buttons.setCurrentIndex(int(on))
        self.btn_start.setEnabled(not on)
        self.btn_stop.setEnabled(on)
        for w in (
            self.combo_profile,
            self.more,
            self.combo_mode,
            self.spin_steps,
            self.more_run,
            self.chk_confirm,
            self.btn_settings,
            self.model_label,
        ):
            w.setEnabled(not on)
        self.task_edit.setReadOnly(on)

    def stop_run(self):
        if self.busy():
            self.agent.stop("用户停止")

    def show_step(self, n, total):
        self.step_label.setText("%02d / %02d" % (n, total))
        self.step_bar.setValue(round(n * 1000 / max(total, 1)))

    def _on_wait_started(self, total):
        self.wait_total = max(0.01, total)
        self.wait_area.show()
        self.hint("等待中", True)
        self._on_wait_tick(total)
        self.task_scroll.ensureWidgetVisible(self.btn_stop, 0, 86)

    def _on_wait_tick(self, remaining):
        remaining = max(0.0, remaining)
        total = getattr(self, "wait_total", 1)
        self.wait_label.setText(f"剩余 {fmt_clock(remaining)}   /   共 {fmt_clock(total)}")
        self.wait_bar.setValue(max(0, min(1000, round(1000 * (1 - remaining / total)))))

    def _on_wait_end(self):
        self.wait_area.hide()

    def finished(self, ok, msg):
        self.last_ok = bool(ok)
        self._on_wait_end()
        self.set_running(False)
        self.hint("已完成" if ok else ("已停止" if msg == "用户停止" else "执行失败"))
        self.tab_log.click()
        self.status_label.setToolTip(msg)

    def closeEvent(self, event):
        if not self._shutting_down:
            self._shutting_down = True
            try:
                self.stop_run()
            except Exception:
                pass
            if not self._selftest:
                try:
                    self.persist()
                except Exception:
                    pass
            # WebView2 / .NET 收尾偶尔会卡死（卡住时窗口挂成“未响应”）：
            # 先挂一个 0.8 秒后自杀的线程，再做可能阻塞的 shutdown
            threading.Thread(target=self._force_die, daemon=True).start()
            try:
                self.view.shutdown()
            except Exception:
                pass
        event.accept()

    @staticmethod
    def _force_die():
        time.sleep(0.8)
        try:
            k32 = ctypes.windll.kernel32
            k32.GetCurrentProcess.restype = ctypes.c_void_p
            k32.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint]
            k32.TerminateProcess(k32.GetCurrentProcess(), 0)
        except Exception:
            pass
        os._exit(0)

    def self_check(self):
        from smoke import Smoke

        self.check = Smoke(self)
        self.check.begin()
