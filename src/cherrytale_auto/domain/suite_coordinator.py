from __future__ import annotations

from .arena_machine import ArenaStateMachine
from .config_loader import CrusadeRules
from .daily_models import TASK_TITLES_ZH
from .farming_machine import FarmingStateMachine
from .models import ActionKind, ActionPlan, FrameObservation, RunConfig, RunStats, ScreenState, StopReason
from .navigation import (
    dismiss_stamina_popup,
    find_box,
    is_on_main_lobby,
    navigate_back_to_lobby,
    try_dismiss_reward_or_popup,
)
from .rewards_machine import RewardsStateMachine
from .safety import DiamondSafetyGuard, normalize_text
from .state_machine import CrusadeStateMachine

_STAMINA_TASKS = ("relic", "advent_events", "crusade", "universal_stages")
_ZERO_STAMINA_TASKS = frozenset({"banquet_idle", "material", "arena", "awards"})


class DailySuiteStateMachine:
    """MAA-style multi-task queue coordinator over Crusade, Material, Relic, Arena, Awards & Universal Queue.

    Preserves 100% drop-in compatibility with `CrusadeStateMachine` (`.guard`, `.stats`, `.decide(obs)`)
    when running pure Crusade, while seamlessly sequencing all checked daily tasks in user-defined order.
    """

    def __init__(self, rules: CrusadeRules, config: RunConfig) -> None:
        self._rules = rules
        self._config = config
        self._crusade = CrusadeStateMachine(rules, config)
        self._queue: list[str] = list(config.daily.ordered_active_tasks())
        if not self._queue:
            self._queue = ["crusade"]

        self._pure_crusade_only = set(self._queue) <= {"wakeup", "crusade"}
        self._task_idx: int = 0
        self._active_handler: object | None = None
        self._wakeup_ticks: int = 0
        self._stamina_drained: bool = False
        self._stamina_dismiss_attempts: int = 0
        # Run-wide cap: the per-popup counter resets whenever a frame has no popup, so a task that
        # keeps reopening the dialog looped forever (live 2026-12-11: 262 closes in 30 minutes).
        self._stamina_dismiss_total: int = 0
        # Every task starts from the lobby: a finished task may leave the game on a page the next
        # one does not know (live 2026-12-11: arena left 天命对决's opponent list, crusade waited
        # 45 s there and the stuck watchdog stopped the whole run).
        self._handoff_ticks: int | None = None
        # Ordinary pages seen since the last network-drop dialog: one = that reconnect worked.
        self._online_frames: int = 0
        # Back / Home clicks in a row that never reached the lobby: a page none of the navigators know.
        self._blind_nav_clicks: int = 0
        # Frame times of every network drop this run: too many close together = stop.
        self._drop_times: list[float] = []

    @property
    def guard(self) -> DiamondSafetyGuard:
        return self._crusade.guard

    @property
    def stats(self) -> RunStats:
        return self._crusade.stats

    _DROP_WINDOW_SEC = 300.0  # 2 x max_reconnects drops inside this window = the network is too poor

    def _handle_disconnect(self, obs: FrameObservation) -> ActionPlan | None:
        joined = " ".join(normalize_text(b.text) for b in obs.ocr_boxes)
        hit = next(
            (p for p in self._rules.disconnect_phrases if normalize_text(p) and normalize_text(p) in joined),
            None,
        )
        if hit is None:
            if self.stats.reconnect_attempts:
                # Reconnected: the limit is per outage. On the 降临 pages the game drops again a few
                # seconds after a good reconnect (live 2026-12-16 and 12-17: two ordinary frames, a
                # card click that worked, then the dialog again) - one ordinary page is enough.
                self._online_frames += len(obs.ocr_boxes) >= 6
                if is_on_main_lobby(obs) or self._online_frames >= 1:
                    self.stats.reconnect_attempts = 0
            return None
        self._online_frames = 0
        window = self._DROP_WINDOW_SEC
        recent = [t for t in self._drop_times if obs.timestamp - t <= window]
        too_many = len(recent) >= 2 * self._config.max_reconnects
        if self.stats.reconnect_attempts >= self._config.max_reconnects or too_many:
            why = (
                f"网络太不稳：{int(window // 60)} 分钟内断线 {len(recent)} 次"
                if too_many
                else f"网络断线，连续重连 {self._config.max_reconnects} 次仍未恢复"
            )
            self.stats.stop_reason = StopReason.RECONNECT_LIMIT
            self.stats.report.is_alert = True
            self.stats.report.record_task(self.current_task_key(), status="failed", skip_reason=f"{why}，已安全停机")
            return ActionPlan(
                kind=ActionKind.STOP,
                state=ScreenState.DISCONNECT_MODAL,
                reason=f"断线重连次数已达上限（{why}），安全停机",
                stop_reason=StopReason.RECONNECT_LIMIT,
            )
        ok = find_box(obs, tuple(self._rules.buttons.confirm_non_spend), exact=True)
        if ok is None:
            return ActionPlan(
                kind=ActionKind.WAIT,
                state=ScreenState.DISCONNECT_MODAL,
                reason=f"检测到断线提示「{hit}」，等待确认按钮出现",
                wait_sec=self._rules.timings.reconnect_wait_sec,
            )
        self.stats.reconnect_attempts += 1
        self.stats.reconnects_total += 1
        # Drops close together: give the connection a little longer before looking again.
        close = sum(1 for t in self._drop_times if obs.timestamp - t <= 60.0)
        self._drop_times.append(obs.timestamp)
        wait = min(self._rules.timings.reconnect_wait_sec * (1 + close), 15.0)
        return ActionPlan(
            kind=ActionKind.CLICK,
            state=ScreenState.DISCONNECT_MODAL,
            reason=(
                f"检测到断线提示「{hit}」，点「{ok.text}」重新连线"
                f"（这次断线第 {self.stats.reconnect_attempts}/{self._config.max_reconnects} 次，"
                f"本次运行共 {self.stats.reconnects_total} 次）"
            ),
            target_px=ok.bbox.center,
            target_label=ok.text,
            matched_box=ok,
            wait_sec=wait,
        )

    def current_task_key(self) -> str:
        if self._pure_crusade_only:
            return "crusade"
        if self._task_idx < len(self._queue):
            return self._queue[self._task_idx]
        return self._queue[-1]

    def note_user_stop(self) -> None:
        """The user pressed 停止: the task still in progress is paused, not done (its report entry
        may already say 完成 from the stages it cleared before the stop)."""
        if not self._pure_crusade_only and self._task_idx >= len(self._queue):
            return  # every task had already finished
        key = self.current_task_key()
        if key != "wakeup":
            self.stats.report.record_task(key, status="paused", skip_reason="你手动停止时这项还没做完")

    # Back / Home in a row without reaching the lobby before the run stops. A deep page needs a
    # handful; 40 is about three minutes (live 2026-12-17: 298 such clicks on the defeat page used
    # every awards item's budget in turn, and the report only said each item "did not finish").
    _BLIND_NAV_LIMIT = 40

    def decide(self, observation: FrameObservation) -> ActionPlan:
        plan = self._decide(observation)
        if plan.kind == ActionKind.CLICK and plan.target_label in ("返回主页", "返回") and not is_on_main_lobby(observation):
            self._blind_nav_clicks += 1
        elif plan.kind == ActionKind.CLICK or is_on_main_lobby(observation):
            self._blind_nav_clicks = 0
        if self._blind_nav_clicks < self._BLIND_NAV_LIMIT:
            return plan
        texts = "、".join(b.text for b in observation.ocr_boxes[:6]) or "（没认出字）"
        why = f"连续点了 {self._blind_nav_clicks} 次左上返回/右上主页都没回到大厅，这个画面没有这两个键（画面上的字：{texts}）"
        self.stats.stop_reason = StopReason.STUCK_TIMEOUT
        self.stats.report.is_alert = True
        self.stats.report.record_task(self.current_task_key(), status="failed", skip_reason=why)
        return ActionPlan(
            kind=ActionKind.STOP,
            state=ScreenState.UNKNOWN,
            reason=f"{why}，停机保存现场",
            stop_reason=StopReason.STUCK_TIMEOUT,
        )

    def _decide(self, observation: FrameObservation) -> ActionPlan:
        # Fast-path: pure Crusade run behaves identically to CrusadeStateMachine + populates ExecutionReport!
        if self._pure_crusade_only:
            self.stats.active_task_key = "crusade"
            plan = self._crusade.decide(observation)
            self._sync_crusade_report(plan)
            return plan

        self.stats.ticks += 1

        # 0. Browser WebGL native Out-of-Memory / crash alert guard (always highest priority)
        if observation.browser_alert_text:
            self.stats.stop_reason = StopReason.WEBGL_CRASH
            self.stats.report.is_alert = True
            self.stats.report.record_task(
                self.current_task_key(),
                status="failed",
                skip_reason=f"网页版 WebGL 内存溢出崩溃：{observation.browser_alert_text}",
            )
            return ActionPlan(
                kind=ActionKind.STOP,
                state=ScreenState.UNKNOWN,
                reason=f"检测到浏览器 WebGL 崩溃弹窗（{observation.browser_alert_text}），已安全停机",
                stop_reason=StopReason.WEBGL_CRASH,
            )

        # 1. Layer 1 global safety inspection (stamina exhausted / diamond spend modal / promo popup)
        finding = self.guard.inspect_screen(observation)
        if finding.blocking_state == ScreenState.SPEND_MODAL_BLOCKED:
            self.stats.safety_blocks += 1
            self.stats.stop_reason = StopReason.DIAMOND_GUARD
            self.stats.report.is_alert = True
            self.stats.report.record_task(
                self.current_task_key(),
                status="failed",
                skip_reason=f"触发钻石消费护栏拦截：{finding.reason}",
            )
            return ActionPlan(
                kind=ActionKind.STOP,
                state=ScreenState.SPEND_MODAL_BLOCKED,
                reason=finding.reason,
                stop_reason=StopReason.DIAMOND_GUARD,
            )

        # 1b. Network-drop dialog ("目前网路不稳断线了，请按「确认」重新连线。"). Every task needs this,
        # not only crusade (live 2026-12-12: the mail step waited 15 frames on it and gave up).
        reconnect = self._handle_disconnect(observation)
        if reconnect is not None:
            return reconnect

        if finding.blocking_state == ScreenState.STAMINA_EXHAUSTED:
            cur_key = self.current_task_key()
            # Stamina ran out while farming: close the dialog and continue with 0-stamina tail
            # tasks (e.g. `awards`). The dialog only offers 购买体力 / 使用道具 plus a close
            # icon, so we never click anything but the close control.
            if cur_key in _STAMINA_TASKS and self._has_zero_stamina_tail_tasks():
                self._stamina_drained = True
                self.stats.report.record_task(
                    cur_key,
                    status="partial",
                    skip_reason="体力已耗尽（按安全策略不买钻/不吃药），自动结束耗体刷图并前往领取日常奖励",
                )
                self._advance_to_next_zero_stamina_task()
            if self._stamina_drained and self._stamina_dismiss_attempts < 3 and self._stamina_dismiss_total < 8:
                plan = dismiss_stamina_popup(observation)
                if plan is not None:
                    self._stamina_dismiss_attempts += 1
                    self._stamina_dismiss_total += 1
                    self.stats.last_state = plan.state
                    return plan

            self.stats.stop_reason = StopReason.STAMINA_EXHAUSTED
            self.stats.report.record_task(
                cur_key,
                status="partial",
                skip_reason="体力不足，已按安全策略自动停机（不买钻、不自动喝药）",
            )
            self._record_remaining_tasks_skipped("体力耗尽停机，未执行", include_current=self._stamina_drained)
            return ActionPlan(
                kind=ActionKind.STOP,
                state=ScreenState.STAMINA_EXHAUSTED,
                reason=finding.reason,
                stop_reason=StopReason.STAMINA_EXHAUSTED,
            )
        self._stamina_dismiss_attempts = 0

        if finding.blocking_state == ScreenState.PROMO_POPUP:
            # Delegate promo safe-close search to CrusadeStateMachine
            return self._crusade.decide(observation)

        # 2. Dispatch active task in queue
        return self._dispatch_queue(observation)

    def _has_zero_stamina_tail_tasks(self) -> bool:
        return any(t in _ZERO_STAMINA_TASKS for t in self._queue[self._task_idx + 1 :])

    def _record_remaining_tasks_skipped(self, reason: str, *, include_current: bool = False) -> None:
        start = self._task_idx if include_current else self._task_idx + 1
        for k in self._queue[start:]:
            if k != "wakeup":
                self.stats.report.record_task(k, status="skipped", skip_reason=reason)

    def on_run_end(self) -> None:
        """The run stops (any reason): let the task in progress add what it knows to the report."""
        hook = getattr(self._active_handler, "on_run_end", None)
        if callable(hook):
            hook()

    def _advance_to_next_zero_stamina_task(self) -> None:
        self._handoff_ticks = 0
        self._active_handler = None
        self._task_idx += 1
        while self._task_idx < len(self._queue) and self._queue[self._task_idx] not in _ZERO_STAMINA_TASKS:
            skipped_k = self._queue[self._task_idx]
            self.stats.report.record_task(
                skipped_k,
                status="skipped",
                skip_reason="因体力已耗尽，跳过此耗体任务",
            )
            self._task_idx += 1

    def _advance_task(self) -> None:
        if self._task_idx < len(self._queue) and self._queue[self._task_idx] != "wakeup":
            self._handoff_ticks = 0
        if self._stamina_drained:
            # Stamina is gone for the rest of the run: never start another stamina task
            # (live 2026-12-11: crusade after arena reopened the 购买体力 dialog 262 times).
            self._advance_to_next_zero_stamina_task()
            return
        self._active_handler = None
        self._task_idx += 1

    def _handoff_to_lobby(self, obs: FrameObservation) -> ActionPlan | None:
        if self._handoff_ticks is None or self._task_idx >= len(self._queue):
            return None
        if is_on_main_lobby(obs) or self._handoff_ticks >= 10:
            self._handoff_ticks = None
            return None
        self._handoff_ticks += 1
        pop = try_dismiss_reward_or_popup(obs, self.guard, state=ScreenState.LOBBY_NAV)
        if pop is not None:
            return pop
        nxt = TASK_TITLES_ZH.get(self._queue[self._task_idx], self._queue[self._task_idx])
        return navigate_back_to_lobby(
            obs, self.guard, purpose_zh=f"回大厅后开始「{nxt}」", step_count=self._handoff_ticks
        )

    def _instantiate_handler(self, task_key: str) -> object | None:
        if task_key == "banquet_idle":
            return RewardsStateMachine(self._config, self.guard, "banquet_idle", self.stats.report)
        if task_key == "awards":
            return RewardsStateMachine(self._config, self.guard, "awards", self.stats.report)
        if task_key in ("material", "relic", "universal_stages", "advent_events"):
            return FarmingStateMachine(
                self._config,
                self.guard,
                self._crusade,
                task_key,  # type: ignore[arg-type]
                self.stats.report,
            )
        if task_key == "arena":
            return ArenaStateMachine(self._config, self.guard, self.stats.report)
        return None

    def _dispatch_queue(self, obs: FrameObservation) -> ActionPlan:
        while self._task_idx < len(self._queue):
            t_key = self._queue[self._task_idx]
            self.stats.active_task_key = t_key

            handoff = self._handoff_to_lobby(obs)
            if handoff is not None:
                self.stats.last_state = handoff.state
                return handoff

            if t_key == "wakeup":
                plan = self._decide_wakeup(obs)
                if plan is not None:
                    self.stats.last_state = plan.state
                    return plan
                self._advance_task()
                continue

            if t_key == "crusade":
                # Undo outer tick increment since CrusadeStateMachine increments stats.ticks internally
                self.stats.ticks = max(self.stats.ticks - 1, 0)
                plan = self._crusade.decide(obs)
                self._sync_crusade_report(plan)
                if plan.kind == ActionKind.STOP and plan.stop_reason in (
                    StopReason.MAX_STAGES_REACHED,
                    StopReason.TARGET_STAGE_REACHED,
                    StopReason.CHAPTER_END,
                ):
                    # Natural completion of Crusade -> proceed to remaining tasks (like `awards`!)
                    if self._task_idx + 1 < len(self._queue):
                        self._advance_task()
                        self.stats.stop_reason = StopReason.NONE
                        return navigate_back_to_lobby(obs, self.guard, purpose_zh="主线讨伐完成，前往下一项任务")
                if plan.kind == ActionKind.STOP and plan.stop_reason in (
                    StopReason.THREE_STAR_INCOMPLETE,
                    StopReason.DEFEAT_LIMIT,
                ) and self._task_idx + 1 < len(self._queue):
                    # Crusade's own pause rules stop the push only (live 2026-12-11: a 2★ clear
                    # paused the whole daily run before 领奖励). Already reported as paused above.
                    self._advance_task()
                    self.stats.stop_reason = StopReason.NONE
                    return navigate_back_to_lobby(
                        obs, self.guard, purpose_zh=f"主线讨伐暂停（{plan.stop_reason.zh_label}），继续下一项任务"
                    )
                return plan

            if self._active_handler is None:
                self._active_handler = self._instantiate_handler(t_key)

            handler = self._active_handler
            if handler is None:
                self._advance_task()
                continue

            plan = handler.decide(obs)  # type: ignore[attr-defined]
            if plan is not None:
                self.stats.last_state = plan.state
                if plan.kind == ActionKind.STOP:
                    self.stats.stop_reason = plan.stop_reason
                return plan

            # Current task completed all its sub-items!
            self._advance_task()

        self.stats.stop_reason = StopReason.ALL_TASKS_DONE
        self.stats.last_state = ScreenState.LOBBY_NAV
        return ActionPlan(
            kind=ActionKind.STOP,
            state=ScreenState.LOBBY_NAV,
            reason=f"已按顺序完成全部 {len(self._queue)} 项已勾选任务",
            stop_reason=StopReason.ALL_TASKS_DONE,
        )

    def _decide_wakeup(self, obs: FrameObservation) -> ActionPlan | None:
        self._wakeup_ticks += 1
        pop = try_dismiss_reward_or_popup(obs, self.guard, state=ScreenState.LOBBY_NAV)
        if pop is not None and self._wakeup_ticks <= 6:
            return pop
        if is_on_main_lobby(obs) or self._wakeup_ticks >= 4:
            self.stats.report.record_task(
                "wakeup",
                status="completed",
                action="已定位游戏画面并清理开屏弹窗",
            )
            return None
        return navigate_back_to_lobby(obs, self.guard, purpose_zh="唤醒定位游戏大厅", step_count=self._wakeup_ticks)

    def _sync_crusade_report(self, plan: ActionPlan) -> None:
        s = self._crusade.stats
        if s.stages_cleared > 0:
            # One running total, not a line per win (live 2026-12-16: 「累计通关 1 关」…「5 关」 five lines).
            done = next((t for t in self.stats.report.task_summaries if t.task_key == "crusade"), None)
            if done is not None:
                done.actions_done = [a for a in done.actions_done if not a.startswith("主线讨伐累计通关")]
                done.rewards_gained = [
                    r for r in done.rewards_gained if not (r.startswith("主线通关奖励") or r == "主线关卡通关掉落")
                ]
            self.stats.report.record_task(
                "crusade",
                status="completed",
                action=f"主线讨伐累计通关 {s.stages_cleared} 关（跳过已满三星 {s.skipped_three_star_stages} 关，自动换阵 {s.team_swaps} 次）",
                reward=f"主线通关奖励（领取章节星数宝箱 {s.star_chests_claimed} 个）" if s.star_chests_claimed > 0 else "主线关卡通关掉落",
            )
        if plan.kind == ActionKind.STOP and plan.stop_reason not in (
            StopReason.NONE,
            StopReason.ALL_TASKS_DONE,
            StopReason.MAX_STAGES_REACHED,
            StopReason.TARGET_STAGE_REACHED,
        ):
            st_kind = "paused" if plan.stop_reason == StopReason.THREE_STAR_INCOMPLETE else "partial"
            self.stats.report.record_task(
                "crusade",
                status=st_kind,
                skip_reason=f"{plan.stop_reason.zh_label}（{TASK_TITLES_ZH['crusade']}）",
            )
