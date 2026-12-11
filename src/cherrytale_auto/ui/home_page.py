from __future__ import annotations

import html
from collections.abc import Callable

from PIL import Image
from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from cherrytale_auto.ui.theme import DARK_TOKENS, FONT_MONO, ThemeTokens, codex_icon, codex_pixmap
from cherrytale_auto.ui.widgets import CodexSwitch, StatusStripCard, pil_to_qpixmap


class HomePage(QWidget):
    """Codex / BAAS details-home.png workspace: Header + Status Strip + Optional Preview + Logs."""

    _LEVEL_ZH = {
        "INFO": "说明",
        "SCAN": "观察",
        "GUARD": "护栏",
        "ACTION": "操作",
        "DRYRUN": "演练",
        "SUMMARY": "战报",
        "WARN": "提醒",
        "SAFETY": "拦截",
        "ERROR": "异常",
    }

    def __init__(
        self,
        *,
        on_start_or_stop: Callable[[], None],
        on_dry_run: Callable[[], None],
        on_probe: Callable[[], None],
        on_open_logs: Callable[[], None],
        on_open_report: Callable[[], None],
        tokens: ThemeTokens = DARK_TOKENS,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._tokens = tokens
        self._on_probe = on_probe
        self._log_entries: list[tuple[str, str, str]] = []
        self._verbose_scan = True
        self._preview_open = False
        self._is_running = False
        self._last_pil_preview: Image.Image | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(30, 24, 30, 24)
        root.setSpacing(14)

        # 1. Top Header Bar (Title + Bound Window Pill ... Preview / Probe / Dry-Run / Primary Start Pill)
        hdr = QHBoxLayout()
        hdr.setContentsMargins(0, 0, 0, 0)
        hdr.setSpacing(10)

        self.lbl_title = QLabel("日常一条龙", self)
        hdr.addWidget(self.lbl_title)

        self.lbl_window_pill = QLabel("未绑定窗口", self)
        hdr.addWidget(self.lbl_window_pill)
        hdr.addStretch(1)

        self.btn_preview_toggle = QPushButton("画面预览", self)
        self.btn_preview_toggle.setObjectName("SubtleTextBtn")
        self.btn_preview_toggle.setIconSize(QSize(15, 15))
        self.btn_preview_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_preview_toggle.setToolTip("展开或收起 1136×640 实时后台标注画面")
        self.btn_preview_toggle.clicked.connect(self.toggle_preview)
        hdr.addWidget(self.btn_preview_toggle)

        self.btn_probe = QPushButton(self)
        self.btn_probe.setObjectName("IconToolBtn")
        self.btn_probe.setFixedSize(32, 32)
        self.btn_probe.setIconSize(QSize(16, 16))
        self.btn_probe.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_probe.setToolTip("只读诊断当前游戏画面 (Probe)")
        self.btn_probe.clicked.connect(on_probe)
        hdr.addWidget(self.btn_probe)

        self.btn_dryrun = QPushButton("只读演练", self)
        self.btn_dryrun.setObjectName("GhostBtn")
        self.btn_dryrun.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_dryrun.setToolTip("只识别画面并输出决策日志，绝不发送任何鼠标点击")
        self.btn_dryrun.clicked.connect(on_dry_run)
        hdr.addWidget(self.btn_dryrun)

        self.btn_primary = QPushButton("启动", self)
        self.btn_primary.setObjectName("CtaStartBtn")
        self.btn_primary.setIconSize(QSize(13, 13))
        self.btn_primary.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_primary.clicked.connect(on_start_or_stop)
        hdr.addWidget(self.btn_primary)

        root.addLayout(hdr)

        # 2. Running Task / Upcoming Tasks Strip
        self.status_strip = StatusStripCard(on_open_report=on_open_report, tokens=tokens, parent=self)
        root.addWidget(self.status_strip)

        # 3. Collapsible Live Annotated Screen Preview Card
        self.preview_card = QFrame(self)
        self.preview_card.setObjectName("CodexCard")
        pv_lay = QVBoxLayout(self.preview_card)
        pv_lay.setContentsMargins(16, 10, 16, 12)
        pv_lay.setSpacing(8)

        pv_hdr = QHBoxLayout()
        self.lbl_pv_title = QLabel("实时后台标注画面 (1136×640 画布与落点准星)", self.preview_card)
        pv_hdr.addWidget(self.lbl_pv_title)
        pv_hdr.addStretch(1)

        self.btn_pv_refresh = QPushButton("抓取当前帧", self.preview_card)
        self.btn_pv_refresh.setObjectName("SubtleTextBtn")
        self.btn_pv_refresh.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_pv_refresh.clicked.connect(on_probe)
        pv_hdr.addWidget(self.btn_pv_refresh)
        pv_lay.addLayout(pv_hdr)

        self.lbl_preview_img = QLabel("点击右上角「抓取当前帧」或启动任务后，在此实时显示标注画面", self.preview_card)
        self.lbl_preview_img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_preview_img.setFixedHeight(210)
        pv_lay.addWidget(self.lbl_preview_img)

        self.preview_card.setVisible(False)
        root.addWidget(self.preview_card)

        # 4. Logs Card (BAAS details-home.png signature card)
        self.logs_card = QFrame(self)
        self.logs_card.setObjectName("CodexCard")
        lg_lay = QVBoxLayout(self.logs_card)
        lg_lay.setContentsMargins(0, 0, 0, 0)
        lg_lay.setSpacing(0)

        lg_bar = QWidget(self.logs_card)
        lg_bar.setFixedHeight(42)
        lb_lay = QHBoxLayout(lg_bar)
        lb_lay.setContentsMargins(16, 0, 12, 0)
        lb_lay.setSpacing(8)

        self._lbl_log_icon = QLabel(lg_bar)
        self._lbl_log_icon.setFixedSize(16, 16)
        lb_lay.addWidget(self._lbl_log_icon)

        self.lbl_log_title = QLabel("运行日志", lg_bar)
        lb_lay.addWidget(self.lbl_log_title)
        lb_lay.addStretch(1)

        self.lbl_verbose = QLabel("每帧观察详情", lg_bar)
        lb_lay.addWidget(self.lbl_verbose)

        self.sw_verbose = CodexSwitch(True, tokens=tokens, parent=lg_bar)
        self.sw_verbose.toggled.connect(self._on_verbose_toggled)
        lb_lay.addWidget(self.sw_verbose)

        lb_lay.addSpacing(8)

        self.btn_report = QPushButton("上次战报", lg_bar)
        self.btn_report.setObjectName("SubtleTextBtn")
        self.btn_report.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_report.clicked.connect(on_open_report)
        lb_lay.addWidget(self.btn_report)

        self.btn_open_logs = QPushButton(lg_bar)
        self.btn_open_logs.setObjectName("IconToolBtn")
        self.btn_open_logs.setFixedSize(28, 28)
        self.btn_open_logs.setIconSize(QSize(15, 15))
        self.btn_open_logs.setToolTip("打开本地日志文件夹")
        self.btn_open_logs.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_open_logs.clicked.connect(on_open_logs)
        lb_lay.addWidget(self.btn_open_logs)

        self.btn_clear_logs = QPushButton(lg_bar)
        self.btn_clear_logs.setObjectName("IconToolBtn")
        self.btn_clear_logs.setFixedSize(28, 28)
        self.btn_clear_logs.setIconSize(QSize(15, 15))
        self.btn_clear_logs.setToolTip("清空当前日志面板")
        self.btn_clear_logs.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clear_logs.clicked.connect(self.clear_logs)
        lb_lay.addWidget(self.btn_clear_logs)

        lg_lay.addWidget(lg_bar)

        divider = QFrame(self.logs_card)
        divider.setObjectName("Hairline")
        lg_lay.addWidget(divider)

        self.log_stack = QStackedWidget(self.logs_card)

        # Page 0: Clean empty state matching details-home.png
        empty = QWidget(self.log_stack)
        em_lay = QVBoxLayout(empty)
        em_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        em_lay.setSpacing(6)
        self._empty_icon = QLabel(empty)
        self._empty_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        em_lay.addWidget(self._empty_icon)
        self._empty_title = QLabel("尚无运行活动", empty)
        self._empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        em_lay.addWidget(self._empty_title)
        self._empty_sub = QLabel("点击右上角「启动」或「只读演练」，在此实时查看每一步状态识别与操作说明。", empty)
        self._empty_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        em_lay.addWidget(self._empty_sub)
        self.log_stack.addWidget(empty)

        # Page 1: Rich structured log console
        log_wrap = QWidget(self.log_stack)
        lw_lay = QVBoxLayout(log_wrap)
        lw_lay.setContentsMargins(14, 10, 14, 12)
        self.log_edit = QTextEdit(log_wrap)
        self.log_edit.setReadOnly(True)
        lw_lay.addWidget(self.log_edit)
        self.log_stack.addWidget(log_wrap)

        lg_lay.addWidget(self.log_stack, 1)
        root.addWidget(self.logs_card, 1)

        self.set_tokens(tokens)

    def toggle_preview(self) -> None:
        self._preview_open = not self._preview_open
        self.preview_card.setVisible(self._preview_open)
        self._refresh_preview_btn()

    def set_preview_image(self, pil_img: Image.Image, *, auto_reveal: bool = False) -> None:
        self._last_pil_preview = pil_img.copy()
        if auto_reveal and not self._preview_open:
            self._preview_open = True
            self.preview_card.setVisible(True)
            self._refresh_preview_btn()
        pix = pil_to_qpixmap(pil_img, 560, 204)
        self.lbl_preview_img.setText("")
        self.lbl_preview_img.setPixmap(pix)

    def set_header_context(self, preset_title: str, window_badge: str) -> None:
        self.lbl_title.setText(preset_title)
        self.lbl_window_pill.setText(window_badge)

    def set_running_state(self, running: bool) -> None:
        self._is_running = running
        self.btn_dryrun.setEnabled(not running)
        if running:
            self.btn_primary.setObjectName("CtaStopBtn")
            self.btn_primary.setText("停止")
            self.btn_primary.setIcon(codex_icon("stop", "#FFFFFF", 12))
        else:
            self.btn_primary.setObjectName("CtaStartBtn")
            self.btn_primary.setText("启动")
            self.btn_primary.setIcon(codex_icon("play", self._tokens.cta_fg, 12))
        self.btn_primary.style().unpolish(self.btn_primary)
        self.btn_primary.style().polish(self.btn_primary)

    def append_log(self, ts: str, level: str, message: str) -> None:
        tag = level if level in self._LEVEL_ZH else "INFO"
        self._log_entries.append((ts, tag, message))
        if len(self._log_entries) > 1500:
            self._log_entries = self._log_entries[-1000:]
        if tag == "SCAN" and not self._verbose_scan:
            return
        self.log_stack.setCurrentIndex(1)
        self.log_edit.append(self._format_log_html(ts, tag, message))
        sb = self.log_edit.verticalScrollBar()
        sb.setValue(sb.maximum())

    def clear_logs(self) -> None:
        self._log_entries.clear()
        self.log_edit.clear()
        self.log_stack.setCurrentIndex(0)

    def _on_verbose_toggled(self, checked: bool) -> None:
        self._verbose_scan = checked
        self._rerender_logs()

    def _rerender_logs(self) -> None:
        self.log_edit.clear()
        visible_count = 0
        for ts, tag, msg in self._log_entries:
            if tag == "SCAN" and not self._verbose_scan:
                continue
            self.log_edit.append(self._format_log_html(ts, tag, msg))
            visible_count += 1
        self.log_stack.setCurrentIndex(1 if visible_count > 0 else 0)
        sb = self.log_edit.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _format_log_html(self, ts: str, tag: str, message: str) -> str:
        t = self._tokens
        palette = {
            "INFO": (t.text_muted, t.text_primary),
            "SCAN": (t.text_muted, t.text_muted),
            "GUARD": (t.success, t.text_secondary),
            "ACTION": (t.success, t.text_primary),
            "DRYRUN": (t.accent, t.text_primary),
            "SUMMARY": (t.accent, t.text_primary),
            "WARN": (t.warning, t.warning),
            "SAFETY": (t.danger, t.danger),
            "ERROR": (t.danger, t.danger),
        }
        badge_c, body_c = palette.get(tag, (t.text_muted, t.text_primary))
        zh = self._LEVEL_ZH.get(tag, tag)
        esc = html.escape(message).replace("\n", "<br/>")
        return (
            f'<div style="font-family: {html.escape(FONT_MONO)}; line-height: 1.45;">'
            f'<span style="color:{t.text_muted};">{ts}</span>&nbsp;&nbsp;'
            f'<span style="color:{badge_c}; font-weight:600;">[{zh}]</span>&nbsp;&nbsp;'
            f'<span style="color:{body_c};">{esc}</span></div>'
        )

    def _refresh_preview_btn(self) -> None:
        t = self._tokens
        fg = t.text_primary if self._preview_open else t.text_muted
        self.btn_preview_toggle.setIcon(codex_icon("eye", fg, 15))

    def set_tokens(self, tokens: ThemeTokens) -> None:
        self._tokens = tokens
        self.lbl_title.setStyleSheet(
            f"font-size: 21px; font-weight: 700; color: {tokens.text_primary};"
        )
        self.lbl_window_pill.setStyleSheet(
            f"background-color: {tokens.surface_raised}; color: {tokens.text_muted}; "
            f"border: 1px solid {tokens.border}; border-radius: 11px; "
            "padding: 3px 10px; font-size: 11.5px; font-weight: 500;"
        )
        self._refresh_preview_btn()
        self.btn_probe.setIcon(codex_icon("compass", tokens.text_muted, 16))
        self.set_running_state(self._is_running)
        self.status_strip.set_tokens(tokens)
        self.lbl_pv_title.setStyleSheet(
            f"font-size: 12.5px; font-weight: 600; color: {tokens.text_secondary};"
        )
        self.lbl_preview_img.setStyleSheet(
            f"background-color: {tokens.canvas_bg}; color: {tokens.text_muted}; "
            f"border: 1px solid {tokens.border_subtle}; border-radius: 9px; font-size: 12px;"
        )
        self._lbl_log_icon.setPixmap(codex_pixmap("list", tokens.text_muted, 15))
        self.lbl_log_title.setStyleSheet(
            f"font-size: 13px; font-weight: 600; color: {tokens.text_primary};"
        )
        self.lbl_verbose.setStyleSheet(f"font-size: 12px; color: {tokens.text_muted};")
        self.sw_verbose.set_tokens(tokens)
        self.btn_open_logs.setIcon(codex_icon("folder", tokens.text_muted, 15))
        self.btn_clear_logs.setIcon(codex_icon("trash", tokens.text_muted, 15))
        self._empty_icon.setPixmap(codex_pixmap("list", tokens.text_muted, 26))
        self._empty_title.setStyleSheet(
            f"font-size: 14px; font-weight: 600; color: {tokens.text_secondary};"
        )
        self._empty_sub.setStyleSheet(f"font-size: 12px; color: {tokens.text_muted};")
        if self._log_entries:
            self._rerender_logs()
