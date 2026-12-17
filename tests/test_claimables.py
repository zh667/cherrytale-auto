"""Claimable-but-missed rewards found live on 2026-12-11 (OCR positions, badge centres and
lit/grey button states copied from real captures of the 任务 / 公会 / 竞技场 pages)."""

from __future__ import annotations

import dataclasses
import unittest

import numpy as np

from cherrytale_auto.domain.models import Rect
from cherrytale_auto.vision.frame_utils import extract_claim_buttons, extract_reward_badges

from test_live_rewards import GUILD_MAIN, LIVE_LOBBY, REWARD_POPUP, _arena, _machine, _norm
from test_review_fixes import _box, _obs


def _px(obs, badges=(), buttons=()):
    return dataclasses.replace(obs, reward_badges=tuple(badges), claim_buttons=tuple(buttons))


# 任务 page, 主线 selected (default sub-page 萌新启航): its only 领取 is grey (rename reward).
MAINQ = (
    _box("任务", 0.062, 0.033), _box("好友奖励", 0.266, 0.200), _box("每周", 0.135, 0.241),
    _box("加1位好友", 0.269, 0.261), _box("前往", 0.889, 0.255), _box("征途指引", 0.135, 0.342),
    _box("主线", 0.136, 0.445), _box("萌新启航", 0.131, 0.520), _box("知己知彼", 0.131, 0.586),
    _box("相伴旅程", 0.131, 0.652), _box("名称更新奖励", 0.283, 0.684), _box("帐号名称更新", 0.278, 0.742),
    _box("领取", 0.889, 0.739), _box("传奇篇章I", 0.132, 0.783), _box("公会", 0.136, 0.877),
)
MAINQ_PX = dict(badges=((0.202, 0.417), (0.198, 0.564)), buttons=((0.889, 0.739, False),))
# 知己知彼: 30/30 row lit; two grey rows, the bottom one with its progress off-screen.
ZJZB = (
    _box("任务", 0.062, 0.033), _box("养成奖励", 0.267, 0.200), _box("每周", 0.135, 0.241),
    _box("任意英雄提升职阶30次", 0.308, 0.259), _box("领取", 0.889, 0.256), _box("30 /30", 0.413, 0.309),
    _box("征途指引", 0.135, 0.342), _box("诺蒂丝好感度达到1级", 0.305, 0.420), _box("前往", 0.889, 0.416),
    _box("主线", 0.136, 0.445), _box("萌新启航", 0.131, 0.520), _box("知己知彼", 0.130, 0.586),
    _box("相伴旅程", 0.131, 0.652), _box("冒险团等级达到29级", 0.301, 0.744), _box("领取", 0.889, 0.739),
    _box("传奇篇章I", 0.132, 0.783), _box("28/29", 0.410, 0.792), _box("公会", 0.136, 0.877),
    _box("冒险团等级达到50级", 0.301, 0.906), _box("领取", 0.888, 0.898),
)
ZJZB_PX = dict(
    badges=((0.934, 0.227), (0.202, 0.417), (0.198, 0.564)),
    buttons=((0.889, 0.256, True), (0.889, 0.739, False), (0.888, 0.898, False)),
)


class MissionSubTabTest(unittest.TestCase):
    def test_badged_sub_page_is_opened_and_only_lit_row_claimed(self) -> None:
        m, report = _machine(claim_daily_weekly_missions=True)
        m.decide(_obs(*LIVE_LOBBY))
        self.assertEqual(m.decide(_px(_obs(*DAILY_DONE), **DAILY_DONE_PX)).target_label, "主线")
        self.assertEqual(m.decide(_px(_obs(*MAINQ), **MAINQ_PX)).target_label, "知己知彼")
        plan = m.decide(_px(_obs(*ZJZB), **ZJZB_PX))
        self.assertEqual(plan.target_label, "领取")
        self.assertAlmostEqual(_norm(plan)[1], 0.256, delta=0.01)
        after = tuple(b for b in ZJZB if not (b.text == "领取" and b.norm_y < 0.3))
        plan = m.decide(_px(_obs(*after), badges=((0.202, 0.417),), buttons=((0.889, 0.739, False), (0.888, 0.898, False))))
        self.assertNotEqual(plan.target_label, "领取")  # grey rows are never clicked
        self.assertIn("已领取「知己知彼」任务奖励", report.to_detailed_markdown())


# Live 2026-12-12 15:36: 每日 page (all claimed, 9/9) with a badge on 主线; clicking 主线 levelled the
# account up and the 「Congratulations」 popup sent the page back to 每日 once closed.
DAILY_DONE = (
    _box("任务", 0.062, 0.033), _box("9/9", 0.293, 0.169), _box("每日", 0.135, 0.197), _box("每周", 0.135, 0.300),
    _box("行动累积", 0.265, 0.300), _box("消耗80体力", 0.272, 0.361), _box("领取", 0.889, 0.358),
    _box("征途指引", 0.136, 0.403), _box("主线", 0.136, 0.508), _box("公会", 0.135, 0.611),
)
DAILY_DONE_PX = dict(badges=((0.20, 0.48),), buttons=((0.889, 0.358, False),))


class MissionTabPopupTest(unittest.TestCase):
    def test_tab_is_clicked_again_after_a_level_up_popup(self) -> None:
        m, report = _machine(claim_daily_weekly_missions=True)
        m.decide(_obs(*LIVE_LOBBY))
        self.assertEqual(m.decide(_px(_obs(*DAILY_DONE), **DAILY_DONE_PX)).target_label, "主线")
        m.decide(_obs(_box("Congratulations", 0.5, 0.2)))  # level-up, closed with a blank tap
        m.decide(_obs(*REWARD_POPUP))
        plan = m.decide(_px(_obs(*DAILY_DONE), **DAILY_DONE_PX))
        self.assertEqual(plan.target_label, "主线")
        self.assertIn("重新点开「主线」", plan.reason)
        self.assertEqual(m.decide(_px(_obs(*MAINQ), **MAINQ_PX)).target_label, "知己知彼")


class SlowRepaintClaimTest(unittest.TestCase):
    def test_claim_still_showing_one_frame_later_is_confirmed_by_the_next(self) -> None:
        m, report = _machine(claim_daily_weekly_missions=True)
        m.decide(_obs(*LIVE_LOBBY))
        m.decide(_px(_obs(*DAILY_DONE), **DAILY_DONE_PX))  # 主线
        m.decide(_px(_obs(*MAINQ), **MAINQ_PX))  # 知己知彼
        self.assertEqual(m.decide(_px(_obs(*ZJZB), **ZJZB_PX)).target_label, "领取")
        # Live 2026-12-12: 1.2 s later the row still read 领取 (lit), one frame later COMPLETE.
        self.assertEqual(m.decide(_px(_obs(*ZJZB), **ZJZB_PX)).kind.value, "wait")
        done = tuple(_box("COMPLETE", 0.886, 0.256) if (b.text == "领取" and b.norm_y < 0.3) else b for b in ZJZB)
        m.decide(_px(_obs(*done), badges=((0.202, 0.417),), buttons=((0.889, 0.739, False), (0.888, 0.898, False))))
        self.assertIn("已领取「知己知彼」任务奖励", report.to_detailed_markdown())


# 公会签到 after today's sign-in: four bingo line rewards wear the badge.
GSIGN = (
    _box("公会签到", 0.084, 0.033), _box("2条连线", 0.146, 0.130), _box("豪华奖励", 0.820, 0.136),
    _box("3条连线", 0.145, 0.233), _box("4条连线", 0.146, 0.339), _box("5条连线", 0.146, 0.444),
    _box("6条连线", 0.146, 0.548), _box("7条连线", 0.146, 0.653), _box("1条连线", 0.146, 0.758),
    _box("签到完成", 0.853, 0.808), _box("签到记录", 0.820, 0.945),
)
BINGO_BADGES = ((0.273, 0.102), (0.273, 0.207), (0.273, 0.312), (0.273, 0.416))


class GuildBingoTest(unittest.TestCase):
    def test_badged_line_rewards_are_claimed_and_confirmed(self) -> None:
        m, report = _machine(claim_guild_signin=True)
        self.assertEqual(m.decide(_obs(*GUILD_MAIN)).target_label, "公会签到")
        frame = _px(_obs(*GSIGN), badges=BINGO_BADGES)
        plan = m.decide(frame)
        self.assertEqual(plan.target_label, "连线奖励")
        self.assertAlmostEqual(_norm(plan)[0], 0.244, delta=0.01)
        self.assertAlmostEqual(_norm(plan)[1], 0.138, delta=0.01)
        self.assertTrue(m.guard.verify_click(frame, plan).allowed)
        m.decide(_obs(*REWARD_POPUP))
        self.assertIn("已领取公会签到宾果连线奖励", report.to_detailed_markdown())
        plan = m.decide(_px(_obs(*GSIGN), badges=BINGO_BADGES[1:]))
        self.assertAlmostEqual(_norm(plan)[1], 0.243, delta=0.01)

    def test_next_line_moving_into_a_claimed_slot_is_still_claimed(self) -> None:
        m, report = _machine(claim_guild_signin=True)
        m.decide(_obs(*GUILD_MAIN))
        plan = m.decide(_px(_obs(*GSIGN), badges=BINGO_BADGES[:1]))  # 2条连线, top row
        self.assertEqual(plan.target_label, "连线奖励")
        m.decide(_obs(*REWARD_POPUP))
        # Live 2026-12-12: claimed lines sink to the bottom; 3条连线 now sits in the top row.
        moved = (
            _box("公会签到", 0.084, 0.033), _box("3条连线", 0.146, 0.130), _box("豪华奖励", 0.820, 0.136),
            _box("4条连线", 0.146, 0.234), _box("5条连线", 0.146, 0.339), _box("6条连线", 0.146, 0.444),
            _box("7条连线", 0.146, 0.548), _box("1条连线", 0.146, 0.653), _box("COMPLETE", 0.251, 0.652),
            _box("2条连线", 0.146, 0.758), _box("COMPLETE", 0.252, 0.756), _box("签到完成", 0.853, 0.808),
        )
        plan = m.decide(_px(_obs(*moved), badges=BINGO_BADGES[:2]))
        self.assertEqual(plan.target_label, "连线奖励")
        self.assertAlmostEqual(_norm(plan)[1], 0.138, delta=0.01)

    def test_badge_that_stays_is_not_reported_as_claimed(self) -> None:
        m, report = _machine(claim_guild_signin=True)
        m.decide(_obs(*GUILD_MAIN))
        m.decide(_px(_obs(*GSIGN), badges=BINGO_BADGES[:1]))
        plan = m.decide(_px(_obs(*GSIGN), badges=BINGO_BADGES[:1]))  # nothing happened
        self.assertIsNone(plan)  # never clicks the same badge twice; sign-in was the only phase
        self.assertNotIn("宾果连线奖励", report.to_detailed_markdown())
        self.assertIn("今日已签到", report.to_detailed_markdown())


# 公会挖矿 with four finished digs and 0/8 personal digs left.
GMINE = (
    _box("公会挖矿", 0.082, 0.034), _box("个人", 0.491, 0.144), _box("团队", 0.792, 0.144),
    _box("惊天动地", 0.530, 0.220), _box("已完成", 0.891, 0.220), _box("领取", 0.891, 0.298),
    _box("锦上添花", 0.529, 0.392), _box("已完成", 0.890, 0.395), _box("领取", 0.890, 0.472),
    _box("已完成", 0.890, 0.567), _box("领取", 0.890, 0.645), _box("纵横阁", 0.530, 0.741),
    _box("已完成", 0.890, 0.741), _box("领取", 0.890, 0.819), _box("可执行个人数量：0/8", 0.170, 0.820),
    _box("可执行团队数量：4/4", 0.171, 0.853), _box("100", 0.383, 0.952), _box("刷新", 0.441, 0.952),
    _box("一键挖矿", 0.691, 0.952),
)
GMINE_BUTTONS = ((0.891, 0.298, True), (0.890, 0.472, True), (0.890, 0.645, True), (0.890, 0.819, True), (0.691, 0.952, False))


