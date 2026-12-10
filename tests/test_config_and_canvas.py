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
    compute_frame_hash,
    detect_game_viewport,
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
        self.assertEqual(rules.schema_version, 1)
        self.assertIn("体力不足", rules.safety.stamina_stop_phrases)
        self.assertIn("确认消费钻石", rules.safety.hard_spend_stop_phrases)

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


if __name__ == "__main__":
    unittest.main()
