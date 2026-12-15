from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Literal

from PIL import Image

from cherrytale_auto.adapters.storage import RunStorage
from cherrytale_auto.application.runner import CrusadeRunner
from cherrytale_auto.domain import (
    FrameObservation,
    OcrBox,
    Rect,
    RunConfig,
    StopReason,
    load_crusade_rules,
)


def _box(text: str, x: int, y: int, w: int = 120, h: int = 40) -> OcrBox:
    r = Rect(x, y, x + w, y + h)
    cx, cy = r.center
    return OcrBox(text, 0.96, r, cx / 1136, cy / 640, (r.left / 1136, r.top / 640, r.right / 1136, r.bottom / 640))


class _FakeWindow:
    def __init__(self) -> None:
        self.clicks: list[tuple[int, int, str]] = []
        self._img = Image.new("RGB", (1136, 640), (50, 60, 80))

    def is_valid(self) -> bool:
        return True

    def is_minimized(self) -> bool:
        return False

    def capture(self) -> Image.Image:
        return self._img

    def click(
        self,
        client_x: int,
        client_y: int,
        *,
        mode: Literal["background", "foreground"] = "background",
        jitter_px: int = 4,
    ) -> tuple[int, int]:
        self.clicks.append((client_x, client_y, mode))
        return client_x, client_y

    def drag(self, x0: int, y0: int, x1: int, y1: int) -> None:
        self.clicks.append((x0, y0, "drag"))


class _SequenceOcr:
    def __init__(self, frames: list[list[OcrBox]]) -> None:
        self._frames = frames
        self._idx = 0

    def observe(self, image: Image.Image, *, timestamp: float | None = None) -> FrameObservation:
        boxes = self._frames[min(self._idx, len(self._frames) - 1)]
        h = f"frame_{self._idx}"
        self._idx += 1
        return FrameObservation.from_boxes(
            timestamp=timestamp or float(self._idx),
            image_width=image.width,
            image_height=image.height,
            ocr_boxes=boxes,
            frame_hash=h,
        )


