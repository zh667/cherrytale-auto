from __future__ import annotations

import os
import queue
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from PIL import Image
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox, QStackedWidget, QWidget

from cherrytale_auto import __version__
from cherrytale_auto.application import (
    CrusadeRunner,
    capture_window_snapshot,
    create_live_runner,
    get_captures_dir,
    get_logs_dir,
    list_candidate_windows,
    probe_windows,
    trigger_test_windows_toast,
)
from cherrytale_auto.domain.daily_models import DEFAULT_DAILY_TASK_ORDER, DailyRoutineConfig, ExecutionReport, StageQueueItem
from cherrytale_auto.domain.models import ActionPlan, RunConfig, RunStats, StopReason
from cherrytale_auto.ui import preferences as prefs
from cherrytale_auto.ui.daily_task_panels import (
    CRUSADE_INCOMP_OPTS, CRUSADE_PART_OPTS, CRUSADE_START_OPTS, CRUSADE_STRAT_OPTS,
    CRUSADE_TEAM_OPTS, POST_ACTION_LABELS, DailyTaskSettingsState, ValueBox,
    is_player_custom_text, is_push_only_text, is_skip_next_text, is_sweep_from_start_text,
)
from cherrytale_auto.ui.home_page import HomePage
from cherrytale_auto.ui.inspector_page import InspectorPage
from cherrytale_auto.ui.report_dialog import show_execution_report_dialog
from cherrytale_auto.ui.scheduler_page import SchedulerPage
from cherrytale_auto.ui.settings_panel import SettingsPanel
from cherrytale_auto.ui.shell_chrome import ShellChromeMixin
from cherrytale_auto.ui.stage_selector_panel import UniversalStageSelectorPanel
from cherrytale_auto.ui.theme import DARK_TOKENS, LIGHT_TOKENS, ThemeTokens, apply_window_chrome_theme


