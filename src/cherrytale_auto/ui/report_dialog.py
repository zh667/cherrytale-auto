from __future__ import annotations

import html
import os
from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from cherrytale_auto.domain.daily_models import ExecutionReport
from cherrytale_auto.ui.theme import (
    DARK_TOKENS,
    FONT_UI,
    ThemeTokens,
    apply_window_chrome_theme,
    build_app_stylesheet,
)


# Headlines (set by the runner) that mean the work got done.
DONE_HEADLINES = ("任务已完成", "体力耗尽安全收尾")


def pill_style(report: ExecutionReport, tokens: ThemeTokens) -> tuple[str, str, str]:
    """Pill text, background and colour. Before 2026-12-13 every run without an alert said
    「执行完成」, also a run stopped as stuck, by hand or at the tick limit."""
    if report.is_alert:
        return "需要注意", tokens.warning_soft, tokens.warning
    if report.headline_status in DONE_HEADLINES:
        return "执行完成", tokens.success_soft, tokens.success
    return "已停止", tokens.surface_hover, tokens.text_secondary


class ExecutionReportDialog(QDialog):
    """Clean Codex modal surface presenting structured Done / Rewards / Skipped & Reasons report."""

    def __init__(
        self,
        report: ExecutionReport,
        *,
        on_test_toast: Callable[[], None] | None = None,
        tokens: ThemeTokens = DARK_TOKENS,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._report = report
        self._tokens = tokens
        self.setWindowTitle(f"任务执行战报 — {report.headline_status}")
        self.resize(720, 560)
        self.setMinimumSize(600, 440)
        self.setStyleSheet(build_app_stylesheet(tokens))

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        # Clean header card (restrained status pill + headline + reason)
        hdr_card = QFrame(self)
        hdr_card.setObjectName("CodexCard")
        h_lay = QVBoxLayout(hdr_card)
        h_lay.setContentsMargins(18, 14, 18, 14)
        h_lay.setSpacing(6)

        top_row = QHBoxLayout()
        pill_text, p_bg, p_fg = pill_style(report, tokens)
        pill = QLabel(pill_text, hdr_card)
        pill.setStyleSheet(
            f"background-color: {p_bg}; color: {p_fg}; border-radius: 9px; "
            "padding: 3px 10px; font-size: 11.5px; font-weight: 600;"
        )
        top_row.addWidget(pill)

        mode_suffix = " · 只读演练" if report.dry_run else ""
        title_lbl = QLabel(
            f"{report.headline_status}{mode_suffix}", hdr_card
        )
        title_lbl.setStyleSheet(
            f"font-size: 16px; font-weight: 700; color: {tokens.text_primary};"
        )
        top_row.addWidget(title_lbl)
        top_row.addStretch(1)

        dur_lbl = QLabel(f"总耗时 {report.format_duration_zh()}", hdr_card)
        dur_lbl.setStyleSheet(f"font-size: 12px; color: {tokens.text_muted};")
        top_row.addWidget(dur_lbl)
        h_lay.addLayout(top_row)

        reason_lbl = QLabel(f"结束原因：{report.stop_reason_zh}", hdr_card)
        reason_lbl.setWordWrap(True)  # some reasons say what to do and run past one line
        reason_lbl.setStyleSheet(f"font-size: 12.5px; color: {tokens.text_secondary};")
        h_lay.addWidget(reason_lbl)
        root.addWidget(hdr_card)

        # Structured report body card
        body_card = QFrame(self)
        body_card.setObjectName("CodexCard")
        b_lay = QVBoxLayout(body_card)
        b_lay.setContentsMargins(16, 14, 16, 14)

        self.text_view = QTextEdit(body_card)
        self.text_view.setReadOnly(True)
        self.text_view.setHtml(self._render_report_html())
        b_lay.addWidget(self.text_view, 1)
        root.addWidget(body_card, 1)

        # Footer buttons
        footer = QHBoxLayout()
        footer.setSpacing(8)

        self.btn_copy = QPushButton("复制 Markdown 战报", self)
        self.btn_copy.setObjectName("GhostBtn")
        self.btn_copy.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_copy.clicked.connect(self._copy_markdown)
        footer.addWidget(self.btn_copy)

        if report.log_path:
            btn_log = QPushButton("打开日志文件", self)
            btn_log.setObjectName("GhostBtn")
            btn_log.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_log.clicked.connect(self._open_log_file)
            footer.addWidget(btn_log)

        if on_test_toast is not None:
            btn_toast = QPushButton("测试系统通知", self)
            btn_toast.setObjectName("GhostBtn")
            btn_toast.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_toast.clicked.connect(on_test_toast)
            footer.addWidget(btn_toast)

        footer.addStretch(1)

        btn_close = QPushButton("完成", self)
        btn_close.setObjectName("CtaStartBtn")
        btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close.clicked.connect(self.accept)
        footer.addWidget(btn_close)
        root.addLayout(footer)

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        apply_window_chrome_theme(int(self.winId()), self._tokens)

    def _copy_markdown(self) -> None:
        cb = QGuiApplication.clipboard()
        if cb is not None:
            cb.setText(self._report.to_detailed_markdown())
            self.btn_copy.setText("已复制到剪贴板")

    def _open_log_file(self) -> None:
        if self._report.log_path and os.path.exists(self._report.log_path):
            os.startfile(self._report.log_path)  # type: ignore[attr-defined]

    def _render_report_html(self) -> str:
        t = self._tokens
        rep = self._report
        blocks: list[str] = []

        def _sec(title: str, accent_color: str, items: tuple[str, ...] | list[str], empty_txt: str) -> None:
            blocks.append(
                f'<div style="margin-top:8px; margin-bottom:4px; font-weight:700; '
                f'font-size:13.5px; color:{accent_color};">{html.escape(title)}</div>'
            )
            if items:
                for i, line in enumerate(items, start=1):
                    blocks.append(
                        f'<div style="margin-left:10px; line-height:1.55; color:{t.text_primary};">'
                        f"{i}. {html.escape(line)}</div>"
                    )
            else:
                blocks.append(
                    f'<div style="margin-left:10px; line-height:1.55; color:{t.text_muted};">'
                    f"· {html.escape(empty_txt)}</div>"
                )

        _sec("一、已完成事项清单", t.success, rep.all_actions_done, "本次未记录到具体完成动作")
        _sec("二、获得与领取奖励汇总", t.accent, rep.all_rewards_gained, "本次未记录到新增奖励入账")
        _sec(
            "三、未做 / 跳过 / 失败项及具体原因",
            t.warning,
            rep.all_skipped_or_failed,
            "所有已启用任务均顺利完成，无跳过或失败项",
        )

        if rep.task_summaries:
            blocks.append(
                f'<div style="margin-top:12px; margin-bottom:4px; font-weight:700; '
                f'font-size:13.5px; color:{t.text_secondary};">四、各模块执行统计</div>'
            )
            for ts in rep.task_summaries:
                blocks.append(
                    f'<div style="margin-left:10px; line-height:1.55; color:{t.text_secondary};">'
                    f"{html.escape(ts.task_title)} — 完成 {len(ts.actions_done)} 项 · "
                    f"奖励 {len(ts.rewards_gained)} 项 · 跳过/异常 {len(ts.skipped_or_failed_reasons)} 项</div>"
                )

        if rep.report_path:
            blocks.append(
                f'<div style="margin-top:12px; font-size:11.5px; color:{t.text_muted};">'
                f"归档路径：{html.escape(rep.report_path)}</div>"
            )

        return f'<div style="font-family:{html.escape(FONT_UI)}; font-size:13px;">' + "".join(blocks) + "</div>"


def show_execution_report_dialog(
    parent: QWidget | None,
    report: ExecutionReport,
    *,
    on_test_toast: Callable[[], None] | None = None,
    tokens: ThemeTokens = DARK_TOKENS,
    modal: bool = False,
) -> ExecutionReportDialog:
    dlg = ExecutionReportDialog(report, on_test_toast=on_test_toast, tokens=tokens, parent=parent)
    if modal:
        dlg.exec()
    else:
        dlg.show()
    return dlg