class GuildMiningClaimTest(unittest.TestCase):
    def test_finished_digs_are_claimed_not_reported_as_all_dispatched(self) -> None:
        m, report = _machine(claim_guild_mining=True)
        frame = _px(_obs(*GMINE), buttons=GMINE_BUTTONS)
        plan = m.decide(frame)
        self.assertEqual(plan.target_label, "领取")
        self.assertAlmostEqual(_norm(plan)[1], 0.298, delta=0.01)
        self.assertTrue(m.guard.verify_click(frame, plan).allowed)
        self.assertNotIn("已全部派出", report.to_detailed_markdown())
        # All four claimed: personal slots free again, 一键挖矿 lights up -> dispatch.
        freed = tuple(b for b in GMINE if b.text not in ("领取", "已完成") and "可执行个人" not in b.text) + (
            _box("可执行个人数量：4/8", 0.170, 0.820),
        )
        plan = m.decide(_px(_obs(*freed), buttons=((0.691, 0.952, True),)))
        self.assertEqual(plan.target_label, "一键挖矿")
        self.assertIn("已领取公会挖矿奖励", report.to_detailed_markdown())

    def test_badged_claim_still_fading_in_is_claimed(self) -> None:
        # Live 2026-12-12 15:45: right after opening the page 牛刀小试's ready 领取 read grey but
        # wore its badge; the bot scrolled past it instead.
        m, _ = _machine(claim_guild_mining=True)
        rows = (
            _box("公会挖矿", 0.082, 0.034), _box("个人", 0.491, 0.144), _box("团队", 0.792, 0.144),
            _box("牛刀小试", 0.530, 0.220), _box("已完成", 0.891, 0.220), _box("领取", 0.891, 0.298),
            _box("锦上添花", 0.529, 0.394), _box("已完成", 0.890, 0.395), _box("可执行个人数量：0/8", 0.170, 0.820),
            _box("一键挖矿", 0.691, 0.952),
        )
        frame = _px(_obs(*rows), badges=((0.93, 0.27),), buttons=((0.891, 0.298, False), (0.691, 0.952, False)))
        plan = m.decide(frame)
        self.assertEqual(plan.target_label, "领取")
        self.assertAlmostEqual(_norm(plan)[1], 0.298, delta=0.01)
        # Grey and no badge: not a claim (already taken).
        plain = _px(_obs(*rows), buttons=((0.891, 0.298, False), (0.691, 0.952, False)))
        m2, _ = _machine(claim_guild_mining=True)
        self.assertNotEqual(m2.decide(plain).target_label, "领取")


ARENA_PAGE = (
    _box("竞技场", 0.071, 0.031), _box("每日排名奖励", 0.526, 0.119), _box("防守战报", 0.909, 0.134),
    _box("积分", 0.200, 0.170), _box("1072", 0.274, 0.170), _box("挑战", 0.908, 0.330),
    _box("今日可挑战次数", 0.511, 0.948), _box("0/5", 0.618, 0.950), _box("结算倒数", 0.796, 0.950),
    _box("市集", 0.125, 0.969), _box("排行榜", 0.218, 0.969), _box("每日奖励", 0.311, 0.969),
)
ARENA_DAILY = (
    _box("竞技场", 0.071, 0.031), _box("今日胜场：2", 0.232, 0.131), _box("今日连胜：0", 0.449, 0.131),
    _box("获得1场胜场", 0.358, 0.237), _box("领取", 0.776, 0.237), _box("获得2场胜场", 0.358, 0.375),
    _box("领取", 0.776, 0.375), _box("获得3场胜场", 0.358, 0.511), _box("领取", 0.777, 0.512),
    _box("获得4场胜场", 0.358, 0.648), _box("领取", 0.777, 0.650),
)


def _daily(lit: tuple[bool, ...]):
    ys = (0.237, 0.375, 0.512, 0.650)
    return _px(_obs(*ARENA_DAILY), buttons=tuple((0.777, y, on) for y, on in zip(ys, lit)))


class ArenaDailyRewardTest(unittest.TestCase):
    def test_wins_rewards_are_claimed_before_leaving(self) -> None:
        m, report = _arena(enable_pvp=True)
        plan = m.decide(_px(_obs(*ARENA_PAGE), badges=((0.329, 0.860),)))
        self.assertEqual(plan.target_label, "每日奖励")
        self.assertAlmostEqual(_norm(plan)[1], 0.909, delta=0.01)
        plan = m.decide(_daily((True, True, False, False)))
        self.assertAlmostEqual(_norm(plan)[1], 0.237, delta=0.01)
        plan = m.decide(_daily((False, True, False, False)))
        self.assertAlmostEqual(_norm(plan)[1], 0.375, delta=0.01)
        plan = m.decide(_daily((False, False, False, False)))
        self.assertEqual(plan.target_label, "返回")
        self.assertIn("已领取每日胜场奖励（面板上 2 档显示已领取）", report.to_detailed_markdown())
        m.decide(_obs(*ARENA_PAGE))
        self.assertIn("今日免费挑战次数已打完", report.to_detailed_markdown())

    def test_no_badge_no_panel(self) -> None:
        m, report = _arena(enable_pvp=True)
        plan = m.decide(_obs(*ARENA_PAGE))
        self.assertNotEqual(plan.target_label if plan else "", "每日奖励")


# 竞技 hub between 失控炼成阵 seasons (live 2026-12-11 23:09).
ARENA_HUB_CLOSED = (
    _box("竞技", 0.061, 0.033), _box("失控炼成阵", 0.480, 0.219), _box("开启倒数：01:50:1", 0.630, 0.220),
    _box("今日可挑战次数：0/5", 0.354, 0.389), _box("竞技场", 0.512, 0.394), _box("天命对决", 0.481, 0.569),
    _box("今日可挑战次数：0/5", 0.638, 0.564), _box("荣耀之巅", 0.512, 0.742),
)


class ArenaClosedModeTest(unittest.TestCase):
    def test_closed_yimo_is_skipped_at_once(self) -> None:
        m, report = _arena(enable_yimo=True)
        self.assertIsNone(m.decide(_obs(*ARENA_HUB_CLOSED)))
        self.assertIn("本期未开放（距离开启还有 01:50:1）", report.to_detailed_markdown())


# 任务 page with 征途指引 unfolded: its sub-pages push 主线 / 公会 off-screen.
JOURNEY_UNFOLDED = (
    _box("任务", 0.06, 0.03), _box("每日", 0.13, 0.12), _box("每周", 0.13, 0.20), _box("征途指引", 0.13, 0.30),
    _box("征途指引I", 0.13, 0.38), _box("征途指引II", 0.13, 0.46), _box("征途指引III", 0.13, 0.54),
    _box("征途指引IV", 0.13, 0.62), _box("征途指引V", 0.13, 0.70), _box("征途指引VI", 0.13, 0.78),
)


class MissionFoldTest(unittest.TestCase):
    def test_hidden_tab_is_found_after_folding(self) -> None:
        m, report = _machine(claim_daily_weekly_missions=True)
        m.decide(_obs(*LIVE_LOBBY))
        for _ in range(2):
            m.decide(_obs(*JOURNEY_UNFOLDED))  # 每日, 每周
        plan = m.decide(_obs(*JOURNEY_UNFOLDED))  # 征途指引 is the only visible tab left
        self.assertEqual(plan.target_label, "征途指引")
        plan = m.decide(_obs(*JOURNEY_UNFOLDED))  # 公会 / 主线 not visible: fold first
        self.assertEqual(plan.target_label, "每日")
        self.assertIn("再找", plan.reason)
        from test_live_rewards import MISSION_TABS
        self.assertEqual(m.decide(_obs(*MISSION_TABS)).target_label, "公会")


class AwardsOrderTest(unittest.TestCase):
    def test_mail_is_checked_last(self) -> None:
        m, _ = _machine(
            claim_daily_weekly_missions=True, claim_mail=True, claim_welfare_checkins=True,
            claim_guild_signin=True, claim_ceremony_pass=True,
        )
        self.assertEqual(m._steps[-1].key, "mail")


# New-day activity ad carousel over the lobby (live 2026-12-12 00:05, tick 11).
AD_POPUP = (
    _box("冒险里程", 0.38, 0.34), _box("梦勾50连召唤", 0.65, 0.34), _box("通关主线故事", 0.37, 0.43),
    _box("周年庆超值召唤活动", 0.63, 0.45), _box("免费获得", 0.35, 0.48), _box("必得5名SSR角色", 0.62, 0.50),
    _box("织女与丰富奖励", 0.38, 0.53), _box("梦幻50连召唤", 0.41, 0.78), _box("友情羁绊", 0.59, 0.78),
    _box("今日不再显示", 0.21, 0.86),
)


class AdPopupTest(unittest.TestCase):
    def test_ad_carousel_is_closed_by_its_cross(self) -> None:
        from cherrytale_auto.domain.navigation import try_dismiss_reward_or_popup
        from cherrytale_auto.domain.safety import DiamondSafetyGuard
        from test_live_rewards import RULES

        guard = DiamondSafetyGuard(RULES.safety)
        obs = _obs(*AD_POPUP)
        plan = try_dismiss_reward_or_popup(obs, guard)
        self.assertIsNotNone(plan)
        x, y = _norm(plan)
        self.assertAlmostEqual(x, 0.857, places=2)
        self.assertAlmostEqual(y, 0.209, places=2)
        self.assertTrue(guard.verify_click(obs, plan).allowed)

    def test_crusade_alone_closes_the_ad(self) -> None:
        from cherrytale_auto.domain.models import RunConfig
        from cherrytale_auto.domain.state_machine import CrusadeStateMachine
        from test_live_rewards import RULES

        plan = CrusadeStateMachine(RULES, RunConfig(dry_run=True)).decide(_obs(*AD_POPUP))
        self.assertEqual(plan.target_label, "关闭")
        x, y = _norm(plan)
        self.assertAlmostEqual(x, 0.857, places=2)

    def test_banquet_step_closes_ad_instead_of_waiting(self) -> None:
        from cherrytale_auto.domain.daily_models import BanquetIdleConfig, DailyRoutineConfig
        from cherrytale_auto.domain.daily_models import ExecutionReport
        from cherrytale_auto.domain.models import RunConfig
        from cherrytale_auto.domain.rewards_machine import RewardsStateMachine
        from cherrytale_auto.domain.safety import DiamondSafetyGuard
        from test_live_rewards import RULES

        cfg = RunConfig(daily=DailyRoutineConfig(banquet_idle=BanquetIdleConfig(
            eat_banquet=True, claim_training_dummy=False, claim_grandline_supply=False, claim_top_pvp_orb=False)))
        m = RewardsStateMachine(cfg, DiamondSafetyGuard(RULES.safety), "banquet_idle", ExecutionReport())
        m.decide(_obs(*LIVE_LOBBY))  # clicks 福利
        plan = m.decide(_obs(*AD_POPUP))
        self.assertEqual(plan.target_label, "关闭")


# The login announcement (live 2026-12-13 12:36, 100 % zoom, canvas 1136x640 coordinates).
GAME_NOTICE = (
    _box("游戏公告", 0.50, 0.097), _box("获得免费ECoin", 0.17, 0.18), _box("最新", 0.17, 0.26),
    _box("重要", 0.17, 0.34), _box("活动", 0.29, 0.20), _box("2026-12-11 11:10:00", 0.89, 0.19),
    _box("[1211更新项目]", 0.33, 0.26), _box("活动", 0.17, 0.42), _box("提示", 0.17, 0.50),
    _box("自动关闭", 0.19, 0.91),
)


