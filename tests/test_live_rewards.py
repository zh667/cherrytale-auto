"""Regression tests from the 2026-12-11 live run (OCR positions copied from real captures)."""

from __future__ import annotations

import unittest
from dataclasses import replace

from cherrytale_auto.domain import ActionKind, ActionPlan, DiamondSafetyGuard, ScreenState, load_crusade_rules
from cherrytale_auto.domain.daily_models import (
    AwardsClaimConfig,
    BanquetIdleConfig,
    DailyRoutineConfig,
    ExecutionReport,
)
from cherrytale_auto.domain.models import FrameObservation, OcrBox, Rect, RunConfig, StarConditionItem, StopReason
from cherrytale_auto.domain.navigation import find_box, navigate_back_to_lobby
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
    _box("捐献次数：5/5", 0.929, 0.858),
)
GUILD_HALL_DONATED = tuple(b for b in GUILD_HALL if "捐献次数" not in b.text) + (_box("捐献次数：3/5", 0.929, 0.858),)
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
        self.assertEqual(plan.target_label, "公会")  # 征途指引 / 主线 unfold sub-pages: visited last

    def test_button_that_stays_after_click_is_not_clicked_again(self) -> None:
        m = self._on_weekly()
        row = (_box("冒险展开！", 0.27, 0.30), _box("领取", 0.879, 0.354))  # progress not read by OCR
        self.assertEqual(m.decide(_obs(*MISSION_TABS, *row)).target_label, "领取")
        self.assertEqual(m.decide(_obs(*MISSION_TABS, *row)).kind, ActionKind.WAIT)  # slow repaint: one more look
        plan = m.decide(_obs(*MISSION_TABS, *row))
        self.assertEqual(plan.target_label, "公会")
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
        for _ in range(2):
            self.assertEqual(m.decide(_obs(*MAIL)).target_label, "一键领取")
        for _ in range(10):  # then one by one, topmost first
            self.assertEqual(m.decide(_obs(*MAIL)).target_label, "领取")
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


    def test_step_never_ends_silently(self) -> None:
        m, report = _machine(claim_ceremony_pass=True)
        tabs_without_journey = tuple(b for b in MISSION_TABS if b.text != "征途指引")
        plans = [m.decide(_obs(*tabs_without_journey)) for _ in range(3)]
        self.assertEqual([p.target_label for p in plans[:2]], ["每日", "每日"])  # fold sub-pages, look again
        self.assertIsNone(plans[2])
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


class GuildDonateOncePerDayTest(unittest.TestCase):
    def test_already_donated_today_is_skipped(self) -> None:
        m, report = _machine(claim_guild_gold_donate=True)
        m.decide(_obs(*GUILD_MAIN))
        plan = m.decide(_obs(*GUILD_HALL_DONATED))
        self.assertNotEqual(plan.target_label if plan else "", "捐献")
        self.assertIn("今天已经捐过（剩余 3/5 次）", report.to_detailed_markdown())

    def test_unreadable_counter_does_not_donate(self) -> None:
        m, report = _machine(claim_guild_gold_donate=True)
        m.decide(_obs(*GUILD_MAIN))
        hall = tuple(b for b in GUILD_HALL if "捐献次数" not in b.text)
        for _ in range(3):
            plan = m.decide(_obs(*hall))
            self.assertNotEqual(plan.target_label if plan else "", "捐献")
        self.assertIn("没读到「捐献次数」", report.to_detailed_markdown())

    def test_hall_still_loading_is_looked_at_again(self) -> None:
        """Live 2026-12-14: the first 公会大厅 frame had no donation panel yet."""
        m, report = _machine(claim_guild_gold_donate=True)
        m.decide(_obs(*GUILD_MAIN))
        loading = (_box("公会大厅", 0.083, 0.033), _box("Lv.9", 0.30, 0.20), _box("7400/180000", 0.40, 0.25))
        self.assertEqual(m.decide(_obs(*loading)).kind, ActionKind.WAIT)
        self.assertEqual(m.decide(_obs(*GUILD_HALL)).target_label, "捐献")
        self.assertNotIn("没读到", report.to_detailed_markdown())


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
        summon = next(b for b in obs.ocr_boxes if b.text == "召唤")
        self.assertFalse(self.guard.verify_click(obs, self._plan("召唤", summon.norm_x, summon.norm_y, summon)).allowed)
        # 特惠礼包 is an allowed entry now (its 免费礼包 tab), but only on its own label.
        self.assertFalse(self.guard.verify_click(obs, self._plan("特惠礼包", 0.880, 0.184)).allowed)

    def test_popup_is_closed_with_its_cross(self) -> None:
        plan = navigate_back_to_lobby(_obs(*MAIL_DONE), self.guard, purpose_zh="t", step_count=1)
        self.assertEqual(plan.target_label, "关闭")
        self.assertAlmostEqual(_norm(plan)[0], 0.930, delta=0.01)
        self.assertTrue(self.guard.verify_click(_obs(*MAIL_DONE), plan).allowed)

    def test_mail_popup_cross_unread_is_clicked_at_its_spot(self) -> None:
        # Live 2026-12-14, Chrome at 67 %: no × read; back / home under the popup did nothing.
        small = _obs(*(b for b in MAIL_DONE if b.text != "×"))
        plan = navigate_back_to_lobby(small, self.guard, purpose_zh="t", step_count=1)
        self.assertEqual(plan.target_label, "关闭")
        self.assertAlmostEqual(_norm(plan)[0], 0.930, delta=0.005)
        self.assertAlmostEqual(_norm(plan)[1], 0.092, delta=0.005)
        self.assertTrue(self.guard.verify_click(small, plan).allowed)
        # Not on a page that only mentions 信箱 elsewhere (no mail rows).
        other = _obs(_box("信箱", 0.501, 0.111), _box("公告", 0.3, 0.5))
        self.assertNotEqual(navigate_back_to_lobby(other, self.guard, purpose_zh="t", step_count=1).target_label, "关闭")

    def test_home_icon_uses_measured_position(self) -> None:
        plan = navigate_back_to_lobby(_obs(*GUILD_BINGO_DONE), self.guard, purpose_zh="t", step_count=2)
        self.assertEqual(plan.target_label, "返回主页")
        self.assertAlmostEqual(_norm(plan)[0], 0.977, delta=0.005)
        self.assertAlmostEqual(_norm(plan)[1], 0.045, delta=0.005)


BANQUET_EAT = (
    _box("宴席", 0.06, 0.03),
    _box("新手返利", 0.08, 0.15),
    _box("宴席", 0.06, 0.61),
    _box("可获得体力120", 0.77, 0.60),
    _box("免费开动", 0.77, 0.68),
)
BANQUET_EATEN = (
    _box("宴席", 0.06, 0.03),
    _box("新手返利", 0.08, 0.15),
    _box("06:10:00~13:59", 0.37, 0.23),
    _box("宴席", 0.06, 0.61),
)
ADVENTURE = (
    _box("冒险", 0.062, 0.034),
    _box("挑战关卡", 0.565, 0.305),
    _box("讨伐", 0.220, 0.555),
    _box("辉煌航迹", 0.805, 0.678),
    _box("素材关卡", 0.456, 0.883),
)
GRANDLINE = (
    _box("辉煌航迹", 0.085, 0.033),
    _box("排行榜", 0.061, 0.219),
    _box("初始试炼", 0.543, 0.633),
    _box("未完成关卡重置", 0.912, 0.878),
)
ARENA_HUB = (
    _box("竞技", 0.061, 0.033),
    _box("失控炼成阵", 0.480, 0.219),
    _box("竞技场", 0.512, 0.394),
    _box("天命对决", 0.481, 0.569),
    _box("荣耀之巅", 0.512, 0.742),
    _box("30级开放", 0.757, 0.836),
)


def _idle(**flags: bool) -> tuple[RewardsStateMachine, ExecutionReport]:
    off = {"eat_banquet": False, "claim_training_dummy": False, "claim_grandline_supply": False, "claim_top_pvp_orb": False}
    cfg = RunConfig(daily=DailyRoutineConfig(banquet_idle=BanquetIdleConfig(**{**off, **flags})))
    report = ExecutionReport()
    return RewardsStateMachine(cfg, DiamondSafetyGuard(RULES.safety), "banquet_idle", report), report


class BanquetIdleLiveTest(unittest.TestCase):
    def test_banquet_finishes_right_after_eating(self) -> None:
        m, report = _idle(eat_banquet=True)
        self.assertEqual(m.decide(_obs(*BANQUET_EAT)).target_label, "免费开动")
        self.assertIsNone(m.decide(_obs(*BANQUET_EATEN)))
        self.assertTrue(m.is_finished)

    def test_banquet_already_eaten_is_reported(self) -> None:
        m, report = _idle(eat_banquet=True)
        plans = [m.decide(_obs(*BANQUET_EATEN)) for _ in range(4)]
        self.assertEqual([p.kind for p in plans[:3]], [ActionKind.WAIT] * 3)  # page may still be loading
        self.assertIsNone(plans[3])
        self.assertIn("本时段已吃过", report.to_detailed_markdown())

    def test_adventure_page_label_is_not_mistaken_for_grandline(self) -> None:
        m, _ = _idle(claim_grandline_supply=True)
        m.decide(_obs(*LIVE_LOBBY))  # 冒险
        self.assertEqual(m.decide(_obs(*ADVENTURE)).target_label, "辉煌航迹")

    def test_locked_supply_ship_is_reported(self) -> None:
        m, report = _idle(claim_grandline_supply=True)
        plan = m.decide(_obs(*GRANDLINE))
        self.assertEqual(plan.target_label, "搜集物资船")
        hint = GRANDLINE + (_box("通关初始试炼第42关之后解锁", 0.501, 0.408, w=300),)
        self.assertIsNone(m.decide(_obs(*hint)))
        self.assertIn("第42关之后解锁", report.to_detailed_markdown())

    def test_top_pvp_level_lock(self) -> None:
        m, report = _idle(claim_top_pvp_orb=True)
        self.assertIsNone(m.decide(_obs(*ARENA_HUB)))
        self.assertIn("30级开放", report.to_detailed_markdown())

    def test_arena_icon_fallback_when_label_missed(self) -> None:
        m, _ = _idle(claim_top_pvp_orb=True)
        lobby = tuple(b for b in LIVE_LOBBY if b.text != "竞技")
        plan = m.decide(_obs(*lobby))
        self.assertEqual(plan.target_label, "竞技")
        self.assertAlmostEqual(_norm(plan)[1], 0.631, delta=0.01)


PVP_LIST = (
    _box("竞技场", 0.071, 0.031),
    _box("攻队战力", 0.666, 0.106),
    _box("142600", 0.809, 0.108),
    _box("防守战力", 0.665, 0.152),
    _box("142600", 0.810, 0.153),
    _box("吴忘凯撤.", 0.599, 0.312),
    _box("挑战", 0.908, 0.330),
    _box("战力", 0.582, 0.352, w=40),
    _box("4173374积分", 0.697, 0.352, w=100),
    _box("1913", 0.820, 0.352, w=50),
    _box("紫色大粪", 0.599, 0.669),
    _box("挑战", 0.908, 0.691),
    _box("战力", 0.582, 0.713, w=40),
    _box("49461积分", 0.702, 0.713, w=100),
    _box("1020", 0.820, 0.713, w=50),
)
PVP_LOST = (
    _box("Battle Failed", 0.502, 0.108, w=300),
    _box("召唤", 0.370, 0.702),
    _box("英雄", 0.643, 0.702),
    _box("你的战斗力不足，这场战斗你没有获得胜利，去提升你的战斗力，然后来战胜对手吧！", 0.511, 0.762, w=700),
    _box("获得积分", 0.434, 0.941),
    _box("+7", 0.589, 0.941, w=30),
)
def _client_box(text: str, l: int, t: int, r: int, b: int) -> OcrBox:
    """A box from live client-pixel coordinates (canvas at 388,272 in the 1920x1032 Chrome client)."""
    l, t, r, b = l - 388, t - 272, r - 388, b - 272
    return OcrBox(
        text=text,
        confidence=0.99,
        bbox=Rect(l, t, r, b),
        norm_x=(l + r) / 2 / 1136,
        norm_y=(t + b) / 2 / 640,
        norm_rect=(l / 1136, t / 640, r / 1136, b / 640),
    )


