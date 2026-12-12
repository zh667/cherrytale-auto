"""Home page, right column: status banner (with the live game frame), run counters and the log."""

from __future__ import annotations

import html
from collections.abc import Callable

from PIL import Image
from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QVBoxLayout, QWidget
from qfluentwidgets import (
    CaptionLabel,
    PushButton,
    SegmentedWidget,
    SimpleCardWidget,
    StrongBodyLabel,
    TextBrowser,
    TitleLabel,
    isDarkTheme,
)

from cherrytale_auto.ui import fluent_theme as ft
from cherrytale_auto.ui.widgets import pil_to_qpixmap

_BANNER_COLLAPSED_H = 132
_BANNER_MAX_H = 380


class StatusBanner(QWidget):
    """BAAS-style banner: big "正在运行：…" text over the live frame (or a dark band when collapsed)."""

    toggled = Signal(bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._expanded = False
        self._pix: QPixmap | None = None
        self._big = "正在运行：空闲"
        self._sub = ""
        self._pills: list[str] = []
        self.btn = QPushButton("展开画面", self)
        self.btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn.setStyleSheet(
            "QPushButton{background:rgba(0,0,0,0.45);color:white;border:none;border-radius:13px;"
            "padding:4px 12px;font-size:12px;}QPushButton:hover{background:rgba(0,0,0,0.62);}"
        )
        self.btn.clicked.connect(lambda: self.set_expanded(not self._expanded, emit=True))
        self.setFixedHeight(_BANNER_COLLAPSED_H)

    @property
    def expanded(self) -> bool:
        return self._expanded

    def set_expanded(self, on: bool, *, emit: bool = False) -> None:
        self._expanded = on
        self.btn.setText("收起画面" if on else "展开画面")
        self._fit_height()
        self.update()
        if emit:
            self.toggled.emit(on)

    def set_frame(self, pix: QPixmap | None) -> None:
        self._pix = pix
        self.update()

    def set_status(self, big: str, sub: str = "") -> None:
        self._big, self._sub = big, sub
        self.update()

    def set_pills(self, pills: list[str]) -> None:
        self._pills = pills
        self.update()

    def _fit_height(self) -> None:
        if self._expanded:
            self.setFixedHeight(int(min(self.width() * 640 / 1136, _BANNER_MAX_H)))
        else:
            self.setFixedHeight(_BANNER_COLLAPSED_H)

    def resizeEvent(self, e) -> None:  # type: ignore[override]
        super().resizeEvent(e)
        self.btn.adjustSize()
        self.btn.move(self.width() - self.btn.width() - 12, 12)
        if self._expanded:
            want = int(min(self.width() * 640 / 1136, _BANNER_MAX_H))
            if want != self.height():
                self.setFixedHeight(want)

    def paintEvent(self, e) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(r, 10, 10)
        p.setClipPath(path)
        if self._expanded and self._pix is not None and not self._pix.isNull():
            scaled = self._pix.scaled(
                self.size(), Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation
            )
            p.drawPixmap(
                int((self.width() - scaled.width()) / 2), int((self.height() - scaled.height()) / 2), scaled
            )
        else:
            g = QLinearGradient(0, 0, self.width(), self.height())
            g.setColorAt(0, QColor("#2b2b2b"))
            g.setColorAt(1, QColor("#4a4a4a"))
            p.fillRect(self.rect(), g)
            if self._expanded:
                p.setPen(QColor(255, 255, 255, 150))
                p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "还没有画面：点「开始」或在「工具」页诊断当前窗口后显示")
        shade = QLinearGradient(0, self.height() * 0.35, 0, self.height())
        shade.setColorAt(0, QColor(0, 0, 0, 0))
        shade.setColorAt(1, QColor(0, 0, 0, 170))
        p.fillRect(self.rect(), shade)

        # pills (top-left)
        f = QFont(self.font())
        f.setPixelSize(12)
        p.setFont(f)
        x = 12
        for text in self._pills:
            w = p.fontMetrics().horizontalAdvance(text) + 24
            if x + w > self.btn.x() - 8:
                break
            pr = QRectF(x, 12, w, 26)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 115))
            p.drawRoundedRect(pr, 13, 13)
            p.setPen(QColor("white"))
            p.drawText(pr, Qt.AlignmentFlag.AlignCenter, text)
            x += w + 6

        # big status text (bottom-left)
        fb = QFont(self.font())
        fb.setPixelSize(26)
        fb.setWeight(QFont.Weight.DemiBold)
        fs = QFont(self.font())
        fs.setPixelSize(13)
        p.setPen(QColor("white"))
        sub_h = 20 if self._sub else 0
        p.setFont(fb)
        p.drawText(QRectF(20, self.height() - 16 - sub_h - 36, self.width() - 40, 36), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._big)
        if self._sub:
            p.setFont(fs)
            p.setPen(QColor(255, 255, 255, 225))
            sub = p.fontMetrics().elidedText(self._sub, Qt.TextElideMode.ElideRight, self.width() - 40)
            p.drawText(QRectF(20, self.height() - 14 - sub_h, self.width() - 40, sub_h), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, sub)