class GameNoticeTest(unittest.TestCase):
    def test_notice_is_closed_by_its_cross_and_the_guard_allows_it(self) -> None:
        from cherrytale_auto.domain.navigation import try_dismiss_reward_or_popup
        from cherrytale_auto.domain.safety import DiamondSafetyGuard
        from test_live_rewards import RULES

        guard = DiamondSafetyGuard(RULES.safety)
        obs = _obs(*GAME_NOTICE)
        plan = try_dismiss_reward_or_popup(obs, guard)
        self.assertIsNotNone(plan)
        x, y = _norm(plan)
        self.assertAlmostEqual(x, 0.905, places=2)
        self.assertAlmostEqual(y, 0.080, places=2)
        self.assertTrue(guard.verify_click(obs, plan).allowed)

    def test_crusade_alone_closes_the_notice_instead_of_waiting(self) -> None:
        from cherrytale_auto.domain.models import ActionKind, RunConfig
        from cherrytale_auto.domain.state_machine import CrusadeStateMachine
        from test_live_rewards import RULES

        plan = CrusadeStateMachine(RULES, RunConfig(dry_run=True)).decide(_obs(*GAME_NOTICE))
        self.assertEqual((plan.kind, plan.target_label), (ActionKind.CLICK, "关闭"))

    def test_a_title_alone_is_not_the_notice(self) -> None:
        from cherrytale_auto.domain.navigation import close_game_notice

        self.assertIsNone(close_game_notice(_obs(_box("游戏公告", 0.50, 0.097))))


# The login title screen behind the announcement (live 2026-12-13 12:41).
TITLE_SCREEN = (
    _box("服务器 角色名 Lv.30", 0.50, 0.82), _box("切换语系", 0.08, 0.94), _box("清除暂存", 0.22, 0.94),
    _box("进入游戏", 0.50, 0.93),
)


class TitleScreenTest(unittest.TestCase):
    def test_title_screen_clicks_enter_and_the_guard_allows_it(self) -> None:
        from cherrytale_auto.domain.navigation import try_dismiss_reward_or_popup
        from cherrytale_auto.domain.safety import DiamondSafetyGuard
        from test_live_rewards import RULES

        guard = DiamondSafetyGuard(RULES.safety)
        obs = _obs(*TITLE_SCREEN)
        plan = try_dismiss_reward_or_popup(obs, guard)
        self.assertEqual(plan.target_label, "进入游戏")
        x, y = _norm(plan)
        self.assertAlmostEqual(x, 0.50, places=2)
        self.assertAlmostEqual(y, 0.93, places=2)
        self.assertTrue(guard.verify_click(obs, plan).allowed)

    def test_crusade_alone_enters_the_game(self) -> None:
        from cherrytale_auto.domain.models import RunConfig
        from cherrytale_auto.domain.state_machine import CrusadeStateMachine
        from test_live_rewards import RULES

        plan = CrusadeStateMachine(RULES, RunConfig(dry_run=True)).decide(_obs(*TITLE_SCREEN))
        self.assertEqual(plan.target_label, "进入游戏")

    def test_enter_game_elsewhere_is_not_the_title_screen(self) -> None:
        from cherrytale_auto.domain.navigation import enter_from_title

        # e.g. an event page with its own 「进入游戏」: no 切换语系 / 清除暂存 beside it
        self.assertIsNone(enter_from_title(_obs(_box("进入游戏", 0.50, 0.93), _box("活动说明", 0.5, 0.2))))


# New-day login-bonus screens (live 2026-12-15 09:58, 100 % zoom, canvas 1136x640 coordinates).
SEVEN_DAY_POPUP = (
    _box("七天连续登入奖励", 0.272, 0.238), _box("新手奖励", 0.237, 0.295), _box("登入7日可获得大量", 0.257, 0.358),
    _box("钻石【英雄】召唤SSR英雄随机箱", 0.402, 0.420, w=480), _box("共可获得：", 0.250, 0.503),
    _box("明日", 0.101, 0.534), _box("钻石*1688颗！", 0.266, 0.559), _box("第一天第二天第三天", 0.415, 0.614, w=320),
    _box("第四天", 0.588, 0.613), _box("第五天", 0.686, 0.613), _box("第六天", 0.784, 0.613),
    _box("第七天", 0.884, 0.613), _box("GET", 0.289, 0.702), _box("GET", 0.486, 0.700), _box("×5", 0.778, 0.738),
    _box("钻石", 0.488, 0.794), _box("梦幻召唤单抽券", 0.784, 0.794),
)
EVENT_LOGIN_PAGE = (
    _box("4周年前夜祭登入奖励", 0.228, 0.130, w=280), _box("①活动倒数23:01:41", 0.173, 0.209),
    _box("七天登入可领取奖励。", 0.193, 0.294), _box("第1天", 0.129, 0.625), _box("第2天", 0.252, 0.639),
    _box("第3天", 0.375, 0.652), _box("第4天", 0.498, 0.664), _box("第5天", 0.621, 0.675),
    _box("第6天", 0.744, 0.688), _box("第7天", 0.867, 0.700), _box("GET", 0.129, 0.725),
    _box("【4周年前夜祭】特", 0.134, 0.820), _box("殊召唤十抽券", 0.130, 0.844),
)

ATTENDANCE_POPUP = (
    _box("每日出席活动", 0.698, 0.214), *(_box("GET", x, 0.397) for x in (0.505, 0.604, 0.703, 0.800, 0.899)),
    _box("GET", 0.505, 0.578), _box("X100000", 0.606, 0.428), _box("6", 0.508, 0.498), _box("10", 0.901, 0.498),
    _box("11", 0.508, 0.677), _box("15", 0.901, 0.678), _box("X200000", 0.705, 0.786),
)


class LoginBonusTest(unittest.TestCase):
    def _guard(self):
        from cherrytale_auto.domain.safety import DiamondSafetyGuard
        from test_live_rewards import RULES

        return DiamondSafetyGuard(RULES.safety)

    def test_seven_day_popup_is_closed_at_its_cross(self) -> None:
        from cherrytale_auto.domain.navigation import try_dismiss_reward_or_popup

        guard = self._guard()
        for extra in ((), (_box("X", 0.969, 0.052, w=13, h=9),)):
            obs = _obs(*SEVEN_DAY_POPUP, *extra)
            plan = try_dismiss_reward_or_popup(obs, guard)
            self.assertEqual(plan.target_label, "关闭")
            x, y = _norm(plan)
            self.assertAlmostEqual(x, 0.970, places=2)
            self.assertAlmostEqual(y, 0.052, places=2)
            self.assertTrue(guard.verify_click(obs, plan).allowed, guard.verify_click(obs, plan).reason)

    def test_event_login_page_is_closed_at_the_corner(self) -> None:
        from cherrytale_auto.domain.navigation import try_dismiss_reward_or_popup

        guard = self._guard()
        obs = _obs(*EVENT_LOGIN_PAGE)
        plan = try_dismiss_reward_or_popup(obs, guard)
        self.assertEqual(plan.target_label, "关闭")
        x, y = _norm(plan)
        self.assertAlmostEqual(x, 0.045, places=2)
        self.assertAlmostEqual(y, 0.056, places=2)
        self.assertTrue(guard.verify_click(obs, plan).allowed)

    def test_attendance_popup_is_closed_at_its_cross(self) -> None:
        from cherrytale_auto.domain.navigation import try_dismiss_reward_or_popup

        guard = self._guard()
        for extra in ((), (_box("X", 0.964, 0.180, w=16, h=14),)):
            obs = _obs(*ATTENDANCE_POPUP, *extra)
            plan = try_dismiss_reward_or_popup(obs, guard)
            self.assertEqual(plan.target_label, "关闭")
            x, y = _norm(plan)
            self.assertAlmostEqual(x, 0.964, places=2)
            self.assertAlmostEqual(y, 0.180, places=2)
            self.assertTrue(guard.verify_click(obs, plan).allowed)

    def test_mail_step_leaves_a_pushed_gift_page(self) -> None:
        from cherrytale_auto.domain.models import ActionKind

        gift = (
            _box("特惠礼包", 0.084, 0.034), _box("58022+", 0.417, 0.031), _box("周年梦幻特典", 0.092, 0.222),
            _box("免费礼包", 0.085, 0.633), _box("700", 0.398, 0.788), _box("购买", 0.486, 0.786),
        )
        m, _ = _machine(claim_mail=True)
        m.decide(_obs(*LIVE_LOBBY))  # clicks the 信箱 icon
        self.assertEqual(m.decide(_obs(*gift)).kind, ActionKind.WAIT)  # may still be loading
        plan = m.decide(_obs(*gift))
        self.assertEqual(plan.kind, ActionKind.CLICK)
        self.assertIn(plan.target_label, ("返回", "返回主页"))
        self.assertTrue(m.guard.verify_click(_obs(*gift), plan).allowed)
        self.assertEqual(m._steps[m._idx].route_idx, 0)

    def test_step_leaves_the_account_page_a_stray_return_opened(self) -> None:
        from cherrytale_auto.domain.models import ActionKind

        # Live 2026-12-15 (labels only): the lobby avatar's 帐号 page.
        account = (
            _box("帐号", 0.060, 0.033), _box("帐号资讯", 0.074, 0.120), _box("玩家资讯", 0.084, 0.205),
            _box("队伍情报", 0.083, 0.277), _box("系统设定", 0.074, 0.361), _box("战斗操作", 0.074, 0.453),
            _box("创建时间", 0.229, 0.470), _box("主线完成度", 0.238, 0.528), _box("拥有角色", 0.229, 0.583),
            _box("切换伺服器", 0.539, 0.945), _box("成就", 0.654, 0.945),
        )
        m, _ = _machine(claim_mail=True)
        m.decide(_obs(*LIVE_LOBBY))  # clicks the 信箱 icon
        self.assertEqual(m.decide(_obs(*account)).kind, ActionKind.WAIT)
        plan = m.decide(_obs(*account))
        self.assertEqual(plan.kind, ActionKind.CLICK)
        self.assertIn(plan.target_label, ("返回", "返回主页"))
        self.assertEqual(m._steps[m._idx].route_idx, 0)

    def test_mail_step_closes_the_popup_instead_of_waiting(self) -> None:
        from cherrytale_auto.domain.models import ActionKind

        m, _ = _machine(claim_mail=True)
        m.decide(_obs(*LIVE_LOBBY))  # clicks the 信箱 icon
        plan = m.decide(_obs(*SEVEN_DAY_POPUP))
        self.assertEqual((plan.kind, plan.target_label), (ActionKind.CLICK, "关闭"))

    def test_crusade_alone_closes_the_event_page(self) -> None:
        from cherrytale_auto.domain.models import RunConfig
        from cherrytale_auto.domain.state_machine import CrusadeStateMachine
        from test_live_rewards import RULES

        plan = CrusadeStateMachine(RULES, RunConfig(dry_run=True)).decide(_obs(*EVENT_LOGIN_PAGE))
        self.assertEqual(plan.target_label, "关闭")

    def test_same_content_on_the_welfare_page_is_left_alone(self) -> None:
        from cherrytale_auto.domain.navigation import close_login_bonus
        from test_live_rewards import WELFARE_COL

        self.assertIsNone(close_login_bonus(_obs(_box("福利", 0.085, 0.033), *WELFARE_COL, *EVENT_LOGIN_PAGE)))
        self.assertIsNone(close_login_bonus(_obs(_box("福利", 0.085, 0.033), *WELFARE_COL, *SEVEN_DAY_POPUP)))
        self.assertIsNone(close_login_bonus(_obs(_box("福利", 0.085, 0.033), *WELFARE_COL, *ATTENDANCE_POPUP)))

    def test_title_without_day_row_is_not_a_login_bonus(self) -> None:
        from cherrytale_auto.domain.navigation import close_login_bonus

        self.assertIsNone(close_login_bonus(_obs(_box("期间登入奖励", 0.10, 0.20), _box("第1天", 0.3, 0.5))))


