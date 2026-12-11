"""Regression tests from the 2026-12-11 live run (OCR positions copied from real captures)."""

from __future__ import annotations

import unittest

from cherrytale_auto.domain import ActionKind, ActionPlan, DiamondSafetyGuard, ScreenState, load_crusade_rules
from cherrytale_auto.domain.daily_models import AwardsClaimConfig, DailyRoutineConfig, ExecutionReport
from cherrytale_auto.domain.models import RunConfig
from cherrytale_auto.domain.navigation import navigate_back_to_lobby
from cherrytale_auto.domain.rewards_machine import RewardsStateMachine

from test_review_fixes import _box, _obs

RULES = load_crusade_rules()
OFF = {f: False for f in AwardsClaimConfig.model_fields}

LIVE_LOBBY = (
    _box("zh667", 0.096, 0.031),
    _box("总战力：204795", 0.124, 0.070),
    _box("特惠礼包", 0.849, 0.184),
    _box("福利", 0.910, 0.183, w=40),
    _box("召唤", 0.970, 0.177, w=40),
    _box("在线奖励", 0.051, 0.245),
    _box("竞技", 0.950, 0.631),
    _box("降临", 0.950, 0.778),
    _box("传送门", 0.263, 0.975),
    _box("背包", 0.336, 0.973),
    _box("任务", 0.511, 0.977),
    _box("市集", 0.806, 0.977),
    _box("冒险", 0.939, 0.966),
)
MISSION_TABS = (
    _box("任务", 0.06, 0.03),
    _box("每日", 0.13, 0.20),
    _box("每周", 0.13, 0.30),
    _box("征途指引", 0.13, 0.40),
    _box("主线", 0.13, 0.50),
    _box("公会", 0.13, 0.61),
)
# Weekly tab: `冒险展开！ 累积登入5天 2/5` has a greyed `领取`.
WEEKLY_GREY = (
    _box("冒险展开！", 0.27, 0.30),
    _box("累积登入5天", 0.28, 0.36),
    _box("2/5", 0.31, 0.408),
    _box("领取", 0.879, 0.354),
    _box("采购达成", 0.27, 0.46),
    _box("前往", 0.888, 0.51),
)
MAIL = (
    _box("信箱", 0.501, 0.111),
    _box("完成进行降临25次成就", 0.225, 0.180, w=200),
    _box("领取", 0.879, 0.205),
    _box("完成技能升级900次成就", 0.230, 0.284, w=200),
    _box("领取", 0.879, 0.309),
    _box("已领取", 0.880, 0.416),
    _box("×", 0.930, 0.091, w=24),
    _box("2", 0.166, 0.942),
    _box("一键领取最多只能领取30封，邮件只会保留30天，过期后系统会自动删除。", 0.471, 0.942, w=460),
    _box("一键领取", 0.864, 0.941),
)
MAIL_DONE = tuple(b for b in MAIL if b.text != "领取")
FRIENDS_EMPTY = (
    _box("好友", 0.060, 0.034),
    _box("好友列表", 0.097, 0.120),
    _box("收到申请", 0.272, 0.120),
    _box("我的好友（0/50）", 0.228, 0.925),
    _box("一键赠送", 0.779, 0.938),
    _box("一键领取", 0.916, 0.939),
)
GUILD_MAIN = (
    _box("公会", 0.062, 0.033),
    _box("公会市集", 0.881, 0.252),
    _box("公会签到", 0.721, 0.269),
    _box("公会大厅", 0.600, 0.355),
    _box("公会挖矿", 0.662, 0.489),
)
GUILD_BINGO_DONE = (
    _box("公会签到", 0.084, 0.033),
    _box("2条连线", 0.146, 0.130),
    _box("豪华奖励", 0.820, 0.136),
    _box("签到完成", 0.853, 0.808),
    _box("签到记录", 0.820, 0.945),
)
GUILD_HALL = (
    _box("公会大厅", 0.083, 0.033),
    _box("贡献值", 0.445, 0.442),
    _box("初级捐献", 0.727, 0.512),
    _box("公会经验", 0.561, 0.556),
    _box("捐献", 0.831, 0.609, w=50),
    _box("5000", 0.905, 0.609, w=50),
    _box("中级捐献", 0.727, 0.748),
    _box("捐献次数：4/5", 0.929, 0.858),
)
GUILD_MINE = (
    _box("公会挖矿", 0.083, 0.033),
    _box("个人", 0.491, 0.144),
    _box("挖矿", 0.890, 0.298),
    _box("可执行个人数量：8/8", 0.170, 0.820),
    _box("100", 0.383, 0.952),
    _box("刷新", 0.441, 0.952),
    _box("一键挖矿", 0.691, 0.952),
)


