from __future__ import annotations

import threading
import time
import traceback
from dataclasses import replace
from collections.abc import Callable
from typing import Literal, Protocol

from PIL import Image

from cherrytale_auto.adapters.storage import RunStorage, save_advent_events
from cherrytale_auto.adapters.windows_notifier import (
    NotificationSendResult,
    save_markdown_report,
    send_windows_toast,
)
from cherrytale_auto.domain.config_loader import CrusadeRules
from cherrytale_auto.domain.daily_models import TASK_TITLES_ZH
from cherrytale_auto.domain.debug_snapshot import format_snapshot, machine_snapshot
from cherrytale_auto.domain.models import (
    ActionKind,
    ActionPlan,
    FrameObservation,
    RunConfig,
    RunStats,
    ScreenState,
    StopReason,
)
from cherrytale_auto.domain.suite_coordinator import DailySuiteStateMachine
from cherrytale_auto.vision.frame_utils import frame_drift, is_mostly_black, render_debug_overlay


# Frames in a row with the canvas not completely visible before stopping (about 10-20 s).
VIEWPORT_INCOMPLETE_FRAMES = 6
# Checks in a row with the session locked before stopping (a UAC prompt passes in a moment).
SESSION_LOCKED_CHECKS = 3
# A slow read (busy PC) can describe a page that is already gone; see `_stale_frame_gate`.
STALE_CHECK_OCR_MS = 3000
STALE_DRIFT = 25.0
STALE_MAX_SKIPS = 2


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
    def drag(self, x0: int, y0: int, x1: int, y1: int, *, steps: int = 15) -> None: ...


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
        dispatch_os_toast: bool = False,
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
        self._dispatch_os_toast = dispatch_os_toast
        self._machine = DailySuiteStateMachine(rules, config)
        self._stop_event = threading.Event()
        self._started_at: float | None = None
        self._prev_frame_hash: str = ""
        self._incomplete_frames = 0
        self._locked_checks = 0
        self._still_since_ts: float | None = None
        self._stale_skips = 0
        self._stale_check_ocr_ms = STALE_CHECK_OCR_MS

    @property
    def stats(self) -> RunStats:
        return self._machine.stats

    def request_stop(self) -> None:
        self._stop_event.set()

    def _emit_log(self, level: str, message: str, **extra: object) -> None:
        if self._storage is not None:
            self._storage.append_log(level, message, **extra)
        if self._on_log is not None:
            self._on_log(level, message)

    def _sleep_interruptible(self, seconds: float) -> bool:
        """Sleep up to `seconds`; returns True if stop was requested."""
        if seconds <= 0:
            return self._stop_event.is_set()
        return self._stop_event.wait(timeout=seconds)

    def _log_decision_detail(self, tick_no: int, obs: FrameObservation, plan: ActionPlan) -> dict:
        """Per-tick DEBUG line (log files only, not the UI): machine state, plan target, signals.

        Lets a run be diagnosed afterwards: which sub-step/counters the machine was in, where it
        meant to click, and which 领取 buttons were lit/grey and where reward badges were seen.
        """
        snap = machine_snapshot(self._machine)
        vp = obs.viewport

        def norm(px: tuple[int, int] | None) -> list[float] | None:
            if px is None or vp.width <= 0 or vp.height <= 0:
                return None
            return [round((px[0] - vp.left) / vp.width, 3), round((px[1] - vp.top) / vp.height, 3)]

        buttons = [[round(x, 3), round(y, 3), bool(lit)] for x, y, lit in obs.claim_buttons]
        badges = [[round(x, 3), round(y, 3)] for x, y in obs.reward_badges]
        meta = {
            "machine": snap,
            "plan_kind": plan.kind.value,
            "plan_label": plan.target_label,
            "plan_target_norm": norm(plan.target_px),
            "plan_drag_to_norm": norm(plan.drag_to_px),
            "claim_buttons": buttons,
            "reward_badges": badges,
        }
        if self._storage is not None:
            tgt = meta["plan_target_norm"]
            sig = []
            if buttons:
                sig.append("领取按钮=" + " ".join(f"({x:.2f},{y:.2f}){'亮' if lit else '灰'}" for x, y, lit in buttons))
            if badges:
                sig.append("角标=" + " ".join(f"({x:.2f},{y:.2f})" for x, y in badges))
            line = (
                f"第 {tick_no} 轮决策 | {plan.kind.value}"
                + (f"「{plan.target_label}」" if plan.target_label else "")
                + (f"@({tgt[0]:.3f},{tgt[1]:.3f})" if tgt else "")
                + (f" | {format_snapshot(snap)}" if snap else "")
                + (f" | {' | '.join(sig)}" if sig else "")
            )
            self._storage.append_log("DEBUG", line, tick=tick_no, **meta)
        return meta

    def _format_ocr_preview(self, observation: FrameObservation, limit: int = 8) -> str:
        if not observation.ocr_boxes:
            return "（当前画面未识别到清晰文字）"
        parts = [f"「{b.text}」" for b in observation.ocr_boxes[:limit]]
        more = len(observation.ocr_boxes) - limit
        suffix = f" 等共 {len(observation.ocr_boxes)} 处文字" if more > 0 else f"（共 {len(observation.ocr_boxes)} 处）"
        return "、".join(parts) + suffix

    def _session_lock_gate(self) -> ActionPlan | None:
        """Locked PC: the browser stops drawing, so wait briefly, then stop and say why."""
        check = getattr(self._window, "is_session_locked", None)
        try:
            locked = bool(check()) if callable(check) else False
        except Exception:
            locked = False
        if not locked:
            self._locked_checks = 0
            return None
        self._locked_checks += 1
        if self._locked_checks >= SESSION_LOCKED_CHECKS:
            self.stats.stop_reason = StopReason.SESSION_LOCKED
            plan = ActionPlan(
                kind=ActionKind.STOP,
                state=self.stats.last_state,
                reason="电脑锁屏了，没有点击",
                stop_reason=StopReason.SESSION_LOCKED,
            )
            self._emit_log("WARN", f"{plan.reason}（停机原因：{plan.stop_reason.zh_label}）")
            return plan
        plan = ActionPlan(
            kind=ActionKind.WAIT,
            state=self.stats.last_state,
            reason=f"电脑好像锁屏了（第 {self._locked_checks} 次），先不点",
            wait_sec=2.0,
        )
        self._emit_log("WARN", plan.reason)
        return plan

    def _stale_frame_gate(self, image: Image.Image, observation: FrameObservation, ocr_ms: int) -> ActionPlan | None:
        """After a slow read, look at the game again before acting on what was read.

        Live 2026-12-15, PC busy (reads took 6-27 s): the page changed while a frame was read, so
        the 「返回」 arrow meant for it landed on the lobby's avatar (opened 帐号资讯) and the next
        click went nowhere; 2.5 minutes lost. The diamond guard also checks the frame that was read.
        A changed screen drops the frame (the state machine never sees it); at most
        `STALE_MAX_SKIPS` in a row, so a screen that never holds still is still played.
        """
        if ocr_ms < self._stale_check_ocr_ms or self._stale_skips >= STALE_MAX_SKIPS:
            self._stale_skips = 0
            return None
        try:
            drift = frame_drift(image, self._window.capture(), observation.viewport)
        except Exception:
            return None
        if drift < STALE_DRIFT:
            self._stale_skips = 0
            return None
        self._stale_skips += 1
        self.stats.ticks += 1  # a frame looked at, as the state machine counts its own
        return ActionPlan(
            kind=ActionKind.WAIT,
            state=self.stats.last_state,
            reason=f"这一帧识字花了 {ocr_ms / 1000:.1f} 秒，其间画面已经变了（差异 {drift:.0f}），不按它操作，重新看一次",
            wait_sec=0.2,
        )

    def _viewport_gate(self, observation: FrameObservation, black: bool) -> ActionPlan | None:
        """In a Chrome window whose game canvas is not completely visible, do not act on a guess.

        Offline simulation (2026-12-13, 35 frames): with the canvas cut by the window (window under
        ~920 px tall at 100 %, page zoomed to 125 %+, Windows scaling 125 %) the whole window is
        taken as the game and only about half the decisions match. Wait instead, then stop and say
        what to change. Black frames keep their own handling (page still loading).
        """
        if black or getattr(self._window, "kind", None) != "chrome" or observation.viewport_source != "fallback":
            self._incomplete_frames = 0
            return None
        self._incomplete_frames += 1
        self.stats.ticks += 1  # a frame looked at, as the state machine counts its own
        if self._incomplete_frames >= VIEWPORT_INCOMPLETE_FRAMES:
            self.stats.stop_reason = StopReason.VIEWPORT_INCOMPLETE
            return ActionPlan(
                kind=ActionKind.STOP,
                state=ScreenState.UNKNOWN,
                reason=f"连续 {self._incomplete_frames} 次在 Chrome 窗口里找不到完整的游戏画面，没有点击",
                stop_reason=StopReason.VIEWPORT_INCOMPLETE,
            )
        return ActionPlan(
            kind=ActionKind.WAIT,
            state=ScreenState.UNKNOWN,
            reason=(
                f"Chrome 窗口里没找到完整的游戏画面（第 {self._incomplete_frames} 次），先不点；"
                "窗口太小或网页放大了的话，请把窗口拉大或按 Ctrl+减号"
            ),
            wait_sec=self._config.poll_interval_sec,
        )

    def step_once(self) -> ActionPlan:
        """Execute a single capture -> observe -> decide -> verify -> act tick."""
        if not self._window.is_valid():
            plan = ActionPlan(
                kind=ActionKind.STOP,
                state=self.stats.last_state,
                reason="找不到目标游戏窗口（可能已经关闭），已自动停止",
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
                reason="目标游戏窗口被最小化了，最小化后系统会停止渲染画面；请恢复窗口（可用别的软件盖住）后再启动",
                stop_reason=StopReason.WINDOW_LOST,
            )
            self.stats.stop_reason = StopReason.WINDOW_LOST
            self._emit_log("WARN", plan.reason)
            if self._on_state:
                self._on_state(self.stats, plan)
            return plan

        locked_plan = self._session_lock_gate()
        if locked_plan is not None:
            if self._on_state:
                self._on_state(self.stats, locked_plan)
            return locked_plan

        t0 = time.perf_counter()
        image = self._window.capture()
        cap_ms = int((time.perf_counter() - t0) * 1000)

        black, ratio = is_mostly_black(image)
        if black:
            self._emit_log(
                "WARN",
                (
                    f"第 {self.stats.ticks + 1} 轮截屏几乎全黑（有效画面仅 {ratio * 100:.1f}%），"
                    "游戏可能还没加载出来，或者浏览器暂停了后台绘制"
                ),
            )

        t1 = time.perf_counter()
        now_ts = self._clock()
        observation = self._ocr.observe(image, timestamp=now_ts)
        ocr_ms = int((time.perf_counter() - t1) * 1000)

        # Track whether the frame changed visually so logs clearly explain waiting vs stuck
        if not self._prev_frame_hash or observation.frame_hash != self._prev_frame_hash:
            self._prev_frame_hash = observation.frame_hash
            self._still_since_ts = now_ts
            motion_desc = "画面有新变化"
        else:
            still_sec = max(now_ts - (self._still_since_ts or now_ts), 0.0)
            motion_desc = f"画面已静止 {still_sec:.1f} 秒"

        plan = (
            self._viewport_gate(observation, black)
            or self._stale_frame_gate(image, observation, ocr_ms)
            or self._machine.decide(observation)
        )
        tick_no = self.stats.ticks

        vp = observation.viewport
        vp_desc = (
            f"窗口 {image.width}x{image.height}（已定位游戏画布 {vp.width}x{vp.height}）"
            if (vp.width != image.width or vp.height != image.height)
            else f"窗口 {image.width}x{image.height}"
        )
        self._emit_log(
            "SCAN",
            (
                f"第 {tick_no} 轮观察 | {vp_desc} | {motion_desc} | "
                f"截屏 {cap_ms}ms + 识字 {ocr_ms}ms | 看到：{self._format_ocr_preview(observation)}"
            ),
            tick=tick_no,
            state=plan.state.value,
            ocr_count=len(observation.ocr_boxes),
        )

        debug_meta = self._log_decision_detail(tick_no, observation, plan)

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
                    reason=f"触发钻石/消费硬护栏：{verdict.reason}（已拒绝点击并立刻停机）",
                    target_px=plan.target_px,
                    target_label=plan.target_label,
                    stop_reason=StopReason.DIAMOND_GUARD,
                    matched_box=plan.matched_box,
                )
                self._emit_log("SAFETY", f"【安全护栏紧急拦截】{plan.reason}")
                if self._storage is not None:
                    ann = render_debug_overlay(image, observation, plan, guard_blocked=True)
                    saved = self._storage.save_capture(
                        "safety_block",
                        image,
                        annotated_image=ann,
                        observation=observation,
                        extra_meta={"reason": plan.reason, "matched_terms": verdict.matched_terms},
                    )
                    self._emit_log(
                        "SAFETY",
                        f"已保留拦截现场截图便于核查：{saved.get('annotated') or saved.get('raw')}",
                    )
            elif self._config.dry_run:
                self.stats.clicks_dry_run += 1
                self._emit_log(
                    "GUARD",
                    f"安全复核通过：整屏与落点周围均无钻石/购买/储值字样，允许操作「{plan.target_label or '目标'}」",
                )
                self._emit_log(
                    "DRYRUN",
                    (
                        f"【{plan.state.zh_label}】{plan.reason} → "
                        f"只读演练不实际点击（若正式运行将点击坐标 {plan.target_px}，随后等待 {plan.wait_sec:.1f} 秒）"
                    ),
                )
            else:
                assert plan.target_px is not None
                self._emit_log(
                    "GUARD",
                    f"安全复核通过：整屏与落点周围均无钻石/购买/储值字样，准备点击「{plan.target_label or '目标'}」",
                )
                actual = self._window.click(
                    plan.target_px[0],
                    plan.target_px[1],
                    mode=self._config.input_mode,
                    jitter_px=self._config.click_jitter_px,
                )
                self.stats.clicks_executed += 1
                mode_zh = "后台静默点击（不抢鼠标）" if self._config.input_mode == "background" else "前台模拟点击"
                self._emit_log(
                    "ACTION",
                    (
                        f"【{plan.state.zh_label}】{plan.reason} → "
                        f"已执行{mode_zh}，落点 {actual}（目标中心 {plan.target_px}），"
                        f"等待 {plan.wait_sec:.1f} 秒观察界面切换"
                    ),
                    click_px=list(actual),
                )
        elif plan.kind == ActionKind.DRAG:
            # Both ends must pass the click guard (the release lands on whatever is under the end).
            assert plan.target_px is not None and plan.drag_to_px is not None
            refused = next(
                (
                    v
                    for v in (
                        self._machine.guard.verify_click(observation, replace(plan, kind=ActionKind.CLICK, target_px=pt))
                        for pt in (plan.target_px, plan.drag_to_px)
                    )
                    if not v.allowed
                ),
                None,
            )
            if refused is not None:
                # A refused drag is decided again on the next frame and refused again; live
                # 2026-12-12 that went on until the run was killed. Stop like a refused click.
                self.stats.safety_blocks += 1
                self.stats.stop_reason = StopReason.DIAMOND_GUARD
                self._emit_log("SAFETY", f"【{plan.state.zh_label}】拖动被护栏拒绝：{refused.reason}（未拖动，已停机）")
                plan = ActionPlan(
                    kind=ActionKind.STOP,
                    state=plan.state,
                    reason=f"拖动「{plan.target_label}」被护栏拒绝：{refused.reason}（未拖动并停机）",
                    stop_reason=StopReason.DIAMOND_GUARD,
                )
            elif self._config.dry_run:
                self._emit_log("DRYRUN", f"【{plan.state.zh_label}】{plan.reason} → 只读演练不实际拖动")
            else:
                self._window.drag(*plan.target_px, *plan.drag_to_px)
                self._emit_log(
                    "ACTION",
                    f"【{plan.state.zh_label}】{plan.reason} → 已从 {plan.target_px} 拖到 {plan.drag_to_px}",
                )
        elif plan.kind == ActionKind.STOP:
            level = (
                "SAFETY"
                if plan.stop_reason in (StopReason.DIAMOND_GUARD, StopReason.STAMINA_EXHAUSTED)
                else "INFO"
            )
            self._emit_log(
                level,
                f"【{plan.state.zh_label}】{plan.reason}（停机原因：{plan.stop_reason.zh_label}）",
            )
            if self._storage is not None and plan.stop_reason in (
                StopReason.DIAMOND_GUARD,
                StopReason.STAMINA_EXHAUSTED,
                StopReason.STUCK_TIMEOUT,
                StopReason.DEFEAT_LIMIT,
                StopReason.THREE_STAR_INCOMPLETE,
                StopReason.WEBGL_CRASH,
                StopReason.VIEWPORT_INCOMPLETE,
            ):
                ann = render_debug_overlay(image, observation, plan, guard_blocked=guard_blocked)
                saved = self._storage.save_capture(
                    f"stop_{plan.stop_reason.value}",
                    image,
                    annotated_image=ann,
                    observation=observation,
                    extra_meta={"stop_reason": plan.stop_reason.value, "reason": plan.reason},
                )
                self._emit_log(
                    "INFO",
                    f"停机现场截图已保存：{saved.get('annotated') or saved.get('raw')}",
                )
        else:
            self._emit_log(
                "INFO",
                f"【{plan.state.zh_label}】{plan.reason}（{plan.wait_sec:.1f} 秒后再看一次）",
            )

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
                    extra_meta={"kind": plan.kind.value, "reason": plan.reason, **debug_meta},
                )

        if self._on_state is not None:
            self._on_state(self.stats, plan)
        return plan

    def run(self) -> RunStats:
        """Run tick loop until stop_event is set or state machine halts."""
        self._started_at = self._clock()
        mode_zh = (
            "只读演练模式（只看画面做判断，绝不点鼠标）"
            if self._config.dry_run
            else (
                "后台自动推图（不抢焦点/不移动物理鼠标）"
                if self._config.input_mode == "background"
                else "前台自动推图（短暂接管鼠标并自动归位）"
            )
        )
        max_stage_desc = (
            f"最多推 {self._config.max_stages} 关"
            if self._config.max_stages > 0
            else "持续推进直到体力耗尽或章节结束"
        )
        target_desc = (
            f"终点章节={self._config.target_area_code.strip()}"
            if self._config.target_area_code.strip()
            else "终点章节=不限"
        )
        post_zh = {
            "none": "无动作",
            "return_home": "安全返回主页",
            "beep": "系统提示音通知",
        }.get(self._config.post_action, self._config.post_action)
        active_tasks = self._config.daily.ordered_active_tasks()
        if set(active_tasks) <= {"wakeup", "crusade"}:
            self._emit_log("SUMMARY", "========== 开始主线讨伐任务 ==========")
        else:
            queue_zh = " → ".join(TASK_TITLES_ZH.get(k, k) for k in active_tasks)
            self._emit_log("SUMMARY", f"========== 开始自动化队列：{queue_zh} ==========")
        self._emit_log("INFO", f"运行模式：{mode_zh}")
        part_zh = {
            "auto": "自动选部（优先第一部，100%后推第二部）",
            "part1": "指定第一部",
            "part2": "指定第二部",
        }.get(self._config.crusade_part, self._config.crusade_part)
        sweep_zh = "从头查漏补星(1-1起)" if self._config.sweep_from_start else "推进当前/最新主线"
        strat_zh = (
            "三星优先("
            + ("未满三星直接暂停" if self._config.incomplete_three_star_action == "pause" else "未满三星跳过找下一关")
            + ")"
            if (self._config.clear_strategy == "three_star" or self._config.sweep_from_start)
            else "推图优先(过关就行)"
        )
        team_zh = (
            "一键组队(战力优先)"
            if self._config.team_build_mode == "auto_power"
            else "玩家自选阵容(保留当前队)"
        )
        self._emit_log(
            "INFO",
            (
                f"推进规则：{part_zh} | 模式={sweep_zh} | 策略={strat_zh} | 阵容={team_zh} | "
                f"{max_stage_desc} | {target_desc} | "
                f"唤醒导航={'开' if self._config.enable_wakeup_nav else '关'} | "
                f"跳过满三星={'开' if self._config.skip_three_star_stages else '关'} | "
                f"三星属性自动配队={'开' if self._config.auto_adjust_team else '关'} | "
                f"章节星数宝箱={'开' if self._config.claim_star_chests else '关'} | "
                f"连续战败 {self._config.max_consecutive_defeats} 次停机 | "
                f"自动跳剧情={'开' if self._config.auto_skip_story else '关'} | "
                f"完成后={post_zh}"
            ),
        )
        self._emit_log(
            "GUARD",
            "安全底线已锁定：严禁任何钻石/储值/购买确认点击；遇到体力不足立即停机（不买钻、不自动喝药）。",
        )
        if self._storage is not None:
            self._emit_log("INFO", f"本次完整文本日志将实时记录到：{self._storage.text_log_path}")

        while not self._stop_event.is_set():
            try:
                plan = self.step_once()
            except Exception as exc:
                self.stats.stop_reason = StopReason.INTERNAL_ERROR
                self._emit_log(
                    "ERROR",
                    f"运行中发生意外异常，为保证安全已立刻停机：{exc!r}\n{traceback.format_exc()}",
                )
                break

            if plan.kind == ActionKind.STOP:
                break

            wait_sec = max(plan.wait_sec, 0.2)
            if self._sleep_interruptible(wait_sec):
                self.stats.stop_reason = StopReason.USER_STOPPED
                self._emit_log("INFO", "收到你的停止指令，任务已安全收尾")
                break

        if self._stop_event.is_set() and self.stats.stop_reason == StopReason.NONE:
            self.stats.stop_reason = StopReason.USER_STOPPED
            self._emit_log("INFO", "收到你的停止指令，任务已安全收尾")
        if self.stats.stop_reason == StopReason.USER_STOPPED:
            self._machine.note_user_stop()

        self._execute_post_action()

        elapsed = max(self._clock() - (self._started_at or self._clock()), 0.0)
        self._finalize_and_notify_report(elapsed)
        summary_hdr = (
            "========== 本次讨伐任务战报 =========="
            if set(active_tasks) <= {"wakeup", "crusade"}
            else "========== 本次自动化任务战报 =========="
        )
        self._emit_log("SUMMARY", summary_hdr)
        self._emit_log(
            "SUMMARY",
            (
                f"结束原因：{self.stats.stop_reason.zh_label}\n"
                f"  · 总耗时：{elapsed:.1f} 秒（共检测 {self.stats.ticks} 轮画面）\n"
                f"  · 本次通关：{self.stats.stages_cleared} 关 | 扫荡完成：{self.stats.sweeps_completed} 次 | "
                f"跳过满三星：{self.stats.skipped_three_star_stages} 关 | 自动换阵：{self.stats.team_swaps} 次 | "
                f"领取章节宝箱：{self.stats.star_chests_claimed} 次\n"
                f"  · 战败次数：{self.stats.total_defeats} 次 | 断线重连：{self.stats.reconnects_total} 次\n"
                f"  · 执行点击：{self.stats.clicks_executed} 次（只读演练模拟：{self.stats.clicks_dry_run} 次）| 安全护栏拦截：{self.stats.safety_blocks} 次"
            ),
        )
        if self.stats.report.report_path:
            self._emit_log("SUMMARY", f"  · 详细战报文件：{self.stats.report.report_path}")
        if self._storage is not None:
            self._emit_log("SUMMARY", f"  · 日志文件：{self._storage.text_log_path}")
        return self.stats

    def _finalize_and_notify_report(self, elapsed: float) -> None:
        try:
            self._machine.on_run_end()
        except Exception as exc:  # the report must still be written
            self._emit_log("WARN", f"收尾时补写战报失败：{exc}")
        rep = self.stats.report
        rep.elapsed_sec = elapsed
        rep.dry_run = self._config.dry_run
        rep.stop_reason_zh = self.stats.stop_reason.zh_label
        rep.is_alert = self.stats.stop_reason in (
            StopReason.DIAMOND_GUARD,
            StopReason.THREE_STAR_INCOMPLETE,
            StopReason.DEFEAT_LIMIT,
            StopReason.WEBGL_CRASH,
            StopReason.WINDOW_LOST,
            StopReason.VIEWPORT_INCOMPLETE,
            StopReason.SESSION_LOCKED,
            StopReason.INTERNAL_ERROR,
        )
        if self.stats.stop_reason in (
            StopReason.ALL_TASKS_DONE,
            StopReason.MAX_STAGES_REACHED,
            StopReason.TARGET_STAGE_REACHED,
        ):
            rep.headline_status = "任务已完成"
        elif self.stats.stop_reason == StopReason.STAMINA_EXHAUSTED:
            rep.headline_status = "体力耗尽安全收尾"
        elif self.stats.stop_reason == StopReason.USER_STOPPED:
            rep.headline_status = "已手动停止"
        else:
            rep.headline_status = "任务已暂停/拦截"

        if self._storage is not None:
            rep.log_path = str(self._storage.text_log_path)
            try:
                saved_md = save_markdown_report(
                    rep.to_detailed_markdown(), self._storage.text_log_path.parent
                )
                rep.report_path = str(saved_md)
            except Exception as exc:
                self._emit_log("WARN", f"写入战报 Markdown 失败：{exc}")
            if rep.advent_events:
                try:
                    save_advent_events(rep.advent_events, self._storage.advent_path)
                except Exception as exc:
                    self._emit_log("WARN", f"写入降临活动列表失败：{exc}")

        ncfg = self._config.daily.notification
        if self._dispatch_os_toast and ncfg.enable_windows_toast:
            title, body = rep.to_toast_payload()
            res = send_windows_toast(title, body, play_sound=ncfg.play_sound)
            if res.delivered:
                self._emit_log("INFO", f"已发送 Windows 系统通知：{title}")
            else:
                self._emit_log("INFO", res.detail)

    def _execute_post_action(self) -> None:
        action = self._config.post_action
        if action == "none":
            return
        if action == "beep":
            try:
                import winsound

                winsound.MessageBeep(winsound.MB_ICONASTERISK)
                self._emit_log("INFO", "已执行完成后动作：系统提示音通知")
            except Exception:
                self._emit_log("INFO", "完成后动作：当前环境不支持 winsound 提示音，已跳过")
            return
        if action == "return_home":
            if self._config.dry_run:
                self._emit_log("DRYRUN", "完成后动作：只读演练模式下跳过点击返回主页按钮")
                return
            if self.stats.stop_reason in (StopReason.DIAMOND_GUARD, StopReason.WINDOW_LOST):
                self._emit_log("INFO", "完成后动作：因安全护栏或窗口离线结束，保持当前现场不点击返回主页")
                return
            try:
                if not self._window.is_valid() or self._window.is_minimized():
                    return
                image = self._window.capture()
                obs = self._ocr.observe(image, timestamp=self._clock())
                from cherrytale_auto.domain.models import ScreenState

                if self.stats.last_state in (
                    ScreenState.CRUSADE_MAP,
                    ScreenState.CRUSADE_PART_SELECT,
                    ScreenState.STAGE_DETAIL,
                    ScreenState.STAGE_PREP,
                ):
                    home_px = obs.viewport.to_px(0.977, 0.045)  # measured home icon centre
                    home_plan = ActionPlan(
                        kind=ActionKind.CLICK,
                        state=self.stats.last_state,
                        reason="任务结束自动点击右上角返回主页按钮",
                        target_px=home_px,
                        target_label="返回主页",
                    )
                    verdict = self._machine.guard.verify_click(obs, home_plan)
                    if verdict.allowed:
                        self._window.click(
                            home_px[0],
                            home_px[1],
                            mode=self._config.input_mode,
                            jitter_px=self._config.click_jitter_px,
                        )
                        self._emit_log("ACTION", f"已执行完成后动作：安全点击右上角返回主页 {home_px}")
                    else:
                        self._emit_log("GUARD", f"完成后返回主页被护栏取消：{verdict.reason}")
            except Exception as exc:
                self._emit_log("WARN", f"完成后返回主页未执行：{exc}")
