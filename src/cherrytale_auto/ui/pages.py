"""The other navigation pages: 关卡 (stage queue), 战报 (past reports), 工具 (probe / index / heroes).

关卡 and 工具 reuse the existing panels unchanged; they get the old stylesheet scoped to themselves
(with the black/white accent), so their inner widgets look as before and the Fluent pages are not
touched by it.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QListWidgetItem, QVBoxLayout, QWidget
from qfluentwidgets import (
    CaptionLabel,
    LargeTitleLabel,
    ListWidget,
    Pivot,
    PushButton,
    SimpleCardWidget,
    TextBrowser,
    isDarkTheme,
)

from cherrytale_auto.ui.theme import ThemeTokens, build_app_stylesheet


class LegacyHost(QWidget):
    """Hosts an old-style panel with its stylesheet applied only inside this page."""

    def __init__(self, name: str, title: str, lead: str, inner: QWidget, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName(name)
        self.inner = inner
        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 20, 28, 12)
        lay.setSpacing(4)
        self.head = QVBoxLayout()
        self.head.setSpacing(2)
        self.head.addWidget(LargeTitleLabel(title, self))
        if lead:
            cap = CaptionLabel(lead, self)
            cap.setWordWrap(True)
            self.head.addWidget(cap)
        lay.addLayout(self.head)
        self.body = QWidget(self)
        self.body.setObjectName("legacyBody")
        bl = QVBoxLayout(self.body)
        bl.setContentsMargins(0, 0, 0, 0)
        inner.setParent(self.body)
        bl.addWidget(inner)
        lay.addWidget(self.body, 1)

    def apply_tokens(self, tokens: ThemeTokens) -> None:
        # The old sheet writes white text on accent buttons; the black theme's accent is near-white.
        fg = "#111111" if isDarkTheme() else "#FFFFFF"
        self.body.setStyleSheet(build_app_stylesheet(tokens) + f"\nQPushButton#AccentBtn {{ color: {fg}; }}\n")
        if hasattr(self.inner, "set_tokens"):
            self.inner.set_tokens(tokens)


class ToolsPage(LegacyHost):
    SECTIONS = (("probe", "诊断与回放"), ("areas", "讨伐章节索引"), ("heroes", "全角色属性表"))

    def __init__(self, inspector: QWidget, parent: QWidget | None = None) -> None:
        super().__init__("tools", "工具", "", inspector, parent)
        self.pivot = Pivot(self)
        for key, text in self.SECTIONS:
            self.pivot.addItem(key, text, lambda k=key: self.set_section(k))
        self.pivot.setCurrentItem("probe")
        self.head.addWidget(self.pivot, 0, Qt.AlignmentFlag.AlignLeft)

    def set_section(self, key: str) -> None:
        self.pivot.setCurrentItem(key)
        self.inner.set_section(key)  # type: ignore[attr-defined]


class ReportPage(QWidget):
    """战报: every saved run report (`logs/reports/report_*.md`), newest first."""

    def __init__(self, reports_dir: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("report")
        self._dir = reports_dir
        self._files: list[Path] = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 20, 28, 20)
        lay.setSpacing(6)
        head = QHBoxLayout()
        head.addWidget(LargeTitleLabel("战报", self))
        head.addStretch(1)
        self.btn_refresh = PushButton("刷新", self)
        self.btn_refresh.clicked.connect(self.refresh)
        head.addWidget(self.btn_refresh, 0, Qt.AlignmentFlag.AlignBottom)
        lay.addLayout(head)
        lay.addWidget(CaptionLabel("每次运行结束都会存一份：做完了什么、拿到什么、哪些没做以及原因。", self))
        lay.addSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(12)
        self.list = ListWidget(self)
        self.list.setFixedWidth(260)
        self.list.currentRowChanged.connect(self._show)
        row.addWidget(self.list)
        card = SimpleCardWidget(self)
        cl = QVBoxLayout(card)
        cl.setContentsMargins(4, 4, 4, 4)
        self.view = TextBrowser(card)
        self.view.setStyleSheet("TextBrowser{border:none;}")
        cl.addWidget(self.view)
        row.addWidget(card, 1)
        lay.addLayout(row, 1)

    def refresh(self, select_newest: bool = True) -> None:
        files = sorted(self._dir.glob("report_*.md"), reverse=True) if self._dir.is_dir() else []
        self._files = files
        self.list.blockSignals(True)
        self.list.clear()
        for f in files:
            self.list.addItem(QListWidgetItem(_report_label(f)))
        self.list.blockSignals(False)
        if files and select_newest:
            self.list.setCurrentRow(0)
            self._show(0)
        elif not files:
            self.view.setMarkdown("还没有战报。跑完一次任务后会出现在这里。")

    def _show(self, row: int) -> None:
        if 0 <= row < len(self._files):
            try:
                self.view.setMarkdown(self._files[row].read_text(encoding="utf-8"))
            except OSError as exc:
                self.view.setPlainText(f"读不了这份战报：{exc}")


def _report_label(path: Path) -> str:
    stem = path.stem.replace("report_", "")
    try:
        return datetime.strptime(stem, "%Y%m%d_%H%M%S").strftime("%m-%d  %H:%M:%S")
    except ValueError:
        return stem
