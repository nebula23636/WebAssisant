"""Offline tests. The transport never opens a socket or reads a provider key."""

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QImage
from PySide6.QtCore import QObject, Signal
import core

app = QApplication.instance() or QApplication([])


class Page(QObject):
    page_changed = Signal(str)

    def __init__(self):
        super().__init__()
        self.image = QImage(320, 200, QImage.Format_RGB32)
        self.image.fill(0xFFF0F0F0)
        self.captures = self.reloads = self.backs = 0
        self.button = dict(id=1, tag="button", label="查找资料", x=40, y=50, cx=70, cy=65, w=60, h=30)
        self.state = dict(
            ok=True,
            url="https://example.org/",
            title="示例",
            text="查找资料 / 仅作为网页说明",
            viewport=dict(w=320, h=200),
            scroll=dict(y=0, h=3000),
            items=[self.button],
        )

    def shot_async(self, done, fail):
        self.captures += 1
        done(self.image.copy())

    def js_async(self, script, done, fail):
        if script == core.JS_COLLECT:
            done(self.state)

    def is_loading(self):
        return False

    def back(self):
        self.backs += 1

    def reload(self):
        self.reloads += 1


class Costs(unittest.TestCase):
    def setUp(self):
        self.page = Page()
        self.requests = []
        self.logs = []
        self.a = core.Agent(self.page)
        self.a.client.ask = lambda cfg, msgs: self.requests.append(msgs)
        self.a.log.connect(lambda text, level: self.logs.append(text))
        self.a.cfg = core.AgentConfig(api_key="", base_url="http://127.0.0.1:1", max_steps=50)
        self.a.task = "寻找资料"
        self.a.running = True
        self.a.step = 1
        self.a._t0 = time.time()
        self.a.page_state = self.page.state
        self.a.items = self.page.state["items"]
        self.a.index = {1: self.page.button}
        self.addCleanup(self.a._watch_timer.stop)

    def frame(self, n=1, changed=True):
        if getattr(getattr(self.a, "meter", None), "pending", None):
            self.a._record_usage(status="transport-only")
        self.a.step = n
        if changed:
            self.page.image.fill(0xFF000000 + (n * 557861) % 0xFFFFFF)
        self.a._capture_and_ask(self.page.state, n)

    @staticmethod
    def images(messages):
        return [
            item["image_url"]
            for m in messages
            if isinstance(m["content"], list)
            for item in m["content"]
            if item["type"] == "image_url"
        ]

    def test_zero_replay_is_really_off(self):
        self.a.cfg.replay_images = 0
        for n in range(1, 21):
            self.frame(n)
        self.assertEqual([len(self.images(req)) for req in self.requests], [1] * 20)
        self.assertFalse(self.a.shot_history)

    def test_positive_replay_is_bounded(self):
        self.a.cfg.replay_images = 2
        for n in range(1, 6):
            self.frame(n)
        self.assertEqual([len(self.images(req)) for req in self.requests], [1, 2, 3, 3, 3])
        self.assertEqual(len(self.a.shot_history), 2)

    def test_image_policy_same_pixels_sent_once(self):
        self.a.cfg.vision_mode = "hybrid"
        self.a.cfg.replay_images = 2
        self.a.items = []
        self.frame(1)
        self.assertEqual(len(self.images(self.requests[0])), 1)
        self.assertNotIn("图2", str(self.requests[0][-1]["content"]))
        self.a.items = self.page.state["items"]
        self.frame(2)
        self.frame(3, changed=False)
        images = self.images(self.requests[-1])
        links = [img["url"] for img in images]
        self.assertEqual(len(links), len(set(links)))
        self.assertEqual(len(self.images([self.requests[-1][-1]])), 2)
        self.assertTrue(all(img["detail"] == "low" for img in self.images(self.requests[-1][:-1])))

    def test_image_policy_text_mode_never_captures_or_sends(self):
        self.a.cfg.vision_mode = "dom_only"
        self.a.cfg.replay_images = 2
        with tempfile.TemporaryDirectory() as folder:
            self.a.run_dir = Path(folder)
            self.frame(1)
            self.frame(2)
            self.assertEqual(self.page.captures, 0)
            self.assertEqual(len(self.requests), 2)
            self.assertFalse(list(Path(folder).glob("*.png")))
            for request in self.requests:
                self.assertEqual(self.images(request), [])
                self.assertIsInstance(request[-1]["content"], str)
                self.assertIn("查找资料", request[-1]["content"])
                self.assertIn("#1", request[-1]["content"])
                self.assertNotIn("图1", request[-1]["content"])
            self.assertFalse(self.a.shot_history)

    def test_image_policy_dom_is_compatible(self):
        self.a.cfg.vision_mode = "dom"
        self.frame()
        self.assertEqual(len(self.images(self.requests[0])), 1)
        self.assertIn("查找资料", str(self.requests[0]))

    def test_budget_one_includes_parser_retry(self):
        self.a.cfg.max_steps = 1
        self.frame()
        self.a._on_model_done({})
        self.assertEqual(len(self.requests), 1)
        self.assertFalse(self.a.running)
        self.assertTrue(any("请求上限" in s for s in self.logs))

    def test_budget_wake_counts_as_step_and_invalidates_old_timer(self):
        self.a.cfg.max_steps = 2
        self.frame()
        self.a._record_usage(status="transport-only")

        def immediate(ms, cb):
            if ms < 1000:
                cb()

        with patch.object(core.QTimer, "singleShot", side_effect=immediate):
            self.a._start_wait(30000)
            old_id = self.a._wait_id
            self.a._wake("本地计时测试")
            self.a._advance_if(old_id)
            self.assertEqual(self.a.step, 2)
            self.a._start_wait(30000)
            self.a._wake("本地计时测试")
            self.assertFalse(self.a.running)
            self.assertEqual(self.a.step, 2)
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(self.page.captures, 2)

    def test_budget_all_responses_including_invalid_json_are_metered(self):
        # Offline parser unit vectors only, not reported as provider usage.
        self.a.cfg.max_requests = 2
        with tempfile.TemporaryDirectory() as folder:
            self.a.run_dir = Path(folder)
            self.frame()
            for i in range(2):
                self.a._on_model_done(
                    {
                        "content": "{",
                        "usage": {
                            "prompt_tokens": 10,
                            "completion_tokens": 2,
                            "total_tokens": 12,
                            "prompt_cache_hit_tokens": 3,
                        },
                    }
                )
            self.assertEqual(len(self.requests), 2)
            self.assertFalse(self.a.running)
            self.assertEqual(self.a.meter.total_tokens, 24)
            self.assertEqual(self.a.meter.cache_hits, 6)
            self.assertEqual(self.a.meter.images, 2)
            rows = [
                json.loads(s)
                for s in (Path(folder) / "usage.jsonl").read_text(encoding="utf-8").splitlines()
            ]
            self.assertEqual([x["request"] for x in rows], [1, 2])
            self.assertEqual([x["total_tokens"] for x in rows], [12, 12])
            self.assertNotIn("data:image", str(rows))
            self.assertNotIn("寻找资料", str(rows))

    def test_budget_token_threshold_before_next_request(self):
        self.a.cfg.token_budget = 8
        self.frame()
        self.a._on_model_done({"content": "", "usage": {"prompt_tokens": 6, "completion_tokens": 2}})
        self.assertEqual(len(self.requests), 1)
        self.assertFalse(self.a.running)
        self.assertTrue(any("Token" in s and "上限" in s for s in self.logs))

    def test_retry_single_repair_is_not_identical(self):
        self.a.cfg.vision_mode = "annotated"
        self.frame()
        self.a._on_model_done({"content": "", "usage": {"total_tokens": 10}})
        self.assertEqual(len(self.requests), 2)
        self.assertNotEqual(self.requests[0], self.requests[1])
        self.assertEqual(len(self.images(self.requests[0])), len(self.images(self.requests[1])))
        self.a._on_model_done({"content": "not an action", "usage": {"total_tokens": 11}})
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(self.a.meter.total_tokens, 21)
        self.assertFalse(self.a.running)

    def test_retry_output_limit_and_filter_do_not_repeat(self):
        self.frame()
        self.a._on_model_done({"content": "", "finish_reason": "length", "usage": {"total_tokens": 1}})
        self.assertFalse(self.a.running)
        self.assertEqual(len(self.requests), 1)

    def test_retry_non_object_never_raises(self):
        for s in ("null", "[]", "1", "true", '"invalid"'):
            self.assertIsInstance(core.parse_action(s), dict)
            self.assertTrue(core.action_failed_to_parse(core.parse_action(s)))

    def test_meter_negative_total_recomputed_from_counts(self):
        self.a.cfg.token_budget = 25
        self.frame()
        self.a._on_model_done(
            {
                "content": "",
                "usage": {
                    "total_tokens": -1,
                    "prompt_tokens": 21,
                    "completion_tokens": 5,
                },
            }
        )
        self.assertEqual(self.a.meter.total_tokens, 26)
        self.assertEqual(self.a.meter.unknown, 0)
        self.assertEqual(len(self.requests), 1)
        self.assertFalse(self.a.running)

    def test_meter_negative_total_without_counts_stops_before_retry(self):
        self.a.cfg.token_budget = 25
        self.frame()
        self.a._on_model_done({"content": "", "usage": {"total_tokens": "-1", "prompt_tokens": 10}})
        self.assertEqual(self.a.meter.unknown, 1)
        self.assertEqual(len(self.requests), 1)
        self.assertFalse(self.a.running)

    def test_meter_invalid_counts_are_not_zero(self):
        from model_usage import normalize_usage

        for value in (-1, "-1", -0.5, 4.5, False, "bad", None):
            with self.subTest(value=value):
                row = normalize_usage({"prompt_tokens": value, "completion_tokens": 2})
                self.assertIsNone(row["total_tokens"])
        self.assertEqual(normalize_usage({"total_tokens": 0})["total_tokens"], 0)
        self.assertEqual(normalize_usage({"total_tokens": "123"})["total_tokens"], 123)

    def test_retry_unknown_usage_and_stop(self):
        self.a.cfg.token_budget = 200
        self.frame()
        self.a._on_model_done({"content": "invalid"})
        self.assertFalse(self.a.running)
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.a.meter.unknown, 1)

    def test_retry_no_guessing_coordinates_in_dom_only(self):
        self.a.cfg.vision_mode = "dom_only"
        self.frame()
        with patch.object(self.a, "_execute") as action:
            self.a._on_model_done({"content": json.dumps({"action": "click", "bbox": [100, 100]})})
            action.assert_not_called()
        self.assertFalse(self.a.running)

    def test_retry_invalid_envelope_keeps_usage(self):
        self.frame()

        class Reply:
            def readAll(self):
                return b'{"usage":{"total_tokens":33},"choices":[]}'

            def attribute(self, _):
                return 200

            def errorString(self):
                return ""

            def deleteLater(self):
                pass

        self.a.client.reply = Reply()
        self.a.client._on_finished()
        self.assertEqual(self.a.meter.total_tokens, 33)
        self.assertFalse(self.a.running)

    def test_navigation_back_uses_public_api_then_waits(self):
        with patch.object(self.a, "_after_action") as settle:
            self.a._execute({"action": "back", "wait": 1})
            self.assertEqual(self.page.backs, 1)
            settle.assert_called_once()

    def propose_scroll(self):
        self.a._on_model_done(
            {"content": json.dumps({"action": "scroll", "direction": "down", "pages": 1})}
        )

    def test_keyboard_focus_changes_are_progress(self):
        with patch.object(self.a, "_execute") as execute:
            for target in [1, 2, 3, 4]:
                self.page.state["focus"] = {"target": target}
                self.a._on_model_done({"content": '{"action":"key","key":"Tab"}'})
            self.assertEqual(execute.call_count, 4)
            self.assertTrue(self.a.running)

    def test_keyboard_selection_changes_are_progress(self):
        with patch.object(self.a, "_execute") as execute:
            for position in [2, 3, 4, 5]:
                self.page.state["focus"] = {"target": 1, "start": position, "end": position}
                self.a._on_model_done({"content": '{"action":"key","key":"ArrowRight"}'})
            self.assertEqual(execute.call_count, 4)
            self.assertTrue(self.a.running)

    def test_keyboard_still_stops_if_nothing_changes(self):
        self.page.state["focus"] = {"target": 1, "start": 0, "end": 0}
        with patch.object(self.a, "_execute") as execute:
            for _ in range(3):
                self.a._on_model_done({"content": '{"action":"key","key":"Tab"}'})
            self.assertEqual(execute.call_count, 2)
            self.assertFalse(self.a.running)

    def test_navigation_real_progress_does_not_reload(self):
        with patch.object(self.a, "_execute") as execute:
            for pos in [0, 500, 1000, 1500]:
                self.a.page_state["scroll"]["y"] = pos
                self.propose_scroll()
            self.assertEqual(self.page.reloads, 0)
            self.assertEqual(execute.call_count, 4)

    def test_navigation_inner_scroll_progress_does_not_reload(self):
        item = dict(self.page.button, type="scroll", top=0)
        self.a.items = [item]
        self.a.index = {1: item}
        with patch.object(self.a, "_execute") as execute:
            for pos in [0, 300, 600]:
                item["top"] = pos
                self.a._on_model_done({"content": '{"action":"scroll","direction":"down","id":1}'})
            self.assertEqual(self.page.reloads, 0)
            self.assertEqual(execute.call_count, 3)

    def test_navigation_stuck_scroll_stops_without_destroying_position(self):
        with patch.object(self.a, "_execute"):
            for _ in range(3):
                self.propose_scroll()
            self.assertFalse(self.a.running)
            self.assertEqual(self.page.reloads, 0)

    def test_navigation_do_not_compare_opaque_changing_ids_across_pages(self):
        with patch.object(self.a, "_execute") as execute:
            for n in range(4):
                self.a.page_state["url"] = "https://example.org/page/" + str(n)
                self.a._on_model_done({"content": '{"action":"click","id":1}'})
            self.assertEqual(self.page.reloads, 0)
            self.assertEqual(execute.call_count, 4)

    def test_prompt_fixed_task_precedes_replay_and_history_is_compact(self):
        self.a.cfg.replay_images = 1
        self.a.history = [f"历史操作{i}" for i in range(15)]
        self.a.note = "已选择第三个项目"
        self.frame(1)
        self.frame(2)
        first, last = self.requests
        self.assertLess(len(first[0]["content"]), 950)
        self.assertNotIn("智慧树", str(last))
        self.assertNotIn("playbackRate", str(last))
        self.assertEqual(first[:2], last[:2])
        self.assertEqual(last[1]["role"], "user")
        self.assertIn(self.a.task, last[1]["content"])
        self.assertEqual(str(last).count(self.a.task), 1)
        self.assertIn("历史操作14", str(last))
        self.assertNotIn("历史操作5", str(last))
        self.assertIn(self.a.note, str(last))
        self.assertEqual(str(last[-1]).count("查找资料"), 1)
        self.assertIn("仅作为网页说明", str(last[-1]))

    def test_prompt_no_images_for_dom_only_even_with_video(self):
        self.a.cfg.vision_mode = "dom_only"
        self.page.state["videos"] = [{"t": 10, "dur": 200, "rate": 1.0, "paused": False}]
        self.frame()
        msg = self.requests[0][-1]["content"]
        self.assertIsInstance(msg, str)
        self.assertIn("【视频】", msg)
        self.assertIn("play", msg)
        self.assertNotIn("标注图", msg)
        self.assertNotIn("bbox", msg)

    def test_prompt_lean_default(self):
        self.assertEqual(self.a.cfg.replay_images, 0)
        self.assertEqual(self.a.cfg.vision_mode, "annotated")
        self.frame()
        self.frame(2)
        self.assertEqual([len(self.images(r)) for r in self.requests], [1, 1])

    def test_prompt_pure_keeps_unlisted_page_text(self):
        self.a.cfg.vision_mode = "pure"
        self.frame()
        msg = str(self.requests[-1][-1])
        self.assertNotIn("【可点击元素】", msg)
        self.assertIn("查找资料", msg)
        self.assertIn("bbox", msg)

    def test_adaptive_starts_with_text_can_request_one_visual_step(self):
        self.a.cfg.vision_mode = "adaptive"
        self.a.cfg.replay_images = 2
        self.frame()
        self.assertEqual(self.page.captures, 0)
        self.assertEqual(len(self.images(self.requests[0])), 0)
        self.assertIn("inspect", self.requests[0][-1]["content"])
        with patch.object(core.QTimer, "singleShot", side_effect=lambda ms, cb: cb()):
            self.a._on_model_done({"content": '{"action":"inspect"}'})
        self.assertEqual(self.a.step, 2)
        self.assertEqual(self.a.meter.requests, 2)
        self.assertEqual(self.page.captures, 1)
        self.assertEqual(len(self.images(self.requests[-1])), 1)
        self.assertIn("标注", str(self.requests[-1][-1]["content"][0]["text"]))
        self.a._on_model_done({"content": '{"action":"inspect"}'})
        self.assertFalse(self.a.running)
        self.assertEqual(len(self.requests), 2)

    def test_adaptive_use_vision_immediately_for_blank_canvas(self):
        self.a.cfg.vision_mode = "adaptive"
        self.a.items = []
        self.page.state["text"] = ""
        self.frame()
        self.assertEqual(len(self.images(self.requests[0])), 1)
        self.assertNotIn("inspect", str(self.requests[0][-1]["content"][0]))

    def test_adaptive_never_escapes_dom_only(self):
        self.a.cfg.vision_mode = "dom_only"
        self.frame()
        self.a._on_model_done({"content": '{"action":"inspect"}'})
        self.assertFalse(self.a.running)
        self.assertEqual(self.page.captures, 0)
        self.assertEqual(len(self.requests), 1)

    def test_adaptive_respects_budget_on_escalation(self):
        self.a.cfg.vision_mode = "adaptive"
        self.a.cfg.max_requests = 1
        self.frame()
        self.a._on_model_done({"content": '{"action":"inspect"}'})
        self.assertFalse(self.a.running)
        self.assertEqual(self.page.captures, 0)
        self.assertEqual(len(self.requests), 1)

    def test_costguard_ignores_stale_duplicate_before_capture(self):
        self.a.cfg.replay_images = 2
        self.frame()
        self.assertIsNotNone(self.a.meter.pending)
        self.a._capture_and_ask(self.page.state, self.a.step)  # no intervening response
        self.assertEqual(self.page.captures, 1)
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(len(self.a.shot_history), 1)

    def test_costguard_stops_unknown_and_accounts_for_partial_cache(self):
        self.frame()
        self.a._on_model_done(
            {
                "content": '{"action":"done"}',
                "usage": {
                    "input_tokens": 11,
                    "output_tokens": 3,
                    "input_tokens_details": {"cached_tokens": 7},
                    "output_tokens_details": {"reasoning_tokens": 2},
                },
            }
        )
        self.assertEqual(self.a.meter.total_tokens, 14)
        self.assertEqual(self.a.meter.cache_hits, 7)
        self.assertEqual(self.a.meter.unknown, 0)
        self.assertFalse(self.a.running)

    def test_costguard_no_paid_follow_up_after_budget_while_waiting(self):
        self.a.cfg.max_requests = 1
        self.frame()
        self.a._on_model_done({"content": '{"action":"wait","seconds":3600}'})
        self.assertFalse(self.a.running)
        self.assertEqual(len(self.requests), 1)

    def test_costguard_cancel_pending_attempt_is_recorded_once(self):
        self.frame()
        self.a.stop()
        self.a.stop()
        self.assertEqual(self.a.meter.unknown, 1)
        self.assertIsNone(self.a.meter.pending)
        self.assertFalse(self.a._watch_timer.isActive())

    def test_costguard_stop_on_empty_reply_no_budget(self):
        self.a.cfg.max_requests = 1
        self.frame()
        self.a._on_model_done({"content": ""})
        self.assertFalse(any("重试一次" in s for s in self.logs))

    def test_costguard_stale_timer_cannot_end_next_countdown(self):
        callbacks = []
        ticks = []
        self.a.wait_tick.connect(ticks.append)
        with patch.object(core.QTimer, "singleShot", side_effect=lambda ms, cb: callbacks.append((ms, cb))):
            self.a._start_wait(20000)
            old_tick = next(cb for ms, cb in callbacks if ms == 1000)
            self.a._start_wait(25000)
            before = len(ticks)
            old_tick()
            self.assertEqual(len(ticks), before)
