from __future__ import annotations

import unittest

from cherrytale_auto.domain import (
    ActionPlan,
    ActionKind,
    CrusadeStateMachine,
    FrameObservation,
    HeroCardSlot,
    OcrBox,
    Rect,
    RunConfig,
    ScreenState,
    StarConditionItem,
    StopReason,
    load_crusade_rules,
)


def box(text: str, x: int, y: int, w: int = 120, h: int = 40) -> OcrBox:
    r = Rect(x, y, x + w, y + h)
    cx, cy = r.center
    return OcrBox(
        text=text,
        confidence=0.95,
        bbox=r,
        norm_x=cx / 1136,
        norm_y=cy / 640,
        norm_rect=(r.left / 1136, r.top / 640, r.right / 1136, r.bottom / 640),
    )


def obs(
    boxes: list[OcrBox],
    *,
    ts: float,
    h: str,
    stars: tuple[StarConditionItem, ...] = (),
    cards: tuple[HeroCardSlot, ...] = (),
    chest_px: tuple[int, int] | None = None,
    story_skip_px: tuple[int, int] | None = None,
) -> FrameObservation:
    return FrameObservation.from_boxes(
        timestamp=ts,
        image_width=1136,
        image_height=640,
        ocr_boxes=boxes,
        frame_hash=h,
        star_conditions=stars,
        hero_cards=cards,
        claimable_star_chest_px=chest_px,
        story_skip_icon_px=story_skip_px,
    )