# Live 竞技场 list, run 9 tick 20: one power split in two, one with its leading digits lost.
PVP_LIST_SPLIT = (
    _box("竞技场", 0.071, 0.031),
    _box("攻队战力", 0.666, 0.106),
    _box("142600", 0.809, 0.108),
    _box("战力", 0.582, 0.352, w=40),
    _client_box("4173374积分", 1127, 487, 1234, 508),
    _box("挑战", 0.908, 0.450),
    _box("战力", 0.582, 0.472, w=40),
    _client_box("2044935积分", 1127, 564, 1233, 585),
    _box("战力", 0.582, 0.594, w=40),
    _client_box("1046733", 1128, 642, 1192, 661),
    _client_box("3积分", 1182, 641, 1234, 662),
    _box("挑战", 0.908, 0.691),
    _box("战力", 0.582, 0.713, w=40),
    _client_box("3023积分", 1146, 716, 1235, 741),
)
# Live 天命对决 2026-12-11: rules panel on entry, then the home page, then the opponent list.
WUDOU_RULES = (
    _box("×", 0.910, 0.160, w=20),
    _box("天命对决", 0.500, 0.180),
    _box("1.天命对决是分区跨服对", 0.800, 0.230, w=200),
    _box("战力9288", 0.250, 0.360),
    _box("出战", 0.590, 0.790),
)
WUDOU_HOME = (
    _box("天命对决", 0.085, 0.034),
    _box("当前防守阵容", 0.392, 0.823),
    _box("今日可挑战次数：4", 0.837, 0.869, w=160),
    _box("防守战力", 0.333, 0.895),
    _box("出战", 0.837, 0.930),
    _box("151817", 0.335, 0.945),
)
WUDOU_LIST = (
    _box("天命对决", 0.085, 0.034),
    _box("防守战力", 0.170, 0.117),
    _box("151817", 0.279, 0.116),
    _box("挑战对手", 0.479, 0.116),
    _box("挑战", 0.870, 0.220),
    _box("防守战力430564", 0.583, 0.250, w=140),
    _box("挑战", 0.870, 0.355),
    _box("防守战力431870", 0.584, 0.386, w=140),
    _box("挑战", 0.870, 0.489),
    _box("防守战力 820212", 0.584, 0.520, w=140),
    _box("挑战", 0.870, 0.623),
    _box("防守战力", 0.551, 0.655),
    _box("185498", 0.616, 0.655, w=60),
    _box("挑战", 0.870, 0.756),
    _box("防守战力 684033", 0.584, 0.791, w=140),
    _box("今日可挑战次数", 0.393, 0.948),
    _box("4/5", 0.519, 0.953, w=30),
    _box("排名刷新", 0.867, 0.939),
)
# Live 天命对决 2026-12-15: the home page lists last week's ranking, a 战力 on every row, and no
# 挑战 button per row (the tool took it for the opponent list and clicked the attempts caption).
WUDOU_HOME_RANKED = (
    _box("天命对决", 0.085, 0.034),
    _box("58052+", 0.418, 0.031),
    _box("天命对决", 0.249, 0.105),
    _box("战区16", 0.364, 0.105),
    _box("前周排名", 0.662, 0.105),
    _box("其他分区", 0.790, 0.103),
    _box("玩家A", 0.291, 0.163),
    _box("战力", 0.386, 0.164),
    _box("4917358", 0.475, 0.164),
    _box("玩家B", 0.291, 0.322),
    _box("战力", 0.386, 0.322),
    _box("4646777", 0.475, 0.322),
    _box("玩家C", 0.298, 0.478),
    _box("战力", 0.386, 0.480),
    _box("4434303", 0.475, 0.478),
    _box("玩家D", 0.291, 0.636),
    _box("战力", 0.385, 0.637),
    _box("5410701", 0.474, 0.636),
    _box("玩家E", 0.295, 0.794),
    _box("战力", 0.386, 0.792),
    _box("4532922", 0.474, 0.791),
    _box("当前防守阵容", 0.392, 0.823),
    _box("今日可挑战次数：5", 0.836, 0.869, w=130),
    _box("防守战力", 0.333, 0.895),
    _box("出战", 0.837, 0.930),
    _box("排行奖励", 0.236, 0.961),
    _box("217116", 0.335, 0.947),
)
LOADING = (_box("人3", 0.57, 0.55), _box("41%", 0.68, 0.84, w=40), _box("【宴席】记得注意时段回来", 0.25, 0.90, w=300))
BATTLE_HUD = (_box("153", 0.504, 0.045, w=40), _box("zh667", 0.205, 0.084), _box("Auto", 0.07, 0.88, w=50))
PAUSED = (_box("-游戏暂停-", 0.501, 0.339, w=150), _box("继续", 0.448, 0.536), _box("离开", 0.550, 0.537))


def _arena(**flags: object):
    from cherrytale_auto.domain.arena_machine import ArenaStateMachine
    from cherrytale_auto.domain.daily_models import ArenaDailyConfig

    off = {"enable_yimo": False, "enable_pvp": False, "enable_wudou": False, "enable_glory": False}
    cfg = RunConfig(daily=DailyRoutineConfig(arena=ArenaDailyConfig(**{**off, **flags})))
    report = ExecutionReport()
    return ArenaStateMachine(cfg, DiamondSafetyGuard(RULES.safety), report), report


class ArenaLiveTest(unittest.TestCase):
    def test_picks_weakest_opponent_from_glued_power_text(self) -> None:
        from cherrytale_auto.domain.navigation import parse_player_and_opponent_powers

        me, opps = parse_player_and_opponent_powers(_obs(*PVP_LIST))
        self.assertEqual(me, 142600)
        self.assertEqual(sorted(p for p, _ in opps), [49461, 4173374])
        m, _ = _arena(enable_pvp=True)
        plan = m.decide(_obs(*PVP_LIST))
        self.assertEqual(plan.target_label, "挑战")
        self.assertAlmostEqual(_norm(plan)[1], 0.691, delta=0.01)

    def test_split_power_is_glued_and_truncated_power_dropped(self) -> None:
        from cherrytale_auto.domain.navigation import parse_player_and_opponent_powers

        _, opps = parse_player_and_opponent_powers(_obs(*PVP_LIST_SPLIT))
        self.assertEqual(sorted(p for p, _ in opps), [2044935, 4173374, 10467333])

    def test_pvp_and_wudou_press_one_touch_team_before_start(self) -> None:
        """Live 2026-12-17: 竞技场 fought with the team the game kept (232,191) while the strongest
        heroes made 260,300 in 天命对决; only 失控炼成阵 pressed 一键组队."""
        from test_review_fixes import TEAM_PREP

        for flag in ("enable_pvp", "enable_wudou", "enable_yimo"):
            m, _ = _arena(**{flag: True})
            self.assertEqual(m.decide(_obs(*TEAM_PREP)).target_label, "一键组队", flag)
            self.assertEqual(m.decide(_obs(*TEAM_PREP)).target_label, "战斗开始", flag)

    def test_player_custom_team_keeps_the_saved_team(self) -> None:
        from test_review_fixes import TEAM_PREP

        m, _ = _arena(enable_pvp=True, pvp_team_mode="player_custom")
        self.assertEqual(m.decide(_obs(*TEAM_PREP)).target_label, "战斗开始")

    def test_wudou_closes_rules_then_enters_list_by_chuzhan(self) -> None:
        m, _ = _arena(enable_wudou=True)
        self.assertEqual(m.decide(_obs(*WUDOU_RULES)).target_label, "关闭")
        plan = m.decide(_obs(*WUDOU_HOME))
        self.assertEqual(plan.target_label, "出战")
        self.assertAlmostEqual(_norm(plan)[1], 0.930, delta=0.01)

    def test_wudou_home_with_ranking_opens_the_list(self) -> None:
        m, report = _arena(enable_wudou=True)
        plan = m.decide(_obs(*WUDOU_HOME_RANKED))
        self.assertEqual(plan.target_label, "出战")
        self.assertAlmostEqual(_norm(plan)[1], 0.930, delta=0.01)
        self.assertIsNone(m._cached_self_power)  # a ranking row's 战力 is not ours
        # Then the real list, judged by our own power (every opponent there is stronger: refresh).
        plan = m.decide(_obs(*WUDOU_LIST))
        self.assertEqual(plan.target_label, "排名刷新")
        self.assertIn("151,817", plan.reason)
        self.assertEqual(report.to_detailed_markdown().count("4,917,358"), 0)

    def test_attempts_caption_is_never_a_row_button(self) -> None:
        from cherrytale_auto.domain.arena_machine import ArenaStateMachine

        self.assertEqual(ArenaStateMachine._row_challenge_buttons(_obs(*WUDOU_HOME_RANKED)), [])
        self.assertEqual(len(ArenaStateMachine._row_challenge_buttons(_obs(*WUDOU_LIST))), 5)

    def test_wudou_list_reads_own_and_opponent_powers(self) -> None:
        from cherrytale_auto.domain.navigation import parse_player_and_opponent_powers

        me, opps = parse_player_and_opponent_powers(_obs(*WUDOU_LIST))
        self.assertEqual(me, 151817)
        self.assertEqual(sorted(p for p, _ in opps), [185498, 430564, 431870, 684033, 820212])

    def test_settlement_left_from_earlier_is_not_counted(self) -> None:
        m, report = _arena(enable_pvp=True)
        plan = m.decide(_obs(*PVP_LOST))
        self.assertAlmostEqual(_norm(plan)[0], 0.968, delta=0.01)  # still leaves it
        self.assertNotIn("负", report.to_detailed_markdown())

    def test_arena_list_is_not_taken_for_wudou(self) -> None:
        m, _ = _arena(enable_wudou=True)
        plan = m.decide(_obs(*PVP_LIST))
        self.assertNotEqual(plan.target_label, "挑战")

    def test_loading_screen_after_fight_start_waits(self) -> None:
        m, report = _arena(enable_pvp=True)
        m.decide(_obs(*PVP_LIST))  # challenge
        for _ in range(8):
            self.assertEqual(m.decide(_obs(*LOADING)).kind, ActionKind.WAIT)
        for _ in range(3):
            self.assertEqual(m.decide(_obs()).kind, ActionKind.WAIT)  # black transition frames
        self.assertEqual(m.decide(_obs(*PVP_LOST)).target_label, "离开结算")
        self.assertIn("0胜 1负", report.to_detailed_markdown())

    def test_battle_failed_counts_as_loss_and_leaves_by_exit_icon(self) -> None:
        m, report = _arena(enable_pvp=True)
        m.decide(_obs(*PVP_LIST))  # this sub-mode starts the fight
        plan = m.decide(_obs(*PVP_LOST))
        self.assertAlmostEqual(_norm(plan)[0], 0.968, delta=0.01)
        self.assertTrue(m.guard.verify_click(_obs(*PVP_LOST), plan).allowed)
        md = report.to_detailed_markdown()
        self.assertIn("0胜 1负", md)

    def test_unreadable_battle_frames_do_not_abandon_the_mode(self) -> None:
        m, _ = _arena(enable_pvp=True)
        m.decide(_obs(*ARENA_HUB))  # click 竞技场
        blurry = (_box("口", 0.5, 0.5),)
        for _ in range(4):
            m.decide(_obs(*blurry))
        self.assertEqual(m.decide(_obs(*BATTLE_HUD)).kind, ActionKind.WAIT)
        for _ in range(4):
            self.assertEqual(m.decide(_obs(*blurry)).kind, ActionKind.WAIT)
        self.assertNotIn("没认出页面", m.report.to_detailed_markdown())

    def test_loss_page_before_its_title_fades_in_counts_as_loss(self) -> None:
        m, report = _arena(enable_pvp=True)
        m.decide(_obs(*PVP_LIST))
        early = (_box("召唤", 0.370, 0.702), _box("获得积分", 0.434, 0.941), _box("英雄", 0.643, 0.702))
        plan = m.decide(_obs(*early))
        self.assertAlmostEqual(_norm(plan)[0], 0.968, delta=0.01)
        md = report.to_detailed_markdown()
        self.assertIn("0胜 1负", md)
        self.assertNotIn("胜负没认出来", md)

    def test_garbled_battle_win_title_counts_as_win(self) -> None:
        m, report = _arena(enable_pvp=True)
        m.decide(_obs(*PVP_LIST))
        won = (_box("BattueWin", 0.50, 0.11, w=200), _box("获得积分", 0.434, 0.941), _box("+20", 0.589, 0.941, w=30))
        plan = m.decide(_obs(*won))
        self.assertAlmostEqual(_norm(plan)[0], 0.968, delta=0.01)
        self.assertIn("1胜 0负", report.to_detailed_markdown())

    def test_battle_hud_waits_and_pause_resumes(self) -> None:
        m, _ = _arena(enable_pvp=True)
        self.assertEqual(m.decide(_obs(*BATTLE_HUD)).kind, ActionKind.WAIT)
        self.assertEqual(m.decide(_obs(*PAUSED)).target_label, "继续")

    def test_unrecognised_mode_page_does_not_end_whole_arena_task(self) -> None:
        m, report = _arena(enable_pvp=True, enable_wudou=True)
        m.decide(_obs(*LIVE_LOBBY))  # 竞技
        m.decide(_obs(*ARENA_HUB))  # 竞技场
        loading = (_box("口", 0.5, 0.5),)
        for _ in range(5):
            self.assertEqual(m.decide(_obs(*loading)).kind, ActionKind.WAIT)
        self.assertIsNotNone(m.decide(_obs(*loading)))  # moves on to 天命对决, still acting
        self.assertIn("没认出页面", report.to_detailed_markdown())
        self.assertFalse(m.is_finished)


if __name__ == "__main__":
    unittest.main()


# Live 2026-12-11: 冒险 page and 素材关卡 page once today's material attempts are spent.
ADVENTURE_MATERIAL_SPENT = (
    _box("冒险", 0.062, 0.034),
    _box("挑战关卡", 0.564, 0.305),
    _box("讨伐", 0.220, 0.555),
    _box("总进度", 0.143, 0.600),
    _box("辉煌航迹", 0.805, 0.678),
    _box("素材关卡", 0.453, 0.883),
    _box("挑战次数已经用尽", 0.453, 0.952, w=160),
)
MATERIAL_PAGE_TODAY = (
    _box("素材关卡", 0.084, 0.034),
    _box("角色素材", 0.054, 0.163),
    _box("镇守挑战", 0.340, 0.314),
    _box("镇守挑战1", 0.563, 0.369),
    _box("镇守挑战2", 0.563, 0.463),
    _box("EXP", 0.042, 0.767),
)


