from __future__ import annotations

import tkinter as tk
import unittest

from cherrytale_auto.adapters.windows_notifier import build_toast_xml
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
    load_universal_stage_catalog,
)
from cherrytale_auto.domain.arena_machine import ArenaStateMachine
from cherrytale_auto.domain.daily_models import (
    ArenaDailyConfig,
    BanquetIdleConfig,
    DailyRoutineConfig,
    ExecutionReport,
    MaterialFarmConfig,
    RelicFarmConfig,
    StageQueueItem,
)
from cherrytale_auto.domain.farming_machine import FarmingStateMachine
from cherrytale_auto.domain.rewards_machine import RewardsStateMachine
from cherrytale_auto.domain.state_machine import CrusadeStateMachine
from cherrytale_auto.ui.app import CherryTaleAutoApp


def _box(text: str, nx: float = 0.5, ny: float = 0.5, w: int = 120, h: int = 36) -> OcrBox:
    cx = int(1136 * nx)
    cy = int(640 * ny)
    rect = Rect(cx - w // 2, cy - h // 2, cx + w // 2, cy + h // 2)
    return OcrBox(
        text=text,
        confidence=0.98,
        bbox=rect,
        norm_x=nx,
        norm_y=ny,
        norm_rect=(rect.left / 1136, rect.top / 640, rect.right / 1136, rect.bottom / 640),
    )


def _obs(*boxes: OcrBox, ts: float = 100.0, conds: tuple[StarConditionItem, ...] = ()) -> FrameObservation:
    return FrameObservation.from_boxes(
        timestamp=ts,
        image_width=1136,
        image_height=640,
        ocr_boxes=boxes,
        star_conditions=conds,
        frame_hash=f"h_{len(boxes)}_{ts}",
    )


class TestUniversalCatalogAndSafetyExtensions(unittest.TestCase):
    def setUp(self) -> None:
        self.rules = load_crusade_rules()
        self.guard = DiamondSafetyGuard(self.rules.safety)
        self.uni = load_universal_stage_catalog()

    def test_universal_catalog_covers_all_seven_systems_and_search(self) -> None:
        sys_keys = [s.system_key for s in self.uni.list_systems()]
        self.assertEqual(
            sys_keys,
            ["crusade", "material", "advent", "challenge", "grandline", "memory", "purify"],
        )
        self.assertGreaterEqual(len(self.uni.areas), 280)

        # Material stage uses 0 sweep tickets; Relic uses sweep tickets; Tactics disables sweep
        guard_mat = self.uni.find_area_by_name("镇守挑战", system_key="material")
        self.assertIsNotNone(guard_mat)
        assert guard_mat is not None
        self.assertTrue(guard_mat.supports_sweep)
        self.assertFalse(guard_mat.uses_sweep_ticket)

        fire_relic = self.uni.find_area_by_name("火之遗迹(物理)", system_key="advent")
        self.assertIsNotNone(fire_relic)
        assert fire_relic is not None
        self.assertTrue(fire_relic.supports_sweep)
        self.assertTrue(fire_relic.uses_sweep_ticket)

        crystal = self.uni.find_area_by_name("水晶灵脉(火)", system_key="advent")
        self.assertIsNotNone(crystal)
        assert crystal is not None
        self.assertFalse(crystal.supports_sweep)

        # Fuzzy search across multiple categories
        self.assertTrue(any("火之遗迹" in h.area.name for h in self.uni.search("火遗迹")))
        self.assertTrue(any("桃乐丝" in h.area.name for h in self.uni.search("桃乐丝")))
        self.assertTrue(any("火山试炼" in h.area.name for h in self.uni.search("火山")))
        self.assertTrue(any("4-6" in h.area.code for h in self.uni.search("4-6")))

    def test_banquet_invite_optional_switch_and_guild_donate_guard(self) -> None:
        inv_box = _box("一键邀请", 0.65, 0.72)
        obs_banquet = _obs(_box("宴席", 0.12, 0.06), inv_box, _box("31钻石", 0.65, 0.76))

        # Blocked by default when allow_banquet_invite=False
        blocked_plan = ActionPlan(
            kind=ActionKind.CLICK,
            state=ScreenState.BANQUET_IDLE,
            reason="try invite",
            target_px=inv_box.bbox.center,
            target_label="一键邀请",
            allow_banquet_invite=False,
        )
        self.assertFalse(self.guard.verify_click(obs_banquet, blocked_plan).allowed)

        # Allowed ONLY when user explicitly opted into allow_banquet_invite=True
        allowed_plan = ActionPlan(
            kind=ActionKind.CLICK,
            state=ScreenState.BANQUET_IDLE,
            reason="opt-in invite",
            target_px=inv_box.bbox.center,
            target_label="一键邀请",
            allow_banquet_invite=True,
        )
        self.assertTrue(self.guard.verify_click(obs_banquet, allowed_plan).allowed)

        # Guild donation: 初级捐献 (5000 gold) allowed, 中级捐献 (50 diamonds) & 高级捐献 (200 diamonds) blocked!
        b_gold = _box("初级捐献", 0.25, 0.55)
        b_mid = _box("中级捐献", 0.50, 0.55)
        b_high = _box("高级捐献", 0.78, 0.55)
        obs_guild = _obs(_box("公会捐献", 0.50, 0.16), b_gold, b_mid, b_high)

        p_gold = ActionPlan(
            kind=ActionKind.CLICK,
            state=ScreenState.DAILY_REWARDS,
            reason="gold donate",
            target_px=b_gold.bbox.center,
            target_label="初级捐献",
        )
        self.assertTrue(self.guard.verify_click(obs_guild, p_gold).allowed)

        for bad_b, lbl in ((b_mid, "中级捐献"), (b_high, "高级捐献")):
            p_bad = ActionPlan(
                kind=ActionKind.CLICK,
                state=ScreenState.DAILY_REWARDS,
                reason="diamond donate",
                target_px=bad_b.bbox.center,
                target_label=lbl,
            )
            self.assertFalse(self.guard.verify_click(obs_guild, p_bad).allowed)


class TestRewardsFarmingAndArenaMachines(unittest.TestCase):
    def setUp(self) -> None:
        self.rules = load_crusade_rules()
        self.guard = DiamondSafetyGuard(self.rules.safety)

    def test_banquet_solo_vs_opt_in_invite_flow(self) -> None:
        obs = _obs(_box("宴席", 0.12, 0.06), _box("一键邀请", 0.42, 0.75), _box("免费开动", 0.68, 0.75))

        # 1. Default solo (0 diamonds): directly clicks 免费开动
        rep1 = ExecutionReport()
        cfg1 = RunConfig(
            daily=DailyRoutineConfig(
                banquet_idle=BanquetIdleConfig(
                    eat_banquet=True,
                    allow_banquet_diamond_invite=False,
                    claim_training_dummy=False,
                    claim_grandline_supply=False,
                    claim_top_pvp_orb=False,
                )
            )
        )
        m1 = RewardsStateMachine(cfg1, self.guard, "banquet_idle", rep1)
        plan1 = m1.decide(obs)
        assert plan1 is not None
        self.assertEqual(plan1.target_label, "免费开动")
        self.assertFalse(plan1.allow_banquet_invite)

        # 2. Explicit opt-in invite: clicks 一键邀请 first, then 免费开动
        rep2 = ExecutionReport()
        cfg2 = RunConfig(
            daily=DailyRoutineConfig(
                banquet_idle=BanquetIdleConfig(
                    eat_banquet=True,
                    allow_banquet_diamond_invite=True,
                    claim_training_dummy=False,
                    claim_grandline_supply=False,
                    claim_top_pvp_orb=False,
                )
            )
        )
        m2 = RewardsStateMachine(cfg2, self.guard, "banquet_idle", rep2)
        p_inv = m2.decide(obs)
        assert p_inv is not None
        self.assertEqual(p_inv.target_label, "一键邀请")
        self.assertTrue(p_inv.allow_banquet_invite)
        p_eat = m2.decide(obs)
        assert p_eat is not None
        self.assertEqual(p_eat.target_label, "免费开动")

    def test_relic_farming_sweep_and_no_ticket_skip_vs_manual(self) -> None:
        rep = ExecutionReport()
        cfg = RunConfig(
            daily=DailyRoutineConfig(
                relic=RelicFarmConfig(
                    selected_areas=["火之遗迹(物理)"],
                    count_per_area=5,
                    strategy="sweep_three_star",
                    on_no_sweep_ticket="skip",
                )
            )
        )
        combat = CrusadeStateMachine(self.rules, cfg)
        fm = FarmingStateMachine(cfg, self.guard, combat, "relic", rep)

        # Inside stage detail with 扫荡五次 button -> clicks 扫荡五次
        obs_detail = _obs(_box("火之遗迹(物理)", 0.25, 0.12), _box("扫荡五次", 0.55, 0.82), _box("战斗准备", 0.80, 0.82))
        p_sw = fm.decide(obs_detail)
        assert p_sw is not None
        self.assertEqual(p_sw.target_label, "扫荡五次")

        # Out of sweep tickets -> skips cleanly and records reason in ExecutionReport!
        obs_no_ticket = _obs(_box("扫荡所需道具不足，无法进行扫荡。", 0.50, 0.50))
        _ = fm.decide(obs_no_ticket)
        self.assertTrue(fm.is_finished)
        self.assertTrue(any("扫荡券不足" in s for s in rep.all_skipped_or_failed))

        # fight_highest when stage has unachieved star condition -> enters 战斗准备 instead of 扫荡!
        rep2 = ExecutionReport()
        cfg2 = RunConfig(
            daily=DailyRoutineConfig(
                material=MaterialFarmConfig(
                    selected_areas=["镇守挑战"],
                    count_per_area=3,
                    strategy="fight_highest",
                )
            )
        )
        fm2 = FarmingStateMachine(cfg2, self.guard, CrusadeStateMachine(self.rules, cfg2), "material", rep2)
        unmet = (StarConditionItem("队伍中有火系英雄", achieved=False, bbox=Rect(700, 200, 900, 230)),)
        obs_unmet = _obs(
            _box("镇守挑战4", 0.25, 0.12),
            _box("扫荡", 0.50, 0.82),
            _box("战斗准备", 0.80, 0.82),
            conds=unmet,
        )
        p_fight = fm2.decide(obs_unmet)
        assert p_fight is not None
        self.assertEqual(p_fight.target_label, "战斗准备")

    def test_arena_weak_picking_refresh_and_optimal_lowest_fallback(self) -> None:
        rep = ExecutionReport()
        cfg = RunConfig(
            daily=DailyRoutineConfig(
                arena=ArenaDailyConfig(
                    enable_yimo=False,
                    enable_pvp=True,
                    enable_wudou=False,
                    max_refresh_times=2,
                    on_all_opponents_stronger="fight_lowest",
                )
            )
        )
        am = ArenaStateMachine(cfg, self.guard, rep)

        # Case 1: One opponent (142,000) is weaker than player (180,000), another (160,000) also weaker -> picks 142,000!
        obs_weaker = _obs(
            _box("竞技场", 0.12, 0.06),
            _box("攻队战力: 180,000", 0.20, 0.28),
            _box("(3/5)免费次数", 0.20, 0.76),
            _box("战力: 250,000", 0.58, 0.30),
            _box("挑战", 0.86, 0.30),
            _box("战力: 142,000", 0.58, 0.52),
            _box("挑战", 0.86, 0.52),
            _box("战力: 160,000", 0.58, 0.74),
            _box("挑战", 0.86, 0.74),
            _box("刷新", 0.88, 0.16),
        )
        p1 = am.decide(obs_weaker)
        assert p1 is not None
        self.assertIn("142,000", p1.reason)
        # Click lands on row 2's 挑战 button (y ~ 0.52 * 640 = 332)
        assert p1.target_px is not None
        self.assertAlmostEqual(p1.target_px[1], int(640 * 0.52), delta=15)

        # Case 2: All opponents stronger -> refreshes twice, then picks lowest opponent (198,000)!
        obs_all_stronger = _obs(
            _box("竞技场", 0.12, 0.06),
            _box("攻队战力: 180,000", 0.20, 0.28),
            _box("(2/5)免费次数", 0.20, 0.76),
            _box("战力: 260,000", 0.58, 0.30),
            _box("挑战", 0.86, 0.30),
            _box("战力: 198,000", 0.58, 0.52),
            _box("挑战", 0.86, 0.52),
            _box("战力: 310,000", 0.58, 0.74),
            _box("挑战", 0.86, 0.74),
            _box("刷新", 0.88, 0.16),
        )
        r1 = am.decide(obs_all_stronger)
        r2 = am.decide(obs_all_stronger)
        assert r1 is not None and r2 is not None
        self.assertEqual(r1.target_label, "刷新")
        self.assertEqual(r2.target_label, "刷新")

        # 3rd decision after 2 refreshes -> challenges lowest opponent (198,000)!
        fallback = am.decide(obs_all_stronger)
        assert fallback is not None
        self.assertIn("198,000", fallback.reason)

    def test_report_markdown_toast_xml_and_suite_coordinator(self) -> None:
        rep = ExecutionReport(headline_status="任务已完成", stop_reason_zh="全部勾选任务执行完毕", elapsed_sec=135)
        rep.record_task("banquet_idle", status="completed", action="免费享用宴席", reward="120体力")
        rep.record_task("relic", status="skipped", skip_reason="火之遗迹(物理)：扫荡券不足")

        title, body = rep.to_toast_payload()
        self.assertIn("2 分 15 秒", title)
        self.assertIn("扫荡券不足", body)
        xml = build_toast_xml(title, body)
        self.assertIn("<toast", xml)
        self.assertIn("ToastGeneric", xml)

        md = rep.to_detailed_markdown()
        self.assertIn("一、✅ 已完成事项清单", md)
        self.assertIn("二、🎁 获得与领取奖励汇总", md)
        self.assertIn("三、⏭️ 未做 / 跳过 / 失败项及原因", md)

        # Multi-task suite coordinator finishes cleanly when tasks have 0 sub-items
        cfg = RunConfig(
            daily=DailyRoutineConfig(
                enabled_tasks=["material"],
                material=MaterialFarmConfig(selected_areas=[]),
            )
        )
        suite = DailySuiteStateMachine(self.rules, cfg)
        end_plan = suite.decide(_obs(_box("冒险", 0.86, 0.84), _box("任务", 0.20, 0.88), _box("竞技", 0.55, 0.84)))
        self.assertEqual(end_plan.kind, ActionKind.STOP)
        self.assertEqual(end_plan.stop_reason, StopReason.ALL_TASKS_DONE)

    def test_five_tabs_daily_gears_and_progressive_stage_selector_ui(self) -> None:
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"Tk display unavailable: {exc}")
            return

        root.withdraw()
        try:
            app = CherryTaleAutoApp(root, auto_poll=False)
            root.update_idletasks()

            for tab_k in ("selector", "catalog", "toolbox", "settings", "queue"):
                app.switch_tab(tab_k)
                root.update_idletasks()

            for gear_k in (
                "wakeup",
                "banquet_idle",
                "material",
                "relic",
                "arena",
                "crusade",
                "universal_stages",
                "awards",
                "guard",
                "post",
            ):
                app.select_task_gear(gear_k)
                root.update_idletasks()

            # Test Universal Stage Selector search -> auto-fill -> add to queue
            sel = app.selector_panel
            sel.var_search.set("火遗迹")
            sel._on_search_typed()
            self.assertGreater(sel._search_listbox.size(), 0)
            sel._search_listbox.selection_set(0)
            sel._on_pick_search_hit()
            item = sel.build_current_item()
            self.assertIsNotNone(item)
            assert item is not None
            self.assertIn("火之遗迹", item.area_name)
            sel._add_current_to_queue()
            self.assertEqual(len(sel.get_queue_items()), 1)
            self.assertTrue(app.var_task_universal.get())

            cfg = app._parse_config(dry_run=True)
            self.assertEqual(len(cfg.daily.universal_queue), 1)
            self.assertFalse(cfg.daily.banquet_idle.allow_banquet_diamond_invite)
            self.assertEqual(cfg.daily.arena.on_all_opponents_stronger, "fight_lowest")
            self.assertEqual(cfg.daily.relic.on_no_sweep_ticket, "skip")
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