class TestCrusadeStateMachine(unittest.TestCase):
    def setUp(self) -> None:
        self.rules = load_crusade_rules()

    def test_full_crusade_progression_and_max_stages_stop(self) -> None:
        sm = CrusadeStateMachine(self.rules, RunConfig(max_stages=2))

        # 1. Home -> 冒险 (while ignoring '冒险成就')
        p1 = sm.decide(obs([box("冒险成就", 100, 100), box("冒险", 880, 500)], ts=1.0, h="f1"))
        self.assertEqual(p1.state, ScreenState.ADVENTURE_ENTRY)
        self.assertEqual(p1.kind, ActionKind.CLICK)
        self.assertEqual(p1.target_label, "冒险")

        # 2. Adventure -> 讨伐
        p2 = sm.decide(obs([box("讨伐", 300, 300)], ts=3.0, h="f2"))
        self.assertEqual(p2.state, ScreenState.CRUSADE_ENTRY)
        self.assertEqual(p2.target_label, "讨伐")

        # 3. Stage prep -> 开始战斗 (ignoring '已挑战')
        p3 = sm.decide(obs([box("已挑战", 200, 200), box("开始战斗", 860, 540)], ts=5.0, h="f3"))
        self.assertEqual(p3.state, ScreenState.STAGE_PREP)
        self.assertEqual(p3.target_label, "开始战斗")

        # 4. Story skip
        p4 = sm.decide(obs([box("跳过", 1000, 40)], ts=7.0, h="f4"))
        self.assertEqual(p4.state, ScreenState.STORY_SKIP)
        self.assertEqual(p4.kind, ActionKind.CLICK)

        # 5. Battle active -> wait
        p5 = sm.decide(obs([box("自动战斗中无法操作", 480, 560)], ts=10.0, h="f5"))
        self.assertEqual(p5.state, ScreenState.BATTLE_ACTIVE)
        self.assertEqual(p5.kind, ActionKind.WAIT)

        # 6. Victory screen (2 ticks on same victory screen must count only ONCE)
        p6 = sm.decide(obs([box("胜利", 500, 120), box("下一关", 850, 540)], ts=25.0, h="f6"))
        self.assertEqual(p6.state, ScreenState.BATTLE_VICTORY)
        self.assertEqual(p6.kind, ActionKind.CLICK)
        self.assertEqual(sm.stats.stages_cleared, 1)

        p6b = sm.decide(obs([box("胜利", 500, 120), box("下一关", 850, 540)], ts=26.5, h="f6b"))
        self.assertEqual(sm.stats.stages_cleared, 1)
        self.assertEqual(p6b.kind, ActionKind.CLICK)

        # 7. Next battle -> 2nd victory triggers max_stages=2 stop
        sm.decide(obs([box("自动战斗中无法操作", 480, 560)], ts=30.0, h="f7"))
        p8 = sm.decide(obs([box("胜利", 500, 120), box("下一关", 850, 540)], ts=45.0, h="f8"))
        self.assertEqual(p8.kind, ActionKind.STOP)
        self.assertEqual(p8.stop_reason, StopReason.MAX_STAGES_REACHED)
        self.assertEqual(sm.stats.stages_cleared, 2)

    def test_chapter_end_stops_instead_of_clicking_next(self) -> None:
        sm = CrusadeStateMachine(self.rules, RunConfig())
        p = sm.decide(obs([box("胜利", 500, 120), box("无下一关", 850, 540)], ts=10.0, h="end"))
        self.assertEqual(p.kind, ActionKind.STOP)
        self.assertEqual(p.stop_reason, StopReason.CHAPTER_END)

    def test_defeat_threshold_retries_once_then_stops(self) -> None:
        sm = CrusadeStateMachine(self.rules, RunConfig(max_consecutive_defeats=2))
        # First defeat -> retry
        p1 = sm.decide(obs([box("失败了？", 480, 180), box("重新挑战", 720, 520)], ts=10.0, h="d1"))
        self.assertEqual(p1.kind, ActionKind.CLICK)
        self.assertEqual(p1.target_label, "重新挑战")
        self.assertEqual(sm.stats.consecutive_defeats, 1)

        # Transition into battle, then defeat again -> hits threshold 2 -> STOP
        sm.decide(obs([box("准备自动战斗", 480, 560)], ts=15.0, h="b2"))
        p2 = sm.decide(obs([box("失败了？", 480, 180), box("重新挑战", 720, 520)], ts=30.0, h="d2"))
        self.assertEqual(p2.kind, ActionKind.STOP)
        self.assertEqual(p2.stop_reason, StopReason.DEFEAT_LIMIT)
        self.assertEqual(sm.stats.consecutive_defeats, 2)

    def test_disconnect_reconnects_up_to_limit(self) -> None:
        sm = CrusadeStateMachine(self.rules, RunConfig(max_reconnects=2))
        for i in range(2):
            p = sm.decide(
                obs(
                    [box("目前网路不稳断线了，请按「确认」重新连线。", 320, 260), box("确认", 520, 420)],
                    ts=10.0 + i * 5,
                    h=f"dc{i}",
                )
            )
            self.assertEqual(p.kind, ActionKind.CLICK)
            self.assertEqual(p.state, ScreenState.DISCONNECT_MODAL)

        p3 = sm.decide(
            obs(
                [box("目前网路不稳断线了，请按「确认」重新连线。", 320, 260), box("确认", 520, 420)],
                ts=25.0,
                h="dc3",
            )
        )
        self.assertEqual(p3.kind, ActionKind.STOP)
        self.assertEqual(p3.stop_reason, StopReason.RECONNECT_LIMIT)

    def test_promo_popup_closes_safely_or_stops_when_no_close_button(self) -> None:
        sm = CrusadeStateMachine(self.rules, RunConfig())
        p1 = sm.decide(obs([box("推荐礼包", 460, 150), box("关闭", 900, 110)], ts=1.0, h="p1"))
        self.assertEqual(p1.kind, ActionKind.CLICK)
        self.assertTrue(p1.allow_on_promo_dismiss)
        self.assertEqual(p1.target_label, "关闭")

        p2 = sm.decide(obs([box("推荐礼包", 460, 150), box("立即前往", 520, 480)], ts=5.0, h="p2"))
        self.assertEqual(p2.kind, ActionKind.STOP)
        self.assertEqual(p2.stop_reason, StopReason.DIAMOND_GUARD)

    def test_stuck_timeout_catches_unresponsive_clicks(self) -> None:
        sm = CrusadeStateMachine(self.rules, RunConfig(stuck_timeout_sec=20.0))
        same_boxes = [box("开始战斗", 860, 540)]
        p1 = sm.decide(obs(same_boxes, ts=0.0, h="frozen"))
        self.assertEqual(p1.kind, ActionKind.CLICK)

        p2 = sm.decide(obs(same_boxes, ts=10.0, h="frozen"))
        self.assertNotEqual(p2.kind, ActionKind.STOP)  # (a start tap is retried only after 15 s)

        # At 21s with identical frozen frame hash & state -> stop safely!
        p3 = sm.decide(obs(same_boxes, ts=21.0, h="frozen"))
        self.assertEqual(p3.kind, ActionKind.STOP)
        self.assertEqual(p3.stop_reason, StopReason.STUCK_TIMEOUT)

    def test_battle_active_allows_long_combat_without_false_stuck_stop(self) -> None:
        sm = CrusadeStateMachine(self.rules, RunConfig(stuck_timeout_sec=30.0))
        p1 = sm.decide(obs([box("自动战斗中无法操作", 480, 560)], ts=0.0, h="b1"))
        self.assertEqual(p1.kind, ActionKind.WAIT)
        # 60s later in active battle (even if hash stays similar) must NOT false-stop (<180s)
        p2 = sm.decide(obs([box("自动战斗中无法操作", 480, 560)], ts=60.0, h="b1"))
        self.assertEqual(p2.kind, ActionKind.WAIT)

    def test_adventure_map_clicks_crusade_not_challenge_mode_and_ignores_back_header(self) -> None:
        # Regression test for Live Run #2: Adventure map has `< 冒险`, `讨伐`, `挑战关卡`, `素材关卡`, `辉煌航迹`
        sm = CrusadeStateMachine(self.rules, RunConfig())
        p = sm.decide(
            obs(
                [
                    box("冒险", 45, 16, 70, 32),  # top-left `< 冒险` back button
                    box("挑战关卡", 520, 210, 110, 34),
                    box("讨伐", 210, 320, 90, 34),
                    box("素材关卡", 510, 500, 110, 34),
                    box("辉煌航迹", 790, 410, 110, 34),
                ],
                ts=1.0,
                h="adv_map",
            )
        )
        self.assertEqual(p.state, ScreenState.CRUSADE_ENTRY)
        self.assertEqual(p.kind, ActionKind.CLICK)
        self.assertEqual(p.target_label, "讨伐")

    def test_wrong_subpage_challenge_mode_clicks_top_left_back_to_recover(self) -> None:
        # Regression test for Live Run #2 tick_0012 (`< 挑战关卡`)
        sm = CrusadeStateMachine(self.rules, RunConfig())
        back_header = box("挑战关卡", 42, 16, 110, 32)
        p = sm.decide(
            obs(
                [
                    back_header,
                    box("战术教学", 210, 180, 110, 30),
                    box("通关奖励", 780, 110, 110, 30),
                ],
                ts=2.0,
                h="wrong_challenge",
            )
        )
        self.assertEqual(p.state, ScreenState.WRONG_SUBPAGE)
        self.assertEqual(p.kind, ActionKind.CLICK)
        self.assertEqual(p.target_px, back_header.bbox.center)

    def test_decompiled_crusade_map_ignores_storybox_new_and_picks_stage_list_new(self) -> None:
        sm = CrusadeStateMachine(self.rules, RunConfig())
        # `< 讨伐` at top-left, StoryBox `New` at x=850 (norm_x=0.748), stage row `New` at x=919 (norm_x=0.809)
        p = sm.decide(
            obs(
                [
                    box("讨伐", 42, 16, 70, 32),
                    box("启程献礼", 90, 205, 90, 32),
                    box("最新进度", 95, 552, 110, 34),
                    box("每日限量", 965, 110, 90, 28),
                    box("通关奖励", 1045, 110, 90, 28),
                    box("New", 827, 391, 46, 24),  # StoryBox New (norm_x = 850/1136 = 0.748) -> IGNORE!
                    box("解锁", 755, 478, 80, 32),
                    box("New", 896, 290, 46, 24),  # Stage row New (norm_x = 919/1136 = 0.809) -> PICK!
                ],
                ts=5.0,
                h="crusade_map_1",
            )
        )
        self.assertEqual(p.state, ScreenState.CRUSADE_MAP)
        self.assertEqual(p.kind, ActionKind.CLICK)
        assert p.target_px is not None
        # Target X is stage column 0.85 * 1136 = 966, Y is slightly below stage New badge (~302 + 27 = 329)
        self.assertAlmostEqual(p.target_px[0], 966, delta=5)
        self.assertAlmostEqual(p.target_px[1], 329, delta=8)
        self.assertTrue(sm.guard.verify_click(obs([box("解锁", 755, 478, 80, 32)], ts=5.0, h="c"), p).allowed)

    def test_decompiled_crusade_map_clicks_latest_progress_then_frontier_stage(self) -> None:
        sm = CrusadeStateMachine(self.rules, RunConfig())
        latest_box = box("最新进度", 95, 552, 110, 34)
        map_boxes = [
            box("讨伐", 42, 16, 70, 32),
            latest_box,
            box("每日限量", 965, 110, 90, 28),
            box("1", 916, 180, 24, 24),
            box("2", 916, 265, 24, 24),
            box("Lv.45", 904, 355, 50, 22),
        ]
        # Visit tick 1 (no New badge): clicks `最新进度` first
        p1 = sm.decide(obs(map_boxes, ts=1.0, h="cm_a"))
        self.assertEqual(p1.state, ScreenState.CRUSADE_MAP)
        self.assertEqual(p1.target_label, "最新进度")
        self.assertEqual(p1.target_px, latest_box.bbox.center)

        # Visit tick 2: picks unlocked stage ("1" first when skipping 3-star stages so `< 关卡` scans 1->2 cleanly)
        p2 = sm.decide(obs(map_boxes, ts=2.5, h="cm_b"))
        self.assertEqual(p2.state, ScreenState.CRUSADE_MAP)
        assert p2.target_px is not None
        self.assertAlmostEqual(p2.target_px[0], 966, delta=5)
        self.assertAlmostEqual(p2.target_px[1], 192, delta=5)

    def test_decompiled_team_prep_story_icon_skip_and_sprite_battle_results(self) -> None:
        sm = CrusadeStateMachine(self.rules, RunConfig())

        # 1. Fight_team_Anime uses `战斗开始` (not just `开始战斗`)
        start_box = box("战斗开始", 913, 550, 94, 48)
        p_prep = sm.decide(obs([box("队伍总战斗力", 110, 25), start_box], ts=1.0, h="prep"))
        self.assertEqual(p_prep.state, ScreenState.STAGE_PREP)
        self.assertEqual(p_prep.target_label, "战斗开始")

        # 2. Story_PerfromUI icon-only skip anchored from `OFF` in bottom-right BtnGroup
        off_box = box("OFF", 787, 498, 51, 27)  # center=(812, 511), norm=(0.715, 0.798)
        p_story = sm.decide(obs([box("樱境少女", 120, 495), off_box], ts=3.0, h="story_ui"))
        self.assertEqual(p_story.state, ScreenState.STORY_SKIP)
        self.assertEqual(p_story.kind, ActionKind.CLICK)
        assert p_story.target_px is not None
        # 812 + 0.206 * 1136 = 1046, y = 511
        self.assertAlmostEqual(p_story.target_px[0], 1046, delta=4)
        self.assertEqual(p_story.target_px[1], off_box.bbox.center[1])

        # 2b. Main-story dialogue where `Title_Story (OFF/ON)` is hidden at runtime and ONLY 1 subtitle
        # line + the visual green `⏩` icon (`story_skip_icon_px=(1046, 511)`) are present!
        p_main_story = sm.decide(
            obs(
                [box("将那娇小的身躯挺起，加百列自鸣得意地等待着", 90, 560, 820, 32)],
                ts=3.5,
                h="main_story_no_off",
                story_skip_px=(1046, 511),
            )
        )
        self.assertEqual(p_main_story.state, ScreenState.STORY_SKIP)
        self.assertEqual(p_main_story.kind, ActionKind.CLICK)
        self.assertEqual(p_main_story.target_label, "剧情快进跳过(⏩)")
        self.assertEqual(p_main_story.target_px, (1046, 511))
        confirm_box = box("确认", 680, 380, 106, 32)
        p_confirm = sm.decide(
            obs([box("取消", 340, 380), box("观看剧情", 510, 380), confirm_box], ts=4.5, h="story_dlg")
        )
        self.assertEqual(p_confirm.state, ScreenState.STORY_SKIP)
        self.assertEqual(p_confirm.target_px, confirm_box.bbox.center)

        # 4. Battle_Main detected via HUD `Stage 1` or `Auto`
        p_bat = sm.decide(obs([box("Stage 1", 120, 24, 90, 28), box("Auto", 48, 535, 64, 30)], ts=7.0, h="bat"))
        self.assertEqual(p_bat.state, ScreenState.BATTLE_ACTIVE)
        self.assertEqual(p_bat.kind, ActionKind.WAIT)

        # 5. BattleResult_Main detected via `获得经验` / `获得道具` + `下一关` (even without `"胜利"` text!)
        next_box = box("下一关", 920, 560, 111, 31)
        p_vic = sm.decide(
            obs([box("获得经验", 180, 210), box("获得道具", 680, 280), next_box], ts=20.0, h="vic")
        )
        self.assertEqual(p_vic.state, ScreenState.BATTLE_VICTORY)
        self.assertEqual(p_vic.target_px, next_box.bbox.center)
        self.assertEqual(sm.stats.stages_cleared, 1)

        # 6. BattleFail_Main detected via `STATS` + `Redo` + `EXIT` (without `"失败"` text!)
        redo_box = box("Redo", 420, 575, 66, 40)
        p_fail = sm.decide(
            obs(
                [box("STATS", 340, 575, 66, 40), redo_box, box("EXIT", 500, 575, 66, 40)],
                ts=35.0,
                h="fail",
            )
        )
        self.assertEqual(p_fail.state, ScreenState.BATTLE_DEFEAT)
        self.assertEqual(p_fail.target_px, redo_box.bbox.center)

    def test_crusade_part_select_auto_and_explicit_part_and_dropdown_exclusion(self) -> None:
        # 1. Auto mode picks 第一部 when 第一部 is < 100% (e.g. 4-1 意外的待遇 0%)
        sm_auto = CrusadeStateMachine(self.rules, RunConfig(crusade_part="auto"))
        part1 = box("第一部", 350, 122, 60, 24)  # norm_x=0.335, norm_y=0.209
        part2 = box("第二部", 730, 121, 60, 24)  # norm_x=0.669, norm_y=0.208
        popup_boxes = [
            part1,
            part2,
            box("4-1意外的待遇", 326, 464, 103, 18),
            box("0%", 460, 490, 30, 21),
            box("1-1「通道」", 714, 463, 80, 19),
            box("%0", 842, 492, 28, 18),
            box("点击任一空白处关闭", 487, 607, 166, 23),
        ]
        p1 = sm_auto.decide(obs(popup_boxes, ts=1.0, h="part_popup_1"))
        self.assertEqual(p1.state, ScreenState.CRUSADE_PART_SELECT)
        self.assertEqual(p1.kind, ActionKind.CLICK)
        self.assertEqual(p1.target_label, "第一部")
        assert p1.target_px is not None
        self.assertEqual(p1.target_px[0], part1.bbox.center[0])
        self.assertGreater(p1.target_px[1], part1.bbox.center[1] + 80)

        # 2. Auto mode advances to 第二部 when 第一部 shows 100%
        popup_100 = [
            part1,
            part2,
            box("100%", 450, 490, 45, 21),
            box("0%", 842, 492, 30, 18),
            box("点击任一空白处关闭", 487, 607, 166, 23),
        ]
        p2 = sm_auto.decide(obs(popup_100, ts=2.0, h="part_popup_2"))
        self.assertEqual(p2.state, ScreenState.CRUSADE_PART_SELECT)
        self.assertEqual(p2.target_label, "第二部")

        # 3. Explicit part2 config picks 第二部 even when 第一部 is 0%
        sm_p2 = CrusadeStateMachine(self.rules, RunConfig(crusade_part="part2"))
        p3 = sm_p2.decide(obs(popup_boxes, ts=3.0, h="part_popup_3"))
        self.assertEqual(p3.state, ScreenState.CRUSADE_PART_SELECT)
        self.assertEqual(p3.target_label, "第二部")

        # 4. Left-edge Part switcher dropdown (`norm_x=0.043`) on Level_return_Main_new is NOT mistaken for popup
        p_map = sm_auto.decide(
            obs(
                [
                    box("第一部", 18, 122, 60, 24),  # left-edge dropdown x=48 -> norm_x=0.042
                    box("最新进度", 95, 552, 110, 34),
                    box("每日限量", 965, 110, 90, 28),
                    box("New", 896, 290, 46, 24),
                ],
                ts=4.0,
                h="map_not_popup",
            )
        )
        self.assertEqual(p_map.state, ScreenState.CRUSADE_MAP)

    def test_stage_detail_3star_skip_locked_back_and_ready_battle(self) -> None:
        sm = CrusadeStateMachine(self.rules, RunConfig())
        back_box = box("关卡", 30, 12, 66, 26)
        ready_box = box("战斗准备", 965, 502, 92, 32)

        # 1. Locked `< 关卡` (`关卡未解锁需冒险团达到22级`) -> backs out immediately
        p_lock = sm.decide(
            obs(
                [
                    back_box,
                    box("4-1意外的待遇关卡1", 740, 110, 150, 22),
                    box("星等条件", 525, 135, 90, 22),
                    box("关卡未解锁需冒险团达到22级", 570, 505, 220, 24),
                ],
                ts=1.0,
                h="sd_lock",
            )
        )
        self.assertEqual(p_lock.state, ScreenState.STAGE_DETAIL)
        self.assertEqual(p_lock.kind, ActionKind.CLICK)
        self.assertEqual(p_lock.target_px, back_box.bbox.center)

        # 2. Already 3/3 stars -> skips `战斗准备` and clicks right `>` (`NextArea_btn` ~ (1119, 315))
        three_stars = (
            StarConditionItem("关卡通关", True, Rect(550, 170, 630, 190)),
            StarConditionItem("全员存活", True, Rect(550, 205, 630, 225)),
            StarConditionItem("在60秒内通关", True, Rect(550, 240, 680, 260)),
        )
        p_skip = sm.decide(
            obs(
                [
                    back_box,
                    box("2-6隐藏之力关卡1", 745, 110, 145, 22),
                    ready_box,
                ],
                ts=2.5,
                h="sd_3star_1",
                stars=three_stars,
            )
        )
        self.assertEqual(p_skip.state, ScreenState.STAGE_DETAIL)
        self.assertEqual(p_skip.target_label, "下一关箭头(>)")
        assert p_skip.target_px is not None
        self.assertGreater(p_skip.target_px[0], 1100)
        self.assertAlmostEqual(p_skip.target_px[1], 315, delta=5)

        # If `>` stays on the same stage title: the game may have dropped the click (live 2026-12-16), so
        # `>` is clicked twice more; still the same stage -> backs out to switch area
        def same(ts: float):
            return sm.decide(
                obs([back_box, box("2-6隐藏之力关卡1", 745, 110, 145, 22), ready_box], ts=ts, h=f"sd_same{ts}",
                    stars=three_stars)
            )

        for ts in (3.0, 3.5):
            p_retry = same(ts)
            self.assertEqual(p_retry.target_label, "下一关箭头(>)")
            self.assertIn("再点一次", p_retry.reason)
        p_end_area = same(4.0)
        self.assertEqual(p_end_area.state, ScreenState.STAGE_DETAIL)
        self.assertEqual(p_end_area.target_label, "返回(切换小章)")
        self.assertEqual(p_end_area.target_px, back_box.bbox.center)

        # 3. 2/3 stars (`队伍中有风系英雄` unmet) -> records `["风"]` and clicks `战斗准备` (never `扫荡`)
        two_stars = (
            StarConditionItem("关卡通关", True, Rect(550, 170, 630, 190)),
            StarConditionItem("队伍中有风系英雄", False, Rect(550, 205, 700, 225)),
            StarConditionItem("在60秒内通关", True, Rect(550, 240, 680, 260)),
        )
        p_ready = sm.decide(
            obs(
                [
                    back_box,
                    box("2-6隐藏之力关卡2", 745, 110, 145, 22),
                    box("扫荡五次", 618, 504, 80, 28),
                    box("扫荡", 815, 504, 60, 28),
                    ready_box,
                ],
                ts=5.5,
                h="sd_2star",
                stars=two_stars,
            )
        )
        self.assertEqual(p_ready.state, ScreenState.STAGE_DETAIL)
        self.assertEqual(p_ready.target_label, "战斗准备")
        self.assertEqual(p_ready.target_px, ready_box.bbox.center)

    def test_auto_team_check_keeps_team_when_wind_hero_present_and_swaps_when_missing(self) -> None:
        ready_box = box("战斗准备", 965, 502, 92, 32)
        start_box = box("战斗开始", 913, 550, 94, 48)
        sort_box = box("选别", 805, 152, 54, 24)
        two_stars = (
            StarConditionItem("关卡通关", True, Rect(550, 170, 630, 190)),
            StarConditionItem("队伍中有风系英雄", False, Rect(550, 205, 700, 225)),
            StarConditionItem("在60秒内通关", True, Rect(550, 240, 680, 260)),
        )

        # Case A: Wind hero ALREADY deployed -> filter Wind -> inspect `is_deployed=True` -> direct `战斗开始`!
        sm_keep = CrusadeStateMachine(self.rules, RunConfig())
        sm_keep.decide(obs([box("关卡", 30, 12, 66, 26), ready_box], ts=1.0, h="a1", stars=two_stars))

        p_filt = sm_keep.decide(obs([sort_box, start_box], ts=2.5, h="a2"))
        self.assertEqual(p_filt.state, ScreenState.STAGE_PREP)
        self.assertEqual(p_filt.target_label, "筛选(风系)")
        assert p_filt.target_px is not None
        self.assertAlmostEqual(p_filt.target_px[0], int(round(0.790 * 1136)), delta=4)

        p_start = sm_keep.decide(
            obs(
                [sort_box, start_box],
                ts=4.0,
                h="a3",
                cards=(HeroCardSlot(center_px=(943, 280), norm_y=280 / 640, is_deployed=True, label="彼得潘"),),
            )
        )
        self.assertEqual(p_start.state, ScreenState.STAGE_PREP)
        self.assertEqual(p_start.target_label, "战斗开始")
        self.assertEqual(p_start.target_px, start_box.bbox.center)

        # Case B: Wind hero NOT in full 5-hero team -> filter Wind -> un-deploy lowest Lv.15 -> deploy #1 Wind -> `战斗开始`
        sm_swap = CrusadeStateMachine(self.rules, RunConfig())
        sm_swap.decide(obs([box("关卡", 30, 12, 66, 26), ready_box], ts=1.0, h="b1", stars=two_stars))
        sm_swap.decide(obs([sort_box, start_box], ts=2.5, h="b2"))

        field_lvs = [
            box("Lv.35", 180, 190, 54, 20),
            box("Lv.32", 180, 340, 54, 20),
            box("Lv.15", 340, 260, 54, 20),  # Lowest level hero!
            box("Lv.30", 340, 150, 54, 20),
            box("Lv.40", 510, 250, 54, 20),
        ]
        wind_cards = (
            HeroCardSlot(center_px=(943, 280), norm_y=280 / 640, is_deployed=False, label="彼得潘"),
        )
        p_undep = sm_swap.decide(obs([sort_box, start_box, *field_lvs], ts=4.0, h="b3", cards=wind_cards))
        self.assertEqual(p_undep.state, ScreenState.STAGE_PREP)
        self.assertEqual(p_undep.target_label, "下阵(Lv.15)")
        assert p_undep.target_px is not None
        self.assertEqual(p_undep.target_px[0], field_lvs[2].bbox.center[0])
        self.assertGreater(p_undep.target_px[1], field_lvs[2].bbox.center[1] + 50)

        p_dep = sm_swap.decide(obs([sort_box, start_box, *field_lvs[:2]], ts=5.5, h="b4", cards=wind_cards))
        self.assertEqual(p_dep.state, ScreenState.STAGE_PREP)
        self.assertEqual(p_dep.target_label, "上阵(彼得潘)")
        self.assertEqual(p_dep.target_px, (943, 280))

        p_go = sm_swap.decide(obs([sort_box, start_box], ts=7.0, h="b5"))
        self.assertEqual(p_go.state, ScreenState.STAGE_PREP)
        self.assertEqual(p_go.target_label, "战斗开始")

    def test_team_filter_modal_and_level_gated_part1_auto_switches_to_part2(self) -> None:
        # 1. `队伍中有物攻类型的英雄` -> clicks `选别` -> `重置` -> `物攻` -> `确定`
        sm = CrusadeStateMachine(self.rules, RunConfig(crusade_part="auto"))
        ready_box = box("战斗准备", 965, 502, 92, 32)
        start_box = box("战斗开始", 913, 550, 94, 48)
        sort_box = box("选别", 805, 152, 54, 24)
        phys_stars = (
            StarConditionItem("关卡通关", True, Rect(550, 170, 630, 190)),
            StarConditionItem("队伍中有物攻类型的英雄", False, Rect(550, 205, 740, 225)),
            StarConditionItem("全员存活", True, Rect(550, 240, 630, 260)),
        )
        sm.decide(obs([box("关卡", 30, 12, 66, 26), ready_box], ts=1.0, h="f1", stars=phys_stars))
        p_open = sm.decide(obs([sort_box, start_box], ts=2.0, h="f2"))
        self.assertEqual(p_open.target_label, "选别")

        modal_boxes = [
            box("筛选", 530, 95, 76, 30),
            box("物攻", 410, 250, 80, 30),
            box("魔攻", 560, 250, 80, 30),
            box("重置", 390, 515, 96, 34),
            box("确定", 650, 515, 96, 34),
        ]
        p_reset = sm.decide(obs(modal_boxes, ts=3.0, h="f3"))
        self.assertEqual(p_reset.state, ScreenState.TEAM_FILTER)
        self.assertEqual(p_reset.target_label, "重置")

        p_opt = sm.decide(obs(modal_boxes, ts=4.0, h="f4"))
        self.assertEqual(p_opt.state, ScreenState.TEAM_FILTER)
        self.assertEqual(p_opt.target_label, "物攻")

        p_ok = sm.decide(obs(modal_boxes, ts=5.0, h="f5"))
        self.assertEqual(p_ok.state, ScreenState.TEAM_FILTER)
        self.assertEqual(p_ok.target_label, "确定")

        # 2a. Level-gated `第一部` 4-1 (`Lv.22 <= 40`): `第二部 1-1` requires `Lv.40`,
        # so state machine MUST immediately backtrack `第一部` left chapter icons instead of trying `第二部`!
        sm_lv22 = CrusadeStateMachine(self.rules, RunConfig(crusade_part="auto"))
        back_crusade = box("讨伐", 30, 12, 66, 26)
        p_backtrack = sm_lv22.decide(
            obs(
                [
                    back_crusade,
                    box("第一部↓", 12, 124, 64, 24),
                    box("每日限量", 965, 110, 90, 28),
                    box("解锁条件：", 312, 245, 100, 22),
                    box("冒险团达到22级", 296, 358, 140, 22),
                    box("Lv.22", 921, 188, 52, 20),
                ],
                ts=1.0,
                h="lvl22_map",
            )
        )
        self.assertEqual(p_backtrack.state, ScreenState.CRUSADE_MAP)
        self.assertEqual(p_backtrack.target_label, "切换上一章节")
        assert p_backtrack.target_px is not None
        self.assertAlmostEqual(p_backtrack.target_px[0], int(round(0.025 * 1136)), delta=4)

        # 2b. Level-gated `第一部` 8-1 (`Lv.50 > 40`): player may be Lv.40..49, so switch to `第二部`!
        sm_lv50 = CrusadeStateMachine(self.rules, RunConfig(crusade_part="auto"))
        p_map = sm_lv50.decide(
            obs(
                [
                    back_crusade,
                    box("第一部↓", 12, 124, 64, 24),
                    box("每日限量", 965, 110, 90, 28),
                    box("解锁条件：", 312, 245, 100, 22),
                    box("冒险团达到50级", 296, 358, 140, 22),
                    box("Lv.50", 921, 188, 52, 20),
                ],
                ts=1.0,
                h="lvl50_map",
            )
        )
        self.assertEqual(p_map.state, ScreenState.CRUSADE_MAP)
        self.assertEqual(p_map.target_label, "返回切换第二部")
        self.assertEqual(p_map.target_px, back_crusade.bbox.center)

        part1 = box("第一部", 350, 122, 60, 24)
        part2 = box("第二部", 730, 121, 60, 24)
        p_part2 = sm_lv50.decide(
            obs(
                [
                    part1,
                    part2,
                    box("70%", 460, 490, 38, 21),
                    box("0%", 842, 492, 30, 18),
                    box("点击任一空白处关闭", 487, 607, 166, 23),
                ],
                ts=2.5,
                h="lvl_popup",
            )
        )
        self.assertEqual(p_part2.state, ScreenState.CRUSADE_PART_SELECT)
        self.assertEqual(p_part2.target_label, "第二部")

    def test_zero_click_hero_catalog_precheck_party_size_star_chest_and_target_area_stop(self) -> None:
        ready_box = box("战斗准备", 965, 502, 92, 32)
        start_box = box("战斗开始", 913, 550, 94, 48)
        sort_box = box("选别", 805, 152, 54, 24)

        # 1. Zero-click hero catalog pre-verification:
        # Unmet `队伍中有风系英雄`, and field HUD already shows `"彼得潘"` (`风` in catalog) -> instant `战斗开始`!
        sm_zero = CrusadeStateMachine(self.rules, RunConfig(target_area_code="2-6"))
        wind_stars = (
            StarConditionItem("关卡通关", True, Rect(550, 170, 630, 190)),
            StarConditionItem("队伍中有风系英雄", False, Rect(550, 205, 700, 225)),
            StarConditionItem("全员存活", True, Rect(550, 240, 630, 260)),
        )
        sm_zero.decide(
            obs(
                [box("关卡", 30, 12, 66, 26), box("2-6隐藏之力关卡6", 745, 110, 145, 22), ready_box],
                ts=1.0,
                h="z1",
                stars=wind_stars,
            )
        )
        p_instant = sm_zero.decide(
            obs(
                [box("彼得潘", 220, 210, 80, 24), box("Lv.35", 220, 185, 54, 20), sort_box, start_box],
                ts=2.0,
                h="z2",
            )
        )
        self.assertEqual(p_instant.state, ScreenState.STAGE_PREP)
        self.assertEqual(p_instant.target_label, "战斗开始")

        # 2. Clearing `2-6 关卡6` when `target_area_code="2-6"` triggers `TARGET_STAGE_REACHED`!
        p_target_stop = sm_zero.decide(
            obs([box("获得经验", 180, 210), box("下一关", 920, 560, 111, 31)], ts=15.0, h="z_vic")
        )
        self.assertEqual(p_target_stop.kind, ActionKind.STOP)
        self.assertEqual(p_target_stop.stop_reason, StopReason.TARGET_STAGE_REACHED)

        # 3. `以 3 人完成关卡` (`conditionType=6`): un-deploys 4th hero when 4 heroes are on field, then starts!
        sm_size = CrusadeStateMachine(self.rules, RunConfig())
        size_stars = (
            StarConditionItem("关卡通关", True, Rect(550, 170, 630, 190)),
            StarConditionItem("以3人完成关卡", False, Rect(550, 205, 700, 225)),
            StarConditionItem("全员存活", True, Rect(550, 240, 630, 260)),
        )
        sm_size.decide(obs([box("关卡", 30, 12, 66, 26), ready_box], ts=1.0, h="sz1", stars=size_stars))
        four_lvs = [
            box("Lv.40", 180, 190, 54, 20),
            box("Lv.38", 180, 340, 54, 20),
            box("Lv.12", 340, 260, 54, 20),
            box("Lv.35", 340, 150, 54, 20),
        ]
        p_trim = sm_size.decide(obs([*four_lvs, sort_box, start_box], ts=2.5, h="sz2"))
        self.assertEqual(p_trim.target_label, "下阵(Lv.12)")
        p_size_ok = sm_size.decide(obs([*four_lvs[:2], four_lvs[3], sort_box, start_box], ts=4.0, h="sz3"))
        self.assertEqual(p_size_ok.target_label, "战斗开始")

        # 4. Claimable star chest RedDot on `CRUSADE_MAP` is clicked once and tracked in stats
        sm_chest = CrusadeStateMachine(self.rules, RunConfig(claim_star_chests=True))
        p_chest = sm_chest.decide(
            obs(
                [box("讨伐", 30, 12, 66, 26), box("最新进度", 95, 552, 110, 34), box("每日限量", 965, 110, 90, 28)],
                ts=1.0,
                h="ch_map",
                chest_px=(441, 532),
            )
        )
        self.assertEqual(p_chest.state, ScreenState.CRUSADE_MAP)
        self.assertEqual(p_chest.target_label, "章节星数宝箱")
        self.assertEqual(p_chest.target_px, (441, 532))
        self.assertEqual(sm_chest.stats.star_chests_claimed, 1)

    def test_stage_6_section_complete_button_area_cursor_sync_and_pure_icon_defeat_retry(self) -> None:
        sm = CrusadeStateMachine(self.rules, RunConfig())

        # 1. Visiting `1-4北风与太阳关卡6` syncs `_area_tab_cursor` to `4`
        ready_box = box("战斗准备", 965, 502, 92, 32)
        sm.decide(
            obs(
                [box("关卡", 30, 12, 66, 26), box("1-4北风与太阳关卡6", 745, 110, 145, 22), ready_box],
                ts=1.0,
                h="s14_detail",
            )
        )
        self.assertEqual(sm._area_tab_cursor, 4)

        # 2. Winning Stage 6 shows `章节完成` instead of `下一关` -> clicks `章节完成` immediately!
        sec_done_box = box("章节完成", 950, 565, 130, 42)
        p_vic = sm.decide(
            obs(
                [box("关卡6", 65, 100), box("获得经验", 80, 195), box("获得道具", 630, 275), sec_done_box],
                ts=12.0,
                h="s14_vic",
            )
        )
        self.assertEqual(p_vic.state, ScreenState.BATTLE_VICTORY)
        self.assertEqual(p_vic.kind, ActionKind.CLICK)
        self.assertEqual(p_vic.target_label, "章节完成")
        self.assertEqual(p_vic.target_px, sec_done_box.bbox.center)
        self.assertEqual(sm.stats.stages_cleared, 1)

        # 3. `BattleFail_Main` with `召唤更多英雄` and pure-icon `Btn_Replay` (`RedoText` inactive)
        p_defeat = sm.decide(
            obs([box("召唤更多英雄", 680, 290, 140, 30)], ts=25.0, h="bf_pure_icon")
        )
        self.assertEqual(p_defeat.state, ScreenState.BATTLE_DEFEAT)
        self.assertEqual(p_defeat.kind, ActionKind.CLICK)
        self.assertEqual(p_defeat.target_label, "重新挑战图标(↻)")
        assert p_defeat.target_px is not None
        self.assertAlmostEqual(p_defeat.target_px[0], int(round(0.874 * 1136)), delta=4)
        self.assertAlmostEqual(p_defeat.target_px[1], int(round(0.936 * 640)), delta=4)

    def test_baas_congratulations_popup_blank_dismiss_marquee_filter_map_memory_and_debounce(self) -> None:
        sm = CrusadeStateMachine(self.rules, RunConfig(target_area_code="1-4, 1-5"))

        # 1a. `达成成就` + `请点击任一处` at bottom border (`y = 625`, `norm_y = 0.976` outside Unity's
        # `Img_Click_toClose` collider `[0.09..0.91]`): must click INSIDE the collider at `(0.50, 0.88)` = `(568, 563)`!
        tap_box = box("请点击任一处", 500, 625, 136, 15)
        p_congrats = sm.decide(
            obs(
                [
                    box("达成成就", 520, 175, 96, 26),
                    box("通关第一部4-5-6", 480, 315, 170, 24),
                    box("(成就奖励已送至信箱)", 465, 405, 205, 22),
                    tap_box,
                ],
                ts=1.0,
                h="cg1",
            )
        )
        self.assertEqual(p_congrats.state, ScreenState.REWARD_OR_CONTINUE)
        self.assertEqual(p_congrats.kind, ActionKind.CLICK)
        self.assertEqual(p_congrats.target_label, "空白处关闭弹层")
        self.assertEqual(p_congrats.target_px, (568, int(round(0.88 * 640))))

        # 1b. Blinking frame where `请点击任一处` faded out and OCR saw partial `"naratulations"` + `"x50"`
        # -> alternates to second safe backdrop anchor `(0.06, 0.50)`!
        p_blink = sm.decide(
            obs([box("naratulations", 390, 14, 360, 52), box("x50", 540, 355, 56, 26)], ts=3.0, h="cg2")
        )
        self.assertEqual(p_blink.state, ScreenState.REWARD_OR_CONTINUE)
        self.assertEqual(p_blink.kind, ActionKind.CLICK)
        self.assertEqual(p_blink.target_label, "空白处关闭弹层")
        self.assertEqual(p_blink.target_px, (int(round(0.06 * 1136)), 320))

        # 1c. Chapter-milestone SSR reward preview (`完成主线章节` + `SSR英雄免费纳入囊中`, no `请点击任一处` text)
        p_milestone = sm.decide(
            obs(
                [
                    box("SSR 虎克", 440, 145, 95, 28),
                    box("完成主线章节", 590, 142, 145, 28),
                    box("SSR英雄免费纳入囊中", 580, 180, 210, 32),
                    box("通关3-6-6当下获得", 520, 310, 165, 22),
                ],
                ts=4.2,
                h="cg3",
            )
        )
        self.assertEqual(p_milestone.state, ScreenState.REWARD_OR_CONTINUE)
        self.assertEqual(p_milestone.kind, ActionKind.CLICK)
        self.assertEqual(p_milestone.target_label, "空白处关闭弹层")
        self.assertEqual(p_milestone.target_px, (int(round(0.05 * 1136)), 320))

        # 1d. Browser native WebGL `Out of memory` JS alert stops immediately with `StopReason.WEBGL_CRASH`
        sm_oom = CrusadeStateMachine(self.rules, RunConfig())
        oom_obs = FrameObservation.from_boxes(
            timestamp=1.0,
            image_width=1136,
            image_height=640,
            frame_hash="oom1",
            ocr_boxes=[box("完成主线章节", 590, 142, 145, 28)],
            browser_alert_text="patch-ct-labs.ecchi.xxx Out of memory. try allocating more memory to your WebGL build",
        )
        p_oom = sm_oom.decide(oom_obs)
        self.assertEqual(p_oom.kind, ActionKind.STOP)
        self.assertEqual(p_oom.stop_reason, StopReason.WEBGL_CRASH)

        # 2. World-broadcast marquee (`SR32将限定SSR-仙度瑞拉星等提升至6星`) on `< 关卡` must NOT trigger reward popup!
        ready_box = box("战斗准备", 965, 502, 92, 32)
        p_detail = sm.decide(
            obs(
                [
                    box("关卡", 30, 12, 66, 26),
                    box("SR32将限定SSR-仙度瑞拉星等提升至6星", 420, 42, 340, 22),
                    box("1-4北风与太阳关卡6", 745, 110, 145, 22),
                    ready_box,
                ],
                ts=5.0,
                h="st_marquee",
            )
        )
        self.assertEqual(p_detail.state, ScreenState.STAGE_DETAIL)
        self.assertEqual(p_detail.target_label, "战斗准备")

        # 3. BAAS `co_detect` sub-1.5s duplicate-click debounce on unchanged frame hash
        start_box = box("战斗开始", 913, 550, 94, 48)
        p_c1 = sm.decide(obs([start_box], ts=7.0, h="prep_same"))
        self.assertEqual(p_c1.kind, ActionKind.CLICK)
        p_c2 = sm.decide(obs([start_box], ts=7.9, h="prep_same"))
        self.assertEqual(p_c2.kind, ActionKind.WAIT)
        # 「战斗开始」 itself waits 15 s before a second tap (battle may still be loading).
        p_c3 = sm.decide(obs([start_box], ts=22.5, h="prep_same"))
        self.assertEqual(p_c3.kind, ActionKind.CLICK)

        # 4. Completing `1-4` (first item in `1-4, 1-5` queue) marks `1-4` completed without stopping yet,
        # and returning to `< 讨伐` with ribbon `1-4 北风与太阳` immediately clicks `小章(5)` (`1-5`)!
        sec_done = box("章节完成", 950, 565, 130, 42)
        p_v14 = sm.decide(obs([box("获得经验", 80, 195), sec_done], ts=12.0, h="v14"))
        self.assertEqual(p_v14.kind, ActionKind.CLICK)
        self.assertEqual(p_v14.target_label, "章节完成")

        p_map_skip = sm.decide(
            obs(
                [
                    box("讨伐", 30, 12, 66, 26),
                    box("第一部↓", 12, 124, 64, 24),
                    box("1-4", 374, 450, 38, 18),
                    box("北风与太阳", 435, 462, 90, 20),
                    box("每日限量", 965, 110, 90, 28),
                ],
                ts=14.0,
                h="map14_done",
            )
        )
        self.assertEqual(p_map_skip.state, ScreenState.CRUSADE_MAP)
        self.assertEqual(p_map_skip.target_label, "小章(5)")

        # Completing `1-5` (final item in `1-4, 1-5` queue) stops with `TARGET_STAGE_REACHED`!
        sm.decide(
            obs([box("关卡", 30, 12, 66, 26), box("1-5猫与老鼠关卡6", 745, 110, 145, 22), ready_box], ts=16.0, h="s15")
        )
        p_v15 = sm.decide(obs([box("获得经验", 80, 195), sec_done], ts=20.0, h="v15"))
        self.assertEqual(p_v15.kind, ActionKind.STOP)
        self.assertEqual(p_v15.stop_reason, StopReason.TARGET_STAGE_REACHED)

    def test_sweep_from_start_rewinds_to_1_1_and_advances_across_chapters(self) -> None:
        sm = CrusadeStateMachine(self.rules, RunConfig(sweep_from_start=True))
        ready_box = box("战斗准备", 965, 502, 92, 32)

        # 1. Starting on `< 关卡` (`4-6海上战场关卡2`) backs out to `< 讨伐` to rewind to `1-1` first
        p_back = sm.decide(
            obs([box("关卡", 30, 12, 66, 26), box("4-6海上战场关卡2", 745, 110, 145, 22), ready_box], ts=1.0, h="sw1")
        )
        self.assertEqual(p_back.state, ScreenState.STAGE_DETAIL)
        self.assertEqual(p_back.target_label, "返回(回退1-1)")

        # 2. On `< 讨伐` (`3-2`, coral tab at slot 3 `norm_y=0.491` -> Ch1 is visible 2 slots up at `0.301`)
        obs_ch3 = FrameObservation.from_boxes(
            timestamp=2.5,
            image_width=1136,
            image_height=640,
            frame_hash="sw2",
            ocr_boxes=[
                box("讨伐", 30, 12, 66, 26),
                box("第一部↓", 12, 124, 64, 24),
                box("3-2", 374, 450, 38, 18),
                box("每日限量", 965, 110, 90, 28),
            ],
            selected_chapter_norm_y=0.491,
        )
        p_to_ch1 = sm.decide(obs_ch3)
        self.assertEqual(p_to_ch1.state, ScreenState.CRUSADE_MAP)
        self.assertEqual(p_to_ch1.target_label, "回到第1章")

        # 3. Landed on `1-3` -> clicks bottom circle `小章(1)` to reach `1-1`
        p_to_11 = sm.decide(
            obs(
                [
                    box("讨伐", 30, 12, 66, 26),
                    box("第一部↓", 12, 124, 64, 24),
                    box("1-3", 374, 450, 38, 18),
                    box("每日限量", 965, 110, 90, 28),
                ],
                ts=4.0,
                h="sw3",
            )
        )
        self.assertEqual(p_to_11.target_label, "小章(1)")

        # 4. Now on `1-1`: enters top stage row `1` (ignoring any lower `New`/`x50` badge so earlier stages aren't skipped!)
        p_enter_1 = sm.decide(
            obs(
                [
                    box("讨伐", 30, 12, 66, 26),
                    box("第一部↓", 12, 124, 64, 24),
                    box("1-1", 374, 450, 38, 18),
                    box("每日限量", 965, 110, 90, 28),
                    box("1", 920, 175, 18, 22),
                    box("New", 920, 340, 38, 18),
                ],
                ts=5.5,
                h="sw4",
            )
        )
        self.assertEqual(p_enter_1.target_label, "讨伐关卡(1)")

        # 5. Simulate `1-6` finishing all 3-star checks -> returns to `< 讨伐` (`1-6`, `selected_chapter_norm_y=0.297`)
        # -> advances DOWN to Chapter 2 (`切换下一大章`), then clicks `小章(1)` (`2-1`)!
        three_stars = (
            StarConditionItem("关卡通关", True, Rect(550, 170, 630, 190)),
            StarConditionItem("全员存活", True, Rect(550, 205, 630, 225)),
            StarConditionItem("60秒内通关", True, Rect(550, 240, 660, 260)),
        )
        p_end_16 = sm.decide(
            obs(
                [box("关卡", 30, 12, 66, 26), box("1-6森林危机关卡6", 745, 110, 145, 22), ready_box],
                ts=7.0,
                h="sw5",
                stars=three_stars,
            )
        )
        self.assertEqual(p_end_16.target_label, "返回(切换小章)")

        obs_16 = FrameObservation.from_boxes(
            timestamp=8.5,
            image_width=1136,
            image_height=640,
            frame_hash="sw6",
            ocr_boxes=[
                box("讨伐", 30, 12, 66, 26),
                box("第一部↓", 12, 124, 64, 24),
                box("1-6", 374, 450, 38, 18),
                box("每日限量", 965, 110, 90, 28),
            ],
            selected_chapter_norm_y=0.297,
        )
        p_next_ch = sm.decide(obs_16)
        self.assertEqual(p_next_ch.target_label, "切换下一大章")
        assert p_next_ch.target_px is not None
        self.assertAlmostEqual(p_next_ch.target_px[1], int(round((0.297 + 0.095) * 640)), delta=4)

        p_ch2_sub1 = sm.decide(
            obs(
                [
                    box("讨伐", 30, 12, 66, 26),
                    box("第一部↓", 12, 124, 64, 24),
                    box("2-4", 374, 450, 38, 18),
                    box("每日限量", 965, 110, 90, 28),
                ],
                ts=10.0,
                h="sw7",
            )
        )
        self.assertEqual(p_ch2_sub1.target_label, "小章(1)")

        # 6. Reaching level-locked frontier (`4-1` needing `冒险团达到22级`) stops cleanly without looping!
        p_done = sm.decide(
            obs(
                [
                    box("讨伐", 30, 12, 66, 26),
                    box("第一部↓", 12, 124, 64, 24),
                    box("4-1", 374, 450, 38, 18),
                    box("解锁条件", 420, 240, 80, 22),
                    box("冒险团达到22级", 400, 330, 130, 22),
                    box("每日限量", 965, 110, 90, 28),
                ],
                ts=12.0,
                h="sw8",
            )
        )
        self.assertEqual(p_done.kind, ActionKind.STOP)
        self.assertEqual(p_done.stop_reason, StopReason.CHAPTER_END)

    def test_three_star_priority_vs_push_only_and_incomplete_pause_or_skip(self) -> None:
        two_stars = (
            StarConditionItem("关卡通关", True, Rect(580, 135, 650, 155)),
            StarConditionItem("队伍中有水系英雄", True, Rect(580, 175, 710, 195)),
            StarConditionItem("在60秒内通关", False, Rect(580, 215, 685, 235)),
        )
        next_box = box("下一关", 960, 565, 120, 42)
        ready_box = box("战斗准备", 965, 502, 92, 32)

        # 1. `three_star` + `incomplete_three_star_action="pause"` (default): waits 0.8s to confirm, then pauses!
        sm_pause = CrusadeStateMachine(
            self.rules, RunConfig(clear_strategy="three_star", incomplete_three_star_action="pause")
        )
        sm_pause.decide(
            obs([box("关卡", 30, 12, 66, 26), box("4-6海上战场关卡2", 745, 110, 145, 22), ready_box], ts=1.0, h="p1", stars=two_stars)
        )
        p_wait = sm_pause.decide(
            obs([box("获得经验", 80, 195), box("获得道具", 580, 255), next_box], ts=3.0, h="v_2s_a", stars=two_stars)
        )
        self.assertEqual(p_wait.kind, ActionKind.WAIT)
        p_stop = sm_pause.decide(
            obs([box("获得经验", 80, 195), box("获得道具", 580, 255), next_box], ts=4.0, h="v_2s_b", stars=two_stars)
        )
        self.assertEqual(p_stop.kind, ActionKind.STOP)
        self.assertEqual(p_stop.stop_reason, StopReason.THREE_STAR_INCOMPLETE)

        # 2. `three_star` + `incomplete_three_star_action="skip_next"`: marks stage attempted, clicks `下一关`,
        # and does NOT re-fight that stage if revisited on `< 关卡`!
        sm_skip = CrusadeStateMachine(
            self.rules, RunConfig(clear_strategy="three_star", incomplete_three_star_action="skip_next")
        )
        sm_skip.decide(
            obs([box("关卡", 30, 12, 66, 26), box("4-6海上战场关卡2", 745, 110, 145, 22), ready_box], ts=1.0, h="s1", stars=two_stars)
        )
        sm_skip.decide(
            obs([box("获得经验", 80, 195), box("获得道具", 580, 255), next_box], ts=3.0, h="vs_a", stars=two_stars)
        )
        p_cont = sm_skip.decide(
            obs([box("获得经验", 80, 195), box("获得道具", 580, 255), next_box], ts=4.0, h="vs_b", stars=two_stars)
        )
        self.assertEqual(p_cont.kind, ActionKind.CLICK)
        self.assertEqual(p_cont.target_label, "下一关")

        p_revisit = sm_skip.decide(
            obs([box("关卡", 30, 12, 66, 26), box("4-6海上战场关卡2", 745, 110, 145, 22), ready_box], ts=6.0, h="s_rev", stars=two_stars)
        )
        self.assertEqual(p_revisit.target_label, "下一关箭头(>)")

        # 3. `push_only` (`推图优先：过关就行`): skips 1/2-star already-cleared stages on `< 关卡`,
        # and on `BattleResult_Main` with 2/3 stars immediately clicks `下一关` without pausing!
        sm_push = CrusadeStateMachine(self.rules, RunConfig(clear_strategy="push_only"))
        p_skip_cleared = sm_push.decide(
            obs([box("关卡", 30, 12, 66, 26), box("4-6海上战场关卡2", 745, 110, 145, 22), ready_box], ts=1.0, h="po1", stars=two_stars)
        )
        self.assertEqual(p_skip_cleared.target_label, "下一关箭头(>)")

        p_vic_push = sm_push.decide(
            obs([box("获得经验", 80, 195), box("获得道具", 580, 255), next_box], ts=3.0, h="po2", stars=two_stars)
        )
        self.assertEqual(p_vic_push.kind, ActionKind.CLICK)
        self.assertEqual(p_vic_push.target_label, "下一关")

    def test_team_build_mode_one_touch_power_vs_player_custom_and_plus_grade_hero_lookup(self) -> None:
        ready_box = box("战斗准备", 965, 502, 92, 32)
        one_touch_box = box("一键组队", 815, 550, 96, 44)
        start_box = box("战斗开始", 980, 550, 96, 44)
        sort_box = box("筛选", 815, 76, 52, 22)
        water_req = (
            StarConditionItem("关卡通关", False, Rect(550, 170, 630, 190)),
            StarConditionItem("队伍中有水系英雄", False, Rect(550, 205, 700, 225)),
            StarConditionItem("在60秒内通关", False, Rect(550, 240, 680, 260)),
        )

        # 1. `auto_power` (default): clicks `一键组队` first, then checks `水` filter at exact 7-circle x=0.833!
        sm_auto = CrusadeStateMachine(self.rules, RunConfig(team_build_mode="auto_power"))
        sm_auto.decide(obs([box("关卡", 30, 12, 66, 26), ready_box], ts=1.0, h="tm1", stars=water_req))
        p_ot = sm_auto.decide(obs([sort_box, one_touch_box, start_box], ts=2.5, h="tm2"))
        self.assertEqual(p_ot.target_label, "一键组队")

        # One settle frame while the one-touch animation plays, then the line-up reads the same twice.
        p_settle = sm_auto.decide(obs([sort_box, one_touch_box, start_box], ts=3.2, h="tm2"))
        self.assertEqual(p_settle.kind, ActionKind.WAIT)
        p_water = sm_auto.decide(obs([sort_box, one_touch_box, start_box], ts=4.0, h="tm2"))
        self.assertEqual(p_water.target_label, "筛选(水系)")
        assert p_water.target_px is not None
        self.assertAlmostEqual(p_water.target_px[0], int(round(0.833 * 1136)), delta=4)

        # 2. `player_custom`: never clicks `一键组队`; and `+2` grade suffix on field HUD (`仙度瑞拉+2` = 光) resolves zero-click!
        light_req = (
            StarConditionItem("关卡通关", False, Rect(550, 170, 630, 190)),
            StarConditionItem("队伍中有光系英雄", False, Rect(550, 205, 700, 225)),
            StarConditionItem("全员存活", False, Rect(550, 240, 630, 260)),
        )
        sm_cust = CrusadeStateMachine(self.rules, RunConfig(team_build_mode="player_custom"))
        sm_cust.decide(obs([box("关卡", 30, 12, 66, 26), ready_box], ts=1.0, h="tc1", stars=light_req))
        p_direct_start = sm_cust.decide(
            obs(
                [sort_box, one_touch_box, start_box, box("仙度瑞拉+2", 260, 240, 92, 22)],
                ts=2.5,
                h="tc2",
            )
        )
        self.assertEqual(p_direct_start.target_label, "战斗开始")

        # 3. Full-screen New Hero Acquisition Splash (`SSR / New铁钩船长 / 虎克`, no `请点击任一处` text)
        p_splash = sm_cust.decide(
            obs(
                [
                    box("将限定SSR-小乔星等提升至6星", 420, 38, 320, 22),
                    box("SSR", 26, 86, 175, 95),
                    box("New铁钩船长", 14, 212, 130, 24),
                    box("虎克", 46, 244, 72, 34),
                    box("范围燃烧，残血收割", 56, 290, 175, 22),
                ],
                ts=5.0,
                h="hook_splash",
            )
        )
        self.assertEqual(p_splash.state, ScreenState.REWARD_OR_CONTINUE)
        self.assertEqual(p_splash.kind, ActionKind.CLICK)
        self.assertEqual(p_splash.target_label, "空白处关闭弹层")
        self.assertEqual(p_splash.target_px, (568, int(round(0.88 * 640))))