class MaterialLiveTest(unittest.TestCase):
    def _machine(self, *areas: str):
        from cherrytale_auto.domain.daily_models import MaterialFarmConfig
        from cherrytale_auto.domain import DailySuiteStateMachine

        cfg = RunConfig(
            daily=DailyRoutineConfig(
                enabled_tasks=["material"],
                material=MaterialFarmConfig(selected_areas=list(areas), count_per_area=5),
            )
        )
        return DailySuiteStateMachine(RULES, cfg)

    def test_spent_attempts_skip_all_material_areas(self) -> None:
        m = self._machine("经验书挑战", "礼物挑战")
        m.decide(_obs(*ADVENTURE_MATERIAL_SPENT))
        md = m.stats.report.to_detailed_markdown()
        self.assertIn("「经验书挑战」今日素材关卡挑战次数已经用尽", md)
        self.assertIn("「礼物挑战」今日素材关卡挑战次数已经用尽", md)

    def _to_material_page(self, *areas: str):
        m = self._machine(*areas)
        m.decide(_obs(*LIVE_LOBBY))  # 冒险
        m.decide(_obs(*ADVENTURE_MATERIAL_SPENT[:-1]))  # 素材关卡 (attempts left on this path)
        return m

    def test_area_is_reached_through_its_icon(self) -> None:
        # Live 2026-12-12: only the selected area's name shows; 经验书挑战 sits behind the EXP icon.
        m = self._to_material_page("经验书挑战")
        plan = m.decide(_obs(*MATERIAL_PAGE_TODAY))
        self.assertEqual(plan.target_label, "经验书挑战分类图标")
        self.assertAlmostEqual(plan.target_px[1] / 640, 0.767, delta=0.01)
        self.assertTrue(m.guard.verify_click(_obs(*MATERIAL_PAGE_TODAY), plan).allowed)
        exp_page = (
            _box("素材关卡", 0.084, 0.034), _box("角色素材", 0.054, 0.163), _box("经验书挑战", 0.341, 0.314),
            _box("经验书挑战1", 0.570, 0.369), _box("经验书挑战4", 0.570, 0.647), _box("EXP", 0.042, 0.767),
        )
        plan = m.decide(_obs(*exp_page))
        self.assertIn("经验书挑战", plan.target_label)
        self.assertNotEqual(plan.target_label, "经验书挑战分类图标")
        # The row's sword button (right side), not its name.
        self.assertAlmostEqual(plan.target_px[0] / 1136, 0.826, delta=0.01)
        self.assertTrue(m.guard.verify_click(_obs(*exp_page), plan).allowed)
        self.assertNotIn("不在今天", m.stats.report.to_detailed_markdown())

    def test_stage_detail_page_is_not_a_victory(self) -> None:
        m = self._to_material_page("经验书挑战")
        detail = (
            _box("关卡", 0.056, 0.034), _box("经验书挑战经验书挑战4", 0.719, 0.188), _box("星等条件", 0.503, 0.227),
            _box("关卡通关", 0.518, 0.278), _box("全员存活", 0.517, 0.331), _box("在60秒内通关", 0.535, 0.386),
            _box("①可以获得经验书。", 0.521, 0.447), _box("关卡掉落", 0.503, 0.553), _box("扫荡五次", 0.539, 0.808),
            _box("扫荡", 0.704, 0.809), _box("战斗准备", 0.879, 0.806),
        )
        two_star = tuple(
            StarConditionItem(text=f"c{i}", achieved=i < 2, bbox=Rect(0, 0, 4, 4)) for i in range(3)
        )
        plan = m.decide(_obs(*detail, stars=two_star))
        self.assertNotEqual(plan.target_label, "返回选关")
        self.assertNotIn("通关 1 次", m.stats.report.to_detailed_markdown())
        self.assertNotEqual(m.stats.stop_reason, StopReason.THREE_STAR_INCOMPLETE)
        # 2★ cannot be swept: back to the list for one difficulty lower, not a fight.
        self.assertEqual(plan.target_label, "返回")
        self.assertTrue(m.guard.verify_click(_obs(*detail, stars=two_star), plan).allowed)

    def test_area_still_missing_after_icon_clicks_is_skipped(self) -> None:
        m = self._to_material_page("经验书挑战")
        for _ in range(10):
            m.decide(_obs(*MATERIAL_PAGE_TODAY))
        self.assertIn("不在今天「角色素材」开放的列表里", m.stats.report.to_detailed_markdown())


# Live 2026-12-13: 冒险 page with attempts left, 素材关卡 on 角色素材 / its ≡ menu open / 元素试炼.
ADVENTURE_MATERIAL_LEFT = ADVENTURE_MATERIAL_SPENT[:-1] + (_box("关卡可进行：6/10次", 0.454, 0.953, w=160),)
MATERIAL_ROLE_PAGE = (
    _box("素材关卡", 0.084, 0.034), _box("角色素材", 0.055, 0.161), _box("关卡可进行：6/10次", 0.525, 0.209, w=160),
    _box("镇守挑战", 0.340, 0.314), _box("镇守挑战1", 0.563, 0.369), _box("EXP", 0.042, 0.767),
)
MATERIAL_MENU_OPEN = MATERIAL_ROLE_PAGE + (_box("角色素材", 0.150, 0.248), _box("元素试炼", 0.150, 0.305))


def _tower_page(tower: str) -> tuple:
    return (
        _box("素材关卡", 0.084, 0.034), _box("元素试炼", 0.055, 0.164), _box("关卡可进行：6/10次", 0.525, 0.209, w=160),
        _box(tower, 0.340, 0.314), _box("关卡1", 0.549, 0.369), _box(f"【{tower}】", 0.344, 0.422),
        _box("突破试炼", 0.343, 0.453), _box("关卡2", 0.549, 0.463), _box("关卡3", 0.549, 0.555),
        _box("关卡4", 0.549, 0.647), _box("尽快施放技能吧！", 0.586, 0.739), _box("兑换", 0.431, 0.787),
    )


def _tower_page_scrolled(tower: str) -> tuple:
    """Live 2026-12-13, list dragged to its bottom: 关卡1 cut off, stages 5-6 named by hints."""
    return (
        _box("素材关卡", 0.084, 0.034), _box("元素试炼", 0.055, 0.164), _box("关卡可进行：6/10次", 0.525, 0.209, w=160),
        _box(tower, 0.340, 0.314), _box("关卡2", 0.549, 0.408), _box(f"【{tower}】", 0.344, 0.422),
        _box("突破试炼", 0.343, 0.453), _box("关卡3", 0.549, 0.500), _box("关卡4", 0.549, 0.592),
        _box("尽快施放技能吧！", 0.586, 0.686), _box("积极打出追击吧！", 0.585, 0.777), _box("兑换", 0.431, 0.787),
    )


def _tower_detail(tower: str, stage: int) -> tuple:
    return (
        _box("关卡", 0.056, 0.034), _box(f"{tower}关卡{stage}", 0.719, 0.188), _box("星等条件", 0.502, 0.228),
        _box("队伍中有光系英雄", 0.548, 0.278), _box("全员存活", 0.518, 0.331), _box("在60秒内通关", 0.535, 0.386),
        _box("关卡掉落", 0.503, 0.553), _box("通关奖励", 0.783, 0.553), _box("扫荡五次", 0.539, 0.808),
        _box("扫荡", 0.704, 0.809), _box("战斗准备", 0.879, 0.806),
    )


RELIC_DETAIL = (
    _box("关卡", 0.056, 0.034), _box("火之遗迹(物理)关卡2", 0.719, 0.188), _box("星等条件", 0.502, 0.228),
    _box("关卡掉落", 0.503, 0.553), _box("扫荡五次", 0.539, 0.808), _box("扫荡", 0.704, 0.809), _box("战斗准备", 0.879, 0.806),
)


def _stars(n: int) -> tuple:
    return tuple(StarConditionItem(text=f"c{i}", achieved=i < n, bbox=Rect(0, 0, 4, 4)) for i in range(3))


