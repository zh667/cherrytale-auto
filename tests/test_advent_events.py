"""降临 → 期间活动 (四周年, live 2026-12-16): OCR positions copied from real captures of the event page,
stage rows given as the vision layer reports them."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from cherrytale_auto.adapters.storage import load_advent_events, save_advent_events
from cherrytale_auto.domain import DiamondSafetyGuard, RunConfig, load_crusade_rules
from cherrytale_auto.domain.advent_events import (
    card_finished,
    card_progress,
    detail_header,
    event_key,
    lock_level,
    resolve_strategy,
    time_left,
)
from cherrytale_auto.domain.daily_models import (
    AdventEventPref,
    AdventEventsConfig,
    AdventEventSeen,
    DailyRoutineConfig,
    ExecutionReport,
)
from cherrytale_auto.domain.farming_machine import FarmingStateMachine
from cherrytale_auto.domain.models import (
    ActionKind,
    ActionPlan,
    ActivityStageRow,
    FrameObservation,
    Rect,
    ScreenState,
    StarConditionItem,
)
from cherrytale_auto.domain.state_machine import CrusadeStateMachine
from cherrytale_auto.vision.frame_utils import extract_activity_stage_rows

from test_review_fixes import _box

ROW_NY = (0.328, 0.453, 0.578, 0.703, 0.828)
TAG_Y = (0.155, 0.314, 0.475, 0.636, 0.795, 0.956)  # 期间活动 tags, list at its top
# Card progress for the seven cards as listed on 2026-12-16 (纪念 1/5, four towers 0/9 ...).
LEFT = (
    _box("依开始时间", 0.208, 0.100), _box("期间活动", 0.158, 0.155), _box("1/5", 0.311, 0.278),
    _box("区期间活动", 0.158, 0.314), _box("0/9", 0.311, 0.438), _box("期间活动", 0.159, 0.475),
    _box("0/9", 0.311, 0.598), _box("区期间活动", 0.158, 0.636), _box("0/9", 0.311, 0.758),
    _box("期间活动", 0.159, 0.795), _box("0/9", 0.309, 0.919), _box("区期间活动", 0.158, 0.956),
)


def _rows(*states: str, scroll: float = 0.0) -> tuple[ActivityStageRow, ...]:
    """'c3' cleared 3★, 'c' cleared, 'o' open, 'L' locked."""
    out = []
    for i, st in enumerate(states):
        ny = ROW_NY[i] + scroll
        out.append(
            ActivityStageRow(
                stage_no=i + 1, px=(int(1136 * 0.775), int(640 * ny)), unlocked=st != "L",
                stars=int(st[1:]) if st.startswith("c") and len(st) > 1 else 0, cleared=st.startswith("c"), scroll=scroll,
            )
        )
    return tuple(out)


def _page(title: str, rows: tuple[ActivityStageRow, ...], *extra, left=LEFT, badges=()) -> FrameObservation:
    boxes = [
        _box("降临", 0.061, 0.033), _box("269/106+", 0.673, 0.031), *left,
        _box("难度", 0.651, 0.186), _box(title, 0.528, 0.198), _box("通关奖励", 0.805, 0.220),
        _box("27d21:54:51", 0.529, 0.252), *extra,
    ]
    return FrameObservation.from_boxes(
        timestamp=100.0, image_width=1136, image_height=640, ocr_boxes=boxes, activity_stage_rows=rows,
        reward_badges=tuple(badges),
    )


def _detail(title: str, n: int) -> FrameObservation:
    return FrameObservation.from_boxes(
        timestamp=100.0, image_width=1136, image_height=640,
        ocr_boxes=[
            _box("关卡", 0.056, 0.034), _box(f"{title}关卡{n}", 0.719, 0.186), _box("星等条件", 0.501, 0.227),
            _box("可获得的奖励", 0.828, 0.227), _box("无资料", 0.492, 0.269), _box("关卡掉落", 0.502, 0.553),
            _box("通关奖励", 0.783, 0.553), _box("敌人强度", 0.137, 0.806), _box("战斗准备", 0.879, 0.806),
        ],
    )


def _won(stars: int | None = None) -> FrameObservation:
    conds = ()
    if stars is not None:
        conds = tuple(
            StarConditionItem(f"条件{i}", achieved=i < stars, bbox=Rect(600, 200 + 40 * i, 900, 230 + 40 * i))
            for i in range(3)
        )
    return FrameObservation.from_boxes(
        timestamp=100.0, image_width=1136, image_height=640,
        ocr_boxes=[_box("获得经验", 0.30, 0.60), _box("获得道具", 0.30, 0.75)], star_conditions=conds,
    )


LOST = FrameObservation.from_boxes(
    timestamp=100.0, image_width=1136, image_height=640,
    ocr_boxes=[_box("培养英雄", 0.30, 0.80), _box("召唤更多英雄", 0.50, 0.80)],
)


def _machine(**advent) -> tuple[FarmingStateMachine, ExecutionReport]:
    cfg = RunConfig(
        clear_strategy=advent.pop("crusade", "push_only"),
        incomplete_three_star_action=advent.pop("incomplete", "skip_next"),
        daily=DailyRoutineConfig(advent=AdventEventsConfig(**advent)),
    )
    rules = load_crusade_rules()
    rep = ExecutionReport()
    return FarmingStateMachine(cfg, DiamondSafetyGuard(rules.safety), CrusadeStateMachine(rules, cfg), "advent_events", rep), rep


def _win(m: FarmingStateMachine, stars: int | None = None):
    plan = None
    for _ in range(4):
        plan = m.decide(_won(stars))
        if plan is not None and plan.kind != ActionKind.WAIT:
            return plan
    return plan


def _first(m: FarmingStateMachine, obs: FrameObservation):
    """First look at an event: the stage list is pulled back to stage 1, then the real decision."""
    plan = m.decide(obs)
    if plan is not None and plan.kind == ActionKind.DRAG and "拉回第 1 关" in plan.reason:
        plan = m.decide(obs)
    return plan


def _back(m: FarmingStateMachine, obs: FrameObservation):
    """First look at the page after a win: one short wait for the medals to refresh."""
    plan = m.decide(obs)
    if plan is not None and plan.kind == ActionKind.WAIT and "等活动页刷新" in plan.reason:
        plan = m.decide(obs)
    return plan


def _row_of(plan) -> int:
    ny = plan.target_px[1] / 640
    return min(range(5), key=lambda i: abs(ROW_NY[i] - ny)) + 1


class PushOnEventTest(unittest.TestCase):
    def test_first_open_stage_is_fought_and_the_page_picks_the_next(self) -> None:
        m, rep = _machine()
        plan = _first(m, _page("四周年纪念", _rows("c", "o", "L", "L", "L")))
        self.assertEqual(plan.target_label, "关卡")
        self.assertEqual(_row_of(plan), 2)
        plan = m.decide(_detail("四周年纪念", 2))
        self.assertEqual(plan.target_label, "战斗准备")
        plan = _win(m)
        self.assertNotEqual(plan.target_label, "下一关")  # back to the page, not straight on
        plan = _back(m, _page("四周年纪念", _rows("c", "c", "o", "L", "L")))
        self.assertEqual(_row_of(plan), 3)

    def test_detail_page_of_another_event_is_left(self) -> None:
        m, _ = _machine()
        _first(m, _page("四周年纪念", _rows("c", "o", "L", "L", "L")))
        plan = m.decide(_detail("神之焰", 2))
        self.assertEqual(plan.target_label, "返回")

    def test_more_stages_below_are_reached_by_dragging_the_list(self) -> None:
        m, _ = _machine()
        plan = _first(m, _page("四周年纪念塔（初级）", _rows("c", "c", "c", "c", "c")))
        self.assertEqual(plan.kind, ActionKind.DRAG)
        self.assertGreater(plan.target_px[1], plan.drag_to_px[1])  # finger moves up: list scrolls on
        plan = m.decide(_page("四周年纪念塔（初级）", _rows("c", "o", "o", "o", "o", scroll=-0.009)))
        self.assertEqual(_row_of(plan), 2)

    def test_event_done_when_every_stage_is_cleared(self) -> None:
        m, rep = _machine()
        _first(m, _page("四周年纪念塔（初级）", _rows("c", "c", "c", "c", "c")))  # drag to the end
        plan = m.decide(_page("四周年纪念塔（初级）", _rows("c", "c", "c", "c", "c", scroll=-0.009)))
        self.assertIn("拉回开头", plan.reason)  # and back to the start: a fight may have left it anywhere
        plan = m.decide(_page("四周年纪念塔（初级）", _rows("c", "c", "c", "c", "c")))
        self.assertIn(plan.kind, (ActionKind.DRAG, ActionKind.CLICK))  # on to the next card
        self.assertIn("「四周年纪念塔（初级）」已全部通关", rep.to_detailed_markdown())


class ResultScreenTest(unittest.TestCase):
    def test_without_next_stage_the_door_icon_has_moved_right(self) -> None:
        """Live 2026-12-16: 关卡5 of 初级 had no 下一关; 0.735 is empty background there (clicked 10+ times)."""
        m, _ = _machine()
        _first(m, _page("四周年纪念塔（初级）", _rows("c", "c", "c", "c", "o")))
        m.decide(_detail("四周年纪念塔(初级)", 5))
        plan = _win(m)
        self.assertAlmostEqual(plan.target_px[0] / 1136, 0.858, delta=0.01)
        self.assertAlmostEqual(plan.target_px[1] / 640, 0.945, delta=0.01)


class StalePageTest(unittest.TestCase):
    def test_a_stage_won_this_run_is_not_fought_again_while_its_medal_lags(self) -> None:
        """Live 2026-12-16: back from the 关卡1 win the medal was still teal and 关卡1 was fought again."""
        m, rep = _machine()
        _first(m, _page("四周年纪念塔（初级）", _rows("o", "o", "o", "o", "c")))
        m.decide(_detail("四周年纪念塔(初级)", 1))
        _win(m)
        plan = _back(m, _page("四周年纪念塔（初级）", _rows("o", "o", "o", "o", "c")))
        self.assertEqual(_row_of(plan), 2)

    def test_the_same_slot_after_a_list_drag_is_another_stage(self) -> None:
        m, _ = _machine()
        _first(m, _page("四周年纪念塔（初级）", _rows("o", "o", "o", "o", "o")))
        m.decide(_detail("四周年纪念塔(初级)", 1))
        _win(m)
        plan = _back(m, _page("四周年纪念塔（初级）", _rows("o", "o", "o", "o", "o", scroll=-0.013)))
        self.assertEqual(_row_of(plan), 1)  # slot 1 at the list's end is 关卡5

    def test_a_stage_won_this_run_is_left_on_its_detail_page_when_the_slot_moved(self) -> None:
        """Live 2026-12-16: 四周年纪念 关卡3 picked at list offset -0.024, back at -0.002: fought twice."""
        m, _ = _machine()
        _first(m, _page("四周年纪念", _rows("c", "c", "o", "L", "L", scroll=-0.024)))
        m.decide(_detail("四周年纪念", 3))
        _win(m)
        plan = _back(m, _page("四周年纪念", _rows("c", "c", "o", "L", "L", scroll=-0.002)))
        self.assertEqual(_row_of(plan), 3)  # the page still shows it open: opened once more
        plan = m.decide(_detail("四周年纪念", 3))
        self.assertEqual(plan.target_label, "返回")
        plan = m.decide(_page("四周年纪念", _rows("c", "c", "o", "L", "L", scroll=-0.002)))
        self.assertNotEqual(plan.target_label, "关卡")  # remembered now: no third look

    def test_the_page_gets_a_moment_to_refresh_after_a_win(self) -> None:
        m, _ = _machine()
        _first(m, _page("四周年纪念", _rows("c", "o", "L", "L", "L")))
        m.decide(_detail("四周年纪念", 2))
        _win(m)
        plan = m.decide(_page("四周年纪念", _rows("c", "o", "L", "L", "L")))
        self.assertEqual(plan.kind, ActionKind.WAIT)

    def test_untitled_frames_of_our_own_fight_are_waited_out(self) -> None:
        """The victory pose has not one word on it; it came ~25 s into the fight."""
        m, _ = _machine()
        _first(m, _page("四周年纪念塔（初级）", _rows("o", "o", "o", "o", "o")))
        m.decide(_detail("四周年纪念塔(初级)", 1))
        blank = FrameObservation.from_boxes(timestamp=100.0, image_width=1136, image_height=640, ocr_boxes=[])
        for _ in range(30):
            plan = m.decide(blank)
            self.assertEqual(plan.kind, ActionKind.WAIT, plan.reason)


class LongRunTest(unittest.TestCase):
    def test_many_fights_in_a_row_are_not_read_as_a_stuck_loop(self) -> None:
        """Live 2026-12-16: after 8 fights the prep page's 一键组队 / 战斗开始 were all the 主线 watchdog
        had seen for 540 s, and it stopped the run."""
        m, _ = _machine()
        prep = m.combat_helper
        click = ActionPlan(kind=ActionKind.CLICK, state=ScreenState.STAGE_PREP, reason="", target_label="战斗开始")
        for fight in range(9):
            page = _page("四周年纪念塔（初级）", _rows("o", "o", "o", "o", "o"))
            _back(m, page) if fight else _first(m, page)
            self.assertEqual(m.decide(_detail("四周年纪念塔(初级)", fight + 1)).target_label, "战斗准备")
            for i in range(2):
                obs = FrameObservation.from_boxes(timestamp=100.0 + fight * 70 + i, image_width=1136, image_height=640, ocr_boxes=[])
                self.assertIsNone(prep._no_progress_stop(obs, click))
            _win(m)


class SkipTest(unittest.TestCase):
    def test_locked_event_is_skipped_with_the_level_it_needs(self) -> None:
        m, rep = _machine()
        locked = [_box("LV.50", 0.776, 0.331), _box("Lv.50", 0.776, 0.456)]
        plan = m.decide(_page("四周年纪念塔（地狱级）", _rows("L", "L", "L", "L", "L"), *locked))
        self.assertIn(plan.kind, (ActionKind.DRAG, ActionKind.CLICK))
        self.assertNotEqual(plan.target_label, "关卡")
        self.assertIn("需要 Lv.50 才能打", rep.to_detailed_markdown())
        self.assertEqual(rep.advent_events[0].lock_level, 50)

    def test_event_switched_off_on_the_events_page_is_not_played(self) -> None:
        m, rep = _machine(events={"神之焰": AdventEventPref(enabled=False)})
        plan = m.decide(_page("神之焰", _rows("c3", "o", "L", "L", "L")))
        self.assertNotEqual(plan.target_label, "关卡")
        self.assertIn("已在「活动」页设为不打", rep.to_detailed_markdown())

    def test_new_events_can_default_to_off(self) -> None:
        m, rep = _machine(new_events_enabled=False, events={"四周年纪念": AdventEventPref(enabled=True)})
        self.assertNotEqual(m.decide(_page("神之焰", _rows("c3", "o", "L", "L", "L"))).target_label, "关卡")
        m2, _ = _machine(new_events_enabled=False, events={"四周年纪念": AdventEventPref(enabled=True)})
        self.assertEqual(_first(m2, _page("四周年纪念", _rows("c", "o", "L", "L", "L"))).target_label, "关卡")

    def test_two_losses_in_a_row_move_on_to_the_next_event(self) -> None:
        m, rep = _machine(max_defeats=2)
        for _ in range(2):
            _first(m, _page("四周年纪念塔（高级）", _rows("o", "o", "o", "o", "o")))
            m.decide(_detail("四周年纪念塔(高级)", 1))
            m.decide(LOST)
        plan = m.decide(_page("四周年纪念塔（高级）", _rows("o", "o", "o", "o", "o")))
        self.assertNotEqual(plan.target_label, "关卡")
        self.assertIn("关卡1 连输 2 次", rep.to_detailed_markdown())

    def test_other_category_switches_to_period_events(self) -> None:
        m, _ = _machine()
        left = (_box("常驻活动", 0.158, 0.155), _box("常驻活动", 0.158, 0.314))
        plan = m.decide(_page("火之遗迹(物理)", _rows("c3", "o", "L", "L", "L"), left=left))
        self.assertEqual(plan.target_label, "期间活动")


class ListPositionTest(unittest.TestCase):
    def test_list_left_at_its_end_is_pulled_back_to_stage_one_first(self) -> None:
        """Live 2026-12-16: 初级 opened on stages 5-9 and 关卡5 was fought before 关卡1."""
        m, _ = _machine()
        plan = m.decide(_page("四周年纪念塔（初级）", _rows("o", "o", "o", "o", "o", scroll=-0.013)))
        self.assertEqual(plan.kind, ActionKind.DRAG)
        self.assertLess(plan.target_px[1], plan.drag_to_px[1])  # finger moves down: back to the top

    def test_after_a_fight_both_ends_are_checked_before_the_event_is_done(self) -> None:
        m, rep = _machine()
        _first(m, _page("四周年纪念塔（初级）", _rows("c", "c", "c", "c", "o", scroll=-0.013)))
        m.decide(_detail("四周年纪念塔(初级)", 9))
        _win(m)
        # Back on the page, still at the end: all cleared there; stages 1-4 were never played.
        plan = _back(m, _page("四周年纪念塔（初级）", _rows("c", "c", "c", "c", "c", scroll=-0.013)))
        self.assertEqual(plan.kind, ActionKind.DRAG)
        plan = m.decide(_page("四周年纪念塔（初级）", _rows("c", "c", "c", "c", "c", scroll=-0.013)))
        self.assertIn("拉回开头", plan.reason)
        plan = m.decide(_page("四周年纪念塔（初级）", _rows("o", "o", "o", "o", "c")))
        self.assertEqual(_row_of(plan), 1)
        self.assertNotIn("已全部通关", rep.to_detailed_markdown())


class ListDragTest(unittest.TestCase):
    def test_a_drag_lost_to_the_page_refresh_is_made_again(self) -> None:
        """Live 2026-12-16: back from 神之焰 关卡5 the drag down was lost (the page refreshed and put the
        list at the top), stages 6-9 were never seen and 5/9 was booked as all cleared."""
        m, rep = _machine()
        left = (_box("期间活动", 0.158, 0.155), _box("5/9", 0.311, 0.278))
        top = _page("神之焰", _rows("c3", "c3", "c2", "c3", "c3"), left=left)
        m._advent.scan.pending_y, m._advent.scan.title_before = 0.155, "x"  # opened from its card: 5/9
        plan = _first(m, top)
        self.assertIn("往下拉", plan.reason)
        plan = m.decide(top)  # the list did not move
        self.assertIn("没动", plan.reason)
        plan = m.decide(_page("神之焰", _rows("c3", "o", "L", "L", "L", scroll=-0.013), left=left))
        self.assertEqual(_row_of(plan), 2)

    def test_list_still_unmoved_after_retries_is_not_booked_as_all_cleared(self) -> None:
        m, rep = _machine()
        left = (_box("期间活动", 0.158, 0.155), _box("5/9", 0.311, 0.278))
        top = _page("神之焰", _rows("c3", "c3", "c2", "c3", "c3"), left=left)
        m._advent.scan.pending_y, m._advent.scan.title_before = 0.155, "x"
        _first(m, top)
        for _ in range(4):
            m.decide(top)
        text = rep.to_detailed_markdown()
        self.assertIn("还有 4 关没看到", text)
        self.assertNotIn("「神之焰」已全部通关", text)

    def test_three_star_event_shown_whole_is_not_dragged(self) -> None:
        """3 stages all on screen (魔王级 has 3): with 三星优先 the progress check alone would still drag."""
        m, rep = _machine(strategy="three_star")
        left = (_box("期间活动", 0.158, 0.155), _box("3/3", 0.311, 0.278))
        m._advent.scan.pending_y, m._advent.scan.title_before = 0.155, "x"
        plan = _first(m, _page("四周年纪念塔（魔王级）", _rows("c3", "c3", "c3"), left=left))
        self.assertNotEqual(plan.target_label, "关卡列表")
        self.assertIn("「四周年纪念塔（魔王级）」已全部三星", rep.to_detailed_markdown())

    def test_a_list_shown_whole_is_not_dragged(self) -> None:
        m, rep = _machine()
        left = (_box("期间活动", 0.158, 0.155), _box("5/5", 0.311, 0.278))
        m._advent.scan.pending_y, m._advent.scan.title_before = 0.155, "x"
        plan = _first(m, _page("四周年纪念", _rows("c", "c", "c", "c", "c"), left=left))
        self.assertNotEqual(plan.target_label, "关卡列表")
        self.assertIn("「四周年纪念」已全部通关", rep.to_detailed_markdown())


class FinishCardTest(unittest.TestCase):
    def _open_finished(self, text="FINISH", **kw):
        m, rep = _machine(**kw)
        left = (_box("期间活动", 0.158, 0.155), _box(text, 0.304, 0.278), _box("期间活动", 0.158, 0.314))
        m._advent.scan.pending_y, m._advent.scan.title_before = 0.155, "x"
        plan = m.decide(_page("四周年纪念", _rows("c", "c", "c", "c", "c"), left=left))
        return plan, rep

    def test_push_does_not_open_a_finished_card(self) -> None:
        """Live 2026-12-16: finished cards were opened and their lists dragged twice, ~12 s each."""
        plan, rep = self._open_finished()
        self.assertNotIn(plan.target_label, ("关卡列表", "关卡"))
        self.assertIn("「四周年纪念」已全部通关", rep.to_detailed_markdown())

    def test_a_waiting_star_chest_is_still_claimed(self) -> None:
        m, rep = _machine()
        left = (_box("期间活动", 0.158, 0.155), _box("FINISH", 0.304, 0.278))
        m._advent.scan.pending_y, m._advent.scan.title_before = 0.155, "x"
        plan = m.decide(_page("神之焰", _rows("c3", "c3", "c2", "c3", "c3"), left=left, badges=[(0.53, 0.78)]))
        self.assertEqual(plan.target_label, "星数宝箱")

    def test_tick_read_as_v_and_star_event_clear(self) -> None:
        """Live 2026-12-16: 中级 read `VFINISH` and was opened and dragged; 神之焰 shows `CLEAR ★24/27`."""
        for text in ("VFINISH", "CLEAR724/27", "CLEAR ★24/27"):
            plan, rep = self._open_finished(text)
            self.assertNotIn(plan.target_label, ("关卡列表", "关卡"), text)
            self.assertIn("「四周年纪念」已全部通关", rep.to_detailed_markdown(), text)

    def test_three_star_still_looks_inside(self) -> None:
        plan, _ = self._open_finished(strategy="three_star")
        self.assertEqual(plan.target_label, "关卡列表")


class StarChestTest(unittest.TestCase):
    def test_badged_star_chest_is_claimed_once(self) -> None:
        """Live 2026-12-16: 神之焰 9★ chest, badge at (0.45, 0.79), claim gave 1000 event currency and the
        badge stayed a few seconds."""
        m, rep = _machine()
        page = _page("神之焰", _rows("c3", "c3", "c2", "c3", "o"), badges=[(0.45, 0.79), (0.22, 0.41)])
        plan = _first(m, page)
        self.assertEqual(plan.target_label, "星数宝箱")
        self.assertAlmostEqual(plan.target_px[0] / 1136, 0.437, delta=0.01)
        self.assertAlmostEqual(plan.target_px[1] / 640, 0.807, delta=0.01)
        plan = m.decide(page)  # same badge still on: not clicked again
        self.assertEqual((plan.target_label, _row_of(plan)), ("关卡", 5))
        self.assertIn("星数宝箱", rep.to_detailed_markdown())

    def test_no_chest_clicks_on_events_without_stars(self) -> None:
        """The towers have an `EVENT 任务` button in that spot."""
        m, _ = _machine()
        plan = _first(m, _page("四周年纪念塔（中级）", _rows("c", "o", "o", "o", "o"), badges=[(0.53, 0.78)]))
        self.assertEqual(plan.target_label, "关卡")


class StarsTest(unittest.TestCase):
    def test_three_star_replays_a_cleared_stage_short_of_stars(self) -> None:
        m, _ = _machine(strategy="three_star")
        plan = _first(m, _page("神之焰", _rows("c3", "c1", "o", "L", "L")))
        self.assertEqual(_row_of(plan), 2)

    def test_push_goes_on_to_the_first_uncleared_stage(self) -> None:
        m, _ = _machine(strategy="push_only")
        plan = _first(m, _page("神之焰", _rows("c3", "c1", "o", "L", "L")))
        self.assertEqual(_row_of(plan), 3)

    def test_follow_crusade_takes_the_crusade_strategy(self) -> None:
        m, _ = _machine(crusade="three_star")
        self.assertEqual(_row_of(_first(m, _page("神之焰", _rows("c3", "c1", "o", "L", "L")))), 2)
        cfg = RunConfig(clear_strategy="push_only")
        self.assertEqual(resolve_strategy(cfg, "default"), "push_only")
        self.assertEqual(resolve_strategy(cfg, "three_star"), "three_star")

    def test_short_of_stars_with_pause_stops_the_run(self) -> None:
        m, rep = _machine(crusade="three_star", incomplete="pause")
        _first(m, _page("神之焰", _rows("c3", "o", "L", "L", "L")))
        m.decide(_detail("神之焰", 2))
        plan = _win(m, stars=2)
        self.assertEqual(plan.kind, ActionKind.STOP)
        self.assertIn("关卡2 只拿到 2 星", rep.to_detailed_markdown())

    def test_short_of_stars_with_skip_moves_to_the_next_event(self) -> None:
        m, rep = _machine(crusade="three_star", incomplete="skip_next")
        _first(m, _page("神之焰", _rows("c3", "o", "L", "L", "L")))
        m.decide(_detail("神之焰", 2))
        plan = _win(m, stars=1)
        self.assertNotEqual(plan.kind, ActionKind.STOP)
        plan = m.decide(_page("神之焰", _rows("c3", "c1", "o", "L", "L")))
        self.assertNotEqual(plan.target_label, "关卡")
        self.assertIn("按设置先换下一个活动", rep.to_detailed_markdown())


class CardScanTest(unittest.TestCase):
    def test_every_card_is_visited_then_the_task_ends(self) -> None:
        m, rep = _machine(events={t: AdventEventPref(enabled=False) for t in ("四周年纪念", "四周年纪念塔（初级）")})
        plan = m.decide(_page("四周年纪念", _rows("c", "o", "L", "L", "L")))
        self.assertEqual(plan.kind, ActionKind.DRAG)  # list back to its top first
        plan = m.decide(_page("四周年纪念", _rows("c", "o", "L", "L", "L")))  # did not move: at top
        self.assertEqual(plan.target_label, "活动卡片")
        self.assertAlmostEqual(plan.target_px[1] / 640, TAG_Y[0] + 0.07, delta=0.01)
        # Card 1 is the event already shown: no title change, one retry, then card 2.
        m.decide(_page("四周年纪念", _rows("c", "o", "L", "L", "L")))
        plan = m.decide(_page("四周年纪念", _rows("c", "o", "L", "L", "L")))
        self.assertAlmostEqual(plan.target_px[1] / 640, TAG_Y[1] + 0.07, delta=0.01)
        # Card 2 opens 初级 (switched off): its progress 0/9 is read from the card clicked. A first frame
        # without it (OCR misses the small text on the selected card now and then) is looked at again.
        no_prog = tuple(b for b in LEFT if b.text != "0/9" or abs(b.norm_y - 0.438) > 0.01)
        plan = m.decide(_page("四周年纪念塔（初级）", _rows("o", "o", "o", "o", "o"), left=no_prog))
        self.assertEqual(plan.kind, ActionKind.WAIT)
        m.decide(_page("四周年纪念塔（初级）", _rows("o", "o", "o", "o", "o")))
        rec = {r.title: r for r in rep.advent_events}["四周年纪念塔（初级）"]
        self.assertEqual((rec.done, rec.total), (0, 9))
        self.assertIn("已在「活动」页设为不打", rep.to_detailed_markdown())

    def test_progress_is_read_from_the_card_below_its_tag(self) -> None:
        obs = _page("x", ())
        self.assertEqual(card_progress(obs, TAG_Y[0]), (1, 5))
        self.assertEqual(card_progress(obs, TAG_Y[1]), (0, 9))
        self.assertIsNone(card_progress(obs, TAG_Y[5]))  # its progress is below the screen


class ParseTest(unittest.TestCase):
    def test_countdown_as_ocr_reads_it(self) -> None:
        """normalize_text drops `:`; the countdown was never saved before (live 2026-12-16)."""
        self.assertEqual(time_left(_page("x", ())), "27d21:54")
        obs = _page("x", (), left=())
        self.assertEqual(time_left(FrameObservation.from_boxes(
            timestamp=1.0, image_width=1136, image_height=640, ocr_boxes=[_box("3d 4:05:59", 0.529, 0.252)])), "3d04:05")
        self.assertEqual(time_left(obs), "27d21:54")

    def test_finished_card_shows_finish_instead_of_progress(self) -> None:
        obs = _page("x", (), left=(_box("期间活动", 0.159, 0.155), _box("FINISH", 0.304, 0.278)))
        self.assertTrue(card_finished(obs, 0.155))
        self.assertIsNone(card_progress(obs, 0.155))

    def test_titles_headers_and_levels(self) -> None:
        self.assertEqual(event_key("四周年纪念塔（初级）"), event_key("四周年纪念塔(初级)"))
        name, n = detail_header(_detail("四周年纪念塔(初级)", 7))
        self.assertEqual((event_key(name), n), (event_key("四周年纪念塔（初级）"), 7))
        obs = _page("x", (), _box("LV.60", 0.776, 0.331), _box("X500", 0.847, 0.353))
        self.assertEqual(lock_level(obs), 60)


class SavedListTest(unittest.TestCase):
    def test_runs_merge_by_title_and_old_events_drop_out(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "configs" / "advent_events.local.json"
            p.parent.mkdir()
            p.write_text(json.dumps({"events": [
                {"title": "旧活动", "seen_at": "2026-11-01 10:00", "status": "已全部通关"},
                {"title": "神之焰", "seen_at": "2099-01-01 10:00", "done": 1, "total": 9},
            ]}, ensure_ascii=False), encoding="utf-8")
            save_advent_events([AdventEventSeen(title="四周年纪念", done=3, total=5, seen_at="2099-01-02 10:00")], p)
            got = {e["title"]: e for e in load_advent_events(p)}
            self.assertEqual(set(got), {"神之焰", "四周年纪念"})
            self.assertEqual(got["四周年纪念"]["done"], 3)

    def test_a_run_that_read_no_progress_keeps_the_earlier_one(self) -> None:
        """Live 2026-12-16: the second run saw finished cards as FINISH (no `9/9`) and started on 神之焰's
        page, and the saved 9/9 and 5/9 were blanked."""
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "advent_events.local.json"
            save_advent_events([
                AdventEventSeen(title="中级", done=9, total=9, status="已全部通关", seen_at="2099-01-01 10:00"),
                AdventEventSeen(title="神之焰", done=5, total=9, stars_event=True, seen_at="2099-01-01 10:00"),
                AdventEventSeen(title="高级", done=0, total=9, seen_at="2099-01-01 10:00"),
            ], p)
            save_advent_events([
                AdventEventSeen(title="中级", status="已全部通关", seen_at="2099-01-02 10:00"),
                AdventEventSeen(title="神之焰", status="已全部通关", seen_at="2099-01-02 10:00"),
                AdventEventSeen(title="高级", status="关卡1 连输 2 次", seen_at="2099-01-02 10:00"),
            ], p)
            got = {e["title"]: (e["done"], e["total"], e["stars_event"]) for e in load_advent_events(p)}
            self.assertEqual(got, {"中级": (9, 9, None), "神之焰": (9, 9, True), "高级": (0, 9, None)})


class StageRowVisionTest(unittest.TestCase):
    """Synthetic frame in the measured colours: beige / grey panels on a light sky, green / teal / grey medals."""

    def _frame(self, scroll: float, medals: tuple[str, ...]) -> np.ndarray:
        img = np.full((640, 1136, 3), (222, 233, 235), np.uint8)
        for i, kind in enumerate(medals):
            top = 0.274 + i * 0.125 + scroll
            y0, y1 = int(top * 640), int((top + 0.103) * 640)
            img[y0:y1, int(0.740 * 1136) : int(0.880 * 1136)] = (126, 126, 114) if kind == "L" else (210, 201, 173)
            img[y0:y1, int(0.740 * 1136) : int(0.880 * 1136) : 7] = (150, 140, 110)  # panel texture (live std >= 7)
            cy, cx = int((0.328 + i * 0.125 + scroll) * 640), int(0.775 * 1136)
            colour = {"c": (107, 223, 115), "o": (20, 98, 104), "L": (64, 70, 73), "B": (107, 223, 115), "b": (20, 98, 104)}[kind]
            img[cy - 17 : cy + 13, cx - 15 : cx + 15] = colour
            if kind in "Bb":  # boss stage: a yellow face over most of the medal
                for x in range(cx - 15, cx + 15):
                    if x % 5 < 3:
                        img[cy - 17 : cy + 13, x] = (226, 196, 52)
                    elif x % 5 == 3 and kind == "b":
                        img[cy - 17 : cy + 13, x] = (107, 223, 115)  # the open one has some green too (17 %)
        return img

    def _read(self, img: np.ndarray):
        boxes = (_box("通关奖励", 0.805, 0.220), _box("难度", 0.651, 0.186))
        return extract_activity_stage_rows(img, Rect(0, 0, 1136, 640), boxes)

    def test_cleared_open_and_locked_medals(self) -> None:
        rows = self._read(self._frame(0.0, ("c", "o", "L", "L", "L")))
        self.assertEqual([(r.unlocked, r.cleared) for r in rows], [(True, True), (True, False)] + [(False, False)] * 3)

    def test_boss_medal_cleared_by_its_background(self) -> None:
        """Live 2026-12-16: 神之焰 关卡9 (boss) was fought again the next run; its face covers half the
        medal, so the share of green stayed under the limit for the other medals."""
        rows = self._read(self._frame(0.0, ("c", "c", "c", "c", "B")))
        self.assertEqual([r.cleared for r in rows], [True] * 5)
        rows = self._read(self._frame(0.0, ("c", "c", "c", "c", "b")))
        self.assertEqual([(r.unlocked, r.cleared) for r in rows][4], (True, False))

    def test_list_dragged_to_its_end_is_followed(self) -> None:
        rows = self._read(self._frame(-0.013, ("o", "o", "o", "o", "o")))
        self.assertEqual(len(rows), 5)
        self.assertAlmostEqual(rows[0].scroll, -0.013, delta=0.004)
        self.assertAlmostEqual(rows[0].px[1] / 640, 0.328 - 0.013, delta=0.004)


if __name__ == "__main__":
    unittest.main()