if __name__ == "__main__":
    unittest.main()


class SuiteCrusadePauseTest(unittest.TestCase):
    """Live 2026-12-11: a 2★ clear paused the whole daily run before 领奖励."""

    def test_crusade_pause_moves_on_to_awards(self) -> None:
        from cherrytale_auto.domain import DailySuiteStateMachine
        from cherrytale_auto.domain.daily_models import DailyRoutineConfig

        two_stars = (
            StarConditionItem("关卡通关", True, Rect(580, 135, 650, 155)),
            StarConditionItem("队伍中有水系英雄", True, Rect(580, 175, 710, 195)),
            StarConditionItem("在60秒内通关", False, Rect(580, 215, 685, 235)),
        )
        cfg = RunConfig(
            clear_strategy="three_star",
            incomplete_three_star_action="pause",
            daily=DailyRoutineConfig(enabled_tasks=["crusade", "awards"]),
        )
        sm = DailySuiteStateMachine(load_crusade_rules(), cfg)
        next_box = box("下一关", 960, 565, 120, 42)
        sm.decide(obs([box("关卡", 30, 12, 66, 26), box("4-6海上战场关卡2", 745, 110, 145, 22),
                       box("战斗准备", 965, 502, 92, 32)], ts=1.0, h="p1", stars=two_stars))
        sm.decide(obs([box("获得经验", 80, 195), box("获得道具", 580, 255), next_box], ts=3.0, h="a", stars=two_stars))
        plan = sm.decide(obs([box("获得经验", 80, 195), box("获得道具", 580, 255), next_box], ts=4.0, h="b", stars=two_stars))
        self.assertNotEqual(plan.kind, ActionKind.STOP)
        self.assertIn("继续下一项任务", plan.reason)
        self.assertEqual(sm.current_task_key(), "awards")
        md = sm.stats.report.to_detailed_markdown()
        self.assertIn("三星", md)


