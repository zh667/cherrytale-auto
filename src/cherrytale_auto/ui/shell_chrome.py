from __future__ import annotations

from typing import Any

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from cherrytale_auto import __version__
from cherrytale_auto.ui.theme import (
    DARK_TOKENS,
    LIGHT_TOKENS,
    ThemeTokens,
    apply_window_chrome_theme,
    build_app_stylesheet,
    codex_icon,
    codex_pixmap,
)
from cherrytale_auto.ui.widgets import ActivityRailButton, SearchPillInput, SidebarNavButton


class ShellChromeMixin:
    """3-Layer Codex / BAAS-Tauri desktop shell chrome, contextual sidebars, and theme routing."""

    _ROUTE_TITLES = {
        "home": "主页",
        "scheduler": "日常调度",
        "selector": "总关卡选择",
        "inspector": "图鉴与诊断",
        "settings": "设置",
    }

    _tokens: ThemeTokens
    _is_topmost: bool
    _sidebar_open: bool
    _active_route: str
    _nav_history: list[str]
    _nav_cursor: int
    home_page: Any
    scheduler_page: Any
    selector_panel: Any
    inspector_page: Any
    settings_panel: Any
    var_window_choice: Any

    def setCentralWidget(self, widget: QWidget) -> None: ...  # noqa: N802
    def setStyleSheet(self, styleSheet: str) -> None: ...  # noqa: N802
    def setWindowFlag(self, flag: Qt.WindowType, on: bool = True) -> None: ...  # noqa: N802
    def show(self) -> None: ...
    def winId(self) -> int: ...  # noqa: N802
    def apply_preset(self, preset_key: str) -> None: ...
    def _refresh_windows(self) -> None: ...
    def _sync_window_badge(self) -> None: ...
    def _schedule_save_preferences(self) -> None: ...
    def _build_main_pages(self, stack: QStackedWidget) -> None: ...

    def _build_shell(self) -> None:
        shell = QFrame()
        shell.setObjectName("ShellRoot")
        self.setCentralWidget(shell)

        outer = QVBoxLayout(shell)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Top Codex Chrome Navigation Bar
        top_bar = QWidget(shell)
        top_bar.setFixedHeight(38)
        tb = QHBoxLayout(top_bar)
        tb.setContentsMargins(10, 2, 12, 2)
        tb.setSpacing(4)

        self.btn_back = QPushButton(top_bar)
        self.btn_back.setObjectName("IconToolBtn")
        self.btn_back.setFixedSize(28, 28)
        self.btn_back.setIconSize(QSize(15, 15))
        self.btn_back.setToolTip("后退")
        self.btn_back.clicked.connect(self._go_back)
        tb.addWidget(self.btn_back)

        self.btn_fwd = QPushButton(top_bar)
        self.btn_fwd.setObjectName("IconToolBtn")
        self.btn_fwd.setFixedSize(28, 28)
        self.btn_fwd.setIconSize(QSize(15, 15))
        self.btn_fwd.setToolTip("前进")
        self.btn_fwd.clicked.connect(self._go_forward)
        tb.addWidget(self.btn_fwd)

        self.btn_sidebar = QPushButton(top_bar)
        self.btn_sidebar.setObjectName("IconToolBtn")
        self.btn_sidebar.setFixedSize(28, 28)
        self.btn_sidebar.setIconSize(QSize(15, 15))
        self.btn_sidebar.setToolTip("展开或收起侧边导航栏")
        self.btn_sidebar.clicked.connect(self.toggle_sidebar)
        tb.addWidget(self.btn_sidebar)

        tb.addSpacing(8)
        self.lbl_breadcrumb = QLabel("CherryTale Auto  /  主页", top_bar)
        tb.addWidget(self.lbl_breadcrumb)
        tb.addStretch(1)

        self.btn_theme = QPushButton(top_bar)
        self.btn_theme.setObjectName("IconToolBtn")
        self.btn_theme.setFixedSize(28, 28)
        self.btn_theme.setIconSize(QSize(15, 15))
        self.btn_theme.setToolTip("切换深色 / 浅色外观")
        self.btn_theme.clicked.connect(self._toggle_theme_quick)
        tb.addWidget(self.btn_theme)

        self.btn_pin = QPushButton(top_bar)
        self.btn_pin.setObjectName("IconToolBtn")
        self.btn_pin.setFixedSize(28, 28)
        self.btn_pin.setIconSize(QSize(15, 15))
        self.btn_pin.setToolTip("窗口置顶")
        self.btn_pin.clicked.connect(self._toggle_topmost)
        tb.addWidget(self.btn_pin)
        outer.addWidget(top_bar)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 8, 8)
        body.setSpacing(0)

        # Layer 1: 48px Activity Icon Rail
        self.rail = QFrame(shell)
        self.rail.setObjectName("ActivityRail")
        self.rail.setFixedWidth(48)
        rl = QVBoxLayout(self.rail)
        rl.setContentsMargins(6, 4, 6, 10)
        rl.setSpacing(6)

        self._rail_btns: dict[str, ActivityRailButton] = {}
        for key, icon_name, tip in (
            ("home", "home", "主页与实时日志"),
            ("scheduler", "calendar", "日常与推图任务调度"),
            ("selector", "layers", "渐进式总关卡选择"),
            ("inspector", "compass", "窗口诊断与反编译图鉴"),
        ):
            btn = ActivityRailButton(icon_name, tip, tokens=self._tokens, parent=self.rail)
            btn.clicked.connect(lambda _=False, k=key: self.switch_tab(k))
            rl.addWidget(btn, 0, Qt.AlignmentFlag.AlignHCenter)
            self._rail_btns[key] = btn

        rl.addStretch(1)
        btn_set = ActivityRailButton("settings", "设置", tokens=self._tokens, parent=self.rail)
        btn_set.clicked.connect(lambda: self.switch_tab("settings"))
        rl.addWidget(btn_set, 0, Qt.AlignmentFlag.AlignHCenter)
        self._rail_btns["settings"] = btn_set

        self._conn_dot = QLabel(self.rail)
        self._conn_dot.setFixedSize(8, 8)
        rl.addSpacing(4)
        rl.addWidget(self._conn_dot, 0, Qt.AlignmentFlag.AlignHCenter)
        body.addWidget(self.rail)

        # Layer 2: 216px Secondary Contextual Sidebar
        self.sidebar = QFrame(shell)
        self.sidebar.setObjectName("SecondarySidebar")
        self.sidebar.setFixedWidth(216)
        sb_lay = QVBoxLayout(self.sidebar)
        sb_lay.setContentsMargins(12, 14, 12, 14)
        sb_lay.setSpacing(10)

        self.sidebar_stack = QStackedWidget(self.sidebar)
        self.sidebar_stack.addWidget(self._build_sidebar_profiles())
        self.sidebar_stack.addWidget(self._build_sidebar_inspector())
        self.sidebar_stack.addWidget(self._build_sidebar_settings())
        sb_lay.addWidget(self.sidebar_stack, 1)
        body.addWidget(self.sidebar)

        # Layer 3: Inset Main Workspace Canvas
        self.canvas = QFrame(shell)
        self.canvas.setObjectName("WorkspaceCanvas")
        cv_lay = QVBoxLayout(self.canvas)
        cv_lay.setContentsMargins(0, 0, 0, 0)
        cv_lay.setSpacing(0)

        self.main_stack = QStackedWidget(self.canvas)
        self._build_main_pages(self.main_stack)
        cv_lay.addWidget(self.main_stack, 1)
        body.addWidget(self.canvas, 1)
        outer.addLayout(body, 1)

    def _build_sidebar_profiles(self) -> QWidget:
        page = QWidget(self.sidebar)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        brand = QHBoxLayout()
        self.lbl_brand = QLabel("CherryTale", page)
        brand.addWidget(self.lbl_brand)
        self.lbl_ver = QLabel(f"v{__version__}", page)
        brand.addWidget(self.lbl_ver)
        brand.addStretch(1)
        lay.addLayout(brand)
        lay.addSpacing(8)

        self.lbl_preset_cap = QLabel("工作预设", page)
        lay.addWidget(self.lbl_preset_cap)

        self._preset_btns: dict[str, SidebarNavButton] = {}
        for key, label in (
            ("daily_all", "日常一条龙"),
            ("crusade_only", "仅推主线讨伐"),
            ("custom_queue", "自定义关卡刷取"),
        ):
            btn = SidebarNavButton(label, tokens=self._tokens, parent=page)
            btn.clicked.connect(lambda _=False, k=key: self.apply_preset(k))
            lay.addWidget(btn)
            self._preset_btns[key] = btn
        self._preset_btns["daily_all"].set_selected(True)

        lay.addSpacing(12)
        win_hdr = QHBoxLayout()
        self.lbl_win_cap = QLabel("目标窗口", page)
        win_hdr.addWidget(self.lbl_win_cap)
        win_hdr.addStretch(1)
        btn_ref = QPushButton("刷新", page)
        btn_ref.setObjectName("SubtleTextBtn")
        btn_ref.clicked.connect(self._refresh_windows)
        win_hdr.addWidget(btn_ref)
        lay.addLayout(win_hdr)

        self.quick_win_combo = QComboBox(page)
        self.quick_win_combo.currentTextChanged.connect(self.var_window_choice.set)
        lay.addWidget(self.quick_win_combo)
        lay.addStretch(1)

        guard_row = QHBoxLayout()
        guard_row.setSpacing(6)
        self._guard_icon = QLabel(page)
        self._guard_icon.setFixedSize(14, 14)
        guard_row.addWidget(self._guard_icon)
        self.lbl_guard_note = QLabel("消费硬护栏已锁定", page)
        guard_row.addWidget(self.lbl_guard_note)
        guard_row.addStretch(1)
        lay.addLayout(guard_row)
        return page

    def _build_sidebar_inspector(self) -> QWidget:
        page = QWidget(self.sidebar)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(5)

        self.lbl_insp_hdr = QLabel("图鉴与诊断", page)
        lay.addWidget(self.lbl_insp_hdr)
        lay.addSpacing(6)

        self._insp_btns: dict[str, SidebarNavButton] = {}
        for key, label, icon_name in (
            ("probe", "诊断与离线回放", "terminal"),
            ("areas", "讨伐章节索引", "book"),
            ("heroes", "全角色属性表", "users"),
        ):
            btn = SidebarNavButton(label, icon_name, tokens=self._tokens, parent=page)
            btn.clicked.connect(lambda _=False, k=key: self._select_inspector_sub(k))
            lay.addWidget(btn)
            self._insp_btns[key] = btn
        self._insp_btns["probe"].set_selected(True)
        lay.addStretch(1)
        return page

    def _build_sidebar_settings(self) -> QWidget:
        page = QWidget(self.sidebar)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(5)

        self.lbl_set_hdr = QLabel("设置", page)
        lay.addWidget(self.lbl_set_hdr)
        lay.addSpacing(4)

        self.settings_search = SearchPillInput("搜索设置...", tokens=self._tokens, parent=page)
        self.settings_search.textChanged.connect(self._on_settings_search)
        lay.addWidget(self.settings_search)
        lay.addSpacing(4)

        self._set_btns: dict[str, SidebarNavButton] = {}
        for key, label, icon_name in (
            ("conn", "连接与输入", "sliders"),
            ("appearance", "外观与通知", "bell"),
            ("perf", "识别与调试", "terminal"),
            ("safety", "安全护栏规范", "shield"),
            ("about", "关于项目", "book"),
        ):
            btn = SidebarNavButton(label, icon_name, tokens=self._tokens, parent=page)
            btn.clicked.connect(lambda _=False, k=key: self._select_settings_sub(k))
            lay.addWidget(btn)
            self._set_btns[key] = btn
        self._set_btns["conn"].set_selected(True)
        lay.addStretch(1)
        return page

    def toggle_sidebar(self) -> None:
        self._sidebar_open = not self._sidebar_open
        self.sidebar.setVisible(self._sidebar_open)
        self.canvas.setObjectName("WorkspaceCanvas" if self._sidebar_open else "WorkspaceCanvasFull")
        self.canvas.style().unpolish(self.canvas)
        self.canvas.style().polish(self.canvas)
        self._schedule_save_preferences()

    def switch_tab(self, key: str, *, record_history: bool = True) -> None:
        sub_target: str | None = None
        if key == "queue":
            route = "scheduler"
        elif key == "catalog":
            route, sub_target = "inspector", "areas"
        elif key == "toolbox":
            route, sub_target = "inspector", "probe"
        elif key in self._ROUTE_TITLES:
            route = key
        else:
            route = "home"

        self._active_route = route
        for rk, btn in self._rail_btns.items():
            btn.set_selected(rk == route)

        route_idx = {"home": 0, "scheduler": 1, "selector": 2, "inspector": 3, "settings": 4}[route]
        self.main_stack.setCurrentIndex(route_idx)
        self.lbl_breadcrumb.setText(f"CherryTale Auto  /  {self._ROUTE_TITLES[route]}")

        if route in ("home", "scheduler", "selector"):
            self.sidebar_stack.setCurrentIndex(0)
        elif route == "inspector":
            self.sidebar_stack.setCurrentIndex(1)
            if sub_target:
                self._select_inspector_sub(sub_target)
        elif route == "settings":
            self.sidebar_stack.setCurrentIndex(2)

        if route == "scheduler":
            self.scheduler_page.rebuild_rows()

        if record_history and (not self._nav_history or self._nav_history[self._nav_cursor] != route):
            self._nav_history = self._nav_history[: self._nav_cursor + 1] + [route]
            self._nav_cursor = len(self._nav_history) - 1

    def _go_back(self) -> None:
        if self._nav_cursor > 0:
            self._nav_cursor -= 1
            self.switch_tab(self._nav_history[self._nav_cursor], record_history=False)

    def _go_forward(self) -> None:
        if self._nav_cursor < len(self._nav_history) - 1:
            self._nav_cursor += 1
            self.switch_tab(self._nav_history[self._nav_cursor], record_history=False)

    def _select_inspector_sub(self, sub_key: str) -> None:
        for k, b in self._insp_btns.items():
            b.set_selected(k == sub_key)
        self.inspector_page.set_section(sub_key)

    def _select_settings_sub(self, cat_key: str) -> None:
        for k, b in self._set_btns.items():
            b.set_selected(k == cat_key)
        self.settings_panel.select_category(cat_key)

    def _on_settings_search(self, query: str) -> None:
        q = query.strip().lower()
        if not q:
            return
        keywords = {
            "conn": "窗口 绑定 chrome 点击 后台 抖动 客户端",
            "appearance": "主题 深色 浅色 外观 通知 toast 提示音 战报",
            "perf": "轮询 间隔 超时 截图 目录 日志 调试",
            "safety": "钻石 护栏 体力 礼包 消费 安全",
            "about": "关于 版本 反编译 许可 mit",
        }
        for cat, hay in keywords.items():
            if any(tok in hay for tok in q.split()) or q in hay:
                self._select_settings_sub(cat)
                break

    def _toggle_topmost(self) -> None:
        self._is_topmost = not self._is_topmost
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, self._is_topmost)
        self.show()
        self.btn_pin.setProperty("active", "true" if self._is_topmost else "false")
        self.btn_pin.style().unpolish(self.btn_pin)
        self.btn_pin.style().polish(self.btn_pin)

    def _toggle_theme_quick(self) -> None:
        self.apply_theme("light" if self._tokens.is_dark else "dark")

    def apply_theme(self, mode: str) -> None:
        self._tokens = LIGHT_TOKENS if mode == "light" else DARK_TOKENS
        t = self._tokens
        self.setStyleSheet(build_app_stylesheet(t))
        apply_window_chrome_theme(int(self.winId()), t)

        self.btn_back.setIcon(codex_icon("arrow_left", t.text_muted, 15))
        self.btn_fwd.setIcon(codex_icon("arrow_right", t.text_muted, 15))
        self.btn_sidebar.setIcon(codex_icon("panel_left", t.text_muted, 15))
        self.btn_theme.setIcon(codex_icon("sun" if t.is_dark else "moon", t.text_muted, 15))
        self.btn_pin.setIcon(codex_icon("pin", t.text_primary if self._is_topmost else t.text_muted, 15))
        self.lbl_breadcrumb.setStyleSheet(f"font-size: 12.5px; color: {t.text_muted}; font-weight: 500;")
        self.lbl_brand.setStyleSheet(f"font-size: 15px; font-weight: 700; color: {t.text_primary};")
        self.lbl_ver.setStyleSheet(
            f"background-color: {t.surface_raised}; color: {t.text_muted}; "
            "border-radius: 7px; padding: 1px 7px; font-size: 11px;"
        )
        cap_css = f"font-size: 11.5px; font-weight: 600; color: {t.text_muted}; padding-left: 4px;"
        self.lbl_preset_cap.setStyleSheet(cap_css)
        self.lbl_win_cap.setStyleSheet(cap_css)
        self.lbl_insp_hdr.setStyleSheet(f"font-size: 15px; font-weight: 700; color: {t.text_primary};")
        self.lbl_set_hdr.setStyleSheet(f"font-size: 15px; font-weight: 700; color: {t.text_primary};")
        self._guard_icon.setPixmap(codex_pixmap("shield", t.success, 14))
        self.lbl_guard_note.setStyleSheet(f"font-size: 11.5px; color: {t.text_muted};")
        self.settings_search.set_tokens(t)

        for rb in self._rail_btns.values():
            rb.set_tokens(t)
        for grp in (self._preset_btns, self._insp_btns, self._set_btns):
            for nb in grp.values():
                nb.set_tokens(t)

        self.home_page.set_tokens(t)
        self.scheduler_page.set_tokens(t)
        self.selector_panel.set_tokens(t)
        self.inspector_page.set_tokens(t)
        self.settings_panel.set_tokens(t)
        self._sync_window_badge()
        self._schedule_save_preferences()