def _machine(**flags: bool) -> tuple[RewardsStateMachine, ExecutionReport]:
    cfg = RunConfig(daily=DailyRoutineConfig(awards=AwardsClaimConfig(**{**OFF, **flags})))
    report = ExecutionReport()
    return RewardsStateMachine(cfg, DiamondSafetyGuard(RULES.safety), "awards", report), report


def _norm(plan: ActionPlan) -> tuple[float, float]:
    return plan.target_px[0] / 1136, plan.target_px[1] / 640


class MissionGreyButtonTest(unittest.TestCase):
    def _on_weekly(self) -> RewardsStateMachine:
        m, _ = _machine(claim_daily_weekly_missions=True)
        m.decide(_obs(*LIVE_LOBBY))
        self.assertEqual(m.decide(_obs(*MISSION_TABS)).target_label, "每日")
        self.assertEqual(m.decide(_obs(*MISSION_TABS)).target_label, "每周")
        return m

    def test_unfinished_row_button_is_not_clicked(self) -> None:
        m = self._on_weekly()
        plan = m.decide(_obs(*MISSION_TABS, *WEEKLY_GREY))
        self.assertEqual(plan.target_label, "征途指引")

    def test_button_that_stays_after_click_is_not_clicked_again(self) -> None:
        m = self._on_weekly()
        row = (_box("冒险展开！", 0.27, 0.30), _box("领取", 0.879, 0.354))  # progress not read by OCR
        self.assertEqual(m.decide(_obs(*MISSION_TABS, *row)).target_label, "领取")
        plan = m.decide(_obs(*MISSION_TABS, *row))
        self.assertEqual(plan.target_label, "征途指引")
        self.assertNotIn("任务奖励", m.report.to_detailed_markdown())


class MailTest(unittest.TestCase):
    def test_clicks_real_button_not_hint_text_and_confirms(self) -> None:
        m, report = _machine(claim_mail=True)
        plan = m.decide(_obs(*MAIL))
        self.assertEqual(plan.target_label, "一键领取")
        self.assertAlmostEqual(_norm(plan)[0], 0.864, delta=0.01)
        self.assertNotIn("已一键领取", report.to_detailed_markdown())
        self.assertIsNone(m.decide(_obs(*MAIL_DONE)))
        self.assertIn("已一键领取信箱奖励邮件（2 封）", report.to_detailed_markdown())

    def test_still_unclaimed_after_retries_is_reported(self) -> None:
        m, report = _machine(claim_mail=True)
        for _ in range(3):
            self.assertEqual(m.decide(_obs(*MAIL)).target_label, "一键领取")
        self.assertIsNone(m.decide(_obs(*MAIL)))
        self.assertIn("仍有 2 封邮件未领", report.to_detailed_markdown())

    def test_empty_mailbox(self) -> None:
        m, report = _machine(claim_mail=True)
        self.assertIsNone(m.decide(_obs(*MAIL_DONE)))
        self.assertIn("没有未领取的奖励邮件", report.to_detailed_markdown())


class HonestSkipTest(unittest.TestCase):
    def test_no_friends(self) -> None:
        m, report = _machine(claim_friend_gifts=True)
        self.assertIsNone(m.decide(_obs(*FRIENDS_EMPTY)))
        self.assertIn("0 位好友", report.to_detailed_markdown())

    def test_welfare_is_skipped_without_clicking(self) -> None:
        m, report = _machine(claim_welfare_checkins=True)
        self.assertIsNone(m.decide(_obs(*LIVE_LOBBY)))
        self.assertIn("还不能自动识别", report.to_detailed_markdown())

    def test_step_never_ends_silently(self) -> None:
        m, report = _machine(claim_ceremony_pass=True)
        tabs_without_journey = tuple(b for b in MISSION_TABS if b.text != "征途指引")
        self.assertIsNone(m.decide(_obs(*tabs_without_journey)))
        self.assertIn("没找到「征途指引」页签", report.to_detailed_markdown())
        self.assertNotIn("所有勾选任务均已正常执行完毕", report.to_detailed_markdown())


class ReportStatusTest(unittest.TestCase):
    def test_done_plus_skipped_is_partial(self) -> None:
        rep = ExecutionReport()
        rep.record_task("awards", status="completed", action="已一键领取信箱奖励邮件（2 封）")
        rep.record_task("awards", status="skipped", skip_reason="好友列表为空")
        self.assertEqual(rep.task_summaries[0].status, "partial")
        rep.record_task("awards", status="completed", action="x")
        self.assertEqual(rep.task_summaries[0].status, "partial")