class StatTile(SimpleCardWidget):
    def __init__(self, caption: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 8, 14, 8)
        lay.setSpacing(0)
        self.cap = CaptionLabel(caption, self)
        self.cap.setTextColor(QColor(120, 120, 120), QColor(160, 160, 160))
        self.val = TitleLabel("0", self)
        lay.addWidget(self.cap)
        lay.addWidget(self.val)

    def set_value(self, v: int) -> None:
        self.val.setText(str(v))


# Log ---------------------------------------------------------------------------------------
_HIDDEN_IN_COMPACT = {"SCAN", "GUARD", "DEBUG"}


def classify(level: str, msg: str) -> tuple[str, tuple[str, str] | None, bool]:
    """(badge text, colour pair or None for grey, solid=black/white badge)."""
    if level in ("SAFETY", "ERROR"):
        return ("拦截" if level == "SAFETY" else "错误", ft.ERR, False)
    if level == "WARN":
        return ("注意", ft.WARN, False)
    if level == "SUMMARY":
        return ("结果", None, True)
    if level == "ACTION":
        if "战斗胜利" in msg:
            return ("胜利", ft.OK, False)
        if "连输" in msg or "本轮跳过" in msg:
            return ("跳过", ft.WARN, False)
        if "战败" in msg:
            return ("战败", ft.ERR, False)
        return ("动作", None, False)
    return ({"DRYRUN": "演练", "INFO": "信息", "SCAN": "识别", "GUARD": "护栏", "DEBUG": "调试"}.get(level, "信息"), None, False)


def compact_message(msg: str) -> str:
    """Drop the click-delivery tail ("→ 已执行后台静默点击…") from action lines."""
    head, sep, _tail = msg.partition(" → ")
    return head if sep else msg


