from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from cherrytale_auto.ui.daily_task_panels import POST_ACTION_LABELS
from cherrytale_auto.ui.theme import DARK_TOKENS, ThemeTokens, codex_icon, codex_pixmap
from cherrytale_auto.ui.widgets import (
    CodexSwitch,
    ScrollContentWidget,
    SearchPillInput,
    StatusStripCard,
)


class SchedulerPage(QWidget):
    """BAAS scheduler-list.png task scheduler: Search + Unified Rounded Task Table + Inline Accordion."""

    def __init__(
        self,
        app_state: Any,
        *,
        on_start_or_stop: Callable[[], None],
        on_open_report: Callable[[], None],
        tokens: ThemeTokens = DARK_TOKENS,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._app = app_state
        self._tokens = tokens
        self._expanded_key: str | None = None
        self._filter_query = ""
        self._is_running = False

        root = QVBoxLayout(self)
        root.setContentsMargins(30, 24, 30, 24)
        root.setSpacing(14)

        # 1. Header Row
        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        self.lbl_title = QLabel("任务调度", self)
        hdr.addWidget(self.lbl_title)
        self.lbl_subtitle = QLabel("按顺序自动执行已启用的日常与推图模块", self)
        hdr.addWidget(self.lbl_subtitle)
        hdr.addStretch(1)

        self.cb_post = QComboBox(self)
        self.cb_post.setFixedWidth(215)
        self.cb_post.addItems(list(POST_ACTION_LABELS.keys()))
        cur_post = str(self._app.var_post_action.get())
        if cur_post in POST_ACTION_LABELS:
            self.cb_post.setCurrentText(cur_post)
        self.cb_post.currentTextChanged.connect(self._app.var_post_action.set)
        hdr.addWidget(self.cb_post)

        self.btn_run = QPushButton("启动", self)
        self.btn_run.setObjectName("CtaStartBtn")
        self.btn_run.setIconSize(QSize(13, 13))
        self.btn_run.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_run.clicked.connect(on_start_or_stop)
        hdr.addWidget(self.btn_run)
        root.addLayout(hdr)

        # 2. Running / Upcoming Status Strip
        self.status_strip = StatusStripCard(on_open_report=on_open_report, tokens=tokens, parent=self)
        root.addWidget(self.status_strip)

        # 3. Search Pill + Reset Order Bar
        bar = QHBoxLayout()
        bar.setSpacing(10)
        self.search_input = SearchPillInput("搜索日常或推图任务...", tokens=tokens, parent=self)
        self.search_input.textChanged.connect(self._on_filter_changed)
        bar.addWidget(self.search_input, 1)

        self.btn_reset_order = QPushButton("恢复默认顺序", self)
        self.btn_reset_order.setObjectName("GhostBtn")
        self.btn_reset_order.setIconSize(QSize(14, 14))
        self.btn_reset_order.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_reset_order.clicked.connect(self._app.reset_task_order)
        bar.addWidget(self.btn_reset_order)
        root.addLayout(bar)

        # 4. Unified Rounded Task List Card inside ScrollArea
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self.scroll_host = ScrollContentWidget(scroll)
        sh_lay = QVBoxLayout(self.scroll_host)
        sh_lay.setSizeConstraint(QVBoxLayout.SizeConstraint.SetMinimumSize)
        sh_lay.setContentsMargins(0, 0, 2, 4)
        sh_lay.setSpacing(0)

        self.table_card = QFrame(self.scroll_host)
        self.table_card.setObjectName("CodexCard")
        tc_lay = QVBoxLayout(self.table_card)
        tc_lay.setSizeConstraint(QVBoxLayout.SizeConstraint.SetMinimumSize)
        tc_lay.setContentsMargins(0, 0, 0, 4)
        tc_lay.setSpacing(0)

        # Sub-header: icon + "6 / 9 已启用" ... "全部启用" | "全部关闭"
        sub_hdr = QWidget(self.table_card)
        sub_hdr.setFixedHeight(40)
        sub_lay = QHBoxLayout(sub_hdr)
        sub_lay.setContentsMargins(18, 0, 14, 0)
        sub_lay.setSpacing(8)

        self._sub_icon = QLabel(sub_hdr)
        self._sub_icon.setFixedSize(15, 15)
        sub_lay.addWidget(self._sub_icon)

        self.lbl_count = QLabel("0 / 9", sub_hdr)
        sub_lay.addWidget(self.lbl_count)
        sub_lay.addStretch(1)

        self.btn_enable_all = QPushButton("全部启用", sub_hdr)
        self.btn_enable_all.setObjectName("SubtleTextBtn")
        self.btn_enable_all.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_enable_all.clicked.connect(lambda: self._set_all(True))
        sub_lay.addWidget(self.btn_enable_all)

        self.btn_disable_all = QPushButton("清空", sub_hdr)
        self.btn_disable_all.setObjectName("SubtleTextBtn")
        self.btn_disable_all.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_disable_all.clicked.connect(lambda: self._set_all(False))
        sub_lay.addWidget(self.btn_disable_all)

        tc_lay.addWidget(sub_hdr)

        top_line = QFrame(self.table_card)
        top_line.setObjectName("Hairline")
        tc_lay.addWidget(top_line)

        self.rows_host = QWidget(self.table_card)
        self.rows_layout = QVBoxLayout(self.rows_host)
        self.rows_layout.setSizeConstraint(QVBoxLayout.SizeConstraint.SetMinimumSize)
        self.rows_layout.setContentsMargins(0, 0, 0, 0)
        self.rows_layout.setSpacing(0)
        tc_lay.addWidget(self.rows_host)

        sh_lay.addWidget(self.table_card)
        sh_lay.addStretch(1)
        scroll.setWidget(self.scroll_host)
        root.addWidget(scroll, 1)

        self.set_tokens(tokens)
        self.rebuild_rows()

    def _on_filter_changed(self, text: str) -> None:
        self._filter_query = text.strip().lower()
        self.rebuild_rows()

    def _set_all(self, enabled: bool) -> None:
        self._app.set_all_tasks(enabled)
        self.rebuild_rows()

    def open_task_editor(self, key: str, *, toggle: bool = False) -> None:
        if toggle and self._expanded_key == key:
            self._expanded_key = None
        else:
            self._expanded_key = key
        self.rebuild_rows()

    def update_summaries_only(self) -> None:
        self._update_counter()
        if hasattr(self, "_row_sub_labels"):
            for k, (sub_lbl, pill_lbl) in self._row_sub_labels.items():
                desc, pill = self._app.daily_ui.summary_for(k, self._app)
                sub_lbl.setText(desc)
                pill_lbl.setText(pill)

    def _update_counter(self) -> None:
        selectable = [k for k in self._app._task_order if k != "guard"]
        enabled_cnt = sum(1 for k in selectable if self._app._task_meta(k)[1].get())
        self.lbl_count.setText(f"{enabled_cnt} / {len(selectable)} 已启用")

    def rebuild_rows(self) -> None:
        while self.rows_layout.count():
            item = self.rows_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

        self._row_sub_labels: dict[str, tuple[QLabel, QLabel]] = {}
        self._update_counter()
        t = self._tokens

        visible_idx = 0
        for idx, key in enumerate(self._app._task_order):
            title, var_box, locked = self._app._task_meta(key)
            desc, badge = self._app.daily_ui.summary_for(key, self._app)
            if self._filter_query and self._filter_query not in f"{title} {desc} {badge}".lower():
                continue

            if visible_idx > 0:
                sep = QFrame(self.rows_host)
                sep.setObjectName("Hairline")
                self.rows_layout.addWidget(sep)
            visible_idx += 1

            row_w = QWidget(self.rows_host)
            row_w.setMinimumHeight(54)
            row_lay = QHBoxLayout(row_w)
            row_lay.setContentsMargins(18, 11, 16, 11)
            row_lay.setSpacing(10)

            # Left: Task title + live 1-line summary
            txt_col = QVBoxLayout()
            txt_col.setContentsMargins(0, 0, 0, 0)
            txt_col.setSpacing(2)

            lbl_t = QLabel(title, row_w)
            status = self._app._task_status.get(key, "idle")
            t_color = t.accent if status == "running" else t.text_primary
            lbl_t.setStyleSheet(f"font-size: 13.5px; font-weight: 600; color: {t_color};")
            txt_col.addWidget(lbl_t)

            lbl_d = QLabel(desc, row_w)
            lbl_d.setStyleSheet(f"font-size: 12px; color: {t.text_muted};")
            txt_col.addWidget(lbl_d)
            row_lay.addLayout(txt_col, 1)

            # Right: Reorder arrows + Summary Pill + Gear Button + Animated CodexSwitch
            if not locked:
                btn_up = QPushButton(row_w)
                btn_up.setObjectName("IconToolBtn")
                btn_up.setFixedSize(26, 26)
                btn_up.setIconSize(QSize(14, 14))
                btn_up.setIcon(codex_icon("chevron_up", t.text_muted, 14))
                btn_up.setToolTip("上移执行顺序")
                btn_up.setEnabled(idx > 0)
                btn_up.clicked.connect(lambda _=False, k=key: self._app.move_task_by_key(k, -1))
                row_lay.addWidget(btn_up)

                btn_dn = QPushButton(row_w)
                btn_dn.setObjectName("IconToolBtn")
                btn_dn.setFixedSize(26, 26)
                btn_dn.setIconSize(QSize(14, 14))
                btn_dn.setIcon(codex_icon("chevron_down", t.text_muted, 14))
                btn_dn.setToolTip("下移执行顺序")
                btn_dn.setEnabled(idx < len(self._app._task_order) - 2)
                btn_dn.clicked.connect(lambda _=False, k=key: self._app.move_task_by_key(k, 1))
                row_lay.addWidget(btn_dn)

            lbl_badge = QLabel(badge, row_w)
            badge_bg = t.success_soft if locked else t.surface_raised
            badge_fg = t.success if locked else t.text_muted
            lbl_badge.setStyleSheet(
                f"background-color: {badge_bg}; color: {badge_fg}; "
                f"border: 1px solid {t.border}; border-radius: 7px; "
                "padding: 3px 9px; font-size: 11.5px; font-weight: 500;"
            )
            row_lay.addWidget(lbl_badge)
            self._row_sub_labels[key] = (lbl_d, lbl_badge)

            is_open = self._expanded_key == key
            btn_gear = QPushButton(row_w)
            btn_gear.setObjectName("IconToolBtn")
            btn_gear.setProperty("active", "true" if is_open else "false")
            btn_gear.setFixedSize(30, 30)
            btn_gear.setIconSize(QSize(15, 15))
            btn_gear.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_gear.setToolTip("展开或收起此项参数配置")
            btn_gear.setIcon(
                codex_icon("settings", t.text_primary if is_open else t.text_muted, 15)
            )
            btn_gear.clicked.connect(lambda _=False, k=key: self.open_task_editor(k, toggle=True))
            row_lay.addWidget(btn_gear)

            sw = CodexSwitch(bool(var_box.get()), locked=locked, tokens=t, parent=row_w)
            if not locked:
                sw.toggled.connect(lambda val, b=var_box: self._on_row_toggled(b, val))
            row_lay.addWidget(sw)

            self.rows_layout.addWidget(row_w)

            # Inline smooth configuration drawer when active
            if is_open:
                drawer = QFrame(self.rows_host)
                drawer.setObjectName("RecessedPanel")
                d_lay = QVBoxLayout(drawer)
                d_lay.setContentsMargins(8, 2, 8, 6)
                editor = self._app.daily_ui.build_editor_widget(
                    key, self._app, tokens=t, parent=drawer
                )
                d_lay.addWidget(editor)
                drawer.setMinimumHeight(editor.sizeHint().height() + 12)
                self.rows_layout.addWidget(drawer)

        self.rows_layout.activate()
        self.rows_host.updateGeometry()
        self.table_card.updateGeometry()
        self.scroll_host.updateGeometry()

    def _on_row_toggled(self, box: Any, val: bool) -> None:
        box.set(val)
        self._update_counter()
        self._app.refresh_status_strips()

    def set_running_state(self, running: bool) -> None:
        self._is_running = running
        if running:
            self.btn_run.setObjectName("CtaStopBtn")
            self.btn_run.setText("停止")
            self.btn_run.setIcon(codex_icon("stop", "#FFFFFF", 12))
        else:
            self.btn_run.setObjectName("CtaStartBtn")
            self.btn_run.setText("启动")
            self.btn_run.setIcon(codex_icon("play", self._tokens.cta_fg, 12))
        self.btn_run.style().unpolish(self.btn_run)
        self.btn_run.style().polish(self.btn_run)

    def set_tokens(self, tokens: ThemeTokens) -> None:
        self._tokens = tokens
        self.lbl_title.setStyleSheet(
            f"font-size: 21px; font-weight: 700; color: {tokens.text_primary};"
        )
        self.lbl_subtitle.setStyleSheet(f"font-size: 12.5px; color: {tokens.text_muted};")
        self.set_running_state(self._is_running)
        self.status_strip.set_tokens(tokens)
        self.search_input.set_tokens(tokens)
        self.btn_reset_order.setIcon(codex_icon("refresh", tokens.text_secondary, 14))
        self._sub_icon.setPixmap(codex_pixmap("sliders", tokens.text_muted, 14))
        self.lbl_count.setStyleSheet(
            f"font-size: 12.5px; font-weight: 600; color: {tokens.text_secondary};"
        )
        self.rebuild_rows()