# Sign-in board opened as a popup, not yet signed (live 2026-12-12 10:02, no top-bar title).
_NUMS = {2: (0.43, 0.28), 3: (0.49, 0.29), 4: (0.54, 0.29), 5: (0.59, 0.29), 9: (0.48, 0.38),
         10: (0.54, 0.38), 11: (0.59, 0.38), 12: (0.64, 0.38), 13: (0.38, 0.47), 14: (0.43, 0.47),
         17: (0.59, 0.48), 18: (0.64, 0.48), 19: (0.38, 0.56), 20: (0.43, 0.57), 23: (0.59, 0.57),
         24: (0.64, 0.57), 25: (0.38, 0.66), 27: (0.48, 0.66), 28: (0.53, 0.66), 30: (0.64, 0.67),
         31: (0.38, 0.75), 32: (0.43, 0.75), 33: (0.48, 0.75), 34: (0.53, 0.76), 35: (0.59, 0.76)}
GSIGN_POPUP = (
    _box("1条连线", 0.15, 0.13), _box("豪华奖励", 0.82, 0.14), _box("x10000", 0.26, 0.15),
    _box("公会签到", 0.51, 0.20), _box("2条连线", 0.15, 0.23), _box("3条连线", 0.15, 0.34),
    _box("4条连线", 0.15, 0.44), _box("5条连线", 0.15, 0.55), _box("6条连线", 0.15, 0.65),
    _box("7条连线", 0.15, 0.76), _box("尚未签到", 0.85, 0.79), _box("请点选格子签到", 0.85, 0.82),
    _box("公会成员每天可签到1次，宾果", 0.50, 0.83), _box("重置公会签到进度", 0.13, 0.93),
    _box("签到记录", 0.82, 0.95),
    *(_box(str(n), x, y) for n, (x, y) in _NUMS.items()),
)
SIGN_CONFIRM = (
    _box("系统讯息", 0.501, 0.330), _box("是否要进行签到", 0.309, 0.397),
    _box("取消", 0.439, 0.684), _box("确认", 0.562, 0.684),
)
# 信箱 with 7 unclaimed rows; OCR read the 一键领取 button as "键领取" (live 2026-12-12 10:04).
MAIL_PAGE = (
    _box("×", 0.93, 0.09), _box("信箱", 0.50, 0.11),
    *(_box("领取", 0.88, y) for y in (0.20, 0.31, 0.41, 0.52, 0.62, 0.73, 0.83)),
    _box("12", 0.17, 0.94), _box("一键领取最多只能领取30封，", 0.47, 0.94), _box("键领取", 0.86, 0.94),
)


class GuildCellSigninTest(unittest.TestCase):
    def test_popup_board_signs_in_by_cell_then_confirms(self) -> None:
        from cherrytale_auto.domain.safety import DiamondSafetyGuard
        from test_live_rewards import RULES

        m, report = _machine(claim_guild_signin=True)
        m.decide(_obs(*LIVE_LOBBY))  # 公会 icon
        m.decide(_obs(*GUILD_MAIN))  # 公会签到
        plan = m.decide(_obs(*GSIGN_POPUP))
        # Anti-diagonal 6-11-16-21-26-31 already has 4 signed cells: 11 is the best pick.
        self.assertEqual(plan.target_label, "11")
        plan = m.decide(_obs(*SIGN_CONFIRM))
        self.assertEqual(plan.target_label, "确认")
        guard = DiamondSafetyGuard(RULES.safety)
        self.assertTrue(guard.verify_click(_obs(*SIGN_CONFIRM), plan).allowed)
        self.assertIn("已完成公会每日签到", report.to_detailed_markdown())

    def test_popup_board_is_left_by_its_cross(self) -> None:
        m, _ = _machine(claim_guild_signin=True, claim_guild_gold_donate=True)
        m.decide(_obs(*LIVE_LOBBY))
        m.decide(_obs(*GUILD_MAIN))
        m.decide(_obs(*GSIGN_POPUP))
        m.decide(_obs(*SIGN_CONFIRM))
        signed = tuple(b for b in GSIGN_POPUP if b.text not in ("尚未签到", "请点选格子签到")) + (
            _box("签到完成", 0.85, 0.79),
        )
        plan = m.decide(_obs(*signed))
        self.assertEqual(plan.target_label, "关闭")
        x, y = _norm(plan)
        self.assertGreater(x, 0.95)


class MailOneClickTest(unittest.TestCase):
    def test_misread_one_click_button_is_used_before_rows(self) -> None:
        m, _ = _machine(claim_mail=True)
        m.decide(_obs(*LIVE_LOBBY))  # 信箱 icon
        plan = m.decide(_obs(*MAIL_PAGE))
        self.assertEqual(plan.target_label, "键领取")
        self.assertAlmostEqual(_norm(plan)[1], 0.94, places=2)

    def test_rows_left_after_one_click_are_claimed_one_by_one(self) -> None:
        m, report = _machine(claim_mail=True)
        m.decide(_obs(*LIVE_LOBBY))
        m.decide(_obs(*MAIL_PAGE))
        m.decide(_obs(*MAIL_PAGE))
        labels = [m.decide(_obs(*MAIL_PAGE)) for _ in range(10)]
        self.assertTrue(all(p is not None and p.target_label == "领取" for p in labels))
        self.assertIsNone(m.decide(_obs(*MAIL_PAGE)))
        self.assertIn("仍有 7 封邮件未领", report.to_detailed_markdown())


# Network-drop dialog during the 信箱 step (live 2026-12-12 10:13).
DISCONNECT = (
    _box("系统资讯", 0.50, 0.33), _box("目前网路不稳断线了，请按「确认」重新连线。", 0.50, 0.46),
    _box("确认", 0.50, 0.68),
)


# Stage-defeat page, live 2026-12-17 (positions as read on 1136x640).
STAGE_DEFEAT = (
    _box("Battle Failed", 0.500, 0.089), _box("培养英雄", 0.674, 0.345), _box("Go", 0.885, 0.347),
    _box("召唤更多英雄", 0.690, 0.461), _box("Go", 0.885, 0.464), _box("购买礼包", 0.674, 0.580),
    _box("Go", 0.885, 0.580), _box("市集", 0.658, 0.695), _box("Go", 0.884, 0.697),
    _box("辛苦啰！提升英雄星级、等级、", 0.419, 0.725),
)


class StageDefeatLeaveTest(unittest.TestCase):
    """Live 2026-12-17: crusade stopped on the defeat page and awards clicked the empty top
    corners for 23 minutes; the page is left by the door icon at the bottom right."""

    def test_any_task_leaves_the_defeat_page_by_the_door_icon(self) -> None:
        m = self._suite()
        for frame in (STAGE_DEFEAT, (_box("attlePail税有降怡", 0.5, 0.09),) + STAGE_DEFEAT[1:]):
            plan = m.decide(_obs(*frame))
            self.assertEqual(plan.target_label, "离开战败页")
            self.assertAlmostEqual(_norm(plan)[0], 0.935, delta=0.01)
            self.assertAlmostEqual(_norm(plan)[1], 0.937, delta=0.01)
            self.assertTrue(m.guard.verify_click(_obs(*frame), plan).allowed)

    def test_back_and_home_that_never_reach_the_lobby_stop_the_run(self) -> None:
        from cherrytale_auto.domain.models import ActionKind, StopReason

        m = self._suite()
        nowhere = (_box("某个没见过的页面", 0.5, 0.5), _box("说明文字", 0.3, 0.7))
        plans = [m.decide(_obs(*nowhere)) for _ in range(60)]
        stops = [i for i, p in enumerate(plans) if p.kind == ActionKind.STOP]
        self.assertTrue(stops, [p.target_label for p in plans[:6]])
        self.assertEqual(stops[0], 39)
        self.assertEqual(plans[stops[0]].stop_reason, StopReason.STUCK_TIMEOUT)
        self.assertIn("没回到大厅", plans[stops[0]].reason)
        self.assertTrue(all(p.target_label in ("返回主页", "返回") for p in plans[:39]))

    def test_reaching_the_lobby_resets_the_count(self) -> None:
        from cherrytale_auto.domain.models import ActionKind

        m = self._suite()
        nowhere = (_box("某个没见过的页面", 0.5, 0.5), _box("说明文字", 0.3, 0.7))
        for _ in range(30):
            m.decide(_obs(*nowhere))
        m.decide(_obs(*LIVE_LOBBY))
        plans = [m.decide(_obs(*nowhere)) for _ in range(30)]
        stops = [(p.stop_reason, p.reason) for p in plans if p.kind == ActionKind.STOP]
        self.assertFalse([s for s in stops if "没回到大厅" in s[1]], stops[:1])

    def _suite(self):
        from test_debug_log import _suite

        return _suite()


# 福利 · 宴席, live 2026-12-17 (friends' names replaced).
_BANQUET_TABS = (
    _box("宴席", 0.062, 0.033), _box("新手返利", 0.077, 0.145), _box("VIP特权", 0.073, 0.239),
    _box("期间登入奖励", 0.090, 0.331), _box("成长应援", 0.077, 0.423), _box("冒险里程", 0.077, 0.514),
    _box("宴席", 0.062, 0.606), _box("15日签到", 0.077, 0.698), _box("7日登入", 0.073, 0.792),
    _box("06:10:00~13:59:00", 0.374, 0.228),
)
BANQUET_FREE = _BANQUET_TABS + (
    _box("14:00:00~06:00:00", 0.764, 0.228), _box("可获得体力120", 0.384, 0.598), _box("免费开动", 0.377, 0.678),
)
_FRIEND_PANEL = (
    _box("×", 0.977, 0.119), _box("选择好友", 0.653, 0.155), _box("邀请好友越多，可额外获得越多体力喔", 0.860, 0.142),
    _box("好友甲", 0.747, 0.228), _box("Lv.100", 0.755, 0.277), _box("最后登入时间：12月17日", 0.887, 0.283),
    _box("好友乙", 0.732, 0.480), _box("Lv.97", 0.759, 0.777), _box("一键取消", 0.717, 0.950),
    _box("一键邀请", 0.872, 0.950),
)
BANQUET_PANEL = BANQUET_FREE + _FRIEND_PANEL
BANQUET_SEATED = _BANQUET_TABS + _FRIEND_PANEL + (
    _box("可获得体力168", 0.383, 0.598), _box("31", 0.351, 0.678), _box("开动", 0.416, 0.678),
)


