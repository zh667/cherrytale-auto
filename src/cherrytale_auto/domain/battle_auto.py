"""Keep the battle `Auto` toggle switched on (it is off by default in some modes)."""

from __future__ import annotations

from dataclasses import dataclass

from .models import ActionKind, ActionPlan, FrameObservation, ScreenState

# Disc fill just below the label: off (opaque grey) measured 122-144, on (white) 200-253.
AUTO_OFF_MAX_BRIGHTNESS = 175.0
# A toggle that made the disc this much darker switched Auto off: undo it.
_TURNED_OFF_DROP = 40.0


_MAX_CLICKS_PER_BATTLE = 3


@dataclass
class BattleAutoKeeper:
    """Keep `Auto` on during a battle: click it when it reads off, verify on the next frame.

    A click that made the disc clearly darker switched Auto *off* (a misread): it is undone once and
    the keeper then stays quiet for the rest of that battle. At most three clicks per battle.
    """

    _clicked_at: float | None = None
    _clicks: int = 0
    _quiet: bool = False

    def plan(self, obs: FrameObservation, state: ScreenState) -> ActionPlan | None:
        if obs.battle_auto_px is None:
            # Not on a battle HUD: forget the previous battle.
            self._clicked_at = None
            self._clicks = 0
            self._quiet = False
            return None
        brightness = obs.battle_auto_brightness
        if self._quiet:
            return None
        if self._clicked_at is not None:
            before, self._clicked_at = self._clicked_at, None
            if brightness < before - _TURNED_OFF_DROP:
                self._quiet = True
                return self._click(obs, state, "上一下把 Auto 关掉了（按钮变暗），再点一次打开")
            return None
        if brightness < AUTO_OFF_MAX_BRIGHTNESS:
            if self._clicks >= _MAX_CLICKS_PER_BATTLE:
                self._quiet = True
                return None
            self._clicks += 1
            self._clicked_at = brightness
            return self._click(obs, state, f"战斗 Auto 是关着的（按钮灰色，亮度 {brightness:.0f}），点击打开自动战斗")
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