class CrusadeLeavesOtherPagesTest(unittest.TestCase):
    """Live 2026-12-12: a crusade-only run started on 公会挖矿 waited 45 s and stopped stuck."""

    def test_guild_mining_page_goes_back(self) -> None:
        sm = CrusadeStateMachine(load_crusade_rules(), RunConfig())
        page = obs(
            [box("公会挖矿", 40, 6, 110, 32), box("42332", 440, 6), box("个人", 500, 78), box("团队", 840, 78),
             box("挖矿", 960, 180, 100, 40), box("可执行团队数量：4/4", 100, 530, 190, 30)],
            ts=1.0,
            h="m1",
        )
        plan = sm.decide(page)
        self.assertEqual(plan.kind, ActionKind.CLICK)
        self.assertIn(plan.target_label, ("返回", "返回主页"))
        self.assertNotEqual(plan.target_label, "挖矿")

    def test_unknown_title_still_waits(self) -> None:
        sm = CrusadeStateMachine(load_crusade_rules(), RunConfig())
        plan = sm.decide(obs([box("载入中", 500, 300)], ts=1.0, h="u1"))
        self.assertEqual(plan.kind, ActionKind.WAIT)


class CrusadeWakesIdleLobbyTest(unittest.TestCase):
    """Live 2026-12-12 16:14: the lobby had hidden its UI after sitting idle (only the CG and the
    server ticker); crusade waited 45 s and stopped stuck. One tap at the centre brought it back."""

    def _blank(self, i: int):
        # Ticker band text and a stray glyph from the artwork: still a blank screen.
        return obs([box("2018ww将SSR织女的契约调教完成了", 420, 40, 300, 30), box("十", 300, 400, 20, 20)],
                   ts=float(i), h=f"b{i}")

    def test_blank_screen_is_tapped_after_a_few_frames(self) -> None:
        sm = CrusadeStateMachine(load_crusade_rules(), RunConfig())
        plans = [sm.decide(self._blank(i)) for i in range(1, 7)]
        self.assertTrue(all(p.kind == ActionKind.WAIT for p in plans[:5]))  # loading gets its time
        tap = plans[5]
        self.assertEqual(tap.kind, ActionKind.CLICK)
        self.assertEqual(tap.target_label, "唤醒界面")
        self.assertEqual(tap.target_px, (568, 320))
        # The UI is back: normal navigation.
        plan = sm.decide(obs([box("冒险", 1040, 600, 60, 40)], ts=8.0, h="lobby"))
        self.assertEqual(plan.target_label, "冒险")

    def test_at_most_three_taps_per_blank_stretch(self) -> None:
        sm = CrusadeStateMachine(load_crusade_rules(), RunConfig())
        taps = sum(sm.decide(self._blank(i)).kind == ActionKind.CLICK for i in range(1, 40))
        self.assertEqual(taps, 3)

    def test_loading_text_is_not_blank(self) -> None:
        sm = CrusadeStateMachine(load_crusade_rules(), RunConfig())
        plans = [sm.decide(obs([box("载入中", 500, 300)], ts=float(i), h=f"l{i}")) for i in range(1, 10)]
        self.assertTrue(all(p.kind == ActionKind.WAIT for p in plans))


