from __future__ import annotations

import os
import queue
import threading
import tkinter as tk
from datetime import datetime
from tkinter import messagebox
from typing import Any, Literal

from PIL import Image, ImageTk

from cherrytale_auto import __version__
from cherrytale_auto.application import (
    CrusadeRunner, capture_window_snapshot, create_live_runner, get_captures_dir,
    get_logs_dir, list_candidate_windows, probe_windows, trigger_test_windows_toast,
)
from cherrytale_auto.domain.daily_models import (
    DEFAULT_DAILY_TASK_ORDER, DailyRoutineConfig, ExecutionReport, StageQueueItem,
)
from cherrytale_auto.domain.models import ActionPlan, RunConfig, RunStats, StopReason
from cherrytale_auto.ui.catalog_panel import StageCatalogPanel
from cherrytale_auto.ui.daily_task_panels import DailyTaskSettingsState
from cherrytale_auto.ui.queue_view import POST_ACTION_LABELS, TaskQueueViewMixin
from cherrytale_auto.ui.report_dialog import show_execution_report_dialog
from cherrytale_auto.ui.settings_panel import SettingsPanel
from cherrytale_auto.ui.stage_selector_panel import UniversalStageSelectorPanel
from cherrytale_auto.ui.theme import (
    BG_ELEVATED, BG_PANEL, BG_ROOT, BORDER, DANGER_HOVER, DANGER_RED, FG_MAIN, FG_MUTED,
    FONT_FAMILY, INFO_CYAN, MAA_BLUE, MAA_BLUE_HOVER, MAA_BLUE_SOFT, SAFE_BG, SAFE_GREEN,
    configure_maa_styles, make_flat_button,
)
from cherrytale_auto.ui.toolbox_panel import ToolboxPanel


