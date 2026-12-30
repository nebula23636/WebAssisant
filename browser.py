# -*- coding: utf-8 -*-
"""WebView2 内核：Edge 引擎（带 H.264/AAC）+ CDP 自动化 + 嵌进 Qt 窗口。

为什么不用 QtWebEngine：PySide6 自带的 QtWebEngine 是无专利编解码器构建，
H.264/H.265/AAC 全不支持，视频站一律播放失败。WebView2 用系统 Edge 内核，
编解码器和 Edge 浏览器一致，且自带 CDP，截图/点击/输入都比 Qt 事件可靠。
"""
from __future__ import annotations

import base64
import ctypes
import json
import os
import sys
import threading
from ctypes import wintypes
from pathlib import Path

sys.coinit_flags = 0  # WebView2 要求 STA

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Qt, QTimer, Signal  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QWidget  # noqa: E402

user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.SetParent.argtypes = [wintypes.HWND, wintypes.HWND]
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, ctypes.c_uint]
user32.GetWindowLongW.restype = ctypes.c_long
user32.SetWindowLongW.restype = ctypes.c_long
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]

GWL_STYLE = -16
WS_CHILD = 0x40000000
WS_POPUP = 0x80000000
WS_CAPTION = 0x00C00000
WS_THICKFRAME = 0x00040000
SWP_FRAMECHANGED = 0x0020
SWP_NOZORDER = 0x0004
SWP_SHOWWINDOW = 0x0040

VENDOR_DIR = Path(__file__).resolve().parent / "vendor" / "webview2"

_clr_ready = False


def _load_dotnet():
    """加载 .NET 程序集（进程级，只做一次）。"""
    global _clr_ready
    if _clr_ready:
        return
    loader = VENDOR_DIR / "WebView2Loader.dll"
    os.environ["PATH"] = str(VENDOR_DIR) + ";" + os.environ.get("PATH", "")
    if loader.exists():
        try:
            ctypes.WinDLL(str(loader))
        except Exception:
            pass
    import clr
    clr.AddReference("System.Windows.Forms")
    clr.AddReference("System.Drawing")
    clr.AddReference(str(VENDOR_DIR / "Microsoft.Web.WebView2.Core.dll"))
    clr.AddReference(str(VENDOR_DIR / "Microsoft.Web.WebView2.WinForms.dll"))
    _clr_ready = True


KEEP_CSS_JS = r"""
(() => {
  if (!window.__wpKeepCtl) {
    window.__wpKeepCtl = setInterval(() => {
      const sels = ['.xgplayer-controls', '.vjs-control-bar', '.dplayer-bar', '.prism-controlbar',
                    '.control-bar', '.controls', '.progress-bar', '.player-controls'];
      for (const s of sels) {
        document.querySelectorAll(s).forEach(el => {
          const cs = getComputedStyle(el);
          if (parseFloat(cs.opacity) < 0.2 || cs.visibility === 'hidden') {
            el.style.opacity = '1';
            el.style.visibility = 'visible';
          }
        });
      }
    }, 700);
  }
  if (!document.getElementById('__wp_keep_css')) {
    const st = document.createElement('style');
    st.id = '__wp_keep_css';
    st.textContent = `
      video::-webkit-media-controls-panel { opacity: 1 !important; visibility: visible !important; }
      video::-webkit-media-controls { opacity: 1 !important; }`;
    (document.head || document.documentElement).appendChild(st);
  }
  return {ok: true, videos: document.querySelectorAll('video').length};
})()
"""

