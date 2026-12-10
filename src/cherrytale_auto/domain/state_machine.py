from __future__ import annotations

from .config_loader import CrusadeRules
from .models import (
    ActionKind,
    ActionPlan,
    FrameObservation,
    OcrBox,
    RunConfig,
    RunStats,
    ScreenState,
    StopReason,
)
from .safety import DiamondSafetyGuard, normalize_text


class CrusadeStateMachine:
    """Declarative priority state machine for Cherry Tale main-story Crusade progression.

    Pure domain component: takes a `FrameObservation` and produces an `ActionPlan`.
    Owns and updates `RunStats` counters (stages cleared, defeats, reconnects, stuck timing).
    """

    def __init__(self, rules: CrusadeRules, config: RunConfig) -> None:
        self._rules = rules
        self._config = config
        self._guard = DiamondSafetyGuard(rules.safety)
        self.stats = RunStats()

        self._last_frame_hash: str = ""
        self._last_progress_ts: float | None = None
        self._victory_counted_for_screen: bool = False
        self._defeat_counted_for_screen: bool = False

    @property
    def guard(self) -> DiamondSafetyGuard:
        return self._guard

    def _screen_text_joined(self, observation: FrameObservation) -> str:
        return " ".join(normalize_text(b.text) for b in observation.ocr_boxes)

    def _has_any_phrase(self, joined: str, phrases: list[str]) -> str | None:
        for phrase in phrases:
            norm = normalize_text(phrase)
            if norm and norm in joined:
                return phrase
        return None

    def _in_roi(self, box: OcrBox, roi: tuple[float, float, float, float] | None) -> bool:
        if roi is None:
            return True
        x1, y1, x2, y2 = roi
        return x1 <= box.norm_x <= x2 and y1 <= box.norm_y <= y2

    def _find_button(
        self,
        observation: FrameObservation,
        candidates: list[str],
        *,
        exact: bool = True,
        roi_key: str | None = None,
        exclude_substrings: tuple[str, ...] = (),
    ) -> tuple[OcrBox, str] | None:
        roi = self._rules.roi_hints.get(roi_key) if roi_key else None
        norm_excludes = tuple(normalize_text(x) for x in exclude_substrings if normalize_text(x))

        # Two passes if ROI hint given: prefer ROI match first, fallback to full frame.
        passes = [roi, None] if roi is not None else [None]
        for active_roi in passes:
            for label in candidates:
                target_norm = normalize_text(label)
                if not target_norm:
                    continue
                matches: list[OcrBox] = []
                for box in observation.ocr_boxes:
                    if not self._in_roi(box, active_roi):
                        continue
                    b_norm = normalize_text(box.text)
                    if not b_norm:
                        continue
                    if any(ex in b_norm for ex in norm_excludes):
                        continue
                    if exact:
                        if b_norm == target_norm:
                            matches.append(box)
                    else:
                        if target_norm in b_norm:
                            matches.append(box)
                if matches:
                    best = max(matches, key=lambda b: b.confidence)
                    return best, label
        return None

    def _update_stuck_tracker(self, observation: FrameObservation, state: ScreenState) -> bool:
        now = observation.timestamp
        if self._last_progress_ts is None:
            self._last_progress_ts = now
            self._last_frame_hash = observation.frame_hash
            return False

        frame_changed = bool(
            observation.frame_hash and observation.frame_hash != self._last_frame_hash
        )
        if frame_changed:
            self._last_frame_hash = observation.frame_hash

        # Active battle gets a wider timeout (at least 3 minutes) so long boss fights don't abort.
        if state == ScreenState.BATTLE_ACTIVE:
            battle_limit = max(self._config.stuck_timeout_sec * 3.0, 180.0)
            if frame_changed:
                self._last_progress_ts = now
                return False
            return (now - self._last_progress_ts) >= battle_limit

        if state != ScreenState.UNKNOWN and state != self.stats.last_state:
            self._last_progress_ts = now
            return False

        if state != ScreenState.UNKNOWN and frame_changed:
            self._last_progress_ts = now
            return False

        return (now - self._last_progress_ts) >= self._config.stuck_timeout_sec

    def _finalize(self, observation: FrameObservation, plan: ActionPlan) -> ActionPlan:
        if plan.kind != ActionKind.STOP and plan.state != ScreenState.BATTLE_ACTIVE:
            if self._update_stuck_tracker(observation, plan.state):
                plan = ActionPlan(
                    kind=ActionKind.STOP,
                    state=plan.state,
                    reason=(
                        f"画面在状态 '{plan.state.value}' 停留或无变化超过 "
                        f"{self._config.stuck_timeout_sec:.0f} 秒"
                        "（若后台点击未生效，请尝试切换前台模式或重新 probe 校准）"
                    ),
                    stop_reason=StopReason.STUCK_TIMEOUT,
                )
        self.stats.last_state = plan.state
        if plan.kind == ActionKind.STOP:
            self.stats.stop_reason = plan.stop_reason
        if plan.state != ScreenState.BATTLE_VICTORY:
            self._victory_counted_for_screen = False
        if plan.state != ScreenState.BATTLE_DEFEAT:
            self._defeat_counted_for_screen = False
        return plan

    def decide(self, observation: FrameObservation) -> ActionPlan:
        """Evaluate current observation and return next action."""
        self.stats.ticks += 1

        if self._config.max_ticks > 0 and self.stats.ticks > self._config.max_ticks:
            return self._finalize(
                observation,
                ActionPlan(
                    kind=ActionKind.STOP,
                    state=self.stats.last_state,
                    reason=f"已达到最大轮询次数 ({self._config.max_ticks})，安全停止",
                    stop_reason=StopReason.MAX_TICKS_REACHED,
                ),
            )

        # --- Priority 1: Hard Safety Inspection (Stamina / Spend / Promo) ---
        safety = self._guard.inspect_screen(observation)
        if safety.blocking_state == ScreenState.STAMINA_EXHAUSTED:
            return self._finalize(
                observation,
                ActionPlan(
                    kind=ActionKind.STOP,
                    state=ScreenState.STAMINA_EXHAUSTED,
                    reason=safety.reason,
                    stop_reason=StopReason.STAMINA_EXHAUSTED,
                ),
            )

        if safety.blocking_state == ScreenState.SPEND_MODAL_BLOCKED:
            self.stats.safety_blocks += 1
            return self._finalize(
                observation,
                ActionPlan(
                    kind=ActionKind.STOP,
                    state=ScreenState.SPEND_MODAL_BLOCKED,
                    reason=safety.reason,
                    stop_reason=StopReason.DIAMOND_GUARD,
                ),
            )

        if safety.blocking_state == ScreenState.PROMO_POPUP:
            dismiss = self._find_button(
                observation, self._rules.buttons.safe_dismiss, exact=True
            )
            if dismiss is not None:
                box, label = dismiss
                return self._finalize(
                    observation,
                    ActionPlan(
                        kind=ActionKind.CLICK,
                        state=ScreenState.PROMO_POPUP,
                        reason=f"{safety.reason}，点击安全按钮 '{label}'",
                        target_px=box.bbox.center,
                        target_label=label,
                        wait_sec=self._rules.timings.post_click_delay_sec,
                        matched_box=box,
                        allow_on_promo_dismiss=True,
                    ),
                )
            self.stats.safety_blocks += 1
            return self._finalize(
                observation,
                ActionPlan(
                    kind=ActionKind.STOP,
                    state=ScreenState.PROMO_POPUP,
                    reason=f"{safety.reason}，但未找到安全关闭按钮，为防误点立即停机",
                    stop_reason=StopReason.DIAMOND_GUARD,
                ),
            )

        joined = self._screen_text_joined(observation)

        # --- Priority 2: Disconnect / Reconnect Modal ---
        disconnect_hit = self._has_any_phrase(joined, self._rules.disconnect_phrases)
        if disconnect_hit is not None:
            if self.stats.reconnect_attempts >= self._config.max_reconnects:
                return self._finalize(
                    observation,
                    ActionPlan(
                        kind=ActionKind.STOP,
                        state=ScreenState.DISCONNECT_MODAL,
                        reason=(
                            f"断线重连次数已达上限 ({self._config.max_reconnects})，安全停机"
                        ),
                        stop_reason=StopReason.RECONNECT_LIMIT,
                    ),
                )
            confirm = self._find_button(
                observation, self._rules.buttons.confirm_non_spend, exact=True
            )
            if confirm is not None:
                box, label = confirm
                self.stats.reconnect_attempts += 1
                return self._finalize(
                    observation,
                    ActionPlan(
                        kind=ActionKind.CLICK,
                        state=ScreenState.DISCONNECT_MODAL,
                        reason=(
                            f"检测到断线提示 '{disconnect_hit}'，"
                            f"第 {self.stats.reconnect_attempts}/{self._config.max_reconnects} 次重连"
                        ),
                        target_px=box.bbox.center,
                        target_label=label,
                        wait_sec=self._rules.timings.reconnect_wait_sec,
                        matched_box=box,
                    ),
                )
            return self._finalize(
                observation,
                ActionPlan(
                    kind=ActionKind.WAIT,
                    state=ScreenState.DISCONNECT_MODAL,
                    reason=f"检测到断线提示 '{disconnect_hit}'，等待确认按钮出现",
                    wait_sec=self._rules.timings.reconnect_wait_sec,
                ),
            )

        # --- Priority 3: Chapter End / No Next Stage ---
        chapter_end_hit = self._has_any_phrase(joined, self._rules.chapter_end_phrases)
        if chapter_end_hit is not None:
            return self._finalize(
                observation,
                ActionPlan(
                    kind=ActionKind.STOP,
                    state=ScreenState.CHAPTER_END,
                    reason=f"检测到章节终点提示 '{chapter_end_hit}'，主线推进完成并停机",
                    stop_reason=StopReason.CHAPTER_END,
                ),
            )

        # --- Priority 4: Battle Defeat ---
        defeat_hit = self._has_any_phrase(joined, self._rules.defeat_phrases)
        if defeat_hit is not None:
            if not self._defeat_counted_for_screen:
                self.stats.consecutive_defeats += 1
                self.stats.total_defeats += 1
                self._defeat_counted_for_screen = True

            if self.stats.consecutive_defeats >= self._config.max_consecutive_defeats:
                return self._finalize(
                    observation,
                    ActionPlan(
                        kind=ActionKind.STOP,
                        state=ScreenState.BATTLE_DEFEAT,
                        reason=(
                            f"连续战败达到阈值 "
                            f"({self.stats.consecutive_defeats}/{self._config.max_consecutive_defeats})，"
                            "安全停机防止卡关耗体"
                        ),
                        stop_reason=StopReason.DEFEAT_LIMIT,
                    ),
                )

            retry = self._find_button(
                observation, self._rules.buttons.retry_battle, exact=True
            )
            if retry is not None:
                box, label = retry
                return self._finalize(
                    observation,
                    ActionPlan(
                        kind=ActionKind.CLICK,
                        state=ScreenState.BATTLE_DEFEAT,
                        reason=(
                            f"战败 ({self.stats.consecutive_defeats}/"
                            f"{self._config.max_consecutive_defeats})，点击 '{label}' 重试"
                        ),
                        target_px=box.bbox.center,
                        target_label=label,
                        wait_sec=self._rules.timings.post_click_delay_sec,
                        matched_box=box,
                    ),
                )

            cont = self._find_button(
                observation, self._rules.buttons.continue_or_leave, exact=False
            )
            if cont is not None:
                box, label = cont
                return self._finalize(
                    observation,
                    ActionPlan(
                        kind=ActionKind.CLICK,
                        state=ScreenState.BATTLE_DEFEAT,
                        reason=f"战败页未见重试按钮，点击 '{label}' 返回",
                        target_px=box.bbox.center,
                        target_label=label,
                        wait_sec=self._rules.timings.post_click_delay_sec,
                        matched_box=box,
                    ),
                )

            return self._finalize(
                observation,
                ActionPlan(
                    kind=ActionKind.WAIT,
                    state=ScreenState.BATTLE_DEFEAT,
                    reason="检测到战败结算，等待按钮加载",
                    wait_sec=self._config.poll_interval_sec,
                ),
            )

        # --- Priority 5: Battle Victory & Advance to Next Stage ---
        victory_hit = self._has_any_phrase(joined, self._rules.victory_phrases)
        if victory_hit is not None:
            self.stats.consecutive_defeats = 0
            self.stats.reconnect_attempts = 0
            if not self._victory_counted_for_screen:
                self.stats.stages_cleared += 1
                self._victory_counted_for_screen = True

            if self._config.max_stages > 0 and self.stats.stages_cleared >= self._config.max_stages:
                return self._finalize(
                    observation,
                    ActionPlan(
                        kind=ActionKind.STOP,
                        state=ScreenState.BATTLE_VICTORY,
                        reason=(
                            f"已通关 {self.stats.stages_cleared} 关，"
                            f"达到本次设定上限 ({self._config.max_stages})，安全停止"
                        ),
                        stop_reason=StopReason.MAX_STAGES_REACHED,
                    ),
                )

            next_btn = self._find_button(
                observation,
                self._rules.buttons.next_stage,
                exact=True,
                roi_key="bottom_actions",
                exclude_substrings=("无下一关", "自动进入"),
            )
            if next_btn is not None:
                box, label = next_btn
                return self._finalize(
                    observation,
                    ActionPlan(
                        kind=ActionKind.CLICK,
                        state=ScreenState.BATTLE_VICTORY,
                        reason=f"战斗胜利（累计 {self.stats.stages_cleared} 关），点击 '{label}'",
                        target_px=box.bbox.center,
                        target_label=label,
                        wait_sec=self._rules.timings.post_click_delay_sec,
                        matched_box=box,
                    ),
                )

            cont = self._find_button(
                observation, self._rules.buttons.continue_or_leave, exact=False
            )
            if cont is not None:
                box, label = cont
                return self._finalize(
                    observation,
                    ActionPlan(
                        kind=ActionKind.CLICK,
                        state=ScreenState.BATTLE_VICTORY,
                        reason=f"战斗胜利结算页，点击 '{label}'",
                        target_px=box.bbox.center,
                        target_label=label,
                        wait_sec=self._rules.timings.post_click_delay_sec,
                        matched_box=box,
                    ),
                )

            return self._finalize(
                observation,
                ActionPlan(
                    kind=ActionKind.WAIT,
                    state=ScreenState.BATTLE_VICTORY,
                    reason="战斗胜利结算中，等待下一关按钮或自动倒计时",
                    wait_sec=self._config.poll_interval_sec,
                ),
            )

        # --- Priority 6: Story Skip ---
        if self._config.auto_skip_story:
            # Story skip confirmation dialog (non-spend, contains 跳过 + 确认)
            if "跳过" in joined and not self._guard.screen_has_any_spend_keyword(observation):
                confirm_skip = self._find_button(
                    observation,
                    self._rules.buttons.confirm_non_spend,
                    exact=True,
                    roi_key="center_modal",
                )
                if confirm_skip is not None and "已开启" not in joined:
                    box, label = confirm_skip
                    return self._finalize(
                        observation,
                        ActionPlan(
                            kind=ActionKind.CLICK,
                            state=ScreenState.STORY_SKIP,
                            reason=f"检测到剧情跳过确认弹窗，点击 '{label}'",
                            target_px=box.bbox.center,
                            target_label=label,
                            wait_sec=self._rules.timings.post_click_delay_sec,
                            matched_box=box,
                        ),
                    )

            skip_btn = self._find_button(
                observation,
                self._rules.buttons.skip_story,
                exact=False,
                roi_key="skip_top_right",
                exclude_substrings=("跳过战斗演出", "已开启", "已关闭"),
            )
            if skip_btn is not None:
                box, label = skip_btn
                return self._finalize(
                    observation,
                    ActionPlan(
                        kind=ActionKind.CLICK,
                        state=ScreenState.STORY_SKIP,
                        reason=f"检测到剧情跳过按钮 '{box.text}'，点击跳过",
                        target_px=box.bbox.center,
                        target_label=box.text,
                        wait_sec=self._rules.timings.post_click_delay_sec,
                        matched_box=box,
                    ),
                )

        # --- Priority 7: Battle Active ---
        battle_hit = self._has_any_phrase(joined, self._rules.battle_active_phrases)
        if battle_hit is not None:
            if self._update_stuck_tracker(observation, ScreenState.BATTLE_ACTIVE):
                return self._finalize(
                    observation,
                    ActionPlan(
                        kind=ActionKind.STOP,
                        state=ScreenState.BATTLE_ACTIVE,
                        reason="战斗画面长时间静止超时，安全停机",
                        stop_reason=StopReason.STUCK_TIMEOUT,
                    ),
                )
            if self._config.auto_skip_battle_anim:
                skip_battle = self._find_button(
                    observation,
                    self._rules.buttons.skip_battle_anim,
                    exact=True,
                    exclude_substrings=("已开启", "已关闭"),
                )
                if skip_battle is not None:
                    box, label = skip_battle
                    return self._finalize(
                        observation,
                        ActionPlan(
                            kind=ActionKind.CLICK,
                            state=ScreenState.BATTLE_ACTIVE,
                            reason=f"战斗中点击 '{label}'",
                            target_px=box.bbox.center,
                            target_label=label,
                            wait_sec=self._rules.timings.battle_wait_sec,
                            matched_box=box,
                        ),
                    )
            return self._finalize(
                observation,
                ActionPlan(
                    kind=ActionKind.WAIT,
                    state=ScreenState.BATTLE_ACTIVE,
                    reason=f"战斗进行中（{battle_hit}），等待结算",
                    wait_sec=self._rules.timings.battle_wait_sec,
                ),
            )

        # --- Priority 8: Stage Prep / Start Battle ---
        start_btn = self._find_button(
            observation,
            self._rules.buttons.start_battle,
            exact=True,
            roi_key="bottom_actions",
        )
        if start_btn is not None:
            box, label = start_btn
            return self._finalize(
                observation,
                ActionPlan(
                    kind=ActionKind.CLICK,
                    state=ScreenState.STAGE_PREP,
                    reason=f"备战/关卡页检测到 '{label}'，进入战斗",
                    target_px=box.bbox.center,
                    target_label=label,
                    wait_sec=self._rules.timings.post_click_delay_sec,
                    matched_box=box,
                ),
            )

        # --- Priority 9: Crusade / Adventure Entry ---
        crusade_btn = self._find_button(
            observation, self._rules.buttons.enter_crusade, exact=True
        )
        if crusade_btn is not None:
            box, label = crusade_btn
            return self._finalize(
                observation,
                ActionPlan(
                    kind=ActionKind.CLICK,
                    state=ScreenState.CRUSADE_ENTRY,
                    reason=f"检测到入口 '{label}'，进入讨伐",
                    target_px=box.bbox.center,
                    target_label=label,
                    wait_sec=self._rules.timings.post_click_delay_sec,
                    matched_box=box,
                ),
            )

        adv_btn = self._find_button(
            observation, self._rules.buttons.enter_adventure, exact=True
        )
        if adv_btn is not None:
            box, label = adv_btn
            return self._finalize(
                observation,
                ActionPlan(
                    kind=ActionKind.CLICK,
                    state=ScreenState.ADVENTURE_ENTRY,
                    reason=f"主界面检测到 '{label}'，进入冒险界面",
                    target_px=box.bbox.center,
                    target_label=label,
                    wait_sec=self._rules.timings.post_click_delay_sec,
                    matched_box=box,
                ),
            )

        # --- Priority 10: Safe Continue / Reward Dismiss ---
        cont_btn = self._find_button(
            observation, self._rules.buttons.continue_or_leave, exact=True
        )
        if cont_btn is not None:
            box, label = cont_btn
            return self._finalize(
                observation,
                ActionPlan(
                    kind=ActionKind.CLICK,
                    state=ScreenState.REWARD_OR_CONTINUE,
                    reason=f"检测到继续/关闭提示 '{label}'，点击继续",
                    target_px=box.bbox.center,
                    target_label=label,
                    wait_sec=self._rules.timings.post_click_delay_sec,
                    matched_box=box,
                ),
            )

        # --- Fallback: Unknown / Loading + Stuck Guard (handled in _finalize) ---
        return self._finalize(
            observation,
            ActionPlan(
                kind=ActionKind.WAIT,
                state=ScreenState.UNKNOWN,
                reason="当前画面无匹配按钮（可能在加载或过场动画中），继续等待",
                wait_sec=self._config.poll_interval_sec,
            ),
        )