class BanquetInviteLiveTest(unittest.TestCase):
    """Live 2026-12-17: there is no 「一键邀请」 on the banquet page itself; a 「+」 seat opens the
    friend panel that has it. 4 friends: 「31 开动」, 3659 → 3628 diamonds, 62 → 230 stamina."""

    def _m(self, invite: bool):
        from cherrytale_auto.domain.daily_models import BanquetIdleConfig, DailyRoutineConfig, ExecutionReport
        from cherrytale_auto.domain.models import RunConfig
        from cherrytale_auto.domain.rewards_machine import RewardsStateMachine
        from cherrytale_auto.domain.safety import DiamondSafetyGuard
        from test_live_rewards import RULES

        cfg = RunConfig(daily=DailyRoutineConfig(banquet_idle=BanquetIdleConfig(
            eat_banquet=True, allow_banquet_diamond_invite=invite,
            claim_training_dummy=False, claim_grandline_supply=False, claim_top_pvp_orb=False)))
        report = ExecutionReport()
        return RewardsStateMachine(cfg, DiamondSafetyGuard(RULES.safety), "banquet_idle", report), report

    def test_invite_opens_a_seat_then_invites_then_pays(self) -> None:
        m, report = self._m(True)
        plan = m.decide(_obs(*BANQUET_FREE))
        self.assertEqual(plan.target_label, "邀请好友空位")
        self.assertAlmostEqual(_norm(plan)[0], 0.241, delta=0.01)
        self.assertAlmostEqual(_norm(plan)[1], 0.797, delta=0.01)
        self.assertTrue(m.guard.verify_click(_obs(*BANQUET_FREE), plan).allowed)
        plan = m.decide(_obs(*BANQUET_PANEL))
        self.assertEqual(plan.target_label, "一键邀请")
        self.assertTrue(m.guard.verify_click(_obs(*BANQUET_PANEL), plan).allowed)
        plan = m.decide(_obs(*BANQUET_SEATED))
        self.assertEqual(plan.target_label, "开动")
        self.assertTrue(plan.allow_banquet_invite)
        self.assertTrue(m.guard.verify_click(_obs(*BANQUET_SEATED), plan).allowed)
        text = report.to_detailed_markdown()
        self.assertIn("花 31 钻", text)
        self.assertIn("+168 体力", text)

    def test_second_meal_seat_is_under_the_right_plate(self) -> None:
        """Live 2026-12-17 14:41: at the 14:00~06:00 meal the plate and 「免费开动」 are on the right;
        two clicks on the left seat spot did nothing and the meal was eaten alone."""
        meal2 = _BANQUET_TABS + (
            _box("14:00:00~06:00:00", 0.763, 0.228), _box("可获得体力120", 0.773, 0.598), _box("免费开动", 0.767, 0.678),
        )
        m, report = self._m(True)
        plan = m.decide(_obs(*meal2))
        self.assertEqual(plan.target_label, "邀请好友空位")
        self.assertAlmostEqual(_norm(plan)[0], 0.631, delta=0.01)
        self.assertAlmostEqual(_norm(plan)[1], 0.797, delta=0.01)
        # The left (first-meal) spot still holds for the morning meal.
        m1, _ = self._m(True)
        self.assertAlmostEqual(_norm(m1.decide(_obs(*BANQUET_FREE)))[0], 0.241, delta=0.01)
        # The panel over the right plate hides 「开动」 once friends are seated: close it first.
        m.decide(_obs(*meal2, *_FRIEND_PANEL))  # 一键邀请
        covered = _obs(*_BANQUET_TABS, *_FRIEND_PANEL, _box("14:00:00~06:00:00", 0.763, 0.228))
        plan = m.decide(covered)
        self.assertEqual(plan.target_label, "关闭")
        self.assertAlmostEqual(_norm(plan)[0], 0.977, delta=0.01)
        self.assertTrue(m.guard.verify_click(covered, plan).allowed)
        seated = _obs(*_BANQUET_TABS, _box("可获得体力168", 0.773, 0.598), _box("31", 0.741, 0.678), _box("开动", 0.806, 0.678))
        plan = m.decide(seated)
        self.assertEqual(plan.target_label, "开动")
        self.assertTrue(plan.allow_banquet_invite)
        self.assertIn("花 31 钻", report.to_detailed_markdown())

    def test_a_seat_that_never_opens_the_panel_is_reported(self) -> None:
        m, report = self._m(True)
        frame = _obs(*BANQUET_FREE)
        self.assertEqual(m.decide(frame).target_label, "邀请好友空位")
        self.assertEqual(m.decide(frame).target_label, "邀请好友空位")
        self.assertEqual(m.decide(frame).target_label, "免费开动")
        self.assertIn("没打开好友面板", report.to_detailed_markdown())

    def test_switch_off_eats_free_and_never_pays(self) -> None:
        m, _ = self._m(False)
        plan = m.decide(_obs(*BANQUET_FREE))
        self.assertEqual(plan.target_label, "免费开动")
        self.assertFalse(plan.allow_banquet_invite)
        # Friends already seated by hand: the meal now costs diamonds, so it is left alone.
        m, report = self._m(False)
        self.assertIsNone(m.decide(_obs(*BANQUET_SEATED)))
        self.assertIn("要花 31 钻", report.to_detailed_markdown())

    def test_guard_blocks_the_paid_button_without_the_switch(self) -> None:
        from cherrytale_auto.domain.models import ActionKind, ActionPlan, ScreenState
        from cherrytale_auto.domain.safety import DiamondSafetyGuard, banquet_paid_cost
        from test_live_rewards import RULES

        guard = DiamondSafetyGuard(RULES.safety)
        obs = _obs(*BANQUET_SEATED)
        btn = next(b for b in obs.ocr_boxes if b.text == "开动")
        plan = ActionPlan(kind=ActionKind.CLICK, state=ScreenState.BANQUET_IDLE, reason="t",
                          target_px=btn.bbox.center, target_label="开动", matched_box=btn)
        self.assertFalse(guard.verify_click(obs, plan).allowed)
        self.assertTrue(guard.verify_click(obs, dataclasses.replace(plan, allow_banquet_invite=True)).allowed)
        glued = _obs(*_BANQUET_TABS, _box("31开动", 0.40, 0.678))
        self.assertEqual(banquet_paid_cost(glued), 31)
        self.assertIsNone(banquet_paid_cost(_obs(*BANQUET_FREE)))

    def test_a_price_above_five_diners_is_not_paid(self) -> None:
        m, report = self._m(True)
        m._steps[0].invited_banquet = True  # type: ignore[attr-defined]
        frame = tuple(b for b in BANQUET_SEATED if b.text != "31") + (_box("62", 0.351, 0.678),)
        self.assertIsNone(m.decide(_obs(*frame)))
        self.assertIn("不对劲", report.to_detailed_markdown())


class SuiteReconnectTest(unittest.TestCase):
    def _suite(self):
        from test_debug_log import _suite

        return _suite()

    def test_any_task_reconnects_and_limit_is_per_outage(self) -> None:
        from cherrytale_auto.domain.models import ActionKind, StopReason

        m = self._suite()
        m.decide(_obs(*LIVE_LOBBY))
        plan = m.decide(_obs(*DISCONNECT))
        self.assertEqual(plan.kind, ActionKind.CLICK)
        self.assertEqual(plan.target_label, "确认")
        self.assertTrue(m.guard.verify_click(_obs(*DISCONNECT), plan).allowed)
        m.decide(_obs(*LIVE_LOBBY))  # back online: the count starts over
        for _ in range(3):
            self.assertEqual(m.decide(_obs(*DISCONNECT)).target_label, "确认")
        plan = m.decide(_obs(*DISCONNECT))
        self.assertEqual(plan.kind, ActionKind.STOP)
        self.assertEqual(plan.stop_reason, StopReason.RECONNECT_LIMIT)
        self.assertEqual(m.stats.reconnects_total, 4)

    def test_crusade_report_keeps_one_running_total(self) -> None:
        """Live 2026-12-16: five wins gave five lines 「主线讨伐累计通关 1 关」…「5 关」."""
        from cherrytale_auto.domain.models import ActionKind, ActionPlan, ScreenState

        m = self._suite()
        wait = ActionPlan(kind=ActionKind.WAIT, state=ScreenState.UNKNOWN, reason="x")
        for n in range(1, 6):
            m._crusade.stats.stages_cleared = n
            m._crusade.stats.star_chests_claimed = 1 if n >= 4 else 0
            m._sync_crusade_report(wait)
        crusade = next(t for t in m.stats.report.task_summaries if t.task_key == "crusade")
        self.assertEqual(len(crusade.actions_done), 1)
        self.assertIn("累计通关 5 关", crusade.actions_done[0])
        self.assertEqual(crusade.rewards_gained, ["主线通关奖励（领取章节星数宝箱 1 个）"])

    def test_pages_other_than_the_lobby_also_count_as_back_online(self) -> None:
        """Live 2026-12-16: three drops over two minutes on the 降临 pages, each one reconnected, and the
        run stopped: the count only started over in the lobby."""
        from cherrytale_auto.domain.models import ActionKind

        m = self._suite()
        m.decide(_obs(*LIVE_LOBBY))
        for _ in range(4):
            self.assertEqual(m.decide(_obs(*DISCONNECT)).target_label, "确认")
            for _ in range(3):
                m.decide(_obs(*MAIL_PAGE))
        self.assertNotEqual(m.decide(_obs(*DISCONNECT)).kind, ActionKind.STOP)

    def test_one_ordinary_frame_after_a_drop_is_back_online(self) -> None:
        """Live 2026-12-17 10:07-10:08 on the 降临 page: drop, two ordinary frames (a card click that
        worked), drop, ... the third drop stopped the run although every reconnect had worked."""
        from cherrytale_auto.domain.models import ActionKind

        m = self._suite()
        m.decide(_obs(*LIVE_LOBBY, ts=0.0))
        for i in range(4):
            self.assertEqual(m.decide(_obs(*DISCONNECT, ts=100.0 + 60 * i)).target_label, "确认")
            m.decide(_obs(*MAIL_PAGE, ts=105.0 + 60 * i))
        self.assertNotEqual(m.decide(_obs(*DISCONNECT, ts=400.0)).kind, ActionKind.STOP)

    def test_drops_without_any_page_between_still_stop(self) -> None:
        from cherrytale_auto.domain.models import ActionKind, StopReason

        m = self._suite()
        m.decide(_obs(*LIVE_LOBBY, ts=0.0))
        for i in range(3):
            self.assertEqual(m.decide(_obs(*DISCONNECT, ts=100.0 + 10 * i)).target_label, "确认")
        plan = m.decide(_obs(*DISCONNECT, ts=130.0))
        self.assertEqual((plan.kind, plan.stop_reason), (ActionKind.STOP, StopReason.RECONNECT_LIMIT))
        self.assertIn("连续重连", plan.reason)

    def test_six_drops_in_five_minutes_stop(self) -> None:
        from cherrytale_auto.domain.models import ActionKind, StopReason

        m = self._suite()
        m.decide(_obs(*LIVE_LOBBY, ts=0.0))
        for i in range(6):
            self.assertEqual(m.decide(_obs(*DISCONNECT, ts=100.0 + 40 * i)).target_label, "确认")
            m.decide(_obs(*MAIL_PAGE, ts=110.0 + 40 * i))
        plan = m.decide(_obs(*DISCONNECT, ts=350.0))
        self.assertEqual((plan.kind, plan.stop_reason), (ActionKind.STOP, StopReason.RECONNECT_LIMIT))
        self.assertIn("网络太不稳", plan.reason)

    def test_drops_spread_over_a_long_run_keep_going(self) -> None:
        from cherrytale_auto.domain.models import ActionKind

        m = self._suite()
        m.decide(_obs(*LIVE_LOBBY, ts=0.0))
        for i in range(12):  # one drop every two minutes: never more than three inside five minutes
            plan = m.decide(_obs(*DISCONNECT, ts=100.0 + 120 * i))
            self.assertNotEqual(plan.kind, ActionKind.STOP, i)
            m.decide(_obs(*MAIL_PAGE, ts=110.0 + 120 * i))
        self.assertEqual(m.stats.reconnects_total, 12)

    def test_drops_close_together_wait_longer(self) -> None:
        m = self._suite()
        m.decide(_obs(*LIVE_LOBBY, ts=0.0))
        first = m.decide(_obs(*DISCONNECT, ts=100.0))
        m.decide(_obs(*MAIL_PAGE, ts=105.0))
        second = m.decide(_obs(*DISCONNECT, ts=117.0))
        m.decide(_obs(*MAIL_PAGE, ts=125.0))
        later = m.decide(_obs(*DISCONNECT, ts=400.0))
        self.assertGreater(second.wait_sec, first.wait_sec)
        self.assertLessEqual(second.wait_sec, 15.0)
        self.assertEqual(later.wait_sec, first.wait_sec)


# 失控炼成阵 boss page (live 2026-12-12 09:36): one 攻击 per part under its HP percentage.
_YIMO_BASE = (
    _box("失控炼成阵", 0.10, 0.03), _box("LV394.暴走锡樵夫", 0.10, 0.14), _box("本日全服击杀", 0.13, 0.82),
    _box("我的排名", 0.26, 0.91), _box("攻击次数", 0.77, 0.90), _box("5/5", 0.85, 0.90),
    _box("结束倒数", 0.77, 0.96),
)
YIMO_PAGE = _YIMO_BASE + (
    _box("头部", 0.63, 0.29), _box("100%", 0.64, 0.33), _box("攻击", 0.58, 0.39),
    _box("胸部", 0.60, 0.50), _box("23%", 0.60, 0.54), _box("攻击", 0.54, 0.60),
    _box("手腕", 0.79, 0.52), _box("100%", 0.79, 0.56), _box("攻击", 0.73, 0.62),
)
# Same boss a few minutes later (10:24): head and chest destroyed by other players.
YIMO_BROKEN = _YIMO_BASE + (
    _box("头部", 0.633, 0.292), _box("0%", 0.632, 0.327), _box("已破坏", 0.577, 0.384),
    _box("胸部", 0.596, 0.505), _box("0%", 0.592, 0.539), _box("已破坏", 0.538, 0.598),
    _box("手腕", 0.786, 0.525), _box("14%", 0.787, 0.558), _box("攻击", 0.727, 0.617),
)
YIMO_ALL_BROKEN = tuple(b for b in YIMO_BROKEN if b.text != "攻击") + (_box("已破坏", 0.727, 0.617),)