WATCH_JS = r"""
(() => {
  if (window.__wpWatch) return;
  window.__wpWatch = {n: 0, kind: '', url: location.href, ts: Date.now()};
  let last = 0;
  const bump = (kind) => {
    const now = Date.now();
    if (now - last < 700) return;          // 限流，别刷屏
    last = now;
    window.__wpWatch = {n: window.__wpWatch.n + 1, kind: kind, url: location.href, ts: now};
  };
  const overlay = (el) => {
    try {
      if (!el || !el.getBoundingClientRect) return false;
      if (el === document.body || el === document.documentElement) return false;
      const r = el.getBoundingClientRect();
      if (r.width < 160 || r.height < 60) return false;
      const cls = String(el.className || '') + ' ' + String(el.id || '');
      const nameHit = /dialog|modal|popup|layer|mask|toast|alert|弹窗|提示|题目|quiz/i.test(cls);
      const cs = getComputedStyle(el);
      if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) < 0.05) return false;
      if (nameHit) return true;
      const z = parseInt(cs.zIndex || '0', 10) || 0;
      return (cs.position === 'fixed') && z >= 900;
    } catch (e) { return false; }
  };
  const mo = new MutationObserver((ms) => {
    for (const m of ms) {
      if (m.type === 'attributes') {          // 弹窗常常只是把已有的 div 显示出来
        if (overlay(m.target)) { bump('dialog'); return; }
        continue;
      }
      for (const node of m.addedNodes) {
        if (!node || node.nodeType !== 1) continue;
        if (overlay(node)) { bump('dialog'); return; }
        try {
          const kids = node.querySelectorAll('[class],[id],[role]');
          for (let i = 0; i < kids.length && i < 60; i++) {
            if (overlay(kids[i])) { bump('dialog'); return; }
          }
        } catch (e) {}
      }
    }
  });
  const start = () => {
    try {
      mo.observe(document.documentElement, {
        childList: true, subtree: true, attributes: true,
        attributeFilter: ['class', 'style', 'hidden', 'aria-hidden']
      });
    } catch (e) {}
  };
  if (document.documentElement) start(); else addEventListener('DOMContentLoaded', start);
  document.addEventListener('ended', () => bump('video_end'), true);
  document.addEventListener('error', (e) => { if (e.target && e.target.tagName === 'VIDEO') bump('video_error'); }, true);
  let u = location.href;
  setInterval(() => { if (location.href !== u) { u = location.href; bump('nav'); } }, 700);
})();
"""

KEYCODES = {
    "Enter": 13, "Tab": 9, "Escape": 27, "Space": 32,
    "ArrowUp": 38, "ArrowDown": 40, "ArrowLeft": 37, "ArrowRight": 39,
    "Backspace": 8, "Delete": 46, "Home": 36, "End": 35, "PageDown": 34, "PageUp": 33,
}


