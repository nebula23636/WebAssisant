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
import math
import os
import random
import re
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

import stealth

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


_KEEP_CSS_TMPL = r"""
(() => {
  const KCTL = '__KEEPCTL__', KCSS = '__KEEPCSS__';
  if (!window[KCTL]) {
    window[KCTL] = setInterval(() => {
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
  if (!document.getElementById(KCSS)) {
    const st = document.createElement('style');
    st.id = KCSS;
    st.textContent = `
      video::-webkit-media-controls-panel { opacity: 1 !important; visibility: visible !important; }
      video::-webkit-media-controls { opacity: 1 !important; }`;
    (document.head || document.documentElement).appendChild(st);
  }
  return {ok: true, videos: document.querySelectorAll('video').length};
})()
"""
KEEP_CSS_JS = _KEEP_CSS_TMPL.replace("__KEEPCTL__", stealth.KEEP_CTL).replace("__KEEPCSS__", stealth.KEEP_CSS)

# 反检测指纹补丁（文档创建时注入）：
#  1) 抹掉 WebView2 特有对象 window.chrome.webview（普通 Edge 页面没有）
#  2) outerWidth / outerHeight 补出浏览器边框（WebView2 里 outer==inner 很扎眼），
#     并让这两个 getter 的 Function.prototype.toString 显示为原生
# 注：userAgentData.brands 的品牌已在请求层由 CDP Emulation.setUserAgentOverride 的
#     userAgentMetadata 处理干净（实测原生 getter、native frozen 数组），故不再用 JS 覆写。
HIDE_FP_JS = r"""
(() => {
  try {
    const c = window.chrome;
    if (c && 'webview' in c) { try { delete c.webview; } catch (e) {} }
    if (c && 'webview' in c) {
      try { Object.defineProperty(c, 'webview', {get: () => undefined, configurable: true, enumerable: false}); } catch (e) {}
    }
  } catch (e) {}
  try {
    const getW = function () { return window.innerWidth + 16; };
    const getH = function () { return window.innerHeight + 88; };
    Object.defineProperty(window, 'outerWidth', {get: getW, configurable: true});
    Object.defineProperty(window, 'outerHeight', {get: getH, configurable: true});
    const ts = Function.prototype.toString;
    const map = new Map();
    map.set(getW, 'function get outerWidth() { [native code] }');
    map.set(getH, 'function get outerHeight() { [native code] }');
    const masked = new Proxy(ts, {
      apply(target, thisArg, args) {
        const fn = (args && args.length) ? args[0] : thisArg;
        if (map.has(fn)) return map.get(fn);
        return Reflect.apply(target, thisArg, args);
      }
    });
    Object.defineProperty(Function.prototype, 'toString', {value: masked, writable: true, configurable: true, enumerable: false});
  } catch (e) {}
})();
"""

