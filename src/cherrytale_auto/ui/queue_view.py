from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Any, Literal

from cherrytale_auto.ui.daily_task_panels import DailyTaskSettingsState
from cherrytale_auto.ui.theme import (
    BG_ELEVATED,
    BG_INPUT,
    BG_PANEL,
    BG_ROOT,
    BORDER,
    DANGER_RED,
    FG_MAIN,
    FG_MUTED,
    FG_SUB,
    FONT_FAMILY,
    INFO_CYAN,
    MAA_BLUE,
    MAA_BLUE_HOVER,
    ROW_COMPLETED,
    ROW_EDITING,
    ROW_ERROR,
    ROW_IDLE,
    ROW_RUNNING,
    SAFE_GREEN,
    WARN_AMBER,
    make_card_frame,
    make_flat_button,
    make_labeled_combo,
    make_labeled_entry,
)

POST_ACTION_LABELS: dict[str, str] = {
    "无动作 (停留在当前界面)": "none",
    "安全返回游戏主页": "return_home",
    "播放系统提示音": "beep",
}


class TaskQueueViewMixin:
    """Tab 1: Authentic MAA v6.x 3-Column TaskQueueView (Left Queue / Center Gear / Right Monitor)."""

    # Attributes provided by CherryTaleAutoApp
    _task_order: list[str]
    _task_status: dict[str, str]
    _active_gear: str
    _sub_tab: Literal["basic", "advanced"]
    _candidates: list[Any]
    daily_ui: DailyTaskSettingsState
    var_enable_wakeup: tk.BooleanVar
    var_task_banquet_idle: tk.BooleanVar
    var_task_material: tk.BooleanVar
    var_task_relic: tk.BooleanVar
    var_task_arena: tk.BooleanVar
    var_task_crusade: tk.BooleanVar
    var_task_universal: tk.BooleanVar
    var_task_awards: tk.BooleanVar
    var_claim_chests: tk.BooleanVar
    var_guard_locked: tk.BooleanVar
    var_window_choice: tk.StringVar
    var_input_mode: tk.StringVar
    var_crusade_part: tk.StringVar
    var_target_area: tk.StringVar
    var_max_stages: tk.StringVar
    var_max_defeats: tk.StringVar
    var_stuck_timeout: tk.StringVar
    var_poll_interval: tk.StringVar
    var_skip_three_star: tk.BooleanVar
    var_auto_adjust_team: tk.BooleanVar
    var_skip_story: tk.BooleanVar
    var_skip_battle_anim: tk.BooleanVar
    var_save_debug: tk.BooleanVar
    var_post_action: tk.StringVar
    var_verbose_logs: tk.BooleanVar

    def switch_tab(self, key: str) -> None: ...
    def _refresh_windows(self) -> None: ...
    def _on_primary_start_or_stop(self) -> None: ...
    def _start_run(self, *, dry_run: bool) -> None: ...
    def _run_probe_async(self) -> None: ...
    def _rerender_logs(self) -> None: ...
    def _open_logs_dir(self) -> None: ...
    def _clear_logs(self) -> None: ...
    def _test_windows_toast(self) -> None: ...
    def _show_last_report_dialog(self) -> None: ...
    def _get_universal_queue_items(self) -> list[Any]: ...

    def _build_queue_tab(self, parent: tk.Frame) -> None:
        self._build_left_queue_col(parent)
        self._build_center_gear_col(parent)
        self._build_right_monitor_col(parent)

    def _build_left_queue_col(self, parent: tk.Frame) -> None:
        col = tk.Frame(parent, bg=BG_ROOT, width=268)
        col.pack(side="left", fill="y", padx=(0, 10))
        col.pack_propagate(False)

        q_card = tk.Frame(col, bg=BG_PANEL, highlightthickness=1, highlightbackground=BORDER)
        q_card.pack(fill="both", expand=True)

        tk.Label(
            q_card,
            text="任务列表",
            bg=BG_PANEL,
            fg=FG_MAIN,
            font=(FONT_FAMILY, 10, "bold"),
            anchor="w",
        ).pack(fill="x", padx=12, pady=(10, 6))

        self._rows_container = tk.Frame(q_card, bg=BG_PANEL)
        self._rows_container.pack(fill="x", padx=10)
        self._render_task_rows()

        q_tools = tk.Frame(q_card, bg=BG_PANEL)
        q_tools.pack(fill="x", padx=10, pady=(6, 8))
        make_flat_button(q_tools, "全选", lambda: self._set_all_tasks(True), padx=8, pady=3).pack(
            side="left", padx=(0, 4)
        )
        make_flat_button(q_tools, "清空", lambda: self._set_all_tasks(False), padx=8, pady=3).pack(
            side="left"
        )
        make_flat_button(q_tools, "↓", lambda: self._move_active_task(1), padx=8, pady=3).pack(
            side="right"
        )
        make_flat_button(q_tools, "↑", lambda: self._move_active_task(-1), padx=8, pady=3).pack(
            side="right", padx=(0, 4)
        )

        tk.Frame(q_card, bg=BORDER, height=1).pack(fill="x", padx=12, pady=6)

        post_row = tk.Frame(q_card, bg=BG_PANEL)
        post_row.pack(fill="x", padx=12, pady=2)
        tk.Label(post_row, text="完成后", bg=BG_PANEL, fg=FG_MUTED, font=(FONT_FAMILY, 9)).pack(side="left")
        self._lbl_post_summary = tk.Label(
            post_row, text="无动作", bg=BG_PANEL, fg=FG_SUB, font=(FONT_FAMILY, 9)
        )
        self._lbl_post_summary.pack(side="left", padx=8)
        self._btn_post_gear = make_flat_button(
            post_row, "⚙", lambda: self.select_task_gear("post"), padx=8, pady=2
        )
        self._btn_post_gear.pack(side="right")

        bottom_box = tk.Frame(q_card, bg=BG_PANEL)
        bottom_box.pack(side="bottom", fill="x", padx=12, pady=12)

        self.btn_primary = make_flat_button(
            bottom_box,
            "开始",
            self._on_primary_start_or_stop,
            bg=MAA_BLUE,
            active_bg=MAA_BLUE_HOVER,
            font=(FONT_FAMILY, 11, "bold"),
            pady=10,
        )
        self.btn_primary.pack(fill="x", pady=(0, 6))

        self.btn_dryrun = make_flat_button(
            bottom_box,
            "只读干跑演练 (不点击)",
            lambda: self._start_run(dry_run=True),
            bg="#0F766E",
            active_bg="#115E59",
            font=(FONT_FAMILY, 9, "bold"),
            pady=6,
        )
        self.btn_dryrun.pack(fill="x")

    def _task_meta(self, key: str) -> tuple[str, tk.BooleanVar, bool]:
        mapping: dict[str, tuple[str, tk.BooleanVar, bool]] = {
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

    def _render_task_rows(self) -> None:
        for child in self._rows_container.winfo_children():
            child.destroy()

        for key in self._task_order:
            title, var, locked = self._task_meta(key)
            status = self._task_status.get(key, "idle")
            is_editing = self._active_gear == key
            bg = {
                "running": ROW_RUNNING,
                "completed": ROW_COMPLETED,
                "error": ROW_ERROR,
            }.get(status, ROW_EDITING if is_editing else ROW_IDLE)
            border_c = MAA_BLUE if is_editing else BORDER

            row = tk.Frame(
                self._rows_container,
                bg=bg,
                highlightthickness=1,
                highlightbackground=border_c,
            )
            row.pack(fill="x", pady=2)

            cb = tk.Checkbutton(
                row,
                text=title + (" 🔒" if locked else ""),
                variable=var,
                state="disabled" if locked else "normal",
                bg=bg,
                fg=FG_MAIN,
                activebackground=bg,
                activeforeground=FG_MAIN,
                selectcolor=BG_INPUT,
                disabledforeground=SAFE_GREEN,
                font=(FONT_FAMILY, 9, "bold" if is_editing else "normal"),
                anchor="w",
                bd=0,
                cursor="hand2",
            )
            cb.pack(side="left", fill="x", expand=True, padx=6, pady=3)

            gear_btn = make_flat_button(
                row,
                "⚙",
                lambda k=key: self.select_task_gear(k),
                bg=MAA_BLUE if is_editing else BG_ELEVATED,
                active_bg=MAA_BLUE_HOVER,
                padx=7,
                pady=2,
            )
            gear_btn.pack(side="right", padx=5, pady=2)

        if hasattr(self, "_btn_post_gear"):
            post_sel = self._active_gear == "post"
            self._btn_post_gear.configure(bg=MAA_BLUE if post_sel else BG_ELEVATED)

    def _set_all_tasks(self, enabled: bool) -> None:
        for k in self._task_order:
            if k == "guard":
                continue
            _, var, _ = self._task_meta(k)
            var.set(enabled)

    def _move_active_task(self, delta: int) -> None:
        if self._active_gear not in self._task_order:
            return
        idx = self._task_order.index(self._active_gear)
        new_idx = idx + delta
        if 0 <= new_idx < len(self._task_order):
            self._task_order[idx], self._task_order[new_idx] = (
                self._task_order[new_idx],
                self._task_order[idx],
            )
            self._render_task_rows()

    def _build_center_gear_col(self, parent: tk.Frame) -> None:
        col = tk.Frame(parent, bg=BG_ROOT, width=350)
        col.pack(side="left", fill="y", padx=(0, 10))
        col.pack_propagate(False)

        self._gear_card = tk.Frame(col, bg=BG_PANEL, highlightthickness=1, highlightbackground=BORDER)
        self._gear_card.pack(fill="both", expand=True, pady=(0, 8))

        self._gear_title = tk.Label(
            self._gear_card,
            text="主线讨伐 — 任务设置",
            bg=BG_PANEL,
            fg=FG_MAIN,
            font=(FONT_FAMILY, 10, "bold"),
            anchor="w",
        )
        self._gear_title.pack(fill="x", padx=12, pady=(10, 4))

        self._gear_body = tk.Frame(self._gear_card, bg=BG_PANEL)
        self._gear_body.pack(fill="both", expand=True)

        sub_bar = tk.Frame(self._gear_card, bg=BG_PANEL)
        sub_bar.pack(side="bottom", fill="x", padx=12, pady=10)
        self._btn_sub_basic = make_flat_button(
            sub_bar, "常规设置", lambda: self._switch_sub_tab("basic"), pady=4
        )
        self._btn_sub_basic.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self._btn_sub_adv = make_flat_button(
            sub_bar, "高级设置", lambda: self._switch_sub_tab("advanced"), pady=4
        )
        self._btn_sub_adv.pack(side="left", fill="x", expand=True)

        tip_card = make_card_frame(col, "讨伐章节解锁与安全提示", border_color=SAFE_GREEN, pady=(0, 0))
        for line in (
            "· 第一部 1-1..3-6 (Lv.1) → 4-1 (Lv.22) → 8-1 (Lv.50)",
            "· 第二部 1-1「通道」最低需 Lv.40（未满40级遇锁自动回刷第一部三星）",
            "· 🔒 钻石防误花硬护栏已锁定 | 体力耗尽或弹体力药框即刻停机",
        ):
            tk.Label(
                tip_card,
                text=line,
                bg=BG_PANEL,
                fg="#A7F3D0",
                font=(FONT_FAMILY, 8),
                anchor="w",
                justify="left",
                wraplength=324,
            ).pack(fill="x", padx=12, pady=2)
        tk.Frame(tip_card, bg=BG_PANEL, height=6).pack()

    def _switch_sub_tab(self, sub: Literal["basic", "advanced"]) -> None:
        self._sub_tab = sub
        self.select_task_gear(self._active_gear)

    def select_task_gear(self, key: str) -> None:
        self._active_gear = key
        self._render_task_rows()
        self._btn_sub_basic.configure(bg=MAA_BLUE if self._sub_tab == "basic" else BG_ELEVATED)
        self._btn_sub_adv.configure(bg=MAA_BLUE if self._sub_tab == "advanced" else BG_ELEVATED)

        for child in self._gear_body.winfo_children():
            child.destroy()

        if self._sub_tab == "advanced":
            self._gear_title.configure(text="窗口绑定与高级执行参数")
            self._populate_advanced_gear(self._gear_body)
            return

        titles = {
            "wakeup": "开始唤醒 — 常规设置",
            "banquet_idle": "体力与挂机补给 — 宴席/草人/船舱",
            "material": "素材关卡日常 — 类型与次数",
            "relic": "降临 · 遗迹日常 — 属性与扫荡",
            "arena": "竞技日常 — 炼成阵 / 竞技场 / 天命对决",
            "crusade": "主线讨伐 — 常规设置",
            "universal_stages": "总关卡刷取清单 — 已选任务",
            "awards": "奖励一键领取 — 任务/邮件/福利/公会",
            "chests": "章节星数宝箱 — 常规设置",
            "guard": "异常与消费守护 — 规则详情",
            "post": "完成后动作与 Windows 通知",
        }
        self._gear_title.configure(text=titles.get(key, "任务设置"))

        if key == "crusade":
            self._populate_crusade_gear(self._gear_body)
        elif key == "banquet_idle":
            self.daily_ui.render_banquet_idle(self._gear_body)
        elif key == "material":
            self.daily_ui.render_material(self._gear_body)
        elif key == "relic":
            self.daily_ui.render_relic(self._gear_body)
        elif key == "arena":
            self.daily_ui.render_arena(self._gear_body)
        elif key == "universal_stages":
            self.daily_ui.render_universal_summary(
                self._gear_body,
                self._get_universal_queue_items(),
                lambda: self.switch_tab("selector"),
            )
        elif key == "awards":
            self.daily_ui.render_awards(self._gear_body)
        elif key == "wakeup":
            self._populate_simple_desc(
                self._gear_body,
                self.var_enable_wakeup,
                "启用登录/大厅自动唤醒并进入讨伐",
                "开启后：当游戏停在「点击开始 / 公告弹窗 / 签到关闭 / 主界面大厅」时，自动安全关闭非消费公告并点进右下角「冒险 → 讨伐」。\n\n关闭后：仅当画面已经在讨伐章节或关卡内时才执行操作。",
            )
        elif key == "chests":
            self._populate_simple_desc(
                self._gear_body,
                self.var_claim_chests,
                "自动检测并领取章节右下角星数宝箱",
                "基于客户端 Prefab (Setp1..3_Chest/Chest_open_all/RedDot) 精确检测宝箱右上角红点（避开第3档18★宝箱本身的红盖子贴图），有可领红点时自动点领并收下奖励。",
            )
        elif key == "guard":
            tk.Label(
                self._gear_body,
                text=(
                    "该守护模块永久开启，不可关闭：\n\n"
                    "1. 每次点击前对整屏与落点半径复核消费禁词（钻石/召唤石/购买/储值/礼包/VIP）。\n"
                    "2. 遇到「体力不足」或「使用道具恢复体力」弹窗立即安全停机。\n"
                    "3. 网络波动断线自动重试最多 3 次；连续战败达阈值立即停机。"
                ),
                bg=BG_PANEL,
                fg=FG_SUB,
                font=(FONT_FAMILY, 9),
                justify="left",
                wraplength=320,
            ).pack(anchor="w", padx=12, pady=8)
            make_labeled_entry(self._gear_body, "连续战败停机阈值 (次)：", self.var_max_defeats)
        elif key == "post":
            make_labeled_combo(
                self._gear_body,
                "任务结束动作：",
                self.var_post_action,
                list(POST_ACTION_LABELS.keys()),
                width=22,
                on_change=lambda _e: self._sync_post_summary(),
            )
            self.daily_ui.render_notification_extras(
                self._gear_body,
                self._test_windows_toast,
                self._show_last_report_dialog,
            )

    def _populate_simple_desc(
        self, host: tk.Frame, var: tk.BooleanVar, cb_label: str, desc: str
    ) -> None:
        ttk.Checkbutton(host, text=cb_label, variable=var, style="Dark.TCheckbutton").pack(
            anchor="w", padx=12, pady=(6, 8)
        )
        tk.Label(
            host,
            text=desc,
            bg=BG_PANEL,
            fg=FG_MUTED,
            font=(FONT_FAMILY, 9),
            justify="left",
            wraplength=320,
        ).pack(anchor="w", padx=12, pady=4)

    def _populate_crusade_gear(self, host: tk.Frame) -> None:
        combos = (
            ("讨伐部数：", self.var_crusade_part, ["auto (自动：优先第一部)", "part1 (只推第一部)", "part2 (只推第二部)"]),
            ("推图起点：", self.var_sweep_mode, ["normal (推进当前/最新主线)", "sweep (从头查漏补星 1-1起)"]),
            ("过关策略：", self.var_clear_strategy, ["three_star (三星优先)", "push_only (推图优先：过关就行)"]),
            ("未满三星：", self.var_incomplete_action, ["pause (直接暂停，推荐)", "skip_next (本轮跳过找下一关)"]),
            ("推图阵容：", self.var_team_build_mode, ["auto_power (一键组队：战力优先)", "player_custom (玩家自选固定阵容)"]),
        )
        for lbl, var, opts in combos:
            make_labeled_combo(host, lbl, var, opts, width=22)

        entry_kw: dict[str, Any] = {
            "bg": BG_INPUT,
            "fg": FG_MAIN,
            "insertbackground": FG_MAIN,
            "relief": "flat",
            "highlightthickness": 1,
            "highlightbackground": BORDER,
            "font": (FONT_FAMILY, 9),
        }
        t_row = tk.Frame(host, bg=BG_PANEL)
        t_row.pack(fill="x", padx=12, pady=3)
        tk.Label(t_row, text="目标章节/区间：", bg=BG_PANEL, fg=FG_SUB, font=(FONT_FAMILY, 9)).pack(side="left")
        make_flat_button(t_row, "从列表选", lambda: self.switch_tab("catalog"), padx=8, pady=2).pack(side="right", padx=(4, 0))
        tk.Entry(t_row, textvariable=self.var_target_area, width=13, **entry_kw).pack(side="right")

        num_row = tk.Frame(host, bg=BG_PANEL)
        num_row.pack(fill="x", padx=12, pady=3)
        tk.Label(num_row, text="最多通关(0=不限):", bg=BG_PANEL, fg=FG_SUB, font=(FONT_FAMILY, 9)).pack(side="left")
        tk.Entry(num_row, textvariable=self.var_max_stages, width=5, **entry_kw).pack(side="left", padx=(4, 12))
        tk.Label(num_row, text="连败停机:", bg=BG_PANEL, fg=FG_SUB, font=(FONT_FAMILY, 9)).pack(side="left")
        tk.Entry(num_row, textvariable=self.var_max_defeats, width=4, **entry_kw).pack(side="left", padx=(4, 0))

        tk.Frame(host, bg=BORDER, height=1).pack(fill="x", padx=12, pady=6)
        for text, var in (
            ("按三星条件自动检查/补齐队伍特定属性", self.var_auto_adjust_team),
            ("跳过已满三星关卡（不重复刷）", self.var_skip_three_star),
            ("自动领取章节右下角星数宝箱（6★/12★/18★）", self.var_claim_chests),
            ("自动跳过主线对话剧情", self.var_skip_story),
            ("自动点击跳过战斗演出", self.var_skip_battle_anim),
        ):
            ttk.Checkbutton(host, text=text, variable=var, style="Dark.TCheckbutton").pack(anchor="w", padx=12, pady=1)

    def _populate_advanced_gear(self, host: tk.Frame) -> None:
        row = tk.Frame(host, bg=BG_PANEL)
        row.pack(fill="x", padx=12, pady=4)
        tk.Label(row, text="当前绑定窗口：", bg=BG_PANEL, fg=FG_SUB, font=(FONT_FAMILY, 9)).pack(
            side="left"
        )
        make_flat_button(row, "刷新窗口", self._refresh_windows, padx=8, pady=2).pack(side="right")

        self.quick_win_combo = ttk.Combobox(
            host, textvariable=self.var_window_choice, state="readonly", width=40
        )
        self.quick_win_combo["values"] = [c.display_label() for c in self._candidates]
        self.quick_win_combo.pack(fill="x", padx=12, pady=(0, 6))

        make_labeled_combo(host, "点击投递方式：", self.var_input_mode, ["background", "foreground"])
        make_labeled_entry(host, "轮询间隔 (秒)：", self.var_poll_interval)
        make_labeled_entry(host, "静止超时 (秒)：", self.var_stuck_timeout)
        ttk.Checkbutton(
            host,
            text="保存每帧调试截图到 local_captures/",
            variable=self.var_save_debug,
            style="Dark.TCheckbutton",
        ).pack(anchor="w", padx=12, pady=6)

    def _sync_post_summary(self) -> None:
        raw = self.var_post_action.get().split()[0]
        self._lbl_post_summary.configure(text=raw)

    def _build_right_monitor_col(self, parent: tk.Frame) -> None:
        col = tk.Frame(parent, bg=BG_ROOT)
        col.pack(side="left", fill="both", expand=True)

        kpi_bar = tk.Frame(col, bg=BG_ROOT)
        kpi_bar.pack(fill="x", pady=(0, 8))
        self.kpi_state = self._make_kpi(kpi_bar, "当前界面", "待机中", INFO_CYAN)
        self.kpi_stages = self._make_kpi(kpi_bar, "通关 / 跳三星", "0 / 0", SAFE_GREEN)
        self.kpi_team = self._make_kpi(kpi_bar, "换阵 / 领宝箱", "0 / 0", FG_MAIN)
        self.kpi_guard = self._make_kpi(kpi_bar, "安全护栏拦截", "0", WARN_AMBER)

        prev_card = tk.Frame(col, bg=BG_PANEL, highlightthickness=1, highlightbackground=BORDER)
        prev_card.pack(fill="x", pady=(0, 8))
        p_hdr = tk.Frame(prev_card, bg=BG_PANEL)
        p_hdr.pack(fill="x", padx=12, pady=(8, 4))
        tk.Label(
            p_hdr, text="实时后台标注画面微缩预览", bg=BG_PANEL, fg=FG_MAIN, font=(FONT_FAMILY, 9, "bold")
        ).pack(side="left")
        make_flat_button(p_hdr, "诊断当前帧 (Probe)", self._run_probe_async, padx=8, pady=2).pack(
            side="right"
        )

        self.preview_label = tk.Label(
            prev_card,
            text="启动任务或点右上角「诊断当前帧」后，将在此实时显示 1136×640 画布与落点准星",
            bg=BG_INPUT,
            fg=FG_MUTED,
            font=(FONT_FAMILY, 9),
            height=11,
        )
        self.preview_label.pack(fill="x", padx=12, pady=(0, 8))

        log_card = tk.Frame(col, bg=BG_PANEL, highlightthickness=1, highlightbackground=BORDER)
        log_card.pack(fill="both", expand=True)

        l_hdr = tk.Frame(log_card, bg=BG_PANEL)
        l_hdr.pack(fill="x", padx=12, pady=(8, 4))
        tk.Label(l_hdr, text="运行日志", bg=BG_PANEL, fg=FG_MAIN, font=(FONT_FAMILY, 9, "bold")).pack(
            side="left"
        )
        ttk.Checkbutton(
            l_hdr,
            text="显示每帧观察详情",
            variable=self.var_verbose_logs,
            command=self._rerender_logs,
            style="Dark.TCheckbutton",
        ).pack(side="left", padx=10)
        make_flat_button(l_hdr, "日志目录", self._open_logs_dir, padx=8, pady=2).pack(
            side="right", padx=(4, 0)
        )
        make_flat_button(l_hdr, "上次战报", self._show_last_report_dialog, padx=8, pady=2).pack(
            side="right", padx=(4, 0)
        )
        make_flat_button(l_hdr, "清空", self._clear_logs, padx=8, pady=2).pack(side="right")

        wrap = tk.Frame(log_card, bg=BG_INPUT)
        wrap.pack(fill="both", expand=True, padx=12, pady=(0, 10))
        self.log_text = tk.Text(
            wrap,
            bg=BG_INPUT,
            fg=FG_MAIN,
            relief="flat",
            font=(FONT_FAMILY, 9),
            wrap="word",
            state="disabled",
        )
        scroll = ttk.Scrollbar(wrap, orient="vertical", command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.log_text.pack(side="left", fill="both", expand=True)

        for tag, fg in (
            ("INFO", "#D4D4D8"),
            ("SCAN", "#9CA3AF"),
            ("GUARD", "#6EE7B7"),
            ("ACTION", SAFE_GREEN),
            ("DRYRUN", INFO_CYAN),
            ("SUMMARY", "#E0E7FF"),
            ("WARN", WARN_AMBER),
            ("ERROR", DANGER_RED),
        ):
            self.log_text.tag_configure(tag, foreground=fg)
        self.log_text.tag_configure("SAFETY", foreground="#FCA5A5", background="#450A0A")

    def _make_kpi(self, parent: tk.Frame, title: str, value: str, color: str) -> tk.Label:
        box = tk.Frame(parent, bg=BG_PANEL, highlightthickness=1, highlightbackground=BORDER)
        box.pack(side="left", fill="x", expand=True, padx=(0, 6))
        tk.Label(box, text=title, bg=BG_PANEL, fg=FG_MUTED, font=(FONT_FAMILY, 8)).pack(
            anchor="w", padx=10, pady=(5, 0)
        )
        lbl = tk.Label(box, text=value, bg=BG_PANEL, fg=color, font=(FONT_FAMILY, 10, "bold"))
        lbl.pack(anchor="w", padx=10, pady=(1, 5))
        return lbl