class ElementTowerTest(unittest.TestCase):
    def _machine(self, towers=("光之元素试炼塔",), areas=(), **kw):
        from cherrytale_auto.domain import DailySuiteStateMachine
        from cherrytale_auto.domain.daily_models import MaterialFarmConfig

        cfg = RunConfig(daily=DailyRoutineConfig(enabled_tasks=["material"], material=MaterialFarmConfig(
            selected_areas=list(areas), tower_areas=list(towers), **kw)))
        m = DailySuiteStateMachine(RULES, cfg)
        m.decide(_obs(*LIVE_LOBBY))  # 冒险
        self.assertEqual(m.decide(_obs(*ADVENTURE_MATERIAL_LEFT)).target_label, "素材关卡")
        return m

    def _win(self, m, frame, stars=()):
        """A result page stays up for several frames while its stars light up; feed it until acted on."""
        for _ in range(4):
            plan = self._click(m, frame, stars)
            if plan is None or plan.kind != ActionKind.WAIT:
                return plan
        self.fail("the result page was never acted on")

    def _click(self, m, frame, stars=()):
        obs = _obs(*frame, stars=stars)
        plan = m.decide(obs)
        if plan is not None and plan.target_px is not None:
            self.assertTrue(m.guard.verify_click(obs, plan).allowed, plan)
        return plan

    def test_starting_on_another_areas_detail_page_goes_back(self) -> None:
        from cherrytale_auto.domain import DailySuiteStateMachine
        from cherrytale_auto.domain.daily_models import MaterialFarmConfig

        for towers, areas, frame in (
            (["光之元素试炼塔"], [], RELIC_DETAIL),
            ([], ["经验书挑战"], _tower_detail("光之元素试炼塔", 1)),
        ):
            cfg = RunConfig(daily=DailyRoutineConfig(enabled_tasks=["material"], material=MaterialFarmConfig(
                selected_areas=areas, tower_areas=towers)))
            m = DailySuiteStateMachine(RULES, cfg)
            plan = self._click(m, frame, stars=_stars(0))
            self.assertNotIn(plan.target_label, ("战斗准备", "扫荡", "扫荡五次"), plan.reason)
            self.assertIn("前往", plan.reason)

    def test_own_detail_page_is_still_used(self) -> None:
        from cherrytale_auto.domain import DailySuiteStateMachine
        from cherrytale_auto.domain.daily_models import MaterialFarmConfig

        cfg = RunConfig(daily=DailyRoutineConfig(enabled_tasks=["material"], material=MaterialFarmConfig(
            selected_areas=[], tower_areas=["光之元素试炼塔"])))
        m = DailySuiteStateMachine(RULES, cfg)
        plan = self._click(m, _tower_detail("光之元素试炼塔", 1), stars=_stars(0))
        self.assertEqual(plan.target_label, "战斗准备", plan.reason)

    def test_menu_then_tower_then_first_stage(self) -> None:
        m = self._machine()
        plan = self._click(m, MATERIAL_ROLE_PAGE)
        self.assertEqual(plan.target_label, "分类菜单")
        self.assertAlmostEqual(plan.target_px[0] / 1136, 0.127, delta=0.01)
        plan = self._click(m, MATERIAL_MENU_OPEN)
        self.assertEqual(plan.target_label, "元素试炼")
        self.assertAlmostEqual(plan.target_px[1] / 640, 0.305, delta=0.01)
        plan = self._click(m, _tower_page("火之元素试炼塔"))  # the game remembers another tower
        self.assertEqual(plan.target_label, "光之元素试炼塔图标")
        self.assertAlmostEqual(plan.target_px[1] / 640, 0.609, delta=0.01)
        plan = self._click(m, _tower_page("光之元素试炼塔"))
        self.assertEqual(plan.target_label, "关卡1")
        self.assertAlmostEqual(plan.target_px[0] / 1136, 0.826, delta=0.01)
        self.assertAlmostEqual(plan.target_px[1] / 640, 0.364, delta=0.01)

    def test_push_skips_cleared_stages_and_fights_the_first_new_one(self) -> None:
        m = self._machine()
        self._click(m, MATERIAL_MENU_OPEN)  # ≡ menu is open: pick 元素试炼 straight away
        self._click(m, _tower_page("光之元素试炼塔"))
        plan = self._click(m, _tower_detail("光之元素试炼塔", 1), stars=_stars(3))
        self.assertEqual(plan.target_label, "返回")
        plan = self._click(m, _tower_page("光之元素试炼塔"))
        self.assertEqual(plan.target_label, "关卡2")
        plan = self._click(m, _tower_detail("光之元素试炼塔", 2), stars=_stars(1))  # cleared, 1★
        self.assertEqual(plan.target_label, "返回")
        plan = self._click(m, _tower_page("光之元素试炼塔"))
        self.assertEqual(plan.target_label, "关卡3")
        plan = self._click(m, _tower_detail("光之元素试炼塔", 3), stars=_stars(0))
        self.assertEqual(plan.target_label, "战斗准备")  # 推图 fights even where it could not sweep

    def test_push_reaches_stage_6_below_the_fold(self) -> None:
        m = self._machine()
        self._click(m, MATERIAL_MENU_OPEN)
        self._click(m, _tower_page("光之元素试炼塔"))
        for stage in range(1, 6):
            self.assertEqual(self._click(m, _tower_detail("光之元素试炼塔", stage), stars=_stars(3)).target_label, "返回")
            plan = self._click(m, _tower_page("光之元素试炼塔"))
            if stage < 5:
                self.assertEqual(plan.target_label, f"关卡{stage + 1}")
        self.assertEqual(plan.kind, ActionKind.DRAG, plan.reason)  # stage 6: drag the list up first
        self.assertGreater(plan.target_px[1], plan.drag_to_px[1])
        plan = self._click(m, _tower_page_scrolled("光之元素试炼塔"))
        self.assertEqual(plan.target_label, "关卡6")
        self.assertAlmostEqual(plan.target_px[1] / 640, 0.777, delta=0.01)  # live row centre
        self.assertEqual(self._click(m, _tower_detail("光之元素试炼塔", 6), stars=_stars(0)).target_label, "战斗准备")

    def test_sweep_starts_at_stage_6_and_steps_down_on_the_scrolled_list(self) -> None:
        m = self._machine(tower_strategy="sweep_three_star")
        self._click(m, MATERIAL_MENU_OPEN)
        self.assertEqual(self._click(m, _tower_page("光之元素试炼塔")).kind, ActionKind.DRAG)
        self.assertEqual(self._click(m, _tower_page_scrolled("光之元素试炼塔")).target_label, "关卡6")
        self._click(m, _tower_detail("光之元素试炼塔", 6), stars=_stars(0))  # not 3★: one lower
        plan = self._click(m, _tower_page_scrolled("光之元素试炼塔"))
        self.assertEqual(plan.target_label, "关卡5")
        self.assertAlmostEqual(plan.target_px[1] / 640, 0.686, delta=0.01)

    def test_stage_1_on_a_scrolled_list_drags_back_down(self) -> None:
        m = self._machine()
        self._click(m, MATERIAL_MENU_OPEN)
        plan = self._click(m, _tower_page_scrolled("光之元素试炼塔"))
        self.assertEqual(plan.kind, ActionKind.DRAG, plan.reason)
        self.assertLess(plan.target_px[1], plan.drag_to_px[1])
        self.assertEqual(self._click(m, _tower_page("光之元素试炼塔")).target_label, "关卡1")

    def test_a_win_moves_push_on_and_counts_one_attempt(self) -> None:
        m = self._machine(tower_count=2)
        self._click(m, MATERIAL_MENU_OPEN)
        self._click(m, _tower_page("光之元素试炼塔"))
        self._click(m, _tower_detail("光之元素试炼塔", 1), stars=_stars(0))
        victory = (_box("关卡1", 0.07, 0.19), _box("获得经验", 0.09, 0.32), _box("获得道具", 0.56, 0.45),
                   _box("离开", 0.74, 0.94))
        self._win(m, victory, stars=_stars(1))
        self.assertIn("通关 1 次", m.stats.report.to_detailed_markdown())
        self.assertNotEqual(m.stats.stop_reason, StopReason.THREE_STAR_INCOMPLETE)  # 推图: 1★ is fine
        plan = self._click(m, victory, stars=_stars(1))
        self.assertNotEqual(plan.target_label, "下一关")
        plan = self._click(m, _tower_page("光之元素试炼塔"))
        self.assertEqual(plan.target_label, "关卡2")

    def test_result_page_seen_again_after_the_reward_popup_is_not_a_second_clear(self) -> None:
        # Live 2026-12-13: light tower 关卡1 won → 「返回选关」 → first-clear popup → the same result page.
        m = self._machine(towers=("光之元素试炼塔", "暗之元素试炼塔"), tower_count=1)
        self._click(m, MATERIAL_MENU_OPEN)
        self._click(m, _tower_page("光之元素试炼塔"))
        self._click(m, _tower_detail("光之元素试炼塔", 1), stars=_stars(0))
        victory = (_box("关卡1", 0.07, 0.19), _box("60", 0.30, 0.19), _box("300", 0.40, 0.19),
                   _box("0:05", 0.16, 0.25), _box("队伍中有光系英雄", 0.20, 0.40), _box("获得经验", 0.09, 0.32),
                   _box("冒险团等级32", 0.20, 0.32), _box("返回选关", 0.64, 0.94))
        popup = (_box("Congratulations", 0.50, 0.25), _box("X100", 0.45, 0.55), _box("X3000", 0.56, 0.55),
                 _box("请点击任一处", 0.50, 0.85))
        self._win(m, victory, stars=_stars(1))
        self._click(m, (_box("金", 0.5, 0.5),))  # half-drawn frame
        self._click(m, popup)
        self._click(m, victory, stars=_stars(1))
        md = m.stats.report.to_detailed_markdown()
        self.assertNotIn("「暗之元素试炼塔」通关", md)
        self.assertEqual(md.count("通关 1 次"), 1)
        plan = self._click(m, _tower_page("光之元素试炼塔"))
        self.assertEqual(plan.target_label, "暗之元素试炼塔图标")
        # The dark tower's own fight still counts.
        self._click(m, _tower_page("暗之元素试炼塔"))
        self._click(m, _tower_detail("暗之元素试炼塔", 1), stars=_stars(0))
        self._win(m, victory, stars=_stars(1))
        self.assertIn("「暗之元素试炼塔」通关 1 次", m.stats.report.to_detailed_markdown())

    def test_role_material_on_the_tower_view_switches_back_first(self) -> None:
        # The game reopens the last category: after the towers, 素材关卡 shows 元素试炼.
        m = self._machine(towers=(), areas=("礼物挑战",))
        plan = self._click(m, _tower_page("暗之元素试炼塔"))
        self.assertEqual(plan.target_label, "分类菜单")  # not the 礼物 icon (that y is the dark tower)
        plan = self._click(m, _tower_page("暗之元素试炼塔") + (_box("角色素材", 0.151, 0.252), _box("元素试炼", 0.151, 0.309)))
        self.assertEqual(plan.target_label, "角色素材")
        self.assertAlmostEqual(plan.target_px[1] / 640, 0.252, delta=0.01)
        plan = self._click(m, MATERIAL_ROLE_PAGE)
        self.assertEqual(plan.target_label, "礼物挑战分类图标")

    def test_no_attempts_left_ends_every_material_job_and_says_so(self) -> None:
        m = self._machine(towers=("光之元素试炼塔",), areas=("经验书挑战",))
        spent = tuple(b for b in MATERIAL_ROLE_PAGE if "可进行" not in b.text) + (
            _box("关卡可进行：0/10次", 0.525, 0.209, w=160),)
        self._click(m, spent)
        md = m.stats.report.to_detailed_markdown()
        self.assertIn("「光之元素试炼塔」今日素材关卡挑战次数已经用尽", md)
        self.assertIn("「经验书挑战」今日素材关卡挑战次数已经用尽", md)
        self.assertIn("开始时可进行 6/10 次，本次用了 0 次，最后看到还剩 0/10 次", md)

    def test_the_report_says_how_many_attempts_were_used_and_are_left(self) -> None:
        m = self._machine(tower_count=1)
        self._click(m, MATERIAL_MENU_OPEN)  # 6/10 on the page
        self._click(m, _tower_page("光之元素试炼塔"))
        self._click(m, _tower_detail("光之元素试炼塔", 1), stars=_stars(0))
        victory = (_box("关卡1", 0.07, 0.19), _box("获得经验", 0.09, 0.32), _box("返回选关", 0.64, 0.94))
        self._click(m, victory, stars=_stars(3))
        page = tuple(b for b in _tower_page("光之元素试炼塔") if "可进行" not in b.text) + (
            _box("关卡可进行：5/10次", 0.525, 0.209, w=160),)
        self._click(m, page)
        self.assertIn("开始时可进行 6/10 次，本次用了 1 次，最后看到还剩 5/10 次", m.stats.report.to_detailed_markdown())

    def test_next_tower_is_picked_on_the_same_page_without_a_lobby_trip(self) -> None:
        m = self._machine(towers=("光之元素试炼塔", "暗之元素试炼塔"), tower_count=1)
        self._click(m, MATERIAL_MENU_OPEN)
        self._click(m, _tower_page("光之元素试炼塔"))
        self._click(m, _tower_detail("光之元素试炼塔", 1), stars=_stars(0))
        self._win(m, (_box("关卡1", 0.07, 0.19), _box("获得经验", 0.09, 0.32), _box("返回选关", 0.64, 0.94)))
        plan = self._click(m, _tower_page("光之元素试炼塔"))
        self.assertEqual(plan.target_label, "暗之元素试炼塔图标")

    def test_a_result_page_left_over_from_before_the_run_is_not_counted(self) -> None:
        m = self._machine(towers=("光之元素试炼塔", "暗之元素试炼塔"), tower_count=1)
        old = (_box("关卡1", 0.07, 0.19), _box("暗之元素试炼塔关卡1", 0.20, 0.10), _box("获得经验", 0.09, 0.32),
               _box("返回选关", 0.64, 0.94))
        plan = self._click(m, old, stars=_stars(2))
        self.assertEqual(plan.target_label, "返回选关")  # leaves it
        self.assertNotIn("通关 1 次", m.stats.report.to_detailed_markdown())
        plan = self._click(m, _tower_page("暗之元素试炼塔") + (_box("元素试炼", 0.151, 0.309),))
        self.assertNotEqual(plan.target_label, "暗之元素试炼塔图标")  # still on the light tower job

    def test_detail_page_after_the_last_attempt_ends_the_material_task(self) -> None:
        # Live 2026-12-13: after the last sweep the detail page shows 「挑战次数已经用尽」 instead of buttons.
        m = self._machine(towers=(), areas=("经验书挑战",), count_per_area=0)
        spent_detail = (
            _box("关卡", 0.056, 0.034), _box("196", 0.750, 0.031), _box("经验书挑战经验书挑战3", 0.719, 0.188),
            _box("星等条件", 0.502, 0.227), _box("可获得的奖励", 0.829, 0.228), _box("关卡通关", 0.517, 0.278),
            _box("EXP", 0.796, 0.273), _box("冒险团经验值：60", 0.908, 0.273), _box("全员存活", 0.517, 0.333),
            _box("金币：300", 0.932, 0.333), _box("在60秒内通关", 0.535, 0.386), _box("①可以获得经验书。", 0.521, 0.447),
            _box("关卡掉落", 0.503, 0.553), _box("首领", 0.116, 0.766), _box("敌人强度", 0.136, 0.806),
            _box("挑战次数已经用尽", 0.561, 0.808), _box("不洁恶仆", 0.218, 0.841),
        )
        for _ in range(3):
            plan = m.decide(_obs(*spent_detail, stars=_stars(3)))
            self.assertFalse(plan is not None and "结算" in (plan.reason or ""), plan)
        md = m.stats.report.to_detailed_markdown()
        self.assertIn("「经验书挑战」今日素材关卡挑战次数已经用尽", md)
        self.assertNotIn("通关 1 次", md)

    def test_stars_are_read_after_they_light_up(self) -> None:
        # Live 2026-12-13: light tower 关卡3 is 3★ on its detail page but was booked as 0★.
        m = self._machine(tower_count=1)
        self._click(m, MATERIAL_MENU_OPEN)
        self._click(m, _tower_page("光之元素试炼塔"))
        self._click(m, _tower_detail("光之元素试炼塔", 1), stars=_stars(0))
        victory = (_box("关卡1", 0.07, 0.19), _box("获得经验", 0.09, 0.32), _box("返回选关", 0.64, 0.94))
        self.assertEqual(self._click(m, victory, stars=_stars(0)).kind, ActionKind.WAIT)
        self.assertNotIn("通关 1 次", m.stats.report.to_detailed_markdown())
        self._win(m, victory, stars=_stars(3))
        self.assertIn("「光之元素试炼塔」通关 1 次（3星）", m.stats.report.to_detailed_markdown())

    def test_a_run_stopped_mid_way_still_reports_the_attempts(self) -> None:
        m = self._machine(tower_count=2)
        self._click(m, MATERIAL_MENU_OPEN)  # 6/10 seen
        self._click(m, _tower_page("光之元素试炼塔"))
        m.on_run_end()  # e.g. stuck timeout
        m.on_run_end()  # once only
        md = m.stats.report.to_detailed_markdown()
        self.assertEqual(md.count("开始时可进行 6/10 次"), 1)

    def test_locked_stage_ends_the_tower(self) -> None:
        m = self._machine(towers=("暗之元素试炼塔",))
        self._click(m, MATERIAL_MENU_OPEN)
        self._click(m, _tower_page("暗之元素试炼塔"))
        for _ in range(3):  # 关卡1 row clicked, nothing opens
            self._click(m, _tower_page("暗之元素试炼塔"))
        self.assertIn("关卡1点了 3 次都没打开", m.stats.report.to_detailed_markdown())

    def test_locked_stage_detail_ends_push_and_steps_sweep_down(self) -> None:
        locked = (
            _box("关卡", 0.056, 0.034), _box("光之元素试炼塔积极打出追击吧！", 0.718, 0.188), _box("星等条件", 0.502, 0.227),
            _box("队伍中有光系英雄", 0.548, 0.278), _box("关卡掉落", 0.503, 0.493), _box("关卡未解锁", 0.567, 0.810),
            _box("请先通过前一关卡", 0.637, 0.810),
        )
        m = self._machine(towers=("光之元素试炼塔", "暗之元素试炼塔"))
        self._click(m, MATERIAL_MENU_OPEN)
        self._click(m, _tower_page("光之元素试炼塔"))  # stage 1 row
        plan = self._click(m, locked, stars=_stars(0))
        self.assertEqual(plan.target_label, "返回")
        self.assertIn("第 1 关还没解锁", m.stats.report.to_detailed_markdown())
        self.assertEqual(m._active_handler._jobs[m._active_handler._idx].area_name, "暗之元素试炼塔")

        m = self._machine(tower_strategy="sweep_three_star")
        self._click(m, MATERIAL_MENU_OPEN)
        self._click(m, _tower_page("光之元素试炼塔"))  # drag
        self._click(m, _tower_page_scrolled("光之元素试炼塔"))  # stage 6
        self.assertEqual(self._click(m, locked, stars=_stars(0)).target_label, "返回")
        self.assertEqual(self._click(m, _tower_page_scrolled("光之元素试炼塔")).target_label, "关卡5")

    def test_towers_go_before_role_materials(self) -> None:
        m = self._machine(towers=("暗之元素试炼塔",), areas=("经验书挑战",))
        self.assertEqual(self._click(m, MATERIAL_ROLE_PAGE).target_label, "分类菜单")

    def test_sweep_never_asks_for_more_than_the_attempts_left(self) -> None:
        m = self._machine(towers=(), areas=("经验书挑战",), count_per_area=5)
        page = MATERIAL_ROLE_PAGE[:2] + (_box("关卡可进行：3/10次", 0.525, 0.209, w=160), _box("经验书挑战", 0.340, 0.314))
        m.decide(_obs(*page))
        detail = (
            _box("关卡", 0.056, 0.034), _box("经验书挑战4", 0.719, 0.188), _box("星等条件", 0.503, 0.227),
            _box("扫荡五次", 0.539, 0.808), _box("扫荡", 0.704, 0.809), _box("战斗准备", 0.879, 0.806),
        )
        plan = self._click(m, detail, stars=_stars(3))
        self.assertEqual(plan.target_label, "扫荡")  # 3 left: not 「扫荡五次」


