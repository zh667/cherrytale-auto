"""Home page, middle column: the settings of the selected task as BAAS-style expandable cards.

Every control writes straight into the existing `ValueBox`es (`app.var_*`, `app.daily_ui.var_*`),
so `_parse_config()` / `build_*_config()` and the settings file are unchanged. The option texts are
the ones the old editors used; the parsers match on them.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget
from qfluentwidgets import (
    BodyLabel,
    CaptionLabel,
    ComboBox,
    DoubleSpinBox,
    ExpandGroupSettingCard,
    FlowLayout,
    FluentIcon,
    LineEdit,
    PillPushButton,
    PushButton,
    SpinBox,
    SwitchButton,
)
from qfluentwidgets.components.settings.expand_setting_card import GroupSeparator

from cherrytale_auto.domain.daily_models import ELEMENT_TOWER_TYPES, ROLE_MATERIAL_TYPES
from cherrytale_auto.ui.daily_task_panels import TOWER_STRAT_OPTS
from cherrytale_auto.ui.fit import FitComboBox, fit_line_edit
from cherrytale_auto.ui.daily_task_panels import (
    ADVENT_STRAT_OPTS,
    CRUSADE_INCOMP_OPTS,
    CRUSADE_PART_OPTS,
    CRUSADE_START_OPTS,
    CRUSADE_STRAT_OPTS,
    CRUSADE_TEAM_OPTS,
    RELIC_ELEMENTS,
    ValueBox,
    is_push_only_text,
    is_sweep_from_start_text,
)

MAT_STRAT_OPTS = ["一键扫荡已三星关卡（极速零损耗）", "打能打过的最高难度优先（未三星看条件手打）"]
TEAM_COND_OPTS = ["一键组队（战力优先 + 按条件配队）", "玩家自选阵容（保留当前编队）"]
RELIC_STRAT_OPTS = ["一键扫荡已三星关卡", "打能打过的最高难度优先（未三星手打）"]
RELIC_TICKET_OPTS = ["安全跳过并标明原因（推荐）", "自动转进图手打完成次数"]
YIMO_TEAM_OPTS = ["一键组队（默认最高战力）", "玩家自选阵容（保留当前编队）"]
ARENA_FB_OPTS = ["挑全场最低战力打完日常次数（最优收益）", "直接安全跳过（保竞技场连胜）"]

TASK_SUBTITLES: dict[str, str] = {
    "wakeup": "从登录页、公告或大厅自动进到要做的玩法",
    "banquet_idle": "每天两顿免费体力 + 挂机收益",
    "material": "0 体力，免扫荡券",
    "relic": "消耗体力",
    "advent_events": "消耗体力 · 四周年等限时活动",
    "arena": "炼成阵 / 竞技场 / 天命对决 / 荣耀之巅",
    "crusade": "推图与补三星",
    "universal_stages": "在「关卡」页挑关卡加进来",
    "awards": "全部免费档，不花钻石",
    "chests": "章节右下角 6★ / 12★ / 18★",
    "guard": "永久生效，不能关",
}


class SettingRow(QWidget):
    """Title and control on one line, the description wrapped underneath at full width.

    When the row is too narrow for the title next to the control (small window, large scaling),
    the control moves onto its own line under the description. Wide controls always sit there."""

    MIN_TITLE_W = 120
    _MARGINS = (20, 10, 16, 10)

    def __init__(self, title: str, content: str, widget: QWidget, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.widget = widget
        self._always_below = self._preferred_width(widget) >= 260
        self._below: bool | None = None
        v = QVBoxLayout(self)
        v.setContentsMargins(*self._MARGINS)
        v.setSpacing(3)
        self.top = QHBoxLayout()
        self.top.setSpacing(12)
        self.titleLabel = BodyLabel(title, self)
        self.titleLabel.setWordWrap(True)
        self.top.addWidget(self.titleLabel, 1)
        v.addLayout(self.top)
        self.contentLabel = CaptionLabel(content, self)
        self.contentLabel.setWordWrap(True)
        self.contentLabel.setTextColor(QColor(118, 118, 118), QColor(165, 165, 165))
        self.contentLabel.setVisible(bool(content))
        v.addWidget(self.contentLabel)
        self.bottom = QVBoxLayout()
        self.bottom.setContentsMargins(0, 4, 0, 0)
        v.addLayout(self.bottom)
        widget.setParent(self)
        self._place(self._always_below)

    @staticmethod
    def _preferred_width(w: QWidget) -> int:
        pref = w.property("fit_pref_width")
        if isinstance(pref, int):
            return pref
        return w.sizeHint().expandedTo(w.minimumSize()).boundedTo(w.maximumSize()).width()

    def wants_below(self, width: int) -> bool:
        if self._always_below:
            return True
        side = self._MARGINS[0] + self._MARGINS[2] + self.top.spacing()
        return width - side - self._preferred_width(self.widget) < self.MIN_TITLE_W

    def fit(self, width: int) -> None:
        """Pick the layout for this width (called by the card before it measures the rows)."""
        self._place(self.wants_below(width))

    def _place(self, below: bool) -> None:
        if below == self._below:
            return
        self._below = below
        self.top.removeWidget(self.widget)
        self.bottom.removeWidget(self.widget)
        if below and self.widget.sizePolicy().horizontalPolicy() == QSizePolicy.Policy.Expanding:
            self.bottom.addWidget(self.widget)  # text boxes take the whole row (up to their maximum)
        elif below:
            # its preferred width, or the row width when narrower (the combo box then shrinks)
            self.bottom.addWidget(self.widget, 0, Qt.AlignmentFlag.AlignLeft)
        else:
            self.top.addWidget(self.widget, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.bottom.setContentsMargins(0, 4 if below else 0, 0, 0)


# Header space right of the description: the expand arrow and the card's right padding.
HEADER_RIGHT_RESERVE = 64


class RowCard(ExpandGroupSettingCard):
    """Expandable card whose rows wrap to the card width and can be hidden."""

    def __init__(self, icon: Any, title: str, content: str, parent: QWidget | None = None) -> None:
        super().__init__(icon, title, content, parent)
        self._header_text = content
        self._seps: dict[int, QWidget] = {}
        self._last_w = -1

    def add_row(self, title: str, content: str, widget: QWidget, stretch: int = 0) -> QWidget:  # noqa: ARG002
        row = SettingRow(title, content, widget)
        self._add(row)
        return row

    def add_block(self, widget: QWidget) -> QWidget:
        self._add(widget)
        return widget

    def _add(self, widget: QWidget) -> None:
        if self.widgets:
            sep = GroupSeparator(self.view)
            self.viewLayout.addWidget(sep)
            self._seps[id(widget)] = sep
        widget.setParent(self.view)
        self.widgets.append(widget)
        self.viewLayout.addWidget(widget)
        self._adjustViewSize()

    def set_row_visible(self, row: QWidget, visible: bool) -> None:
        row.setVisible(visible)
        self._sync_separators()
        self._adjustViewSize()

    def _sync_separators(self) -> None:
        first = True
        for w in self.widgets:
            sep = self._seps.get(id(w))
            shown = not w.isHidden()
            if sep is not None:
                sep.setVisible(shown and not first)
            if shown:
                first = False

    def _view_height(self) -> int:
        width = max(self.view.width() if self.view.width() > 100 else self.width() - 2, 200)
        h = 0
        for w in self.widgets:
            if w.isHidden():
                continue
            if isinstance(w, SettingRow):
                w.fit(width)
            h += w.heightForWidth(width) if w.hasHeightForWidth() else w.sizeHint().height()
            sep = self._seps.get(id(w))
            if sep is not None and not sep.isHidden():
                h += sep.maximumHeight()  # fixed 3 px; its sizeHint() is invalid (-1)
        return h

    def _adjustViewSize(self) -> None:  # type: ignore[override]
        h = self._view_height()
        # The view sits above a spacer of the same height inside the card's scroll widget; pin it,
        # or the layout squeezes it to its minimum and wrapped descriptions get clipped.
        self.view.setFixedHeight(h)
        self.spaceWidget.setFixedHeight(h)
        if self.isExpand:
            self.setFixedHeight(self.card.height() + h)

    def _onExpandValueChanged(self) -> None:  # type: ignore[override]
        top = self.viewportMargins().top()
        self.setFixedHeight(max(top + self._view_height() - self.verticalScrollBar().value(), top))

    def resizeEvent(self, e) -> None:  # type: ignore[override]
        super().resizeEvent(e)
        if self.width() != self._last_w:
            self._last_w = self.width()
            self._adjustViewSize()
        self._fit_header()

    def _fit_header(self) -> None:
        """The one-line description under the card title: as much as the header has room for,
        … and a tooltip when cut (2026-12-13: it ran under the expand arrow at 1180 wide)."""
        lbl = getattr(self.card, "contentLabel", None)
        if not isinstance(lbl, QLabel) or not self._header_text:
            return
        room = self.card.width() - lbl.mapTo(self.card, QPoint(0, 0)).x() - HEADER_RIGHT_RESERVE
        shown = lbl.fontMetrics().elidedText(self._header_text, Qt.TextElideMode.ElideRight, max(room, 40))
        if lbl.text() != shown:
            lbl.setText(shown)
        lbl.setToolTip("" if shown == self._header_text else self._header_text)


# Controls bound to ValueBoxes --------------------------------------------------------------
def switch(box: ValueBox, parent: QWidget | None = None, *, locked: bool = False) -> SwitchButton:
    sw = SwitchButton(parent)
    sw.setOnText("开")
    sw.setOffText("关")
    sw.setChecked(bool(box.get()))
    if locked:
        sw.setChecked(True)
        sw.setEnabled(False)
    else:
        sw.checkedChanged.connect(box.set)
    return sw


def combo(box: ValueBox, options: list[str], parent: QWidget | None = None) -> ComboBox:
    cb = FitComboBox(parent)
    cb.addItems(options)
    cur = str(box.get())
    if cur in options:
        cb.setCurrentText(cur)
    else:
        box.set(cb.currentText())
    cb.currentTextChanged.connect(box.set)
    return cb


def spin(box: ValueBox, low: int, high: int, suffix: str = "", parent: QWidget | None = None, *, as_str: bool = False) -> SpinBox:
    sp = SpinBox(parent)
    sp.setRange(low, high)
    if suffix:
        sp.setSuffix(suffix)
    try:
        sp.setValue(int(float(str(box.get() or 0))))
    except ValueError:
        sp.setValue(low)
    sp.setFixedWidth(140)
    sp.valueChanged.connect((lambda v: box.set(str(v))) if as_str else box.set)
    return sp


def text(box: ValueBox, placeholder: str = "", parent: QWidget | None = None, width: int = 320) -> LineEdit:
    ed = LineEdit(parent)
    ed.setText(str(box.get()))
    ed.setPlaceholderText(placeholder)
    ed.setClearButtonEnabled(True)
    fit_line_edit(ed, pref=width)
    ed.textChanged.connect(box.set)
    return ed


def dspin(box: ValueBox, low: float, high: float, step: float, suffix: str, parent: QWidget | None = None) -> DoubleSpinBox:
    sp = DoubleSpinBox(parent)
    sp.setRange(low, high)
    sp.setSingleStep(step)
    sp.setDecimals(1)
    sp.setSuffix(suffix)
    try:
        sp.setValue(float(str(box.get() or low)))
    except ValueError:
        sp.setValue(low)
    sp.setFixedWidth(150)
    sp.valueChanged.connect(lambda v: box.set(f"{v:g}"))
    return sp


def chips(options: list[tuple[str, str]], boxes: dict[str, ValueBox], parent: QWidget | None = None) -> QWidget:
    """Toggle pills: option key -> its ValueBox (bool)."""
    host = QWidget(parent)
    flow = FlowLayout(host, needAni=False)
    flow.setContentsMargins(20, 12, 16, 14)
    flow.setHorizontalSpacing(8)
    flow.setVerticalSpacing(8)
    for key, label in options:
        b = PillPushButton(label, host)
        b.setCheckable(True)
        b.setChecked(bool(boxes[key].get()))
        b.toggled.connect(boxes[key].set)
        flow.addWidget(b)
    return host


def _expanded(card: RowCard, on: bool) -> RowCard:
    """Open a card without the opening animation (used when a page is built)."""
    if on:
        card.setExpand(True)
        card.expandAni.stop()
        card.verticalScrollBar().setValue(0)
        card._adjustViewSize()
        btn = card.card.expandButton
        btn.rotateAni.stop()
        btn.setAngle(180)
    return card


# One builder per task ------------------------------------------------------------------------
def build_task_settings(key: str, app: Any, parent: QWidget | None = None) -> QWidget:
    host = QWidget(parent)
    lay = QVBoxLayout(host)
    lay.setContentsMargins(0, 0, 6, 0)
    lay.setSpacing(8)
    builder: Callable[[Any, QWidget], list[tuple[RowCard, bool]]] = _BUILDERS[key]
    for card, open_ in builder(app, host):
        lay.addWidget(_expanded(card, open_))
    extra = getattr(host, "_extra", None)
    if extra is not None:
        lay.addWidget(extra, 0, Qt.AlignmentFlag.AlignLeft)
    lay.addStretch(1)
    return host


def _wakeup(app: Any, p: QWidget) -> list[tuple[RowCard, bool]]:
    c = RowCard(FluentIcon.POWER_BUTTON, "自动唤醒", "从登录页、公告弹窗或大厅自动导航至目标玩法", p)
    c.add_row("自动唤醒并关闭非消费弹窗", "处于标题页、公告或主界面大厅时，自动安全关闭公告并导航进入目标模块。", switch(app.var_enable_wakeup))
    return [(c, True)]


def _banquet(app: Any, p: QWidget) -> list[tuple[RowCard, bool]]:
    du = app.daily_ui
    c1 = RowCard(FluentIcon.CAFE, "宴席", "每日 06:10~13:59 与 14:00~06:00 免费独享 120 体力", p)
    sw_eat = switch(du.var_eat_banquet)
    sw_inv = switch(du.var_banquet_diamond_invite)
    c1.add_row("宴席免费体力餐", "0 钻石消耗。", sw_eat)
    row_inv = c1.add_row("宴席「一键邀请好友」（花钻石）", "每顿把 4 个好友位坐满：花 31 钻，体力 120→168（好友不够时人少花得少）。默认关闭。", sw_inv)

    def _sync(eat_on: bool) -> None:
        if not eat_on and sw_inv.isChecked():
            sw_inv.setChecked(False)
        c1.set_row_visible(row_inv, eat_on)

    sw_eat.checkedChanged.connect(_sync)
    _sync(sw_eat.isChecked())
    c2 = RowCard(FluentIcon.HISTORY, "挂机收益", "锻炼草人 · 航迹船舱 · 荣耀宝珠", p)
    c2.add_row("锻炼草人挂机经验", "零消耗一键收取草人累积的角色经验值。", switch(du.var_claim_training))
    c2.add_row("辉煌航迹船舱物资 & 荣耀之巅宝珠", "顺手收取船舱 24h 搜集物资与荣耀之巅每小时挂机宝珠宝箱。", switch(du.var_claim_grandline_supply))
    return [(c1, True), (c2, True)]


def _material(app: Any, p: QWidget) -> list[tuple[RowCard, bool]]:
    du = app.daily_ui
    c1 = RowCard(FluentIcon.BOOK_SHELF, "素材类型", "角色素材关：0 体力且免扫荡券", p)
    c1.add_block(chips([(m, m.replace("挑战", "")) for m in ROLE_MATERIAL_TYPES], du.material_vars))
    c0 = RowCard(FluentIcon.TILES, "元素试炼", "六座元素试炼塔，和角色素材共用每天 10 次，先打塔", p)
    c0.add_block(chips([(t, t.replace("之元素试炼塔", "塔")) for t in ELEMENT_TOWER_TYPES], du.tower_vars))
    c0.add_row("怎么打", "推图从还没通关的一关打起，打赢就下一关；扫荡要先有三星关。", combo(du.var_tower_strategy, TOWER_STRAT_OPTS))
    c0.add_row("每座塔次数", "设为 0 表示打到今天的次数用完为止。", spin(du.var_tower_count, 0, 10, " 次"))
    c2 = RowCard(FluentIcon.SPEED_HIGH, "怎么刷", "扫荡还是手打、刷几次", p)
    cb = combo(du.var_mat_strategy, MAT_STRAT_OPTS)
    c2.add_row("刷取策略", "已三星直接扫荡，或挑战能打过的最高难度（未三星自动看条件配队手打）。", cb)
    c2.add_row("每种刷取次数", "设为 0 表示刷完该素材今日全部剩余免费次数。", spin(du.var_mat_count, 0, 99, " 次"))
    row_team = c2.add_row("手打时出战编队", "仅在手打推进未三星难度时生效；纯扫荡模式无需编队。", combo(du.var_mat_team, TEAM_COND_OPTS))
    cb.currentTextChanged.connect(lambda t: c2.set_row_visible(row_team, "最高难度" in t))
    c2.set_row_visible(row_team, "最高难度" in cb.currentText())
    return [(c0, True), (c1, True), (c2, True)]


def _relic(app: Any, p: QWidget) -> list[tuple[RowCard, bool]]:
    du = app.daily_ui
    c1 = RowCard(FluentIcon.GLOBE, "遗迹", "属性与伤害类型组合", p)
    c1.add_block(chips([(el, f"{el}属性") for el in RELIC_ELEMENTS], du.relic_elem_vars))
    c1.add_block(chips([("phys", "物理遗迹"), ("magic", "魔法遗迹")], {"phys": du.var_relic_phys, "magic": du.var_relic_magic}))
    c2 = RowCard(FluentIcon.SPEED_HIGH, "怎么刷", "扫荡、次数、扫荡券不够时", p)
    cb_strat = combo(du.var_relic_strategy, RELIC_STRAT_OPTS)
    cb_ticket = combo(du.var_relic_no_ticket, RELIC_TICKET_OPTS)
    c2.add_row("刷取策略", "优先一键扫荡已三星最高层，或进图手打最高可通关难度。", cb_strat)
    c2.add_row("每处刷取次数", "设为 0 表示按顺序刷至体力耗尽自动安全停机。", spin(du.var_relic_count, 0, 99, " 次"))
    row_ticket = c2.add_row("扫荡券不足时", "仅在一键扫荡模式下生效；手打最高难度不消耗扫荡券。", cb_ticket)
    row_team = c2.add_row("手打时出战编队", "需要进图手打时采用的配队基准。", combo(du.var_relic_team, TEAM_COND_OPTS))

    def _sync(_: object = None) -> None:
        is_sweep = "一键扫荡" in cb_strat.currentText()
        c2.set_row_visible(row_ticket, is_sweep)
        c2.set_row_visible(row_team, (not is_sweep) or ("转" in cb_ticket.currentText()))

    cb_strat.currentTextChanged.connect(_sync)
    cb_ticket.currentTextChanged.connect(_sync)
    _sync()
    return [(c1, True), (c2, True)]


def _advent(app: Any, p: QWidget) -> list[tuple[RowCard, bool]]:
    du = app.daily_ui
    c = RowCard(FluentIcon.CALENDAR, "期间活动", "降临 → 期间活动里的限时活动，一个个推过去", p)
    c.add_row(
        "过关策略",
        "跟主线讨伐的设置：用「主线讨伐」的过关策略和「结算未满三星时」。没有星级的活动（纪念塔）打通就算完。",
        combo(du.var_adv_strategy, ADVENT_STRAT_OPTS),
    )
    c.add_row("同一关连输几次就换下一个活动", "战力不够时不死磕。", spin(du.var_adv_max_defeats, 1, 10, " 次"))
    c.add_row("新出现的活动默认打", "关掉后，新活动要在「活动」页手动打开才会打。", switch(du.var_adv_new_on))
    btn = PushButton(FluentIcon.CALENDAR, "打开活动页（逐个开关、改打法）", p)
    btn.clicked.connect(lambda: app.switch_tab("events"))
    p._extra = btn  # type: ignore[attr-defined]
    return [(c, True)]


def _arena(app: Any, p: QWidget) -> list[tuple[RowCard, bool]]:
    du = app.daily_ui
    c1 = RowCard(FluentIcon.GAME, "失控炼成阵", "每日 01:00~23:00 免费挑战 5 次，顺手领取全服讨伐宝箱", p)
    sw_yimo = switch(du.var_arena_yimo)
    c1.add_row("失控炼成阵", "", sw_yimo)
    row_yt = c1.add_row("炼成阵出战阵容", "默认点击一键组队上阵最高战力，也可保留玩家自选阵容。", combo(du.var_yimo_team, YIMO_TEAM_OPTS))
    c2 = RowCard(FluentIcon.PEOPLE, "竞技场 · 天命对决", "只挑低战力对手", p)
    sw_pvp = switch(du.var_arena_pvp)
    sw_wd = switch(du.var_arena_wudou)
    c2.add_row("竞技场（只挑低战力对手）", "对比我方与对手战力，优先挑全场战力最低的对手。", sw_pvp)
    c2.add_row("天命对决（只挑低战力 · 自动翻牌）", "消耗每日免费次数，战后自动完成三选一翻牌与 10 秒冷却等待。", sw_wd)
    row_pt = c2.add_row("出战阵容", "默认先点一键组队上阵最高战力，也可保留玩家自选阵容。", combo(du.var_pvp_team, YIMO_TEAM_OPTS))
    row_ref = c2.add_row("免费刷新上限", "当前列表对手战力全高于我方时，最多等待冷却刷新几次。", spin(du.var_arena_max_refresh, 0, 15, " 次"))
    row_fb = c2.add_row("刷新后仍全比我方高时", "败场奖励与对手排名无关，挑最低战力打满日常次数收益最高。", combo(du.var_arena_all_stronger, ARENA_FB_OPTS))

    c3 = RowCard(FluentIcon.PEOPLE, "荣耀之巅", "三队对三队，每天免费 5 场，输了也发结算奖励", p)
    sw_gl = switch(du.var_arena_glory)
    c3.add_row("荣耀之巅（打完每日免费次数）", "一键组队补满三队后开始配对；从不点次数旁的「+」。", sw_gl)
    row_gs = c3.add_row("打开「跳过战斗演出」", "游戏自带的开关，打开后不播战斗动画、直接出结果（实测一场约 20 秒，不开约 2～4 分钟）。", switch(du.var_glory_skip))

    def _sync(_: object = None) -> None:
        c1.set_row_visible(row_yt, sw_yimo.isChecked())
        has_match = sw_pvp.isChecked() or sw_wd.isChecked()
        c2.set_row_visible(row_pt, has_match)
        c2.set_row_visible(row_ref, has_match)
        c2.set_row_visible(row_fb, has_match)
        c3.set_row_visible(row_gs, sw_gl.isChecked())

    for sw in (sw_yimo, sw_pvp, sw_wd, sw_gl):
        sw.checkedChanged.connect(_sync)
    _sync()
    return [(c1, True), (c2, True), (c3, True)]


def _crusade(app: Any, p: QWidget) -> list[tuple[RowCard, bool]]:
    c1 = RowCard(FluentIcon.FLAG, "推哪里", "部数、起点、终点", p)
    cb_part = combo(app.var_crusade_part, CRUSADE_PART_OPTS)
    cb_start = combo(app.var_sweep_mode, CRUSADE_START_OPTS)
    c1.add_row("讨伐部数", "第二部 1-1 需 Lv.40 解锁；未满级遇锁自动回第一部补星。", cb_part)
    c1.add_row("推图起点模式", "推进最新主线进度，或从 1-1 起逐章查漏补齐未满三星关卡。", cb_start)
    tgt = QWidget()
    tl = QHBoxLayout(tgt)
    tl.setContentsMargins(0, 0, 0, 0)
    tl.setSpacing(6)
    ed = LineEdit(tgt)
    ed.setText(str(app.var_target_area.get()))
    ed.setPlaceholderText("留空=不限，如 第一部 3-6")
    ed.setClearButtonEnabled(True)
    ed.setFixedWidth(180)
    ed.textChanged.connect(app.var_target_area.set)
    btn_pick = PushButton("章节索引", tgt)
    btn_pick.clicked.connect(lambda: app.switch_tab("catalog"))
    tl.addWidget(ed)
    tl.addWidget(btn_pick)
    c1.add_row("目标终点章节 / 区间", "通关指定章节后自动停机（支持区间，如 2-1~2-6）。", tgt)

    c2 = RowCard(FluentIcon.PEOPLE, "怎么打", "三星还是过关、编队", p)
    cb_strat = combo(app.var_clear_strategy, CRUSADE_STRAT_OPTS)
    cb_incomp = combo(app.var_incomplete_action, CRUSADE_INCOMP_OPTS)
    c2.add_row("过关策略", "选择「推图优先」时过关即继续，不检查星数；从头补星模式固定为三星优先。", cb_strat)
    row_incomp = c2.add_row("结算未满三星时", "仅在「三星优先」或「从头补星」下生效。", cb_incomp)
    c2.add_row("出战编队基准", "默认一键组队（战力优先），也可保留你当前在游戏内设好的固定阵容。", combo(app.var_team_build_mode, CRUSADE_TEAM_OPTS))
    row_auto = c2.add_row("按三星条件自动检查 / 补齐属性角色", "出战前通过 300 角色属性表预判场上阵容，已满足则零点击直接开战。", switch(app.var_auto_adjust_team))
    c2.add_row("跳过已满三星关卡 & 自动跳过剧情演出", "避免重复攻打已满三星旧关卡，并在剧情对话和战斗结算时自动快进。", switch(app.var_skip_three_star))

    c3 = RowCard(FluentIcon.STOP_WATCH, "什么时候停", "连输几次算打不过", p)
    c3.add_row("连续战败次数", "推图时达到次数就停机；从头补星时跳过这一关，去查下一个缺星的关。", spin(app.var_max_defeats, 1, 10, " 次", as_str=True))

    def _sync(_: object = None) -> None:
        sweep_all = is_sweep_from_start_text(cb_start.currentText())
        if sweep_all and is_push_only_text(cb_strat.currentText()):
            cb_strat.setCurrentIndex(0)
        cb_strat.setEnabled(not sweep_all)
        need = sweep_all or not is_push_only_text(cb_strat.currentText())
        c2.set_row_visible(row_incomp, need)
        c2.set_row_visible(row_auto, need)

    cb_start.currentTextChanged.connect(_sync)
    cb_strat.currentTextChanged.connect(_sync)
    _sync()
    return [(c1, True), (c2, True), (c3, False)]


def _universal(app: Any, p: QWidget) -> list[tuple[RowCard, bool]]:
    items = app._get_universal_queue_items()
    c = RowCard(FluentIcon.SCROLL, "刷取队列", f"已排入 {len(items)} 项", p)
    if not items:
        c.add_block(_note("还没有排入关卡。点下面的按钮去「关卡」页，搜索 7 大玩法的任意副本加进来。"))
    for it in items:
        c.add_row(it.summary_line(), "", QWidget())
    btn = PushButton(FluentIcon.ADD, "打开关卡页添加", p)
    btn.clicked.connect(lambda: app.switch_tab("selector"))
    p._extra = btn  # type: ignore[attr-defined]
    return [(c, True)]


def _awards(app: Any, p: QWidget) -> list[tuple[RowCard, bool]]:
    du = app.daily_ui
    c1 = RowCard(FluentIcon.MAIL, "任务与邮件", "日常周常 · 成就 · 邮件", p)
    c1.add_row("日常 / 周常任务与成就", "一键收取每日活跃度、周常宝箱与成就进度奖励。", switch(du.var_aw_missions))
    c1.add_row("信箱未读奖励邮件", "一键领取所有带附件奖励的系统与活动邮件。", switch(du.var_aw_mail))
    c2 = RowCard(FluentIcon.CALENDAR, "福利与礼包", "签到 · 登入活动 · 每日免费钻石", p)
    c2.add_row("福利签到与登入活动", "福利页亮角标的页签：15 日签到、7 日登入、期间登入、成长应援/冒险里程免费档。", switch(du.var_aw_welfare))
    c2.add_row("特惠礼包每日免费钻石与免费礼", "领「钻石」页的每日免费钻石；免费礼包每档点一次，等级/VIP 不够写进战报。", switch(du.var_aw_free_pack))
    c2.add_row("盛典 / 征途指引 / 冒险里程", "领取通行证与征途中的免费档位奖励。", switch(du.var_aw_ceremony))
    c3 = RowCard(FluentIcon.PEOPLE, "好友与公会", "好友 · 宾果 · 捐献 · 挖矿", p)
    c3.add_row("好友一键赠送与收取", "收送友情点与好友体力。", switch(du.var_aw_friends))
    c3.add_row("公会宾果签到", "完成每日免费宾果格签到并领取连线奖励。", switch(du.var_aw_guild_sign))
    c3.add_row("公会初级金币捐献", "每天只捐一次 5,000 金币初级捐献（顺带领贡献奖励宝箱），封锁 50/200 钻捐献。", switch(du.var_aw_guild_gold))
    c3.add_row("公会挖矿（个人）", "领取挖完的队伍，再点「一键挖矿」派出（不点 100 钻刷新）。", switch(du.var_aw_guild_mine))
    c3.add_row("公会团队挖矿上阵", "逐个打开招人中的团队项目点空位，有等级够的指定英雄就上阵；都不够时约花 2 分钟。", switch(du.var_aw_guild_team))
    return [(c1, True), (c2, True), (c3, False)]


def _chests(app: Any, p: QWidget) -> list[tuple[RowCard, bool]]:
    c = RowCard(FluentIcon.TAG, "星数宝箱", "章节右下角 6★ / 12★ / 18★", p)
    c.add_row("自动领取章节右下角星数宝箱", "识别宝箱右上角红点（避开 18★ 宝箱红盖贴图误判）。", switch(app.var_claim_chests))
    return [(c, True)]


def _guard(app: Any, p: QWidget) -> list[tuple[RowCard, bool]]:
    on = ValueBox(True)
    c = RowCard(FluentIcon.CERTIFICATE, "消费护栏", "拿不准就不点（Fail-Closed），永久生效", p)
    for title, sub in (
        ("钻石与付费禁词复核", "任何点击前复核整屏与落点附近：出现钻石、召唤石、购买、储值、礼包、VIP 或 50/200 钻公会捐献一律拦截。"),
        ("顶部货币购买热区封锁", "永久屏蔽画布顶部 8% 的体力 / 金币 / 钻石「+」快捷充值区域。"),
        ("体力耗尽与吃药弹窗即停", "检测到「体力不足」或恢复体力弹窗立即停机，不买钻也不吃体力药。"),
        ("促销礼包弹窗只关不买", "弹出限时特惠礼包时只点远离价格区的关闭按钮；找不到安全关闭位就停机。"),
    ):
        c.add_row(title, sub, switch(on, locked=True))
    return [(c, True)]


def _note(text: str) -> QWidget:
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(20, 14, 16, 14)
    lbl = CaptionLabel(text, w)
    lbl.setWordWrap(True)
    lay.addWidget(lbl)
    return w


_BUILDERS: dict[str, Callable[[Any, QWidget], list[tuple[RowCard, bool]]]] = {
    "wakeup": _wakeup,
    "banquet_idle": _banquet,
    "material": _material,
    "relic": _relic,
    "advent_events": _advent,
    "arena": _arena,
    "crusade": _crusade,
    "universal_stages": _universal,
    "awards": _awards,
    "chests": _chests,
    "guard": _guard,
}

__all__ = ["TASK_SUBTITLES", "RowCard", "build_task_settings", "switch", "combo", "spin", "dspin", "BodyLabel"]