class RunPanel(QWidget):
    def __init__(
        self,
        *,
        on_preview_toggled: Callable[[bool], None],
        on_open_logs: Callable[[], None],
        on_open_report: Callable[[], None],
        on_export_bundle: Callable[[], None],
        on_detail_changed: Callable[[bool], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._entries: list[tuple[str, str, str]] = []
        self._detailed = False
        self._on_detail_changed = on_detail_changed
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        self.banner = StatusBanner(self)
        self.banner.toggled.connect(on_preview_toggled)
        root.addWidget(self.banner)

        tiles = QHBoxLayout()
        tiles.setSpacing(8)
        self.t_cleared = StatTile("通关", self)
        self.t_skipped = StatTile("跳过满星", self)
        self.t_defeats = StatTile("战败", self)
        self.t_blocks = StatTile("护栏拦截", self)
        for t in (self.t_cleared, self.t_skipped, self.t_defeats, self.t_blocks):
            tiles.addWidget(t, 1)
        root.addLayout(tiles)

        self.log_card = SimpleCardWidget(self)
        lc = QVBoxLayout(self.log_card)
        lc.setContentsMargins(0, 0, 0, 0)
        lc.setSpacing(0)
        head = QHBoxLayout()
        head.setContentsMargins(14, 10, 14, 10)
        head.setSpacing(10)
        head.addWidget(StrongBodyLabel("运行日志", self.log_card))
        self.seg = SegmentedWidget(self.log_card)
        self.seg.addItem("compact", "动作", lambda: self.set_detailed(False, emit=True))
        self.seg.addItem("detail", "含识别详情", lambda: self.set_detailed(True, emit=True))
        self.seg.setCurrentItem("compact")
        head.addWidget(self.seg)
        head.addStretch(1)
        self.lbl_count = CaptionLabel("", self.log_card)
        head.addWidget(self.lbl_count)
        lc.addLayout(head)
        self.text = TextBrowser(self.log_card)
        self.text.setOpenLinks(False)
        self.text.setStyleSheet("TextBrowser{border:none;border-top:1px solid rgba(128,128,128,0.22);border-radius:0;}")
        lc.addWidget(self.text, 1)
        foot = QHBoxLayout()
        foot.setContentsMargins(12, 8, 12, 10)
        self.btn_logs = PushButton("打开日志目录", self.log_card)
        self.btn_logs.clicked.connect(on_open_logs)
        self.btn_report = PushButton("上次战报", self.log_card)
        self.btn_report.clicked.connect(on_open_report)
        self.btn_bundle = PushButton("导出问题包", self.log_card)
        self.btn_bundle.setToolTip("把最近几次的日志、战报、停机截图和设置打成一个 zip，出问题时发给开发者")
        self.btn_bundle.clicked.connect(on_export_bundle)
        foot.addWidget(self.btn_logs)
        foot.addStretch(1)
        foot.addWidget(self.btn_report)
        foot.addWidget(self.btn_bundle)
        lc.addLayout(foot)
        root.addWidget(self.log_card, 1)
        self._render_empty()

    # counters
    def set_counts(self, cleared: int, skipped: int, defeats: int, blocks: int) -> None:
        self.t_cleared.set_value(cleared)
        self.t_skipped.set_value(skipped)
        self.t_defeats.set_value(defeats)
        self.t_blocks.set_value(blocks)

    def set_frame(self, img: Image.Image) -> None:
        self.banner.set_frame(pil_to_qpixmap(img, 1136, 640))

    # log
    def set_detailed(self, on: bool, *, emit: bool = False) -> None:
        self._detailed = on
        self.seg.setCurrentItem("detail" if on else "compact")
        self.rerender()
        if emit:
            self._on_detail_changed(on)

    @property
    def detailed(self) -> bool:
        return self._detailed

    def append(self, ts: str, level: str, msg: str) -> None:
        self._entries.append((ts, level, msg))
        if len(self._entries) > 1500:
            self._entries = self._entries[-1000:]
            self.rerender()
            return
        if not self._visible(level):
            return
        if self.lbl_count.text() == "":
            self.text.clear()
        self.text.append(self._line(ts, level, msg))
        self._update_count()
        sb = self.text.verticalScrollBar()
        sb.setValue(sb.maximum())

    def clear(self) -> None:
        self._entries.clear()
        self._render_empty()

    def _visible(self, level: str) -> bool:
        return self._detailed or level not in _HIDDEN_IN_COMPACT

    def _update_count(self) -> None:
        n = sum(1 for e in self._entries if self._visible(e[1]))
        self.lbl_count.setText(f"{n} 条" if n else "")

    def rerender(self) -> None:
        shown = [e for e in self._entries if self._visible(e[1])]
        if not shown:
            self._render_empty()
            return
        self.text.setHtml("".join(self._line(*e) for e in shown))
        self._update_count()
        sb = self.text.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _render_empty(self) -> None:
        grey = "#9a9a9a" if isDarkTheme() else "#8a8a8a"
        self.text.setHtml(
            f'<div style="color:{grey}; margin-top:40px;" align="center">还没有运行记录<br/>'
            '<span style="font-size:12px;">点「开始」后，每一步看到了什么、点了哪里都写在这里</span></div>'
        )
        self.lbl_count.setText("")

    def _line(self, ts: str, level: str, msg: str) -> str:
        dark = isDarkTheme()
        badge, colour, solid = classify(level, msg)
        muted = "#9b9b9b" if dark else "#8b8b8b"
        body = "#f2f2f2" if dark else "#1c1c1c"
        if solid:
            bg, fg = (ft.ACCENT_DARK, "#111111") if dark else (ft.ACCENT_LIGHT, "#ffffff")
        elif colour is not None:
            fg = colour[1] if dark else colour[0]
            bg = "#3a3a3a" if dark else "#f1f1f1"
        else:
            fg, bg = ("#cfcfcf", "#3a3a3a") if dark else ("#5c5c5c", "#efefef")
        text = msg if self._detailed else compact_message(msg)
        esc = html.escape(text).replace("\n", "<br/>")
        return (
            '<table cellspacing="0" cellpadding="0" style="margin:3px 0;"><tr>'
            f'<td style="color:{muted}; font-family:Consolas,monospace; padding-right:10px;" valign="top">{ts}</td>'
            f'<td valign="top" style="padding-right:10px;"><span style="background-color:{bg}; color:{fg};'
            f' font-weight:600;">&nbsp;{badge}&nbsp;</span></td>'
            f'<td style="color:{body};">{esc}</td></tr></table>'
        )