# Live 2026-12-11 降临 pages: lobby entry, entrance (降临 / 记忆档案馆), activity list with stage medals.
ADVENT_ENTRANCE = (_box("降临", 0.061, 0.033), _box("EVENT", 0.215, 0.342), _box("降临", 0.314, 0.797), _box("记忆档案馆", 0.688, 0.797))


def _advent_page(centre: str, rows) -> FrameObservation:
    from cherrytale_auto.domain.models import ActivityStageRow

    base = _obs(
        _box("降临", 0.061, 0.033),
        _box("依开始时间", 0.208, 0.100),
        _box("循环活动", 0.158, 0.155),
        _box("难度", 0.651, 0.186),
        _box(centre, 0.527, 0.198, w=140),
        _box("通关奖励", 0.805, 0.220),
        _box("2/5", 0.311, 0.270, w=30),
        _box("0/5", 0.311, 0.597, w=30),
    )
    stage_rows = tuple(
        ActivityStageRow(stage_no=i + 1, px=(880, int(640 * ny)), unlocked=u, stars=st)
        for i, ((u, st), ny) in enumerate(zip(rows, (0.328, 0.453, 0.578, 0.703, 0.828)))
    )
    return FrameObservation.from_boxes(
        timestamp=100.0, image_width=1136, image_height=640, ocr_boxes=list(base.ocr_boxes), activity_stage_rows=stage_rows
    )


LIVE_ROWS = ((True, 3), (True, 2), (True, 0), (False, 0), (False, 0))


def _event_category_page(centre: str = "四周年纪念塔（地狱级）") -> FrameObservation:
    """降临 page left on the 期间活动 category (live 2026-12-17 10:07): only event cards, the
    hourglass in front of a tag read as 区 at times."""
    from cherrytale_auto.domain.models import ActivityStageRow

    base = _obs(
        _box("降临", 0.061, 0.033), _box("依开始时间", 0.208, 0.100), _box("期间活动", 0.158, 0.155),
        _box("难度", 0.651, 0.186), _box(centre, 0.527, 0.198, w=140), _box("通关奖励", 0.805, 0.220),
        _box("FINISH", 0.304, 0.278), _box("区期间活动", 0.158, 0.316), _box("期间活动", 0.159, 0.475),
        _box("7/9", 0.312, 0.758), _box("期间活动", 0.159, 0.795), _box("区期间活动", 0.159, 0.956),
    )
    rows = tuple(ActivityStageRow(stage_no=i + 1, px=(880, int(640 * ny)), unlocked=False, stars=0)
                 for i, ny in enumerate((0.328, 0.453, 0.578, 0.703, 0.828)))
    return FrameObservation.from_boxes(
        timestamp=100.0, image_width=1136, image_height=640, ocr_boxes=list(base.ocr_boxes), activity_stage_rows=rows
    )


class RelicLiveTest(unittest.TestCase):
    def _machine(self, area: str = "火之遗迹(物理)", strategy: str = "sweep_three_star"):
        from cherrytale_auto.domain import DailySuiteStateMachine
        from cherrytale_auto.domain.daily_models import RelicFarmConfig

        cfg = RunConfig(
            daily=DailyRoutineConfig(
                enabled_tasks=["relic"],
                relic=RelicFarmConfig(selected_areas=[area], count_per_area=5, strategy=strategy),
            )
        )
        return DailySuiteStateMachine(RULES, cfg)

    def test_route_lobby_entrance_then_sweepable_stage(self) -> None:
        m = self._machine()
        plan = m.decide(_obs(*LIVE_LOBBY))
        self.assertEqual(plan.target_label, "降临")
        self.assertGreater(_norm(plan)[0], 0.90)
        plan = m.decide(_obs(*ADVENT_ENTRANCE))
        self.assertAlmostEqual(_norm(plan)[0], 0.314, delta=0.01)
        plan = m.decide(_advent_page("火之遗迹（物理）", LIVE_ROWS))
        self.assertEqual(plan.target_label, "关卡1")  # stage 2 has only 2 stars: cannot sweep

    def test_transition_frames_after_entering_do_not_send_it_back(self) -> None:
        m = self._machine()
        m.decide(_obs(*LIVE_LOBBY))
        m.decide(_obs(*ADVENT_ENTRANCE))
        transition = (_box("★", 0.96, 0.35, w=12), _box("101", 0.16, 0.85, w=30))
        for _ in range(3):
            self.assertEqual(m.decide(_obs(*transition)).kind, ActionKind.WAIT)
        self.assertEqual(m.decide(_advent_page("火之遗迹（物理）", LIVE_ROWS)).target_label, "关卡1")

    def test_starting_on_the_challenge_page_goes_back_first(self) -> None:
        m = self._machine()
        page = _challenge_page("战术关卡【决战指挥】", "战术教学", ((True, 3), (True, 0), (False, 0)))
        plan = m.decide(page)
        self.assertNotEqual(plan.target_label, "区域卡片", plan.reason)
        self.assertNotEqual(plan.kind, ActionKind.DRAG, plan.reason)
        self.assertIn("前往火之遗迹", plan.reason)

    def test_fight_highest_picks_highest_unlocked_stage(self) -> None:
        m = self._machine(strategy="fight_highest")
        m.decide(_obs(*LIVE_LOBBY))
        m.decide(_obs(*ADVENT_ENTRANCE))
        self.assertEqual(m.decide(_advent_page("火之遗迹（物理）", LIVE_ROWS)).target_label, "关卡3")

    def test_event_category_switches_to_the_cycle_category_first(self) -> None:
        """Live 2026-12-17: the 期间活动 task left the 降临 list on its category; the 遗迹 scan clicked
        the seven event cards, dragged, and would have skipped 火之遗迹 as not found."""
        m = self._machine()
        m.decide(_obs(*LIVE_LOBBY))
        m.decide(_obs(*ADVENT_ENTRANCE))
        plan = m.decide(_event_category_page())
        self.assertEqual(plan.target_label, "循环活动分类")
        self.assertAlmostEqual(plan.target_px[0] / 1136, 0.085, places=2)
        self.assertAlmostEqual(plan.target_px[1] / 640, 0.198, places=2)
        # No hourglass after the events end: the arrows are the first icon, tried next.
        plan = m.decide(_event_category_page())
        self.assertAlmostEqual(plan.target_px[1] / 640, 0.130, places=2)
        self.assertEqual(m.decide(_advent_page("火之遗迹（物理）", LIVE_ROWS)).target_label, "关卡1")

    def test_category_slots_are_tried_once_each_then_the_scan_goes_on(self) -> None:
        m = self._machine()
        m.decide(_obs(*LIVE_LOBBY))
        m.decide(_obs(*ADVENT_ENTRANCE))
        labels = [m.decide(_event_category_page()).target_label for _ in range(5)]
        self.assertEqual(labels[:3], ["循环活动分类"] * 3)
        self.assertNotIn("循环活动分类", labels[3:])

    def test_wrong_relic_selected_switches_left_card(self) -> None:
        m = self._machine(area="水之遗迹(物理)")
        m.decide(_obs(*LIVE_LOBBY))
        m.decide(_obs(*ADVENT_ENTRANCE))
        plan = m.decide(_advent_page("火之遗迹（物理）", LIVE_ROWS))
        self.assertEqual(plan.kind, ActionKind.DRAG)  # list back to its top first
        plan = m.decide(_advent_page("火之遗迹（物理）", LIVE_ROWS))
        self.assertEqual(plan.target_label, "区域卡片")
        self.assertEqual(m.decide(_advent_page("水之遗迹（物理）", LIVE_ROWS)).target_label, "关卡1")

    def test_no_three_star_stage_is_reported(self) -> None:
        m = self._machine()
        m.decide(_obs(*LIVE_LOBBY))
        m.decide(_obs(*ADVENT_ENTRANCE))
        m.decide(_advent_page("火之遗迹（物理）", ((True, 2), (True, 0), (False, 0), (False, 0), (False, 0))))
        self.assertIn("还没有满三星的关卡", m.stats.report.to_detailed_markdown())

    def test_card_progress_counter_is_not_daily_attempts(self) -> None:
        m = self._machine()
        m.decide(_obs(*LIVE_LOBBY))
        m.decide(_obs(*ADVENT_ENTRANCE))
        for _ in range(3):
            plan = m.decide(_advent_page("火之遗迹（物理）", LIVE_ROWS))
        self.assertEqual(plan.target_label, "关卡1")
        self.assertNotIn("次数", m.stats.report.to_detailed_markdown())


# Live 2026-12-11 relic stage 1 detail page and the sweep result popup.
RELIC_DETAIL = (
    _box("关卡", 0.055, 0.033),
    _box("火之遗迹(物理)关卡1", 0.719, 0.188, w=200),
    _box("星等条件", 0.503, 0.228),
    _box("关卡通关", 0.518, 0.278),
    _box("全员存活", 0.517, 0.331),
    _box("在60秒内通关", 0.534, 0.386),
    _box("关卡详情", 0.547, 0.680),
    _box("40", 0.516, 0.808, w=24),
    _box("扫荡五次", 0.574, 0.808),
    _box("8", 0.671, 0.809, w=16),
    _box("扫荡", 0.738, 0.809),
    _box("战斗准备", 0.879, 0.806),
)
SWEEP_PROGRESS = (_box("扫荡5次", 0.50, 0.22), _box("x80", 0.48, 0.37), _box("第2战", 0.32, 0.49), _box("再扫5次", 0.50, 0.77))
SWEEP_DONE = (_box("扫荡5次", 0.50, 0.22), _box("第5战", 0.32, 0.40), _box("扫荡完成", 0.50, 0.66), _box("再扫5次", 0.50, 0.77))


class RelicSweepOnceTest(unittest.TestCase):
    def test_detail_page_still_visible_after_sweep_click_is_not_swept_again(self) -> None:
        m = RelicLiveTest()._machine()
        m.decide(_obs(*LIVE_LOBBY))
        m.decide(_obs(*ADVENT_ENTRANCE))
        m.decide(_advent_page("火之遗迹（物理）", LIVE_ROWS))
        stars = tuple(StarConditionItem(text=f"c{i}", achieved=True, bbox=Rect(0, 0, 4, 4)) for i in range(3))
        first = m.decide(_obs(*RELIC_DETAIL, stars=stars))
        self.assertEqual(first.target_label, "扫荡五次")
        sweeps = 0
        for frame in (_obs(*RELIC_DETAIL, stars=stars), _obs(*SWEEP_PROGRESS), _obs(*RELIC_DETAIL, stars=stars)):
            plan = m.decide(frame)
            if plan is not None and plan.target_label and "扫荡" in plan.target_label:
                sweeps += 1
            self.assertFalse(plan is not None and plan.target_label == "再扫5次")
        self.assertEqual(sweeps, 0)
        m.decide(_obs(*SWEEP_DONE))
        self.assertIn("累计 5 次", m.stats.report.to_detailed_markdown())

    def test_no_result_ever_seen_stops_instead_of_reclicking(self) -> None:
        m = RelicLiveTest()._machine()
        m.decide(_obs(*LIVE_LOBBY))
        m.decide(_obs(*ADVENT_ENTRANCE))
        m.decide(_advent_page("火之遗迹（物理）", LIVE_ROWS))
        stars = tuple(StarConditionItem(text=f"c{i}", achieved=True, bbox=Rect(0, 0, 4, 4)) for i in range(3))
        m.decide(_obs(*RELIC_DETAIL, stars=stars))
        for _ in range(16):
            plan = m.decide(_obs(*RELIC_DETAIL, stars=stars))
            self.assertFalse(plan is not None and plan.target_label in ("扫荡五次", "扫荡"))
        self.assertIn("一直没看到「扫荡完成」", m.stats.report.to_detailed_markdown())


# 福利 page, live 2026-12-11 (left tab column + per-tab OCR).
WELFARE_COL = (
    _box("5d16:00:03", 0.077, 0.108),
    _box("新手返利", 0.076, 0.145),
    _box("VIP特权", 0.073, 0.239),
    _box("4d12:31:23", 0.076, 0.292),
    _box("期间登入奖励", 0.090, 0.331, w=100),
    _box("成长应援", 0.077, 0.422),
    _box("冒险里程", 0.077, 0.514),
    _box("宴席", 0.062, 0.608, w=40),
    _box("15日签到", 0.077, 0.698),
    _box("7日登入", 0.073, 0.791),
    _box("18d12:31:23", 0.077, 0.845),
    _box("友情羁绊", 0.077, 0.884),
)
MILEAGE = (
    _box("完成冒险，获得SSR-织女", 0.511, 0.325, w=200),
    _box("第一部", 0.374, 0.369),
    _box("总进度73/179", 0.665, 0.369),
    _box("5-1-3", 0.400, 0.441, w=40),
    _box("5-1-6", 0.526, 0.441, w=40),
    _box("5-2-1", 0.652, 0.441, w=40),
    _box("免费", 0.284, 0.511, w=40),
    _box("x50", 0.555, 0.548, w=30),
    _box("X20000", 0.626, 0.550, w=50),
    _box("高档", 0.286, 0.703, w=40),
)
MILEAGE_CLAIMED = MILEAGE + (_box("GET", 0.371, 0.525, w=40), _box("GET", 0.426, 0.525, w=40))
SIGNIN15 = (
    _box("每日出席活动", 0.460, 0.234),
    _box("3", 0.467, 0.333, w=12),
    _box("GET", 0.268, 0.406, w=40),
    _box("GET", 0.367, 0.406, w=40),
    _box("x1", 0.268, 0.434, w=20),
    _box("X100000", 0.369, 0.433, w=50),
    _box("1", 0.466, 0.433, w=10),  # day 3's `x1` misread: must not be taken for day 1
    _box("6", 0.270, 0.511, w=12),
)
LOGIN7 = (
    _box("七天连续登入奖励", 0.434, 0.287),
    _box("钻石【英雄】召唤SSR英雄随机箱", 0.417, 0.480, w=300),
    _box("钻石", 0.891, 0.572, w=40),
    _box("第一天", 0.270, 0.669, w=50),
    _box("第二天", 0.374, 0.669, w=50),
    _box("第三天", 0.476, 0.667, w=50),
    _box("第四天", 0.580, 0.669, w=50),
    _box("GET", 0.270, 0.760, w=40),
    _box("GET", 0.374, 0.760, w=40),
    _box("钻石", 0.476, 0.851, w=40),  # item name under the day-3 cell
)
REWARD_POPUP = (_box("Congratulations", 0.501, 0.064, w=200), _box("X100000", 0.392, 0.586), _box("请点击任一处", 0.502, 0.975))


