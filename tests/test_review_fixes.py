"""Regression tests for the 2026-12-11 review findings (daily suite, guard, rewards)."""

from __future__ import annotations

import unittest

from cherrytale_auto.domain import (
    ActionKind,
    ActionPlan,
    DailySuiteStateMachine,
    DiamondSafetyGuard,
    FrameObservation,
    OcrBox,
    Rect,
    RunConfig,
    ScreenState,
    StarConditionItem,
    StopReason,
    load_crusade_rules,
)
from cherrytale_auto.domain.arena_machine import ArenaStateMachine
from cherrytale_auto.domain.daily_models import (
    ArenaDailyConfig,
    AwardsClaimConfig,
    BanquetIdleConfig,
    DailyRoutineConfig,
    ExecutionReport,
    MaterialFarmConfig,
)
from cherrytale_auto.domain.rewards_machine import RewardsStateMachine

RULES = load_crusade_rules()


def _box(text: str, nx: float, ny: float, w: int = 80, h: int = 24) -> OcrBox:
    cx, cy = int(1136 * nx), int(640 * ny)
    r = Rect(cx - w // 2, cy - h // 2, cx + w // 2, cy + h // 2)
    return OcrBox(
        text=text,
        confidence=0.99,
        bbox=r,
        norm_x=nx,
        norm_y=ny,
        norm_rect=(r.left / 1136, r.top / 640, r.right / 1136, r.bottom / 640),
    )


def _obs(*boxes: OcrBox, ts: float = 100.0, stars: tuple[StarConditionItem, ...] = ()) -> FrameObservation:
    return FrameObservation.from_boxes(
        timestamp=ts,
        image_width=1136,
        image_height=640,
        ocr_boxes=list(boxes),
        star_conditions=stars,
    )


# Real `Global_TextDialog` buy-stamina popup OCR (live capture 2026-12-11 12:49:23).
STAMINA_DIALOG = (
    _box("38104", 0.413, 0.031),
    _box("6/92+", 0.684, 0.031),
    _box("系统讯息", 0.501, 0.331),
    _box("尚有体力药水还没使用，确定要以钻石购买体力吗？", 0.420, 0.397, w=366),
    _box("购买体力", 0.426, 0.684),
    _box("使用道具", 0.576, 0.686),
)

# Real lobby OCR (live capture 2026-12-10 23:41:45): no 信箱 / 好友 / 公会 / 锻炼 labels.
LOBBY = (
    _box("总战力：94296", 0.12, 0.07),
    _box("特惠礼包", 0.85, 0.18),
    _box("福利", 0.91, 0.18),
    _box("在线奖励", 0.05, 0.25),
    _box("竞技", 0.91, 0.30),
    _box("征途任务", 0.75, 0.55),
    _box("传送门", 0.70, 0.90),
    _box("背包", 0.60, 0.95),
    _box("任务", 0.68, 0.95),
    _box("冒险", 0.94, 0.95),
)


class StaminaExhaustedTailTasksTest(unittest.TestCase):
    def _machine(self) -> DailySuiteStateMachine:
        cfg = RunConfig(daily=DailyRoutineConfig(enabled_tasks=["crusade", "awards"]))
        return DailySuiteStateMachine(RULES, cfg)

    def test_closes_real_dialog_via_title_bar_icon_and_guard_allows_it(self) -> None:
        m = self._machine()
        obs = _obs(*STAMINA_DIALOG)
        plan = m.decide(obs)
        self.assertEqual(plan.kind, ActionKind.CLICK)
        self.assertEqual(plan.target_label, "关闭")
        x, y = plan.target_px
        # Measured close icon centre on the live frame: (0.750, 0.310)
        self.assertAlmostEqual(x / 1136, 0.750, delta=0.01)
        self.assertAlmostEqual(y / 640, 0.310, delta=0.01)
        verdict = m.guard.verify_click(obs, plan)
        self.assertTrue(verdict.allowed, verdict.reason)
        self.assertEqual(m.current_task_key(), "awards")

    def test_stops_honestly_when_dialog_cannot_be_closed(self) -> None:
        m = self._machine()
        obs = _obs(_box("体力不足", 0.5, 0.4))  # no close control recognised
        plan = m.decide(obs)
        self.assertEqual(plan.kind, ActionKind.STOP)
        self.assertEqual(plan.stop_reason, StopReason.STAMINA_EXHAUSTED)
        md = m.stats.report.to_detailed_markdown()
        self.assertIn("体力耗尽停机，未执行", md)

    def test_gives_up_after_three_failed_close_attempts(self) -> None:
        m = self._machine()
        obs = _obs(*STAMINA_DIALOG)
        kinds = [m.decide(obs).kind for _ in range(4)]
        self.assertEqual(kinds[:3], [ActionKind.CLICK] * 3)
        self.assertEqual(kinds[3], ActionKind.STOP)


class GuardStaminaDismissScopeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.guard = DiamondSafetyGuard(RULES.safety)
        self.obs = _obs(*STAMINA_DIALOG)

    def _plan(self, label: str, nx: float, ny: float, flag: bool) -> ActionPlan:
        return ActionPlan(
            kind=ActionKind.CLICK,
            state=ScreenState.STAMINA_EXHAUSTED,
            reason="t",
            target_px=self.obs.viewport.to_px(nx, ny),
            target_label=label,
            allow_on_stamina_dismiss=flag,
        )

    def test_buy_button_is_blocked_even_with_dismiss_flag(self) -> None:
        self.assertFalse(self.guard.verify_click(self.obs, self._plan("购买体力", 0.426, 0.684, True)).allowed)

    def test_use_potion_button_is_blocked_even_with_dismiss_flag(self) -> None:
        self.assertFalse(self.guard.verify_click(self.obs, self._plan("使用道具", 0.576, 0.686, True)).allowed)

    def test_close_without_flag_is_still_blocked(self) -> None:
        self.assertFalse(self.guard.verify_click(self.obs, self._plan("关闭", 0.750, 0.310, False)).allowed)

    def test_close_label_next_to_buy_button_is_blocked_by_proximity(self) -> None:
        self.assertFalse(self.guard.verify_click(self.obs, self._plan("关闭", 0.44, 0.684, True)).allowed)

    def test_spend_modal_is_never_dismissable(self) -> None:
        obs = _obs(_box("若要重置获取次数，需花费50钻", 0.5, 0.40, w=300), _box("关闭", 0.75, 0.31))
        plan = ActionPlan(
            kind=ActionKind.CLICK,
            state=ScreenState.SPEND_MODAL_BLOCKED,
            reason="t",
            target_px=obs.viewport.to_px(0.75, 0.31),
            target_label="关闭",
            allow_on_stamina_dismiss=True,
        )
        self.assertFalse(self.guard.verify_click(obs, plan).allowed)


class HardSpendPhrasesFromGameTextTest(unittest.TestCase):
    """Real diamond dialogs from LanguageSettings_zhcn.txt must hit Layer 1 directly."""

    def test_real_dialogs_are_hard_stops(self) -> None:
        guard = DiamondSafetyGuard(RULES.safety)
        for text in (
            "刷新订单将花费50钻石，确定要继续刷新此订单吗？",
            "若要重置获取次数，需花费50钻",
            "您要花50钻石刷新英雄的心情吗？",
        ):
            finding = guard.inspect_screen(_obs(_box(text, 0.5, 0.4, w=360)))
            self.assertEqual(finding.blocking_state, ScreenState.SPEND_MODAL_BLOCKED, text)


class FarmingVictoryTest(unittest.TestCase):
    def _machine(self) -> DailySuiteStateMachine:
        cfg = RunConfig(
            daily=DailyRoutineConfig(
                enabled_tasks=["material"],
                material=MaterialFarmConfig(selected_areas=["经验书挑战"], count_per_area=3),
            )
        )
        m = DailySuiteStateMachine(RULES, cfg)
        m.decide(_obs(_box("2:58", 0.05, 0.03), _box("Auto", 0.93, 0.93)))  # this run's own fight
        return m

    def test_victory_screen_does_not_crash_and_counts_once(self) -> None:
        m = self._machine()
        lit = Rect(0, 0, 10, 10)
        stars = tuple(StarConditionItem(text=f"c{i}", achieved=True, bbox=lit) for i in range(3))
        win = _obs(_box("获得经验", 0.45, 0.2), _box("获得道具", 0.45, 0.45), _box("离开", 0.7, 0.9), stars=stars)
        for _ in range(3):  # the settlement screen often survives several ticks
            plan = m.decide(win)
            self.assertEqual(plan.kind, ActionKind.CLICK)
        self.assertEqual(m._active_handler._jobs[0].runs_done, 1)

    def test_next_settlement_after_leaving_counts_again(self) -> None:
        m = self._machine()
        win = _obs(_box("获得经验", 0.45, 0.2), _box("离开", 0.7, 0.9))
        for _ in range(3):  # the stars light up while the page stays
            m.decide(win)
        m.decide(_obs(_box("经验书挑战", 0.3, 0.3)))
        m.decide(win)  # back on the same result page: still the first fight
        self.assertEqual(m._active_handler._jobs[0].runs_done, 1)
        # The next fight passes the stage's detail page (or the team page / battle clock).
        m.decide(_obs(_box("经验书挑战4", 0.7, 0.19), _box("星等条件", 0.5, 0.23), _box("战斗准备", 0.88, 0.81)))
        for _ in range(3):
            m.decide(win)
        self.assertEqual(m._active_handler._jobs[0].runs_done, 2)


class FarmingDefeatTest(unittest.TestCase):
    def test_battle_failed_page_is_a_defeat_left_by_the_arrow(self) -> None:
        # Live 2026-12-13 火之遗迹(物理)关卡3 lost: the page reads only its shortcut links.
        from cherrytale_auto.domain.daily_models import RelicFarmConfig

        cfg = RunConfig(daily=DailyRoutineConfig(enabled_tasks=["relic"], relic=RelicFarmConfig(
            selected_areas=["火之遗迹(物理)"], count_per_area=1, strategy="fight_highest")))
        m = DailySuiteStateMachine(RULES, cfg)
        m.decide(_obs(_box("2:57", 0.05, 0.03), _box("火之遗迹（物理）关卡3", 0.2, 0.03), _box("Auto", 0.05, 0.93)))
        failed = _obs(_box("Battle Failed", 0.499, 0.087), _box("培养英雄", 0.673, 0.344), _box("Go", 0.884, 0.344),
                      _box("召唤更多英雄", 0.689, 0.460), _box("Go", 0.884, 0.460), _box("购买礼包", 0.673, 0.577),
                      _box("Go", 0.884, 0.577), _box("市集", 0.658, 0.693), _box("Go", 0.884, 0.693))
        plan = m.decide(failed)
        self.assertEqual(plan.state, ScreenState.BATTLE_DEFEAT, plan.reason)
        self.assertAlmostEqual(plan.target_px[0] / 1136, 0.940, delta=0.01)
        self.assertTrue(m.guard.verify_click(failed, plan).allowed)
        self.assertNotIn("未在当前开放列表中找到", m.stats.report.to_detailed_markdown())

    def test_a_defeat_left_over_from_before_the_run_changes_nothing(self) -> None:
        from cherrytale_auto.domain.daily_models import RelicFarmConfig

        cfg = RunConfig(daily=DailyRoutineConfig(enabled_tasks=["relic"], relic=RelicFarmConfig(
            selected_areas=["火之遗迹(物理)"], count_per_area=1, strategy="fight_highest")))
        m = DailySuiteStateMachine(RULES, cfg)
        failed = _obs(_box("Battle Failed", 0.499, 0.087), _box("召唤更多英雄", 0.689, 0.460), _box("Go", 0.884, 0.460))
        plan = m.decide(failed)
        self.assertAlmostEqual(plan.target_px[0] / 1136, 0.940, delta=0.01)
        self.assertEqual(m._active_handler._jobs[0].difficulty_offset, 0)
        self.assertNotIn("战败", m.stats.report.to_detailed_markdown())


class ArenaResultCountTest(unittest.TestCase):
    def test_settlement_screen_counted_once(self) -> None:
        report = ExecutionReport()
        cfg = RunConfig(daily=DailyRoutineConfig(arena=ArenaDailyConfig(enable_yimo=False, enable_wudou=False)))
        m = ArenaStateMachine(cfg, DiamondSafetyGuard(RULES.safety), report)
        win = _obs(_box("战斗胜利", 0.5, 0.3), _box("确定", 0.5, 0.86))
        m._jobs[0].battle_pending = True  # this sub-mode started the fight
        for _ in range(3):
            self.assertEqual(m.decide(win).kind, ActionKind.CLICK)
        self.assertEqual(m._jobs[0].fights_done, 1)


class RewardsNavigationTest(unittest.TestCase):
    def _awards(self, **flags: bool) -> tuple[RewardsStateMachine, ExecutionReport]:
        base = {k: False for k in AwardsClaimConfig.model_fields if isinstance(AwardsClaimConfig.model_fields[k].default, bool)}
        base.update(flags)
        cfg = RunConfig(daily=DailyRoutineConfig(awards=AwardsClaimConfig(**base)))
        report = ExecutionReport()
        return RewardsStateMachine(cfg, DiamondSafetyGuard(RULES.safety), "awards", report), report

    def test_missing_lobby_entry_is_reported_not_silently_skipped(self) -> None:
        cfg = RunConfig(
            daily=DailyRoutineConfig(
                banquet_idle=BanquetIdleConfig(
                    eat_banquet=False,
                    claim_training_dummy=True,
                    claim_grandline_supply=False,
                    claim_top_pvp_orb=False,
                )
            )
        )
        report = ExecutionReport()
        m = RewardsStateMachine(cfg, DiamondSafetyGuard(RULES.safety), "banquet_idle", report)
        for _ in range(2):  # OCR may miss a label on one frame: it looks twice more first
            self.assertEqual(m.decide(_obs(*LOBBY)).kind, ActionKind.WAIT)
        self.assertIsNone(m.decide(_obs(*LOBBY)))
        md = report.to_detailed_markdown()
        self.assertIn("还没有「锻炼」入口（多半是等级不够", md)
        self.assertNotIn("所有勾选任务均已正常执行完毕", md)

    def test_mail_uses_measured_icon_when_no_text_label(self) -> None:
        m, _ = self._awards(claim_mail=True)
        plan = m.decide(_obs(*LOBBY))
        self.assertEqual(plan.target_label, "信箱")
        self.assertAlmostEqual(plan.target_px[0] / 1136, 0.970, delta=0.01)
        self.assertAlmostEqual(plan.target_px[1] / 640, 0.045, delta=0.01)
        self.assertTrue(DiamondSafetyGuard(RULES.safety).verify_click(_obs(*LOBBY), plan).allowed)

    def test_missions_page_claims_each_row_then_walks_tabs(self) -> None:
        m, report = self._awards(claim_daily_weekly_missions=True)
        m.decide(_obs(*LOBBY))
        tabs = (_box("任务", 0.06, 0.03), _box("每日", 0.13, 0.20), _box("每周", 0.13, 0.30), _box("主线", 0.13, 0.50))
        self.assertEqual(m.decide(_obs(*tabs)).target_label, "每日")
        row = (_box("采购达成", 0.30, 0.30), _box("1/1", 0.31, 0.36), _box("领取", 0.89, 0.33))
        self.assertEqual(m.decide(_obs(*tabs, *row)).target_label, "领取")
        self.assertNotIn("任务奖励", report.to_detailed_markdown())  # not before it is confirmed
        plan = m.decide(_obs(*tabs, _box("前往", 0.89, 0.33)))
        self.assertIn("「每日」任务奖励", report.to_detailed_markdown())
        self.assertEqual(plan.target_label, "每周")

    def test_missions_entry_prefers_exact_label_over_journey_quests(self) -> None:
        m, _ = self._awards(claim_daily_weekly_missions=True)
        plan = m.decide(_obs(*LOBBY))
        self.assertEqual(plan.target_label, "任务")

    def test_loading_frame_after_entry_click_waits_instead_of_finishing(self) -> None:
        m, _ = self._awards(claim_daily_weekly_missions=True)
        m.decide(_obs(*LOBBY))
        loading = _obs(_box("Loading", 0.5, 0.5))
        plan = m.decide(loading)
        self.assertIsNotNone(plan)
        self.assertEqual(plan.kind, ActionKind.WAIT)
        self.assertFalse(m.is_finished)


if __name__ == "__main__":
    unittest.main()


TEAM_PREP = (
    _box("组队", 0.06, 0.03),
    _box("3/93+", 0.684, 0.031),
    _box("筛选", 0.30, 0.20),
    _box("一键组队", 0.70, 0.90),
    _box("战斗开始", 0.88, 0.90),
)


class StaminaDrainedLoopTest(unittest.TestCase):
    """Live 2026-12-11: after stamina ran out, crusade (queued after arena) reopened the
    buy-stamina dialog 262 times in 30 minutes."""

    def _suite(self):
        from cherrytale_auto.domain import DailySuiteStateMachine

        cfg = RunConfig(daily=DailyRoutineConfig(enabled_tasks=["relic", "arena", "crusade", "awards"]))
        return DailySuiteStateMachine(RULES, cfg)

    def test_stamina_tasks_after_drain_are_skipped(self) -> None:
        m = self._suite()
        m._task_idx = m._queue.index("relic")
        m.decide(_obs(*STAMINA_DIALOG))
        self.assertEqual(m.current_task_key(), "arena")
        m._advance_task()  # arena finished
        self.assertEqual(m.current_task_key(), "awards")
        self.assertIn("因体力已耗尽，跳过此耗体任务", m.stats.report.to_detailed_markdown())

    def test_dialog_that_keeps_coming_back_ends_the_run(self) -> None:
        m = self._suite()
        m._task_idx = m._queue.index("relic")
        last = None
        for i in range(40):
            last = m.decide(_obs(*(STAMINA_DIALOG if i % 2 == 0 else TEAM_PREP), ts=100.0 + i))
            if last.kind == ActionKind.STOP:
                break
        self.assertEqual(last.kind, ActionKind.STOP)
        self.assertEqual(last.stop_reason, StopReason.STAMINA_EXHAUSTED)
