from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import ttk

from cherrytale_auto import __version__
from cherrytale_auto.ui.theme import (
    BG_ELEVATED,
    BG_PANEL,
    BG_ROOT,
    FG_MAIN,
    FG_MUTED,
    FG_SUB,
    FONT_FAMILY,
    MAA_BLUE,
    SAFE_GREEN,
    make_card_frame,
    make_flat_button,
    make_labeled_combo,
    make_labeled_entry,
)


class SettingsPanel(tk.Frame):
    """Tab 4: MAA SettingsView-style 2-pane global settings & safety specification."""

    def __init__(
        self,
        parent: tk.Widget,
        *,
        var_target_type: tk.StringVar,
        var_window_choice: tk.StringVar,
        var_input_mode: tk.StringVar,
        var_poll_interval: tk.StringVar,
        var_stuck_timeout: tk.StringVar,
        var_click_jitter: tk.StringVar,
        var_save_debug: tk.BooleanVar,
        on_refresh_windows: Callable[[], None],
        on_open_captures: Callable[[], None],
        on_open_logs: Callable[[], None],
    ) -> None:
        super().__init__(parent, bg=BG_ROOT)
        self._var_target_type = var_target_type
        self._var_window_choice = var_window_choice
        self._var_input_mode = var_input_mode
        self._var_poll_interval = var_poll_interval
        self._var_stuck_timeout = var_stuck_timeout
        self._var_click_jitter = var_click_jitter
        self._var_save_debug = var_save_debug
        self._on_refresh_windows = on_refresh_windows
        self._on_open_captures = on_open_captures
        self._on_open_logs = on_open_logs

        self._nav_buttons: dict[str, tk.Button] = {}
        self._pages: dict[str, tk.Frame] = {}
        self.window_combo: ttk.Combobox | None = None

        self._build_layout()
        self.select_category("conn")

    def _build_layout(self) -> None:
        nav = tk.Frame(self, bg=BG_PANEL, width=200)
        nav.pack(side="left", fill="y", padx=(0, 12))
        nav.pack_propagate(False)

        tk.Label(
            nav,
            text="全局设置分类",
            bg=BG_PANEL,
            fg=FG_MUTED,
            font=(FONT_FAMILY, 8, "bold"),
            anchor="w",
        ).pack(fill="x", padx=14, pady=(12, 6))

        categories = [
            ("conn", "连接与后台点击"),
            ("perf", "轮询性能与调试截图"),
            ("safety", "安全护栏红线（锁定）"),
            ("about", "关于与反编译核验"),
        ]
        for key, title in categories:
            btn = tk.Button(
                nav,
                text=f"  {title}",
                command=lambda k=key: self.select_category(k),
                bg=BG_PANEL,
                fg=FG_MAIN,
                activebackground=BG_ELEVATED,
                activeforeground=FG_MAIN,
                relief="flat",
                bd=0,
                anchor="w",
                cursor="hand2",
                font=(FONT_FAMILY, 9),
                padx=10,
                pady=8,
            )
            btn.pack(fill="x", padx=6, pady=2)
            self._nav_buttons[key] = btn

        self._content_host = tk.Frame(self, bg=BG_ROOT)
        self._content_host.pack(side="left", fill="both", expand=True)

        self._pages["conn"] = self._build_conn_page(self._content_host)
        self._pages["perf"] = self._build_perf_page(self._content_host)
        self._pages["safety"] = self._build_safety_page(self._content_host)
        self._pages["about"] = self._build_about_page(self._content_host)

    def select_category(self, key: str) -> None:
        for k, btn in self._nav_buttons.items():
            is_sel = k == key
            btn.configure(
                bg=BG_ELEVATED if is_sel else BG_PANEL,
                fg=MAA_BLUE if is_sel else FG_MAIN,
                font=(FONT_FAMILY, 9, "bold" if is_sel else "normal"),
            )
        for k, frame in self._pages.items():
            if k == key:
                frame.pack(fill="both", expand=True)
            else:
                frame.pack_forget()

    def update_window_values(self, labels: list[str]) -> None:
        if self.window_combo is not None:
            self.window_combo["values"] = labels

    def _build_conn_page(self, host: tk.Frame) -> tk.Frame:
        page = tk.Frame(host, bg=BG_ROOT)
        card = make_card_frame(page, "游戏窗口绑定与输入模式")

        make_labeled_combo(
            card,
            "目标客户端优先级：",
            self._var_target_type,
            ["auto", "chrome", "pc_client"],
            on_change=lambda _e: self._on_refresh_windows(),
        )

        row = tk.Frame(card, bg=BG_PANEL)
        row.pack(fill="x", padx=12, pady=4)
        tk.Label(row, text="当前绑定游戏窗口：", bg=BG_PANEL, fg=FG_SUB, font=(FONT_FAMILY, 9)).pack(
            side="left"
        )
        make_flat_button(row, "重新扫描窗口", self._on_refresh_windows, pady=3).pack(side="right")

        self.window_combo = ttk.Combobox(
            card, textvariable=self._var_window_choice, state="readonly", width=56
        )
        self.window_combo.pack(fill="x", padx=12, pady=(2, 8))

        make_labeled_combo(
            card,
            "鼠标点击投递方式：",
            self._var_input_mode,
            ["background", "foreground"],
        )
        make_labeled_entry(card, "点击防检测随机微抖动 (像素)：", self._var_click_jitter)

        tk.Label(
            card,
            text=(
                "提示：推荐使用「游戏专用Chrome」独立窗口（带 --disable-backgrounding-occluded-windows）配合 background 模式。\n"
                "挂机期间请勿最小化游戏窗口，直接用其他软件窗口盖在它上面即可正常后台截图与点击。"
            ),
            bg=BG_PANEL,
            fg=FG_MUTED,
            font=(FONT_FAMILY, 8),
            justify="left",
            wraplength=620,
        ).pack(anchor="w", padx=12, pady=(6, 12))
        return page

    def _build_perf_page(self, host: tk.Frame) -> tk.Frame:
        page = tk.Frame(host, bg=BG_ROOT)
        card = make_card_frame(page, "识别频率与本地调试留存")

        make_labeled_entry(card, "常规画面识别间隔 (秒)：", self._var_poll_interval)
        make_labeled_entry(card, "同一未知界面静止超时停机 (秒)：", self._var_stuck_timeout)

        ttk.Checkbutton(
            card,
            text="保存每帧调试截图到 local_captures/（仅排查识别问题时勾选，日常挂机建议关闭以省空间）",
            variable=self._var_save_debug,
            style="Dark.TCheckbutton",
        ).pack(anchor="w", padx=12, pady=(8, 6))

        tk.Label(
            card,
            text="注：即使关闭每帧保存，遇到安全护栏拦截、体力耗尽或超时停机时，仍会自动保留最后一张现场截图供核查。",
            bg=BG_PANEL,
            fg=FG_MUTED,
            font=(FONT_FAMILY, 8),
            justify="left",
            wraplength=620,
        ).pack(anchor="w", padx=12, pady=(0, 10))

        row = tk.Frame(card, bg=BG_PANEL)
        row.pack(fill="x", padx=12, pady=(0, 12))
        make_flat_button(row, "打开 local_captures 截图目录", self._on_open_captures).pack(
            side="left", padx=(0, 8)
        )
        make_flat_button(row, "打开 logs 运行日志目录", self._on_open_logs).pack(side="left")
        return page

    def _build_safety_page(self, host: tk.Frame) -> tk.Frame:
        page = tk.Frame(host, bg=BG_ROOT)
        card = make_card_frame(page, "🔒 钻石与消费硬护栏（Fail-Closed 永久生效）", border_color=SAFE_GREEN)
        rules = (
            "1. 严禁花钻：任何点击落点附近或确认框出现「钻石 / 召唤石 / 购买 / 储值 / 首充 / 礼包 / VIP」一律拒绝点击并紧急停机。",
            "2. 顶部货币栏禁区：自动封锁游戏画布顶部 y < 8% 右侧金币/钻石/体力「+」购买热区，绝不误触。",
            "3. 体力耗尽与吃药弹窗即停：检测到「体力不足」或 Global_MainUI_UseEnergy（使用道具恢复体力弹窗）立即安全停机——既不买钻，也不擅自消耗体力药。",
            "4. 促销礼包弹窗只关不买：弹出特惠/限时礼包时，仅允许点击远离价格区的明确关闭按钮（✕/关闭）；若找不到安全关闭位则立刻停机保护账号。",
        )
        for line in rules:
            tk.Label(
                card,
                text=line,
                bg=BG_PANEL,
                fg="#A7F3D0",
                font=(FONT_FAMILY, 9),
                anchor="w",
                justify="left",
                wraplength=620,
            ).pack(fill="x", padx=14, pady=4)
        tk.Frame(card, bg=BG_PANEL, height=8).pack()
        return page

    def _build_about_page(self, host: tk.Frame) -> tk.Frame:
        page = tk.Frame(host, bg=BG_ROOT)
        card = make_card_frame(page, f"CherryTale Auto v{__version__} — 架构与反编译交叉核验说明")
        notes = (
            "· 纯本地视觉方案：仅使用 Windows 标准 PrintWindow 后台截屏 + 本地 RapidOCR + 标准鼠标消息，零内存修改、零协议伪造。",
            "· 客户端数据交叉核验：基于 Unity 2020.3.49f1 客户端 resources.assets 与 Prefab 完整核验 90 个讨伐小章节（537 关）及 300 名角色属性。",
            "· 等级锁精准路由：核验确认第二部 1-1「通道」需 Lv.40 解锁；当第一部卡在 Lv.22..40 等级锁时不会盲目切第二部，而是自动回溯第一部旧章节补打未满三星关卡。",
            "· 开源许可：本项目采用 MIT 许可证独立实现（Clean-room），仓库内不含任何游戏美术贴图、剧情文本或第三方 GPL 代码。",
        )
        for line in notes:
            tk.Label(
                card,
                text=line,
                bg=BG_PANEL,
                fg=FG_SUB,
                font=(FONT_FAMILY, 9),
                anchor="w",
                justify="left",
                wraplength=620,
            ).pack(fill="x", padx=14, pady=4)
        tk.Frame(card, bg=BG_PANEL, height=8).pack()
        return page
