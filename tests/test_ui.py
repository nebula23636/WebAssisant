"""Regression check for the two-pane shell. Run with unittest discover -s tests."""

import os, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch

sandbox = tempfile.TemporaryDirectory()
os.environ.update(
    QT_QPA_PLATFORM="offscreen",
    WEBPILOT_ARK_HOME=sandbox.name,
    WEBASSISTANT_DATA_DIR=sandbox.name,
    WEBPILOT_DATA_DIR=sandbox.name,
)
root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from PySide6.QtWidgets import QApplication, QMainWindow
from PySide6.QtCore import QPoint
import ui
from browser import BrowserView, Browser

app = QApplication.instance() or QApplication([])


class Shell(unittest.TestCase):
    def setUp(self):
        # Headless runs must not import personal browser data or start a shutdown watchdog.
        for guard in (
            patch.object(sys, "argv", ["offline-tests", "--selftest"]),
            patch.object(ui.MainWindow, "_force_die", staticmethod(lambda: None)),
            patch.object(Browser, "shutdown", lambda self: None),
        ):
            guard.start()
            self.addCleanup(guard.stop)

    def test_selftest_is_offline_and_does_not_touch_personal_data(self):
        w = self.desktop()
        self.assertTrue(w._selftest)
        self.assertFalse(w.browser._started)
        self.assertFalse(w._upd_timer.isActive())
        self.assertFalse(hasattr(w, "btn_sync"))
        self.assertTrue(w.btn_update.isEnabled())

    def test_budget_modes_and_legacy_profiles(self):
        w = self.desktop()
        self.assertEqual(w.combo_mode.currentData(), "annotated")
        self.assertEqual(w.spin_replay.value(), 0)
        self.assertEqual(w.spin_requests.value(), 0)
        self.assertEqual(w.spin_tokens.value(), 0)
        w._restore(dict(vision_mode_v2="hybrid", replay_images=2, max_steps=30))
        self.assertEqual(w.combo_mode.currentData(), "hybrid")
        self.assertEqual(w.spin_replay.value(), 2)
        for mode in ("dom_only", "adaptive"):
            with self.subTest(mode=mode):
                idx = w.combo_mode.findData(mode)
                self.assertGreaterEqual(idx, 0)
                w.combo_mode.setCurrentIndex(idx)
                self.assertFalse(w.spin_replay.isEnabled())
                w.spin_requests.setValue(24)
                w.spin_tokens.setValue(72000)
                opts = w._snapshot()
                w._restore({})
                w._restore(opts)
                self.assertEqual(w.combo_mode.currentData(), mode)
                self.assertEqual(w.spin_tokens.value(), 72000)
                self.assertEqual(w.spin_requests.value(), 24)
                self.assertEqual(w._snapshot()["token_budget"], 72000)
                self.assertEqual(w._snapshot()["max_requests"], 24)
                w.combo_mode.setCurrentIndex(w.combo_mode.findData("dom"))
                self.assertTrue(w.spin_replay.isEnabled())

    def test_budget_usage_and_settings_fit(self):
        w = self.desktop()
        w.resize(850, 565)
        w.split.setSizes([503, 346])
        self.assertTrue(hasattr(w, "usage_label"))
        w.show_usage(3, 4, 12000, 1)
        app.processEvents()
        self.assertIn("12,000", w.usage_label.text())
        self.assertIn("3", w.usage_label.text())
        self.assertIn("未知", w.usage_label.toolTip())
        w.btn_settings.click()
        app.processEvents()
        self.assertEqual(w.config_scroll.horizontalScrollBar().maximum(), 0)
        self.assertGreater(w.spin_tokens.lineEdit().width(), 80)
        self.assertTrue(w.save_btn.isVisible())

    def test_main_is_a_workspace_not_a_settings_form(self):
        # Build the panel alone; no browser data or browser threads needed.
        class PanelOnly(ui.MainWindow):
            def __init__(self):
                QMainWindow.__init__(self)
                self.settings = {}
                self.agent = None
                self.last_run_dir = None
                self._selftest = True
                self.browser = Browser(Path(sandbox.name) / "panel", self)
                self.central = self._build_panel()
                self.setCentralWidget(self.central)

        w = PanelOnly()
        w.resize(380, 702)
        w.show()
        app.processEvents()
        self.assertTrue(w.task_edit.isVisible() and w.btn_start.isVisible())
        self.assertFalse(w.browser._started, "native browser must not start underneath the panel")
        self.assertFalse(w.key_edit.isVisible(), "Provider, endpoint and key should not fill the task page")
        self.assertFalse(w.thumb.isVisible(), "Do not reserve an empty image on the main page")
        w.btn_settings.click()
        app.processEvents()
        self.assertTrue(w.key_edit.isVisible() and w.model_edit.isVisible())
        self.assertFalse(w.task_edit.isVisible())
        w.btn_return.click()
        app.processEvents()
        self.assertTrue(w.task_edit.isVisible())
        w.hide()
        w.deleteLater()

    def desktop(self):
        with patch.object(BrowserView, "showEvent", lambda w, e: None):
            w = ui.MainWindow()
            w._selftest = True
            w.show()
            for _ in range(4):
                app.processEvents()
        self.addCleanup(w.close)
        return w

    def test_responsive_layout_and_long_text(self):
        w = self.desktop()
        for width, height in [(1460, 866), (1100, 690), (850, 565)]:
            w.resize(width, height)
            w.split.setSizes([width - 349, 348])
            w.task_edit.clear()
            for _ in range(5):
                app.processEvents()
            initial = w.task_edit.height()
            w.task_edit.setPlainText("示例文字abc" * 499)
            for _ in range(7):
                app.processEvents()
            self.assertTrue(initial < w.task_edit.height() <= 172)
            self.assertGreater(w.task_edit.verticalScrollBar().maximum(), 0)
            self.assertEqual(w.task_scroll.horizontalScrollBar().maximum(), 0)
            self.assertLess(
                w.task_edit.mapTo(w, w.task_edit.rect().bottomLeft()).y(),
                w.combo_mode.mapTo(w, QPoint(0, 0)).y(),
            )
            self.assertLess(
                w.btn_start.mapTo(w, w.btn_start.rect().bottomLeft()).y(),
                w.step_label.mapTo(w, QPoint(0, 0)).y(),
            )
            print(
                width,
                height,
                "panel",
                w.panel.width(),
                "text",
                initial,
                "->",
                w.task_edit.height(),
                "log",
                w.log_view.height(),
                "overflow",
                w.task_scroll.verticalScrollBar().maximum(),
            )
        w.btn_settings.click()
        app.processEvents()
        self.assertEqual(w.config_scroll.horizontalScrollBar().maximum(), 0)
        self.assertGreater(w.config_scroll.verticalScrollBar().maximum(), 0)
        self.assertTrue(w.save_btn.isVisible())
        w.save_btn.click()
        app.processEvents()
        self.assertEqual(w.task_count.text(), str(len(w.task_edit.toPlainText())) + " 字")

    def test_wait_and_preview(self):
        w = self.desktop()
        w.show_step(5, 20)
        w._on_wait_started(120)
        w._on_wait_tick(60)
        app.processEvents()
        self.assertTrue(w.wait_bar.isVisible())
        self.assertEqual(w.wait_bar.value(), 500)
        self.assertEqual(w.step_bar.value(), 250)
        self.assertIn("01:00", w.wait_label.text())
        self.assertIn("02:00", w.wait_label.text())
        w._on_wait_end()
        self.assertTrue(w.wait_area.isHidden())
        w.tab_preview.click()
        self.assertTrue(w.thumb.isVisible())
        w.tab_log.click()
        w.append_log("<b>testing</b>")
        self.assertIn("<b>testing</b>", w.log_view.toPlainText())
        w.clear_log.click()
        self.assertTrue(w.log_view.document().isEmpty())
        w.btn_panel.click()
        self.assertTrue(w.panel.isHidden())
        w.btn_panel.click()
        self.assertTrue(w.panel.isVisible())
        self.assertFalse(w.browser._started, "offscreen test started an actual CLR thread on reshow")

    def test_profile_round_trip(self):
        w = self.desktop()
        w.profiles["方案乙"] = {"task": "新任务", "vision_mode_v2": "pure", "max_steps": 12}
        w._refresh_profiles()
        w.task_edit.setPlainText("原任务")
        w.spin_steps.setValue(80)
        w.combo_profile.setCurrentIndex(1)
        self.assertEqual(w.task_edit.toPlainText(), "新任务")
        self.assertEqual(w.combo_mode.currentData(), "pure")
        w.combo_profile.setCurrentIndex(0)
        self.assertEqual(w.spin_steps.value(), 80)
        self.assertEqual(w.task_edit.toPlainText(), "原任务")
        self.assertEqual(w.combo_mode.currentData(), "annotated")
        self.assertNotIn("api_key", w._snapshot())

    def test_readable_stepper_and_unclipped_scheme(self):
        w = self.desktop()
        for width in (346, 398, 520):
            w.split.setSizes([w.width() - width, width])
            app.processEvents()
            self.assertLess(
                w.combo_profile.mapTo(w.panel, w.combo_profile.rect().topRight()).x(),
                w.more.mapTo(w.panel, QPoint(0, 0)).x(),
            )
            self.assertLess(w.more.mapTo(w.panel, w.more.rect().topRight()).x(), w.panel.width())
            for spin in [w.spin_steps, w.spin_replay, w.spin_delay]:
                if spin is not w.spin_steps:
                    w.open_settings()
                    app.processEvents()
                edit = spin.lineEdit()
                self.assertGreater(edit.width(), 60, edit.geometry().getRect())
                self.assertGreaterEqual(edit.height(), 18)
            w.return_to_task()
            app.processEvents()

    def test_menu_glyph_has_three_visible_dots(self):
        w = self.desktop()
        img = w.more.icon().pixmap(36, 36).toImage()
        cols = [
            any(img.pixelColor(x, y).alpha() > 60 for y in range(img.height())) for x in range(img.width())
        ]
        self.assertEqual(sum(v and (not i or not cols[i - 1]) for i, v in enumerate(cols)), 3)

    def test_start_stop_contract(self):
        w = self.desktop()
        w.task_edit.setPlainText("读取页面标题")
        w.browser._url = "https://example.org/"
        w.browser._pending_url = None
        w.browser._ready = True
        w.combo_provider.setCurrentIndex(w.combo_provider.findData("custom"))
        w.base_edit.setText("http://127.0.0.1:1")
        w.model_edit.setText("offline")
        w.key_edit.setText("unused-in-local-test")
        self.assertGreaterEqual(w.combo_mode.findData("dom_only"), 0)
        w.combo_mode.setCurrentIndex(w.combo_mode.findData("dom_only"))
        w.spin_tokens.setValue(50000)
        w.spin_requests.setValue(9)
        w.btn_start.click()
        self.assertTrue(w.busy())
        self.assertEqual(w.agent.cfg.token_budget, 50000)
        self.assertEqual(w.agent.cfg.max_requests, 9)
        self.assertEqual(w.agent.cfg.vision_mode, "dom_only")
        self.assertEqual(w.agent.cfg.replay_images, 0)
        self.assertTrue(w.btn_stop.isVisible())
        self.assertTrue(w.task_edit.isReadOnly())
        self.assertEqual(w.step_label.text(), "01 / 20")
        w.btn_stop.click()
        self.assertFalse(w.busy())
        self.assertTrue(w.btn_start.isVisible())
        self.assertFalse(w.task_edit.isReadOnly())
        self.assertEqual(w.status_label.text(), "已停止")
        self.assertNotIn("unused-in-local-test", (w.last_run_dir / "agent.log").read_text(encoding="utf-8"))

    def test_url_bar(self):
        self.assertEqual(ui.resolve("example.com"), "https://example.com")
        self.assertTrue(ui.resolve("输入 关键字").startswith("https://cn.bing.com/"))
        self.assertTrue(ui.is_start(ui.START_URL))
        self.assertFalse(ui.is_start("https://example.org/"))
        with self.assertRaises(ValueError):
            ui.resolve("file:///bad")
        self.assertTrue(ui.resolve("localhost:8990/start").startswith("http://localhost"))


if __name__ == "__main__":
    unittest.main()