class TestRunnerIntegration(unittest.TestCase):
    def setUp(self) -> None:
        self.rules = load_crusade_rules()

    def test_dry_run_never_clicks(self) -> None:
        win = _FakeWindow()
        ocr = _SequenceOcr(
            [
                [_box("开始战斗", 860, 540)],
                [_box("胜利", 500, 120), _box("下一关", 860, 540)],
                [_box("体力不足", 450, 260)],
            ]
        )
        cfg = RunConfig(dry_run=True, poll_interval_sec=0.3)
        runner = CrusadeRunner(
            window=win,
            ocr=ocr,
            rules=self.rules,
            config=cfg,
            clock=lambda: 100.0,
        )
        stats = runner.run()
        self.assertEqual(len(win.clicks), 0)
        self.assertEqual(stats.clicks_dry_run, 2)
        self.assertEqual(stats.stop_reason, StopReason.STAMINA_EXHAUSTED)

    def test_chrome_window_with_the_canvas_cut_off_waits_then_stops_without_clicking(self) -> None:
        from dataclasses import replace

        from cherrytale_auto.application import runner as runner_mod

        class CutOcr(_SequenceOcr):
            def __init__(self, frames, sources) -> None:
                super().__init__(frames)
                self.sources = sources

            def observe(self, image, *, timestamp=None):
                src = self.sources[min(self._idx, len(self.sources) - 1)]
                return replace(super().observe(image, timestamp=timestamp), viewport_source=src)

        def run(kind: str, sources: list[str]):
            win = _FakeWindow()
            win.kind = kind  # type: ignore[attr-defined]
            ocr = CutOcr([[_box("开始战斗", 860, 540)]], sources)
            cfg = RunConfig(dry_run=False, poll_interval_sec=0.3)
            r = CrusadeRunner(window=win, ocr=ocr, rules=self.rules, config=cfg, clock=lambda: 100.0)
            sleeps = [0]

            def sleep(_s: float) -> bool:  # the user presses 停止 after 14 frames
                sleeps[0] += 1
                return sleeps[0] >= 14

            r._sleep_interruptible = sleep  # type: ignore[method-assign]
            return win, r.run()

        win, stats = run("chrome", ["fallback"])
        self.assertEqual(stats.stop_reason, StopReason.VIEWPORT_INCOMPLETE)
        self.assertEqual(win.clicks, [])
        self.assertEqual(stats.ticks, 6)  # the log numbers these frames (live run showed 第 0 轮 six times)
        self.assertEqual(runner_mod.VIEWPORT_INCOMPLETE_FRAMES, 6)

        # a canvas that comes back in time resets the count, and then the game is played
        win, stats = run("chrome", ["fallback"] * 5 + ["embedded"] + ["fallback"] * 5 + ["embedded"])
        self.assertNotEqual(stats.stop_reason, StopReason.VIEWPORT_INCOMPLETE)
        self.assertTrue(win.clicks)

        # the PC client fills its window: a letterbox guess there is normal
        win, stats = run("pc_client", ["fallback"])
        self.assertNotEqual(stats.stop_reason, StopReason.VIEWPORT_INCOMPLETE)
        self.assertTrue(win.clicks)

    def test_slow_read_of_a_page_that_changed_is_dropped(self) -> None:
        """Live 2026-12-15: a 23 s read described a page that was gone; its click hit the lobby."""
        page_a = Image.new("RGB", (1136, 640), (50, 60, 80))
        page_b = Image.new("RGB", (1136, 640), (220, 200, 170))

        def run(captures: list[Image.Image], check_ms: int = 0):
            win = _FakeWindow()
            seq = iter(captures + [captures[-1]] * 50)
            win.capture = lambda: next(seq)  # type: ignore[method-assign]
            ocr = _SequenceOcr([[_box("开始战斗", 860, 540)]])
            r = CrusadeRunner(window=win, ocr=ocr, rules=self.rules, config=RunConfig(dry_run=False), clock=lambda: 100.0)
            r._stale_check_ocr_ms = check_ms  # every read counts as slow
            return win, r, [r.step_once() for _ in range(4)]

        # read page A, the game shows page B by the time the read is done: no click on A's frame
        win, r, plans = run([page_a, page_b])
        self.assertEqual(plans[0].kind.value, "wait")
        self.assertIn("画面已经变了", plans[0].reason)
        self.assertEqual(plans[1].kind.value, "click")  # B read, B still there
        self.assertEqual(len(win.clicks), sum(p.kind.value == "click" for p in plans))

        # a screen that never holds still is dropped at most twice in a row, then played
        win, r, plans = run([page_a, page_b, page_a, page_b, page_a, page_b, page_a, page_b, page_a])
        self.assertEqual([p.kind.value for p in plans[:3]], ["wait", "wait", "click"])

        # a fast read is acted on without a second look; so is a slow one whose page held
        win, r, plans = run([page_a, page_b], check_ms=60_000)
        self.assertEqual(plans[0].kind.value, "click")
        win, r, plans = run([page_a])
        self.assertEqual(plans[0].kind.value, "click")

    def test_frame_drift_separates_a_page_change_from_animation(self) -> None:
        from cherrytale_auto.application import runner as runner_mod
        from cherrytale_auto.vision.frame_utils import frame_drift

        a = Image.new("RGB", (1136, 640), (50, 60, 80))
        shimmer = a.copy()
        shimmer.paste((90, 100, 120), (500, 200, 700, 400))  # a small part moves
        other = Image.new("RGB", (1136, 640), (200, 190, 160))
        self.assertLess(frame_drift(a, shimmer), runner_mod.STALE_DRIFT)
        self.assertGreaterEqual(frame_drift(a, other), runner_mod.STALE_DRIFT)
        self.assertEqual(frame_drift(a, a.resize((1000, 600))), 255.0)
        self.assertEqual(frame_drift(a, other, Rect(0, 0, 10, 10)), frame_drift(a.crop((0, 0, 10, 10)), other.crop((0, 0, 10, 10))))

    def test_locked_pc_stops_without_clicking_and_says_why(self) -> None:
        def run(locks: list[bool]):
            win = _FakeWindow()
            seq = iter(locks + [locks[-1]] * 50)
            win.is_session_locked = lambda: next(seq)  # type: ignore[attr-defined]
            ocr = _SequenceOcr([[_box("开始战斗", 860, 540)]])
            r = CrusadeRunner(window=win, ocr=ocr, rules=self.rules, config=RunConfig(dry_run=False), clock=lambda: 100.0)
            n = [0]

            def sleep(_s: float) -> bool:
                n[0] += 1
                return n[0] >= 12

            r._sleep_interruptible = sleep  # type: ignore[method-assign]
            return win, r.run()

        win, stats = run([True])
        self.assertEqual(stats.stop_reason, StopReason.SESSION_LOCKED)
        self.assertEqual(win.clicks, [])
        self.assertIn("锁屏", StopReason.SESSION_LOCKED.zh_label)
        # a UAC prompt or an unlock in time: the run carries on
        win, stats = run([True, True, False])
        self.assertNotEqual(stats.stop_reason, StopReason.SESSION_LOCKED)
        self.assertTrue(win.clicks)

    def test_user_stop_marks_the_running_task_paused_not_done(self) -> None:
        win = _FakeWindow()
        ocr = _SequenceOcr(
            [
                [_box("开始战斗", 860, 540)],
                [_box("胜利", 500, 120), _box("下一关", 860, 540)],
                [_box("开始战斗", 860, 540)],
            ]
        )
        cfg = RunConfig(dry_run=True, poll_interval_sec=0.3)
        runner = CrusadeRunner(window=win, ocr=ocr, rules=self.rules, config=cfg, clock=lambda: 100.0)
        calls = [0]

        def sleep(_sec: float) -> bool:
            calls[0] += 1
            return calls[0] >= 3  # the user presses 停止 after the first win

        runner._sleep_interruptible = sleep  # type: ignore[method-assign]
        stats = runner.run()
        self.assertEqual(stats.stop_reason, StopReason.USER_STOPPED)
        self.assertEqual(stats.stages_cleared, 1)
        crusade = next(t for t in stats.report.task_summaries if t.task_key == "crusade")
        self.assertEqual(crusade.status, "paused")
        self.assertIn("你手动停止时这项还没做完", crusade.skipped_or_failed_reasons)

    def test_a_stopped_material_run_still_reports_the_attempts_left(self) -> None:
        from cherrytale_auto.domain.daily_models import DailyRoutineConfig, MaterialFarmConfig

        page = [_box("素材关卡", 50, 8, 90, 26), _box("角色素材", 22, 92, 80, 26),
                _box("关卡可进行：6/10次", 520, 120, 160, 26), _box("镇守挑战", 330, 190, 110, 26)]
        ocr = _SequenceOcr([page, page, page])
        cfg = RunConfig(dry_run=True, poll_interval_sec=0.3, daily=DailyRoutineConfig(
            enabled_tasks=["material"], material=MaterialFarmConfig(selected_areas=["镇守挑战"], count_per_area=3)))
        runner = CrusadeRunner(window=_FakeWindow(), ocr=ocr, rules=self.rules, config=cfg, clock=lambda: 100.0)
        calls = [0]

        def sleep(_sec: float) -> bool:
            calls[0] += 1
            return calls[0] >= 2  # the user presses 停止

        runner._sleep_interruptible = sleep  # type: ignore[method-assign]
        stats = runner.run()
        self.assertEqual(stats.stop_reason, StopReason.USER_STOPPED)
        self.assertIn("开始时可进行 6/10 次", stats.report.to_detailed_markdown())

    def test_live_run_clicks_and_stops_on_stamina(self) -> None:
        win = _FakeWindow()
        ocr = _SequenceOcr(
            [
                [_box("开始战斗", 860, 540)],
                [_box("跳过", 1000, 40)],
                [_box("胜利", 500, 120), _box("下一关", 860, 540)],
                [_box("购买体力", 450, 260), _box("确认", 600, 420)],
            ]
        )
        cfg = RunConfig(dry_run=False, poll_interval_sec=0.3)
        with tempfile.TemporaryDirectory() as tmp:
            storage = RunStorage(root_dir=Path(tmp))
            t = [0.0]

            def fake_clock() -> float:
                t[0] += 1.0
                return t[0]

            runner = CrusadeRunner(
                window=win,
                ocr=ocr,
                rules=self.rules,
                config=cfg,
                storage=storage,
                clock=fake_clock,
            )
            # Speed up sleep in test
            runner._sleep_interruptible = lambda _sec: False  # type: ignore[method-assign]
            stats = runner.run()

            self.assertEqual(len(win.clicks), 3)
            self.assertEqual(stats.stages_cleared, 1)
            self.assertEqual(stats.stop_reason, StopReason.STAMINA_EXHAUSTED)

            # Verify human-readable .log file exists and contains plain-Chinese scan/guard/summary entries
            self.assertTrue(storage.text_log_path.exists())
            log_text = storage.text_log_path.read_text(encoding="utf-8")
            self.assertIn("开始主线讨伐任务", log_text)
            self.assertIn("安全复核通过", log_text)
            self.assertIn("本次讨伐任务战报", log_text)
            self.assertIn("体力不足", log_text)

    def test_layer2_guard_blocks_click_near_diamond_and_saves_capture(self) -> None:
        win = _FakeWindow()
        # '开始战斗' overlaps right next to '钻石' badge -> Layer 2 must intercept!
        ocr = _SequenceOcr([[_box("开始战斗", 860, 540), _box("钻石x100", 870, 545)]])
        cfg = RunConfig(dry_run=False, poll_interval_sec=0.3)
        with tempfile.TemporaryDirectory() as tmp:
            storage = RunStorage(root_dir=Path(tmp))
            runner = CrusadeRunner(
                window=win,
                ocr=ocr,
                rules=self.rules,
                config=cfg,
                storage=storage,
                clock=lambda: 10.0,
            )
            stats = runner.run()
            self.assertEqual(len(win.clicks), 0)
            self.assertEqual(stats.safety_blocks, 1)
            self.assertEqual(stats.stop_reason, StopReason.DIAMOND_GUARD)
            saved_files = list(storage.captures_dir.glob("*safety_block*"))
            self.assertGreaterEqual(len(saved_files), 2)

    def test_refused_drag_stops_instead_of_being_retried_every_frame(self) -> None:
        # Live 2026-12-12: the rewind drag sat next to 「启程献礼」; refused, decided again, refused...
        win = _FakeWindow()
        map_51 = [_box("讨伐", 40, 10), _box("每日限量", 980, 115), _box("第一部↓", 10, 125),
                  _box("5-1", 250, 450, 40, 20), _box("海边夜色", 360, 470), _box("最新进度", 430, 530),
                  _box("启程献礼", 10, 280, 60, 30)]  # gift button right at the drag start (0.03, 0.46)
        ocr = _SequenceOcr([map_51])
        cfg = RunConfig(dry_run=False, poll_interval_sec=0.3, sweep_from_start=True, max_ticks=6)
        runner = CrusadeRunner(window=win, ocr=ocr, rules=self.rules, config=cfg, clock=lambda: 100.0)
        runner._sleep_interruptible = lambda _sec: False  # type: ignore[method-assign]
        stats = runner.run()
        self.assertEqual(win.clicks, [])
        self.assertEqual(stats.stop_reason, StopReason.DIAMOND_GUARD)


if __name__ == "__main__":
    unittest.main()
