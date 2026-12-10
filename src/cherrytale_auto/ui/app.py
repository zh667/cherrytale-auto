from __future__ import annotations

import os
import queue
import threading
import tkinter as tk
from datetime import datetime
from tkinter import messagebox, ttk
from typing import Any, Literal

from PIL import Image, ImageTk

from cherrytale_auto import __version__
from cherrytale_auto.application import (
    CrusadeRunner,
    capture_window_snapshot,
    create_live_runner,
    get_captures_dir,
    get_logs_dir,
    list_candidate_windows,
    probe_windows,
)
from cherrytale_auto.domain.models import ActionPlan, RunConfig, RunStats, StopReason

# MAA-inspired dark slate + indigo palette
BG_ROOT = "#0F172A"
BG_CARD = "#1E293B"
BG_INPUT = "#0B1220"
BORDER = "#334155"
FG_MAIN = "#F8FAFC"
FG_MUTED = "#94A3B8"
ACCENT = "#4F46E5"
ACCENT_HOVER = "#4338CA"
SAFE_GREEN = "#10B981"
SAFE_BG = "#064E3B"
WARN_AMBER = "#F59E0B"
DANGER_RED = "#EF4444"
INFO_CYAN = "#38BDF8"


class CherryTaleAutoApp:
    """Three-column MAA-style desktop interface for Cherry Tale Crusade automation."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title(f"CherryTale Auto v{__version__} — 讨伐推图助手 (MAA Style)")
        self.root.geometry("1180x740")
        self.root.minsize(1020, 660)
        self.root.configure(bg=BG_ROOT)

        self._events: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._candidates: list[Any] = []
        self._runner: CrusadeRunner | None = None
        self._worker: threading.Thread | None = None
        self._preview_photo: ImageTk.PhotoImage | None = None

        self._configure_styles()
        self._build_layout()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        self._append_log("INFO", "欢迎使用 CherryTale Auto。首次使用建议先点「连通诊断 (Probe)」或「只读干跑」。")
        self._refresh_windows()
        self.root.after(80, self._drain_events)

    def _configure_styles(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("TFrame", background=BG_ROOT)
        style.configure("Card.TFrame", background=BG_CARD)
        style.configure("TLabel", background=BG_CARD, foreground=FG_MAIN, font=("Microsoft YaHei UI", 9))
        style.configure("Root.TLabel", background=BG_ROOT, foreground=FG_MAIN, font=("Microsoft YaHei UI", 10))
        style.configure("Muted.TLabel", background=BG_CARD, foreground=FG_MUTED, font=("Microsoft YaHei UI", 8))
        style.configure("Title.TLabel", background=BG_CARD, foreground=FG_MAIN, font=("Microsoft YaHei UI", 10, "bold"))
        style.configure(
            "TCombobox",
            fieldbackground=BG_INPUT,
            background=BG_CARD,
            foreground=FG_MAIN,
            arrowcolor=FG_MAIN,
            bordercolor=BORDER,
        )
        style.map("TCombobox", fieldbackground=[("readonly", BG_INPUT)], foreground=[("readonly", FG_MAIN)])
        style.configure(
            "Dark.TCheckbutton",
            background=BG_CARD,
            foreground=FG_MAIN,
            font=("Microsoft YaHei UI", 9),
        )
        style.map("Dark.TCheckbutton", background=[("active", BG_CARD)], foreground=[("disabled", "#64748B")])

    def _build_layout(self) -> None:
        # --- Header bar ---
        header = tk.Frame(self.root, bg=BG_CARD, height=56, highlightthickness=1, highlightbackground=BORDER)
        header.pack(fill="x", padx=12, pady=(12, 8))
        header.pack_propagate(False)

        left_hdr = tk.Frame(header, bg=BG_CARD)
        left_hdr.pack(side="left", padx=14, pady=8)
        tk.Label(
            left_hdr,
            text="CherryTale Auto",
            bg=BG_CARD,
            fg=FG_MAIN,
            font=("Microsoft YaHei UI", 13, "bold"),
        ).pack(side="left")
        tk.Label(
            left_hdr,
            text=f"  v{__version__} · 讨伐主线推进",
            bg=BG_CARD,
            fg=FG_MUTED,
            font=("Microsoft YaHei UI", 9),
        ).pack(side="left", pady=(3, 0))

        self.status_badge = tk.Label(
            header,
            text="● 待机中",
            bg="#1E3A5F",
            fg=INFO_CYAN,
            font=("Microsoft YaHei UI", 9, "bold"),
            padx=10,
            pady=4,
        )
        self.status_badge.pack(side="left", padx=12)

        right_hdr = tk.Frame(header, bg=BG_CARD)
        right_hdr.pack(side="right", padx=12)
        self._make_button(right_hdr, "扫描窗口", self._refresh_windows, bg="#334155").pack(side="left", padx=4)
        self._make_button(right_hdr, "连通诊断 (Probe)", self._run_probe_async, bg="#0369A1").pack(side="left", padx=4)
        self._make_button(right_hdr, "采集当前帧", self._run_capture_async, bg="#334155").pack(side="left", padx=4)

        # --- Main 3-column body ---
        body = tk.Frame(self.root, bg=BG_ROOT)
        body.pack(fill="both", expand=True, padx=12, pady=(0, 12))

        self._build_left_task_column(body)
        self._build_middle_settings_column(body)
        self._build_right_monitor_column(body)

    def _make_card(self, parent: tk.Widget, title: str, *, border_color: str = BORDER) -> tk.Frame:
        card = tk.Frame(
            parent,
            bg=BG_CARD,
            highlightthickness=1,
            highlightbackground=border_color,
        )
        card.pack(fill="x", pady=(0, 8))
        tk.Label(
            card,
            text=title,
            bg=BG_CARD,
            fg=FG_MAIN,
            font=("Microsoft YaHei UI", 10, "bold"),
            anchor="w",
        ).pack(fill="x", padx=12, pady=(10, 6))
        return card

    def _make_button(
        self,
        parent: tk.Widget,
        text: str,
        command: Any,
        *,
        bg: str = ACCENT,
        fg: str = FG_MAIN,
        font: tuple[Any, ...] = ("Microsoft YaHei UI", 9, "bold"),
        pady: int = 6,
    ) -> tk.Button:
        return tk.Button(
            parent,
            text=text,
            command=command,
            bg=bg,
            fg=fg,
            activebackground=ACCENT_HOVER,
            activeforeground=FG_MAIN,
            relief="flat",
            bd=0,
            cursor="hand2",
            font=font,
            padx=12,
            pady=pady,
        )

    def _build_left_task_column(self, parent: tk.Frame) -> None:
        col = tk.Frame(parent, bg=BG_ROOT, width=250)
        col.pack(side="left", fill="y", padx=(0, 8))
        col.pack_propagate(False)

        task_card = tk.Frame(col, bg=BG_CARD, highlightthickness=1, highlightbackground=BORDER)
        task_card.pack(fill="both", expand=True, pady=(0, 8))

        tk.Label(
            task_card,
            text="任务队列 (MAA 风格)",
            bg=BG_CARD,
            fg=FG_MAIN,
            font=("Microsoft YaHei UI", 10, "bold"),
            anchor="w",
        ).pack(fill="x", padx=12, pady=(10, 6))

        self.var_task_crusade = tk.BooleanVar(value=True)
        self.var_skip_three_star = tk.BooleanVar(value=True)
        self.var_auto_adjust_team = tk.BooleanVar(value=True)
        self.var_skip_story = tk.BooleanVar(value=True)
        self.var_skip_battle_anim = tk.BooleanVar(value=True)

        active_box = tk.Frame(task_card, bg="#263449", highlightthickness=1, highlightbackground=ACCENT)
        active_box.pack(fill="x", padx=10, pady=4)
        ttk.Checkbutton(
            active_box,
            text="主线讨伐推进 (Crusade)",
            variable=self.var_task_crusade,
            style="Dark.TCheckbutton",
        ).pack(anchor="w", padx=8, pady=(6, 2))
        tk.Label(
            active_box,
            text="自动选关 / 跳剧情 / 胜利点下一关",
            bg="#263449",
            fg=FG_MUTED,
            font=("Microsoft YaHei UI", 8),
        ).pack(anchor="w", padx=26, pady=(0, 6))

        sub_frame = tk.Frame(task_card, bg=BG_CARD)
        sub_frame.pack(fill="x", padx=14, pady=(6, 8))
        ttk.Checkbutton(
            sub_frame,
            text="跳过已满三星关卡（不重复打）",
            variable=self.var_skip_three_star,
            style="Dark.TCheckbutton",
        ).pack(anchor="w", pady=2)
        ttk.Checkbutton(
            sub_frame,
            text="按三星条件自动检查/补齐队伍属性",
            variable=self.var_auto_adjust_team,
            style="Dark.TCheckbutton",
        ).pack(anchor="w", pady=2)
        ttk.Checkbutton(
            sub_frame,
            text="自动跳过主线剧情",
            variable=self.var_skip_story,
            style="Dark.TCheckbutton",
        ).pack(anchor="w", pady=2)
        ttk.Checkbutton(
            sub_frame,
            text="自动点击跳过战斗演出",
            variable=self.var_skip_battle_anim,
            style="Dark.TCheckbutton",
        ).pack(anchor="w", pady=2)

        sep = tk.Frame(task_card, bg=BORDER, height=1)
        sep.pack(fill="x", padx=12, pady=8)

        tk.Label(
            task_card,
            text="后续规划任务",
            bg=BG_CARD,
            fg=FG_MUTED,
            font=("Microsoft YaHei UI", 8, "bold"),
            anchor="w",
        ).pack(fill="x", padx=12, pady=(0, 4))

        for label in ("章节满星宝箱领取 (规划中)", "每日签到与邮件 (规划中)", "素材关卡扫荡 (规划中)"):
            var = tk.BooleanVar(value=False)
            cb = ttk.Checkbutton(
                task_card, text=label, variable=var, state="disabled", style="Dark.TCheckbutton"
            )
            cb.pack(anchor="w", padx=14, pady=2)

        # Primary launch buttons (MAA Link Start area)
        btn_card = tk.Frame(col, bg=BG_CARD, highlightthickness=1, highlightbackground=BORDER)
        btn_card.pack(fill="x")

        self.btn_start = self._make_button(
            btn_card,
            "Link Start! 开始讨伐",
            lambda: self._start_run(dry_run=False),
            bg=ACCENT,
            font=("Microsoft YaHei UI", 10, "bold"),
            pady=10,
        )
        self.btn_start.pack(fill="x", padx=10, pady=(10, 6))

        self.btn_dryrun = self._make_button(
            btn_card,
            "只读干跑演练 (不点击)",
            lambda: self._start_run(dry_run=True),
            bg="#0F766E",
            pady=7,
        )
        self.btn_dryrun.pack(fill="x", padx=10, pady=(0, 6))

        self.btn_stop = self._make_button(
            btn_card,
            "停止任务",
            self._stop_run,
            bg=DANGER_RED,
            pady=7,
        )
        self.btn_stop.configure(state="disabled")
        self.btn_stop.pack(fill="x", padx=10, pady=(0, 10))

    def _build_middle_settings_column(self, parent: tk.Frame) -> None:
        col = tk.Frame(parent, bg=BG_ROOT, width=360)
        col.pack(side="left", fill="y", padx=(0, 8))
        col.pack_propagate(False)

        # Connection card
        conn = self._make_card(col, "窗口连接设置")

        self.var_target_type = tk.StringVar(value="auto")
        self.var_window_choice = tk.StringVar(value="")
        self.var_input_mode = tk.StringVar(value="background")

        self._labeled_combo(
            conn,
            "目标端优先级：",
            self.var_target_type,
            ["auto", "chrome", "pc_client"],
            on_change=lambda _e: self._refresh_windows(),
        )
        tk.Label(conn, text="目标窗口：", bg=BG_CARD, fg=FG_MUTED, font=("Microsoft YaHei UI", 8)).pack(
            anchor="w", padx=12, pady=(4, 2)
        )
        self.window_combo = ttk.Combobox(
            conn, textvariable=self.var_window_choice, state="readonly", width=42
        )
        self.window_combo.pack(fill="x", padx=12, pady=(0, 6))

        self._labeled_combo(
            conn,
            "点击方式：",
            self.var_input_mode,
            ["background", "foreground"],
        )
        tk.Label(
            conn,
            text="background = 后台 PostMessage（不抢焦点）；若游戏不响应可切 foreground",
            bg=BG_CARD,
            fg=FG_MUTED,
            font=("Microsoft YaHei UI", 8),
            wraplength=330,
            justify="left",
        ).pack(anchor="w", padx=12, pady=(0, 10))

        # Crusade params card
        params = self._make_card(col, "主线讨伐参数")

        self.var_crusade_part = tk.StringVar(value="auto (自动：优先第一部)")
        self.var_max_stages = tk.StringVar(value="0")
        self.var_max_defeats = tk.StringVar(value="2")
        self.var_stuck_timeout = tk.StringVar(value="45")
        self.var_poll_interval = tk.StringVar(value="1.2")
        self.var_save_debug = tk.BooleanVar(value=False)

        self._labeled_combo(
            params,
            "讨伐部数选择：",
            self.var_crusade_part,
            ["auto (自动：优先第一部)", "part1 (只推第一部)", "part2 (只推第二部)"],
        )
        self._labeled_entry(params, "最大通关数 (0=持续推进直至停机)：", self.var_max_stages)
        self._labeled_entry(params, "连续战败停止阈值 (次)：", self.var_max_defeats)
        self._labeled_entry(params, "界面静止/卡死超时 (秒)：", self.var_stuck_timeout)
        self._labeled_entry(params, "识别轮询间隔 (秒)：", self.var_poll_interval)
        ttk.Checkbutton(
            params,
            text="保存每帧调试截图到 local_captures/",
            variable=self.var_save_debug,
            style="Dark.TCheckbutton",
        ).pack(anchor="w", padx=12, pady=(4, 10))

        # Locked safety guard card
        guard = self._make_card(col, "🔒 安全护栏（强制锁定）", border_color=SAFE_GREEN)
        for text in (
            "✓ 钻石 / 储值 / 购买确认硬拦截：已锁定开启",
            "✓ 体力不足策略：立即安全停机（不买钻、不自动喝药）",
            "✓ 点击落点邻域二次复核：命中消费关键词自动拒点并停机",
            "✓ 断线重连上限：最多 3 次自动重连，失败则安全停机",
        ):
            tk.Label(
                guard,
                text=text,
                bg=BG_CARD,
                fg="#A7F3D0",
                font=("Microsoft YaHei UI", 8),
                anchor="w",
                justify="left",
                wraplength=330,
            ).pack(fill="x", padx=12, pady=2)
        tk.Frame(guard, bg=BG_CARD, height=6).pack()

    def _build_right_monitor_column(self, parent: tk.Frame) -> None:
        col = tk.Frame(parent, bg=BG_ROOT)
        col.pack(side="left", fill="both", expand=True)

        # KPI strip
        kpi_bar = tk.Frame(col, bg=BG_ROOT)
        kpi_bar.pack(fill="x", pady=(0, 8))

        self.kpi_state = self._make_kpi(kpi_bar, "当前界面状态", "待机中", INFO_CYAN)
        self.kpi_stages = self._make_kpi(kpi_bar, "本次已通关", "0", SAFE_GREEN)
        self.kpi_clicks = self._make_kpi(kpi_bar, "点击 / 干跑", "0 / 0", FG_MAIN)
        self.kpi_guard = self._make_kpi(kpi_bar, "安全护栏拦截", "0", WARN_AMBER)

        # Live annotated preview card
        prev_card = tk.Frame(col, bg=BG_CARD, highlightthickness=1, highlightbackground=BORDER)
        prev_card.pack(fill="x", pady=(0, 8))
        tk.Label(
            prev_card,
            text="实时画面与识别标注预览",
            bg=BG_CARD,
            fg=FG_MAIN,
            font=("Microsoft YaHei UI", 9, "bold"),
            anchor="w",
        ).pack(fill="x", padx=12, pady=(8, 4))

        self.preview_label = tk.Label(
            prev_card,
            text="点击上方「连通诊断 (Probe)」或开始任务后，将在此显示实时 OCR 标注画面",
            bg=BG_INPUT,
            fg=FG_MUTED,
            font=("Microsoft YaHei UI", 9),
            width=62,
            height=13,
        )
        self.preview_label.pack(fill="x", padx=12, pady=(0, 10))

        # Colored log card
        log_card = tk.Frame(col, bg=BG_CARD, highlightthickness=1, highlightbackground=BORDER)
        log_card.pack(fill="both", expand=True)

        log_hdr = tk.Frame(log_card, bg=BG_CARD)
        log_hdr.pack(fill="x", padx=12, pady=(8, 4))
        tk.Label(
            log_hdr,
            text="运行日志",
            bg=BG_CARD,
            fg=FG_MAIN,
            font=("Microsoft YaHei UI", 9, "bold"),
        ).pack(side="left")
        self._make_button(
            log_hdr, "打开日志目录", self._open_logs_dir, bg="#334155", pady=2
        ).pack(side="right", padx=(4, 0))
        self._make_button(
            log_hdr, "打开截图目录", self._open_captures_dir, bg="#334155", pady=2
        ).pack(side="right", padx=(4, 0))
        self._make_button(
            log_hdr, "清空日志", self._clear_logs, bg="#334155", pady=2
        ).pack(side="right")

        log_wrap = tk.Frame(log_card, bg=BG_INPUT)
        log_wrap.pack(fill="both", expand=True, padx=12, pady=(0, 10))

        self.log_text = tk.Text(
            log_wrap,
            bg=BG_INPUT,
            fg=FG_MAIN,
            insertbackground=FG_MAIN,
            relief="flat",
            font=("Microsoft YaHei UI", 9),
            wrap="word",
            state="disabled",
        )
        scroll = ttk.Scrollbar(log_wrap, orient="vertical", command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.log_text.pack(side="left", fill="both", expand=True)

        self.log_text.tag_configure("INFO", foreground="#CBD5E1")
        self.log_text.tag_configure("SCAN", foreground="#94A3B8")
        self.log_text.tag_configure("GUARD", foreground="#6EE7B7")
        self.log_text.tag_configure("ACTION", foreground=SAFE_GREEN)
        self.log_text.tag_configure("DRYRUN", foreground=INFO_CYAN)
        self.log_text.tag_configure("SUMMARY", foreground="#E0E7FF")
        self.log_text.tag_configure("WARN", foreground=WARN_AMBER)
        self.log_text.tag_configure("SAFETY", foreground="#FCA5A5", background="#450A0A")
        self.log_text.tag_configure("ERROR", foreground=DANGER_RED)

    def _make_kpi(self, parent: tk.Frame, title: str, value: str, color: str) -> tk.Label:
        box = tk.Frame(parent, bg=BG_CARD, highlightthickness=1, highlightbackground=BORDER)
        box.pack(side="left", fill="x", expand=True, padx=(0, 6))
        tk.Label(box, text=title, bg=BG_CARD, fg=FG_MUTED, font=("Microsoft YaHei UI", 8)).pack(
            anchor="w", padx=10, pady=(6, 0)
        )
        val_lbl = tk.Label(
            box, text=value, bg=BG_CARD, fg=color, font=("Microsoft YaHei UI", 11, "bold")
        )
        val_lbl.pack(anchor="w", padx=10, pady=(2, 6))
        return val_lbl

    def _labeled_combo(
        self,
        parent: tk.Frame,
        label: str,
        var: tk.StringVar,
        values: list[str],
        on_change: Any = None,
    ) -> None:
        row = tk.Frame(parent, bg=BG_CARD)
        row.pack(fill="x", padx=12, pady=3)
        tk.Label(row, text=label, bg=BG_CARD, fg=FG_MUTED, font=("Microsoft YaHei UI", 8)).pack(
            side="left"
        )
        cb = ttk.Combobox(row, textvariable=var, values=values, state="readonly", width=18)
        cb.pack(side="right")
        if on_change is not None:
            cb.bind("<<ComboboxSelected>>", on_change)

    def _labeled_entry(self, parent: tk.Frame, label: str, var: tk.StringVar) -> None:
        row = tk.Frame(parent, bg=BG_CARD)
        row.pack(fill="x", padx=12, pady=3)
        tk.Label(row, text=label, bg=BG_CARD, fg=FG_MUTED, font=("Microsoft YaHei UI", 8)).pack(
            side="left"
        )
        entry = tk.Entry(
            row,
            textvariable=var,
            width=10,
            bg=BG_INPUT,
            fg=FG_MAIN,
            insertbackground=FG_MAIN,
            relief="flat",
            highlightthickness=1,
            highlightbackground=BORDER,
            justify="right",
        )
        entry.pack(side="right")

    _LEVEL_LABELS_ZH = {
        "INFO": "说明",
        "SCAN": "观察",
        "GUARD": "护栏",
        "ACTION": "点击",
        "DRYRUN": "演练",
        "SUMMARY": "战报",
        "WARN": "提醒",
        "SAFETY": "拦截",
        "ERROR": "异常",
    }

    def _append_log(self, level: str, message: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        tag = level if level in self._LEVEL_LABELS_ZH else "INFO"
        zh_tag = self._LEVEL_LABELS_ZH.get(tag, level)
        self.log_text.configure(state="normal")
        self.log_text.insert("end", f"[{ts}] 【{zh_tag}】{message}\n", tag)
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _clear_logs(self) -> None:
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    def _open_captures_dir(self) -> None:
        path = get_captures_dir()
        try:
            os.startfile(str(path))  # type: ignore[attr-defined]
        except Exception as exc:
            self._append_log("ERROR", f"无法打开截图目录 {path}: {exc}")

    def _open_logs_dir(self) -> None:
        path = get_logs_dir()
        try:
            os.startfile(str(path))  # type: ignore[attr-defined]
        except Exception as exc:
            self._append_log("ERROR", f"无法打开日志目录 {path}: {exc}")

    def _refresh_windows(self) -> None:
        target: Literal["auto", "chrome", "pc_client"] = self.var_target_type.get()  # type: ignore[assignment]
        try:
            self._candidates = list_candidate_windows(window_target=target)
        except Exception as exc:
            self._candidates = []
            self._append_log("ERROR", f"扫描窗口失败: {exc}")
            return

        labels = [c.display_label() for c in self._candidates]
        self.window_combo["values"] = labels
        if labels:
            self.window_combo.current(0)
            self._append_log("INFO", f"发现 {len(labels)} 个候选窗口，默认选中: {labels[0]}")
        else:
            self.var_window_choice.set("")
            self._append_log("WARN", "未发现可见的 Chrome 或 CherryTale 窗口（请确认游戏窗口未最小化）。")

    def _selected_candidate(self) -> Any | None:
        idx = self.window_combo.current()
        if 0 <= idx < len(self._candidates):
            return self._candidates[idx]
        return self._candidates[0] if self._candidates else None

    def _update_preview(self, pil_image: Image.Image) -> None:
        target_w, target_h = 460, 240
        img = pil_image.copy()
        img.thumbnail((target_w, target_h), Image.Resampling.LANCZOS)
        self._preview_photo = ImageTk.PhotoImage(img)
        self.preview_label.configure(image=self._preview_photo, text="", width=target_w, height=target_h)

    def _set_running_ui(self, running: bool, *, badge_text: str, badge_bg: str, badge_fg: str) -> None:
        state_btn = "disabled" if running else "normal"
        self.btn_start.configure(state=state_btn)
        self.btn_dryrun.configure(state=state_btn)
        self.btn_stop.configure(state="normal" if running else "disabled")
        self.status_badge.configure(text=badge_text, bg=badge_bg, fg=badge_fg)

    def _run_probe_async(self) -> None:
        cand = self._selected_candidate()
        if cand is None:
            self._refresh_windows()
            cand = self._selected_candidate()
        if cand is None:
            messagebox.showwarning("未发现窗口", "请先打开游戏窗口（不要最小化），再点击「扫描窗口」。")
            return
        self._append_log("INFO", f"开始只读连通诊断 (Probe): {cand.display_label()} ...")

        def _job() -> None:
            try:
                report = probe_windows(hwnd=cand.hwnd)
                self._events.put(("probe_done", report))
            except Exception as exc:
                self._events.put(("log", ("ERROR", f"诊断失败: {exc}")))

        threading.Thread(target=_job, daemon=True).start()

    def _run_capture_async(self) -> None:
        cand = self._selected_candidate()
        if cand is None:
            messagebox.showwarning("未发现窗口", "请先打开并选中游戏窗口。")
            return
        self._append_log("INFO", "正在采集当前窗口截图与 OCR 样本...")

        def _job() -> None:
            try:
                saved = capture_window_snapshot(label="gui_manual", hwnd=cand.hwnd)
                self._events.put(("log", ("ACTION", f"采集完成，已保存至: {saved.get('annotated') or saved.get('raw')}")))
                ann_path = saved.get("annotated") or saved.get("raw")
                if ann_path and ann_path.exists():
                    self._events.put(("preview", Image.open(ann_path).convert("RGB")))
            except Exception as exc:
                self._events.put(("log", ("ERROR", f"采集失败: {exc}")))

        threading.Thread(target=_job, daemon=True).start()

    def _parse_config(self, *, dry_run: bool) -> RunConfig:
        part_raw = self.var_crusade_part.get().strip().split()[0]
        crusade_part: Literal["auto", "part1", "part2"] = (
            part_raw if part_raw in ("auto", "part1", "part2") else "auto"  # type: ignore[assignment]
        )
        return RunConfig(
            window_target=self.var_target_type.get(),  # type: ignore[arg-type]
            input_mode=self.var_input_mode.get(),  # type: ignore[arg-type]
            crusade_part=crusade_part,
            dry_run=dry_run,
            max_stages=int(self.var_max_stages.get().strip() or "0"),
            max_consecutive_defeats=int(self.var_max_defeats.get().strip() or "2"),
            stuck_timeout_sec=float(self.var_stuck_timeout.get().strip() or "45"),
            poll_interval_sec=float(self.var_poll_interval.get().strip() or "1.2"),
            auto_skip_story=bool(self.var_skip_story.get()),
            auto_skip_battle_anim=bool(self.var_skip_battle_anim.get()),
            skip_three_star_stages=bool(self.var_skip_three_star.get()),
            auto_adjust_team=bool(self.var_auto_adjust_team.get()),
            save_debug_frames=bool(self.var_save_debug.get()),
        )

    def _start_run(self, *, dry_run: bool) -> None:
        if not self.var_task_crusade.get():
            messagebox.showinfo("提示", "请先在左侧任务队列勾选「主线讨伐推进 (Crusade)」。")
            return
        cand = self._selected_candidate()
        if cand is None:
            self._refresh_windows()
            cand = self._selected_candidate()
        if cand is None:
            messagebox.showwarning("未发现窗口", "未找到可用游戏窗口，请先打开游戏并点「扫描窗口」。")
            return
        if cand.is_minimized:
            messagebox.showwarning("窗口已最小化", "目标窗口处于最小化状态，请先恢复窗口（允许被其他窗口盖住）。")
            return

        try:
            config = self._parse_config(dry_run=dry_run)
        except Exception as exc:
            messagebox.showerror("参数错误", f"请检查参数输入：{exc}")
            return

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
                    lvl, msg = payload
                    self._append_log(lvl, msg)
                elif kind == "preview":
                    self._update_preview(payload)
                elif kind == "state":
                    stats: RunStats
                    plan: ActionPlan
                    stats, plan = payload
                    self.kpi_state.configure(text=plan.state.zh_label)
                    self.kpi_stages.configure(text=str(stats.stages_cleared))
                    self.kpi_clicks.configure(text=f"{stats.clicks_executed} / {stats.clicks_dry_run}")
                    self.kpi_guard.configure(text=str(stats.safety_blocks))
                elif kind == "probe_done":
                    rep = payload
                    if rep.error and not rep.capture_ok:
                        self._append_log("ERROR", f"连通诊断未通过：{rep.error}")
                    else:
                        self._append_log(
                            "ACTION",
                            f"连通诊断成功！后台截屏清晰（有效像素 {rep.non_black_ratio * 100:.1f}%），共识别到 {rep.ocr_count} 处文字",
                        )
                        if rep.sample_texts:
                            self._append_log("SCAN", "画面识别到的文字：" + " / ".join(rep.sample_texts[:10]))
                        if rep.plan is not None:
                            self.kpi_state.configure(text=rep.plan.state.zh_label)
                            self._append_log(
                                "DRYRUN",
                                f"当前处于【{rep.plan.state.zh_label}】→ 打算【{rep.plan.kind.zh_label}】；依据：{rep.plan.reason}",
                            )
                        ann = rep.saved_paths.get("annotated")
                        if ann and ann.exists():
                            self._update_preview(Image.open(ann).convert("RGB"))
                elif kind == "run_done":
                    stats = payload
                    self._runner = None
                    if stats.stop_reason in (StopReason.DIAMOND_GUARD, StopReason.STAMINA_EXHAUSTED):
                        self._set_running_ui(
                            False,
                            badge_text=f"● 安全停机：{stats.stop_reason.zh_label[:16]}",
                            badge_bg="#450A0A",
                            badge_fg="#FCA5A5",
                        )
                    else:
                        self._set_running_ui(
                            False,
                            badge_text=f"● 已停止：{stats.stop_reason.zh_label[:16]}",
                            badge_bg="#1E3A5F",
                            badge_fg=INFO_CYAN,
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
