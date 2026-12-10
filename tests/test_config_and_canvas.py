from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from cherrytale_auto.adapters.storage import RunStorage
from cherrytale_auto.application.diagnostics import replay_image
from cherrytale_auto.domain import (
    ActionKind,
    ActionPlan,
    FrameObservation,
    OcrBox,
    Rect,
    ScreenState,
    load_crusade_rules,
)
from cherrytale_auto.vision import (
    OcrEngine,
    compute_frame_hash,
    detect_game_viewport,
    extract_hero_cards,
    extract_star_conditions,
    is_mostly_black,
    render_debug_overlay,
)


class _FakeOcr:
    def observe(self, image: Image.Image, *, timestamp: float | None = None) -> FrameObservation:
        r = Rect(800, 520, 960, 580)
        b = OcrBox("下一关", 0.99, r, 880 / 1136, 550 / 640, (800 / 1136, 520 / 640, 960 / 1136, 580 / 640))
        return FrameObservation.from_boxes(
            timestamp=timestamp or 1.0,
            image_width=image.width,
            image_height=image.height,
            ocr_boxes=[b],
            frame_hash="fakehash",
        )


class TestConfigAndVisionUtils(unittest.TestCase):
    def test_load_default_crusade_rules(self) -> None:
        rules = load_crusade_rules()
        self.assertEqual(rules.schema_version, 2)
        self.assertIn("体力不足", rules.safety.stamina_stop_phrases)
        self.assertIn("确认消费钻石", rules.safety.hard_spend_stop_phrases)
        self.assertIn("战斗开始", rules.buttons.start_battle)
        self.assertNotIn("挑战关卡", rules.buttons.start_battle)
        self.assertNotIn("挑战", rules.buttons.start_battle)

    def test_rgb_webgl_canvas_detection_with_isoluminant_pastel_top_bar(self) -> None:
        # Regression test for tick_0012 (挑战关卡): pastel pink wallpaper (250, 200, 232) and
        # light gray-blue game top bar (210, 219, 224) share nearly identical grayscale luminance,
        # which previously defeated grayscale edge detection.
        img = Image.new("RGB", (1920, 1032), (250, 200, 232))
        draw = ImageDraw.Draw(img)
        # Simulated Chrome/EROLABS full-width top bars
        draw.rectangle([0, 0, 1920, 120], fill=(242, 244, 248))
        draw.rectangle([0, 120, 1920, 196], fill=(24, 28, 36))
        # Centered 1136x640 Unity WebGL canvas at (388, 272, 1524, 912) — symmetric center=(960, _)
        # Note: (392 + 1528)/2 = 960
        draw.rectangle([392, 272, 1527, 911], fill=(210, 219, 224))
        vp = detect_game_viewport(img)
        self.assertAlmostEqual(vp.left, 392, delta=2)
        self.assertAlmostEqual(vp.top, 272, delta=2)
        self.assertAlmostEqual(vp.width, 1136, delta=4)
        self.assertAlmostEqual(vp.height, 640, delta=4)

        # Also verify OcrEngine caches confirmed 1136x640 viewport across dark transition frames
        engine = OcrEngine()
        resolved_1 = engine._resolve_viewport(img)
        self.assertAlmostEqual(resolved_1.width, 1136, delta=4)
        fade_black = Image.new("RGB", (1920, 1032), (5, 5, 5))
        resolved_2 = engine._resolve_viewport(fade_black)
        self.assertEqual(resolved_2, resolved_1)

    def test_black_detection_and_frame_hash(self) -> None:
        black = Image.new("RGB", (640, 360), (0, 0, 0))
        mostly_black, ratio = is_mostly_black(black)
        self.assertTrue(mostly_black)
        self.assertEqual(ratio, 0.0)

        bright = Image.new("RGB", (640, 360), (40, 120, 200))
        mostly_black2, ratio2 = is_mostly_black(bright)
        self.assertFalse(mostly_black2)
        self.assertGreater(ratio2, 0.99)
        self.assertNotEqual(compute_frame_hash(black), compute_frame_hash(bright))

    def test_viewport_and_debug_overlay(self) -> None:
        img = Image.new("RGB", (1136, 640), (10, 10, 10))
        draw = ImageDraw.Draw(img)
        draw.rectangle([120, 80, 1000, 580], fill=(80, 110, 140))
        draw.line([120, 80, 1000, 580], fill=(240, 240, 240), width=4)
        vp = detect_game_viewport(img)
        self.assertGreaterEqual(vp.left, 100)
        self.assertLessEqual(vp.right, 1010)

        obs = _FakeOcr().observe(img)
        plan = ActionPlan(
            kind=ActionKind.CLICK,
            state=ScreenState.BATTLE_VICTORY,
            reason="click next",
            target_px=(880, 550),
            target_label="下一关",
            matched_box=obs.ocr_boxes[0],
        )
        out = render_debug_overlay(img, obs, plan)
        self.assertEqual(out.size, img.size)

    def test_offline_replay_image(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            sample_png = tmp_path / "sample.png"
            Image.new("RGB", (1136, 640), (60, 70, 90)).save(sample_png)

            rep = replay_image(
                sample_png,
                rules=load_crusade_rules(),
                storage=RunStorage(root_dir=tmp_path),
                ocr=_FakeOcr(),  # type: ignore[arg-type]
            )
            self.assertEqual(rep.plan.state, ScreenState.BATTLE_VICTORY)
            self.assertEqual(rep.plan.kind, ActionKind.CLICK)
            self.assertTrue(rep.guard_verdict.allowed)
            self.assertTrue(rep.saved_paths["annotated"].exists())

    def test_extract_star_conditions_gold_vs_grey_stars(self) -> None:
        img = Image.new("RGB", (1136, 640), (242, 236, 224))
        draw = ImageDraw.Draw(img)
        vp = Rect(0, 0, 1136, 640)

        def _mk_box(txt: str, l: int, t: int, r: int, b: int) -> OcrBox:
            rc = Rect(l, t, r, b)
            cx, cy = rc.center
            return OcrBox(txt, 0.98, rc, cx / 1136, cy / 640, (l / 1136, t / 640, r / 1136, b / 640))

        # Row 1: gold star (achieved), Row 2: grey star (unmet), Row 3: gold star (achieved)
        draw.rectangle([528, 170, 548, 188], fill=(245, 200, 55))
        draw.rectangle([528, 204, 548, 222], fill=(145, 145, 142))
        draw.rectangle([528, 238, 548, 256], fill=(242, 196, 52))

        boxes = (
            _mk_box("星等条件", 526, 136, 616, 156),
            _mk_box("可获得的奖励", 885, 136, 1000, 156),
            _mk_box("关卡通关", 554, 169, 634, 189),
            _mk_box("EXP", 884, 168, 920, 188),
            _mk_box("队伍中有", 554, 203, 634, 223),
            _mk_box("风系英雄", 638, 203, 718, 223),
            _mk_box("在60秒内通关", 554, 237, 680, 257),
        )
        import numpy as np

        stars = extract_star_conditions(np.asarray(img, dtype=np.uint8), vp, boxes)
        self.assertEqual(len(stars), 3)
        self.assertEqual([(s.text, s.achieved) for s in stars], [
            ("关卡通关", True),
            ("队伍中有风系英雄", False),
            ("在60秒内通关", True),
        ])

    def test_extract_hero_cards_deployed_dark_mask_vs_undeployed(self) -> None:
        img = Image.new("RGB", (1136, 640), (60, 65, 75))
        draw = ImageDraw.Draw(img)
        vp = Rect(0, 0, 1136, 640)

        # Card 1 (y ~ 275): deployed (`Image_dark` dark overlay -> luminance ~ 105 <= 150)
        draw.rectangle([790, 235, 1100, 325], fill=(108, 102, 100))
        # Card 2 (y ~ 390): undeployed cream card plate -> luminance ~ 225 > 150
        draw.rectangle([790, 350, 1100, 440], fill=(232, 226, 214))

        def _mk_box(txt: str, l: int, t: int, r: int, b: int) -> OcrBox:
            rc = Rect(l, t, r, b)
            cx, cy = rc.center
            return OcrBox(txt, 0.96, rc, cx / 1136, cy / 640, (l / 1136, t / 640, r / 1136, b / 640))

        boxes = (
            _mk_box("战斗开始", 913, 550, 1007, 598),
            _mk_box("仙度瑞拉", 910, 255, 995, 278),
            _mk_box("战力 5420", 910, 290, 1010, 312),
            _mk_box("彼得潘", 910, 370, 980, 393),
            _mk_box("战力 4810", 910, 405, 1010, 427),
        )
        import numpy as np

        cards = extract_hero_cards(np.asarray(img, dtype=np.uint8), vp, boxes)
        self.assertEqual(len(cards), 2)
        self.assertTrue(cards[0].is_deployed)
        self.assertEqual(cards[0].label, "仙度瑞拉")
        self.assertFalse(cards[1].is_deployed)
        self.assertEqual(cards[1].label, "彼得潘")


if __name__ == "__main__":
    unittest.main()