class _DotNetThread(threading.Thread):
    """在独立的 STA 线程里跑 WinForms + WebView2 消息循环。"""

    def __init__(self, data_dir: Path, on_event):
        super().__init__(daemon=True)
        self.data_dir = str(data_dir)
        self.on_event = on_event
        self.form = None
        self.wv = None
        self.core = None
        self.hwnd = 0
        self.sched = None
        self.ready = threading.Event()
        self.error = ""
        self.url = ""
        self.title = ""
        self.loading = False
        self._closing = False

    # ---------- 线程主体

    def run(self):
        try:
            ctypes.windll.ole32.CoInitializeEx(None, 0x2)  # COINIT_APARTMENTTHREADED
            _load_dotnet()
            from System.Threading.Tasks import TaskScheduler
            from System.Windows.Forms import (Application, DockStyle, Form,
                                              FormBorderStyle, FormStartPosition)
            from Microsoft.Web.WebView2.WinForms import CoreWebView2CreationProperties, WebView2

            form = Form()
            form.FormBorderStyle = FormBorderStyle(0)  # None
            form.ShowInTaskbar = False
            form.StartPosition = FormStartPosition.Manual
            form.Location = __import__("System.Drawing", fromlist=["Point"]).Point(-3000, -3000)
            form.Width, form.Height = 1000, 720
            form.Text = "webassistant"

            wv = WebView2()
            wv.Dock = DockStyle.Fill
            props = CoreWebView2CreationProperties()
            props.UserDataFolder = self.data_dir
            props.AdditionalBrowserArguments = (
                "--disable-features=ElasticOverscroll,CalculateNativeWinOcclusion "
                "--disable-backgrounding-occluded-windows "
                "--disable-renderer-backgrounding "
                "--disable-background-timer-throttling "
                "--autoplay-policy=no-user-gesture-required"
            )
            wv.CreationProperties = props
            form.Controls.Add(wv)
            wv.CoreWebView2InitializationCompleted += self._on_init

            self.form, self.wv = form, wv
            form.Show()
            self.hwnd = int(form.Handle.ToInt64())
            self.sched = TaskScheduler.FromCurrentSynchronizationContext()
            wv.EnsureCoreWebView2Async(None)
            Application.Run(form)
        except Exception as exc:  # pragma: no cover
            self.error = f"{type(exc).__name__}: {exc}"
            self.on_event("failed", self.error)
            self.ready.set()

    # ---------- 初始化与事件（都在 WinForms 线程）

    def _on_init(self, sender, args):
        if not args.IsSuccess or args.InitializationException is not None:
            self.error = str(args.InitializationException) or "WebView2 初始化失败"
            self.ready.set()
            self.on_event("failed", self.error)
            return
        core = self.wv.CoreWebView2
        self.core = core
        try:
            core.Settings.AreDevToolsEnabled = False
            core.Settings.AreDefaultContextMenusEnabled = True
            core.Settings.IsStatusBarEnabled = False
            core.Settings.AreBrowserAcceleratorKeysEnabled = True
        except Exception:
            pass
        core.NavigationStarting += self._on_nav_start
        core.NavigationCompleted += self._on_nav_done
        core.SourceChanged += self._on_source
        core.DocumentTitleChanged += self._on_title
        core.NewWindowRequested += self._on_new_window
        core.ProcessFailed += self._on_process_failed
        self._apply_watch()
        self.ready.set()
        self.on_event("ready", None)

    def _apply_watch(self):
        """装页面变化监视器：弹窗/遮罩/视频结束/换页 都记到 window.__wpWatch。"""
        try:
            self.core.AddScriptToExecuteOnDocumentCreatedAsync(WATCH_JS)
        except Exception:
            pass

    def _on_nav_start(self, sender, args):
        self.loading = True
        self.on_event("started", args.Uri)

    def _on_nav_done(self, sender, args):
        self.loading = False
        try:
            self.url = str(sender.Source)
        except Exception:
            pass
        self.on_event("finished", bool(args.IsSuccess))

    def _on_source(self, sender, args):
        try:
            self.url = str(sender.Source)
            self.on_event("url", self.url)
        except Exception:
            pass

    def _on_title(self, sender, args):
        try:
            self.title = str(sender.DocumentTitle)
            self.on_event("title", self.title)
        except Exception:
            pass

    def _on_new_window(self, sender, args):
        # 新窗口在同一个视图里打开，自动化窗口不会丢
        try:
            args.Handled = True
            uri = str(args.Uri)
            if not uri or uri == "about:blank" or uri.startswith("javascript:"):
                self.on_event("newwindow", "(blank)")
                return
            self.on_event("newwindow", uri)
            self.form.BeginInvoke(__import__("System", fromlist=["Action"]).Action(
                lambda: self.core.Navigate(uri)))
        except Exception:
            pass

    def _on_process_failed(self, sender, args):
        self.on_event("failed", str(getattr(args, "Reason", "process failed")))

    # ---------- 调用入口（从别的线程 marshal 到 WinForms 线程）

    def _invoke(self, fn, timeout=30):
        if self.form is None:
            raise RuntimeError("浏览器未初始化")
        box, done = [], threading.Event()

        def wrap():
            try:
                box.append(fn())
            except Exception as exc:
                box.append(exc)
            finally:
                done.set()

        from System import Action
        self.form.Invoke(Action(wrap))
        if not done.wait(timeout):
            raise TimeoutError("WebView2 调用超时")
        if box and isinstance(box[0], Exception):
            raise box[0]
        return box[0] if box else None

    def _await_task(self, start, timeout=30):
        """在 WinForms 线程启动 Task，用同步上下文取回结果。"""
        from System import Action
        from System.Threading.Tasks import Task

        box, done = [], threading.Event()

        def cont(task):
            try:
                box.append(task.Result)
            except Exception as exc:
                box.append(exc)
            finally:
                done.set()

        def kick():
            task = start()
            task.ContinueWith(Action[Task](cont), self.sched)

        self.form.Invoke(Action(kick))
        if not done.wait(timeout):
            raise TimeoutError("WebView2 Task 超时")
        if box and isinstance(box[0], Exception):
            raise box[0]
        return box[0] if box else None

    # ---------- 对外操作

    def navigate(self, url: str):
        self._invoke(lambda: self.core.Navigate(url))

    def go_back(self):
        self._invoke(lambda: self.core.GoBack() if self.core.CanGoBack else None)

    def go_forward(self):
        self._invoke(lambda: self.core.GoForward() if self.core.CanGoForward else None)

    def reload(self):
        self._invoke(lambda: self.core.Reload())

    def js(self, script: str, timeout=25):
        raw = self._await_task(lambda: self.wv.ExecuteScriptAsync(script), timeout)
        if raw is None:
            return None
        try:
            return json.loads(raw) if isinstance(raw, str) else raw
        except Exception:
            return raw

    def cdp(self, method: str, params: dict, timeout=25):
        raw = self._await_task(
            lambda: self.core.CallDevToolsProtocolMethodAsync(method, json.dumps(params)), timeout)
        try:
            return json.loads(raw) if isinstance(raw, str) else raw
        except Exception:
            return raw

    def screenshot(self, timeout=30) -> QImage:
        res = self.cdp("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": False},
                       timeout)
        data = (res or {}).get("data")
        if not data:
            raise RuntimeError("截图失败：%s" % res)
        img = QImage()
        img.loadFromData(base64.b64decode(data), "PNG")
        if img.isNull():
            raise RuntimeError("截图解码失败")
        return img

    def wheel(self, x: float, y: float, dy: float):
        self.cdp('Input.dispatchMouseEvent', dict(type='mouseWheel', x=x, y=y, deltaX=0, deltaY=dy))

    def click(self, x: float, y: float):
        base = dict(x=float(x), y=float(y), button='left', clickCount=1)
        self.cdp('Input.dispatchMouseEvent', dict(base, type='mousePressed', buttons=1))
        self.cdp('Input.dispatchMouseEvent', dict(base, type='mouseReleased', buttons=0))

    def type_text(self, text: str, enter: bool = False):
        self.cdp("Input.insertText", {"text": text})
        if enter:
            self.press("Enter")

    def press(self, key: str):
        code = KEYCODES.get(key, 0)
        for t in ("keyDown", "keyUp"):
            self.cdp("Input.dispatchKeyEvent", {
                "type": t, "key": key, "code": key, "windowsVirtualKeyCode": code,
                "nativeVirtualKeyCode": code, "text": "\r" if key == "Enter" else "",
            })

    def embed(self, host_hwnd: int, width: int, height: int):
        hwnd = self.hwnd
        style = user32.GetWindowLongW(hwnd, GWL_STYLE)
        style = (style & ~(WS_CAPTION | WS_THICKFRAME | WS_POPUP)) | WS_CHILD
        user32.SetWindowLongW(hwnd, GWL_STYLE, style)
        user32.SetParent(hwnd, wintypes.HWND(host_hwnd))
        user32.SetWindowPos(hwnd, None, 0, 0, int(width), int(height),
                            SWP_FRAMECHANGED | SWP_NOZORDER | SWP_SHOWWINDOW)
        user32.ShowWindow(hwnd, 5)

    def resize(self, width: int, height: int):
        """改外框尺寸（控件 Dock=Fill 会跟着走）。"""
        if not self.hwnd:
            return
        w, h = int(width), int(height)
        if w < 50 or h < 50:
            return
        user32.SetWindowPos(self.hwnd, None, 0, 0, w, h, SWP_NOZORDER | SWP_FRAMECHANGED)

    def shutdown(self):
        """异步关闭 WinForms 窗体：form.Invoke 在消息循环停住时会永久阻塞，导致进程退不掉。"""
        self._closing = True
        if self.form is None:
            return
        try:
            from System import Action
            self.form.BeginInvoke(Action(lambda: self.form.Close()))
        except Exception:
            pass


