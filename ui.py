# -*- coding: utf-8 -*-
"""WebPilot 主窗口：内置浏览器 + DeepSeek 视觉点击自动化。"""
from __future__ import annotations

import html
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

from PySide6.QtCore import QUrl, Qt, QSize, QTimer, Signal
from PySide6.QtGui import QDesktopServices, QIcon, QKeySequence, QPixmap, QShortcut, QTextDocument
from browser import BrowserView
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QFrame,
                               QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMessageBox,
                               QPlainTextEdit, QProgressBar, QPushButton, QSizePolicy, QSpinBox,
                               QSplitter, QTextBrowser, QTextEdit, QToolButton, QVBoxLayout, QWidget)

from core import DEFAULT_BASE_URL, DEFAULT_MODEL, Agent, AgentConfig, fmt_clock

# 接口提供商：显示名, key, base_url, 环境变量, 默认模型
PROVIDERS = [
    ("DeepSeek 官方", "deepseek", "https://api.deepseek.com", "DEEPSEEK_API_KEY", "deepseek-flash"),
    ("OpenCode Go", "opencode-go", "https://opencode.ai/zen/go/v1", "OPENCODE_GO_API_KEY", "deepseek-v4.1-flash"),
    ("OpenCode Zen", "opencode-zen", "https://opencode.ai/zen/v1", "OPENCODE_ZEN_API_KEY", "deepseek-v4.1-flash"),
    ("自定义", "custom", "", "", ""),
]

# 程序目录（exe/源码）只放程序；设置/cookie/运行记录放「数据目录」，
# 数据目录可配置：环境变量 WEBPILOT_DATA_DIR > 程序目录下 data_dir.txt > %LOCALAPPDATA%\WebPilot
from paths import app_dir as _paths_app_dir, user_dir as _paths_user_dir  # noqa: E402

APP_DIR = _paths_app_dir()
USER_DIR = _paths_user_dir()
DATA_DIR = USER_DIR / "data"
RUNS_DIR = USER_DIR / "runs"
SETTINGS = USER_DIR / "settings.json"
GUIDE_MARK = USER_DIR / ".guide_seen"
SEEN_VERSION_MARK = USER_DIR / ".seen_version"     # 记着用户看过的版本号，换版本后弹一次更新公告

WHATS_NEW_TEXT = """【本次更新】
1. 反检测进一步增强：新增拉取 Edge 浏览器的历史记录和 cookie（保存的账号访问凭据等），用于自动登录、让环境更真实，降低被检测概率。
2. 新增「修改本地凭据保存位置」功能：设置、cookie、运行记录可以换到别的目录。
3. 新增 OpenCode Go / OpenCode Zen（模型服务提供方，类似 DeepSeek）的 API 调用支持。之前没支持是因为通过 OpenCode 调模型必须在请求头里加会话 ID，访问方式跟别家稍有不同。
4. 自动拉取更新；如果无法稳定访问 GitHub，请使用 xget 加速选项（没试过，可能会有问题）。

【更多说明】
· 本软件是用支持视觉的模型（如 DeepSeek）截图内置浏览器画面、标注按钮等元素，
  再结合你写的提示词、视觉标注以及页面代码，让模型决定怎么操作。
  为了尽量多支持不同平台和网页，所有判断都交给模型，所以这个版本的 token 消耗会偏大一些，后续会优化。
· 目前自动化操作还不太稳定，建议偶尔看一眼，免得挂了一段时间什么都没干成。
· 从 Edge 获取 cookie 的功能可能暂时不稳定，不建议点「从 Edge 同步登录」按钮，有可能造成浏览器插件损坏等负面效果。"""


def _ensure_dirs():
    """建用户目录，并把旧版本散落在软件目录/~/.webpilot 的数据搬过来。"""
    USER_DIR.mkdir(parents=True, exist_ok=True)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    try:
        old_settings = Path.home() / ".webpilot" / "settings.json"
        if old_settings.exists() and not SETTINGS.exists():
            shutil.copy2(old_settings, SETTINGS)
    except Exception:
        pass
    for name in ("data", "runs"):
        old = APP_DIR / name
        new = USER_DIR / name
        try:
            if old.exists() and old.resolve() != new.resolve() and not any(new.iterdir()):
                shutil.copytree(old, new, dirs_exist_ok=True)
        except Exception:
            pass


_ensure_dirs()

LOG_COLORS = {
    "info": "#5c6773", "ok": "#2e7d32", "warn": "#ef6c00", "err": "#c62828",
    "model": "#1565c0", "dim": "#9aa4af",
}

EXAMPLE_TASK = ("例：在搜索框输入“今日天气”，点搜索，然后在结果页读出第一条结果的标题和温度。\n"
                "写清楚：要做什么动作 + 要拿到什么结果。")


def load_dotenv_key(var: str = "DEEPSEEK_API_KEY") -> str:
    key = os.environ.get(var, "").strip()
    if key:
        return key
    cand = [
        USER_DIR / ".env",
        Path(os.environ.get("LOCALAPPDATA", "")) / "hermes" / ".env",
        Path.home() / ".deepseek" / ".env",
    ]
    for p in cand:
        try:
            if p.exists():
                for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
                    if line.strip().startswith(var + "="):
                        v = line.split("=", 1)[1].strip().strip('"').strip("'")
                        if v:
                            return v
        except Exception:
            pass
    return ""


