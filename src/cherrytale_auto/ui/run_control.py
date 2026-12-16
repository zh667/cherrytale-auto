"""Run control for the main window: game windows, building the run config, starting / stopping a
run, diagnostics, and turning runner events into UI updates."""

from __future__ import annotations

import os
import queue
import threading
import time
from datetime import datetime
from typing import Any, Literal

from PIL import Image
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QMessageBox
from qfluentwidgets import InfoBar, InfoBarPosition

from cherrytale_auto.application import (
    capture_window_snapshot,
    create_live_runner,
    get_captures_dir,
    get_logs_dir,
    list_candidate_windows,
    open_game_window,
    probe_windows,
    trigger_test_windows_toast,
)
from cherrytale_auto.domain.daily_models import DailyRoutineConfig, ExecutionReport
from cherrytale_auto.domain.models import ActionPlan, RunConfig, RunStats
from cherrytale_auto.ui.daily_task_panels import (
    POST_ACTION_LABELS,
    is_player_custom_text,
    is_push_only_text,
    is_skip_next_text,
    is_sweep_from_start_text,
)
from cherrytale_auto.ui.report_dialog import show_execution_report_dialog


class RunControlMixin:
    """Methods of the main window that talk to the runner and the game window."""

    _events: queue.Queue[tuple[str, Any]]
    _candidates: list[Any]

    def _refresh_windows(self, *, silent: bool = False) -> None:
        target: Literal["auto", "chrome", "pc_client"] = self.var_target_type.get()
        try:
            self._candidates = list_candidate_windows(window_target=target)
        except Exception as exc:
            self._candidates = []
            if not silent:
                self._append_log("ERROR", f"扫描窗口失败: {exc}")
            self._sync_window_badge()
            return
        labels = [c.display_label() for c in self._candidates]
        prev = str(self.var_window_choice.get())
        chosen = prev if prev in labels else (labels[0] if labels else prev)
        if labels:
            self.var_window_choice.set(chosen)
        self.settings_page.update_window_values(labels, chosen)
        self._sync_window_badge()
        if not silent:
            if labels:
                self._append_log("INFO", f"已绑定候选游戏窗口 ({len(labels)} 个): {labels[0]}")
            else:
                self._append_log("WARN", "未发现可见的游戏窗口（请确认 Chrome 或客户端未最小化）。")

    def _sync_window_badge(self) -> None:
        if not hasattr(self, "run_panel"):
            return
        cand = self._selected_candidate()
        if cand is not None:
            kind = "PC 客户端" if getattr(cand, "kind", "") == "pc_client" else "网页版"
            win = f"● 樱境物语 · {kind}" + ("（已最小化）" if getattr(cand, "is_minimized", False) else "")
        else:
            win = "○ 未检测到游戏窗口 · 可在设置里打开"
        click = "后台点击" if str(self.var_input_mode.get()) == "background" else "前台点击"
        self.run_panel.banner.set_pills([win, click, "消费护栏已锁定"])

    def _open_game_window(self) -> None:
        res = open_game_window(
            chrome_path=str(self.var_chrome_path.get()),
            profile_dir=str(self.var_chrome_profile.get()),
            url=str(self.var_game_url.get()),
        )
        show = {"launched": InfoBar.success, "already_open": InfoBar.info}.get(res.status, InfoBar.error)
        title = {"launched": "已打开", "already_open": "已经开着", "no_chrome": "没找到 Chrome"}.get(res.status, "没打开")
        show(title, res.message, parent=self, position=InfoBarPosition.TOP, duration=8000)
        self._append_log("INFO" if res.status in ("launched", "already_open") else "WARN", f"打开专用游戏窗口：{res.message}")
        if res.status == "launched":
            for ms in (6000, 20000):  # the page needs a moment before the window has its title
                QTimer.singleShot(ms, self._refresh_windows)
        else:
            self._refresh_windows()

    def _selected_candidate(self) -> Any | None:
        chosen = str(self.var_window_choice.get())
        for c in self._candidates:
            if c.display_label() == chosen:
                return c
        return self._candidates[0] if self._candidates else None

    # Config -------------------------------------------------------------------------------
    def _build_daily_config(self) -> DailyRoutineConfig:
        if self._single_stage_override is not None:
            u_items = list(self._single_stage_override)
            enabled = ["wakeup", "universal_stages"] if self.var_enable_wakeup.get() else ["universal_stages"]
        else:
            u_items = self._get_universal_queue_items()
            enabled = [k for k in self._task_order if k not in ("guard", "chests") and self._task_meta(k)[1].get()]
        return DailyRoutineConfig(
            task_order=[k for k in self._task_order if k not in ("guard", "chests")],
            enabled_tasks=enabled,
            banquet_idle=self.daily_ui.build_banquet_config(),
            material=self.daily_ui.build_material_config(),
            relic=self.daily_ui.build_relic_config(),
            advent=self.daily_ui.build_advent_config(),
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
            # The crusade task walks from the lobby to the crusade map itself; 开始唤醒 only adds the
            # title-screen / notice handling. (Unticked, a crusade-only run sat in the lobby until
            # the stuck timeout, live 2026-12-12.)
            enable_wakeup_nav=bool(self.var_enable_wakeup.get()) or bool(self._task_meta("crusade")[1].get()),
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

    # Run ----------------------------------------------------------------------------------
    def _on_primary_start_or_stop(self) -> None:
        if self._is_running:
            if self._runner is not None:
                self._append_log("WARN", "正在请求安全停止...")
                self._runner.request_stop()
        else:
            self._start_run(dry_run=False)

    def _start_run(self, *, dry_run: bool) -> None:
        if self._is_running:
            return
        daily_cfg = self._build_daily_config()
        if not daily_cfg.ordered_active_tasks():
            QMessageBox.information(self, "提示", "请先在主页左边至少勾选一项要执行的任务。")
            return
        cand = self._selected_candidate() or (self._refresh_windows() or self._selected_candidate())
        if cand is None:
            QMessageBox.warning(
                self,
                "未发现窗口",
                "没找到樱境物语的游戏窗口。\n\n还没开游戏的话，到「设置 → 游戏窗口与点击方式」点「打开专用游戏窗口」，"
                "登录进入游戏后再点开始。已经开着的话，别让它最小化。",
            )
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
            if k in self.task_panel.cards:
                self.task_panel.cards[k].set_status("idle")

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
        self._run_started = time.time()
        self._state_label = "只读演练" if dry_run else ""
        self._active_task_key = ""
        self.run_panel.set_counts(0, 0, 0, 0)
        self._set_running_ui(True)
        self._update_running_banner()
        self._tick.start(1000)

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
                    self.run_panel.set_frame(payload)
                elif kind == "state":
                    stats: RunStats = payload[0]
                    plan: ActionPlan = payload[1]
                    self.run_panel.set_counts(
                        stats.stages_cleared, stats.skipped_three_star_stages, stats.total_defeats, stats.safety_blocks
                    )
                    key = stats.active_task_key
                    if key != getattr(self, "_active_task_key", ""):
                        self._active_task_key = key
                    self._update_running_banner(plan.state.zh_label)
                elif kind == "probe_done":
                    rep = payload
                    self.inspector_page.display_probe_report(rep)
                    ann = rep.saved_paths.get("annotated")
                    if ann and ann.exists():
                        self.run_panel.set_frame(Image.open(ann).convert("RGB"))
                    if rep.plan is not None:
                        self._append_log("DRYRUN", f"诊断完成：【{rep.plan.state.zh_label}】→ {rep.plan.reason}")
                elif kind == "run_done":
                    self._on_run_done(payload)
        except queue.Empty:
            pass

    def _on_run_done(self, stats: RunStats) -> None:
        self._runner = None
        self._is_running = False
        self._tick.stop()
        self._last_report = stats.report
        summaries = {s.task_key: s.status for s in stats.report.task_summaries}
        for k in self._task_order:
            self._task_status[k] = summaries.get(k, "idle")
            if k in self.task_panel.cards:
                self.task_panel.cards[k].set_status(self._task_status[k])
        self._set_running_ui(False)
        self._last_stop_note = f"上次 {datetime.now():%H:%M} 结束 · {stats.stop_reason.zh_label}"
        self.refresh_status_strips()
        if self.daily_ui.var_show_report_dlg.get():
            self._open_report_dialog(stats.report)

    def _open_report_dialog(self, report: ExecutionReport) -> None:
        show_execution_report_dialog(self, report, on_test_toast=self._test_windows_toast, tokens=self._tokens)

    def _test_windows_toast(self) -> None:
        res = trigger_test_windows_toast(play_sound=bool(self.daily_ui.var_toast_sound.get()))
        self._append_log("ACTION" if res.delivered else "WARN", f"Windows 系统通知测试：{res.detail}")

    def _show_last_report_dialog(self) -> None:
        if self._last_report is None:
            self.switch_tab("report")
            return
        self._open_report_dialog(self._last_report)

    def _open_captures_dir(self) -> None:
        os.startfile(str(get_captures_dir()))  # type: ignore[attr-defined]

    def _open_logs_dir(self) -> None:
        os.startfile(str(get_logs_dir()))  # type: ignore[attr-defined]

