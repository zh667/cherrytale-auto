from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Literal, Protocol

from PIL import Image

from cherrytale_auto.adapters.storage import RunStorage
from cherrytale_auto.domain.config_loader import CrusadeRules
from cherrytale_auto.domain.models import (
    ActionKind,
    ActionPlan,
    FrameObservation,
    RunConfig,
    RunStats,
    StopReason,
)
from cherrytale_auto.domain.state_machine import CrusadeStateMachine
from cherrytale_auto.vision.frame_utils import is_mostly_black, render_debug_overlay


class WindowController(Protocol):
    def is_valid(self) -> bool: ...
    def is_minimized(self) -> bool: ...
    def capture(self) -> Image.Image: ...
    def click(
        self,
        client_x: int,
        client_y: int,
        *,
        mode: Literal["background", "foreground"] = "background",
        jitter_px: int = 4,
    ) -> tuple[int, int]: ...


class OcrProvider(Protocol):
    def observe(
        self, image: Image.Image, *, timestamp: float | None = None
    ) -> FrameObservation: ...


LogCallback = Callable[[str, str], None]
StateCallback = Callable[[RunStats, ActionPlan], None]
PreviewCallback = Callable[[Image.Image], None]


class CrusadeRunner:
    """Orchestrates capture -> OCR -> state machine -> hard diamond guard -> click."""

    def __init__(
        self,
        *,
        window: WindowController,
        ocr: OcrProvider,
        rules: CrusadeRules,
        config: RunConfig,
        storage: RunStorage | None = None,
        on_log: LogCallback | None = None,
        on_state: StateCallback | None = None,
        on_preview: PreviewCallback | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._window = window
        self._ocr = ocr
        self._rules = rules
        self._config = config
        self._storage = storage
        self._on_log = on_log
        self._on_state = on_state
        self._on_preview = on_preview
        self._clock = clock
        self._machine = CrusadeStateMachine(rules, config)
        self._stop_event = threading.Event()

    @property
    def stats(self) -> RunStats:
        return self._machine.stats

    def request_stop(self) -> None:
        self._stop_event.set()

    def _emit_log(self, level: str, message: str) -> None:
        if self._storage is not None:
            self._storage.append_log(level, message)
        if self._on_log is not None:
            self._on_log(level, message)

    def _sleep_interruptible(self, seconds: float) -> bool:
        """Sleep up to `seconds`; returns True if stop was requested."""
        if seconds <= 0:
            return self._stop_event.is_set()
        return self._stop_event.wait(timeout=seconds)

    def step_once(self) -> ActionPlan:
        """Execute a single capture -> observe -> decide -> verify -> act tick."""
        if not self._window.is_valid():
            plan = ActionPlan(
                kind=ActionKind.STOP,
                state=self.stats.last_state,
                reason="目标游戏窗口已关闭或失效，停止运行",
                stop_reason=StopReason.WINDOW_LOST,
            )
            self.stats.stop_reason = StopReason.WINDOW_LOST
            self._emit_log("ERROR", plan.reason)
            if self._on_state:
                self._on_state(self.stats, plan)
            return plan

        if self._window.is_minimized():
            plan = ActionPlan(
                kind=ActionKind.STOP,
                state=self.stats.last_state,
                reason="目标窗口已被最小化，无法后台截图，请恢复窗口后再启动",
                stop_reason=StopReason.WINDOW_LOST,
            )
            self.stats.stop_reason = StopReason.WINDOW_LOST
            self._emit_log("WARN", plan.reason)
            if self._on_state:
                self._on_state(self.stats, plan)
            return plan

        image = self._window.capture()
        black, ratio = is_mostly_black(image)
        if black:
            self._emit_log(
                "WARN",
                f"当前截屏几乎全黑 (非黑像素比例={ratio:.3f})，请检查窗口是否被系统挂起或最小化",
            )

        observation = self._ocr.observe(image, timestamp=self._clock())
        plan = self._machine.decide(observation)

        guard_blocked = False
        if plan.kind == ActionKind.CLICK:
            verdict = self._machine.guard.verify_click(observation, plan)
            if not verdict.allowed:
                guard_blocked = True
                self.stats.safety_blocks += 1
                self.stats.stop_reason = StopReason.DIAMOND_GUARD
                plan = ActionPlan(
                    kind=ActionKind.STOP,
                    state=plan.state,
                    reason=f"[钻石/消费硬护栏拦截] {verdict.reason}",
                    target_px=plan.target_px,
                    target_label=plan.target_label,
                    stop_reason=StopReason.DIAMOND_GUARD,
                    matched_box=plan.matched_box,
                )
                self._emit_log("SAFETY", plan.reason)
                if self._storage is not None:
                    ann = render_debug_overlay(image, observation, plan, guard_blocked=True)
                    self._storage.save_capture(
                        "safety_block",
                        image,
                        annotated_image=ann,
                        observation=observation,
                        extra_meta={"reason": plan.reason, "matched_terms": verdict.matched_terms},
                    )
            elif self._config.dry_run:
                self.stats.clicks_dry_run += 1
                self._emit_log(
                    "DRYRUN",
                    f"[{plan.state.value}] {plan.reason} -> 计划点击 {plan.target_px} (未执行)",
                )
            else:
                assert plan.target_px is not None
                actual = self._window.click(
                    plan.target_px[0],
                    plan.target_px[1],
                    mode=self._config.input_mode,
                    jitter_px=self._config.click_jitter_px,
                )
                self.stats.clicks_executed += 1
                self._emit_log(
                    "ACTION",
                    f"[{plan.state.value}] {plan.reason} -> 点击 {actual} ({self._config.input_mode})",
                )
        elif plan.kind == ActionKind.STOP:
            level = (
                "SAFETY"
                if plan.stop_reason in (StopReason.DIAMOND_GUARD, StopReason.STAMINA_EXHAUSTED)
                else "INFO"
            )
            self._emit_log(level, f"[{plan.state.value}] {plan.reason}")
            if self._storage is not None and plan.stop_reason in (
                StopReason.DIAMOND_GUARD,
                StopReason.STAMINA_EXHAUSTED,
                StopReason.STUCK_TIMEOUT,
                StopReason.DEFEAT_LIMIT,
            ):
                ann = render_debug_overlay(image, observation, plan, guard_blocked=guard_blocked)
                self._storage.save_capture(
                    f"stop_{plan.stop_reason.value}",
                    image,
                    annotated_image=ann,
                    observation=observation,
                    extra_meta={"stop_reason": plan.stop_reason.value, "reason": plan.reason},
                )
        else:
            self._emit_log("INFO", f"[{plan.state.value}] {plan.reason}")

        annotated: Image.Image | None = None
        if self._on_preview is not None or self._config.save_debug_frames:
            annotated = render_debug_overlay(image, observation, plan, guard_blocked=guard_blocked)
            if self._on_preview is not None:
                self._on_preview(annotated)
            if self._config.save_debug_frames and self._storage is not None:
                self._storage.save_capture(
                    f"tick_{self.stats.ticks:04d}_{plan.state.value}",
                    image,
                    annotated_image=annotated,
                    observation=observation,
                    extra_meta={"kind": plan.kind.value, "reason": plan.reason},
                )

        if self._on_state is not None:
            self._on_state(self.stats, plan)
        return plan

    def run(self) -> RunStats:
        """Run tick loop until stop_event is set or state machine halts."""
        mode_tag = "只读干跑模式 (Dry-Run)" if self._config.dry_run else f"自动执行 ({self._config.input_mode})"
        self._emit_log(
            "INFO",
            f"任务启动：{mode_tag} | 钻石消费护栏=强制开启 | 体力策略=不足即停机",
        )
        while not self._stop_event.is_set():
            try:
                plan = self.step_once()
            except Exception as exc:
                self.stats.stop_reason = StopReason.WINDOW_LOST
                self._emit_log("ERROR", f"运行异常，已安全停机: {exc}")
                break

            if plan.kind == ActionKind.STOP:
                break

            wait_sec = max(plan.wait_sec, 0.2)
            if self._sleep_interruptible(wait_sec):
                self.stats.stop_reason = StopReason.USER_STOPPED
                self._emit_log("INFO", "收到用户停止指令，任务已安全结束")
                break

        if self._stop_event.is_set() and self.stats.stop_reason == StopReason.NONE:
            self.stats.stop_reason = StopReason.USER_STOPPED
            self._emit_log("INFO", "收到用户停止指令，任务已安全结束")

        self._emit_log(
            "INFO",
            (
                f"任务结束 | 停止原因={self.stats.stop_reason.value} | "
                f"通关={self.stats.stages_cleared} | 战败={self.stats.total_defeats} | "
                f"点击={self.stats.clicks_executed} (干跑={self.stats.clicks_dry_run}) | "
                f"安全拦截={self.stats.safety_blocks}"
            ),
        )
        return self.stats
