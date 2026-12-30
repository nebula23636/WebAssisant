"""Offline WebView2 smoke test, with optional captures of the real app client area."""

import json, ctypes, os, traceback
from ctypes import wintypes
from PySide6.QtCore import QObject, QTimer, QPoint, QUrl
from paths import HOME


class Smoke(QObject):
    def __init__(self, w):
        super().__init__(w)
        self.w = w
        self.b = w.browser
        self.testdir = HOME / "checks"
        self.testdir.mkdir(exist_ok=True)
        self.report = {}
        self.done = False
        self.stage = "start"
        self.capture = bool(os.getenv("WEBASSISTANT_CAPTURE") or os.getenv("WEBPILOT_ARK_CAPTURE"))

    def record(self, **kw):
        self.report.update(kw)
        (self.testdir / "check.json").write_text(
            json.dumps(self.report, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def begin(self):
        self.record(started=True)
        self.b.failed.connect(self.fail)
        self.b.load_finished.connect(self.loaded)
        QTimer.singleShot(30000, lambda: self.fail("Timeout: " + self.stage))

    def fail(self, reason):
        if self.done:
            return
        self.done = True
        self.record(result="fail", reason=str(reason))
        self.w.last_ok = False
        self.w.close()

    def loaded(self, ok):
        if self.done:
            return
        if not ok:
            return self.fail("load failed: " + self.stage)
        if self.stage == "start":
            self.stage = "layout"
            QTimer.singleShot(880, self.layout)
        elif self.stage == "link":
            self.stage = "read"
            QTimer.singleShot(260, lambda: self.b.js_async("document.title", self.end, self.fail))

    def layout(self):
        js = "[innerWidth,innerHeight,devicePixelRatio,document.title,document.querySelector('#painting')?.naturalWidth,document.querySelector('#clock')?.textContent]"
        self.b.js_async(js, self.measure, self.fail)

    def measure(self, value):
        try:
            v = self.w.view
            ratio = v.devicePixelRatioF()
            r = wintypes.RECT()
            ctypes.windll.user32.GetClientRect(self.b.hwnd, ctypes.byref(r))
            self.record(
                web=value,
                native=[r.right, r.bottom],
                qt=[v.width(), v.height(), ratio],
                embedded=v._embedded,
            )
            assert value[3] == "起始页" and value[4] > 1000 and value[5], value
            assert (
                v._embedded
                and abs(r.right - v.width() * ratio) < 3
                and abs(r.bottom - v.height() * ratio) < 3
            )
            assert abs(value[0] - v.width()) <= 3 and abs(value[1] - v.height()) <= 3
            assert not self.w.key_edit.isVisible() and self.w.btn_start.isVisible()
            if self.capture:
                self.grab("main")
            self.w.btn_settings.click()
            QTimer.singleShot(390, self.settings)
        except Exception:
            self.fail(traceback.format_exc())

    def grab(self, name):
        win = self.w
        # A Qt widget grab omits child HWNDs. Capture only this window's client rectangle.
        s = win.screen()
        origin = win.mapToGlobal(QPoint(0, 0)) - s.geometry().topLeft()
        pix = s.grabWindow(0, origin.x(), origin.y(), win.width(), win.height())
        assert not pix.isNull() and pix.save(str(self.testdir / (name + ".png")))
        self.record(**{name: [pix.width(), pix.height()]})

    def settings(self):
        try:
            assert self.w.key_edit.isVisible() and not self.w.task_edit.isVisible()
            if self.capture:
                self.grab("settings")
            self.w.btn_return.click()
            self.record(settings_open_and_return=True)
            self.w.task_edit.setPlainText("检查起始页输入框")
            self.w.combo_mode.setCurrentIndex(1)
            self.b.shot_async(self.image, self.fail)
        except Exception:
            self.fail(traceback.format_exc())

    def image(self, image):
        if image.isNull():
            return self.fail("empty webview image")
        self.record(web_capture=[image.width(), image.height()])
        self.stage = "type"
        self.b.js_async(
            "document.getElementById('query').focus();document.activeElement.id", self.type_here, self.fail
        )

    def type_here(self, focus):
        if focus != "query":
            return self.fail("no input")
        self.b.type_async("WebPilot", False, self.typed, self.fail)

    def typed(self, _):
        self.b.js_async("document.getElementById('query').value", self.clicked_input, self.fail)

    def clicked_input(self, value):
        if value != "WebPilot":
            return self.fail("type check failed")
        self.record(input=True)
        self.stage = "navigate"
        dest = self.testdir / "target.html"
        dest.write_text("<!DOCTYPE html><title>WebPilot-local-check</title><h1>OK</h1>", encoding="utf-8")
        script = (
            """(() => {const a=document.createElement('a');a.textContent='Test';a.href=%s;a.style='position:fixed;inset:0 auto auto 0;width:110px;height:48px';document.body.append(a);return a.offsetWidth})()"""
            % json.dumps(QUrl.fromLocalFile(str(dest)).toString())
        )
        self.b.js_async(script, self.follow, self.fail)

    def follow(self, width):
        self.stage = "link"
        self.b.click_async(width / 2, 23, None, self.fail)

    def end(self, title):
        if title != "WebPilot-local-check":
            return self.fail("unexpected title")
        self.record(click_navigation=True, result="pass")
        self.done = True
        self.w.last_ok = True
        QTimer.singleShot(100, self.w.close)
