"""荣耀之巅 (竞技 → 4th mode), from live frames of 2026-12-15 (1136x640 canvas coordinates)."""

from __future__ import annotations

import unittest
from dataclasses import replace

import numpy as np

from cherrytale_auto.domain.models import ActionKind
from cherrytale_auto.vision.frame_utils import extract_skip_anim_switch

from test_live_rewards import ARENA_HUB, REWARD_POPUP, _arena, _norm
from test_review_fixes import _box, _obs

MODE_PAGE = (
    _box("荣耀之巅", 0.085, 0.033), _box("58052+", 0.418, 0.031), _box("4900", 0.680, 0.031),
    _box("赛季倒数", 0.113, 0.117), _box("周结算倒数", 0.114, 0.161), _box("S20", 0.191, 0.209),
    _box("勇者川", 0.243, 0.305), _box("1000/1300", 0.243, 0.370), _box("总排名", 0.126, 0.439),
    _box("防守阵容", 0.125, 0.566), _box("战报", 0.258, 0.567), _box("今日可挑战次数", 0.127, 0.645),
    _box("挑战", 0.192, 0.742), _box("跳过战斗演出", 0.138, 0.817), _box("市集", 0.952, 0.228),
)


def _mode(left: int, skip_on: bool | None = True):
    return replace(_obs(*MODE_PAGE, _box(f"{left}/ 5", 0.239, 0.648)), skip_anim_on=skip_on)


_PREP_COMMON = (
    _box("组队", 0.060, 0.033), _box("热门", 0.733, 0.116), _box("战力", 0.882, 0.114),
    _box("玛瑞妮", 0.783, 0.239), _box("3693", 0.961, 0.291), _box("攻击队伍", 0.158, 0.655),
    _box("X", 0.895, 0.655), _box("暂无使用", 0.080, 0.736), _box("更换", 0.255, 0.741),
    _box("赛季特殊变化", 0.241, 0.942), _box("一键组队", 0.753, 0.930), _box("培养英雄", 0.090, 0.942),
    _box("队伍1", 0.419, 0.961), _box("队伍2", 0.504, 0.961), _box("队伍3", 0.588, 0.961),
)
PREP_LAST_TEAM_READY = _PREP_COMMON + (_box("X15142", 0.490, 0.886), _box("开始配对", 0.904, 0.930))
PREP_FIRST_TEAM_EMPTY = _PREP_COMMON + (_box("下一队", 0.904, 0.930),)
PREP_FIRST_TEAM_FILLED = _PREP_COMMON + (_box("X217799", 0.497, 0.886), _box("下一队", 0.904, 0.930))

BATTLE = (
    _box("172", 0.504, 0.044), _box("zh667", 0.205, 0.086), _box("Skip", 0.026, 0.134),
    _box("Auto)", 0.076, 0.875),
)
VERSUS = (_box("配对成功", 0.501, 0.286), _box("VS", 0.502, 0.483), _box("zh667", 0.140, 0.892))


def _result(won: tuple[bool, bool, bool], overall: str, pts: str) -> tuple:
    rounds = tuple(_box("胜利" if w else "失败", x, 0.388) for w, x in zip(won, (0.398, 0.502, 0.606)))
    return (
        _box("积分结算", 0.501, 0.211), _box("暂无使用", 0.088, 0.298), _box("战报", 0.501, 0.292),
        _box("第1场", 0.398, 0.341), _box("第2场", 0.502, 0.341), _box("第3场", 0.605, 0.341), *rounds,
        _box(overall, 0.387, 0.452), _box(pts, 0.618, 0.450), _box("积分总和", 0.403, 0.494),
        _box("1070", 0.614, 0.494), _box("距离升勇者1段位还需230积分", 0.500, 0.559, w=300),
        _box("奖励", 0.365, 0.608), _box("x10", 0.386, 0.723), _box("X3000", 0.453, 0.725),
        _box("zh667", 0.151, 0.784), _box("重新配对", 0.555, 0.809),
    )


RANK_CARD = (_box("勇者川", 0.502, 0.719), _box("1070/1300", 0.500, 0.792), _box("点选任一处继续", 0.501, 0.969))