def _cbox(text: str, nx: float, ny: float, w: int = 80, h: int = 26) -> OcrBox:
    return box(text, int(nx * 1136 - w / 2), int(ny * 640 - h / 2), w, h)


# Live 2026-12-12 16:21, 5-1海边夜色关卡6 lost (1136x640 canvas).
BATTLE_FAILED = [
    _cbox("Battle Failed", 0.499, 0.087, 200, 40),
    _cbox("培养英雄", 0.673, 0.344), _cbox("Go", 0.884, 0.344, 40),
    _cbox("召唤更多英雄", 0.689, 0.460, 110), _cbox("Go", 0.884, 0.460, 40),
    _cbox("购买礼包", 0.673, 0.577), _cbox("Go", 0.884, 0.577, 40),
    _cbox("市集", 0.658, 0.693, 40), _cbox("Go", 0.884, 0.693, 40),
    _cbox("辛苦啰！提升英雄星级、等级、", 0.42, 0.72, 200),
]


class CrusadeDefeatShortcutsTest(unittest.TestCase):
    """The defeat page's 「购买礼包 Go」 shortcut is not a purchase dialog."""

    def test_defeat_is_retried_then_stops_on_the_limit(self) -> None:
        sm = CrusadeStateMachine(load_crusade_rules(), RunConfig(clear_strategy="push_only"))
        frame = obs(BATTLE_FAILED, ts=1.0, h="f1")
        plan = sm.decide(frame)
        self.assertEqual(plan.state, ScreenState.BATTLE_DEFEAT)
        self.assertEqual(plan.kind, ActionKind.CLICK)
        self.assertNotIn(plan.target_label, ("Go", "购买礼包"))
        self.assertTrue(sm._guard.verify_click(frame, plan).allowed)
        sm.decide(obs([box("Auto", 40, 600, 60, 30)], ts=5.0, h="battle"))
        plan = sm.decide(obs(BATTLE_FAILED, ts=9.0, h="f2"))
        self.assertEqual(plan.kind, ActionKind.STOP)
        self.assertEqual(plan.stop_reason, StopReason.DEFEAT_LIMIT)

    def test_shortcut_links_stay_unclickable(self) -> None:
        from cherrytale_auto.domain import ActionPlan
        sm = CrusadeStateMachine(load_crusade_rules(), RunConfig())
        frame = obs(BATTLE_FAILED, ts=1.0, h="f1")
        go = frame.viewport.to_px(0.884, 0.577)
        plan = ActionPlan(kind=ActionKind.CLICK, state=ScreenState.BATTLE_DEFEAT, reason="t",
                          target_px=go, target_label="Go")
        self.assertFalse(sm._guard.verify_click(frame, plan).allowed)

    def test_a_real_gift_purchase_still_stops(self) -> None:
        sm = CrusadeStateMachine(load_crusade_rules(), RunConfig())
        plan = sm.decide(obs([_cbox("购买礼包", 0.5, 0.7), _cbox("关闭", 0.3, 0.7)], ts=1.0, h="p"))
        self.assertEqual(plan.stop_reason, StopReason.DIAMOND_GUARD)