def _welfare(title: str, *content: OcrBox, badges: tuple[str, ...] = ()) -> FrameObservation:
    return FrameObservation.from_boxes(
        timestamp=100.0,
        image_width=1136,
        image_height=640,
        ocr_boxes=[_box(title, 0.085, 0.033), *WELFARE_COL, *content],
        welfare_badges=badges,
    )


class WelfareBadgeTest(unittest.TestCase):
    def test_lit_mileage_tab_is_opened_and_its_cell_claimed_once(self) -> None:
        m, report = _machine(claim_welfare_checkins=True)
        self.assertEqual(m.decide(_obs(*LIVE_LOBBY)).target_label, "福利")
        plan = m.decide(_welfare("新手返利", badges=("冒险里程",)))
        self.assertEqual(plan.target_label, "冒险里程")
        self.assertAlmostEqual((plan.target_px[1]) / 640, 0.514 - 0.025, places=2)
        plan = m.decide(_welfare("冒险里程", *MILEAGE, badges=("冒险里程",)))
        self.assertEqual(plan.kind, ActionKind.CLICK)
        self.assertAlmostEqual(plan.target_px[0] / 1136, 0.373, places=2)
        self.assertAlmostEqual(plan.target_px[1] / 640, 0.525, places=2)
        self.assertEqual(m.decide(_obs(*REWARD_POPUP)).kind, ActionKind.CLICK)  # dismiss popup
        self.assertIsNone(m.decide(_welfare("冒险里程", *MILEAGE_CLAIMED)))
        md = report.to_detailed_markdown()
        self.assertIn("领取福利「冒险里程」5-1-3 免费档奖励", md)

    def test_single_item_stage_is_clicked_on_its_icon(self) -> None:
        """Live 2026-12-17: 5-6-3's free row has one item (x20000) under the header; the fixed
        left spot (header - 0.027) missed it and no popup came."""
        mileage = (
            _box("第一部", 0.374, 0.369), _box("总进度88/179", 0.665, 0.369),
            _box("5-6-3", 0.400, 0.441, w=40), _box("5-6-6", 0.526, 0.439, w=40), _box("6-1-1", 0.652, 0.441, w=40),
            _box("免费", 0.284, 0.511, w=40), _box("X20000", 0.400, 0.550, w=50),
            _box("高档", 0.286, 0.703, w=40), _box("x50", 0.428, 0.731, w=30),
        )
        m, _ = _machine(claim_welfare_checkins=True)
        m.decide(_obs(*LIVE_LOBBY))
        m.decide(_welfare("新手返利", badges=("冒险里程",)))
        plan = m.decide(_welfare("冒险里程", *mileage, badges=("冒险里程",)))
        self.assertAlmostEqual(plan.target_px[0] / 1136, 0.400, places=2)
        self.assertAlmostEqual(plan.target_px[1] / 640, 0.525, places=2)

    def test_no_popup_tries_the_other_spots_of_the_same_stage_then_gives_up(self) -> None:
        bare = tuple(b for b in MILEAGE if b.text not in ("x50", "X20000"))
        m, report = _machine(claim_welfare_checkins=True)
        m.decide(_obs(*LIVE_LOBBY))
        m.decide(_welfare("新手返利", badges=("冒险里程",)))
        frame = _welfare("冒险里程", *bare, badges=("冒险里程",))
        xs = []
        for _ in range(12):
            plan = m.decide(frame)
            if plan is None:
                break
            if plan.kind == ActionKind.CLICK:
                self.assertAlmostEqual(plan.target_px[1] / 640, 0.525, places=2)
                xs.append(round(plan.target_px[0] / 1136, 3))
        self.assertEqual([round(x, 2) for x in xs[:3]], [0.37, 0.43, 0.40])
        self.assertIn("没有弹出获得奖励", report.to_detailed_markdown())

    def test_no_lit_tab_reports_nothing_to_claim(self) -> None:
        m, report = _machine(claim_welfare_checkins=True)
        m.decide(_obs(*LIVE_LOBBY))
        self.assertIsNone(m.decide(_welfare("冒险里程", *MILEAGE_CLAIMED)))
        self.assertIn("没有亮角标的页签", report.to_detailed_markdown())

    def test_15_day_signin_picks_first_unstamped_day_by_position(self) -> None:
        m, _ = _machine(claim_welfare_checkins=True)
        m.decide(_obs(*LIVE_LOBBY))
        plan = m.decide(_welfare("15日签到", *SIGNIN15, badges=("15日签到",)))
        self.assertEqual(plan.target_label, "15日签到第3天")
        self.assertAlmostEqual(plan.target_px[0] / 1136, 0.466, places=2)
        self.assertAlmostEqual(plan.target_px[1] / 640, 0.408, places=2)

    def test_7_day_login_cell_click_clears_the_diamond_item_name(self) -> None:
        m, _ = _machine(claim_welfare_checkins=True)
        m.decide(_obs(*LIVE_LOBBY))
        obs = _welfare("7日登入", *LOGIN7, badges=("7日登入",))
        plan = m.decide(obs)
        self.assertEqual(plan.target_label, "7日登入第3天")
        self.assertTrue(DiamondSafetyGuard(RULES.safety).verify_click(obs, plan).allowed)

    def test_no_reward_popup_leaves_tab_without_clicking_again(self) -> None:
        m, report = _machine(claim_welfare_checkins=True)
        m.decide(_obs(*LIVE_LOBBY))
        frame = _welfare("15日签到", *SIGNIN15, badges=("15日签到",))
        self.assertEqual(m.decide(frame).kind, ActionKind.CLICK)
        clicks = 0
        for _ in range(5):
            plan = m.decide(frame)
            if plan is None:
                break
            clicks += plan.kind == ActionKind.CLICK
        self.assertEqual(clicks, 0)
        self.assertIn("没有弹出获得奖励", report.to_detailed_markdown())

    def test_lit_tab_without_free_claims_is_reported_not_clicked(self) -> None:
        m, report = _machine(claim_welfare_checkins=True)
        m.decide(_obs(*LIVE_LOBBY))
        self.assertIsNone(m.decide(_welfare("冒险里程", *MILEAGE_CLAIMED, badges=("友情羁绊",))))
        self.assertIn("福利「友情羁绊」亮着角标", report.to_detailed_markdown())


# 福利 → VIP特权 page (live 2026-12-11): privilege text, not a buy dialog or a popup.
VIP_PAGE = (
    _box("VIP特权", 0.077, 0.033),
    _box("特权项目包含VIPO所有内容。", 0.570, 0.239, w=200),
    _box("每日可购买体力上限提升至2次。", 0.581, 0.298, w=220),
    _box("每日可购买金币上限提升至6次。", 0.580, 0.356, w=220),
    _box("VIP1专属礼包", 0.348, 0.388, w=100),
    _box("49", 0.713, 0.473, w=20),
    _box("购买", 0.780, 0.473, w=40),
) + tuple(b for b in WELFARE_COL if b.text != "VIP特权")


class WelfareGuardTest(unittest.TestCase):
    guard = DiamondSafetyGuard(RULES.safety)

    def test_vip_tab_is_neither_a_stamina_stop_nor_a_promo_popup(self) -> None:
        self.assertIsNone(self.guard.inspect_screen(_obs(*VIP_PAGE)).blocking_state)

    def test_vip_buy_button_still_blocked(self) -> None:
        plan = ActionPlan(
            kind=ActionKind.CLICK, state=ScreenState.DAILY_REWARDS, reason="t", target_px=(int(1136 * 0.78), int(640 * 0.473)), target_label="x"
        )
        self.assertFalse(self.guard.verify_click(_obs(*VIP_PAGE), plan).allowed)

    def test_real_buy_stamina_wording_still_stops(self) -> None:
        self.assertIsNotNone(self.guard.inspect_screen(_obs(_box("是否购买体力？", 0.5, 0.4, w=200))).blocking_state)


# 冒险 → 挑战关卡, live 2026-12-11 (ct-poke-cat-* captures).
ADVENTURE_PAGE = (_box("冒险", 0.062, 0.033), _box("挑战关卡", 0.565, 0.305), _box("讨伐", 0.220, 0.555), _box("素材关卡", 0.453, 0.883))
TAG_YS = (0.155, 0.314, 0.475, 0.636, 0.795)


def _challenge_page(centre: str, tag: str, rows) -> FrameObservation:
    from cherrytale_auto.domain.models import ActivityStageRow

    boxes = [
        _box("挑战关卡", 0.084, 0.033),
        _box("依开始时间", 0.207, 0.100),
        _box("难度", 0.651, 0.186),
        _box(centre, 0.525, 0.197, w=160),
        _box("通关奖励", 0.805, 0.220),
    ] + [_box(tag, 0.158, y) for y in TAG_YS]
    stage_rows = tuple(
        ActivityStageRow(stage_no=i + 1, px=(880, int(640 * ny)), unlocked=u, stars=st)
        for i, ((u, st), ny) in enumerate(zip(rows, (0.328, 0.453, 0.578)))
    )
    return FrameObservation.from_boxes(
        timestamp=100.0, image_width=1136, image_height=640, ocr_boxes=boxes, activity_stage_rows=stage_rows
    )


class ChallengeStageTest(unittest.TestCase):
    def _machine(self, area: str, system: str = "challenge", stage_no: int = 0, mode: str = "first_clear"):
        from cherrytale_auto.domain import DailySuiteStateMachine
        from cherrytale_auto.domain.daily_models import StageQueueItem

        item = StageQueueItem(
            system_key=system, system_label="挑战关卡", sub_key="x", sub_label="战术教学（0体力首通战术关卡）",
            area_name=area, stage_no=stage_no, exec_mode=mode, run_count=1, clear_strategy="push_only",
        )
        cfg = RunConfig(daily=DailyRoutineConfig(enabled_tasks=["universal_stages"], universal_queue=[item]))
        return DailySuiteStateMachine(RULES, cfg)

    def test_route_category_then_lowest_unfinished_stage(self) -> None:
        m = self._machine("战术关卡【初阶战策】")
        self.assertEqual(m.decide(_obs(*LIVE_LOBBY)).target_label, "冒险")
        self.assertEqual(m.decide(_obs(*ADVENTURE_PAGE)).target_label, "挑战关卡")
        plan = m.decide(_challenge_page("修炼之间【佐佐木小次郎】", "常驻活动", ((True, 0), (False, 0), (False, 0))))
        self.assertEqual(plan.target_label, "分类")
        self.assertAlmostEqual(plan.target_px[1] / 640, 0.195, places=2)
        plan = m.decide(_challenge_page("战术关卡【初阶战策】", "战术教学", ((True, 1), (True, 3), (True, 3))))
        self.assertEqual(plan.target_label, "关卡1")

    def test_catalog_advent_hero_area_is_found_on_challenge_page(self) -> None:
        m = self._machine("英雄降临【加百列】", system="advent", stage_no=5, mode="daily_farm")
        self.assertEqual(m.decide(_obs(*LIVE_LOBBY)).target_label, "冒险")  # not the lobby 降临 entry
        m.decide(_obs(*ADVENTURE_PAGE))
        plan = m.decide(_challenge_page("修炼之间【佐佐木小次郎】", "常驻活动", ((True, 0),) * 3))
        self.assertAlmostEqual(plan.target_px[1] / 640, 0.269, places=2)
        plan = m.decide(_challenge_page("英雄降临【加百列】", "常驻降临", ((True, 3),) * 3))
        self.assertIn("右侧只看得到前 3 关", m.stats.report.to_detailed_markdown())

    def test_cards_are_tried_then_list_dragged_then_skipped_when_nothing_new(self) -> None:
        m = self._machine("战术关卡【决战指挥】")
        m.decide(_obs(*LIVE_LOBBY))
        m.decide(_obs(*ADVENTURE_PAGE))
        m.decide(_challenge_page("修炼之间【佐佐木小次郎】", "常驻活动", ((True, 0),) * 3))
        # The list may be scrolled from last time: first a drag back to the top, repeated until
        # the cards stop moving.
        top = m.decide(_challenge_page("战术关卡【初阶战策】", "战术教学", ((True, 0),) * 3))
        self.assertEqual(top.kind, ActionKind.DRAG)
        self.assertGreater(top.drag_to_px[1], top.target_px[1])
        titles = ("战术关卡【初阶战策】", "战术关卡【精密对抗】", "战术关卡【战场应对】", "战术关卡【初阶战策】", "战术关卡【精密对抗】")
        clicked = []
        for t in titles:
            plan = m.decide(_challenge_page(t, "战术教学", ((True, 0),) * 3))
            clicked.append(round(plan.target_px[1] / 640, 2))
            self.assertEqual(plan.target_label, "区域卡片")
        self.assertEqual(len(set(clicked)), 5)  # each visible card once
        plan = m.decide(_challenge_page("战术关卡【初阶战策】", "战术教学", ((True, 0),) * 3))
        self.assertEqual(plan.kind, ActionKind.DRAG)
        # After the drag only known areas show (each card clicked, title unchanged -> one retry each):
        # nothing new -> honest skip, never a second drag.
        drags = 0
        for _ in range(20):
            plan = m.decide(_challenge_page("战术关卡【战场应对】", "战术教学", ((True, 0),) * 3))
            if plan is None or plan.target_label not in ("区域卡片", "卡片列表"):
                break
            drags += plan.kind == ActionKind.DRAG
        self.assertEqual(drags, 0)
        self.assertIn("没找到", m.stats.report.to_detailed_markdown())


