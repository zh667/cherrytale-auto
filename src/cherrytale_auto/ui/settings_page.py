"""Settings page: the five old setting groups as expandable cards."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget
from qfluentwidgets import (
    CaptionLabel,
    ComboBox,
    FluentIcon,
    LargeTitleLabel,
    PrimaryPushButton,
    PushButton,
    SingleDirectionScrollArea,
    SubtitleLabel,
)

from cherrytale_auto import __version__, app_paths
from cherrytale_auto.ui.daily_task_panels import ValueBox
from cherrytale_auto.ui.fluent_theme import THEME_MODES, normalize_mode
from cherrytale_auto.application import DEFAULT_GAME_URL, default_profile_dir
from cherrytale_auto.ui.task_settings import RowCard, _expanded, dspin, spin, switch, text

TARGET_TYPES = {"auto": "自动识别（优先网页端）", "chrome": "仅网页端 Chrome", "pc_client": "仅本地 PC 客户端"}
INPUT_MODES = {"background": "后台静默点击（不抢鼠标）", "foreground": "前台焦点模拟点击"}


class SettingsPage(QWidget):
    def __init__(
        self,
        app: Any,
        *,
        on_refresh_windows: Callable[[], None],
        on_theme_mode: Callable[[str], None],
        on_test_toast: Callable[[], None],
        on_show_report: Callable[[], None],
        on_open_captures: Callable[[], None],
        on_open_logs: Callable[[], None],
        on_open_game_window: Callable[[], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("settings")
        self._app = app
        self._on_refresh = on_refresh_windows
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = SingleDirectionScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea{background:transparent;border:none;}")
        body = QWidget()
        body.setStyleSheet("background:transparent;")
        lay = QVBoxLayout(body)
        lay.setContentsMargins(28, 20, 28, 28)
        lay.setSpacing(8)
        lay.addWidget(LargeTitleLabel("设置", body))
        lay.addSpacing(6)

        # 连接与输入 ---------------------------------------------------------------------
        lay.addWidget(SubtitleLabel("连接与输入", body))
        c_conn = RowCard(FluentIcon.LINK, "游戏窗口与点击方式", "绑定哪个游戏窗口、怎么把点击送进去", body)
        self.cb_target = ComboBox()
        self.cb_target.addItems(list(TARGET_TYPES.values()))
        self.cb_target.setFixedWidth(240)
        self.cb_target.setCurrentText(TARGET_TYPES.get(str(app.var_target_type.get()), TARGET_TYPES["auto"]))
        self.cb_target.currentTextChanged.connect(self._on_target_changed)
        self.btn_open_game = PrimaryPushButton(FluentIcon.GLOBE, "打开专用游戏窗口")
        self.btn_open_game.clicked.connect(on_open_game_window)
        c_conn.add_row(
            "专用游戏窗口",
            "用单独的 Chrome 资料打开游戏页：和你平时的浏览器分开，被别的窗口盖住时游戏也照常运行。第一次打开要在里面登录。",
            self.btn_open_game,
        )
        c_conn.add_row("Chrome 程序", "留空就自动查找。装在别处时填 chrome.exe 的完整路径。", text(app.var_chrome_path, "自动查找"))
        c_conn.add_row(
            "Chrome 资料文件夹",
            "游戏登录信息存在这里。已经有专用资料文件夹的话填它的位置。",
            text(app.var_chrome_profile, str(default_profile_dir())),
        )
        c_conn.add_row("游戏网页", "留空就打开樱境物语的游戏页。", text(app.var_game_url, DEFAULT_GAME_URL))
        c_conn.add_row("目标客户端优先级", "默认自动匹配独立游戏专用 Chrome（1136×640 WebGL）及本地 PC 客户端。", self.cb_target)
        win_box = QWidget()
        wl = QHBoxLayout(win_box)
        wl.setContentsMargins(0, 0, 0, 0)
        wl.setSpacing(6)
        self.cb_window = ComboBox(win_box)
        self.cb_window.setFixedWidth(280)
        self.cb_window.currentTextChanged.connect(lambda t: t and app.var_window_choice.set(t))
        btn_ref = PushButton(FluentIcon.SYNC, "刷新", win_box)
        btn_ref.clicked.connect(on_refresh_windows)
        wl.addWidget(self.cb_window)
        wl.addWidget(btn_ref)
        c_conn.add_row("当前绑定游戏窗口", "挂机期间请勿最小化游戏窗口；可以用别的窗口盖住它。", win_box)
        self.cb_input = ComboBox()
        self.cb_input.addItems(list(INPUT_MODES.values()))
        self.cb_input.setFixedWidth(240)
        self.cb_input.setCurrentText(INPUT_MODES.get(str(app.var_input_mode.get()), INPUT_MODES["background"]))
        self.cb_input.currentTextChanged.connect(
            lambda t: app.var_input_mode.set(next(k for k, v in INPUT_MODES.items() if v == t))
        )
        c_conn.add_row("鼠标点击投递方式", "后台静默点击通过窗口消息直接投递，挂机时不抢你正在用的鼠标。", self.cb_input)
        c_conn.add_row("点击坐标随机微抖动", "每次点击在按钮中心附近随机偏移几个像素。", spin(app.var_click_jitter, 0, 20, " px", as_str=True))
        lay.addWidget(_expanded(c_conn, True))

        # 外观与通知 ---------------------------------------------------------------------
        lay.addSpacing(10)
        lay.addWidget(SubtitleLabel("外观与通知", body))
        c_look = RowCard(FluentIcon.PALETTE, "界面颜色", "只用黑白", body)
        self.cb_theme = ComboBox()
        self.cb_theme.addItems(list(THEME_MODES.values()))
        self.cb_theme.setFixedWidth(160)
        self.cb_theme.currentTextChanged.connect(
            lambda t: on_theme_mode(next(k for k, v in THEME_MODES.items() if v == t))
        )
        c_look.add_row("界面颜色", "跟随 Windows 的深浅色，或固定白色 / 黑色。", self.cb_theme)
        lay.addWidget(_expanded(c_look, True))
        du = app.daily_ui
        c_note = RowCard(FluentIcon.RINGER, "系统通知与战报", "跑完或停机时提醒你", body)
        c_note.add_row("启用 Windows 系统通知", "任务队列完成或触发安全停机时，在桌面右下角推送完成汇总与未做原因。", switch(du.var_win_toast))
        c_note.add_row("通知伴随系统提示音", "推送桌面通知时同步播放提示音。", switch(du.var_toast_sound))
        c_note.add_row("任务结束自动弹出详细战报", "分栏展示已完成事项、获取奖励以及跳过或失败的具体原因。", switch(du.var_show_report_dlg))
        tests = QWidget()
        tl = QHBoxLayout(tests)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.setSpacing(6)
        b1 = PushButton("测试系统通知", tests)
        b1.clicked.connect(on_test_toast)
        b2 = PushButton("查看上次战报", tests)
        b2.clicked.connect(on_show_report)
        tl.addWidget(b1)
        tl.addWidget(b2)
        c_note.add_row("预览", "立即发一条示例通知，或打开最近一次战报。", tests)
        lay.addWidget(_expanded(c_note, False))

        # 识别与调试 ---------------------------------------------------------------------
        lay.addSpacing(10)
        lay.addWidget(SubtitleLabel("识别与调试", body))
        c_dbg = RowCard(FluentIcon.DEVELOPER_TOOLS, "识别与调试", "识别间隔、卡住超时、调试截图", body)
        c_dbg.add_row("常规画面识别间隔", "每轮后台截图与本地文字识别之间的等待时长。", dspin(app.var_poll_interval, 0.3, 10.0, 0.1, " 秒"))
        c_dbg.add_row("未知界面静止超时停机", "停在认不出的画面超过这么久就停机并保存现场截图。", spin(app.var_stuck_timeout, 10, 600, " 秒", as_str=True))
        c_dbg.add_row("保存每帧调试截图到 local_captures/", "只在排查识别问题时打开；平时关着省磁盘。", switch(app.var_save_debug))
        dirs = QWidget()
        dl = QHBoxLayout(dirs)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.setSpacing(6)
        b3 = PushButton("截图目录", dirs)
        b3.clicked.connect(on_open_captures)
        b4 = PushButton("日志目录", dirs)
        b4.clicked.connect(on_open_logs)
        dl.addWidget(b3)
        dl.addWidget(b4)
        c_dbg.add_row("本地文件夹", "历史日志、战报与停机现场截图。", dirs)
        lay.addWidget(_expanded(c_dbg, False))

        # 安全护栏 / 关于 ----------------------------------------------------------------------
        lay.addSpacing(10)
        lay.addWidget(SubtitleLabel("安全护栏与关于", body))

        on = ValueBox(True)
        c_guard = RowCard(FluentIcon.CERTIFICATE, "消费护栏", "只读说明，永久生效，不能关", body)
        for title, sub in (
            ("钻石与付费禁词复核", "任何点击前复核整屏与落点附近：钻石、召唤石、购买、储值、礼包、VIP 一律拦截。"),
            ("顶部货币购买热区封锁", "画布顶部 8% 的体力 / 金币 / 钻石「+」充值区永不点击。"),
            ("体力耗尽与吃药弹窗即停", "不买钻，也不吃体力药。"),
            ("促销礼包弹窗只关不买", "找不到安全关闭位就停机。"),
        ):
            c_guard.add_row(title, sub, switch(on, locked=True))
        lay.addWidget(_expanded(c_guard, False))
        c_about = RowCard(FluentIcon.INFO, "关于", f"樱境物语自动化 {__version__}", body)
        c_about.add_row("工作方式", "Windows 后台截屏 + 本地文字识别 + 状态机；不改内存、不改协议包。", CaptionLabel(""))
        c_about.add_row("许可证", "GNU GPL v3", CaptionLabel(""))
        data_hint = "日志、截图和设置都在这里。"
        if app_paths.data_dir_is_fallback():
            data_hint = "程序所在文件夹不能写入，日志、截图和设置改放在这里。"
        self.lbl_data_dir = CaptionLabel(str(app_paths.data_dir()))
        self.lbl_data_dir.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        c_about.add_row("数据文件夹", data_hint, self.lbl_data_dir)
        lay.addWidget(_expanded(c_about, False))
        lay.addStretch(1)

        scroll.setWidget(body)
        outer.addWidget(scroll)
        self.lockable = [c_conn, c_dbg]

    def _on_target_changed(self, text: str) -> None:
        key = next((k for k, v in TARGET_TYPES.items() if v == text), "auto")
        self._app.var_target_type.set(key)
        self._on_refresh()

    def set_theme_mode(self, mode: str) -> None:
        self.cb_theme.blockSignals(True)
        self.cb_theme.setCurrentText(THEME_MODES[normalize_mode(mode)])
        self.cb_theme.blockSignals(False)

    def update_window_values(self, labels: list[str], chosen: str) -> None:
        self.cb_window.blockSignals(True)
        self.cb_window.clear()
        self.cb_window.addItems(labels)
        if chosen in labels:
            self.cb_window.setCurrentText(chosen)
        self.cb_window.blockSignals(False)