class YimoPartAttackTest(unittest.TestCase):
    def test_attacks_weakest_part(self) -> None:
        m, _ = _arena(enable_yimo=True)
        plan = m.decide(_obs(*YIMO_PAGE))
        self.assertEqual(plan.target_label, "攻击")
        x, y = _norm(plan)
        self.assertAlmostEqual(x, 0.54, places=2)
        self.assertAlmostEqual(y, 0.60, places=2)

    def test_destroyed_parts_are_skipped(self) -> None:
        m, _ = _arena(enable_yimo=True)
        plan = m.decide(_obs(*YIMO_BROKEN))
        self.assertAlmostEqual(_norm(plan)[0], 0.727, places=2)

    def test_all_parts_destroyed_moves_on(self) -> None:
        m, report = _arena(enable_yimo=True)
        # Leaving 炼成阵: the kill chest first, then the skip.
        self.assertEqual(m.decide(_obs(*YIMO_ALL_BROKEN)).target_label, "全服击杀宝箱")
        m.decide(_obs(*YIMO_ALL_BROKEN))
        self.assertIn("部位都已被破坏", report.to_detailed_markdown())


# The part was destroyed between 攻击 and 战斗开始 (live 2026-12-12 10:20).
PART_GONE = (
    _box("42332+", 0.42, 0.03), _box("系统讯息", 0.50, 0.33), _box("部位已被破坏", 0.31, 0.40),
    _box("确认", 0.50, 0.68),
)


class YimoPartGoneTest(unittest.TestCase):
    def test_confirm_and_pick_again(self) -> None:
        m, _ = _arena(enable_yimo=True)
        m.decide(_obs(*YIMO_PAGE))  # 攻击
        plan = m.decide(_obs(*PART_GONE))
        self.assertEqual(plan.target_label, "确认")
        self.assertEqual(m.decide(_obs(*YIMO_BROKEN)).target_label, "攻击")

    def test_lobby_navigation_closes_info_dialog(self) -> None:
        from cherrytale_auto.domain.navigation import navigate_back_to_lobby
        from cherrytale_auto.domain.safety import DiamondSafetyGuard
        from test_live_rewards import RULES

        guard = DiamondSafetyGuard(RULES.safety)
        plan = navigate_back_to_lobby(_obs(*PART_GONE), guard, purpose_zh="前往竞技场")
        self.assertEqual(plan.target_label, "确认")
        self.assertTrue(guard.verify_click(_obs(*PART_GONE), plan).allowed)
        choice = PART_GONE + (_box("取消", 0.44, 0.68),)
        self.assertNotEqual(navigate_back_to_lobby(_obs(*choice), guard, purpose_zh="x").target_label, "确认")


# 失控炼成阵 result screen (live 2026-12-12 10:31).
YIMO_RESULT = (
    _box("Challenge Completed", 0.504, 0.214), _box("英雄贡献", 0.502, 0.330), _box("获得道具", 0.288, 0.616),
    _box("本次积分", 0.552, 0.650), _box("465", 0.741, 0.648), _box("累积积分", 0.553, 0.708),
    _box("572", 0.741, 0.708), _box("x5000", 0.263, 0.739), _box("全服排名", 0.553, 0.766),
)


class YimoResultTest(unittest.TestCase):
    def test_counted_with_points_and_left_by_its_door(self) -> None:
        m, report = _arena(enable_yimo=True)
        m.decide(_obs(*YIMO_PAGE))  # 攻击
        m.decide(_obs(_box("一键组队", 0.73, 0.94), _box("战斗开始", 0.90, 0.94)))  # 一键组队
        m.decide(_obs(_box("一键组队", 0.73, 0.94), _box("战斗开始", 0.90, 0.94)))  # 战斗开始
        plan = m.decide(_obs(*YIMO_RESULT))
        x, y = _norm(plan)
        self.assertAlmostEqual(x, 0.957, places=2)
        self.assertIn("完成第 1 次攻击（本次积分 465）", report.to_detailed_markdown())
        for _ in range(2):
            m.decide(_obs(*YIMO_RESULT))
        self.assertEqual(report.to_detailed_markdown().count("次攻击"), 1)
        x, _ = _norm(m.decide(_obs(*YIMO_RESULT)))  # still there after 3 clicks: next spot
        self.assertAlmostEqual(x, 0.968, places=2)
        self.assertEqual(report.to_detailed_markdown().count("次攻击"), 1)


# 失控炼成阵 battle HUD (live 2026-12-12 10:38): a live 获得积分 counter, Skip and Auto.
YIMO_HUD = (
    _box("175:36", 0.50, 0.05), _box("获得积分", 0.88, 0.10), _box("11", 0.95, 0.10),
    _box("胸部", 0.10, 0.10), _box("Skip", 0.95, 0.20), _box("+1146", 0.40, 0.40), _box("Auto)", 0.06, 0.87),
)


class YimoBattleHudTest(unittest.TestCase):
    def test_hud_is_waited_on_not_exited(self) -> None:
        from cherrytale_auto.domain.models import ActionKind

        m, report = _arena(enable_yimo=True)
        m.decide(_obs(*YIMO_PAGE))
        m.decide(_obs(_box("一键组队", 0.73, 0.94), _box("战斗开始", 0.90, 0.94)))
        m.decide(_obs(_box("一键组队", 0.73, 0.94), _box("战斗开始", 0.90, 0.94)))
        for _ in range(5):
            self.assertEqual(m.decide(_obs(*YIMO_HUD)).kind, ActionKind.WAIT)
        self.assertNotIn("完成第 1", report.to_detailed_markdown())
        m.decide(_obs(*YIMO_RESULT))
        self.assertIn("完成第 1 次攻击（本次积分 465）", report.to_detailed_markdown())


class YimoSkipTest(unittest.TestCase):
    # Real HUD (live 2026-12-12 10:27): "Skip" under the pause button, X1 speed bottom-left.
    HUD = (
        _box("179:74", 0.11, 0.03), _box("获得积分", 0.11, 0.07), _box("0", 0.15, 0.07),
        _box("Skip", 0.026, 0.135), _box("胸部", 0.96, 0.10), _box("Auto", 0.075, 0.875),
    )

    def _start(self):
        m, report = _arena(enable_yimo=True)
        m.decide(_obs(*YIMO_PAGE))
        m.decide(_obs(_box("一键组队", 0.73, 0.94), _box("战斗开始", 0.90, 0.94)))
        m.decide(_obs(_box("一键组队", 0.73, 0.94), _box("战斗开始", 0.90, 0.94)))
        return m, report

    def test_skip_is_clicked_and_allowed(self) -> None:
        from cherrytale_auto.domain.safety import DiamondSafetyGuard
        from test_live_rewards import RULES

        m, report = self._start()
        plan = m.decide(_obs(*self.HUD))
        self.assertEqual(plan.target_label, "Skip")
        self.assertTrue(DiamondSafetyGuard(RULES.safety).verify_click(_obs(*self.HUD), plan).allowed)
        m.decide(_obs(*YIMO_RESULT))
        self.assertIn("完成第 1 次攻击", report.to_detailed_markdown())

    def test_skip_gives_up_after_three_clicks(self) -> None:
        from cherrytale_auto.domain.models import ActionKind

        m, _ = self._start()
        labels = [m.decide(_obs(*self.HUD)).target_label for _ in range(3)]
        self.assertEqual(labels, ["Skip"] * 3)
        self.assertEqual(m.decide(_obs(*self.HUD)).kind, ActionKind.WAIT)

    def test_no_skip_outside_yimo(self) -> None:
        m, _ = _arena(enable_pvp=True)
        m._jobs[m._idx].battle_pending = True
        self.assertNotEqual(m.decide(_obs(*self.HUD)).target_label, "Skip")


# 任务 每日 tab, live 2026-12-12 13:00: chests 1/3/5 ready (badge row y≈0.089); the decoration at
# (0.777, 0.115) reads as a badge too and stays after the claim.
CHEST_BADGES = ((0.437, 0.089), (0.529, 0.088), (0.62, 0.088), (0.777, 0.115))
CHEST_DECORATION = ((0.777, 0.115),)


class MissionActivityChestTest(unittest.TestCase):
    def test_ready_chest_is_claimed_then_next_tab(self) -> None:
        from test_live_rewards import MISSION_TABS

        m, report = _machine(claim_daily_weekly_missions=True)
        self.assertEqual(m.decide(_obs(*MISSION_TABS)).target_label, "每日")
        frame = _px(_obs(*MISSION_TABS), badges=CHEST_BADGES)
        plan = m.decide(frame)
        self.assertEqual(plan.target_label, "活跃度宝箱")
        x, y = _norm(plan)
        self.assertAlmostEqual(x, 0.419, delta=0.01)
        self.assertAlmostEqual(y, 0.126, delta=0.01)
        self.assertTrue(m.guard.verify_click(frame, plan).allowed)
        self.assertIn("已领取「每日」任务活跃度宝箱", report.to_detailed_markdown())
        # Claimed: only the decoration is left -> move on to the next tab.
        self.assertEqual(m.decide(_px(_obs(*MISSION_TABS), badges=CHEST_DECORATION)).target_label, "每周")

    def test_decoration_alone_is_not_a_chest(self) -> None:
        from test_live_rewards import MISSION_TABS

        m, _ = _machine(claim_daily_weekly_missions=True)
        m.decide(_obs(*MISSION_TABS))
        self.assertEqual(m.decide(_px(_obs(*MISSION_TABS), badges=CHEST_DECORATION)).target_label, "每周")


# 公会大厅 with the 贡献奖励 button badged, and its popup (live 2026-12-12 13:05).
GUILD_HALL_CONTRIB_BADGE = ((0.276, 0.636),)
CONTRIB_POPUP = (
    _box("贡献奖励", 0.503, 0.267), _box("将于17:30:44后刷新", 0.501, 0.323), _box("公会今日贡献值", 0.500, 0.361),
    _box("1814", 0.502, 0.412), _box("100", 0.388, 0.578), _box("500", 0.482, 0.578), _box("800", 0.577, 0.578),
    _box("1000", 0.673, 0.578), _box("完成任务，累积公会贡献值，获得丰富奖励呦～", 0.510, 0.631),
)
CONTRIB_CHESTS = ((0.409, 0.489), (0.503, 0.488), (0.598, 0.488))