class _Job(QRunnable):
    def __init__(self, fn, bridge):
        super().__init__()
        self.fn = fn
        self.bridge = bridge

    def run(self):
        try:
            self.bridge.done.emit(self.fn())
        except Exception as exc:
            self.bridge.failed.emit(f"{type(exc).__name__}: {exc}")


class _Bridge(QObject):
    done = Signal(object)
    failed = Signal(str)


class Browser(QObject):
    """对 UI/Agent 暴露的浏览器对象。"""

    ready = Signal()
    failed = Signal(str)
    load_started = Signal()
    load_finished = Signal(bool)
    url_changed = Signal(str)
    title_changed = Signal(str)
    new_window = Signal(str)
    page_changed = Signal(str)

    def __init__(self, data_dir: Path, parent=None):
        super().__init__(parent)
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._thread = _DotNetThread(self.data_dir, self._on_event)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(4)
        self._started = False
        self._url = ""
        self._ready = False
        self._pending_url = None
        self._keep_controls = False
        self.ready.connect(self._flush_navigation)
        self.load_finished.connect(self._update_controls)

    def _flush_navigation(self):
        target, self._pending_url = self._pending_url, None
        if target:
            self.navigate(target)

    def _update_controls(self, ok=True):
        if ok and self._keep_controls and self._ready:
            self._run(lambda: self._thread.js(KEEP_CSS_JS))

    def set_keep_controls(self, on):
        self._keep_controls = bool(on)
        self._update_controls()

    def is_ready(self) -> bool:
        return self._ready

    # ---------- 生命周期

    def start(self):
        if self._started:
            return
        self._started = True
        self._thread.start()

    def wait_ready(self, timeout=20) -> bool:
        return self._thread.ready.wait(timeout)

    @property
    def hwnd(self) -> int:
        return self._thread.hwnd

    def is_alive(self) -> bool:
        return self._thread.is_alive()

    def shutdown(self):
        self._keep_controls = False
        try:
            self._pool.clear()
            self._pool.waitForDone(1200)
        except Exception:
            pass
        try:
            self._thread.shutdown()
        except Exception:
            pass

    # ---------- 事件转发（WinForms 线程 -> Qt 信号）

    def _on_event(self, name, payload):
        if name == "ready":
            self._ready = True
            self.ready.emit()
        elif name == "started":
            self.load_started.emit()
        elif name == "finished":
            self.load_finished.emit(bool(payload))
        elif name == "url":
            self._url = payload or ""
            self.url_changed.emit(self._url)
        elif name == "title":
            self.title_changed.emit(payload or "")
        elif name == "newwindow":
            self.new_window.emit(payload or "")
        elif name == "failed":
            self.failed.emit(payload or "浏览器进程异常")

    # ---------- 同步小操作（不阻塞页面）

    def navigate(self, url: str):
        self._pending_url = url
        if not self._ready:
            return
        self._pending_url = None
        self._thread.navigate(url)

    def back(self):
        self._thread.go_back()

    def forward(self):
        self._thread.go_forward()

    def reload(self):
        self._thread.reload()

    def current_url(self) -> str:
        return self._thread.url or self._url or (self._pending_url or "")

    def is_loading(self) -> bool:
        return self._thread.loading

    # ---------- 异步调用

    def _run(self, fn, callback=None, error=None):
        bridge = _Bridge(self)
        if callback:
            bridge.done.connect(callback)
        if error:
            bridge.failed.connect(error)
        bridge.done.connect(bridge.deleteLater)
        bridge.failed.connect(bridge.deleteLater)
        self._pool.start(_Job(fn, bridge))
        return bridge

    def js_async(self, script: str, callback, error=None):
        return self._run(lambda: self._thread.js(script), callback, error)

    def shot_async(self, callback, error=None):
        return self._run(lambda: self._thread.screenshot(), callback, error)

    def click_async(self, x: float, y: float, callback=None, error=None):
        return self._run(lambda: (self._thread.click(x, y), True)[1], callback, error)

    def type_async(self, text: str, enter: bool = False, callback=None, error=None):
        return self._run(lambda: (self._thread.type_text(text, enter), True)[1], callback, error)

    def key_async(self, key: str, callback=None, error=None):
        return self._run(lambda: (self._thread.press(key), True)[1], callback, error)

    def wheel_async(self, x: float, y: float, dy: float, callback=None, error=None):
        def job():
            self._thread.wheel(float(x), float(y), float(dy))
            return True
        return self._run(job, callback, error)


