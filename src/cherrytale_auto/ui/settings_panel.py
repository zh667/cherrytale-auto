from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from cherrytale_auto import __version__
from cherrytale_auto.ui.theme import DARK_TOKENS, ThemeTokens
from cherrytale_auto.ui.widgets import CodexSwitch, ScrollContentWidget, SettingsGroupCard


class SettingsPanel(QWidget):
    """BAAS settings-general.png centered grouped settings panel (routed by left sidebar)."""

    def __init__(
        self,
        app_state: Any,
        *,
        on_refresh_windows: Callable[[], None],
        on_open_captures: Callable[[], None],
        on_open_logs: Callable[[], None],
        on_test_toast: Callable[[], None],
        on_show_report: Callable[[], None],
        on_theme_changed: Callable[[str], None],
        tokens: ThemeTokens = DARK_TOKENS,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._app = app_state
        self._tokens = tokens
        self._on_refresh_windows = on_refresh_windows
        self._on_open_captures = on_open_captures
        self._on_open_logs = on_open_logs
        self._on_test_toast = on_test_toast
        self._on_show_report = on_show_report
        self._on_theme_changed = on_theme_changed
        self.window_combo: QComboBox | None = None
        self._category = "conn"

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll, 1)

        center_wrap = ScrollContentWidget(scroll)
        cw_lay = QHBoxLayout(center_wrap)
        cw_lay.setContentsMargins(36, 28, 36, 28)

        self.container = QWidget(center_wrap)
        self.container.setMaximumWidth(760)
        c_lay = QVBoxLayout(self.container)
        c_lay.setContentsMargins(0, 0, 0, 0)
        c_lay.setSpacing(18)

        self.stack = QStackedWidget(self.container)
        self._page_keys = ["conn", "appearance", "perf", "safety", "about"]
        self.stack.addWidget(self._build_conn_page())
        self.stack.addWidget(self._build_appearance_page())
        self.stack.addWidget(self._build_perf_page())
        self.stack.addWidget(self._build_safety_page())
        self.stack.addWidget(self._build_about_page())
        c_lay.addWidget(self.stack)
        c_lay.addStretch(1)

        cw_lay.addStretch(1)
        cw_lay.addWidget(self.container, 10)
        cw_lay.addStretch(1)
        scroll.setWidget(center_wrap)

        self.set_tokens(tokens)

    def select_category(self, key: str) -> None:
        if key in self._page_keys:
            self._category = key
            self.stack.setCurrentIndex(self._page_keys.index(key))

    def update_window_values(self, labels: list[str], current: str = "") -> None:
        if self.window_combo is None:
            return
        self.window_combo.blockSignals(True)
        self.window_combo.clear()
        self.window_combo.addItems(labels)
        if current and current in labels:
            self.window_combo.setCurrentText(current)
        self.window_combo.blockSignals(False)

    def _make_section_header(self, page_title: str, group_caption: str, parent: QWidget) -> QVBoxLayout:
        lay = QVBoxLayout(parent)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)
        t_lbl = QLabel(page_title, parent)
        t_lbl.setProperty("role", "page_title")
        lay.addWidget(t_lbl)
        g_lbl = QLabel(group_caption, parent)
        g_lbl.setProperty("role", "group_caption")
        lay.addWidget(g_lbl)
        return lay

    def _build_conn_page(self) -> QWidget:
        page = QWidget(self)
        lay = self._make_section_header("连接与输入", "游戏窗口绑定与后台投递", page)

        card = SettingsGroupCard(page)
        target_map = [
            ("自动识别（优先网页端）", "auto"),
            ("仅网页端 Chrome", "chrome"),
            ("仅本地 PC 客户端", "pc_client"),
        ]
        cb_target = QComboBox(card)
        cb_target.setFixedWidth(210)
        cb_target.addItems([lbl for lbl, _ in target_map])
        cur_t = str(self._app.var_target_type.get())
        for idx_t, (_, code_t) in enumerate(target_map):
            if code_t == cur_t:
                cb_target.setCurrentIndex(idx_t)
                break
        cb_target.currentIndexChanged.connect(
            lambda i: self._on_target_type_changed(target_map[i][1])
        )
        card.add_row(
            "目标客户端优先级",
            "默认自动匹配独立游戏专用 Chrome（1136×640 WebGL）及本地 PC 客户端。",
            cb_target,
            tokens=self._tokens,
        )

        win_wrap = QWidget(card)
        wl = QHBoxLayout(win_wrap)
        wl.setContentsMargins(0, 0, 0, 0)
        wl.setSpacing(8)
        self.window_combo = QComboBox(win_wrap)
        self.window_combo.setFixedWidth(290)
        self.window_combo.currentTextChanged.connect(self._app.var_window_choice.set)
        btn_scan = QPushButton("刷新", win_wrap)
        btn_scan.setObjectName("GhostBtn")
        btn_scan.clicked.connect(self._on_refresh_windows)
        wl.addWidget(self.window_combo)
        wl.addWidget(btn_scan)
        card.add_row(
            "当前绑定游戏窗口",
            "挂机期间请勿最小化游戏窗口；可直接用其他软件窗口盖在它上面后台运行。",
            win_wrap,
            tokens=self._tokens,
        )

        input_map = [
            ("后台静默点击（不抢鼠标）", "background"),
            ("前台焦点模拟点击", "foreground"),
        ]
        cb_input = QComboBox(card)
        cb_input.setFixedWidth(210)
        cb_input.addItems([lbl for lbl, _ in input_map])
        cur_in = str(self._app.var_input_mode.get())
        cb_input.setCurrentIndex(1 if cur_in == "foreground" else 0)
        cb_input.currentIndexChanged.connect(
            lambda i: self._app.var_input_mode.set(input_map[i][1])
        )
        card.add_row(
            "鼠标点击投递方式",
            "后台静默点击通过窗口消息直接投递，挂机时不抢占你正在使用的鼠标焦点。",
            cb_input,
            tokens=self._tokens,
        )

        sp_jitter = QSpinBox(card)
        sp_jitter.setRange(0, 15)
        sp_jitter.setSuffix(" px")
        sp_jitter.setFixedWidth(110)
        sp_jitter.setValue(int(str(self._app.var_click_jitter.get() or "4")))
        sp_jitter.valueChanged.connect(lambda v: self._app.var_click_jitter.set(str(v)))
        card.add_row(
            "点击坐标随机微抖动",
            "每次点击在按钮中心附近施加随机像素偏移，避免固定单点机械点击。",
            sp_jitter,
            tokens=self._tokens,
        )
        lay.addWidget(card)
        lay.addStretch(1)
        return page

    def _on_target_type_changed(self, val: str) -> None:
        self._app.var_target_type.set(val)
        self._on_refresh_windows()

    def _build_appearance_page(self) -> QWidget:
        page = QWidget(self)
        lay = self._make_section_header("外观与通知", "界面主题", page)

        theme_card = SettingsGroupCard(page)
        self.cb_theme = QComboBox(theme_card)
        self.cb_theme.setFixedWidth(205)
        self.cb_theme.addItems(["深色模式 (Codex Dark)", "浅色模式 (Codex Light)"])
        self.cb_theme.currentIndexChanged.connect(
            lambda idx: self._on_theme_changed("light" if idx == 1 else "dark")
        )
        theme_card.add_row(
            "应用主题",
            "切换中性碳黑深色工作台或清爽浅色外观。",
            self.cb_theme,
            tokens=self._tokens,
        )
        lay.addWidget(theme_card)

        lbl_notif = QLabel("桌面系统通知与执行战报", page)
        lbl_notif.setProperty("role", "group_caption")
        lay.addWidget(lbl_notif)

        n_card = SettingsGroupCard(page)
        du = self._app.daily_ui
        sw_toast = CodexSwitch(bool(du.var_win_toast.get()), tokens=self._tokens, parent=n_card)
        sw_toast.toggled.connect(du.var_win_toast.set)
        n_card.add_row(
            "启用 Windows 原生系统通知",
            "任务队列完成或触发安全停机时，在桌面右下角推送详细完成汇总与未做原因。",
            sw_toast,
            tokens=self._tokens,
        )

        sw_snd = CodexSwitch(bool(du.var_toast_sound.get()), tokens=self._tokens, parent=n_card)
        sw_snd.toggled.connect(du.var_toast_sound.set)
        row_snd = n_card.add_row(
            "通知伴随系统提示音",
            "推送桌面通知时同步播放轻提示音。",
            sw_snd,
            tokens=self._tokens,
        )
        sw_toast.toggled.connect(lambda on: n_card.set_row_visible(row_snd, on))
        n_card.set_row_visible(row_snd, sw_toast.isChecked())

        sw_dlg = CodexSwitch(bool(du.var_show_report_dlg.get()), tokens=self._tokens, parent=n_card)
        sw_dlg.toggled.connect(du.var_show_report_dlg.set)
        n_card.add_row(
            "任务结束自动弹出详细战报",
            "分栏展示已完成事项、获取奖励明细以及跳过或失败的具体原因。",
            sw_dlg,
            tokens=self._tokens,
        )

        act_wrap = QWidget(n_card)
        al = QHBoxLayout(act_wrap)
        al.setContentsMargins(0, 0, 0, 0)
        al.setSpacing(8)
        btn_test = QPushButton("测试系统通知", act_wrap)
        btn_test.setObjectName("GhostBtn")
        btn_test.clicked.connect(self._on_test_toast)
        btn_rep = QPushButton("查看上次战报", act_wrap)
        btn_rep.setObjectName("GhostBtn")
        btn_rep.clicked.connect(self._on_show_report)
        al.addWidget(btn_test)
        al.addWidget(btn_rep)
        n_card.add_row(
            "通知与战报即时预览",
            "立即发送一条示例 Windows 通知或打开最近一次任务战报窗口。",
            act_wrap,
            tokens=self._tokens,
        )
        lay.addWidget(n_card)
        lay.addStretch(1)
        return page

    def _build_perf_page(self) -> QWidget:
        page = QWidget(self)
        lay = self._make_section_header("识别与调试", "轮询周期与截图归档", page)

        card = SettingsGroupCard(page)
        sp_poll = QDoubleSpinBox(card)
        sp_poll.setRange(0.4, 10.0)
        sp_poll.setSingleStep(0.2)
        sp_poll.setDecimals(1)
        sp_poll.setSuffix(" 秒")
        sp_poll.setFixedWidth(115)
        sp_poll.setValue(float(str(self._app.var_poll_interval.get() or "1.2")))
        sp_poll.valueChanged.connect(lambda v: self._app.var_poll_interval.set(f"{v:.1f}"))
        card.add_row(
            "常规画面识别间隔",
            "每轮后台截图与本地 RapidOCR 文字识别之间的等待时长。",
            sp_poll,
            tokens=self._tokens,
        )

        sp_timeout = QSpinBox(card)
        sp_timeout.setRange(15, 300)
        sp_timeout.setSuffix(" 秒")
        sp_timeout.setFixedWidth(115)
        sp_timeout.setValue(int(float(str(self._app.var_stuck_timeout.get() or "45"))))
        sp_timeout.valueChanged.connect(lambda v: self._app.var_stuck_timeout.set(str(v)))
        card.add_row(
            "未知界面静止超时停机",
            "停留在无法匹配动作的未知画面超过该秒数时自动安全停机并保存现场截图。",
            sp_timeout,
            tokens=self._tokens,
        )

        sw_dbg = CodexSwitch(bool(self._app.var_save_debug.get()), tokens=self._tokens, parent=card)
        sw_dbg.toggled.connect(self._app.var_save_debug.set)
        card.add_row(
            "保存每帧调试截图到 local_captures/",
            "仅排查识别问题时开启；日常运行建议关闭以节省磁盘空间。",
            sw_dbg,
            tokens=self._tokens,
        )

        dir_wrap = QWidget(card)
        dl = QHBoxLayout(dir_wrap)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.setSpacing(8)
        b1 = QPushButton("截图目录", dir_wrap)
        b1.setObjectName("GhostBtn")
        b1.clicked.connect(self._on_open_captures)
        b2 = QPushButton("日志目录", dir_wrap)
        b2.setObjectName("GhostBtn")
        b2.clicked.connect(self._on_open_logs)
        dl.addWidget(b1)
        dl.addWidget(b2)
        card.add_row("本地归档目录", "快速查看历史运行文本日志、Markdown 战报与停机现场截图。", dir_wrap, tokens=self._tokens)

        lay.addWidget(card)
        lay.addStretch(1)
        return page

    def _build_safety_page(self) -> QWidget:
        page = QWidget(self)
        lay = self._make_section_header("安全护栏规范", "Fail-Closed 消费与钻石防误触机制", page)

        card = SettingsGroupCard(page)
        for title, desc in (
            (
                "钻石与付费禁词复核",
                "任何点击前复核整屏与落点半径：出现钻石、召唤石、购买、储值、礼包、VIP 或 50/200 钻公会捐献一律拦截。",
            ),
            (
                "顶部货币购买热区封锁",
                "永久屏蔽 1136×640 画布顶部 y < 8% 的体力 / 金币 / 钻石「+」快捷充值区域。",
            ),
            (
                "体力耗尽与吃药弹窗即停",
                "检测到「体力不足」或恢复体力弹窗立即安全停机，不买钻也不擅自消耗体力药（宴席好友邀请仅在显式开启时放行）。",
            ),
            (
                "促销礼包弹窗只关不买",
                "弹出限时特惠礼包时仅允许点击远离价格区的安全关闭按钮；若无法确认关闭位则立即停机。",
            ),
        ):
            card.add_row(title, desc, CodexSwitch(True, locked=True, tokens=self._tokens, parent=card), tokens=self._tokens)
        lay.addWidget(card)
        lay.addStretch(1)
        return page

    def _build_about_page(self) -> QWidget:
        page = QWidget(self)
        lay = self._make_section_header("关于项目", f"CherryTale Auto v{__version__}", page)

        card = SettingsGroupCard(page)
        for title, desc in (
            ("纯本地视觉自动化", "基于 Windows PrintWindow 后台截屏 + 本地 RapidOCR + 状态机，零内存注入、零协议改包。"),
            ("客户端全表交叉核验", "完整核验 7 大关卡系统（299 个副本区域 / 1,569 小关）与 300 名角色元素属性表。"),
            ("Clean-room MIT 开源架构", "严格分层架构（domain / vision / adapters / application / ui），不含任何第三方受版权保护资源。"),
        ):
            card.add_row(title, desc, None, tokens=self._tokens)
        lay.addWidget(card)
        lay.addStretch(1)
        return page

    def set_tokens(self, tokens: ThemeTokens) -> None:
        self._tokens = tokens
        self.cb_theme.blockSignals(True)
        self.cb_theme.setCurrentIndex(0 if tokens.is_dark else 1)
        self.cb_theme.blockSignals(False)
        for lbl in self.findChildren(QLabel):
            role = lbl.property("role")
            if role == "page_title":
                lbl.setStyleSheet(f"font-size: 22px; font-weight: 700; color: {tokens.text_primary};")
            elif role == "group_caption":
                lbl.setStyleSheet(f"font-size: 12.5px; font-weight: 600; color: {tokens.text_secondary};")
        for sw in self.findChildren(CodexSwitch):
            sw.set_tokens(tokens)