class GloryFlowTest(unittest.TestCase):
    def _allowed(self, m, frame, plan) -> None:
        verdict = m.guard.verify_click(_obs(*frame) if isinstance(frame, tuple) else frame, plan)
        self.assertTrue(verdict.allowed, verdict.reason)

    def test_one_match_from_the_hub_to_the_result(self) -> None:
        m, report = _arena(enable_glory=True)
        plan = m.decide(_obs(*ARENA_HUB))
        self.assertEqual(plan.target_label, "荣耀之巅")

        # The switch is off: turn it on at the radio (never at its label).
        frame = _mode(5, skip_on=False)
        plan = m.decide(frame)
        self.assertEqual(plan.target_label, "跳过战斗演出开关")
        self.assertEqual(tuple(round(v, 3) for v in _norm(plan)), (0.083, 0.817))
        self._allowed(m, frame, plan)

        frame = _mode(5)
        plan = m.decide(frame)
        self.assertEqual(plan.target_label, "挑战")
        self._allowed(m, frame, plan)

        plan = m.decide(_obs(*PREP_LAST_TEAM_READY))
        self.assertEqual(plan.target_label, "开始配对")
        self._allowed(m, PREP_LAST_TEAM_READY, plan)

        # Matching on the same page, VERSUS, a battle, and the 组队 page flashing up after the last
        # battle: wait through all of it, never a second 开始配对.
        for frame in (PREP_LAST_TEAM_READY, VERSUS, BATTLE, PREP_LAST_TEAM_READY):
            self.assertEqual(m.decide(_obs(*frame)).kind, ActionKind.WAIT)

        plan = m.decide(_obs(*RANK_CARD))  # 点选任一处继续
        self.assertEqual(plan.kind, ActionKind.CLICK)

        frame = _result((True, False, True), "胜利", "+70")
        plan = m.decide(_obs(*frame))
        self.assertEqual(plan.target_label, "离开结算")
        self.assertEqual(tuple(round(v, 3) for v in _norm(plan)), (0.46, 0.809))
        self._allowed(m, frame, plan)
        self.assertEqual(m.decide(_obs(*frame)).target_label, "离开结算")  # still there: counted once

        self.assertIsNone(m.decide(_mode(0)))
        self.assertTrue(m.is_finished)
        md = report.to_detailed_markdown()
        self.assertIn("完成第 1 场配对：胜利（三队 2 胜 1 负，积分 +70；累计 1胜 0负）", md)
        self.assertEqual(md.count("完成第"), 1)

    def test_lost_match_is_counted_as_loss(self) -> None:
        m, report = _arena(enable_glory=True)
        m.decide(_mode(4))
        m.decide(_obs(*PREP_LAST_TEAM_READY))
        m.decide(_obs(*_result((False, False, False), "失败", "0")))
        self.assertIn("完成第 1 场配对：失败（三队 0 胜 3 负；累计 0胜 1负）", report.to_detailed_markdown())

    def test_empty_teams_are_filled_one_by_one(self) -> None:
        m, _ = _arena(enable_glory=True)
        m.decide(_mode(5))
        self.assertEqual(m.decide(_obs(*PREP_FIRST_TEAM_EMPTY)).target_label, "一键组队")
        self.assertEqual(m.decide(_obs(*PREP_FIRST_TEAM_FILLED)).target_label, "下一队")
        self.assertEqual(m.decide(_obs(*PREP_FIRST_TEAM_EMPTY)).target_label, "一键组队")
        self.assertEqual(m.decide(_obs(*PREP_FIRST_TEAM_FILLED)).target_label, "下一队")
        self.assertEqual(m.decide(_obs(*PREP_LAST_TEAM_READY)).target_label, "开始配对")

    def test_leftover_result_is_left_without_counting(self) -> None:
        m, report = _arena(enable_glory=True)
        self.assertEqual(m.decide(_obs(*_result((True, True, False), "胜利", "+70"))).target_label, "离开结算")
        self.assertNotIn("完成第", report.to_detailed_markdown())

    def test_no_attempts_left_never_touches_the_plus(self) -> None:
        m, report = _arena(enable_glory=True)
        self.assertIsNone(m.decide(_mode(0)))
        self.assertIn("今日免费挑战次数已打完", report.to_detailed_markdown())

    def test_switch_left_alone_when_the_setting_is_off(self) -> None:
        m, _ = _arena(enable_glory=True, glory_skip_anim=False)
        self.assertEqual(m.decide(_mode(5, skip_on=False)).target_label, "挑战")

    def test_label_of_the_switch_is_never_clicked_by_the_other_modes(self) -> None:
        # Before 荣耀之巅 had its own handler, its page went through the generic battle code,
        # which takes 「跳过战斗演出」 for a skip button (a click there starts a match).
        m, _ = _arena(enable_glory=True)
        plan = m.decide(_mode(5, skip_on=None))
        self.assertNotEqual(plan.target_label, "跳过战斗演出")

    def test_unrecognised_after_start_waits_then_gives_up(self) -> None:
        m, report = _arena(enable_glory=True)
        m.decide(_mode(5))
        m.decide(_obs(*PREP_LAST_TEAM_READY))
        for _ in range(240):
            self.assertEqual(m.decide(_obs(*BATTLE)).kind, ActionKind.WAIT)
        m.decide(_obs(*BATTLE))
        self.assertIn("对决等了太久", report.to_detailed_markdown())

    def test_reward_popup_still_dismissed(self) -> None:
        m, _ = _arena(enable_glory=True)
        self.assertEqual(m.decide(_obs(*REWARD_POPUP)).kind, ActionKind.CLICK)


class SkipSwitchPixelsTest(unittest.TestCase):
    def _frame(self, centre: tuple[int, int, int]) -> np.ndarray:
        img = np.full((640, 1136, 3), (150, 120, 120), dtype=np.uint8)  # brown banner
        cx, cy = int(0.083 * 1136), int(0.817 * 640)
        img[cy - 9 : cy + 10, cx - 9 : cx + 10] = (252, 255, 246)  # white disc
        img[cy - 4 : cy + 5, cx - 4 : cx + 5] = centre
        return img

    def test_white_disc_is_off_and_orange_dot_is_on(self) -> None:
        label = (_box("跳过战斗演出", 0.138, 0.817),)
        self.assertIs(extract_skip_anim_switch(self._frame((252, 255, 246)), label), False)
        self.assertIs(extract_skip_anim_switch(self._frame((246, 182, 72)), label), True)

    def test_no_label_no_reading(self) -> None:
        self.assertIsNone(extract_skip_anim_switch(self._frame((246, 182, 72)), ()))
        toast = (_box("已开启，跳过战斗演出", 0.138, 0.817),)
        self.assertIsNone(extract_skip_anim_switch(self._frame((246, 182, 72)), toast))


if __name__ == "__main__":
    unittest.main()