class GuildContributionChestTest(unittest.TestCase):
    def test_donate_then_open_contribution_chests_then_close(self) -> None:
        from test_live_rewards import GUILD_HALL

        hall = GUILD_HALL + (_box("贡献奖励", 0.195, 0.662),)
        m, report = _machine(claim_guild_gold_donate=True)
        self.assertEqual(m.decide(_obs(*GUILD_MAIN)).target_label, "公会大厅")
        self.assertEqual(m.decide(_px(_obs(*hall), badges=GUILD_HALL_CONTRIB_BADGE)).target_label, "捐献")
        plan = m.decide(_px(_obs(*hall), badges=GUILD_HALL_CONTRIB_BADGE))
        self.assertEqual(plan.target_label, "贡献奖励")
        popup = _px(_obs(*CONTRIB_POPUP), badges=CONTRIB_CHESTS)
        plan = m.decide(popup)
        self.assertEqual(plan.target_label, "贡献奖励宝箱")
        x, y = _norm(plan)
        self.assertAlmostEqual(x, 0.389, delta=0.01)
        self.assertAlmostEqual(y, 0.524, delta=0.01)
        self.assertTrue(m.guard.verify_click(popup, plan).allowed)
        closed = m.decide(_obs(*CONTRIB_POPUP))  # opened: no badges left
        self.assertEqual(closed.target_label, "关闭")
        self.assertTrue(m.guard.verify_click(_obs(*CONTRIB_POPUP), closed).allowed)
        self.assertIn("已领取公会贡献奖励宝箱", report.to_detailed_markdown())

    def test_bigger_chest_badges_are_claimed(self) -> None:
        """Live 2026-12-14: the four chest badges were 214-222 px, over the everyday size."""
        from test_live_rewards import GUILD_HALL

        hall = GUILD_HALL + (_box("贡献奖励", 0.195, 0.662),)
        m, report = _machine(claim_guild_gold_donate=True)
        m.decide(_obs(*GUILD_MAIN))
        m.decide(_px(_obs(*hall), badges=GUILD_HALL_CONTRIB_BADGE))  # 捐献
        self.assertEqual(m.decide(_px(_obs(*hall), badges=GUILD_HALL_CONTRIB_BADGE)).target_label, "贡献奖励")
        popup = dataclasses.replace(_obs(*CONTRIB_POPUP), large_reward_badges=CONTRIB_CHESTS + ((0.695, 0.488),))
        self.assertEqual(m.decide(popup).target_label, "贡献奖励宝箱")
        self.assertIn("已领取公会贡献奖励宝箱", report.to_detailed_markdown())

    def test_no_badge_no_popup(self) -> None:
        from test_live_rewards import GUILD_HALL

        hall = GUILD_HALL + (_box("贡献奖励", 0.195, 0.662),)
        m, report = _machine(claim_guild_gold_donate=True)
        m.decide(_obs(*GUILD_MAIN))
        m.decide(_obs(*hall))  # 捐献
        self.assertIsNone(m.decide(_obs(*hall)))  # donate was the last phase: done
        self.assertIn("没有可领的宝箱", report.to_detailed_markdown())


class BackArrowOnShopPageTest(unittest.TestCase):
    # 市集 page (live 2026-12-12 11:41): title next to the back arrow is a spend word.
    MARKET = (
        _box("市集", 0.060, 0.033), _box("LV", 0.30, 0.03), _box("28", 0.309, 0.030), _box("42332+", 0.496, 0.030),
        _box("钻石市集", 0.095, 0.212), _box("1200", 0.349, 0.464), _box("3600", 0.523, 0.463),
    )

    def _plan(self, label, x, y):
        from cherrytale_auto.domain.models import ActionKind, ActionPlan, ScreenState

        return ActionPlan(kind=ActionKind.CLICK, state=ScreenState.LOBBY_NAV, reason="t",
                          target_px=(int(1136 * x), int(640 * y)), target_label=label)

    def test_back_arrow_leaves_the_shop(self) -> None:
        from cherrytale_auto.domain.navigation import navigate_back_to_lobby
        from cherrytale_auto.domain.safety import DiamondSafetyGuard
        from test_live_rewards import RULES

        guard = DiamondSafetyGuard(RULES.safety)
        obs = _obs(*self.MARKET)
        # Navigation alternates the home icon and the back arrow: both must get through.
        self.assertTrue(guard.verify_click(obs, self._plan("返回主页", 0.977, 0.045)).allowed)
        self.assertTrue(guard.verify_click(obs, self._plan("返回", 0.045, 0.056)).allowed)
        plan = navigate_back_to_lobby(obs, guard, purpose_zh="领取奖励")
        self.assertTrue(guard.verify_click(obs, plan).allowed, plan.target_label)

    def test_title_and_shop_items_still_blocked(self) -> None:
        from cherrytale_auto.domain.safety import DiamondSafetyGuard
        from test_live_rewards import RULES

        guard = DiamondSafetyGuard(RULES.safety)
        obs = _obs(*self.MARKET)
        self.assertFalse(guard.verify_click(obs, self._plan("市集", 0.060, 0.033)).allowed)
        self.assertFalse(guard.verify_click(obs, self._plan("钻石市集", 0.095, 0.212)).allowed)
        # "返回" aimed anywhere but the arrow gets no exemption.
        self.assertFalse(guard.verify_click(obs, self._plan("返回", 0.10, 0.20)).allowed)


# 失控炼成阵 boss page with attempts used up (live 2026-12-12 13:20); kill-chest badges stay lit.
YIMO_DONE = (
    _box("失控炼成阵", 0.099, 0.034), _box("42332+", 0.484, 0.031), _box("LV412.暴走锡樵夫", 0.103, 0.136),
    _box("头部", 0.633, 0.292), _box("31%", 0.635, 0.325), _box("攻击", 0.576, 0.388),
    _box("本日全服击杀", 0.126, 0.823), _box("我的排名", 0.255, 0.911), _box("332", 0.349, 0.914),
    _box("攻击次数", 0.772, 0.903), _box("0/5", 0.855, 0.903), _box("1", 0.409, 0.920), _box("2", 0.514, 0.922),
    _box("3", 0.613, 0.922), _box("市集", 0.101, 0.973), _box("排行榜", 0.181, 0.972), _box("积分", 0.243, 0.966),
)
KILL_BADGES = ((0.485, 0.916), (0.592, 0.921), (0.696, 0.921))
ALREADY = (_box("宝箱内容", 0.500, 0.273), _box("此宝箱已领", 0.364, 0.331), _box("x12000", 0.358, 0.605),
           _box("确认", 0.498, 0.711))


class YimoKillChestTest(unittest.TestCase):
    def test_chest_clicked_once_and_payout_recorded(self) -> None:
        m, report = _arena(enable_yimo=True)
        page = _obs(*YIMO_DONE)  # badges are not needed (unreliable there)
        plan = m.decide(page)
        self.assertEqual(plan.target_label, "全服击杀宝箱")
        self.assertAlmostEqual(_norm(plan)[0], 0.468, delta=0.01)
        self.assertTrue(m.guard.verify_click(page, plan).allowed)
        m.decide(_obs(_box("x60000", 0.445, 0.586), _box("请点击任一处", 0.503, 0.977)))
        self.assertIn("已领取失控炼成阵全服击杀宝箱", report.to_detailed_markdown())
        again = m.decide(page)  # once per run (0/5 attempts left: the mode is done)
        self.assertTrue(again is None or again.target_label != "全服击杀宝箱")

    def test_already_claimed_is_closed(self) -> None:
        m, report = _arena(enable_yimo=True)
        m.decide(_px(_obs(*YIMO_DONE), badges=KILL_BADGES))
        plan = m.decide(_obs(*ALREADY))
        self.assertEqual(plan.target_label, "确认")
        self.assertTrue(m.guard.verify_click(_obs(*ALREADY), plan).allowed)
        self.assertIn("今天已经领过", report.to_detailed_markdown())


class ArenaPageLoadingTest(unittest.TestCase):
    def test_title_only_frame_is_waited_on(self) -> None:
        from cherrytale_auto.domain.models import ActionKind

        m, report = _arena(enable_wudou=True)
        loading = _obs(_box("天命对决", 0.08, 0.034), _box("42332", 0.42, 0.03), _box("400", 0.6, 0.03))
        for _ in range(3):
            self.assertEqual(m.decide(loading).kind, ActionKind.WAIT)
        self.assertNotIn("没有找到可执行的操作", report.to_detailed_markdown())


# 公会挖矿 团队 tab and a project popup (live 2026-12-12 13:3x).
TEAM_LIST = (
    _box("公会挖矿", 0.082, 0.034), _box("个人", 0.491, 0.145), _box("团队", 0.792, 0.144),
    _box("纵横拽阁", 0.529, 0.219), _box("额外", 0.415, 0.255), _box("额外", 0.364, 0.428),
    _box("挖矿", 0.890, 0.298), _box("纵横阁", 0.529, 0.394), _box("额外", 0.415, 0.428),
    _box("挖矿", 0.890, 0.472), _box("挖矿", 0.890, 0.645), _box("挖矿", 0.890, 0.819),
    _box("可执行个人数量：1/8", 0.170, 0.820), _box("可执行团队数量：4/4", 0.171, 0.853),
    _box("团队挖矿每个项目最多可以上阵1位角色。", 0.484, 0.948),
)
PERSONAL_DONE = (
    _box("公会挖矿", 0.083, 0.033), _box("个人", 0.491, 0.144), _box("团队", 0.792, 0.144),
    _box("牛刀小试", 0.530, 0.220), _box("挖矿", 0.890, 0.298), _box("锦上添花", 0.529, 0.394),
    _box("可执行个人数量：1/8", 0.170, 0.820), _box("可执行团队数量：4/4", 0.171, 0.853),
    _box("100", 0.383, 0.952), _box("刷新", 0.441, 0.952), _box("一键挖矿", 0.691, 0.952),
)
TEAM_POPUP = (
    _box("42332", 0.413, 0.031), _box("纵横拽阖", 0.501, 0.214), _box("奖励", 0.250, 0.283),
    _box("上阵额外奖励", 0.562, 0.283), _box("x5", 0.539, 0.391), _box("Pezzy", 0.326, 0.492),
    _box("悠宝三岁", 0.614, 0.489), _box("发布", 0.501, 0.792), _box("02:00:00", 0.721, 0.794),
)
LEVEL_TOAST = TEAM_POPUP + (_box("角色等级不足。", 0.498, 0.408),)