# Live 2026-12-11 战术关卡 fight: HUD frames carry no cue word, then the pause menu the bot caused.
BATTLE_HUD = (_box("2:57", 0.10, 0.03, w=40), _box("战术关卡【初阶战策】关卡1", 0.21, 0.03, w=200), _box("暴击", 0.83, 0.20), _box("Auto)", 0.08, 0.88, w=40))
PAUSE_MENU = (
    _box("完成1次风系的追击", 0.447, 0.195, w=200),
    _box("关卡提示", 0.264, 0.489),
    _box("继续", 0.333, 0.856, w=40),
    _box("重新挑战", 0.504, 0.856),
    _box("离开", 0.674, 0.856, w=40),
)


class CardClickRetryTest(unittest.TestCase):
    def test_swallowed_card_click_is_retried_once_before_moving_on(self) -> None:
        m = ChallengeStageTest()._machine("战术关卡【决战指挥】")
        m.decide(_obs(*LIVE_LOBBY))
        m.decide(_obs(*ADVENTURE_PAGE))
        m.decide(_challenge_page("修炼之间【佐佐木小次郎】", "常驻活动", ((True, 0),) * 3))
        m.decide(_challenge_page("战术关卡【初阶战策】", "战术教学", ((True, 0),) * 3))  # drag to top
        first = m.decide(_challenge_page("战术关卡【初阶战策】", "战术教学", ((True, 0),) * 3))
        again = m.decide(_challenge_page("战术关卡【初阶战策】", "战术教学", ((True, 0),) * 3))
        self.assertEqual(again.target_px, first.target_px)
        self.assertIn("再点一次", again.reason)
        nxt = m.decide(_challenge_page("战术关卡【初阶战策】", "战术教学", ((True, 0),) * 3))
        self.assertNotEqual(nxt.target_px, first.target_px)


class FarmBattleScreenTest(unittest.TestCase):
    def _in_stage(self):
        m = ChallengeStageTest()._machine("战术关卡【初阶战策】")
        m.decide(_obs(*LIVE_LOBBY))
        m.decide(_obs(*ADVENTURE_PAGE))
        m.decide(_challenge_page("修炼之间【佐佐木小次郎】", "常驻活动", ((True, 0),) * 3))
        m.decide(_challenge_page("战术关卡【初阶战策】", "战术教学", ((True, 1), (True, 3), (True, 3))))
        return m

    def test_battle_hud_is_never_navigated_away_from(self) -> None:
        m = self._in_stage()
        for _ in range(6):
            plan = m.decide(_obs(*BATTLE_HUD))
            if plan is not None and plan.kind == ActionKind.CLICK:
                self.assertNotIn("返回", plan.reason)
                self.assertNotIn("主页", plan.reason)

    def test_pause_menu_resumes_the_fight(self) -> None:
        m = self._in_stage()
        plan = m.decide(_obs(*PAUSE_MENU))
        self.assertEqual(plan.target_label, "继续")


class AreaTitleMatchTest(unittest.TestCase):
    def test_known_misread_matches_but_element_difference_does_not(self) -> None:
        from cherrytale_auto.domain.farming_machine import _area_title_matches, _relic_key

        self.assertTrue(_area_title_matches(_relic_key("封印的挑战(土) ─【加西莫多】"), _relic_key("封印的挑战（士）")))
        self.assertTrue(_area_title_matches(_relic_key("封印的挑战(风) ─【疯帽子】"), _relic_key("封印的挑战（风）")))
        self.assertFalse(_area_title_matches(_relic_key("水晶灵脉(火)"), _relic_key("水晶灵脉（水）")))
        self.assertFalse(_area_title_matches(_relic_key("英雄降临【加百列】"), _relic_key("英雄降临【碧丝】")))



# Live 2026-12-11 GUI run: arena ended on 天命对决's opponent list; the next task did not know it.
DUEL_OPPONENTS = (
    _box("天命对决", 0.08, 0.03),
    _box("<1061>", 0.10, 0.11, w=50),
    _box("防守战力", 0.17, 0.12),
    _box("151817", 0.28, 0.12, w=60),
    _box("挑战对手", 0.48, 0.12),
    _box("菁英排名", 0.65, 0.12),
)


class TaskHandoffTest(unittest.TestCase):
    def test_next_task_starts_from_lobby(self) -> None:
        from cherrytale_auto.domain import DailySuiteStateMachine
        from cherrytale_auto.domain.daily_models import MaterialFarmConfig, RelicFarmConfig

        cfg = RunConfig(
            daily=DailyRoutineConfig(
                enabled_tasks=["material", "relic"],
                material=MaterialFarmConfig(selected_areas=["经验书挑战"], count_per_area=5),
                relic=RelicFarmConfig(selected_areas=["火之遗迹(物理)"], count_per_area=5),
            )
        )
        m = DailySuiteStateMachine(RULES, cfg)
        m.decide(_obs(*ADVENTURE_MATERIAL_SPENT))  # material done (attempts spent)
        plan = m.decide(_obs(*DUEL_OPPONENTS))
        self.assertIn("回大厅后开始", plan.reason)
        self.assertEqual(m.decide(_obs(*LIVE_LOBBY)).target_label, "降临")  # relic starts from the lobby


# Live 2026-12-11: the 2★ crusade victory screen (no Back / Home on it).
VICTORY_SCREEN = (
    _box("关卡2", 0.087, 0.188),
    _box("关卡通关", 0.586, 0.250),
    _box("获得经验", 0.097, 0.327),
    _box("冒险团等级28", 0.334, 0.323),
    _box("全员存活", 0.586, 0.317),
    _box("获得道具", 0.590, 0.452),
    _box("任务", 0.575, 0.634),
    _box("[主线]完成第一部5-1-6", 0.630, 0.714),
    _box("下一关", 0.872, 0.952),
)


class ResultScreenExitTest(unittest.TestCase):
    def test_victory_screen_is_left_by_the_door_icon(self) -> None:
        from cherrytale_auto.domain.navigation import navigate_back_to_lobby
        from cherrytale_auto.domain.safety import DiamondSafetyGuard

        guard = DiamondSafetyGuard(RULES.safety)
        obs = _obs(*VICTORY_SCREEN)
        plan = navigate_back_to_lobby(obs, guard, purpose_zh="测试")
        self.assertEqual(plan.target_label, "离开结算")
        self.assertTrue(guard.verify_click(obs, plan).allowed)


# Live 2026-12-12 (LV 28, VIP 1): 特惠礼包 opens on BIG CUP SALE; 免费礼包 → 等级免费礼包 has four
# top tabs Rank 30/45/60/80, VIP免费礼包 one (VIP2). 「免费」 above the level only flashes a toast.
def _gift_page(*content: OcrBox, sub_tabs: bool = True) -> FrameObservation:
    left = [_box("特惠礼包", 0.084, 0.033), _box("BIGCUPSALE!", 0.104, 0.111), _box("活动通行证", 0.091, 0.198),
            _box("活动优惠", 0.085, 0.284), _box("精选梦幻自选", 0.099, 0.370), _box("免费礼包", 0.084, 0.456),
            _box("订阅/月卡", 0.087, 0.695), _box("新手优惠", 0.084, 0.780)]
    if sub_tabs:
        left += [_box("等级免费礼包", 0.092, 0.542), _box("VIP免费礼包", 0.092, 0.611)]
    return _obs(_box("42332+", 0.418, 0.031), *left, *content)


GIFT_BIGCUP = _gift_page(
    _box("樱境梦幻特典", 0.327, 0.125), _box("HCUPSALE!", 0.444, 0.328), _box("700", 0.398, 0.787),
    _box("购买", 0.485, 0.786), _box("限购1/1", 0.441, 0.842), sub_tabs=False,
)


def _rank_tab(title: str, button: str = "免费", strip: tuple[str, ...] = ()) -> FrameObservation:
    strip = strip or ("遇年庆免费礼包[Rank]",) * 3 + ("遇年庆免费礼",)
    tops = [_box(t, x, 0.125) for t, x in zip(strip, (0.327, 0.520, 0.714, 0.882))]
    return _gift_page(*tops, _box(title, 0.445, 0.327), _box("樱境物语4调年庆的免费赠礼！", 0.360, 0.688),
                      _box(button, 0.440, 0.787), _box("限购1/1", 0.441, 0.842))


class _GiftStrip:
    """The live strip: four slots, the selected gift scrolled to the left edge when possible."""

    _SLOTS = (0.327, 0.520, 0.714, 0.882)

    def __init__(self, keys: list[str]) -> None:
        self.keys, self.sel = keys, 0

    @property
    def offset(self) -> int:
        return min(self.sel, max(0, len(self.keys) - 4))

    def click(self, x: float) -> None:
        slot = min(range(4), key=lambda i: abs(self._SLOTS[i] - x))
        self.sel = min(self.offset + slot, len(self.keys) - 1)

    def frame(self) -> FrameObservation:
        shown = tuple("4遇年庆免费礼包[" + ("VIP" if "VIP" in k else "Rank") + "]" for k in self.keys[self.offset:][:4])
        return _rank_tab(f"4遇年庆免费礼包[{self.keys[self.sel]}]", strip=shown)


class FreeGiftPackTest(unittest.TestCase):
    def test_lobby_entry_is_allowed_but_buy_buttons_are_not(self) -> None:
        m, _ = _machine(claim_free_gift_pack=True)
        plan = m.decide(_obs(*LIVE_LOBBY))
        self.assertEqual(plan.target_label, "特惠礼包")
        self.assertTrue(m.guard.verify_click(_obs(*LIVE_LOBBY), plan).allowed)
        buy = find_box(GIFT_BIGCUP, ("购买",), exact=True)
        bad = ActionPlan(kind=ActionKind.CLICK, state=ScreenState.DAILY_REWARDS, reason="x",
                         target_px=buy.bbox.center, target_label="购买", matched_box=buy)
        self.assertFalse(m.guard.verify_click(GIFT_BIGCUP, bad).allowed)
        # The page title 「特惠礼包」 itself is not an entry to click.
        title = ActionPlan(kind=ActionKind.CLICK, state=ScreenState.DAILY_REWARDS, reason="x",
                           target_px=_obs().viewport.to_px(0.084, 0.033), target_label="特惠礼包")
        self.assertFalse(m.guard.verify_click(GIFT_BIGCUP, title).allowed)

    def test_each_gift_pressed_once_and_level_toasts_reported(self) -> None:
        m, report = _machine(claim_free_gift_pack=True)
        strips = [_GiftStrip(["Rank30", "Rank45", "Rank60", "Rank80"]), _GiftStrip([f"VIP{n}" for n in range(2, 7)])]
        sub, pressed, toast, screen = 0, [], None, GIFT_BIGCUP
        m.decide(_obs(*LIVE_LOBBY))
        for _ in range(120):
            frame = toast or screen
            toast = None
            plan = m.decide(frame)
            if plan is None:
                break
            if plan.kind == ActionKind.CLICK:
                self.assertTrue(m.guard.verify_click(frame, plan).allowed, plan.target_label)
                x, y = plan.target_px[0] / 1136, plan.target_px[1] / 640
                if plan.target_label in ("免费礼包", "等级免费礼包"):
                    sub = 0
                elif plan.target_label == "VIP免费礼包":
                    sub = 1
                elif y < 0.2:
                    strips[sub].click(x)
                elif plan.target_label == "免费":
                    key = strips[sub].keys[strips[sub].sel]
                    pressed.append(key)
                    need = f"需要VIP等级{key[3:]}" if sub else f"需要冒险团等级{key[4:]}"
                    toast = _obs(_box(need, 0.501, 0.414), *strips[sub].frame().ocr_boxes)
            screen = strips[sub].frame()
        self.assertIsNone(plan, m._steps[0])
        self.assertEqual(pressed, ["Rank30", "Rank45", "Rank60", "Rank80", "VIP2", "VIP3", "VIP4", "VIP5", "VIP6"])
        text = report.to_detailed_markdown()
        for need in ("「Rank30」需要冒险团等级30", "「Rank80」需要冒险团等级80", "「VIP2」需要VIP2", "「VIP6」需要VIP6"):
            self.assertIn(need, text)

    def test_claimed_gift_is_recorded(self) -> None:
        m, report = _machine(claim_free_gift_pack=True)
        m.decide(_obs(*LIVE_LOBBY))
        m.decide(GIFT_BIGCUP)
        m.decide(_rank_tab("4遇年庆免费礼包[Rank30]"))  # 等级免费礼包
        plan = m.decide(_rank_tab("4遇年庆免费礼包[Rank30]"))
        self.assertEqual(plan.target_label, "免费")
        m.decide(_obs(_box("恭喜获得", 0.5, 0.2), _box("请点击任一处", 0.5, 0.9)))
        self.assertIn("领取「Rank30」", report.to_detailed_markdown())
        # Back on the page the button reads 已领取: never pressed again.
        plan = m.decide(_rank_tab("4遇年庆免费礼包[Rank30]", button="已领取"))
        self.assertNotEqual(plan.target_label, "免费")


class BanquetPageLoadTest(unittest.TestCase):
    def test_half_loaded_page_is_not_reported_as_eaten(self) -> None:
        cfg = RunConfig()
        report = ExecutionReport()
        m = RewardsStateMachine(cfg, DiamondSafetyGuard(RULES.safety), "banquet_idle", report)
        # Live 2026-12-12 14:42: the first 宴席 frame had the tab column and times, no button.
        loading = _obs(_box("宴席", 0.062, 0.034), _box("新手返利", 0.076, 0.145), _box("宴席", 0.062, 0.606),
                       _box("06:10:00~13:59:00", 0.374, 0.228), _box("014:00:00~06:00:00", 0.763, 0.228))
        plan = m.decide(loading)
        self.assertEqual(plan.kind, ActionKind.WAIT)
        loaded = _obs(*loading.ocr_boxes, _box("可获得体力120", 0.773, 0.598), _box("免费开动", 0.767, 0.678))
        plan = m.decide(loaded)
        self.assertEqual(plan.target_label, "免费开动")
        self.assertNotIn("本时段已吃过", report.to_detailed_markdown())


