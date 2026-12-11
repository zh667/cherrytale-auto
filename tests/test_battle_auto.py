"""Battle `Auto` toggle: detect a grey (off) disc, switch it on, undo a wrong toggle."""

from __future__ import annotations

import unittest

import numpy as np

from cherrytale_auto.domain import ActionKind, ScreenState
from cherrytale_auto.domain.battle_auto import BattleAutoKeeper
from cherrytale_auto.domain.models import FrameObservation, Rect
from cherrytale_auto.vision.frame_utils import extract_battle_auto_toggle

from test_review_fixes import _box, _obs

AUTO = _box("Auto)", 0.075, 0.875, w=36, h=16)


def _hud(brightness: float) -> FrameObservation:
    base = _obs(_box("153", 0.504, 0.045, w=40), AUTO)
    return FrameObservation(
        timestamp=base.timestamp,
        image_width=1136,
        image_height=640,
        viewport=base.viewport,
        frame_hash="",
        ocr_boxes=base.ocr_boxes,
        battle_auto_px=AUTO.bbox.center,
        battle_auto_brightness=brightness,
    )


class BattleAutoKeeperTest(unittest.TestCase):
    def test_off_is_switched_on_once(self) -> None:
        k = BattleAutoKeeper()
        plan = k.plan(_hud(130), ScreenState.BATTLE_ACTIVE)
        self.assertEqual(plan.target_label, "Auto")
        self.assertIsNone(k.plan(_hud(245), ScreenState.BATTLE_ACTIVE))  # now on
        self.assertIsNone(k.plan(_hud(245), ScreenState.BATTLE_ACTIVE))

    def test_turned_off_mid_battle_is_switched_on_again_at_most_three_times(self) -> None:
        k = BattleAutoKeeper()
        clicks = 0
        for _ in range(10):
            if k.plan(_hud(130), ScreenState.BATTLE_ACTIVE) is not None:  # first read
                clicks += 1
            if k.plan(_hud(130), ScreenState.BATTLE_ACTIVE) is not None:  # verification frame
                clicks += 1
        self.assertEqual(clicks, 3)

    def test_already_on_is_left_alone(self) -> None:
        k = BattleAutoKeeper()
        for _ in range(5):
            self.assertIsNone(k.plan(_hud(240), ScreenState.BATTLE_ACTIVE))

    def test_wrong_toggle_is_undone(self) -> None:
        k = BattleAutoKeeper()
        self.assertIsNotNone(k.plan(_hud(172), ScreenState.BATTLE_ACTIVE))  # misread as off
        plan = k.plan(_hud(128), ScreenState.BATTLE_ACTIVE)  # much darker now = it was on, now off
        self.assertEqual(plan.target_label, "Auto")
        self.assertIsNone(k.plan(_hud(245), ScreenState.BATTLE_ACTIVE))

    def test_next_battle_is_checked_again(self) -> None:
        k = BattleAutoKeeper()
        k.plan(_hud(240), ScreenState.BATTLE_ACTIVE)
        self.assertIsNone(k.plan(_obs(_box("Battle Failed", 0.5, 0.1)), ScreenState.BATTLE_ACTIVE))
        self.assertIsNotNone(k.plan(_hud(130), ScreenState.BATTLE_ACTIVE))

    def test_arena_battle_switches_auto_on(self) -> None:
        from test_live_rewards import _arena

        m, _ = _arena(enable_pvp=True)
        self.assertEqual(m.decide(_hud(130)).target_label, "Auto")
        self.assertEqual(m.decide(_hud(245)).kind, ActionKind.WAIT)


class AutoToggleVisionTest(unittest.TestCase):
    def _frame(self, fill: int) -> np.ndarray:
        rgb = np.full((640, 1136, 3), 90, dtype=np.uint8)
        rgb[530:590, 55:115] = fill  # disc around the label at (85, 560)
        return rgb

    def test_grey_and_white_discs(self) -> None:
        vp = Rect(0, 0, 1136, 640)
        for fill, off in ((130, True), (245, False)):
            res = extract_battle_auto_toggle(self._frame(fill), vp, (AUTO,))
            self.assertIsNotNone(res)
            self.assertEqual(res[1] < 175, off)

    def test_locked_white_disc_on_black_background_reads_on(self) -> None:
        rgb = np.zeros((640, 1136, 3), dtype=np.uint8)  # dark battle scene
        rgb[540:590, 60:110] = 245  # white disc
        rgb[525:545, 78:92] = 40  # 天命对决 lock icon above the label
        res = extract_battle_auto_toggle(rgb, Rect(0, 0, 1136, 640), (AUTO,))
        self.assertGreater(res[1], 175)

    def test_no_label_no_toggle(self) -> None:
        self.assertIsNone(extract_battle_auto_toggle(self._frame(135), Rect(0, 0, 1136, 640), ()))


if __name__ == "__main__":
    unittest.main()
