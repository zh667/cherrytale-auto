"""Home page, left column: task cards (check / select / drag to reorder) and the run controls."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QMimeData, QPoint, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QDrag, QPainter, QPen
from PySide6.QtWidgets import QApplication, QHBoxLayout, QVBoxLayout, QWidget
from qfluentwidgets import (
    BodyLabel,
    CaptionLabel,
    CardWidget,
    CheckBox,
    ComboBox,
    FluentIcon,
    IconWidget,
    PrimaryPushButton,
    PushButton,
    SimpleCardWidget,
    SingleDirectionScrollArea,
    StrongBodyLabel,
    SubtitleLabel,
    TransparentPushButton,
    setCustomStyleSheet,
    themeColor,
)

from cherrytale_auto.ui import fluent_theme as ft

TASK_ICONS: dict[str, FluentIcon] = {
    "wakeup": FluentIcon.POWER_BUTTON,
    "banquet_idle": FluentIcon.CAFE,
    "material": FluentIcon.BOOK_SHELF,
    "relic": FluentIcon.GLOBE,
    "advent_events": FluentIcon.CALENDAR,
    "arena": FluentIcon.GAME,
    "crusade": FluentIcon.FLAG,
    "universal_stages": FluentIcon.SCROLL,
    "awards": FluentIcon.COMPLETED,
    "chests": FluentIcon.TAG,
    "guard": FluentIcon.CERTIFICATE,
}

STATUS_ZH: dict[str, str] = {
    "idle": "",
    "running": "进行中",
    "completed": "完成",
    "partial": "部分",
    "skipped": "跳过",
    "paused": "暂停",
    "failed": "失败",
}

_MIME = "application/x-cherrytale-task"


class TaskCard(CardWidget):
    """One task: checkbox, icon, name, one-line settings summary and run status."""

    checkToggled = Signal(str, bool)
    selected = Signal(str)

    def __init__(self, key: str, title: str, *, locked: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.key = key
        self.locked = locked
        self._is_selected = False
        self._press_pos: QPoint | None = None
        self.setFixedHeight(64)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 8, 14, 8)
        lay.setSpacing(12)
        self.check = CheckBox(self)
        self.check.setFixedWidth(22)
        self.check.toggled.connect(lambda on: self.checkToggled.emit(self.key, on))
        if locked:
            self.check.hide()
        self.icon = IconWidget(TASK_ICONS.get(key, FluentIcon.INFO), self)
        self.icon.setFixedSize(20, 20)
        text = QVBoxLayout()
        text.setSpacing(1)
        text.setContentsMargins(0, 0, 0, 0)
        self.name = StrongBodyLabel(title, self)
        self.summary = CaptionLabel("", self)
        self.summary.setTextColor(QColor(120, 120, 120), QColor(160, 160, 160))
        text.addWidget(self.name)
        text.addWidget(self.summary)
        self.status = CaptionLabel("", self)
        if locked:
            lay.addSpacing(2)
        lay.addWidget(self.check)
        lay.addWidget(self.icon)
        lay.addLayout(text, 1)
        lay.addWidget(self.status)
        self.clicked.connect(lambda: self.selected.emit(self.key))

    def set_summary(self, text: str) -> None:
        self.summary.setToolTip(text)
        fm = self.summary.fontMetrics()
        self.summary.setText(fm.elidedText(text, Qt.TextElideMode.ElideRight, max(self.width() - 130, 120)))
        self._full_summary = text

    def resizeEvent(self, e) -> None:  # type: ignore[override]
        super().resizeEvent(e)
        if hasattr(self, "_full_summary"):
            self.set_summary(self._full_summary)

    def set_checked(self, on: bool) -> None:
        self.check.blockSignals(True)
        self.check.setChecked(on)
        self.check.blockSignals(False)

    def set_selected(self, on: bool) -> None:
        self._is_selected = on
        self.update()

    def set_status(self, status: str) -> None:
        self.status.setText(STATUS_ZH.get(status, ""))
        colour = {
            "completed": ft.OK,
            "partial": ft.WARN,
            "skipped": ft.WARN,
            "paused": ft.WARN,
            "failed": ft.ERR,
        }.get(status)
        if colour:
            self.status.setTextColor(QColor(colour[0]), QColor(colour[1]))
        else:
            self.status.setTextColor(QColor(30, 30, 30), QColor(240, 240, 240))
        f = self.status.font()
        f.setBold(status == "running")
        self.status.setFont(f)

    def paintEvent(self, e) -> None:  # type: ignore[override]
        super().paintEvent(e)
        if not self._is_selected:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(themeColor())
        pen.setWidthF(1.6)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.8, 0.8, -0.8, -0.8), 6, 6)

    # Drag to reorder ------------------------------------------------------------------------
    def mousePressEvent(self, e) -> None:  # type: ignore[override]
        if e.button() == Qt.MouseButton.LeftButton and not self.locked:
            self._press_pos = e.position().toPoint()
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e) -> None:  # type: ignore[override]
        if (
            self._press_pos is not None
            and self.isEnabled()
            and (e.position().toPoint() - self._press_pos).manhattanLength() >= QApplication.startDragDistance()
        ):
            self._press_pos = None
            mime = QMimeData()
            mime.setData(_MIME, self.key.encode())
            drag = QDrag(self)
            drag.setMimeData(mime)
            drag.setPixmap(self.grab())
            drag.setHotSpot(e.position().toPoint())
            drag.exec(Qt.DropAction.MoveAction)
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e) -> None:  # type: ignore[override]
        self._press_pos = None
        super().mouseReleaseEvent(e)


class _DropHost(QWidget):
    """Card container that accepts dropped cards and reports the new position."""

    dropped = Signal(str, int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 4, 0)
        self.lay.setSpacing(6)
        self._indicator_y: int | None = None

    def movable_cards(self) -> list[TaskCard]:
        return [c for c in self.findChildren(TaskCard) if not c.locked and c.isVisible()]

    def _target_index(self, y: int) -> int:
        cards = sorted(self.movable_cards(), key=lambda c: c.y())
        for i, c in enumerate(cards):
            if y < c.y() + c.height() / 2:
                return i
        return len(cards)

    def dragEnterEvent(self, e) -> None:  # type: ignore[override]
        if e.mimeData().hasFormat(_MIME):
            e.acceptProposedAction()

    def dragMoveEvent(self, e) -> None:  # type: ignore[override]
        if not e.mimeData().hasFormat(_MIME):
            return
        e.acceptProposedAction()
        cards = sorted(self.movable_cards(), key=lambda c: c.y())
        idx = self._target_index(e.position().toPoint().y())
        if cards:
            self._indicator_y = cards[idx].y() - 3 if idx < len(cards) else cards[-1].y() + cards[-1].height() + 3
        self.update()

    def dragLeaveEvent(self, e) -> None:  # type: ignore[override]
        self._indicator_y = None
        self.update()

    def dropEvent(self, e) -> None:  # type: ignore[override]
        key = bytes(e.mimeData().data(_MIME)).decode()
        idx = self._target_index(e.position().toPoint().y())
        self._indicator_y = None
        self.update()
        e.acceptProposedAction()
        self.dropped.emit(key, idx)

    def paintEvent(self, e) -> None:  # type: ignore[override]
        super().paintEvent(e)
        if self._indicator_y is None:
            return
        p = QPainter(self)
        pen = QPen(themeColor())
        pen.setWidth(2)
        p.setPen(pen)
        p.drawLine(6, self._indicator_y, self.width() - 10, self._indicator_y)


class TaskListPanel(QWidget):
    """Left column of the home page."""

    def __init__(
        self,
        *,
        on_select: Callable[[str], None],
        on_check: Callable[[str, bool], None],
        on_move: Callable[[str, int], None],
        on_all: Callable[[bool], None],
        on_start_or_stop: Callable[[], None],
        on_dry_run: Callable[[], None],
        post_action_options: list[str],
        on_post_action: Callable[[str], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setMinimumWidth(300)
        self.setMaximumWidth(420)
        self._on_select = on_select
        self._on_check = on_check
        self.cards: dict[str, TaskCard] = {}
        self._selected = ""

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 0, 18)
        root.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(6)
        self.lbl_title = SubtitleLabel("任务", self)
        self.lbl_count = CaptionLabel("", self)
        self.lbl_count.setTextColor(QColor(130, 130, 130), QColor(150, 150, 150))
        self.btn_all = TransparentPushButton("全选", self)
        self.btn_none = TransparentPushButton("清空", self)
        self.btn_all.clicked.connect(lambda: on_all(True))
        self.btn_none.clicked.connect(lambda: on_all(False))
        head.addWidget(self.lbl_title)
        head.addWidget(self.lbl_count, 0, Qt.AlignmentFlag.AlignBottom)
        head.addStretch(1)
        head.addWidget(self.btn_all)
        head.addWidget(self.btn_none)
        root.addLayout(head)

        self.scroll = SingleDirectionScrollArea(self, orient=Qt.Orientation.Vertical)
        self.scroll.setWidgetResizable(True)
        self.scroll.setStyleSheet("QScrollArea{background: transparent; border: none;}")
        self.host = _DropHost()
        self.host.setStyleSheet("background: transparent;")
        self.host.dropped.connect(on_move)
        self.scroll.setWidget(self.host)
        root.addWidget(self.scroll, 1)

        self.run_box = SimpleCardWidget(self)
        rb = QVBoxLayout(self.run_box)
        rb.setContentsMargins(14, 12, 14, 14)
        rb.setSpacing(10)
        row = QHBoxLayout()
        row.addWidget(BodyLabel("完成后", self.run_box))
        self.cb_post = ComboBox(self.run_box)
        self.cb_post.addItems(post_action_options)
        self.cb_post.currentTextChanged.connect(on_post_action)
        row.addWidget(self.cb_post, 1)
        rb.addLayout(row)
        btns = QHBoxLayout()
        btns.setSpacing(8)
        self.btn_start = PrimaryPushButton("开始", self.run_box)
        self.btn_start.setFixedHeight(44)
        f = self.btn_start.font()
        f.setPixelSize(16)
        self.btn_start.setFont(f)
        self.btn_start.clicked.connect(on_start_or_stop)
        self.btn_dry = PushButton("只读演练", self.run_box)
        self.btn_dry.setFixedHeight(44)
        self.btn_dry.setToolTip("只识别画面、写日志，不点击游戏")
        self.btn_dry.clicked.connect(on_dry_run)
        btns.addWidget(self.btn_start, 1)
        btns.addWidget(self.btn_dry)
        rb.addLayout(btns)
        root.addWidget(self.run_box)

    def rebuild(self, order: list[str], titles: dict[str, str], checked: dict[str, bool]) -> None:
        for c in list(self.cards.values()):
            self.host.lay.removeWidget(c)
            c.deleteLater()
        self.cards.clear()
        while self.host.lay.count():
            self.host.lay.takeAt(0)
        for key in order:
            card = TaskCard(key, titles[key], locked=(key == "guard"), parent=self.host)
            card.set_checked(bool(checked.get(key, False)))
            card.checkToggled.connect(self._on_check)
            card.selected.connect(self._on_select)
            card.set_selected(key == self._selected)
            self.cards[key] = card
            self.host.lay.addWidget(card)
        self.host.lay.addStretch(1)

    def select(self, key: str) -> None:
        self._selected = key
        for k, c in self.cards.items():
            c.set_selected(k == key)

    def set_counts(self, enabled: int, total: int) -> None:
        self.lbl_count.setText(f"{enabled} / {total}")

    def set_running(self, running: bool, *, dark: bool | None = None) -> None:
        """Lock task editing while a run is going; the start button becomes a red stop button."""
        for c in self.cards.values():
            c.check.setEnabled(not running)
            c.setProperty("ct_locked", running)
        self.host.setAcceptDrops(not running)
        for w in (self.btn_all, self.btn_none, self.cb_post, self.btn_dry):
            w.setEnabled(not running)
        self.btn_start.setText("停止" if running else "开始")
        # Through the library's custom-qss hook: a plain setStyleSheet() would wipe the button's own
        # style when cleared, and a theme switch during the run would wipe the red.
        red = (
            f"PrimaryPushButton{{background:{ft.STOP_RED};border:1px solid #A32317;color:white;}}"
            "PrimaryPushButton:hover{background:#B02718;}"
        ) if running else ""
        setCustomStyleSheet(self.btn_start, red, red)
