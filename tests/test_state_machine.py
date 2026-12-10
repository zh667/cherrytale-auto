from __future__ import annotations

import unittest

from cherrytale_auto.domain import (
    ActionKind,
    CrusadeStateMachine,
    FrameObservation,
    OcrBox,
    Rect,
    RunConfig,
    ScreenState,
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


def obs(boxes: list[OcrBox], *, ts: float, h: str) -> FrameObservation:
    return FrameObservation.from_boxes(
        timestamp=ts,
        image_width=1136,
        image_height=640,
        ocr_boxes=boxes,
        frame_hash=h,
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
        self.assertEqual(p2.kind, ActionKind.CLICK)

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


if __name__ == "__main__":
    unittest.main()