class VictoryPopupCountTest(unittest.TestCase):
    """Live 2026-12-12: the 「下一关」 tap landed on a 「请点击任一处」 reward layer; after closing it
    the same 5-1-5 result screen was counted as a second clear."""

    def test_reward_layer_over_the_result_does_not_count_again(self) -> None:
        sm = CrusadeStateMachine(load_crusade_rules(), RunConfig())
        win = [box("胜利", 500, 120), box("下一关", 850, 540)]
        sm.decide(obs(win, ts=1.0, h="v1"))
        self.assertEqual(sm.stats.stages_cleared, 1)
        sm.decide(obs([box("Ongratulaticns", 450, 120, 240), box("x50", 540, 300), box("请点击任一处", 500, 520)],
                      ts=2.5, h="pop"))
        sm.decide(obs([], ts=3.5, h="blank"))
        sm.decide(obs(win, ts=4.5, h="v2"))
        self.assertEqual(sm.stats.stages_cleared, 1)
        # A real next battle still counts.
        sm.decide(obs([box("自动战斗中无法操作", 480, 560)], ts=10.0, h="b"))
        sm.decide(obs(win, ts=30.0, h="v3"))
        self.assertEqual(sm.stats.stages_cleared, 2)


_BOOK_YS = (0.263, 0.372, 0.484, 0.595, 0.705, 0.816)


def _map_at(code: str, title: str, sel_ny: float | None, ts: float, *, fill: float | None = None,
            stars: tuple[int, ...] = (), x50: bool = False,
            rows: tuple[tuple[float, int], ...] | None = None) -> FrameObservation:
    boxes = [
        _cbox("讨伐", 0.051, 0.034, 50), _cbox("每日限量", 0.888, 0.197), _cbox("通关奖励", 0.959, 0.197),
        _cbox("第一部↓", 0.037, 0.212, 60), _cbox(code, 0.235, 0.719, 40), _cbox(title, 0.346, 0.753),
        _cbox("最新进度", 0.413, 0.848),
    ]
    if x50:
        boxes += [_cbox("x50", 0.956, y, 30) for y in _BOOK_YS]
    return FrameObservation.from_boxes(
        timestamp=ts, image_width=1136, image_height=640, ocr_boxes=boxes, frame_hash=f"{code}{ts}",
        selected_chapter_norm_y=sel_ny, area_star_fill=fill,
        book_stage_stars=rows if rows is not None else tuple(zip(_BOOK_YS, stars)),
    )


class DroppedNextArrowTest(unittest.TestCase):
    """Live 2026-12-16: on 5-2 关卡4 the `>` click was dropped, the next frame still showed 关卡4, and the
    run took 5-2 as done: 关卡5-6 were never checked and it stopped at locked 5-3."""

    STARS3 = (
        StarConditionItem("关卡通关", True, Rect(550, 170, 630, 190)),
        StarConditionItem("全员存活", True, Rect(550, 205, 630, 225)),
        StarConditionItem("在60秒内通关", True, Rect(550, 240, 680, 260)),
    )

    def _detail(self, title: str, ts: float):
        return obs([box("关卡", 50, 20, 60), box(title, 745, 110, 160, 22), box("战斗准备", 860, 468, 90, 24)],
                   ts=ts, h=f"d{ts}", stars=self.STARS3)

    def test_same_stage_after_arrow_is_clicked_again(self) -> None:
        sm = CrusadeStateMachine(load_crusade_rules(), RunConfig(clear_strategy="push_only"))
        self.assertEqual(sm.decide(self._detail("5-2森林中的重逢关卡4", 1.0)).target_label, "下一关箭头(>)")
        p = sm.decide(self._detail("5-2森林中的重逢关卡4", 2.0))
        self.assertEqual(p.target_label, "下一关箭头(>)", p.reason)
        p = sm.decide(self._detail("5-2森林中的重逢关卡5", 3.0))
        self.assertEqual(p.target_label, "下一关箭头(>)", p.reason)
        self.assertNotIn("再点一次", p.reason)
        self.assertEqual(sm.stats.skipped_three_star_stages, 2)  # the retry is not a skipped stage

    def test_last_stage_backs_out_at_once(self) -> None:
        sm = CrusadeStateMachine(load_crusade_rules(), RunConfig(clear_strategy="push_only"))
        sm.decide(self._detail("5-2森林中的重逢关卡6", 1.0))
        self.assertEqual(sm.decide(self._detail("5-2森林中的重逢关卡6", 2.0)).target_label, "返回(切换小章)")


class PrerequisiteStageTest(unittest.TestCase):
    """Live 2026-12-16: 5-3 said `解锁条件： 通关章节：5-2森林中的重逢关卡6` and the run stopped as if a
    level were missing."""

    def _locked_53(self, ts: float) -> FrameObservation:
        ob = _map_at("5-3", "梦幻岛上的捉迷藏", 0.5, ts)
        extra = (_cbox("解锁条件：", 0.80, 0.40, 60), _cbox("通关章节：5-2森林中的重逢关卡6", 0.84, 0.45, 160))
        return FrameObservation.from_boxes(timestamp=ts, image_width=1136, image_height=640, frame_hash=f"l{ts}",
                                           ocr_boxes=ob.ocr_boxes + extra)

    def test_goes_back_to_the_sub_chapter_with_that_stage(self) -> None:
        sm = CrusadeStateMachine(load_crusade_rules(), RunConfig(clear_strategy="push_only", target_area_code="5-3"))
        sm._completed_areas.add("part1:5-2")  # booked as done by the dropped click
        p = sm.decide(self._locked_53(1.0))
        self.assertEqual(p.target_label, "小章(2)", p.reason)
        self.assertIn("5-2 关卡6", p.reason)
        self.assertNotIn("part1:5-2", sm._completed_areas)

    def test_stops_with_the_real_reason_when_it_keeps_coming_back(self) -> None:
        sm = CrusadeStateMachine(load_crusade_rules(), RunConfig(clear_strategy="push_only", target_area_code="5-3"))
        for i in range(2):
            self.assertEqual(sm.decide(self._locked_53(1.0 + i)).target_label, "小章(2)")
        p = sm.decide(self._locked_53(5.0))
        self.assertEqual(p.kind, ActionKind.STOP, p.reason)
        self.assertIn("要先通关 5-2 关卡6", p.reason)
        self.assertNotIn("冒险团等级", p.reason)


class FirstClearRowTest(unittest.TestCase):
    """Live 2026-12-16 on 5-2: rows 1-5 had their x50 claimed under a `COMPLETE` stamp, yet OCR still
    read `x50` and 5-2-1 was opened as unplayed (then walked with > to 5-2-6)."""

    def _map(self, stamped: bool) -> FrameObservation:
        ob = _map_at("5-2", "森林中的重逢", 0.5, 1.0)
        extra = []
        for i, y in enumerate((0.273, 0.384, 0.497, 0.608, 0.719)):
            extra.append(_cbox("x50", 0.955, y, 30))
            if stamped:
                extra.append(_cbox("COMPLEIE" if i == 0 else "COMPLETE", 0.953, y - 0.027, 60))
        return FrameObservation.from_boxes(timestamp=1.0, image_width=1136, image_height=640, frame_hash="m",
                                           ocr_boxes=ob.ocr_boxes + tuple(extra))

    def test_stamped_rewards_are_not_unplayed_stages(self) -> None:
        sm = CrusadeStateMachine(load_crusade_rules(), RunConfig(clear_strategy="push_only"))
        plan = sm.decide(self._map(stamped=True))
        self.assertNotEqual(plan.target_label, "讨伐未首通关卡", plan.reason)

    def test_unstamped_x50_is_still_entered(self) -> None:
        sm = CrusadeStateMachine(load_crusade_rules(), RunConfig(clear_strategy="push_only"))
        plan = sm.decide(self._map(stamped=False))
        self.assertEqual(plan.target_label, "讨伐未首通关卡", plan.reason)


class SweepRewindDragGuardTest(unittest.TestCase):
    def test_rewind_drag_on_5_1_clears_the_gift_button(self) -> None:
        from dataclasses import replace
        sm = CrusadeStateMachine(load_crusade_rules(), RunConfig(sweep_from_start=True))
        ob = _map_at("5-1", "海边夜色", None, 1.0)
        ob = FrameObservation.from_boxes(timestamp=1.0, image_width=1136, image_height=640, frame_hash="g",
                                         ocr_boxes=ob.ocr_boxes + (_cbox("启程献礼", 0.111, 0.367, 60),))
        plan = sm.decide(ob)
        self.assertEqual(plan.kind, ActionKind.DRAG, plan.reason)
        for pt in (plan.target_px, plan.drag_to_px):  # the runner checks both ends as clicks
            v = sm.guard.verify_click(ob, replace(plan, kind=ActionKind.CLICK, target_px=pt))
            self.assertTrue(v.allowed, v.reason)


class SweepRewindDragTest(unittest.TestCase):
    """Live 2026-12-12: 从头查漏补星 at 2-6 with chapter 1 scrolled out of the column tapped the
    `^` spot and the half-hidden selected tab 138 times. Dragging the column reveals chapter 1."""

    def test_hidden_chapter_one_is_scrolled_into_view_then_clicked(self) -> None:
        sm = CrusadeStateMachine(load_crusade_rules(), RunConfig(sweep_from_start=True))
        plan = sm.decide(_map_at("2-6", "隐藏之力", None, 1.0))
        self.assertEqual(plan.kind, ActionKind.DRAG)
        self.assertGreater(plan.drag_to_px[1], plan.target_px[1])  # downwards
        # Column dragged: chapter 2 (selected) at 0.412, chapter 1 at 0.318 (live crop).
        plan = sm.decide(_map_at("2-6", "隐藏之力", 0.412, 3.0))
        self.assertEqual(plan.kind, ActionKind.CLICK)
        self.assertAlmostEqual(plan.target_px[1] / 640, 0.317, delta=0.01)

    def test_gives_up_instead_of_looping(self) -> None:
        sm = CrusadeStateMachine(load_crusade_rules(), RunConfig(sweep_from_start=True))
        plans = [sm.decide(_map_at("2-6", "隐藏之力", None, float(i))) for i in range(1, 40)]
        self.assertEqual(plans[-1].kind, ActionKind.STOP)
        self.assertLessEqual(sum(p.kind == ActionKind.DRAG for p in plans), 30)


