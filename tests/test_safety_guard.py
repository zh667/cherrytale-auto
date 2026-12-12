from __future__ import annotations

import unittest

from pydantic import ValidationError

from cherrytale_auto.domain import (
    ActionKind,
    ActionPlan,
    DiamondSafetyGuard,
    FrameObservation,
    OcrBox,
    Rect,
    RunConfig,
    ScreenState,
    load_crusade_rules,
    normalize_text,
)


def make_box(
    text: str,
    x: int,
    y: int,
    w: int = 120,
    h: int = 40,
    *,
    img_w: int = 1136,
    img_h: int = 640,
    conf: float = 0.96,
) -> OcrBox:
    rect = Rect(x, y, x + w, y + h)
    cx, cy = rect.center
    return OcrBox(
        text=text,
        confidence=conf,
        bbox=rect,
        norm_x=cx / img_w,
        norm_y=cy / img_h,
        norm_rect=(rect.left / img_w, rect.top / img_h, rect.right / img_w, rect.bottom / img_h),
    )


def make_obs(boxes: list[OcrBox], *, ts: float = 100.0, frame_hash: str = "h1") -> FrameObservation:
    return FrameObservation.from_boxes(
        timestamp=ts,
        image_width=1136,
        image_height=640,
        ocr_boxes=boxes,
        frame_hash=frame_hash,
    )