# Live 2026-12-12: the 特惠礼包 left list scrolled down (免费礼包 out of view), and the 「钻石» tab.
GIFT_LIST_LOW = _obs(
    _box("特惠礼包", 0.084, 0.033), _box("42332+", 0.417, 0.031), _box("日常优惠礼包", 0.092, 0.105),
    _box("每遇特别优惠", 0.327, 0.125), _box("周常优惠礼包", 0.092, 0.175), _box("资源", 0.070, 0.327),
    _box("追忆召唤超值礼包", 0.444, 0.327), _box("元素关卡优惠礼", 0.105, 0.400), _box("超值优惠礼包", 0.098, 0.498),
    _box("钻石", 0.070, 0.584), _box("x1200", 0.384, 0.611), _box("星幻神域", 0.085, 0.669),
    _box("1420", 0.398, 0.787), _box("购买", 0.486, 0.786), _box("限购4/4", 0.441, 0.842), _box("章节礼包", 0.085, 0.928),
)


def _diamond_page(claimable: bool = True) -> FrameObservation:
    return _obs(
        _box("特惠礼包", 0.084, 0.033), _box("限时礼包", 0.085, 0.155), _box("每日免费钻石", 0.283, 0.142),
        _box("初回优惠", 0.503, 0.142), _box("+10000", 0.663, 0.150), _box("循环优惠", 0.085, 0.241),
        _box("资源", 0.070, 0.328), _box("元素关卡优惠礼", 0.105, 0.400),
        _box("12500+10000", 0.605, 0.392), _box("7200+6000", 0.836, 0.391),
        # Claimed (live): the mid-card words and 「领取」 give way to a countdown.
        *((_box("每日免费钻石", 0.348, 0.394), _box("领取", 0.348, 0.458)) if claimable else (_box("013:44:23", 0.345, 0.453),)),
        _box("11800", 0.597, 0.455), _box("7000", 0.830, 0.456), _box("超值优惠礼包", 0.098, 0.500),
        _box("钻石", 0.070, 0.586), _box("星幻神域", 0.085, 0.670), _box("3480+3000", 0.371, 0.806),
        _box("3550", 0.363, 0.870), _box("章节礼包", 0.085, 0.927),
    )


def _resource_page(claimable: bool = True) -> FrameObservation:
    """Live 2026-12-14 特惠礼包 →「资源」: first card 「每日免费赠礼」 with 「领取」, the rest priced."""
    return _obs(
        _box("特惠礼包", 0.084, 0.033), _box("免费礼包", 0.084, 0.103), _box("礼包优惠", 0.328, 0.125),
        _box("订阅/月卡", 0.087, 0.189), _box("每日免费赠礼", 0.283, 0.275), _box("获得大量卡包", 0.517, 0.275),
        _box("取得CP", 0.731, 0.275), _box("限时礼包", 0.085, 0.361), _box("循环优惠", 0.084, 0.447),
        _box("资源", 0.070, 0.533), _box("卡包常态礼", 0.582, 0.525), _box("CP补充优惠礼包", 0.814, 0.527),
        *((_box("每日免费赠礼", 0.347, 0.525), _box("领取", 0.347, 0.589)) if claimable else (_box("023:59:10", 0.347, 0.589),)),
        _box("1050", 0.596, 0.589), _box("350", 0.829, 0.589), _box("钻石", 0.070, 0.789),
    )


def _month_page(claimable: bool = True, top: str = "月卡免费礼包") -> FrameObservation:
    """Live 2026-12-17 特惠礼包 →「订阅/月卡」→「月卡免费礼包」: four 「每日免费赠礼」 cards, one per
    month card; only the owned 黄金月卡 has 「领取」, the others say 「购买『[订阅]…』开放」."""
    left = (
        _box("特惠礼包", 0.084, 0.033), _box("活动优惠", 0.085, 0.138), _box("精选梦幻自选", 0.099, 0.222),
        _box("免费礼包", 0.084, 0.308), _box("订阅/月卡", 0.086, 0.392), _box("新手优惠", 0.085, 0.480),
        _box("限时礼包", 0.084, 0.566), _box("循环优惠", 0.085, 0.653), _box("资源", 0.070, 0.739),
        _box("元素关卡优惠礼", 0.106, 0.812), _box("超值优惠礼包", 0.098, 0.909),
        _box("月卡免费礼包", 0.328, 0.125), _box("[订阅]樱之花", 0.522, 0.125), _box("[订阅]白银月卡", 0.716, 0.125),
        _box("[订阅]黄金", 0.896, 0.125),
    )
    if top != "月卡免费礼包":  # a subscription tab: a priced offer, no free cards
        return _obs(*left, _box("黄金级骑士会员", 0.55, 0.30), _box("购买", 0.60, 0.80))
    return _obs(
        *left,
        _box("每日免费赠礼", 0.283, 0.275), _box("每日免费赠礼", 0.517, 0.275), _box("每日免费赠礼", 0.749, 0.275),
        _box("x1", 0.282, 0.436), _box("x5000", 0.413, 0.438), _box("X1", 0.746, 0.436),
        _box("购买『[订阅]白银月卡』开放", 0.347, 0.520), _box("黄金月卡免费赠礼", 0.581, 0.527),
        _box("购买『[订阅]体力月卡』开放", 0.813, 0.520),
        *((_box("领取", 0.581, 0.589),) if claimable else ()),
        _box("每日免费赠礼", 0.283, 0.688), _box("x1", 0.282, 0.848), _box("购买[订阅]万象月卡』开放", 0.346, 0.934),
    )


class DailyFreeDiamondTest(unittest.TestCase):
    def _to_month_tab(self) -> RewardsStateMachine:
        m, _ = _machine(claim_free_gift_pack=True)
        m.decide(_obs(*LIVE_LOBBY))
        plans = [m.decide(GIFT_LIST_LOW) for _ in range(3)]  # no 免费礼包 in view: scroll up twice
        self.assertEqual([p.kind for p in plans[:2]], [ActionKind.DRAG] * 2)
        for p in plans[:2]:  # as the runner checks a drag: both ends as clicks
            for pt in (p.target_px, p.drag_to_px):
                as_click = replace(p, kind=ActionKind.CLICK, target_px=pt)
                self.assertTrue(m.guard.verify_click(GIFT_LIST_LOW, as_click).allowed)
        # Still none: on to 订阅/月卡, which sits higher up the list.
        self.assertEqual(plans[2].kind, ActionKind.DRAG)
        self.assertLess(plans[2].target_px[1], plans[2].drag_to_px[1])  # scrolling up
        plan = m.decide(GIFT_BIGCUP)
        self.assertEqual(plan.target_label, "订阅/月卡")
        self.assertTrue(m.guard.verify_click(GIFT_BIGCUP, plan).allowed)
        return m

    def _to_diamond_tab(self) -> RewardsStateMachine:
        m = self._to_month_tab()
        self.assertEqual(m.decide(_month_page(claimable=False)).kind, ActionKind.DRAG)  # 钻石 is lower down
        plan = m.decide(GIFT_LIST_LOW)
        self.assertEqual(plan.target_label, "钻石")
        self.assertTrue(m.guard.verify_click(GIFT_LIST_LOW, plan).allowed)
        return m

    def test_month_card_daily_gift_is_claimed(self) -> None:
        """User 2026-12-17: 「现在月卡也不会领」 — the tab was never opened."""
        m = self._to_month_tab()
        page = _month_page()
        plan = m.decide(page)
        self.assertEqual(plan.target_label, "领取")
        self.assertAlmostEqual(_norm(plan)[0], 0.581, delta=0.01)
        self.assertAlmostEqual(_norm(plan)[1], 0.589, delta=0.01)
        self.assertTrue(m.guard.verify_click(page, plan).allowed)
        m.decide(_obs(_box("恭喜获得", 0.5, 0.2), _box("请点击任一处", 0.5, 0.9)))
        self.assertEqual(m.decide(_month_page(claimable=False)).kind, ActionKind.DRAG)  # then 钻石
        md = m.report.to_detailed_markdown()
        self.assertIn("已领取月卡每日免费赠礼", md)
        self.assertNotIn("今天已经领过", md)

    def test_month_card_page_on_a_subscription_tab_switches_back(self) -> None:
        m = self._to_month_tab()
        page = _month_page(top="[订阅]黄金")
        plan = m.decide(page)
        self.assertEqual(plan.target_label, "月卡免费礼包")
        self.assertTrue(m.guard.verify_click(page, plan).allowed)
        self.assertEqual(m.decide(_month_page()).target_label, "领取")

    def test_unowned_month_cards_are_never_clicked(self) -> None:
        page = _month_page(claimable=False)
        m = self._to_month_tab()
        guard = m.guard
        for b in page.ocr_boxes:
            if "开放" in b.text or b.text.startswith("[订阅]"):
                buy = ActionPlan(kind=ActionKind.CLICK, state=ScreenState.DAILY_REWARDS, reason="t",
                                 target_px=b.bbox.center, target_label=b.text, matched_box=b)
                self.assertFalse(guard.verify_click(page, buy).allowed, b.text)
        no_card = _obs(*(b for b in page.ocr_boxes if "黄金月卡免费赠礼" not in b.text),
                       _box("购买『[订阅]黄金月卡』开放", 0.581, 0.527))
        self.assertEqual(m.decide(no_card).kind, ActionKind.DRAG)
        self.assertIn("没有开通的（4 张", m.report.to_detailed_markdown())

    def test_daily_free_diamond_is_claimed(self) -> None:
        m = self._to_diamond_tab()
        page = _diamond_page()
        plan = m.decide(page)
        self.assertEqual(plan.target_label, "领取")
        self.assertAlmostEqual(_norm(plan)[1], 0.458, delta=0.01)
        self.assertTrue(m.guard.verify_click(page, plan).allowed)
        m.decide(_obs(_box("恭喜获得", 0.5, 0.2), _box("请点击任一处", 0.5, 0.9)))
        self.assertEqual(m.decide(_diamond_page(claimable=False)).target_label, "资源")  # then the 资源 tab
        self.assertIsNone(m.decide(_resource_page(claimable=False)))
        self.assertIn("已领取每日免费钻石", m.report.to_detailed_markdown())

    def test_already_claimed_today(self) -> None:
        m = self._to_diamond_tab()
        self.assertEqual(m.decide(_diamond_page(claimable=False)).target_label, "资源")
        self.assertIsNone(m.decide(_resource_page(claimable=False)))
        md = m.report.to_detailed_markdown()
        self.assertIn("今天已经领过，13:44:23 后可再领", md)
        self.assertIn("「资源」每日免费赠礼：今天已经领过，23:59:10 后可再领", md)

    def test_resource_tab_daily_gift_is_claimed(self) -> None:
        """Live 2026-12-14: the 「资源」 tab's 「每日免费赠礼」 was never claimed (only 钻石 was visited)."""
        m = self._to_diamond_tab()
        self.assertEqual(m.decide(_diamond_page(claimable=False)).target_label, "资源")
        page = _resource_page()
        plan = m.decide(page)
        self.assertEqual(plan.target_label, "领取")
        self.assertAlmostEqual(_norm(plan)[0], 0.347, delta=0.01)
        self.assertAlmostEqual(_norm(plan)[1], 0.589, delta=0.01)
        self.assertTrue(m.guard.verify_click(page, plan).allowed)
        m.decide(_obs(_box("恭喜获得", 0.5, 0.2), _box("请点击任一处", 0.5, 0.9)))
        self.assertIsNone(m.decide(_resource_page(claimable=False)))
        self.assertIn("已领取「资源」每日免费赠礼", m.report.to_detailed_markdown())

    def test_priced_resource_cards_stay_blocked(self) -> None:
        m = self._to_diamond_tab()
        page = _resource_page()
        price = find_box(page, ("1050",), exact=True)
        buy = ActionPlan(kind=ActionKind.CLICK, state=ScreenState.DAILY_REWARDS, reason="x",
                         target_px=price.bbox.center, target_label="1050", matched_box=price)
        self.assertFalse(m.guard.verify_click(page, buy).allowed)

    def test_priced_cards_and_tab_off_the_page_stay_blocked(self) -> None:
        m = self._to_diamond_tab()
        page = _diamond_page()
        price = find_box(page, ("11800",), exact=True)
        buy = ActionPlan(kind=ActionKind.CLICK, state=ScreenState.DAILY_REWARDS, reason="x",
                         target_px=price.bbox.center, target_label="11800", matched_box=price)
        self.assertFalse(m.guard.verify_click(page, buy).allowed)
        # A cut-off top tab reading only 「4遇」 switches the view: allowed.
        cut = _obs(*_rank_tab("4遇年庆免费礼包[VIP4]").ocr_boxes, _box("4遇", 0.910, 0.125))
        cut_box = find_box(cut, ("4遇",), exact=True)
        tab_plan = ActionPlan(kind=ActionKind.CLICK, state=ScreenState.DAILY_REWARDS, reason="x",
                              target_px=cut_box.bbox.center, target_label="4遇", matched_box=cut_box)
        self.assertTrue(m.guard.verify_click(cut, tab_plan).allowed)
        # A 「钻石」 label anywhere else (no 特惠礼包 title) is still a spend word.
        other = _obs(_box("钻石", 0.070, 0.586), _box("商城", 0.08, 0.03))
        tab = find_box(other, ("钻石",), exact=True)
        plan = ActionPlan(kind=ActionKind.CLICK, state=ScreenState.DAILY_REWARDS, reason="x",
                          target_px=tab.bbox.center, target_label="钻石", matched_box=tab)
        self.assertFalse(m.guard.verify_click(other, plan).allowed)