def load_settings() -> dict:
    try:
        return json.loads(SETTINGS.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_settings(d: dict):
    try:
        SETTINGS.parent.mkdir(parents=True, exist_ok=True)
        SETTINGS.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


class Thumb(QLabel):
    clicked = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.path = ""
        self.setFixedHeight(148)
        self.setMinimumWidth(240)
        self.setAlignment(Qt.AlignCenter)
        self.setText("最近一帧（点击放大）")
        self.setStyleSheet("QLabel{border:1px solid #d5d9de;border-radius:6px;color:#98a1aa;background:#fafbfc;}")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setCursor(Qt.PointingHandCursor)

    def set_image(self, path: str):
        self.path = path
        pix = QPixmap(path)
        if pix.isNull():
            return
        self.setPixmap(pix.scaled(self.width() or 300, self.height() - 8, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        self.setToolTip(path)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.path:
            self.set_image(self.path)

    def mousePressEvent(self, e):
        if self.path:
            self.clicked.emit(self.path)
        super().mousePressEvent(e)


GUIDE_HTML = """
<body style="font-family:'Microsoft YaHei';font-size:13px;color:#222;line-height:150%%">
<h2 style="margin:4px 0 10px 0;color:#1a73e8">WebPilot · 三步上手</h2>
<table cellspacing="0" cellpadding="6" width="100%%">
<tr><td valign="top"><b>1</b></td><td>上方填网址，点「打开」，例如 <code>https://www.baidu.com</code></td></tr>
<tr><td valign="top"><b>2</b></td><td>右侧「任务要求」写清楚要做什么、要拿到什么，例如：<br>
<i>在搜索框输入“青岛天气”，点百度一下，读出第一条结果的温度和天气</i></td></tr>
<tr><td valign="top"><b>3</b></td><td>点「开始执行」（Ctrl+Enter）。它会截图 → 让 DeepSeek 选目标 → 真实点击 → 再看下一页，直到给出结果。</td></tr>
</table>
<h3 style="margin:14px 0 6px 0">几个开关</h3>
<ul style="margin:0 0 0 18px;padding:0">
<li><b>最多 N 步</b>：1~300，默认 20。一步 = 截图 + 决策 + 一个动作；长流程给 30~40。</li>
<li><b>等待时间由模型决定</b>：模型按动作估等待（跳转 2~3 秒、局部刷新 0.6~1 秒、蹲点最长 1 小时）；等待时面板显示倒计时和进度条。</li>
<li><b>模型思考</b>：自动 / 开 / 关。开更准，每步多 2~8 秒。</li>
<li><b>点击方式</b>：视觉标注（红框编号，最稳）/ DOM 元素表（不画框）/ 纯视觉坐标（视频控件、画布）。</li>
<li><b>保持视频进度条</b>：每 1.5 秒抖一下鼠标，控制条不会自动隐藏。</li>
</ul>
<h3 style="margin:14px 0 6px 0">数据放在哪</h3>
<p style="margin:0 0 0 0">软件目录里只有程序、源码和说明；你的设置、Cookie、每次运行的截图都在：<br>
<code>%s</code><br>
每次运行的截图/提示词在 <code>runs\\</code> 子目录，点「运行目录」可直接打开。</p>
<h3 style="margin:14px 0 6px 0">注意</h3>
<ul style="margin:0 0 0 18px;padding:0">
<li>验证码、登录墙、DRM 加密视频无法自动通过，会返回失败原因。</li>
<li>付款、提交、删除类操作，建议勾选「每次点击前人工确认」。</li>
</ul>
</body>
"""


class GuideDialog(QDialog):
    def __init__(self, parent, user_dir: Path, doc_path: Path | None):
        super().__init__(parent)
        self.setWindowTitle("WebPilot 使用说明")
        self.resize(780, 660)
        self.dont_show = False
        lay = QVBoxLayout(self)
        view = QTextBrowser()
        view.setHtml(GUIDE_HTML % html.escape(str(user_dir)))
        view.setOpenExternalLinks(False)
        lay.addWidget(view, 1)
        row = QHBoxLayout()
        self.chk = QCheckBox("下次启动不再显示")
        self.chk.setChecked(True)
        btn_doc = QPushButton("打开完整说明")
        btn_ok = QPushButton("知道了")
        btn_ok.setDefault(True)
        row.addWidget(self.chk)
        row.addStretch(1)
        row.addWidget(btn_doc)
        row.addWidget(btn_ok)
        lay.addLayout(row)
        btn_doc.clicked.connect(lambda: self._open_doc(doc_path or user_dir, user_dir))
        btn_ok.clicked.connect(self.accept)

    def _open_doc(self, target: Path, user_dir: Path):
        path = target if target.exists() else user_dir
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def accept(self):
        self.dont_show = self.chk.isChecked()
        super().accept()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("WebPilot · DeepSeek 视觉浏览器自动化")
        try:
            icon = Path(getattr(sys, "_MEIPASS", APP_DIR)) / "app.ico"
            if icon.exists():
                self.setWindowIcon(QIcon(str(icon)))
        except Exception:
            pass
        # 开窗别超过屏幕：窗口比屏幕还大时，WebView2 子窗口会溢出盖住右侧设置面板
        scr = self.screen().availableGeometry() if self.screen() else None
        if scr and scr.width() > 400:
            self.resize(min(1600, max(1100, scr.width() - 80)),
                        min(920, max(700, scr.height() - 100)))
        else:
            self.resize(1500, 880)
        self.settings = load_settings()
        self.agent: Agent | None = None
        self.last_run_dir: Path | None = None
        self._selftest = False
        self.last_ok: bool | None = None
        # 启动时把本机浏览器（Edge/Chrome）的 cookie 同步进 WebPilot 的 cookie 文件：
        # 让 WebView2 的画像更接近用户平时用的浏览器，也省去反复登录
        self._cookie_sync = None
        try:
            from localcookies import sync as _sync_local_cookies
            self._cookie_sync = _sync_local_cookies(DATA_DIR / "cookies.json")
        except Exception as exc:
            self._cookie_sync = {"error": str(exc)[:80]}
        # 浏览历史也合进来（History 库没加密，能直接读）；必须在本程序启动浏览器之前做
        self._history_sync = None
        try:
            from localcookies import sync_history as _sync_history
            self._history_sync = _sync_history(
                DATA_DIR / "wv2" / "EBWebView" / "Default" / "History")
        except Exception as exc:
            self._history_sync = {"error": str(exc)[:80]}

        splitter = QSplitter(Qt.Horizontal)
        splitter.addWidget(self._build_browser())
        splitter.addWidget(self._build_panel())
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 0)
        splitter.setSizes([1240, 420])
        self.setCentralWidget(splitter)

        self._apply_settings()
        try:
            cs = self._cookie_sync or {}
            if cs.get("error"):
                self.append_log("同步本机 cookie 失败：%s" % cs["error"], "dim")
            elif cs.get("locked"):
                self.append_log("本机浏览器（Edge/Chrome）正在运行，cookie 库被锁；"
                                "关掉浏览器再开本程序即可自动同步", "warn")
            elif cs.get("added"):
                self.append_log("已从本机浏览器同步 %d 条 cookie（只补缺，不覆盖已有）" % cs["added"], "ok")
            else:
                st = (cs.get("stats") or [{}])
                fails = sum(int(x.get("fail") or 0) for x in st)
                rows = sum(int(x.get("rows") or 0) for x in st)
                if fails and rows:
                    self.append_log("本机浏览器 cookie 是 v20（App-Bound）加密，%d 条都解不开，已跳过；"
                                    "登录态请在 WebPilot 里登一次即可保持" % fails, "dim")
            hs = self._history_sync or {}
            if hs.get("added_urls"):
                self.append_log("已从本机浏览器同步浏览历史 %d 条 URL / %d 次访问" % (
                    hs["added_urls"], hs.get("added_visits") or 0), "ok")
            elif hs.get("locked"):
                self.append_log("本机浏览器历史库被占用，这次没同步到", "dim")
        except Exception:
            pass
        self.statusBar().showMessage("就绪")
        QTimer.singleShot(400, self.maybe_load_start_page)
        QTimer.singleShot(900, self._startup_dialogs)
        QTimer.singleShot(2500, self._maybe_auto_update)

    # ---------------- 浏览器

    def _build_browser(self) -> QWidget:
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        bar = QWidget()
        bar.setObjectName("toolbar")
        bar.setStyleSheet("#toolbar{background:#f3f5f7;border-bottom:1px solid #dfe3e8;}")
        h = QHBoxLayout(bar)
        h.setContentsMargins(8, 6, 8, 6)
        h.setSpacing(6)
        self.btn_back = QToolButton(); self.btn_back.setText("◀"); self.btn_back.setToolTip("后退")
        self.btn_fwd = QToolButton(); self.btn_fwd.setText("▶"); self.btn_fwd.setToolTip("前进")
        self.btn_reload = QToolButton(); self.btn_reload.setText("⟳"); self.btn_reload.setToolTip("刷新")
        for b in (self.btn_back, self.btn_fwd, self.btn_reload):
            b.setFixedSize(30, 28)
        self.url_edit = QLineEdit()
        self.url_edit.setPlaceholderText("输入网址，例如 https://www.baidu.com")
        self.url_edit.returnPressed.connect(self.navigate)
        self.btn_go = QPushButton("打开")
        self.btn_go.setFixedWidth(64)
        self.btn_go.clicked.connect(self.navigate)
        h.addWidget(self.btn_back); h.addWidget(self.btn_fwd); h.addWidget(self.btn_reload)
        h.addWidget(self.url_edit, 1); h.addWidget(self.btn_go)
        lay.addWidget(bar)

        # WebView2（Edge 内核）：有 H.264/AAC，视频能播放；CDP 做截图与点击
        self.browser_view = BrowserView(DATA_DIR / "wv2")
        self.browser = self.browser_view.browser
        self.browser.load_started.connect(self._on_load_started)
        self.browser.load_finished.connect(self._on_load_finished)
        self.browser.url_changed.connect(self._set_url_text)
        self.browser.title_changed.connect(
            lambda t: self.setWindowTitle("WebPilot · %s" % (t[:40] if t else "DeepSeek 视觉浏览器自动化")))
        self.setWindowTitle("WebPilot · DeepSeek 视觉浏览器自动化")
        self.browser.new_window.connect(
            lambda u: self.append_log("页面请求打开新窗口：%s（已在本窗口打开）" % (u or "")[:90], "dim"))
        self.browser.failed.connect(lambda m: self.statusBar().showMessage("浏览器异常：%s" % m, 15000))
        self.btn_back.clicked.connect(self.browser.back)
        self.btn_fwd.clicked.connect(self.browser.forward)
        self.btn_reload.clicked.connect(self.browser.reload)

        lay.addWidget(self.browser_view, 1)
        return box

    def _set_url_text(self, text: str):
        if not self.url_edit.hasFocus():
            self.url_edit.setText(text)

    def _on_load_started(self):
        self.btn_go.setEnabled(False)
        self.statusBar().showMessage("加载中…")

    def _on_load_finished(self, ok: bool):
        self.btn_go.setEnabled(True)
        self.statusBar().showMessage("页面加载完成" if ok else "页面加载失败（仍可继续操作）", 6000)

    def navigate(self):
        text = self.url_edit.text().strip()
        if not text:
            return
        if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", text):
            text = "https://" + text
        self.browser.navigate(text)

    # ---------------- 右侧面板

    def _build_panel(self) -> QWidget:
        panel = QWidget()
        panel.setMinimumWidth(390)
        panel.setMaximumWidth(520)
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(8)

        prof_row = QHBoxLayout()
        prof_row.setSpacing(6)
        prof_lbl = QLabel("配置方案")
        prof_lbl.setStyleSheet("font-weight:600;font-size:13px;")
        self.combo_profile = QComboBox()
        self.combo_profile.setMinimumWidth(140)
        self.combo_profile.setToolTip("不同的任务用不同方案：切换会同时换掉提示词、点击方式、步数、等待、回放等设置")
        self.combo_profile.currentIndexChanged.connect(self._on_profile_changed)
        self.btn_prof_add = QToolButton()
        self.btn_prof_add.setText("＋")
        self.btn_prof_add.setToolTip("把当前设置另存为一个新方案")
        self.btn_prof_add.clicked.connect(self._profile_new)
        self.btn_prof_del = QToolButton()
        self.btn_prof_del.setText("－")
        self.btn_prof_del.setToolTip("删除当前方案")
        self.btn_prof_del.clicked.connect(self._profile_del)
        prof_row.addWidget(prof_lbl)
        prof_row.addWidget(self.combo_profile, 1)
        prof_row.addWidget(self.btn_prof_add)
        prof_row.addWidget(self.btn_prof_del)
        lay.addLayout(prof_row)

        title_row = QHBoxLayout()
        title = QLabel("任务要求")
        title.setStyleSheet("font-weight:600;font-size:13px;")
        self.task_count = QLabel("0 字")
        self.task_count.setStyleSheet("color:#9aa4af;font-size:12px;")
        self.task_count.setToolTip("没有字数限制；框会跟着内容自动变高")
        title_row.addWidget(title)
        title_row.addStretch(1)
        title_row.addWidget(self.task_count)
        lay.addLayout(title_row)
        self.task_edit = QPlainTextEdit()
        self.task_edit.setPlaceholderText(EXAMPLE_TASK)
        self.task_edit.setMinimumHeight(84)
        self.task_edit.setMaximumHeight(150)      # 最多约 7 行，再多就在框里滚动，别把下面的控件顶掉
        self.task_edit.textChanged.connect(self._on_task_changed)
        lay.addWidget(self.task_edit)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        form.setHorizontalSpacing(8)
        form.setVerticalSpacing(6)

        self.key_edit = QLineEdit()
        self.key_edit.setEchoMode(QLineEdit.Password)
        self.key_edit.setPlaceholderText("留空则自动读取环境变量 DEEPSEEK_API_KEY")
        self.base_edit = QLineEdit(DEFAULT_BASE_URL)
        self.model_edit = QLineEdit(DEFAULT_MODEL)
        self.combo_provider = QComboBox()
        for _label, _key, _url, _env, _model in PROVIDERS:
            self.combo_provider.addItem(_label, _key)
        self.combo_provider.setToolTip(
            "接口提供商：选完自动填接口地址和默认模型；Key 留空按对应环境变量读。\n"
            "OpenCode Go / Zen 会自动带 x-opencode-session 请求头（每个任务一个会话 id）")
        self._prov_editing = False
        self.combo_provider.currentIndexChanged.connect(self._on_provider_changed)
        form.addRow("提供商", self.combo_provider)
        form.addRow("API Key", self.key_edit)
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(self.base_edit, 3)
        row.addWidget(self.model_edit, 2)
        form.addRow("接口/模型", row)

        opt = QHBoxLayout()
        opt.setSpacing(6)
        self.spin_steps = QSpinBox(); self.spin_steps.setRange(1, 300); self.spin_steps.setValue(20)
        self.spin_steps.setPrefix("最多 "); self.spin_steps.setSuffix(" 步")
        self.spin_steps.setMinimumWidth(112)
        self.spin_delay = QSpinBox(); self.spin_delay.setRange(200, 6000); self.spin_delay.setSingleStep(100)
        self.spin_delay.setValue(900); self.spin_delay.setSuffix(" ms 兜底")
        self.spin_delay.setToolTip("模型没给 wait 时用这个值")
        opt.addWidget(self.spin_steps)
        opt.addWidget(self.spin_delay)
        form.addRow("节奏", opt)

        self.combo_think = QComboBox()
        self.combo_think.addItem("自动（纯视觉开 / 标注关）", "auto")
        self.combo_think.addItem("始终开启（更慢、更准）", "on")
        self.combo_think.addItem("始终关闭（最快）", "off")
        self.combo_think.setToolTip("思考会多花 2~8 秒和几百 token；标注模式下一般不需要，复杂布局/纯视觉坐标建议开")
        form.addRow("模型思考", self.combo_think)

        self.chk_hide_fp = QCheckBox("隐藏 WebView2 指纹（window.chrome.webview）")
        self.chk_hide_fp.setChecked(True)
        self.chk_hide_fp.setToolTip("WebView2 会往页面注入 chrome.webview，普通 Edge 没有；勾选后在页面脚本执行前删掉它")
        self.chk_hide_fp.toggled.connect(lambda on: self.browser.set_hide_fp(on))
        form.addRow("", self.chk_hide_fp)

        self.chk_vmouse = QCheckBox("虚拟鼠标（空闲时也轻微移动）")
        self.chk_vmouse.setChecked(True)
        self.chk_vmouse.setToolTip("点击/滚动时从当前位置沿随机弧线滑到目标；空闲时每 2.5~6.5 秒微动几像素，页面一直有鼠标活动")
        self.chk_vmouse.toggled.connect(lambda on: self.browser.set_idle_mouse(on))
        form.addRow("", self.chk_vmouse)

        self.spin_replay = QSpinBox()
        self.spin_replay.setRange(0, 6)
        self.spin_replay.setValue(2)
        self.spin_replay.setPrefix("回放最近 ")
        self.spin_replay.setSuffix(" 步截图")
        self.spin_replay.setToolTip("把最近 N 步的截图作为多轮上下文一起发给模型；前缀稳定可命中 prompt cache，0 = 只发当前截图")
        form.addRow("截图上下文", self.spin_replay)

        self.chk_keep_controls = QCheckBox("保持视频进度条/控制条显示（不自动隐藏）")
        self.chk_keep_controls.setChecked(True)
        self.chk_keep_controls.setToolTip("每 1.5 秒在视频上抖一下鼠标，并强制显示原生/常见播放器控制条；截图里就能一直看到播放进度")
        self.chk_keep_controls.toggled.connect(lambda on: self.browser.set_keep_controls(on))
        form.addRow("", self.chk_keep_controls)

        self.chk_auto_wait = QCheckBox("等待时间由模型决定（0.3 秒~1 小时，按动作预估）")
        self.chk_auto_wait.setChecked(True)
        self.chk_auto_wait.setToolTip("勾选后每步等待由 DeepSeek 给（点链接 2~3 秒、局部刷新 0.6~1 秒、蹲点抢购可给到几十分钟到 1 小时）；取消则用上面的兜底值")
        self.chk_auto_wait.toggled.connect(lambda on: self.spin_delay.setEnabled(not on))
        form.addRow("", self.chk_auto_wait)

        self.combo_mode = QComboBox()
        self.combo_mode.addItem("混合：标注图+原图+元素表（推荐）", "hybrid")
        self.combo_mode.addItem("视觉标注（红框编号）", "annotated")
        self.combo_mode.addItem("DOM 元素表（截图不画框）", "dom")
        self.combo_mode.addItem("纯视觉坐标（bbox 0-1000）", "pure")
        form.addRow("点击方式", self.combo_mode)

        self.chk_confirm = QCheckBox("每次点击前人工确认")
        form.addRow("", self.chk_confirm)
        lay.addLayout(form)

        sync_row = QHBoxLayout()
        sync_row.setSpacing(6)
        self.btn_sync = QPushButton("从 Edge 同步登录")
        self.btn_sync.setToolTip("把本机 Edge 里的 cookie 同步进 WebPilot（会先关掉 Edge，用它的配置副本起一个临时 Edge 读取）")
        self.btn_sync.clicked.connect(self._sync_from_edge)
        sync_row.addWidget(self.btn_sync)
        sync_row.addStretch(1)
        lay.addLayout(sync_row)
        self._edge_sync_timer = QTimer(self)
        self._edge_sync_timer.setInterval(500)
        self._edge_sync_timer.timeout.connect(self._poll_edge_sync)
        self._edge_state = None
        self._edge_ack = None
        self._edge_sync_running = False

        upd_row = QHBoxLayout()
        upd_row.setSpacing(6)
        self.combo_channel = QComboBox()
        self.combo_channel.addItem("更新渠道：xget 镜像", "xget")
        self.combo_channel.addItem("更新渠道：GitHub 直连", "github")
        self.chk_update = QCheckBox("启动时检查更新")
        self.btn_update = QPushButton("检查更新")
        self.btn_update.setToolTip("从 GitHub Releases 检查新版本（当前 v%s）" % __import__("updater").APP_VERSION)
        self.btn_update.clicked.connect(lambda: self._check_update(manual=True))
        upd_row.addWidget(self.combo_channel)
        upd_row.addWidget(self.chk_update)
        upd_row.addWidget(self.btn_update)
        upd_row.addStretch(1)
        lay.addLayout(upd_row)
        self._upd_timer = QTimer(self)
        self._upd_timer.setInterval(400)
        self._upd_timer.timeout.connect(self._poll_update)
        self._upd_state = None

        btns = QHBoxLayout()
        btns.setSpacing(8)
        self.btn_start = QPushButton("开始执行")
        self.btn_start.setFixedHeight(34)
        self.btn_start.setStyleSheet("QPushButton{background:#1a73e8;color:white;border:none;border-radius:5px;font-weight:600;}"
                                     "QPushButton:hover{background:#1864cc}QPushButton:disabled{background:#9db8dd}")
        self.btn_stop = QPushButton("停止")
        self.btn_stop.setFixedHeight(34)
        self.btn_stop.setEnabled(False)
        self.btn_help = QToolButton()
        self.btn_help.setText("说明")
        self.btn_help.setFixedHeight(34)
        self.btn_help.setToolTip("使用说明：怎么填、各个开关什么意思、数据存在哪")
        self.btn_help.clicked.connect(lambda: self.show_guide())
        self.btn_open_dir = QToolButton()
        self.btn_open_dir.setText("运行目录")
        self.btn_open_dir.setToolTip("截图和提示词目录：%s" % RUNS_DIR)
        self.btn_open_dir.setFixedHeight(34)
        self.btn_start.clicked.connect(self.start_run)
        self.btn_stop.clicked.connect(lambda: self.agent and self.agent.stop("用户点击停止"))
        self.btn_open_dir.clicked.connect(self.open_run_dir)
        self.btn_data_dir = QToolButton()
        self.btn_data_dir.setText("数据目录")
        self.btn_data_dir.setFixedHeight(34)
        self.btn_data_dir.setToolTip("设置 / cookie / 运行记录存在哪：%s\n点这里可以换到别的目录" % USER_DIR)
        self.btn_data_dir.clicked.connect(self.change_data_dir)
        btns.addWidget(self.btn_data_dir, 1)
        btns.addWidget(self.btn_start, 3)
        btns.addWidget(self.btn_stop, 1)
        btns.addWidget(self.btn_help, 1)
        btns.addWidget(self.btn_open_dir, 1)
        lay.addLayout(btns)

        sep = QFrame()
        sep.setFrameShape(QFrame.HLine)
        sep.setStyleSheet("color:#e3e7ec;")
        lay.addWidget(sep)

        self.step_label = QLabel("尚未开始")
        self.step_label.setStyleSheet("color:#5c6773;font-size:12px;")
        lay.addWidget(self.step_label)

        self.wait_label = QLabel()
        self.wait_label.setStyleSheet("color:#1a73e8;font-size:13px;font-weight:600;")
        self.wait_label.setVisible(False)
        self.wait_bar = QProgressBar()
        self.wait_bar.setTextVisible(False)
        self.wait_bar.setRange(0, 1000)
        self.wait_bar.setFixedHeight(6)
        self.wait_bar.setVisible(False)
        lay.addWidget(self.wait_label)
        lay.addWidget(self.wait_bar)

        self.log_view = QTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setStyleSheet("QTextEdit{font-family:Consolas,'Microsoft YaHei';font-size:12px;background:#ffffff;border:1px solid #e3e7ec;}")
        self.log_view.document().setMaximumBlockCount(800)
        self.log_view.setMinimumHeight(70)        # 窗口矮时先压缩日志区，不去挤别的控件
        lay.addWidget(self.log_view, 1)

        self.thumb = Thumb()
        self.thumb.clicked.connect(lambda p: QDesktopServices.openUrl(QUrl.fromLocalFile(p)))
        lay.addWidget(self.thumb)

        self._sc_start = QShortcut(QKeySequence("Ctrl+Return"), self)
        self._sc_start.activated.connect(self.start_run)
        return panel

    # ---------------- 设置读写

    def _startup_dialogs(self):
        """启动后串行弹：首次使用说明 → 更新公告（版本变了弹一次，新用户第一次也弹）。"""
        self.maybe_show_guide()
        self.maybe_show_whats_new()

    def maybe_show_whats_new(self):
        if self._selftest:
            return
        try:
            from updater import APP_VERSION
        except Exception:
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
        box.setText("WebPilot 已更新到 v%s" % APP_VERSION if seen else "欢迎使用 WebPilot v%s" % APP_VERSION)
        box.setInformativeText(WHATS_NEW_TEXT)
        box.setStandardButtons(QMessageBox.Ok)
        box.button(QMessageBox.Ok).setText("知道了")
        box.exec()
        try:
            SEEN_VERSION_MARK.write_text(APP_VERSION, encoding="utf-8")
        except Exception:
            pass
        self.append_log("更新公告 v%s 已确认" % APP_VERSION, "dim")

    def maybe_show_guide(self):
        if self._selftest or getattr(self, "_guide_shown", False):
            return
        self._guide_shown = True
        try:
            if GUIDE_MARK.exists():
                return
        except Exception:
            pass
        self.show_guide()

    def show_guide(self):
        dlg = GuideDialog(self, USER_DIR, APP_DIR / "使用说明.txt")
        dlg.exec()
        if dlg.dont_show:
            try:
                GUIDE_MARK.write_text("1", encoding="utf-8")
            except Exception:
                pass

    def maybe_load_start_page(self):
        if self._selftest or self.browser.is_loading():
            return
        url = self.url_edit.text().strip()
        if url and not self.browser.current_url():
            self.navigate()

    def _on_task_changed(self):
        text = self.task_edit.toPlainText()
        n = len(text)
        self.task_count.setText("%d 字" % n)
        if n > 2000:
            self.task_count.setStyleSheet("color:#ef6c00;font-size:12px;")
            self.task_count.setToolTip("任务文字较长：每一步都会发给模型，token 会多一些")
        else:
            self.task_count.setStyleSheet("color:#9aa4af;font-size:12px;")
            self.task_count.setToolTip("没有字数限制；框会跟着内容自动变高（最高约 20 行，再多就滚动）")
        try:
            doc = QTextDocument()
            doc.setDefaultFont(self.task_edit.font())
            doc.setPlainText(text)
            doc.setTextWidth(max(240, self.task_edit.viewport().width() - 8))
            h = int(doc.size().height()) + 18
            self.task_edit.setFixedHeight(max(84, min(150, h)))
        except Exception:
            pass

    PROFILE_FIELDS = ("task", "vision_mode", "max_steps", "step_delay_ms", "auto_wait",
                      "keep_controls", "replay_images", "hide_fingerprint", "idle_mouse",
                      "thinking", "confirm_each")

    def _snapshot(self) -> dict:
        return {
            "task": self.task_edit.toPlainText(),
            "vision_mode": self.combo_mode.currentData(),
            "max_steps": self.spin_steps.value(),
            "step_delay_ms": self.spin_delay.value(),
            "auto_wait": self.chk_auto_wait.isChecked(),
            "keep_controls": self.chk_keep_controls.isChecked(),
            "replay_images": self.spin_replay.value(),
            "hide_fingerprint": self.chk_hide_fp.isChecked(),
            "idle_mouse": self.chk_vmouse.isChecked(),
            "thinking": self.combo_think.currentData(),
            "confirm_each": self.chk_confirm.isChecked(),
        }

    def _restore(self, d: dict):
        if not d:
            return
        if d.get("task") is not None:
            self.task_edit.setPlainText(d["task"])
        mode = d.get("vision_mode")
        idx = {"hybrid": 0, "annotated": 1, "dom": 2, "pure": 3}.get(mode)
        if idx is not None:
            self.combo_mode.setCurrentIndex(idx)
        if d.get("max_steps") is not None:
            self.spin_steps.setValue(int(d["max_steps"]))
        if d.get("step_delay_ms") is not None:
            self.spin_delay.setValue(int(d["step_delay_ms"]))
        if d.get("auto_wait") is not None:
            self.chk_auto_wait.setChecked(bool(d["auto_wait"]))
            self.spin_delay.setEnabled(not bool(d["auto_wait"]))
        if d.get("keep_controls") is not None:
            self.chk_keep_controls.setChecked(bool(d["keep_controls"]))
            self.browser.set_keep_controls(bool(d["keep_controls"]))
        if d.get("replay_images") is not None:
            self.spin_replay.setValue(int(d["replay_images"]))
        if d.get("hide_fingerprint") is not None:
            self.chk_hide_fp.setChecked(bool(d["hide_fingerprint"]))
            self.browser.set_hide_fp(bool(d["hide_fingerprint"]))
        if d.get("idle_mouse") is not None:
            self.chk_vmouse.setChecked(bool(d["idle_mouse"]))
            self.browser.set_idle_mouse(bool(d["idle_mouse"]))
        th = d.get("thinking")
        if th is not None:
            i = self.combo_think.findData(th)
            if i >= 0:
                self.combo_think.setCurrentIndex(i)
        if d.get("confirm_each") is not None:
            self.chk_confirm.setChecked(bool(d.get("confirm_each", False)))
        if d.get("update_channel") is not None:
            i = self.combo_channel.findData(d.get("update_channel"))
            if i >= 0:
                self.combo_channel.setCurrentIndex(i)
        if d.get("update_check") is not None:
            self.chk_update.setChecked(bool(d.get("update_check")))

    def _on_profile_changed(self, _idx):
        if getattr(self, "_prof_busy", False):
            return
        name = self.combo_profile.currentData()
        if not name or name == self.active_profile:
            return
        self.profiles[self.active_profile] = self._snapshot()   # 先把旧方案存下来
        self.active_profile = name
        self._prof_busy = True
        try:
            self._restore(self.profiles.get(name) or {})
        finally:
            self._prof_busy = False
        self.append_log("已切换配置方案：%s" % name, "info")

    def _profile_new(self):
        from PySide6.QtWidgets import QInputDialog
        name, ok = QInputDialog.getText(self, "新建配置方案", "方案名称（例如：智慧树看课 / 淘宝下单）：")
        name = (name or "").strip()
        if not ok or not name:
            return
        self.profiles[self.active_profile] = self._snapshot()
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

    def _provider_spec(self, key):
        for p in PROVIDERS:
            if p[1] == key:
                return p
        return PROVIDERS[0]

    def _apply_provider(self, key, fill_url: bool = True):
        """选提供商：改地址 / 默认模型 / Key 的环境变量提示（fill_url=False 只改提示不改地址）。"""
        label, pkey, url, env, model = self._provider_spec(key)
        self._prov_editing = True
        try:
            i = self.combo_provider.findData(pkey)
            if i >= 0:
                self.combo_provider.setCurrentIndex(i)
        finally:
            self._prov_editing = False
        if pkey != "custom" and fill_url:
            self.base_edit.setText(url)
            cur = self.model_edit.text().strip()
            known = [m for _l, _k, _u, _e, m in PROVIDERS if m]
            if not cur or cur in known:
                self.model_edit.setText(model)
        if env:
            self.key_edit.setPlaceholderText("留空则自动读取环境变量 %s" % env)

    def _on_provider_changed(self, _idx: int):
        if getattr(self, "_prov_editing", False):
            return
        self._apply_provider(self.combo_provider.currentData())

    def _apply_settings(self):
        s = self.settings
        self.key_edit.setText(s.get("api_key", ""))
        self.base_edit.setText(s.get("base_url", DEFAULT_BASE_URL))
        self.model_edit.setText(s.get("model", DEFAULT_MODEL))
        prov = s.get("provider") or ""
        if not prov:
            bu = (s.get("base_url") or "").strip()
            prov = ("opencode-go" if "/zen/go/" in bu else "opencode-zen" if "/zen/" in bu else "deepseek")
        self._apply_provider(prov, fill_url=False)
        self.spin_steps.setValue(int(s.get("max_steps", 20)))
        self.spin_delay.setValue(int(s.get("step_delay_ms", 900)))
        auto_wait = bool(s.get("auto_wait", True))
        self.chk_auto_wait.setChecked(auto_wait)
        self.spin_delay.setEnabled(not auto_wait)
        self.spin_replay.setValue(int(s.get("replay_images", 2)))
        hide_fp = bool(s.get("hide_fingerprint", True))
        self.chk_hide_fp.setChecked(hide_fp)
        self.browser.set_hide_fp(hide_fp)
        idle_mouse = bool(s.get("idle_mouse", True))
        self.chk_vmouse.setChecked(idle_mouse)
        self.browser.set_idle_mouse(idle_mouse)
        keep = bool(s.get("keep_controls", True))
        self.chk_keep_controls.setChecked(keep)
        self.browser.set_keep_controls(keep)
        # 老配置里的 vision_mode 是旧的三档（annotated/dom/pure）索引，改用新键，首次默认混合模式
        idx = {"hybrid": 0, "annotated": 1, "dom": 2, "pure": 3}.get(
            s.get("vision_mode_v2") or "hybrid", 0)
        self.combo_mode.setCurrentIndex(idx)
        think = s.get("thinking", "auto")
        ti = {"auto": 0, "on": 1, "off": 2}.get(think, 0)
        self.combo_think.setCurrentIndex(ti)
        self.chk_confirm.setChecked(bool(s.get("confirm_each", False)))
        ch = s.get("update_channel", "xget")
        self.combo_channel.setCurrentIndex(max(0, self.combo_channel.findData(ch)))
        self.chk_update.setChecked(bool(s.get("update_check", True)))
        self.url_edit.setText(s.get("last_url", "https://www.baidu.com"))
        self.task_edit.setPlainText(s.get("last_task", ""))

        # 配置方案：没有就用当前设置造一个“默认”
        self._prof_busy = True
        profs = s.get("profiles")
        if not isinstance(profs, dict) or not profs:
            profs = {"默认": self._snapshot()}
        self.profiles = profs
        self.active_profile = s.get("active_profile") or next(iter(profs))
        if self.active_profile not in profs:
            self.active_profile = next(iter(profs))
        self._refresh_profiles()
        cur = profs.get(self.active_profile) or {}
        try:
            self._restore(cur)
        finally:
            self._prof_busy = False

    def _collect_settings(self) -> dict:
        return {
            "api_key": self.key_edit.text().strip(),
            "base_url": self.base_edit.text().strip() or DEFAULT_BASE_URL,
            "model": self.model_edit.text().strip() or DEFAULT_MODEL,
            "provider": self.combo_provider.currentData(),
            "max_steps": self.spin_steps.value(),
            "step_delay_ms": self.spin_delay.value(),
            "auto_wait": self.chk_auto_wait.isChecked(),
            "keep_controls": self.chk_keep_controls.isChecked(),
            "replay_images": self.spin_replay.value(),
            "hide_fingerprint": self.chk_hide_fp.isChecked(),
            "idle_mouse": self.chk_vmouse.isChecked(),
            "vision_mode": self.combo_mode.currentData(),
            "vision_mode_v2": self.combo_mode.currentData(),
            "thinking": self.combo_think.currentData(),
            "confirm_each": self.chk_confirm.isChecked(),
            "update_channel": self.combo_channel.currentData(),
            "update_check": self.chk_update.isChecked(),
            "last_url": self.url_edit.text().strip(),
            "last_task": self.task_edit.toPlainText(),
            "profiles": dict(self.profiles, **{self.active_profile: self._snapshot()}),
            "active_profile": self.active_profile,
        }

    # ---------------- 运行

    def start_run(self):
        if self.agent and self.agent.running:
            return
        task = self.task_edit.toPlainText().strip()
        if not task:
            QMessageBox.information(self, "缺少任务要求", "请先填写任务要求，例如：在搜索框输入“今日天气”，点搜索，读出第一条结果。")
            return
        _prov = self._provider_spec(self.combo_provider.currentData())
        _env = _prov[3] or "DEEPSEEK_API_KEY"
        key = self.key_edit.text().strip() or load_dotenv_key(_env)
        if not key:
            QMessageBox.warning(self, "缺少 API Key",
                                "没有找到 %s 的 API Key。\n请在上方填写，或设置环境变量 %s。" % (_prov[0], _env))
            return
        if not self.url_edit.text().strip():
            QMessageBox.information(self, "缺少网址", "请先填写网址并点“打开”。")
            return
        if not self.browser.is_ready():
            self.append_log("等待浏览器内核启动…", "dim")
            self.browser.ready.connect(self._retry_start_once, Qt.SingleShotConnection)
            return
        self.settings = self._collect_settings()
        if not self._selftest:
            save_settings(self.settings)

        run_dir = RUNS_DIR / time.strftime("%Y%m%d_%H%M%S")
        run_dir.mkdir(parents=True, exist_ok=True)
        self.last_run_dir = run_dir

        cfg = AgentConfig(
            api_key=key,
            base_url=self.settings["base_url"],
            model=self.settings["model"],
            max_steps=self.settings["max_steps"],
            step_delay_ms=self.settings["step_delay_ms"],
            auto_wait=self.settings.get("auto_wait", True),
            thinking={"auto": None, "on": True, "off": False}.get(self.settings.get("thinking"), None),
            replay_images=int(self.settings.get("replay_images", 2)),
            vision_mode=self.settings["vision_mode"],
            confirm_each=self.settings["confirm_each"],
            run_dir=run_dir,
        )
        self.agent = Agent(self.browser, self)
        self.agent.log.connect(self.append_log)
        self.agent.status.connect(lambda s: self.statusBar().showMessage(s))
        self.agent.step_changed.connect(lambda c, t: self.step_label.setText("第 %d / %d 步 · 运行目录 %s" % (c, t, run_dir.name)))
        self.agent.preview.connect(self.thumb.set_image)
        self.agent.wait_started.connect(self._on_wait_started)
        self.agent.wait_tick.connect(self._on_wait_tick)
        self.agent.wait_end.connect(self._on_wait_end)
        self._on_wait_end()
        if self._selftest:
            self.agent.log.connect(lambda t, lv: print("[%s] %s" % (lv, t), flush=True))
        self.agent.finished.connect(self._on_finished)
        self.btn_start.setEnabled(False)
        self.btn_stop.setEnabled(True)
        self.agent.start(task, cfg)
        self.browser.set_drifting(True)

    def _retry_start_once(self):
        QTimer.singleShot(400, self.start_run)

    def _on_wait_started(self, total: float):
        self._wait_total = max(0.1, float(total))
        self.wait_bar.setValue(0)
        self.wait_label.setVisible(True)
        self.wait_bar.setVisible(True)
        self._on_wait_tick(self._wait_total)

    def _on_wait_tick(self, left: float):
        total = getattr(self, "_wait_total", 0.0) or 1.0
        left = max(0.0, float(left))
        pct = int(round((1.0 - left / total) * 1000))
        self.wait_bar.setValue(max(0, min(1000, pct)))
        self.wait_label.setText("⏳ 等待中  剩余 %s / 共 %s" % (fmt_clock(left), fmt_clock(total)))

    def _on_wait_end(self):
        self.wait_label.setVisible(False)
        self.wait_bar.setVisible(False)

    def _on_finished(self, ok: bool, msg: str):
        try:
            self.browser.set_drifting(False)
        except Exception:
            pass
        self.last_ok = bool(ok)
        self.btn_start.setEnabled(True)
        self.btn_stop.setEnabled(False)
        self.step_label.setText(("✔ 完成：" if ok else "✖ 失败：") + msg[:120])
        if self._selftest:
            print("[SELFTEST] %s: %s" % ("OK" if ok else "FAIL", msg))
            QTimer.singleShot(300, self.close)

    # ---------------- 自动更新

    def _maybe_auto_update(self):
        try:
            if self.chk_update.isChecked() and not getattr(self, "_selftest", False):
                self._check_update(manual=False)
        except Exception:
            pass

    def _check_update(self, manual: bool = False):
        if self._upd_state and self._upd_state.get("busy"):
            return
        import threading
        import updater
        self._upd_state = {"busy": True, "stage": "check", "manual": manual,
                           "channel": self.combo_channel.currentData() or "xget",
                           "info": None, "file": None, "done": 0, "total": 0, "error": ""}
        if manual:
            self.append_log("正在检查更新（渠道：%s）…" % self._upd_state["channel"], "dim")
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
            self.append_log("检查更新失败：%s" % st.get("error"), "dim")
            if st.get("manual"):
                QMessageBox.information(self, "检查更新", "检查更新失败：%s" % st.get("error"))
            return
        if stage == "checked":
            self._upd_timer.stop()
            if not st.get("newer"):
                self._upd_state = None
                if st.get("manual"):
                    self.append_log("已是最新版本 v%s" % __import__("updater").APP_VERSION, "ok")
                    QMessageBox.information(self, "检查更新", "已是最新版本 v%s。" % __import__("updater").APP_VERSION)
                return
            ver = st["info"].get("version")
            self.append_log("发现新版本 v%s（当前 v%s）" % (ver, __import__("updater").APP_VERSION), "ok")
            if QMessageBox.question(self, "发现新版本",
                                    "发现新版本 v%s（当前 v%s）。\n\n是否下载更新？" % (ver, __import__("updater").APP_VERSION),
                                    QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
                self._upd_state = None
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
            if QMessageBox.question(self, "更新已下载",
                                    "新版本已下载完成。\n\n是否立即重启并更新？",
                                    QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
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
        import threading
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

    # ---------------- 数据目录（可配置存储位置）

    def change_data_dir(self):
        from paths import config_file, save_data_dir
        cur = str(USER_DIR)
        d = QFileDialog.getExistingDirectory(self, "选择数据目录（设置 / cookie / 运行记录）", cur)
        if not d:
            return
        newdir = Path(d)
        try:
            if newdir.resolve() == USER_DIR.resolve():
                QMessageBox.information(self, "数据目录", "还是当前目录，没变。")
                return
        except Exception:
            pass
        try:
            newdir.mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            QMessageBox.warning(self, "数据目录", "建不了这个目录：%s" % exc)
            return
        box = QMessageBox(self)
        box.setWindowTitle("更改数据目录")
        box.setText("新的数据目录：\n%s\n\n要不要把现在的内容（settings.json、cookies.json（登录态）、runs 运行记录）\n"
                    "复制过去？\n（浏览器 profile wv2 不复制，重开自动重建；选「不复制」就是干净的新目录。）" % newdir)
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel)
        box.button(QMessageBox.Yes).setText("复制并切换")
        box.button(QMessageBox.No).setText("不复制，直接切换")
        r = box.exec()
        if r == QMessageBox.Cancel:
            return
        if r == QMessageBox.Yes:
            try:
                n = self._copy_user_data(newdir)
                self.append_log("已复制 %d 个文件到新数据目录" % n, "ok")
            except Exception as exc:
                self.append_log("复制数据失败：%s" % exc, "warn")
                QMessageBox.warning(self, "数据目录", "复制失败：%s\n没有修改设置。" % exc)
                return
        try:
            save_data_dir(str(newdir))
        except Exception as exc:
            QMessageBox.warning(self, "数据目录", "写 %s 失败：%s" % (config_file(), exc))
            return
        self.append_log("数据目录已改为 %s（重启后生效）" % newdir, "ok")
        if QMessageBox.question(self, "数据目录已更改",
                                "已写入 %s\n\n重启 WebPilot 后生效，现在重启吗？" % config_file(),
                                QMessageBox.Yes | QMessageBox.No) == QMessageBox.Yes:
            self._restart_app()
        else:
            self.append_log("下次启动会用新数据目录：%s" % newdir, "dim")

    @staticmethod
    def _copy_user_data(dst: Path) -> int:
        n = 0
        dst.mkdir(parents=True, exist_ok=True)
        src = USER_DIR / "settings.json"
        if src.exists():
            shutil.copy2(src, dst / "settings.json")
            n += 1
        src_data = USER_DIR / "data"
        if src_data.is_dir():
            (dst / "data").mkdir(exist_ok=True)
            for p in src_data.iterdir():
                if p.is_file():
                    shutil.copy2(p, dst / "data" / p.name)
                    n += 1
        src_runs = USER_DIR / "runs"
        if src_runs.is_dir():
            for p in src_runs.rglob("*"):
                if p.is_file():
                    t = dst / "runs" / p.relative_to(src_runs)
                    t.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(p, t)
                    n += 1
        return n

    def _restart_app(self):
        import subprocess
        if getattr(sys, "frozen", False):
            args = [sys.executable]
        else:
            args = [sys.executable, str(APP_DIR / "run.py")]
        try:
            # 旧进程 closeEvent 里 0.8s 后强杀自己；等 2 秒再拉新实例，避开单实例互斥
            inner = 'timeout /t 2 /nobreak >nul & start "" ' + " ".join('"%s"' % a for a in args)
            subprocess.Popen(["cmd", "/c", inner],
                             creationflags=0x08000000 | 0x00000008,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             stdin=subprocess.DEVNULL)
        except Exception as exc:
            self.append_log("重启失败，请手动重开：%s" % exc, "warn")
            return
        QTimer.singleShot(200, self.close)

    def open_run_dir(self):
        target = self.last_run_dir or RUNS_DIR
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    # ---------------- 从 Edge 同步登录（cookie）：一键

    def _sync_from_edge(self):
        """一键：临时关 App-Bound → 打开 Edge 让你登录 → 读 v10 cookie → 合并 → 恢复策略。"""
        from PySide6.QtWidgets import QMessageBox
        if self._edge_sync_running:
            return
        text = ("从 Edge 同步登录（一键）\n\n"
                "流程：\n"
                "1) 关闭 Edge（先温柔关窗，再清后台进程）；\n"
                "2) 临时关闭 Edge 的 App-Bound 加密（会弹一次 UAC，写 HKCU 策略）；\n"
                "3) 自动打开 Edge，你在里面登录/刷新要同步的站点；\n"
                "4) 点「读完了」，程序关掉 Edge、读出变成 v10 的 cookie 并合并进来；\n"
                "5) 自动删掉那条策略（再弹一次 UAC），恢复原样。\n\n"
                "注意：已经存在的 v20 cookie 不会自动变；只有这次会话里站点重新下发\n"
                "（通常是重新登录）的 cookie 才会变成可解的 v10。\n\n"
                "现在开始吗？")
        if QMessageBox.question(self, "从 Edge 同步登录", text,
                                QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
            return
        import threading
        self._edge_sync_running = True
        self._edge_state = {"stage": "start", "msg": "", "err": ""}
        self._edge_ack = threading.Event()
        self.btn_sync.setEnabled(False)
        threading.Thread(target=self._edge_worker, daemon=True).start()
        self._edge_sync_timer.start()

    def _edge_worker(self):
        """后台线程：关 Edge → 关策略 → 开 Edge → 等用户 → 读 → 恢复策略。"""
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
            url = self.url_edit.text().strip() or "about:blank"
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
            added = lc.merge_into(Path(DATA_DIR) / "cookies.json", clean)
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
                ec.set_abe_policy(None)      # 一定恢复原样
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
            from PySide6.QtWidgets import QMessageBox
            box = QMessageBox(self)
            box.setWindowTitle("从 Edge 同步登录")
            box.setText("Edge 已经打开，并且已临时关闭 App-Bound 加密。\n\n"
                        "请在 Edge 里打开你要同步的站点（已自动打开当前网址），\n"
                        "重新登录/刷新让它重新下发 cookie，然后回到这里点「读完了」。")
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
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.information(self, "从 Edge 同步登录", "没同步到：%s" % err)
        else:
            self.append_log("从 Edge 同步到 %d 条 cookie（新增 %d 条，已应用）" % (
                st.get("count", 0), st.get("added", 0)), "ok")
        if not st.get("policy_restored", True):
            self.append_log("注意：策略值可能没删干净，请检查 HKCU\\Software\\Policies\\Microsoft\\Edge", "warn")
        self._edge_state = None

    def append_log(self, text: str, level: str = "info"):
        color = LOG_COLORS.get(level, "#444")
        ts = time.strftime("%H:%M:%S")
        try:                                    # 同步写一份到 runs/<ts>/agent.log，方便事后查
            rd = getattr(getattr(self, "agent", None), "run_dir", None)
            if rd:
                with open(Path(rd) / "agent.log", "a", encoding="utf-8") as _f:
                    _f.write("%s [%s] %s\n" % (ts, level, text))
        except Exception:
            pass
        body = html.escape(text).replace("  ", "&nbsp;&nbsp;")
        self.log_view.append('<span style="color:#b0b7c0">%s</span> <span style="color:%s">%s</span>' % (ts, color, body))
        bar = self.log_view.verticalScrollBar()
        bar.setValue(bar.maximum())

    def closeEvent(self, e):
        if getattr(self, "_closing", False):
            super().closeEvent(e)
            return
        self._closing = True
        if self.agent and self.agent.running:
            self.agent.stop("窗口关闭")
        try:
            self.browser_view.shutdown()
        except Exception:
            pass
        super().closeEvent(e)
        # WebView2/.NET 收尾偶尔会挂成一个只剩 1 线程的壳进程，卡住用户目录；
        # 关窗后由独立线程强杀自己，保证一定退出
        threading.Thread(target=self._force_die, daemon=True).start()
        try:
            from PySide6.QtCore import QCoreApplication
            QCoreApplication.quit()
        except Exception:
            pass

    @staticmethod
    def _force_die():
        time.sleep(0.8)
        try:
            import ctypes
            k32 = ctypes.windll.kernel32
            k32.TerminateProcess(k32.GetCurrentProcess(), 0)
        except Exception:
            pass
        os._exit(0)

    # ---------------- 自检

    def run_selftest(self, url: str, task: str, mode: str = "annotated"):
        self._selftest = True
        self.url_edit.setText(url)
        self.task_edit.setPlainText(task)
        self.combo_mode.setCurrentIndex({"hybrid": 0, "annotated": 1, "dom": 2, "pure": 3}.get(mode, 0))
        self.spin_steps.setValue(12)
        self.spin_delay.setValue(800)
        self.show()
        self.agent_ready = True
        QTimer.singleShot(200, self.navigate)
        QTimer.singleShot(4000, self.start_run)