class VerifiedTeamSwapTest(unittest.TestCase):
    """Live 2026-12-12 2-1-4: the field Lv lines read 「+Lv.28★」/「Ly28★南」, the undeploy tap fell back
    to a spot off the field, the wind hero was never deployed, the bot fought anyway (three times)."""

    WIND_STARS = (
        StarConditionItem("关卡通关", True, Rect(550, 170, 630, 190)),
        StarConditionItem("队伍中有风系英雄", False, Rect(550, 205, 700, 225)),
        StarConditionItem("在60秒内通关", True, Rect(550, 240, 680, 260)),
    )
    START = box("战斗开始", 1010, 580, 110, 34)
    SORT = box("筛选", 860, 64, 50, 20)
    # Field HUD power lines (live 2-1-4 positions), weakest = 4250.
    POWERS = [
        _cbox("战力：57619", 0.526, 0.192, 90), _cbox("战力：22409", 0.435, 0.277, 90),
        _cbox("5战力：54373", 0.607, 0.361, 100), _cbox("战力：4250", 0.422, 0.480, 80),
        _cbox("战力：13279", 0.549, 0.522, 90),
    ]

    def _cards(self, deployed: bool):
        return (HeroCardSlot(center_px=(943, 170), norm_y=0.266, is_deployed=deployed, label="唐吉诃德+1"),)

    def _to_team_page(self, sm: CrusadeStateMachine) -> None:
        sm.decide(obs([box("关卡", 30, 12, 66, 26), box("战斗准备", 965, 502, 92, 32),
                       box("2-1欢乐镇的糖衣关卡4", 700, 110, 200, 30)], ts=1.0, h="d", stars=self.WIND_STARS))
        p = sm.decide(obs([self.SORT, self.START, *self.POWERS], ts=2.0, h="t0"))
        self.assertEqual(p.target_label, "筛选(风系)")

    def test_undeploys_by_power_line_and_checks_the_swap(self) -> None:
        sm = CrusadeStateMachine(load_crusade_rules(), RunConfig())
        self._to_team_page(sm)
        p = sm.decide(obs([self.SORT, self.START, *self.POWERS], ts=3.0, h="t1", cards=self._cards(False)))
        self.assertEqual(p.target_label, "下阵(战力 4250 的角色)")
        self.assertAlmostEqual(p.target_px[1] / 640, 0.480 + 0.12, delta=0.01)
        p = sm.decide(obs([self.SORT, self.START, *self.POWERS[:3], self.POWERS[4]], ts=4.0, h="t2",
                          cards=self._cards(False)))
        self.assertEqual(p.target_label, "上阵(唐吉诃德+1)")
        # The tap did not take: the card has no gold frame -> no battle yet, try again.
        p = sm.decide(obs([self.SORT, self.START, *self.POWERS], ts=5.0, h="t3", cards=self._cards(False)))
        self.assertTrue(p.target_label.startswith("下阵("), p.target_label)
        self.assertIn("重试", p.reason)
        p = sm.decide(obs([self.SORT, self.START, *self.POWERS[1:]], ts=6.0, h="t4", cards=self._cards(False)))
        self.assertEqual(p.target_label, "上阵(唐吉诃德+1)")
        p = sm.decide(obs([self.SORT, self.START, *self.POWERS[1:]], ts=7.0, h="t5", cards=self._cards(True)))
        self.assertEqual(p.target_label, "战斗开始")

    def test_gives_up_after_three_tries_and_says_so(self) -> None:
        sm = CrusadeStateMachine(load_crusade_rules(), RunConfig())
        self._to_team_page(sm)
        labels = []
        for i in range(12):
            p = sm.decide(obs([self.SORT, self.START, *self.POWERS], ts=3.0 + i, h=f"g{i}", cards=self._cards(False)))
            labels.append(p.target_label)
            if p.target_label == "战斗开始":
                break
        self.assertEqual(labels[-1], "战斗开始")
        self.assertEqual(sum(l.startswith("上阵(") for l in labels), 3)
        self.assertIn("没能把「风」角色换上场", sm.stats.report.to_detailed_markdown())

    def test_a_stage_fought_once_is_not_fought_again_in_skip_next_mode(self) -> None:
        sm = CrusadeStateMachine(load_crusade_rules(), RunConfig(sweep_from_start=True,
                                                                 incomplete_three_star_action="skip_next"))
        sm._sweep_rewind_done = True
        detail = [box("关卡", 30, 12, 66, 26), box("战斗准备", 965, 502, 92, 32),
                  box("2-1欢乐镇的糖衣关卡4", 700, 110, 200, 30)]
        sm.decide(obs(detail, ts=1.0, h="d1", stars=self.WIND_STARS))
        sm.decide(obs([self.SORT, self.START, *self.POWERS], ts=2.0, h="t0"))
        p = sm.decide(obs([self.SORT, self.START, *self.POWERS], ts=3.0, h="t1", cards=self._cards(True)))
        self.assertEqual(p.target_label, "战斗开始")
        sm.decide(obs([box("自动战斗中无法操作", 480, 560)], ts=10.0, h="b"))
        # Victory screen whose stars were not read -> back on the same stage's detail later.
        p = sm.decide(obs(detail, ts=60.0, h="d2", stars=self.WIND_STARS))
        self.assertNotEqual(p.target_label, "战斗准备")
        self.assertIn("打过", p.reason)

    def test_team_page_lingering_after_start_is_not_backed_out_of(self) -> None:
        sm = CrusadeStateMachine(load_crusade_rules(), RunConfig(sweep_from_start=True,
                                                                 incomplete_three_star_action="skip_next"))
        sm._sweep_rewind_done = True
        sm.decide(obs([box("关卡", 30, 12, 66, 26), box("战斗准备", 965, 502, 92, 32),
                       box("2-1欢乐镇的糖衣关卡4", 700, 110, 200, 30)], ts=1.0, h="d1", stars=self.WIND_STARS))
        sm.decide(obs([self.SORT, self.START, *self.POWERS], ts=2.0, h="t0"))
        p = sm.decide(obs([self.SORT, self.START, *self.POWERS], ts=3.0, h="t1", cards=self._cards(True)))
        self.assertEqual(p.target_label, "战斗开始")
        # Same team page one frame later (battle still loading, 2-1 star list on the left).
        p = sm.decide(obs([self.SORT, self.START, *self.POWERS], ts=4.5, h="t2", cards=self._cards(True),
                          stars=self.WIND_STARS))
        self.assertNotIn("返回", p.target_label, p.reason)

    def test_one_touch_stale_frame_does_not_satisfy_wind(self) -> None:
        """Live 2026-12-12 2-2-2: the frame after 「一键组队」 still showed last stage's 唐吉诃德."""
        sm = CrusadeStateMachine(load_crusade_rules(), RunConfig(team_build_mode="auto_power"))
        sm.decide(obs([box("关卡", 30, 12, 66, 26), box("战斗准备", 965, 502, 92, 32),
                       box("2-2糖衣下的真相关卡2", 700, 110, 200, 30)], ts=1.0, h="d", stars=self.WIND_STARS))
        one_touch = _cbox("一键组队", 0.753, 0.930, 100)
        old_team = [*self.POWERS[:4], _cbox("战力：9000", 0.549, 0.522, 90), _cbox("唐吉诃德+1", 0.554, 0.547, 90)]
        p = sm.decide(obs([self.SORT, self.START, one_touch, *old_team], ts=2.0, h="o0"))
        self.assertEqual(p.target_label, "一键组队")
        labels = []
        for i, field in enumerate([old_team, self.POWERS, self.POWERS]):
            p = sm.decide(obs([self.SORT, self.START, one_touch, *field], ts=3.0 + i, h=f"o{i + 1}"))
            labels.append(p.target_label or p.kind.name)
        self.assertEqual(labels[-1], "筛选(风系)", labels)


class BattlePauseAndStartRetryTest(unittest.TestCase):
    """Live 2026-12-12 2-4-5: a second 「战斗开始」 tap (team page still showing, slow OCR) opened the
    in-battle 「目标连线」 pause page; the story ⏩ detector then tapped empty space for 14 minutes."""

    def test_pause_page_taps_the_back_arrow_not_story_skip(self) -> None:
        sm = CrusadeStateMachine(load_crusade_rules(), RunConfig())
        page = [_cbox("返回战斗", 0.151, 0.153, 90), _cbox("战斗类型", 0.161, 0.233, 70),
                _cbox("镇守型", 0.124, 0.275, 50), _cbox("我方攻击目标", 0.159, 0.794, 90),
                _cbox("显示被动效果", 0.175, 0.861, 90)]
        p = sm.decide(obs(page, ts=1.0, h="p", story_skip_px=(1412, 756)))
        self.assertEqual(p.target_label, "返回战斗")
        self.assertLess(p.target_px[0] / 1136, 0.12)

    def test_no_second_start_tap_while_the_team_page_lingers(self) -> None:
        sm = CrusadeStateMachine(load_crusade_rules(), RunConfig(team_build_mode="player_custom"))
        start = box("战斗开始", 1010, 580, 110, 34)
        sort_ = box("筛选", 860, 64, 50, 20)
        p = sm.decide(obs([sort_, start], ts=10.0, h="s1"))
        self.assertEqual(p.target_label, "战斗开始")
        # Live frames kept changing (loading animation), so the same-frame debounce did not apply.
        p = sm.decide(obs([sort_, start], ts=12.0, h="s2"))
        self.assertEqual(p.kind, ActionKind.WAIT)
        # 75 live starts: a tap that took needed up to 12 s to leave the team page.
        p = sm.decide(obs([sort_, start], ts=21.0, h="s3"))
        self.assertEqual(p.kind, ActionKind.WAIT, p.reason)
        p = sm.decide(obs([sort_, start], ts=26.0, h="s4"))
        self.assertEqual(p.target_label, "战斗开始")


class EmptyTeamTest(unittest.TestCase):
    """Live 2026-12-13 火之遗迹(物理)关卡3: 「战斗开始」 pressed 15 times on an empty team (power 0)."""

    START = _cbox("战斗开始", 0.940, 0.931, 70)
    ONE_TOUCH = _cbox("一键组队", 0.753, 0.930, 70)
    PAGE = [_cbox("组队", 0.060, 0.033, 40), _cbox("战力", 0.812, 0.116, 40), _cbox("降序", 0.877, 0.114, 40),
            _cbox("火之遗迹（物理）关卡3", 0.158, 0.578, 140), _cbox("关卡详情", 0.099, 0.947, 60)]

    def test_a_start_that_leaves_nobody_on_the_field_fills_the_team(self) -> None:
        sm = CrusadeStateMachine(load_crusade_rules(), RunConfig(team_build_mode="auto_power"))
        # Frame one misses 「一键组队」 (live: start was pressed on an empty team).
        p = sm.decide(obs([*self.PAGE, self.START], ts=2.0, h="b"))
        self.assertEqual(p.target_label, "战斗开始")
        p = sm.decide(obs([*self.PAGE, self.START, self.ONE_TOUCH], ts=20.0, h="c"))
        self.assertEqual(p.target_label, "一键组队", p.reason)
        self.assertIn("队伍是空的", p.reason)

    def test_a_team_on_the_field_is_not_refilled(self) -> None:
        sm = CrusadeStateMachine(load_crusade_rules(), RunConfig(team_build_mode="auto_power"))
        team = [_cbox("战力58754", 0.40, 0.40, 90), _cbox("战力13937", 0.30, 0.50, 90)]
        p = sm.decide(obs([*self.PAGE, self.START, *team], ts=2.0, h="b"))
        self.assertEqual(p.target_label, "战斗开始")
        p = sm.decide(obs([*self.PAGE, self.START, self.ONE_TOUCH, *team], ts=20.0, h="c"))
        self.assertEqual(p.target_label, "战斗开始")


class PreBattlePageIsNotABattleTest(unittest.TestCase):
    """Live 2026-12-13 荣耀之巅 main page: its 「跳过战斗演出」 switch label was clicked 15 times as a battle."""

    PAGE = [_cbox("荣耀之巅", 0.097, 0.031, 70), _cbox("赛季倒数", 0.113, 0.117, 60), _cbox("周结算倒数", 0.114, 0.161, 70),
            _cbox("防守阵容", 0.124, 0.566, 60), _cbox("战报", 0.258, 0.566, 40), _cbox("今日可挑战次数", 0.143, 0.644, 90),
            _cbox("5/5", 0.250, 0.648, 30), _cbox("挑战", 0.190, 0.737, 40), _cbox("跳过战斗演出", 0.140, 0.817, 90)]

    def test_switch_label_on_a_lobby_page_is_not_clicked_as_a_battle(self) -> None:
        sm = CrusadeStateMachine(load_crusade_rules(), RunConfig(auto_skip_battle_anim=True))
        p = sm.decide(obs(self.PAGE, ts=1.0, h="g"))
        self.assertNotEqual(p.state, ScreenState.BATTLE_ACTIVE, p.reason)
        self.assertNotEqual(p.target_label, "跳过战斗演出")

    def test_the_real_battle_hud_still_counts(self) -> None:
        sm = CrusadeStateMachine(load_crusade_rules(), RunConfig(auto_skip_battle_anim=True))
        p = sm.decide(obs([_cbox("2:57", 0.04, 0.03, 40), _cbox("跳过战斗演出", 0.85, 0.90, 90)], ts=1.0, h="b"))
        self.assertEqual(p.state, ScreenState.BATTLE_ACTIVE, p.reason)