class TestDiamondSafetyGuard(unittest.TestCase):
    def setUp(self) -> None:
        self.rules = load_crusade_rules()
        self.guard = DiamondSafetyGuard(self.rules.safety)

    def test_trad_to_simp_normalization(self) -> None:
        self.assertEqual(normalize_text("確認消費鑽石嗎？"), "确认消费钻石吗")
        self.assertEqual(normalize_text("  體力不足！ "), "体力不足")
        self.assertEqual(normalize_text("【下一關】"), "下一关")

    def test_run_config_locks_safety_invariants(self) -> None:
        with self.assertRaises(ValidationError):
            RunConfig(diamond_guard_enabled=False)  # type: ignore[arg-type]
        with self.assertRaises(ValidationError):
            RunConfig(stamina_policy="buy_with_diamond")  # type: ignore[arg-type]

    def test_stamina_exhausted_blocks_all_clicks_simp_and_trad(self) -> None:
        for text in ("体力不足", "體力不足", "购买体力", "尚有體力藥水還沒使用，確定要以鑽石購買體力嗎？"):
            confirm_box = make_box("确认", 600, 420)
            obs = make_obs([make_box(text, 350, 220, 420, 50), confirm_box])
            finding = self.guard.inspect_screen(obs)
            self.assertEqual(finding.blocking_state, ScreenState.STAMINA_EXHAUSTED, msg=text)

            plan = ActionPlan(
                kind=ActionKind.CLICK,
                state=ScreenState.STAGE_PREP,
                reason="test",
                target_px=confirm_box.bbox.center,
                target_label="确认",
                matched_box=confirm_box,
            )
            verdict = self.guard.verify_click(obs, plan)
            self.assertFalse(verdict.allowed, msg=f"Should block click on {text}")

    def test_hard_spend_modals_block_all_clicks(self) -> None:
        for modal in (
            "确认消费钻石吗?",
            "確認消費平台幣嗎?",
            "是否花费100钻石购买讨伐次数",
            "立即购买",
            "前往储值",
        ):
            btn = make_box("确认", 520, 400)
            obs = make_obs([make_box(modal, 320, 200, 450, 50), btn])
            finding = self.guard.inspect_screen(obs)
            self.assertEqual(finding.blocking_state, ScreenState.SPEND_MODAL_BLOCKED, msg=modal)

            plan = ActionPlan(
                kind=ActionKind.CLICK,
                state=ScreenState.SPEND_MODAL_BLOCKED,
                reason="attempt confirm",
                target_px=btn.bbox.center,
                target_label="确认",
                matched_box=btn,
            )
            self.assertFalse(self.guard.verify_click(obs, plan).allowed)

    def test_promo_popup_allows_only_explicit_safe_dismiss(self) -> None:
        close_btn = make_box("关闭", 900, 120)
        buy_btn = make_box("购买", 520, 480)
        obs = make_obs([make_box("推荐礼包", 450, 140), close_btn, buy_btn])

        finding = self.guard.inspect_screen(obs)
        self.assertEqual(finding.blocking_state, ScreenState.PROMO_POPUP)

        # Allowed when explicitly marked allow_on_promo_dismiss and safe button
        allow_plan = ActionPlan(
            kind=ActionKind.CLICK,
            state=ScreenState.PROMO_POPUP,
            reason="close promo",
            target_px=close_btn.bbox.center,
            target_label="关闭",
            matched_box=close_btn,
            allow_on_promo_dismiss=True,
        )
        self.assertTrue(self.guard.verify_click(obs, allow_plan).allowed)

        # Blocked if clicking buy button or without allow_on_promo_dismiss
        bad_plan_1 = ActionPlan(
            kind=ActionKind.CLICK,
            state=ScreenState.PROMO_POPUP,
            reason="click buy",
            target_px=buy_btn.bbox.center,
            target_label="购买",
            matched_box=buy_btn,
            allow_on_promo_dismiss=True,
        )
        self.assertFalse(self.guard.verify_click(obs, bad_plan_1).allowed)

        bad_plan_2 = ActionPlan(
            kind=ActionKind.CLICK,
            state=ScreenState.STAGE_PREP,
            reason="forgot flag",
            target_px=close_btn.bbox.center,
            target_label="关闭",
            matched_box=close_btn,
            allow_on_promo_dismiss=False,
        )
        self.assertFalse(self.guard.verify_click(obs, bad_plan_2).allowed)

    def test_lobby_shortcut_icons_do_not_false_block_but_remain_unclickable(self) -> None:
        gift_icon = make_box("特惠礼包", 960, 110)
        adv_btn = make_box("冒险", 1040, 590)
        obs = make_obs(
            [
                make_box("总战力：93280", 120, 45),
                make_box("征途任务", 40, 450),
                make_box("在线奖励", 40, 150),
                gift_icon,
                adv_btn,
            ]
        )
        # Main lobby must NOT be mistaken for a blocking promo popup
        self.assertIsNone(self.guard.inspect_screen(obs).blocking_state)
        # Clicking 冒险 is allowed
        adv_plan = ActionPlan(
            kind=ActionKind.CLICK,
            state=ScreenState.ADVENTURE_ENTRY,
            reason="enter adventure",
            target_px=adv_btn.bbox.center,
            target_label="冒险",
            matched_box=adv_btn,
        )
        self.assertTrue(self.guard.verify_click(obs, adv_plan).allowed)
        # The 特惠礼包 entry only opens the page (its 免费礼包 tab); buy buttons there stay blocked.
        gift_plan = ActionPlan(
            kind=ActionKind.CLICK,
            state=ScreenState.ADVENTURE_ENTRY,
            reason="open the gift page for its free tab",
            target_px=gift_icon.bbox.center,
            target_label="特惠礼包",
            matched_box=gift_icon,
        )
        self.assertTrue(self.guard.verify_click(obs, gift_plan).allowed)
        # ...but not off the lobby (e.g. a 特惠礼包 promo popup with the same words).
        promo = make_obs([gift_icon, make_box("购买", 600, 400)])
        self.assertFalse(self.guard.verify_click(promo, gift_plan).allowed)
        summon = make_box("召唤", 1100, 110)
        summon_plan = ActionPlan(
            kind=ActionKind.CLICK,
            state=ScreenState.ADVENTURE_ENTRY,
            reason="summon",
            target_px=summon.bbox.center,
            target_label="召唤",
            matched_box=summon,
        )
        self.assertFalse(self.guard.verify_click(make_obs([*obs.ocr_boxes, summon]), summon_plan).allowed)

    def test_proximity_guard_blocks_click_near_diamond_label(self) -> None:
        diamond_badge = make_box("钻石x50", 500, 400, 100, 36)
        unlabeled_target = (540, 420)
        obs = make_obs([diamond_badge, make_box("讨伐", 100, 100)])
        plan = ActionPlan(
            kind=ActionKind.CLICK,
            state=ScreenState.STAGE_PREP,
            reason="click near diamond",
            target_px=unlabeled_target,
            target_label="开始",
        )
        verdict = self.guard.verify_click(obs, plan)
        self.assertFalse(verdict.allowed)
        self.assertIn("钻石", verdict.matched_terms)

    def test_generic_confirm_blocked_when_screen_has_any_currency_keyword(self) -> None:
        confirm = make_box("确认", 600, 460)
        # Note: '钻石' is far from '确认', yet generic '确认' must still be blocked!
        obs = make_obs([make_box("消费100钻石解锁", 100, 100, 220, 40), confirm])
        plan = ActionPlan(
            kind=ActionKind.CLICK,
            state=ScreenState.STORY_SKIP,
            reason="click confirm",
            target_px=confirm.bbox.center,
            target_label="确认",
            matched_box=confirm,
        )
        verdict = self.guard.verify_click(obs, plan)
        self.assertFalse(verdict.allowed)

    def test_use_energy_potion_modal_stops_as_stamina_exhausted(self) -> None:
        # Decompiled `Global_MainUI_UseEnergy` shows `使用道具` + `使用` + `关闭`
        use_btn = make_box("使用", 780, 320, 90, 38)
        obs = make_obs(
            [
                make_box("使用道具", 510, 120, 140, 40),
                use_btn,
                make_box("关闭", 520, 520, 100, 40),
            ]
        )
        finding = self.guard.inspect_screen(obs)
        self.assertEqual(finding.blocking_state, ScreenState.STAMINA_EXHAUSTED)
        plan = ActionPlan(
            kind=ActionKind.CLICK,
            state=ScreenState.STAGE_PREP,
            reason="try use",
            target_px=use_btn.bbox.center,
            target_label="使用",
            matched_box=use_btn,
        )
        self.assertFalse(self.guard.verify_click(obs, plan).allowed)

    def test_top_currency_plus_bar_is_hard_blocked(self) -> None:
        # `Global_NoneStackUI_All` currency/stamina "+" buttons sit in x=0.26..0.80, y<=0.10
        obs = make_obs([make_box("25834", 460, 18, 80, 26), make_box("讨伐", 240, 340)])
        plan = ActionPlan(
            kind=ActionKind.CLICK,
            state=ScreenState.CRUSADE_ENTRY,
            reason="accidental click on top diamond plus bar",
            target_px=(520, 28),
            target_label="讨伐",
        )
        verdict = self.guard.verify_click(obs, plan)
        self.assertFalse(verdict.allowed)
        self.assertIn("top_currency_bar", verdict.matched_terms)

    def test_benign_free_diamond_reward_text_does_not_false_block_reward_confirm(self) -> None:
        ok_btn = make_box("确定", 510, 520, 120, 44)
        obs = make_obs(
            [
                make_box("恭喜获得", 490, 140, 150, 40),
                make_box("完成星等挑战获得免费钻石", 380, 280, 340, 36),
                ok_btn,
            ]
        )
        plan = ActionPlan(
            kind=ActionKind.CLICK,
            state=ScreenState.REWARD_OR_CONTINUE,
            reason="claim stage clear reward",
            target_px=ok_btn.bbox.center,
            target_label="确定",
            matched_box=ok_btn,
        )
        self.assertTrue(self.guard.verify_click(obs, plan).allowed)


if __name__ == "__main__":
    unittest.main()