_WATCH_TMPL = r"""
(() => {
  if (window.__WATCH__) return;
  const init = {n: 0, kind: '', url: location.href, ts: Date.now()};
  try {
    Object.defineProperty(window, '__WATCH__',
      {value: init, writable: true, configurable: true, enumerable: false});
  } catch (e) { window.__WATCH__ = init; }
  let last = 0;
  const bump = (kind) => {
    const now = Date.now();
    if (now - last < 700) return;          // 限流，别刷屏
    last = now;
    window.__WATCH__ = {n: window.__WATCH__.n + 1, kind: kind, url: location.href, ts: now};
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
WATCH_JS = _WATCH_TMPL.replace("__WATCH__", stealth.WATCH)

# window.open 垫片：站点用 window.open()（无地址）再 document.write 表单/跳转来打开答题页；
# 嵌入浏览器没有真新窗口，这里把两种写法都接管成「在当前视图里完成」，登录态和 SPA 上下文不丢。
_OPEN_SHIM_TMPL = r"""
(() => {
  if (window.__SHIM__) return;
  try {
    Object.defineProperty(window, '__SHIM__', {value: true, writable: true, configurable: true, enumerable: false});
  } catch (e) { window.__SHIM__ = true; }
  try {
    Object.defineProperty(window, '__OPENED__', {value: '', writable: true, configurable: true, enumerable: false});
    Object.defineProperty(window, '__SHIMERR__', {value: '', writable: true, configurable: true, enumerable: false});
  } catch (e) {}
  // 记住“作业/考试”列表地址：答题页里的“返回作业考试”靠 window.close() / opener 回列表，
  // 同页打开没有真新窗口，得把这两种调用翻译成“回列表”，否则按钮看着像点不动。
  try {
    const remember = () => {
      const h = location.href;
      if (h.indexOf('webExamList') >= 0 && h.indexOf('dohomework') < 0) {
        sessionStorage.setItem('__FROM__', h);
      }
    };
    remember();
    window.addEventListener('hashchange', remember);
  } catch (e) {}
  try {
    window.close = function () {
      try {
        const back = sessionStorage.getItem('__FROM__');
        if (back) {
          location.replace(back);
          // 列表是 SPA，光换 hash 会把答题页的遮罩/状态留在 DOM 里（页面发灰、点不动），
          // 稍等一拍再硬刷新一次，拿一份干净的列表页。
          setTimeout(function () { try { location.reload(); } catch (e) {} }, 600);
          return;
        }
        if (document.referrer) { location.href = document.referrer; return; }
        history.back();
      } catch (e) {}
    };
  } catch (e) {}
  try {
    Object.defineProperty(window, 'opener', {
      configurable: true,
      get() {
        return {
          closed: false, focus() {}, close() {},
          location: {
            get href() { return location.href; },
            set href(u) { location.href = String(u); },
            replace(u) { location.replace(String(u)); },
          },
        };
      },
    });
  } catch (e) {}
  // 站点常用两种写法：window.open(url) 和 window.open() 然后往新窗口里写表单/改 location。
  // 两种都接管成“在当前视图里完成”，自动化上下文和登录态都不会丢。
  function makeFake() {
    let buf = '';
    function flush() {
      if (!buf) return;
      const html = buf; buf = '';
      try {
        const tmp = document.createElement('div');
        tmp.innerHTML = html;
        const f = tmp.querySelector('form');
        if (f) { document.body.appendChild(f); f.submit(); return; }
        const a = tmp.querySelector('a[href]');
        if (a) location.href = a.href;
      } catch (e) { try { window.__SHIMERR__ = String(e); } catch (e2) {} }
    }
    const doc = {
      write(h) { buf += h; }, writeln(h) { buf += h + '\n'; }, close() { flush(); },
      open() { return doc; }, body: {}, head: {}, documentElement: {},
      createElement(t) { return document.createElement(t); },
      getElementById() { return null; }, querySelector() { return null; },
      addEventListener() {}, removeEventListener() {},
    };
    const w = { closed: false, close() {}, focus() {}, blur() {}, opener: window,
                frames: [], postMessage() {}, document: doc,
                addEventListener() {}, removeEventListener() {} };
    try {
      Object.defineProperty(w, 'location', {
        get() { return window.location; },
        set(u) { try { location.href = String(u); } catch (e) {} },
        configurable: true,
      });
    } catch (e) {}
    return w;
  }
  const orig = window.open;
  window.open = function (url, name, feat) {
    try {
      const u = String(url || '');
      if (u && u !== 'about:blank' && !/^javascript:/i.test(u)) {
        try { window.__OPENED__ = u; } catch (e) {}
        location.href = u;
        return makeFake();
      }
      try { window.__OPENED__ = '(blank)'; } catch (e) {}
      return makeFake();
    } catch (e) {
      try { return orig ? orig.apply(window, arguments) : null; } catch (e2) { return null; }
    }
  };
})();
"""
OPEN_SHIM_JS = (_OPEN_SHIM_TMPL.replace("__SHIM__", stealth.OPEN_SHIM)
                .replace("__OPENED__", stealth.OPENED)
                .replace("__SHIMERR__", stealth.SHIM_ERR)
                .replace("__FROM__", stealth.FROM_URL))

# 页面注册 beforeunload 时，刷新会弹「重新加载站点？」，把整个 WebView2 卡死；
# 文档创建前就挂 capture 监听把页面自己的 beforeunload 拦掉。
NO_UNLOAD_JS = r"""
(function () {
  try {
    var stop = function (e) { try { e.stopImmediatePropagation(); } catch (_) {} };
    window.addEventListener('beforeunload', stop, true);
    window.addEventListener('unload', stop, true);
    try {
      Object.defineProperty(window, 'onbeforeunload', {
        configurable: true,
        get: function () { return null; },
        set: function (v) { /* 忽略页面的离开确认 */ }
      });
    } catch (_) {}
  } catch (_) {}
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
        # ---- 反检测 / 虚拟鼠标状态 ----
        self.hide_fp = True
        self.mouse = None
        self.home = None
        self.vw, self.vh = 1200.0, 800.0
        self.dvx = 0.0
        self.dvy = 0.0
        self.hold_mouse = False
        self.mouse_lock = threading.RLock()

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
        try:
            core.ScriptDialogOpening += self._on_script_dialog
        except Exception:
            pass
        self._apply_stealth()
        self._apply_watch()
        self._apply_emulation()
        self.ready.set()
        self.on_event("ready", None)

    def _apply_stealth(self):
        """反检测：抹掉 WebView2 指纹（window.chrome.webview / 品牌 / outer 尺寸）。"""
        if not self.hide_fp:
            return
        try:
            self.core.AddScriptToExecuteOnDocumentCreatedAsync(HIDE_FP_JS)
        except Exception:
            pass

    def _apply_watch(self):
        """装页面变化监视器 + window.open 垫片。"""
        try:
            self.core.AddScriptToExecuteOnDocumentCreatedAsync(WATCH_JS)
        except Exception:
            pass
        try:
            self.core.AddScriptToExecuteOnDocumentCreatedAsync(OPEN_SHIM_JS)
        except Exception:
            pass
        try:
            self.core.AddScriptToExecuteOnDocumentCreatedAsync(NO_UNLOAD_JS)
        except Exception:
            pass

    def _apply_emulation(self):
        """反检测：Client Hints(Sec-CH-UA) 换成普通 Edge 品牌表 + 让页面以为前台活跃。"""
        if self.hide_fp:
            try:
                ua = str(self.core.Settings.UserAgent or "")
                m = re.search(r"Chrome/(\d+)", ua)
                major = int(m.group(1)) if m else 159
                ver = "%d.0.0.0" % major
                meta = {
                    "brands": [{"brand": "Chromium", "version": str(major)},
                               {"brand": "Not/A)Brand", "version": "8"},
                               {"brand": "Microsoft Edge", "version": str(major)}],
                    "fullVersionList": [{"brand": "Chromium", "version": ver},
                                        {"brand": "Not/A)Brand", "version": "8.0.0.0"},
                                        {"brand": "Microsoft Edge", "version": ver}],
                    "platform": "Windows", "platformVersion": "19.0.0", "architecture": "x86",
                    "model": "", "mobile": False, "bitness": "64", "wow64": False,
                }
                self.core.CallDevToolsProtocolMethodAsync(
                    "Emulation.setUserAgentOverride",
                    json.dumps({"userAgent": ua, "userAgentMetadata": meta}))
            except Exception:
                pass
        try:
            self.core.CallDevToolsProtocolMethodAsync("Emulation.setFocusEmulationEnabled", '{"enabled": true}')
        except Exception:
            pass
        try:
            self.core.CallDevToolsProtocolMethodAsync("Page.setWebLifecycleState", '{"state": "active"}')
        except Exception:
            pass

    def _on_nav_start(self, sender, args):
        self.loading = True
        self._apply_emulation()          # 导航后重新铺一遍（新文档 / 新渲染进程）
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

    def _on_script_dialog(self, sender, args):
        """原生 alert/confirm/beforeunload 自动点掉。"""
        try:
            kind = str(getattr(args, "Kind", "") or "")
            self.on_event("dialog", kind)
            args.Accept()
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

    # ---------- 虚拟鼠标（CDP Input 合成；拟人轨迹 / 按压时长 / 悬停） ----------

    def _init_mouse(self):
        if self.mouse is not None:
            return
        vp = None
        try:
            vp = self.js("({w: innerWidth, h: innerHeight})")
        except Exception:
            vp = None
        w = float((vp or {}).get("w") or 1200)
        h = float((vp or {}).get("h") or 800)
        if w < 10 or h < 10:
            w, h = 1200.0, 800.0
        self.vw, self.vh = w, h
        self.mouse = (random.uniform(w * 0.3, w * 0.7), random.uniform(h * 0.3, h * 0.7))
        self.home = self.mouse

    def _move_path(self, tx: float, ty: float):
        """二次贝塞尔 + smoothstep + 轻微抖动；偶发过冲回弹。"""
        x0, y0 = self.mouse
        dx, dy = tx - x0, ty - y0
        dist = math.hypot(dx, dy)
        if dist < 2:
            return [(float(tx), float(ty))]
        steps = max(6, min(28, int(dist / 26) + random.randint(4, 9)))
        off = random.uniform(-0.24, 0.24) * dist
        if dist > 120 and random.random() < 0.35:            # 大跨度偶尔绕大弧
            off += (1 if random.random() < 0.5 else -1) * random.uniform(0.10, 0.22) * dist
        cx = (x0 + tx) / 2 - (dy / dist) * off
        cy = (y0 + ty) / 2 + (dx / dist) * off
        pts = []
        for i in range(1, steps + 1):
            t = i / steps
            e = t * t * (3.0 - 2.0 * t)                      # 缓入缓出
            px = (1 - e) ** 2 * x0 + 2 * (1 - e) * e * cx + e * e * tx
            py = (1 - e) ** 2 * y0 + 2 * (1 - e) * e * cy + e * e * ty
            pts.append((px + random.uniform(-0.8, 0.8), py + random.uniform(-0.8, 0.8)))
        if dist > 60 and random.random() < 0.5:              # 末尾过冲一下再回正
            k = random.uniform(0.04, 0.09)
            pts.insert(-1, (tx + (tx - cx) * k, ty + (ty - cy) * k))
        return pts

    def _move_pt(self, tx: float, ty: float):
        self._init_mouse()
        for px, py in self._move_path(float(tx), float(ty)):
            self.cdp("Input.dispatchMouseEvent",
                     {"type": "mouseMoved", "x": px, "y": py, "button": "none", "buttons": 0})
            time.sleep(random.uniform(0.006, 0.028))
            if random.random() < 0.06:                       # 偶发一顿（人手停顿）
                time.sleep(random.uniform(0.03, 0.12))
            self.mouse = (float(px), float(py))
        self.home = (float(tx), float(ty))

    def move_to(self, tx: float, ty: float):
        with self.mouse_lock:
            self._move_pt(tx, ty)

    def idle_move(self):
        """空闲时偶发小幅挪动（不再固定节奏抖）。"""
        with self.mouse_lock:
            if self.hold_mouse or self.mouse is None:
                return
            x, y = self.mouse
            x = min(max(x + random.uniform(-6, 6), 2.0), self.vw - 2.0)
            y = min(max(y + random.uniform(-4, 4), 2.0), self.vh - 2.0)
            self.cdp("Input.dispatchMouseEvent",
                     {"type": "mouseMoved", "x": x, "y": y, "button": "none", "buttons": 0})
            self.mouse = (x, y)

    def wheel(self, x: float, y: float, dy: float):
        with self.mouse_lock:
            self._move_pt(float(x), float(y))
            time.sleep(random.uniform(0.05, 0.16))
            dy = float(dy)
            parts = 1
            if abs(dy) > 600:
                parts = max(2, min(4, int(abs(dy) // 500)))
            for i in range(parts):
                self.cdp('Input.dispatchMouseEvent', dict(
                    type='mouseWheel', x=float(x), y=float(y),
                    deltaX=0, deltaY=dy / parts, button='none', buttons=0))
                if i < parts - 1:
                    time.sleep(random.uniform(0.03, 0.09))

    def click(self, x: float, y: float):
        with self.mouse_lock:
            tx, ty = float(x), float(y)
            self._move_pt(tx, ty)
            time.sleep(random.uniform(0.06, 0.22))           # 到位后悬停一下再点
            base = dict(x=tx, y=ty, button='left', clickCount=1)
            self.cdp('Input.dispatchMouseEvent', dict(base, type='mouseMoved', button='none', buttons=0))
            time.sleep(random.uniform(0.03, 0.10))
            t0 = time.perf_counter()
            hold = random.uniform(0.06, 0.13)                # 按压时长 60~130ms
            self.cdp('Input.dispatchMouseEvent', dict(base, type='mousePressed', buttons=1))
            if random.random() < 0.5:                        # 按住期间 1~2px 轻移（人手很少绝对静止）
                self.cdp('Input.dispatchMouseEvent', dict(
                    base, type='mouseMoved', buttons=1,
                    x=tx + random.uniform(-1.5, 1.5), y=ty + random.uniform(-1.5, 1.5)))
            rest = hold - (time.perf_counter() - t0)
            if rest > 0:
                time.sleep(rest)
            self.cdp('Input.dispatchMouseEvent', dict(base, type='mouseReleased', buttons=0))
            self.mouse = (tx, ty)
            self.home = (tx, ty)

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
        self._idle_on = True
        self._idle_timer = QTimer(self)
        self._idle_timer.setSingleShot(True)
        self._idle_timer.timeout.connect(self._idle_tick)
        self.ready.connect(self._flush_navigation)
        self.ready.connect(self._start_idle)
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

    def _start_idle(self):
        if self._idle_on:
            self._idle_timer.start(random.randint(6000, 15000))

    def _idle_tick(self):
        if not self._idle_on or not self._ready:
            return
        try:
            # 真人发呆大多不动：只有约 45% 的时机挪一小下
            if random.random() < 0.45 and not self._thread.mouse_lock.locked():
                self._run(lambda: self._thread.idle_move())
        except Exception:
            pass
        self._idle_timer.start(random.randint(9000, 26000))

    def set_idle_mouse(self, on):
        """空闲微动开关（默认开）。"""
        self._idle_on = bool(on)
        if self._idle_on and self._ready:
            self._idle_timer.start(random.randint(6000, 15000))
        else:
            self._idle_timer.stop()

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
        elif name == "dialog":
            self.page_changed.emit("native")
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
