"""The other navigation pages: 关卡 (stage queue), 战报 (past reports), 工具 (probe / index / heroes).

关卡 and 工具 reuse the existing panels unchanged; they get the old stylesheet scoped to themselves
(with the black/white accent), so their inner widgets look as before and the Fluent pages are not
touched by it.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QAbstractItemView, QHBoxLayout, QHeaderView, QListWidgetItem, QTableWidgetItem, QVBoxLayout, QWidget
from qfluentwidgets import (
    CaptionLabel,
    ComboBox,
    LargeTitleLabel,
    ListWidget,
    Pivot,
    PushButton,
    SimpleCardWidget,
    SwitchButton,
    TableWidget,
    TextBrowser,
    isDarkTheme,
)

from cherrytale_auto.domain.daily_models import AdventEventPref, AdventEventsConfig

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


EVENT_STRATS: tuple[tuple[str, str], ...] = (("default", "跟任务设置"), ("push_only", "推图优先"), ("three_star", "三星优先"))


class AdventEventsPage(QWidget):
    """活动: the 降临 期间活动 cards the last runs saw, each with its own on/off and play style.

    The list comes from the runs (`advent_events.local.json`): nothing here is hard-coded, so a new
    event shows up after the next run of 「降临 · 期间活动」."""

    COLS = ("活动", "进度", "剩余时间", "上次情况", "打不打", "打法")

    def __init__(
        self,
        load_seen: Callable[[], list[dict[str, Any]]],
        get_prefs: Callable[[], tuple[dict[str, AdventEventPref], bool]],
        on_pref: Callable[..., None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("events")
        self._load_seen, self._get_prefs, self._on_pref = load_seen, get_prefs, on_pref
        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 20, 28, 20)
        lay.setSpacing(6)
        head = QHBoxLayout()
        head.addWidget(LargeTitleLabel("活动", self))
        head.addStretch(1)
        self.btn_refresh = PushButton("刷新", self)
        self.btn_refresh.clicked.connect(self.refresh)
        head.addWidget(self.btn_refresh, 0, Qt.AlignmentFlag.AlignBottom)
        lay.addLayout(head)
        lead = CaptionLabel(
            "「降临 · 期间活动」每次运行都会把看到的活动记在这里；7 天没再看到的活动（已结束）会自动移走。"
            "可以单独关掉某个活动，或给它换打法。",
            self,
        )
        lead.setWordWrap(True)
        lay.addWidget(lead)
        self.info = CaptionLabel("", self)
        lay.addWidget(self.info)
        lay.addSpacing(6)
        self.table = TableWidget(self)
        self.table.setColumnCount(len(self.COLS))
        self.table.setHorizontalHeaderLabels(list(self.COLS))
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setBorderVisible(True)
        self.table.setBorderRadius(8)
        self.table.setWordWrap(False)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for c in range(1, len(self.COLS)):
            hh.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        lay.addWidget(self.table, 1)
        self.empty = CaptionLabel(
            "还没扫描过。勾上主页任务列表里的「降临 · 期间活动」跑一次，这里就会列出现在开着的期间活动。", self
        )
        self.empty.setWordWrap(True)
        lay.addWidget(self.empty)
        self.refresh()

    def refresh(self) -> None:
        seen = self._load_seen()
        prefs, new_on = self._get_prefs()
        cfg = AdventEventsConfig(events=dict(prefs), new_events_enabled=new_on)
        self.table.setRowCount(len(seen))
        for row, ev in enumerate(seen):
            title = str(ev.get("title", ""))
            pref = cfg.pref_for(title)
            cells = (title, _event_progress(ev), _event_time_left(ev), _event_status(ev))
            for col, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if col == 3 and ev.get("seen_at"):
                    item.setToolTip(f"{ev['seen_at']} 看到")
                self.table.setItem(row, col, item)
            sw = SwitchButton(self.table)
            sw.setOnText("打")
            sw.setOffText("不打")
            sw.setChecked(pref.enabled)
            sw.checkedChanged.connect(lambda on, t=title: self._on_pref(t, enabled=bool(on)))
            self.table.setCellWidget(row, 4, _centered(sw))
            cb = ComboBox(self.table)
            cb.addItems([label for _, label in EVENT_STRATS])
            cb.setCurrentIndex(next((i for i, (k, _) in enumerate(EVENT_STRATS) if k == pref.strategy), 0))
            cb.currentIndexChanged.connect(lambda i, t=title: self._on_pref(t, strategy=EVENT_STRATS[i][0]))
            if ev.get("stars_event") is False:
                cb.setToolTip("这个活动的关卡没有星级，打通就算完，打法选哪个都一样。")
            self.table.setCellWidget(row, 5, _centered(cb))
        self.table.resizeRowsToContents()
        self.table.setVisible(bool(seen))
        self.empty.setVisible(not seen)
        last = max((str(e.get("seen_at", "")) for e in seen), default="")
        self.info.setText(f"上次扫描：{last} · 共 {len(seen)} 个活动" if last else "")


def _centered(w: QWidget) -> QWidget:
    host = QWidget()
    lay = QHBoxLayout(host)
    lay.setContentsMargins(8, 2, 8, 2)
    lay.addWidget(w, 0, Qt.AlignmentFlag.AlignCenter)
    return host


def _event_progress(ev: dict[str, Any]) -> str:
    done, total = ev.get("done"), ev.get("total")
    text = f"{done}/{total} 关" if isinstance(done, int) and isinstance(total, int) else "—"
    if ev.get("stars_event") is True:
        text += " · 有星级"
    return text


def _event_time_left(ev: dict[str, Any], now: datetime | None = None) -> str:
    """The centre countdown (`27d21:54`) read at `seen_at`, counted on to now."""
    m = re.match(r"(\d{1,3})d(\d{1,2}):(\d{2})", str(ev.get("time_left", "")))
    try:
        seen = datetime.strptime(str(ev.get("seen_at", "")), "%Y-%m-%d %H:%M")
    except ValueError:
        return "—"
    if m is None:
        return "—"
    end = seen + timedelta(days=int(m[1]), hours=int(m[2]), minutes=int(m[3]))
    left = end - (now or datetime.now())
    if left.total_seconds() <= 0:
        return "已结束"
    days, hours = left.days, left.seconds // 3600
    span = f"{days} 天 {hours} 小时" if days else f"{hours} 小时 {left.seconds % 3600 // 60} 分"
    return f"{span}（{end:%m-%d %H:%M}）"


def _event_status(ev: dict[str, Any]) -> str:
    lv = ev.get("lock_level") or 0
    status = str(ev.get("status") or "")
    if lv and "Lv." not in status:
        status = f"{status} · 需要 Lv.{lv}" if status else f"需要 Lv.{lv}"
    return status or "—"