class CherryTaleAutoApp(TaskQueueViewMixin):
    """MAA v6.x 5-Tab + 3-Column dark desktop GUI for Cherry Tale daily & Crusade automation."""

    _LEVEL_LABELS_ZH = {
        "INFO": "说明", "SCAN": "观察", "GUARD": "护栏", "ACTION": "点击", "DRYRUN": "演练",
        "SUMMARY": "战报", "WARN": "提醒", "SAFETY": "拦截", "ERROR": "异常",
    }

    def __init__(self, root: tk.Tk, *, auto_poll: bool = True) -> None:
        self.root = root
        self.root.title(f"CherryTale Auto v{__version__} — 日常一条龙 & 总关卡推图助手")
        self.root.geometry("1260x820")
        self.root.minsize(1080, 730)
        self.root.configure(bg=BG_ROOT)

        self._events: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._candidates: list[Any] = []
        self._runner: CrusadeRunner | None = None
        self._worker: threading.Thread | None = None
        self._preview_photo: ImageTk.PhotoImage | None = None
        self._last_report: ExecutionReport | None = None
        self._single_stage_override: list[StageQueueItem] | None = None
        self._is_running = False
        self._is_topmost = False
        self._active_tab = "queue"
        self._active_gear = "crusade"
        self._sub_tab: Literal["basic", "advanced"] = "basic"
        self._task_order: list[str] = list(DEFAULT_DAILY_TASK_ORDER) + ["guard"]
        self._task_status: dict[str, str] = {k: "idle" for k in self._task_order}
        self._log_history: list[tuple[str, str]] = []

        self._init_vars()
        configure_maa_styles(self.root)
        self._build_top_tab_bar()
        self._build_tab_pages()
        self.switch_tab("queue")
        self.select_task_gear("crusade")
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        self._append_log("INFO", "欢迎使用 CherryTale Auto。首次运行建议点右侧「诊断当前帧」或左侧「只读干跑演练」。")
        self._refresh_windows()
        if auto_poll:
            self.root.after(80, self._drain_events)

    def _init_vars(self) -> None:
        self.daily_ui = DailyTaskSettingsState()
        self.var_enable_wakeup = tk.BooleanVar(value=True)
        self.var_task_banquet_idle = tk.BooleanVar(value=True)
        self.var_task_material = tk.BooleanVar(value=True)
        self.var_task_relic = tk.BooleanVar(value=False)
        self.var_task_arena = tk.BooleanVar(value=True)
        self.var_task_crusade = tk.BooleanVar(value=True)
        self.var_task_universal = tk.BooleanVar(value=False)
        self.var_task_awards = tk.BooleanVar(value=True)
        self.var_claim_chests = tk.BooleanVar(value=True)
        self.var_guard_locked = tk.BooleanVar(value=True)

        self.var_target_type = tk.StringVar(value="auto")
        self.var_window_choice = tk.StringVar(value="")
        self.var_input_mode = tk.StringVar(value="background")
        self.var_click_jitter = tk.StringVar(value="4")

        self.var_crusade_part = tk.StringVar(value="auto (自动：优先第一部)")
        self.var_sweep_mode = tk.StringVar(value="normal (推进当前/最新主线)")
        self.var_clear_strategy = tk.StringVar(value="three_star (三星优先)")
        self.var_incomplete_action = tk.StringVar(value="pause (直接暂停，推荐)")
        self.var_team_build_mode = tk.StringVar(value="auto_power (一键组队：战力优先)")
        self.var_target_area = tk.StringVar(value="")
        self.var_max_stages = tk.StringVar(value="0")
        self.var_max_defeats = tk.StringVar(value="2")
        self.var_stuck_timeout = tk.StringVar(value="45")
        self.var_poll_interval = tk.StringVar(value="1.2")

        self.var_skip_three_star = tk.BooleanVar(value=True)
        self.var_auto_adjust_team = tk.BooleanVar(value=True)
        self.var_skip_story = tk.BooleanVar(value=True)
        self.var_skip_battle_anim = tk.BooleanVar(value=True)
        self.var_save_debug = tk.BooleanVar(value=False)
        self.var_post_action = tk.StringVar(value="无动作 (停留在当前界面)")
        self.var_verbose_logs = tk.BooleanVar(value=True)

    def _build_top_tab_bar(self) -> None:
        bar = tk.Frame(self.root, bg=BG_PANEL, height=50, highlightthickness=1, highlightbackground=BORDER)
        bar.pack(fill="x")
        bar.pack_propagate(False)

        tabs_host = tk.Frame(bar, bg=BG_PANEL)
        tabs_host.pack(side="left", fill="y", padx=(12, 0))

        self._tab_widgets: dict[str, tuple[tk.Button, tk.Frame]] = {}
        tab_defs = (
            ("queue", "一键日常 / 讨伐"), ("selector", "总关卡选择器"),
            ("catalog", "关卡与编队"), ("toolbox", "小工具"), ("settings", "设置"),
        )
        for key, title in tab_defs:
            cell = tk.Frame(tabs_host, bg=BG_PANEL)
            cell.pack(side="left", fill="y", padx=2)
            btn = tk.Button(
                cell, text=title, command=lambda k=key: self.switch_tab(k),
                bg=BG_PANEL, fg=FG_MAIN, activebackground=BG_ELEVATED, activeforeground=FG_MAIN,
                relief="flat", bd=0, cursor="hand2", font=(FONT_FAMILY, 10, "bold"), padx=16, pady=10,
            )
            btn.pack(side="top", fill="both", expand=True)
            underline = tk.Frame(cell, bg=BG_PANEL, height=3)
            underline.pack(side="bottom", fill="x")
            self._tab_widgets[key] = (btn, underline)

        right = tk.Frame(bar, bg=BG_PANEL)
        right.pack(side="right", padx=12)
        self.status_badge = tk.Label(
            right, text="● 待机中", bg=MAA_BLUE_SOFT, fg=INFO_CYAN,
            font=(FONT_FAMILY, 9, "bold"), padx=10, pady=4,
        )
        self.status_badge.pack(side="left", padx=(0, 8))
        self._btn_pin = make_flat_button(right, "📌 置顶", self._toggle_topmost, pady=4)
        self._btn_pin.pack(side="left")

    def _build_tab_pages(self) -> None:
        self._page_host = tk.Frame(self.root, bg=BG_ROOT)
        self._page_host.pack(fill="both", expand=True, padx=12, pady=10)

        self._tab_pages: dict[str, tk.Frame] = {}
        q_page = tk.Frame(self._page_host, bg=BG_ROOT)
        self._build_queue_tab(q_page)
        self._tab_pages["queue"] = q_page

        self.selector_panel = UniversalStageSelectorPanel(
            self._page_host,
            on_queue_changed=self._on_universal_queue_updated,
            on_run_single_now=self._on_run_single_stage_now,
        )
        self._tab_pages["selector"] = self.selector_panel

        self.catalog_panel = StageCatalogPanel(
            self._page_host,
            target_area_var=self.var_target_area,
            on_select_target=self._on_catalog_target_picked,
        )
        self._tab_pages["catalog"] = self.catalog_panel

        self.toolbox_panel = ToolboxPanel(
            self._page_host,
            on_trigger_probe=self._run_probe_async,
            on_trigger_capture=self._run_capture_async,
            on_open_captures=self._open_captures_dir,
            on_open_logs=self._open_logs_dir,
            on_log=self._append_log,
        )
        self._tab_pages["toolbox"] = self.toolbox_panel

        self.settings_panel = SettingsPanel(
            self._page_host,
            var_target_type=self.var_target_type,
            var_window_choice=self.var_window_choice,
            var_input_mode=self.var_input_mode,
            var_poll_interval=self.var_poll_interval,
            var_stuck_timeout=self.var_stuck_timeout,
            var_click_jitter=self.var_click_jitter,
            var_save_debug=self.var_save_debug,
            on_refresh_windows=self._refresh_windows,
            on_open_captures=self._open_captures_dir,
            on_open_logs=self._open_logs_dir,
        )
        self._tab_pages["settings"] = self.settings_panel

    def switch_tab(self, key: str) -> None:
        self._active_tab = key
        for k, (btn, underline) in self._tab_widgets.items():
            active = k == key
            btn.configure(fg=FG_MAIN if active else FG_MUTED)
            underline.configure(bg=MAA_BLUE if active else BG_PANEL)
        for k, page in self._tab_pages.items():
            if k == key:
                page.pack(fill="both", expand=True)
            else:
                page.pack_forget()
        if key == "toolbox":
            self.toolbox_panel.refresh_recent_captures()
        elif key == "catalog":
            self.catalog_panel.refresh_areas()

    def _toggle_topmost(self) -> None:
        self._is_topmost = not self._is_topmost
        self.root.attributes("-topmost", self._is_topmost)
        self._btn_pin.configure(
            bg=MAA_BLUE if self._is_topmost else BG_ELEVATED,
            text="📌 已置顶" if self._is_topmost else "📌 置顶",
        )

    def _get_universal_queue_items(self) -> list[StageQueueItem]:
        return self.selector_panel.get_queue_items() if hasattr(self, "selector_panel") else []

    def _on_universal_queue_updated(self, items: list[StageQueueItem]) -> None:
        if items:
            self.var_task_universal.set(True)
        if self._active_gear == "universal_stages":
            self.select_task_gear("universal_stages")

    def _on_run_single_stage_now(self, item: StageQueueItem) -> None:
        self._single_stage_override = [item]
        self.switch_tab("queue")
        self._append_log("INFO", f"已从总关卡选择器启动单独任务：{item.summary_line()}")
        self._start_run(dry_run=False)

    def _test_windows_toast(self) -> None:
        res = trigger_test_windows_toast(play_sound=bool(self.daily_ui.var_toast_sound.get()))
        lvl = "ACTION" if res.delivered else "WARN"
        self._append_log(lvl, f"Windows 系统通知测试：{res.detail}")

    def _show_last_report_dialog(self) -> None:
        rep = self._last_report
        if rep is None:
            rep = ExecutionReport(
                headline_status="尚无运行记录（示例战报）",
                stop_reason_zh="运行一次日常或推图任务后将自动生成真实战报",
            )
        show_execution_report_dialog(self.root, rep, on_test_toast=self._test_windows_toast)

    def _append_log(self, level: str, message: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        tag = level if level in self._LEVEL_LABELS_ZH else "INFO"
        zh_tag = self._LEVEL_LABELS_ZH.get(tag, level)
        formatted = f"[{ts}] 【{zh_tag}】{message}\n"
        self._log_history.append((tag, formatted))
        if len(self._log_history) > 1500:
            self._log_history = self._log_history[-1000:]
        if tag == "SCAN" and not self.var_verbose_logs.get():
            return
        self.log_text.configure(state="normal")
        self.log_text.insert("end", formatted, tag)
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _rerender_logs(self) -> None:
        verbose = self.var_verbose_logs.get()
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        for tag, line in self._log_history:
            if tag == "SCAN" and not verbose:
                continue
            self.log_text.insert("end", line, tag)
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _clear_logs(self) -> None:
        self._log_history.clear()
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    def _open_captures_dir(self) -> None:
        try:
            os.startfile(str(get_captures_dir()))  # type: ignore[attr-defined]
        except Exception as exc:
            self._append_log("ERROR", f"无法打开截图目录: {exc}")

    def _open_logs_dir(self) -> None:
        try:
            os.startfile(str(get_logs_dir()))  # type: ignore[attr-defined]
        except Exception as exc:
            self._append_log("ERROR", f"无法打开日志目录: {exc}")

    def _refresh_windows(self) -> None:
        target: Literal["auto", "chrome", "pc_client"] = self.var_target_type.get()  # type: ignore[assignment]
        try:
            self._candidates = list_candidate_windows(window_target=target)
        except Exception as exc:
            self._candidates = []
            self._append_log("ERROR", f"扫描窗口失败: {exc}")
            return

        labels = [c.display_label() for c in self._candidates]
        self.settings_panel.update_window_values(labels)
        if hasattr(self, "quick_win_combo") and self.quick_win_combo.winfo_exists():
            self.quick_win_combo["values"] = labels
        if labels:
            self.var_window_choice.set(labels[0])
            self._append_log("INFO", f"已绑定候选游戏窗口 ({len(labels)} 个): {labels[0]}")
        else:
            self.var_window_choice.set("")
            self._append_log("WARN", "未发现可见的 Chrome 或 CherryTale 窗口（注意窗口不要最小化）。")

    def _selected_candidate(self) -> Any | None:
        chosen = self.var_window_choice.get()
        for c in self._candidates:
            if c.display_label() == chosen:
                return c
        return self._candidates[0] if self._candidates else None

    def _update_preview(self, pil_image: Image.Image) -> None:
        target_w, target_h = 460, 205
        img = pil_image.copy()
        img.thumbnail((target_w, target_h), Image.Resampling.LANCZOS)
        self._preview_photo = ImageTk.PhotoImage(img)
        self.preview_label.configure(image=self._preview_photo, text="", height=target_h)

    def _on_primary_start_or_stop(self) -> None:
        if self._is_running:
            self._stop_run()
        else:
            self._start_run(dry_run=False)

    def _set_running_ui(self, running: bool, *, badge_text: str, badge_bg: str, badge_fg: str) -> None:
        self._is_running = running
        if running:
            self.btn_primary.configure(text="停止", bg=DANGER_RED, activebackground=DANGER_HOVER)
            self.btn_dryrun.configure(state="disabled")
        else:
            self.btn_primary.configure(text="开始", bg=MAA_BLUE, activebackground=MAA_BLUE_HOVER)
            self.btn_dryrun.configure(state="normal")
        self.status_badge.configure(text=badge_text, bg=badge_bg, fg=badge_fg)

    def _run_probe_async(self) -> None:
        cand = self._selected_candidate()
        if cand is None:
            self._refresh_windows()
            cand = self._selected_candidate()
        if cand is None:
            messagebox.showwarning("未发现窗口", "请先打开游戏窗口（不要最小化），再试一次。")
            return
        self._append_log("INFO", f"开始只读后台窗口诊断: {cand.display_label()} ...")

        def _job() -> None:
            try:
                rep = probe_windows(hwnd=cand.hwnd)
                self._events.put(("probe_done", rep))
            except Exception as exc:
                self._events.put(("log", ("ERROR", f"诊断失败: {exc}")))

        threading.Thread(target=_job, daemon=True).start()

    def _run_capture_async(self) -> None:
        cand = self._selected_candidate()
        if cand is None:
            messagebox.showwarning("未发现窗口", "请先打开游戏窗口（不要最小化）。")
            return
        self._append_log("INFO", "正在后台采集当前帧截图样本...")

        def _job() -> None:
            try:
                saved = capture_window_snapshot(label="gui_manual", hwnd=cand.hwnd)
                ann = saved.get("annotated") or saved.get("raw")
                self._events.put(("log", ("ACTION", f"截图已保存: {ann}")))
                if ann and ann.exists():
                    self._events.put(("preview", Image.open(ann).convert("RGB")))
            except Exception as exc:
                self._events.put(("log", ("ERROR", f"采集失败: {exc}")))

        threading.Thread(target=_job, daemon=True).start()

    def _on_catalog_target_picked(self, target_text: str) -> None:
        msg = f"已设置讨伐终点目标：{target_text}" if target_text else "已清除讨伐终点限制"
        self._append_log("INFO", msg)
        if target_text:
            self.switch_tab("queue")
            self.select_task_gear("crusade")

    def _build_daily_config(self) -> DailyRoutineConfig:
        if self._single_stage_override is not None:
            u_items = list(self._single_stage_override)
            enabled = ["wakeup", "universal_stages"] if self.var_enable_wakeup.get() else ["universal_stages"]
        else:
            u_items = self._get_universal_queue_items()
            enabled = [
                k for k in self._task_order if k != "guard" and self._task_meta(k)[1].get()
            ]
        return DailyRoutineConfig(
            task_order=[k for k in self._task_order if k != "guard"],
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
        part_raw = self.var_crusade_part.get().strip().split()[0]
        crusade_part: Literal["auto", "part1", "part2"] = (
            part_raw if part_raw in ("auto", "part1", "part2") else "auto"  # type: ignore[assignment]
        )
        sweep_from_start = self.var_sweep_mode.get().strip().startswith("sweep")
        strat_raw = self.var_clear_strategy.get().strip().split()[0]
        clear_strategy: Literal["three_star", "push_only"] = (
            "push_only" if strat_raw == "push_only" else "three_star"
        )
        inc_raw = self.var_incomplete_action.get().strip().split()[0]
        incomplete_action: Literal["pause", "skip_next"] = (
            "skip_next" if inc_raw == "skip_next" else "pause"
        )
        team_raw = self.var_team_build_mode.get().strip().split()[0]
        team_build_mode: Literal["auto_power", "player_custom"] = (
            "player_custom" if team_raw == "player_custom" else "auto_power"
        )
        post_code = POST_ACTION_LABELS.get(self.var_post_action.get(), "none")
        return RunConfig(
            window_target=self.var_target_type.get(),  # type: ignore[arg-type]
            input_mode=self.var_input_mode.get(),  # type: ignore[arg-type]
            crusade_part=crusade_part,
            target_area_code=self.var_target_area.get().strip(),
            sweep_from_start=sweep_from_start,
            clear_strategy=clear_strategy,
            incomplete_three_star_action=incomplete_action,
            team_build_mode=team_build_mode,
            enable_wakeup_nav=bool(self.var_enable_wakeup.get()),
            claim_star_chests=bool(self.var_claim_chests.get()),
            post_action=post_code,  # type: ignore[arg-type]
            dry_run=dry_run,
            max_stages=int(self.var_max_stages.get().strip() or "0"),
            max_consecutive_defeats=int(self.var_max_defeats.get().strip() or "2"),
            stuck_timeout_sec=float(self.var_stuck_timeout.get().strip() or "45"),
            poll_interval_sec=float(self.var_poll_interval.get().strip() or "1.2"),
            click_jitter_px=int(self.var_click_jitter.get().strip() or "4"),
            auto_skip_story=bool(self.var_skip_story.get()),
            auto_skip_battle_anim=bool(self.var_skip_battle_anim.get()),
            skip_three_star_stages=bool(self.var_skip_three_star.get()),
            auto_adjust_team=bool(self.var_auto_adjust_team.get()),
            save_debug_frames=bool(self.var_save_debug.get()),
            daily=self._build_daily_config(),
        )

    def _start_run(self, *, dry_run: bool) -> None:
        daily_cfg = self._build_daily_config()
        if not daily_cfg.ordered_active_tasks():
            messagebox.showinfo("提示", "请先在左侧任务列表至少勾选一项要执行的任务。")
            return
        cand = self._selected_candidate()
        if cand is None:
            self._refresh_windows()
            cand = self._selected_candidate()
        if cand is None:
            messagebox.showwarning("未发现窗口", "未找到可用游戏窗口，请先打开游戏窗口。")
            return
        if cand.is_minimized:
            messagebox.showwarning("窗口已最小化", "目标窗口已最小化，请恢复窗口（可用其他软件盖住）。")
            return
        try:
            config = self._parse_config(dry_run=dry_run)
        except Exception as exc:
            self._single_stage_override = None
            messagebox.showerror("参数错误", f"请检查参数输入：{exc}")
            return
        self._single_stage_override = None

        active_set = set(config.daily.ordered_active_tasks())
        for k in self._task_order:
            self._task_status[k] = "running" if k in active_set else "idle"
        self._render_task_rows()

        runner, _storage = create_live_runner(
            hwnd=cand.hwnd,
            kind=cand.kind,
            config=config,
            on_log=lambda lvl, msg: self._events.put(("log", (lvl, msg))),
            on_state=lambda stats, plan: self._events.put(("state", (stats, plan))),
            on_preview=lambda img: self._events.put(("preview", img)),
        )
        self._runner = runner
        self._set_running_ui(
            True,
            badge_text="● 干跑演练中" if dry_run else "● 讨伐运行中",
            badge_bg="#134E4A" if dry_run else SAFE_BG,
            badge_fg=INFO_CYAN if dry_run else SAFE_GREEN,
        )

        def _worker() -> None:
            stats = runner.run()
            self._events.put(("run_done", stats))

        self._worker = threading.Thread(target=_worker, daemon=True)
        self._worker.start()

    def _stop_run(self) -> None:
        if self._runner is not None:
            self._append_log("WARN", "正在请求安全停止...")
            self._runner.request_stop()

    def _drain_events(self) -> None:
        try:
            while True:
                kind, payload = self._events.get_nowait()
                if kind == "log":
                    self._append_log(payload[0], payload[1])
                elif kind == "preview":
                    self._update_preview(payload)
                elif kind == "state":
                    stats: RunStats
                    plan: ActionPlan
                    stats, plan = payload
                    self.kpi_state.configure(text=plan.state.zh_label)
                    self.kpi_stages.configure(
                        text=f"{stats.stages_cleared} / {stats.skipped_three_star_stages}"
                    )
                    self.kpi_team.configure(text=f"{stats.team_swaps} / {stats.star_chests_claimed}")
                    self.kpi_guard.configure(text=str(stats.safety_blocks))
                elif kind == "probe_done":
                    rep = payload
                    self.toolbox_panel.display_probe_report(rep)
                    if rep.error and not rep.capture_ok:
                        self._append_log("ERROR", f"窗口诊断未通过：{rep.error}")
                    else:
                        self._append_log(
                            "ACTION",
                            f"窗口诊断正常：{rep.viewport_desc}，识别 {rep.ocr_count} 处文字",
                        )
                        if rep.plan is not None:
                            self.kpi_state.configure(text=rep.plan.state.zh_label)
                            self._append_log(
                                "DRYRUN",
                                f"当前在【{rep.plan.state.zh_label}】→ 打算【{rep.plan.kind.zh_label}】；{rep.plan.reason}",
                            )
                        ann = rep.saved_paths.get("annotated")
                        if ann and ann.exists():
                            self._update_preview(Image.open(ann).convert("RGB"))
                elif kind == "run_done":
                    stats = payload
                    self._runner = None
                    self._last_report = stats.report
                    is_alert = stats.stop_reason in (
                        StopReason.DIAMOND_GUARD,
                        StopReason.STAMINA_EXHAUSTED,
                        StopReason.DEFEAT_LIMIT,
                        StopReason.THREE_STAR_INCOMPLETE,
                    )
                    row_end = "error" if stats.stop_reason == StopReason.DIAMOND_GUARD else "completed"
                    for k in self._task_order:
                        if self._task_status.get(k) == "running":
                            self._task_status[k] = row_end
                    self._render_task_rows()
                    self._set_running_ui(
                        False,
                        badge_text=f"● {'安全停机' if is_alert else '已结束'}：{stats.stop_reason.zh_label[:14]}",
                        badge_bg="#450A0A" if is_alert else MAA_BLUE_SOFT,
                        badge_fg="#FCA5A5" if is_alert else INFO_CYAN,
                    )
                    if self.daily_ui.var_show_report_dlg.get():
                        show_execution_report_dialog(
                            self.root, stats.report, on_test_toast=self._test_windows_toast
                        )
        except queue.Empty:
            pass
        self.root.after(80, self._drain_events)

    def _on_close(self) -> None:
        if self._runner is not None:
            self._runner.request_stop()
        self.root.destroy()


def launch_gui() -> None:
    root = tk.Tk()
    CherryTaleAutoApp(root)
    root.mainloop()