class BrowserView(QWidget):
    """把 WebView2 的窗口嵌进 Qt 控件里，尺寸跟着走。"""

    def __init__(self, data_dir: Path, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_NativeWindow, True)
        self.setAttribute(Qt.WA_OpaquePaintEvent, True)
        self.setStyleSheet("background:#eff3f5;")
        self.browser = Browser(data_dir, self)
        self._embedded = False
        self._embed_timer = QTimer(self)
        self._embed_timer.setInterval(150)
        self._embed_timer.timeout.connect(self._try_embed)
        self._last_size = (0, 0)
        # 布局落定/窗口缩放后总要再同步一次，否则 WebView2 会停在 embed 那一刻的尺寸（四周留黑边）
        self._size_timer = QTimer(self)
        self._size_timer.setInterval(600)
        self._size_timer.timeout.connect(self._sync_size)
        self.browser.failed.connect(self._on_fail)

    def showEvent(self, event):
        super().showEvent(event)
        self.browser.start()
        self._embed_timer.start()
        self._size_timer.start()
        QTimer.singleShot(60, self._try_embed)

    def _on_fail(self, msg: str):
        self.setStyleSheet("background:#fff3ed;")
        self.setToolTip("WebView2 启动失败：" + msg)

    def _try_embed(self):
        if self._embedded:
            self._embed_timer.stop()
            return
        if not self.browser.hwnd:
            return
        dpr = self.devicePixelRatioF() or 1.0
        try:
            # 子窗口是物理像素：必须乘 dpr，否则内容只画到逻辑尺寸，右边/下边留大片黑
            self.browser._thread.embed(int(self.winId()),
                                       int(self.width() * dpr), int(self.height() * dpr))
            self._embedded = True
            self._embed_timer.stop()
        except Exception as exc:
            self.setToolTip("嵌入失败：%s" % exc)

    def _sync_size(self):
        if not self._embedded:
            return
        dpr = self.devicePixelRatioF() or 1.0
        size = (int(self.width() * dpr), int(self.height() * dpr))
        if size == self._last_size or size[0] < 50 or size[1] < 50:
            return
        self._last_size = size
        try:
            self.browser._thread.resize(size[0], size[1])
        except Exception:
            pass

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._embedded:
            self._last_size = (0, 0)          # 强制下一次 timer/resize 同步
            self._sync_size()

    def shutdown(self):
        self.browser.shutdown()