class TeamMiningTest(unittest.TestCase):
    def _to_popup(self):
        m, report = _machine(claim_guild_mining=True, claim_guild_team_mining=True)
        # Personal digs: nothing to claim, 一键挖矿 grey -> on to the 团队 tab.
        plan = m.decide(_px(_obs(*PERSONAL_DONE), buttons=((0.691, 0.952, False),)))
        self.assertEqual(plan.target_label, "团队")
        self.assertEqual(m.decide(_obs(*TEAM_LIST)).target_label, "团队挖矿列表")  # back to the top
        plan = m.decide(_obs(*TEAM_LIST))
        self.assertEqual(plan.target_label, "挖矿")
        self.assertAlmostEqual(_norm(plan)[1], 0.298, delta=0.01)
        return m, report

    def test_slots_are_tried_and_level_toast_moves_on(self) -> None:
        m, report = self._to_popup()
        plan = m.decide(_obs(*TEAM_POPUP))
        # Top row is taken (names beside the icons): first free slot is row 2, left.
        self.assertEqual(plan.target_label, "团队挖矿空位")
        self.assertEqual(tuple(round(v, 2) for v in _norm(plan)), (0.25, 0.59))
        self.assertTrue(m.guard.verify_click(_obs(*TEAM_POPUP), plan).allowed)
        seen = [_norm(plan)]
        for _ in range(3):
            plan = m.decide(_obs(*LEVEL_TOAST))
            self.assertEqual(plan.target_label, "团队挖矿空位")
            seen.append(_norm(plan))
        self.assertEqual(len(set(seen)), 4)
        plan = m.decide(_obs(*LEVEL_TOAST))
        self.assertEqual(plan.target_label, "关闭")
        self.assertTrue(m.guard.verify_click(_obs(*LEVEL_TOAST), plan).allowed)
        # Back on the list: the next project, not the same one.
        plan = m.decide(_obs(*TEAM_LIST))
        self.assertAlmostEqual(_norm(plan)[1], 0.472, delta=0.01)
        self.assertNotIn("已上阵一名角色", report.to_detailed_markdown())

    def test_name_in_the_slot_counts_as_placed(self) -> None:
        m, report = self._to_popup()
        m.decide(_obs(*TEAM_POPUP))  # clicks (0.251, 0.589)
        placed = TEAM_POPUP + (_box("zh667", 0.326, 0.590),)
        plan = m.decide(_obs(*placed))
        self.assertEqual(plan.target_label, "关闭")
        self.assertIn("团队挖矿「纵横拽阖」：已上阵一名角色", report.to_detailed_markdown())

    def test_popup_without_ocr_marks_after_a_slot_click(self) -> None:
        m, _ = self._to_popup()
        m.decide(_obs(*TEAM_POPUP))
        bare = tuple(b for b in TEAM_POPUP if b.text not in ("上阵额外奖励", "发布"))
        plan = m.decide(_obs(*bare))
        self.assertIn(plan.target_label, ("团队挖矿空位", "关闭"))
        self.assertNotAlmostEqual(_norm(plan)[0], 0.976, delta=0.05)  # not the home corner

    def test_page_left_on_team_tab_goes_back_to_personal_first(self) -> None:
        m, _ = _machine(claim_guild_mining=True, claim_guild_team_mining=True)
        plan = m.decide(_obs(*TEAM_LIST))
        self.assertEqual(plan.target_label, "个人")

    def test_member_profile_is_closed_and_slot_not_retried(self) -> None:
        m, _ = self._to_popup()
        first = _norm(m.decide(_obs(*TEAM_POPUP)))
        profile = (_box("×", 0.976, 0.048), _box("玩家资讯", 0.10, 0.10), _box("队伍情报", 0.30, 0.10),
                   _box("伺服器", 0.20, 0.30), _box("[区域46]S138", 0.40, 0.30))
        plan = m.decide(_obs(*profile))
        self.assertEqual(plan.target_label, "关闭")
        self.assertAlmostEqual(_norm(plan)[0], 0.976, delta=0.01)
        self.assertTrue(m.guard.verify_click(_obs(*profile), plan).allowed)
        plan = m.decide(_obs(*TEAM_POPUP))
        self.assertNotEqual(_norm(plan), first)

    def test_daily_limit_stops(self) -> None:
        m, report = self._to_popup()
        m.decide(_obs(*TEAM_POPUP))
        plan = m.decide(_obs(*(TEAM_POPUP + (_box("自身可上阵的团队挖矿数量已达上限。", 0.5, 0.408),))))
        self.assertEqual(plan.target_label, "关闭")
        self.assertIsNone(m.decide(_obs(*TEAM_LIST)))
        self.assertIn("次数已经用完", report.to_detailed_markdown())

    def test_all_rows_tried_ends_with_report(self) -> None:
        m, report = self._to_popup()
        # Open and exhaust each of the four rows, then the scrolled screen.
        frames = 0
        plan = m.decide(_obs(*LEVEL_TOAST))
        while plan is not None and frames < 200:
            frames += 1
            frame = TEAM_LIST if plan.target_label in ("关闭", "团队挖矿列表") else LEVEL_TOAST
            plan = m.decide(_obs(*frame))
        self.assertIsNone(plan)
        md = report.to_detailed_markdown()
        self.assertIn("都没有等级够的指定英雄", md)
        self.assertNotIn("还没做自动派遣", md)


class TeamMiningSwitchTest(unittest.TestCase):
    def test_team_switch_off_skips_the_team_tab(self) -> None:
        m, report = _machine(claim_guild_mining=True, claim_guild_team_mining=False)
        self.assertIsNone(m.decide(_px(_obs(*PERSONAL_DONE), buttons=((0.691, 0.952, False),))))
        self.assertNotIn("团队挖矿", report.to_detailed_markdown())


class ClaimPixelDetectorTest(unittest.TestCase):
    def _canvas(self) -> np.ndarray:
        a = np.zeros((640, 1136, 3), np.uint8)
        a[...] = (40, 50, 80)  # dark page background
        return a

    def test_lit_and_grey_buttons(self) -> None:
        a = self._canvas()
        a[150:180, 950:1060] = (240, 228, 150)  # bright yellow (measured 237,229,152)
        a[450:480, 950:1060] = (150, 147, 97)  # olive grey (measured 151,147,97)
        boxes = (_box("领取", 0.889, 0.258), _box("领取", 0.889, 0.727))
        got = extract_claim_buttons(a, Rect(0, 0, 1136, 640), boxes)
        self.assertEqual([lit for _, _, lit in got], [True, False])

    def test_badge_disc_found_and_large_orange_area_ignored(self) -> None:
        import cv2

        a = self._canvas()
        cv2.circle(a, (300, 200), 8, (240, 130, 100), -1)  # gift badge (~16 px)
        a[400:480, 500:620] = (240, 130, 100)  # orange artwork, far too big
        got = extract_reward_badges(a)
        self.assertEqual(len(got), 1)
        self.assertAlmostEqual(got[0][0], 300 / 1136, delta=0.005)

    def test_bigger_contribution_chest_badge_is_found(self) -> None:
        """Live 2026-12-14 贡献奖励 chests: 20 px badges with ~220 orange pixels (white gift inside)."""
        import cv2

        a = self._canvas()
        cv2.circle(a, (465, 313), 10, (241, 141, 102), -1)
        a[309:318, 461:470] = (255, 252, 247)  # the white gift symbol
        self.assertEqual(extract_reward_badges(a), ())  # too big for the everyday size
        got = extract_reward_badges(a, large=True)
        self.assertEqual(len(got), 1)
        self.assertAlmostEqual(got[0][0], 465 / 1136, delta=0.005)

    def test_badge_disc_position(self) -> None:
        import cv2

        a = self._canvas()
        cv2.circle(a, (300, 200), 8, (240, 130, 100), -1)
        got = extract_reward_badges(a)
        self.assertAlmostEqual(got[0][0], 300 / 1136, delta=0.005)
        self.assertAlmostEqual(got[0][1], 200 / 640, delta=0.005)


if __name__ == "__main__":
    unittest.main()


# Live 2026-12-15 好友 page (friend names left out): OCR read 一键领取 as 「键领取」.
FRIENDS = (
    _box("好友", 0.059, 0.033), _box("好友列表", 0.098, 0.122), _box("收到申请", 0.272, 0.122),
    _box("赠送", 0.845, 0.225), _box("领取", 0.951, 0.225), _box("已赠送", 0.845, 0.345),
    _box("领取", 0.951, 0.359), _box("我的好友（20/50）", 0.232, 0.925), _box("一键赠送", 0.780, 0.938),
    _box("键领取", 0.916, 0.938),
)


class FriendGiftsTest(unittest.TestCase):
    def test_both_one_touch_buttons_are_pressed_when_ocr_drops_a_character(self) -> None:
        m, report = _machine(claim_friend_gifts=True)
        plan = m.decide(_obs(*FRIENDS))
        self.assertAlmostEqual(_norm(plan)[0], 0.916, delta=0.01)  # 一键领取
        plan = m.decide(_obs(*FRIENDS))
        self.assertAlmostEqual(_norm(plan)[0], 0.780, delta=0.01)  # 一键赠送
        # After both presses: rows done read 已领取 / 已赠送; one friend still showing 赠送 gets
        # 一键赠送 pressed again (live: the first press right after the gift popups was lost).
        left = tuple(
            _box("已领取", b.norm_x, b.norm_y) if b.text == "领取"
            else _box("已赠送", b.norm_x, b.norm_y + 0.01) if b.text == "已赠送" else b
            for b in FRIENDS
        )
        plan = m.decide(_obs(*left))
        self.assertAlmostEqual(_norm(plan)[0], 0.780, delta=0.01)
        self.assertIn("再点一次", plan.reason)
        done = tuple(_box("已赠送", b.norm_x, b.norm_y) if b.text == "赠送" else b for b in left)
        m.decide(_obs(*done))
        self.assertIn("已点击好友「一键领取」「一键赠送」", report.to_detailed_markdown())


class ArenaAfterFightTest(unittest.TestCase):
    def test_list_loading_after_a_fight_is_waited_for_and_wins_chest_opened(self) -> None:
        """Live 2026-12-15: after the result the 竞技场 list showed its title and currencies only;
        the sub-mode ended there and the 每日奖励 chest of the win was left to the player."""
        from test_live_rewards import PVP_LIST, PVP_LOST

        m, _ = _arena(enable_pvp=True)
        self.assertEqual(m.decide(_obs(*PVP_LIST)).target_label, "挑战")
        m.decide(_obs(*PVP_LOST))  # counted, then left
        loading = (_box("竞技场", 0.071, 0.031), _box("58052+", 0.418, 0.031), _box("3650", 0.680, 0.031))
        for _ in range(2):
            self.assertEqual(m.decide(_obs(*loading)).kind.value, "wait")
        plan = m.decide(_px(_obs(*ARENA_PAGE), badges=((0.329, 0.860),)))
        self.assertEqual(plan.target_label, "每日奖励")


# Live 2026-12-15 11:51: 每日 list already claimed; then 每周 with a ready row.
TASK_TABS = (
    _box("任务", 0.062, 0.034), _box("每日", 0.135, 0.197), _box("每周", 0.135, 0.300),
    _box("征途指引", 0.136, 0.403), _box("主线", 0.136, 0.508), _box("公会", 0.135, 0.609),
)
DAILY_CLAIMED = TASK_TABS + (
    _box("8/9", 0.293, 0.170), _box("礼尚往来", 0.266, 0.302), _box("好友赠礼3次", 0.289, 0.361),
    _box("COMPLETE", 0.886, 0.358),
)
WEEKLY_READY = TASK_TABS + (
    _box("每周活跃", 0.270, 0.302), _box("完成每日任务", 0.300, 0.361), _box("领取", 0.889, 0.358),
)


class MissionTabOrderTest(unittest.TestCase):
    def test_tab_counts_only_once_its_list_shows_and_journey_guide_goes_last(self) -> None:
        m, report = _machine(claim_daily_weekly_missions=True)
        m.decide(_obs(*LIVE_LOBBY))
        journey_badge = dict(badges=((0.20, 0.38),))  # 征途指引 badged: it would hide the tabs below
        self.assertEqual(m.decide(_px(_obs(*DAILY_CLAIMED), **journey_badge)).target_label, "每日")
        self.assertEqual(m.decide(_px(_obs(*DAILY_CLAIMED), **journey_badge)).target_label, "每周")
        plan = m.decide(_px(_obs(*DAILY_CLAIMED), **journey_badge))  # still 每日's list
        self.assertEqual(plan.kind.value, "wait")
        self.assertIn("还没切过来", plan.reason)
        plan = m.decide(_px(_obs(*WEEKLY_READY), buttons=((0.889, 0.358, True),), **journey_badge))
        self.assertEqual(plan.target_label, "领取")
        self.assertIn("「每周」", plan.reason)

    def test_tab_that_does_not_open_is_clicked_once_more(self) -> None:
        """Live 2026-12-15: the 公会 click landed on a closing reward popup; 每周 stayed."""
        m, _ = _machine(claim_daily_weekly_missions=True)
        m.decide(_obs(*LIVE_LOBBY))
        m.decide(_obs(*DAILY_CLAIMED))  # 每日
        self.assertEqual(m.decide(_obs(*DAILY_CLAIMED)).target_label, "每周")
        for _ in range(2):
            self.assertEqual(m.decide(_obs(*DAILY_CLAIMED)).kind.value, "wait")
        plan = m.decide(_obs(*DAILY_CLAIMED))
        self.assertEqual(plan.target_label, "每周")
        self.assertIn("再点一次", plan.reason)
        for _ in range(2):
            self.assertEqual(m.decide(_obs(*DAILY_CLAIMED)).kind.value, "wait")
        self.assertEqual(m.decide(_obs(*DAILY_CLAIMED)).target_label, "公会")  # gives up on it after that

    def test_last_task_visit_comes_after_the_steps_that_finish_tasks(self) -> None:
        m, _ = _machine(
            claim_daily_weekly_missions=True, claim_friend_gifts=True, claim_guild_signin=True,
            claim_free_gift_pack=True, claim_ceremony_pass=True, claim_mail=True,
        )
        self.assertEqual([s.key for s in m._steps], ["missions", "friends", "guild", "free_gift", "ceremony", "mail"])
