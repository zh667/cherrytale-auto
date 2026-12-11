"""Keep the battle `Auto` toggle switched on (it is off by default in some modes)."""

from __future__ import annotations

from dataclasses import dataclass

from .models import ActionKind, ActionPlan, FrameObservation, ScreenState

# Disc fill just below the label: off (opaque grey) measured 122-144, on (white) 200-253.
AUTO_OFF_MAX_BRIGHTNESS = 175.0
# A toggle that made the disc this much darker switched Auto off: undo it.
_TURNED_OFF_DROP = 40.0


@dataclass
class BattleAutoKeeper:
    """Click `Auto` once per battle when it looks off; verify on the next frame and undo a wrong toggle."""

    _clicked_at: float | None = None
    _done: bool = False

    def plan(self, obs: FrameObservation, state: ScreenState) -> ActionPlan | None:
        if obs.battle_auto_px is None:
            # Not on a battle HUD: forget the previous battle (a wrong re-click is undone next frame).
            self._clicked_at = None
            self._done = False
            return None
        brightness = obs.battle_auto_brightness
        if self._done:
            return None
        if self._clicked_at is not None:
            self._done = True
            if brightness < self._clicked_at - _TURNED_OFF_DROP:
                return self._click(obs, state, "上一下把 Auto 关掉了（按钮变暗），再点一次打开")
            return None
        if brightness < AUTO_OFF_MAX_BRIGHTNESS:
            self._clicked_at = brightness
            return self._click(obs, state, f"战斗 Auto 是关着的（按钮灰色，亮度 {brightness:.0f}），点击打开自动战斗")
        self._done = True
        return None

    @staticmethod
    def _click(obs: FrameObservation, state: ScreenState, reason: str) -> ActionPlan:
        return ActionPlan(
            kind=ActionKind.CLICK,
            state=state,
            reason=reason,
            target_px=obs.battle_auto_px,
            target_label="Auto",
            wait_sec=0.8,
        )