class NoProgressAndSweepDefeatTest(unittest.TestCase):
    """Step 3 of the 12-12 plan: going round in circles stops; in the sweep an unbeatable stage is
    left for the next one instead of ending the run (a lost fight costs no stamina)."""

    PAUSE = [_cbox("返回战斗", 0.151, 0.153, 90), _cbox("战斗类型", 0.161, 0.233, 70),
             _cbox("我方攻击目标", 0.159, 0.794, 90), _cbox("显示被动效果", 0.175, 0.861, 90)]

    def test_same_tap_over_and_over_stops_with_the_tap_named(self) -> None:
        sm = CrusadeStateMachine(load_crusade_rules(), RunConfig())
        plans = [sm.decide(obs(self.PAUSE, ts=10.0 + 5 * i, h=f"p{i}")) for i in range(16)]
        self.assertTrue(all(p.kind == ActionKind.CLICK for p in plans[:15]))
        self.assertEqual(plans[15].kind, ActionKind.STOP)
        self.assertEqual(plans[15].stop_reason, StopReason.STUCK_TIMEOUT)
        self.assertIn("返回战斗", plans[15].reason)

    def test_quick_repeats_within_a_minute_are_not_called_stuck(self) -> None:
        sm = CrusadeStateMachine(load_crusade_rules(), RunConfig())
        plans = [sm.decide(obs(self.PAUSE, ts=10.0 + 2 * i, h=f"p{i}")) for i in range(16)]
        self.assertTrue(all(p.kind != ActionKind.STOP for p in plans))

    def _lose_twice(self, cfg: RunConfig) -> tuple[CrusadeStateMachine, ActionPlan]:
        sm = CrusadeStateMachine(load_crusade_rules(), cfg)
        sm._sweep_rewind_done = True
        sm.decide(obs([box("关卡", 30, 12, 66, 26), box("战斗准备", 965, 502, 92, 32),
                       box("4-6海上战场关卡6", 700, 110, 200, 30)], ts=1.0, h="d"))
        sm.decide(obs(BATTLE_FAILED, ts=100.0, h="f1"))
        sm.decide(obs([box("Auto", 40, 600, 60, 30)], ts=105.0, h="battle"))
        return sm, sm.decide(obs(BATTLE_FAILED, ts=200.0, h="f2"))

    def test_sweep_leaves_a_stage_lost_twice_and_carries_on(self) -> None:
        sm, p = self._lose_twice(RunConfig(sweep_from_start=True, incomplete_three_star_action="skip_next"))
        self.assertEqual(p.kind, ActionKind.CLICK, p.reason)
        self.assertGreater(p.target_px[0] / 1136, 0.92)  # exit icon, not retry (0.874) or 「Go」
        self.assertTrue(sm._guard.verify_click(obs(BATTLE_FAILED, ts=200.0, h="f2"), p).allowed)
        self.assertIn(("part1:4-6", 6), sm._attempted_incomplete_stages)
        self.assertIn("连输 2 次", sm.stats.report.to_detailed_markdown())
        # Back on the map 4-6 has nothing left to try this run: the sweep moves on.
        p = sm.decide(_map_at("4-6", "海上战场", 0.5, 220.0, fill=0.89, stars=(3, 3, 3, 3, 3, 2)))
        self.assertEqual(p.target_label, "切换下一大章", p.reason)

    def test_sweep_stops_when_the_second_part_is_locked_too(self) -> None:
        # Live 2026-12-12: 第一部 swept to 5-1 → 第二部 (needs Lv.40) → back to 第一部 restarted at 1-1.
        sm = CrusadeStateMachine(load_crusade_rules(), RunConfig(sweep_from_start=True))
        sm._sweep_rewind_done = True
        sm._level_blocked_parts.add("第一部")
        boxes = [_cbox("讨伐", 0.051, 0.034, 50), _cbox("每日限量", 0.888, 0.197), _cbox("通关奖励", 0.959, 0.197),
                 _cbox("第二部↓", 0.037, 0.212, 60), _cbox("1-1", 0.235, 0.719, 40), _cbox("「通道」", 0.346, 0.753),
                 _cbox("Lv.40", 0.83, 0.30, 50)]
        p = sm.decide(FrameObservation.from_boxes(timestamp=1.0, image_width=1136, image_height=640,
                                                  ocr_boxes=boxes, frame_hash="p2"))
        self.assertEqual(p.kind, ActionKind.STOP, p.reason)
        self.assertEqual(p.stop_reason, StopReason.CHAPTER_END)

    def test_push_mode_still_stops_after_two_defeats(self) -> None:
        _, p = self._lose_twice(RunConfig(clear_strategy="push_only"))
        self.assertEqual(p.kind, ActionKind.STOP)
        self.assertEqual(p.stop_reason, StopReason.DEFEAT_LIMIT)


class SweepResultAndNextAreaTest(unittest.TestCase):
    """Live 2026-12-12 4-4-6: 「章节完成」 was pressed before the result's star rows appeared (the stage
    stayed 2/3 unnoticed), then the map ribbon read 「无实的叛徒」 and 4-4 was walked again."""

    STARS_2 = (
        StarConditionItem("关卡通关", True, Rect(660, 150, 760, 170)),
        StarConditionItem("全员存活", False, Rect(660, 195, 760, 215)),
        StarConditionItem("在60秒内通关", True, Rect(660, 240, 760, 260)),
    )
    WIN = [box("关卡6", 40, 18, 60, 24), box("获得经验", 80, 195), box("章节完成", 950, 565, 130, 42)]

    def _fight_446(self) -> CrusadeStateMachine:
        sm = CrusadeStateMachine(load_crusade_rules(), RunConfig(sweep_from_start=True,
                                                                 incomplete_three_star_action="skip_next"))
        sm._sweep_rewind_done = True
        sm.decide(obs([box("关卡", 30, 12, 66, 26), box("战斗准备", 965, 502, 92, 32),
                       box("4-4狂赌盛宴关卡6", 700, 110, 200, 30)], ts=1.0, h="d", stars=self.STARS_2))
        # Battle loading: the HUD stage name sits top-left and passes the 「关卡」 header test (live).
        sm.decide(obs([box("0:00", 560, 20), box("4-4狂赌盛宴关卡6", 40, 14, 150, 24)], ts=18.0, h="b0"))
        sm.decide(obs([box("自动战斗中无法操作", 480, 560)], ts=20.0, h="b"))
        return sm

    def test_result_waits_for_star_rows_then_notes_the_missing_star(self) -> None:
        sm = self._fight_446()
        p = sm.decide(obs(self.WIN, ts=100.0, h="v0"))
        self.assertEqual(p.kind, ActionKind.WAIT)
        sm.decide(obs(self.WIN, ts=100.9, h="v1", stars=self.STARS_2))  # star-animation recheck
        p = sm.decide(obs(self.WIN, ts=101.8, h="v2", stars=self.STARS_2))
        self.assertEqual(p.target_label, "章节完成")
        self.assertIn("未达成：全员存活", p.reason)
        sm.decide(obs(self.WIN, ts=102.7, h="v3", stars=self.STARS_2))  # same result, next frame
        report = sm.stats.report.to_detailed_markdown()
        self.assertEqual(report.count("只有 2/3 星"), 1, report)

    def test_result_without_star_rows_is_reported_as_unconfirmed(self) -> None:
        sm = self._fight_446()
        labels = [sm.decide(obs(self.WIN, ts=100.0 + i, h=f"v{i}")).target_label for i in range(5)]
        self.assertIn("章节完成", labels)
        self.assertIn("星数未确认", sm.stats.report.to_detailed_markdown())

    def test_misread_ribbon_after_section_complete_moves_to_next_sub_chapter(self) -> None:
        sm = self._fight_446()
        for i in range(3):
            p = sm.decide(obs(self.WIN, ts=100.0 + i, h=f"v{i}", stars=self.STARS_2))
        self.assertEqual(p.target_label, "章节完成")
        p = sm.decide(_map_at("", "无实的叛徒", 0.5, 110.0, x50=True))
        self.assertEqual(p.target_label, "小章(5)", p.reason)


class SweepReadsMapStarsTest(unittest.TestCase):
    """The sweep reads the sub-chapter star bar and the book's per-stage stars on the map instead of
    stepping through every stage's detail page (step 2 of the 12-12 plan)."""

    def _sm(self) -> CrusadeStateMachine:
        sm = CrusadeStateMachine(load_crusade_rules(), RunConfig(sweep_from_start=True,
                                                                 incomplete_three_star_action="skip_next"))
        sm._sweep_rewind_done = True
        return sm

    def test_full_star_bar_moves_on_without_entering(self) -> None:
        p = self._sm().decide(_map_at("2-3", "", 0.5, 1.0, fill=1.0, stars=(3,) * 6, x50=True))
        self.assertEqual(p.target_label, "小章(4)", p.reason)

    def test_enters_the_first_stage_short_of_stars_then_the_next(self) -> None:
        sm = self._sm()
        p = sm.decide(_map_at("5-1", "海边夜色", 0.5, 1.0, fill=0.72, stars=(3, 2, 3, 3, 2, 0), x50=True))
        self.assertEqual(p.target_label, "讨伐第2关(缺星)", p.reason)
        self.assertAlmostEqual((p.target_px[1]) / 640, 0.372, delta=0.003)
        sm._attempted_incomplete_stages.add(("part1:5-1", 2))  # fought, still 2/3
        p = sm.decide(_map_at("5-1", "海边夜色", 0.5, 30.0, fill=0.72, stars=(3, 2, 3, 3, 2, 0), x50=True))
        self.assertEqual(p.target_label, "讨伐第5关(缺星)", p.reason)
        sm._attempted_incomplete_stages.update({("part1:5-1", 5), ("part1:5-1", 6)})
        p = sm.decide(_map_at("5-1", "海边夜色", 0.5, 90.0, fill=0.72, stars=(3, 2, 3, 3, 2, 0), x50=True))
        self.assertEqual(p.target_label, "小章(2)", p.reason)

    def test_rows_off_the_book_grid_fall_back_to_walking_from_stage_one(self) -> None:
        rows = ((0.30, 3), (0.39, 2), (0.47, 3))  # not 0.111 apart: misread, don't guess
        p = self._sm().decide(_map_at("5-1", "海边夜色", 0.5, 1.0, fill=0.72, rows=rows))
        self.assertEqual(p.target_label, "讨伐第1关卡片", p.reason)
        self.assertIn("关卡行=", p.reason)

    # Live 4-5 / 2-6 maps: the book scrolled to the top shows stages 1-5, stage 6 is below the fold.
    TOP = (0.336, 0.447, 0.559, 0.670, 0.781)

    def test_missing_star_below_the_fold_is_inferred_from_the_bar(self) -> None:
        sm = self._sm()
        p = sm.decide(_map_at("4-5", "永生魔法", 0.5, 1.0, fill=0.929, rows=tuple((y, 3) for y in self.TOP)))
        self.assertEqual(p.target_label, "讨伐第6关(缺星)", p.reason)
        self.assertAlmostEqual(p.target_px[1] / 640, 0.84, delta=0.003)
        # Live 4-5: the first tap landed while the book slid in and the map stayed; one more try.
        p = sm.decide(_map_at("4-5", "永生魔法", 0.5, 4.0, fill=0.929, rows=tuple((y, 3) for y in self.TOP)))
        self.assertEqual(p.target_label, "讨伐第6关(缺星)", p.reason)
        p = sm.decide(_map_at("4-5", "永生魔法", 0.5, 30.0, fill=0.929, rows=tuple((y, 3) for y in self.TOP)))
        self.assertEqual(p.target_label, "小章(6)", p.reason)

    def test_bar_at_0_98_counts_as_full(self) -> None:
        p = self._sm().decide(_map_at("4-1", "", 0.5, 1.0, fill=0.98, stars=(3,) * 6))
        self.assertEqual(p.target_label, "小章(2)", p.reason)
        self.assertIn("星数条已满", p.reason)

    def test_hidden_row_is_left_alone_when_the_bar_accounts_for_every_missing_star(self) -> None:
        sm = self._sm()
        rows = tuple((y, 2 if i == 1 else 3) for i, y in enumerate(self.TOP))
        p = sm.decide(_map_at("4-5", "永生魔法", 0.5, 1.0, fill=0.94, rows=rows))
        self.assertEqual(p.target_label, "讨伐第2关(缺星)", p.reason)
        sm.decide(_map_at("4-5", "永生魔法", 0.5, 4.0, fill=0.94, rows=rows))
        p = sm.decide(_map_at("4-5", "永生魔法", 0.5, 30.0, fill=0.94, rows=rows))
        self.assertEqual(p.target_label, "小章(6)", p.reason)