class CherryTaleAutoApp(QMainWindow, ShellChromeMixin):
    """Codex / BAAS-Tauri 3-Layer Qt6 Desktop UI for Cherry Tale automation."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        auto_poll: bool = True,
        theme: Literal["dark", "light"] = "dark",
        settings_path: Path | None = None,
        persist_settings: bool | None = None,
    ) -> None:
        super().__init__(parent)
        self._tokens: ThemeTokens = LIGHT_TOKENS if theme == "light" else DARK_TOKENS
        self.setWindowTitle(f"CherryTale Auto v{__version__}")
        self.resize(1240, 800)
        self.setMinimumSize(1020, 680)

        self._settings_path = settings_path or prefs.default_user_settings_path()
        self._persist_enabled = bool(auto_poll or settings_path is not None) if persist_settings is None else persist_settings
        self._loading_prefs = True
        self._events: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._candidates: list[Any] = []
        self._runner: CrusadeRunner | None = None
        self._worker: threading.Thread | None = None
        self._last_report: ExecutionReport | None = None
        self._single_stage_override: list[StageQueueItem] | None = None
        self._is_running = False
        self._is_topmost = False
        self._sidebar_open = True
        self._active_route = "home"
        self._nav_history: list[str] = ["home"]
        self._nav_cursor = 0
        self._active_preset = "daily_all"
        self._preset_tasks: dict[str, list[str]] = {k: list(v) for k, v in prefs.DEFAULT_PRESET_TASKS.items()}
        self._task_order: list[str] = list(DEFAULT_DAILY_TASK_ORDER) + ["chests", "guard"]
        self._task_status: dict[str, str] = {k: "idle" for k in self._task_order}

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.timeout.connect(self.save_preferences_now)

        saved_prefs = prefs.load_json_atomic(self._settings_path) if self._persist_enabled else {}
        self._init_state_boxes()
        prefs.apply_boxes_from_preferences(self, saved_prefs)
        self._build_shell()
        self.home_page.sw_verbose.toggled.connect(lambda _: self._schedule_save_preferences())
        self.apply_theme(theme)
        prefs.apply_widgets_from_preferences(self, saved_prefs)
        self.scheduler_page.rebuild_rows()
        self.switch_tab("home", record_history=False)
        self._refresh_windows(silent=not auto_poll)
        self.refresh_status_strips()
        self._loading_prefs = False

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._drain_events)
        if auto_poll:
            self._timer.start(80)

    def _init_state_boxes(self) -> None:
        self.daily_ui = DailyTaskSettingsState()
        self.daily_ui.changed.connect(self._on_any_setting_changed)
        cb = self._on_any_setting_changed

        self.var_enable_wakeup = ValueBox(True, cb)
        self.var_task_banquet_idle = ValueBox(True, cb)
        self.var_task_material = ValueBox(True, cb)
        self.var_task_relic = ValueBox(False, cb)
        self.var_task_arena = ValueBox(True, cb)
        self.var_task_crusade = ValueBox(True, cb)
        self.var_task_universal = ValueBox(False, cb)
        self.var_task_awards = ValueBox(True, cb)
        self.var_claim_chests = ValueBox(True, cb)
        self.var_guard_locked = ValueBox(True)

        self.var_target_type = ValueBox("auto", cb)
        self.var_window_choice = ValueBox("", self._on_window_choice_changed)
        self.var_input_mode = ValueBox("background", cb)
        self.var_click_jitter = ValueBox("4", cb)

        self.var_crusade_part = ValueBox(CRUSADE_PART_OPTS[0], cb)
        self.var_sweep_mode = ValueBox(CRUSADE_START_OPTS[0], cb)
        self.var_clear_strategy = ValueBox(CRUSADE_STRAT_OPTS[0], cb)
        self.var_incomplete_action = ValueBox(CRUSADE_INCOMP_OPTS[0], cb)
        self.var_team_build_mode = ValueBox(CRUSADE_TEAM_OPTS[0], cb)
        self.var_target_area = ValueBox("", cb)
        self.var_max_stages = ValueBox("0", cb)
        self.var_max_defeats = ValueBox("2", cb)
        self.var_stuck_timeout = ValueBox("45", cb)
        self.var_poll_interval = ValueBox("1.2", cb)

        self.var_skip_three_star = ValueBox(True, cb)
        self.var_auto_adjust_team = ValueBox(True, cb)
        self.var_skip_story = ValueBox(True, cb)
        self.var_skip_battle_anim = ValueBox(True, cb)
        self.var_save_debug = ValueBox(False, cb)
        self.var_post_action = ValueBox("完成后：停留在当前界面", cb)

    def _build_main_pages(self, stack: QStackedWidget) -> None:
        self.home_page = HomePage(
            on_start_or_stop=self._on_primary_start_or_stop,
            on_dry_run=lambda: self._start_run(dry_run=True),
            on_probe=self._run_probe_async,
            on_open_logs=self._open_logs_dir,
            on_open_report=self._show_last_report_dialog,
            tokens=self._tokens,
            parent=stack,
        )
        self.scheduler_page = SchedulerPage(
            self,
            on_start_or_stop=self._on_primary_start_or_stop,
            on_open_report=self._show_last_report_dialog,
            tokens=self._tokens,
            parent=stack,
        )
        self.selector_panel = UniversalStageSelectorPanel(
            on_queue_changed=self._on_universal_queue_updated,
            on_run_single_now=self._on_run_single_stage_now,
            tokens=self._tokens,
            parent=stack,
        )
        self.inspector_page = InspectorPage(
            target_area_var=self.var_target_area,
            on_select_target=self._on_catalog_target_picked,
            on_trigger_probe=self._run_probe_async,
            on_trigger_capture=self._run_capture_async,
            on_open_captures=self._open_captures_dir,
            on_open_logs=self._open_logs_dir,
            on_log=self._append_log,
            tokens=self._tokens,
            parent=stack,
        )
        self.settings_panel = SettingsPanel(
            self,
            on_refresh_windows=self._refresh_windows,
            on_open_captures=self._open_captures_dir,
            on_open_logs=self._open_logs_dir,
            on_test_toast=self._test_windows_toast,
            on_show_report=self._show_last_report_dialog,
            on_theme_changed=self.apply_theme,
            tokens=self._tokens,
            parent=stack,
        )
        for w in (self.home_page, self.scheduler_page, self.selector_panel, self.inspector_page, self.settings_panel):
            stack.addWidget(w)

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        apply_window_chrome_theme(int(self.winId()), self._tokens)

    def select_task_gear(self, key: str) -> None:
        if key == "post":
            self.switch_tab("settings")
            self._select_settings_sub("appearance")
            return
        self.switch_tab("scheduler")
        self.scheduler_page.open_task_editor(key, toggle=False)

    def apply_preset(self, preset_key: str) -> None:
        if self._active_preset in self._preset_tasks:
            self._preset_tasks[self._active_preset] = [
                k for k in self._task_order if k != "guard" and self._task_meta(k)[1].get()
            ]
        self._active_preset = preset_key
        for k, b in self._preset_btns.items():
            b.set_selected(k == preset_key)
        titles = {"daily_all": "日常一条龙", "crusade_only": "仅推主线讨伐", "custom_queue": "自定义关卡刷取"}
        enabled = set(self._preset_tasks.get(preset_key, prefs.DEFAULT_PRESET_TASKS["daily_all"]))
        for k in self._task_order:
            if k != "guard":
                self._task_meta(k)[1].set(k in enabled)
        self._sync_window_badge()
        self.home_page.lbl_title.setText(titles.get(preset_key, "日常一条龙"))
        self.scheduler_page.rebuild_rows()
        self.refresh_status_strips()
        self._schedule_save_preferences()

    def _task_meta(self, key: str) -> tuple[str, ValueBox, bool]:
        mapping: dict[str, tuple[str, ValueBox, bool]] = {
            "wakeup": ("开始唤醒", self.var_enable_wakeup, False),
            "banquet_idle": ("体力与挂机补给", self.var_task_banquet_idle, False),
            "material": ("素材关卡日常", self.var_task_material, False),
            "relic": ("降临 · 遗迹日常", self.var_task_relic, False),
            "arena": ("竞技日常", self.var_task_arena, False),
            "crusade": ("主线讨伐", self.var_task_crusade, False),
            "universal_stages": ("总关卡刷取清单", self.var_task_universal, False),
            "awards": ("奖励一键领取", self.var_task_awards, False),
            "chests": ("章节星数宝箱", self.var_claim_chests, False),
            "guard": ("异常与消费守护", self.var_guard_locked, True),
        }
        return mapping[key]

    def set_all_tasks(self, enabled: bool) -> None:
        for k in self._task_order:
            if k != "guard":
                self._task_meta(k)[1].set(enabled)
        self.refresh_status_strips()
        self._schedule_save_preferences()

    def reset_task_order(self) -> None:
        self._task_order = list(DEFAULT_DAILY_TASK_ORDER) + ["chests", "guard"]
        self.scheduler_page.rebuild_rows()
        self.refresh_status_strips()
        self._schedule_save_preferences()

    def move_task_by_key(self, key: str, delta: int) -> None:
        if key not in self._task_order or key == "guard":
            return
        idx = self._task_order.index(key)
        target = idx + delta
        if 0 <= target < len(self._task_order) - 1:
            self._task_order[idx], self._task_order[target] = self._task_order[target], self._task_order[idx]
            self.scheduler_page.rebuild_rows()
            self.refresh_status_strips()
            self._schedule_save_preferences()

    def _on_window_choice_changed(self) -> None:
        self._sync_window_badge()
        self._schedule_save_preferences()

    def _on_any_setting_changed(self) -> None:
        if hasattr(self, "scheduler_page"):
            self.scheduler_page.update_summaries_only()
            self.refresh_status_strips()
        self._schedule_save_preferences()

    def _schedule_save_preferences(self) -> None:
        if getattr(self, "_persist_enabled", False) and not getattr(self, "_loading_prefs", True):
            self._save_timer.start(120)

    def save_preferences_now(self) -> None:
        if getattr(self, "_persist_enabled", False) and hasattr(self, "home_page"):
            prefs.save_json_atomic(self._settings_path, prefs.export_app_preferences(self))

    def refresh_status_strips(self, running_override: str | None = None, mode: str = "idle") -> None:
        active_names = [
            self._task_meta(k)[0] for k in self._task_order if k != "guard" and self._task_meta(k)[1].get()
        ]
        if not active_names:
            upcoming = "未启用任何任务"
        elif len(active_names) <= 4:
            upcoming = " · ".join(active_names)
        else:
            upcoming = " · ".join(active_names[:4]) + f" 等 {len(active_names)} 项"
        run_txt = running_override or ("运行中" if self._is_running else "待机中")
        eff_mode = "running" if self._is_running else mode
        self.home_page.status_strip.set_status(run_txt, upcoming, mode=eff_mode)
        self.scheduler_page.status_strip.set_status(run_txt, upcoming, mode=eff_mode)

    def _get_universal_queue_items(self) -> list[StageQueueItem]:
        return self.selector_panel.get_queue_items() if hasattr(self, "selector_panel") else []

    def _on_universal_queue_updated(self, items: list[StageQueueItem]) -> None:
        if items and not getattr(self, "_loading_prefs", False):
            self.var_task_universal.set(True)
        self.scheduler_page.update_summaries_only()
        self.refresh_status_strips()
        self._schedule_save_preferences()

    def _on_run_single_stage_now(self, item: StageQueueItem) -> None:
        self._single_stage_override = [item]
        self.switch_tab("home")
        self._append_log("INFO", f"已从总关卡选择器启动单独任务：{item.summary_line()}")
        self._start_run(dry_run=False)

    def _on_catalog_target_picked(self, target_text: str) -> None:
        msg = f"已设置讨伐终点目标：{target_text}" if target_text else "已清除讨伐终点限制"
        self._append_log("INFO", msg)

    def _append_log(self, level: str, message: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        self.home_page.append_log(ts, level, message)

    def _refresh_windows(self, *, silent: bool = False) -> None:
        target: Literal["auto", "chrome", "pc_client"] = self.var_target_type.get()
        try:
            self._candidates = list_candidate_windows(window_target=target)
        except Exception as exc:
            self._candidates = []
            if not silent:
                self._append_log("ERROR", f"扫描窗口失败: {exc}")
            return

        labels = [c.display_label() for c in self._candidates]
        prev = str(self.var_window_choice.get())
        chosen = prev if prev in labels else (labels[0] if labels else prev)
        if labels:
            self.var_window_choice.set(chosen)
        self.quick_win_combo.blockSignals(True)
        self.quick_win_combo.clear()
        self.quick_win_combo.addItems(labels)
        if chosen in labels:
            self.quick_win_combo.setCurrentText(chosen)
        self.quick_win_combo.blockSignals(False)
        self.settings_panel.update_window_values(labels, chosen)
        self._sync_window_badge()
        if not silent:
            if labels:
                self._append_log("INFO", f"已绑定候选游戏窗口 ({len(labels)} 个): {labels[0]}")
            else:
                self._append_log("WARN", "未发现可见的游戏窗口（请确认 Chrome 或客户端未最小化）。")

    def _sync_window_badge(self) -> None:
        if not hasattr(self, "home_page"):  # saved prefs load before `_build_shell()`
            return
        cand = self._selected_candidate()
        if cand is not None:
            short = cand.display_label()
            short = short[:30] + "…" if len(short) > 31 else short
            self.home_page.lbl_window_pill.setText(short)
            self._conn_dot.setStyleSheet(f"background-color: {self._tokens.success}; border-radius: 4px;")
        else:
            self.home_page.lbl_window_pill.setText("未检测到游戏窗口")
            self._conn_dot.setStyleSheet(f"border: 1.5px solid {self._tokens.text_muted}; border-radius: 4px;")

    def _selected_candidate(self) -> Any | None:
        chosen = str(self.var_window_choice.get())
        for c in self._candidates:
            if c.display_label() == chosen:
                return c
        return self._candidates[0] if self._candidates else None

    def _build_daily_config(self) -> DailyRoutineConfig:
        if self._single_stage_override is not None:
            u_items = list(self._single_stage_override)
            enabled = ["wakeup", "universal_stages"] if self.var_enable_wakeup.get() else ["universal_stages"]
        else:
            u_items = self._get_universal_queue_items()
            enabled = [
                k for k in self._task_order if k not in ("guard", "chests") and self._task_meta(k)[1].get()
            ]
        return DailyRoutineConfig(
            task_order=[k for k in self._task_order if k not in ("guard", "chests")],
            enabled_tasks=enabled,
            banquet_idle=self.daily_ui.build_banquet_config(),
            material=self.daily_ui.build_material_config(),
            relic=self.daily_ui.build_relic_config(),
            arena=self.daily_ui.build_arena_config(),
            awards=self.daily_ui.build_awards_config(),
            universal_queue=u_items,
            notification=self.daily_ui.build_notification_config(),
        )

    def _parse_config(self, *, dry_run: bool) -> RunConfig:
        p_txt = str(self.var_crusade_part.get()).strip()
        if p_txt.startswith("part1") or "只推第一部" in p_txt:
            crusade_part: Literal["auto", "part1", "part2"] = "part1"
        elif p_txt.startswith("part2") or "只推第二部" in p_txt:
            crusade_part = "part2"
        else:
            crusade_part = "auto"

        sweep_from_start = is_sweep_from_start_text(str(self.var_sweep_mode.get()))
        clear_strategy: Literal["three_star", "push_only"] = (
            "three_star"
            if sweep_from_start
            else ("push_only" if is_push_only_text(str(self.var_clear_strategy.get())) else "three_star")
        )
        incomplete_action: Literal["pause", "skip_next"] = (
            "skip_next" if is_skip_next_text(str(self.var_incomplete_action.get())) else "pause"
        )
        team_build_mode: Literal["auto_power", "player_custom"] = (
            "player_custom" if is_player_custom_text(str(self.var_team_build_mode.get())) else "auto_power"
        )
        post_code = POST_ACTION_LABELS.get(str(self.var_post_action.get()), "none")
        return RunConfig(
            window_target=self.var_target_type.get(),
            input_mode=self.var_input_mode.get(),
            crusade_part=crusade_part,
            target_area_code=str(self.var_target_area.get()).strip(),
            sweep_from_start=sweep_from_start,
            clear_strategy=clear_strategy,
            incomplete_three_star_action=incomplete_action,
            team_build_mode=team_build_mode,
            enable_wakeup_nav=bool(self.var_enable_wakeup.get()),
            claim_star_chests=bool(self.var_claim_chests.get()),
            post_action=post_code,  # type: ignore[arg-type]
            dry_run=dry_run,
            max_stages=int(str(self.var_max_stages.get()).strip() or "0"),
            max_consecutive_defeats=int(str(self.var_max_defeats.get()).strip() or "2"),
            stuck_timeout_sec=float(str(self.var_stuck_timeout.get()).strip() or "45"),
            poll_interval_sec=float(str(self.var_poll_interval.get()).strip() or "1.2"),
            click_jitter_px=int(str(self.var_click_jitter.get()).strip() or "4"),
            auto_skip_story=bool(self.var_skip_story.get()),
            auto_skip_battle_anim=bool(self.var_skip_battle_anim.get()),
            skip_three_star_stages=bool(self.var_skip_three_star.get()),
            auto_adjust_team=bool(self.var_auto_adjust_team.get()),
            save_debug_frames=bool(self.var_save_debug.get()),
            daily=self._build_daily_config(),
        )

    def _on_primary_start_or_stop(self) -> None:
        if self._is_running:
            if self._runner is not None:
                self._append_log("WARN", "正在请求安全停止...")
                self._runner.request_stop()
        else:
            self._start_run(dry_run=False)

    def _start_run(self, *, dry_run: bool) -> None:
        daily_cfg = self._build_daily_config()
        if not daily_cfg.ordered_active_tasks():
            QMessageBox.information(self, "提示", "请先在「日常调度」中至少启用一项要执行的任务。")
            return
        cand = self._selected_candidate() or (self._refresh_windows() or self._selected_candidate())
        if cand is None:
            QMessageBox.warning(self, "未发现窗口", "未找到可用游戏窗口，请先打开游戏且不要最小化。")
            return
        if cand.is_minimized:
            QMessageBox.warning(self, "窗口已最小化", "目标窗口已最小化，请恢复窗口（可用其他软件盖住）。")
            return
        try:
            config = self._parse_config(dry_run=dry_run)
        except Exception as exc:
            self._single_stage_override = None
            QMessageBox.critical(self, "参数错误", f"请检查参数设置：{exc}")
            return
        self._single_stage_override = None
        self.switch_tab("home")

        active_set = set(config.daily.ordered_active_tasks())
        for k in self._task_order:
            self._task_status[k] = "running" if k in active_set else "idle"

        runner, _storage = create_live_runner(
            hwnd=cand.hwnd,
            kind=cand.kind,
            config=config,
            on_log=lambda lvl, msg: self._events.put(("log", (lvl, msg))),
            on_state=lambda stats, plan: self._events.put(("state", (stats, plan))),
            on_preview=lambda img: self._events.put(("preview", img)),
        )
        self._runner = runner
        self._is_running = True
        self.home_page.set_running_state(True)
        self.scheduler_page.set_running_state(True)
        self.refresh_status_strips("只读演练中" if dry_run else "正在执行自动化队列", mode="running")

        def _worker() -> None:
            self._events.put(("run_done", runner.run()))

        self._worker = threading.Thread(target=_worker, daemon=True)
        self._worker.start()

    def _run_probe_async(self) -> None:
        cand = self._selected_candidate() or (self._refresh_windows() or self._selected_candidate())
        if cand is None:
            QMessageBox.warning(self, "未发现窗口", "请先打开游戏窗口（不要最小化），再执行诊断。")
            return
        self._append_log("INFO", f"开始只读后台窗口诊断：{cand.display_label()}")
        threading.Thread(
            target=lambda: self._events.put(("probe_done", probe_windows(hwnd=cand.hwnd))),
            daemon=True,
        ).start()

    def _run_capture_async(self) -> None:
        cand = self._selected_candidate()
        if cand is None:
            QMessageBox.warning(self, "未发现窗口", "请先打开游戏窗口（不要最小化）。")
            return
        self._append_log("INFO", "正在后台采集当前帧校准样本...")

        def _job() -> None:
            saved = capture_window_snapshot(label="gui_manual", hwnd=cand.hwnd)
            ann = saved.get("annotated") or saved.get("raw")
            self._events.put(("log", ("ACTION", f"校准截图已保存：{ann}")))
            if ann and ann.exists():
                self._events.put(("preview", Image.open(ann).convert("RGB")))

        threading.Thread(target=_job, daemon=True).start()

    def _drain_events(self) -> None:
        try:
            while True:
                kind, payload = self._events.get_nowait()
                if kind == "log":
                    self._append_log(payload[0], payload[1])
                elif kind == "preview":
                    self.home_page.set_preview_image(payload)
                elif kind == "state":
                    stats: RunStats = payload[0]
                    plan: ActionPlan = payload[1]
                    self.home_page.status_strip.set_metrics(
                        stats.stages_cleared, stats.skipped_three_star_stages, stats.safety_blocks
                    )
                    self.scheduler_page.status_strip.set_metrics(
                        stats.stages_cleared, stats.skipped_three_star_stages, stats.safety_blocks
                    )
                    self.refresh_status_strips(f"运行中 · {plan.state.zh_label}", mode="running")
                elif kind == "probe_done":
                    rep = payload
                    self.inspector_page.display_probe_report(rep)
                    ann = rep.saved_paths.get("annotated")
                    if ann and ann.exists():
                        self.home_page.set_preview_image(Image.open(ann).convert("RGB"), auto_reveal=True)
                    if rep.plan is not None:
                        self._append_log("DRYRUN", f"诊断完成：【{rep.plan.state.zh_label}】→ {rep.plan.reason}")
                elif kind == "run_done":
                    stats = payload
                    self._runner = None
                    self._is_running = False
                    self._last_report = stats.report
                    for k in self._task_order:
                        self._task_status[k] = "idle"
                    self.home_page.set_running_state(False)
                    self.scheduler_page.set_running_state(False)
                    is_alert = stats.stop_reason in (
                        StopReason.DIAMOND_GUARD,
                        StopReason.STAMINA_EXHAUSTED,
                        StopReason.DEFEAT_LIMIT,
                        StopReason.THREE_STAR_INCOMPLETE,
                    )
                    self.refresh_status_strips(
                        f"已停止：{stats.stop_reason.zh_label}",
                        mode="alert" if is_alert else "idle",
                    )
                    if self.daily_ui.var_show_report_dlg.get():
                        show_execution_report_dialog(
                            self, stats.report, on_test_toast=self._test_windows_toast, tokens=self._tokens
                        )
        except queue.Empty:
            pass

    def _test_windows_toast(self) -> None:
        res = trigger_test_windows_toast(play_sound=bool(self.daily_ui.var_toast_sound.get()))
        self._append_log("ACTION" if res.delivered else "WARN", f"Windows 系统通知测试：{res.detail}")

    def _show_last_report_dialog(self) -> None:
        rep = self._last_report or ExecutionReport(
            headline_status="尚无运行记录（示例战报）",
            stop_reason_zh="执行一次日常或推图任务后将自动汇总真实战报",
        )
        show_execution_report_dialog(
            self, rep, on_test_toast=self._test_windows_toast, tokens=self._tokens
        )

    def _open_captures_dir(self) -> None:
        os.startfile(str(get_captures_dir()))  # type: ignore[attr-defined]

    def _open_logs_dir(self) -> None:
        os.startfile(str(get_logs_dir()))  # type: ignore[attr-defined]

    def closeEvent(self, event) -> None:  # type: ignore[override]
        self._save_timer.stop()
        self.save_preferences_now()
        if self._runner is not None:
            self._runner.request_stop()
        self._timer.stop()
        super().closeEvent(event)


def launch_gui() -> None:
    app = QApplication.instance() or QApplication(sys.argv)
    win = CherryTaleAutoApp()
    win.show()
    app.exec()