class GuildTest(unittest.TestCase):
    def test_full_guild_round(self) -> None:
        m, report = _machine(claim_guild_signin=True, claim_guild_gold_donate=True, claim_guild_mining=True)
        self.assertEqual(m.decide(_obs(*GUILD_MAIN)).target_label, "公会签到")
        plan = m.decide(_obs(*GUILD_BINGO_DONE))
        self.assertEqual(plan.target_label, "返回")
        self.assertIn("今日已签到", report.to_detailed_markdown())
        self.assertEqual(m.decide(_obs(*GUILD_MAIN)).target_label, "公会大厅")
        plan = m.decide(_obs(*GUILD_HALL))
        self.assertEqual(plan.target_label, "捐献")  # the button, not the `初级捐献` section title
        self.assertAlmostEqual(_norm(plan)[1], 0.609, delta=0.01)
        self.assertTrue(m.guard.verify_click(_obs(*GUILD_HALL), plan).allowed)
        self.assertEqual(m.decide(_obs(*GUILD_HALL)).target_label, "返回")
        self.assertEqual(m.decide(_obs(*GUILD_MAIN)).target_label, "公会挖矿")
        plan = m.decide(_obs(*GUILD_MINE))
        self.assertEqual(plan.target_label, "一键挖矿")
        self.assertTrue(m.guard.verify_click(_obs(*GUILD_MINE), plan).allowed)
        self.assertIsNone(m.decide(_obs(*GUILD_MINE)))
        self.assertTrue(m.is_finished)

    def test_mining_already_dispatched(self) -> None:
        m, report = _machine(claim_guild_mining=True)
        mine = tuple(b for b in GUILD_MINE if "可执行" not in b.text) + (_box("可执行个人数量：0/8", 0.170, 0.820),)
        self.assertIsNone(m.decide(_obs(*mine)))
        self.assertIn("已全部派出", report.to_detailed_markdown())


class NavigationAndGuardTest(unittest.TestCase):
    guard = DiamondSafetyGuard(RULES.safety)

    def _plan(self, label: str, nx: float, ny: float, box=None) -> ActionPlan:
        return ActionPlan(
            kind=ActionKind.CLICK,
            state=ScreenState.DAILY_REWARDS,
            reason="t",
            target_px=(int(1136 * nx), int(640 * ny)),
            target_label=label,
            matched_box=box,
        )

    def test_welfare_label_click_passes_between_spend_icons(self) -> None:
        obs = _obs(*LIVE_LOBBY)
        fuli = next(b for b in obs.ocr_boxes if b.text == "福利")
        self.assertTrue(self.guard.verify_click(obs, self._plan("福利", 0.910, 0.183, fuli)).allowed)

    def test_points_near_spend_icons_stay_blocked(self) -> None:
        obs = _obs(*LIVE_LOBBY)
        fuli = next(b for b in obs.ocr_boxes if b.text == "福利")
        self.assertFalse(self.guard.verify_click(obs, self._plan("福利", 0.880, 0.183, fuli)).allowed)
        self.assertFalse(self.guard.verify_click(obs, self._plan("福利", 0.910, 0.183)).allowed)
        gift = next(b for b in obs.ocr_boxes if b.text == "特惠礼包")
        self.assertFalse(self.guard.verify_click(obs, self._plan("特惠礼包", 0.849, 0.184, gift)).allowed)

    def test_popup_is_closed_with_its_cross(self) -> None:
        plan = navigate_back_to_lobby(_obs(*MAIL_DONE), self.guard, purpose_zh="t", step_count=1)
        self.assertEqual(plan.target_label, "关闭")
        self.assertAlmostEqual(_norm(plan)[0], 0.930, delta=0.01)
        self.assertTrue(self.guard.verify_click(_obs(*MAIL_DONE), plan).allowed)

    def test_home_icon_uses_measured_position(self) -> None:
        plan = navigate_back_to_lobby(_obs(*GUILD_BINGO_DONE), self.guard, purpose_zh="t", step_count=2)
        self.assertEqual(plan.target_label, "返回主页")
        self.assertAlmostEqual(_norm(plan)[0], 0.977, delta=0.005)
        self.assertAlmostEqual(_norm(plan)[1], 0.045, delta=0.005)


if __name__ == "__main__":
    unittest.main()
