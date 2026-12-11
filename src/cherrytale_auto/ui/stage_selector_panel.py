from __future__ import annotations

from collections.abc import Callable
from typing import Literal

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QComboBox, QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
    QPushButton, QScrollArea, QSpinBox, QStackedWidget, QVBoxLayout, QWidget,
)
from cherrytale_auto.domain.daily_models import StageQueueItem
from cherrytale_auto.domain.universal_catalog import (
    StageSearchHit, UniversalAreaInfo, UniversalStageCatalog, load_universal_stage_catalog,
)
from cherrytale_auto.ui.daily_task_panels import ValueBox
from cherrytale_auto.ui.theme import DARK_TOKENS, ThemeTokens, codex_icon, codex_pixmap
from cherrytale_auto.ui.widgets import CodexSegmented, ScrollContentWidget, SearchPillInput, SettingsGroupCard


class UniversalStageSelectorPanel(QWidget):
    """Codex-styled Progressive Cascading Universal Stage Selector + Fuzzy Search + Dual Modes."""

    def __init__(
        self,
        *,
        on_queue_changed: Callable[[list[StageQueueItem]], None],
        on_run_single_now: Callable[[StageQueueItem], None],
        tokens: ThemeTokens = DARK_TOKENS,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._tokens = tokens
        self._catalog: UniversalStageCatalog = load_universal_stage_catalog()
        self._on_queue_changed = on_queue_changed
        self._on_run_single_now = on_run_single_now
        self._queue_items: list[StageQueueItem] = []
        self._search_hits: tuple[StageSearchHit, ...] = ()
        self._current_areas: tuple[UniversalAreaInfo, ...] = ()
        self._selected_area: UniversalAreaInfo | None = None
        self._exec_mode: Literal["first_clear", "daily_farm"] = "daily_farm"
        self._updating_combos = False

        # Public programmatic compatibility boxes
        self.var_search = ValueBox("", self._sync_search_from_box)

        self._build_ui()
        self._init_cascading_defaults()
        self.set_tokens(tokens)

    def get_queue_items(self) -> list[StageQueueItem]:
        return list(self._queue_items)

    def set_queue_items(self, items: list[StageQueueItem]) -> None:
        self._queue_items = list(items)
        self._refresh_queue_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(30, 24, 30, 24)
        outer.setSpacing(14)

        # Header
        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        self.lbl_title = QLabel("总关卡选择", self)
        hdr.addWidget(self.lbl_title)
        self.lbl_subtitle = QLabel("覆盖 7 大玩法、299 个副本区域与 1,569 关 · 按需分级展开", self)
        hdr.addWidget(self.lbl_subtitle)
        hdr.addStretch(1)
        outer.addLayout(hdr)

        # Search Pill + Collapsible Results List
        self.search_input = SearchPillInput(
            "搜索关卡名、章节号、素材或首领（如 火遗迹 / 镇守 / 经验书 / 4-6 / 桃乐丝）...",
            tokens=self._tokens,
            parent=self,
        )
        self.search_input.textChanged.connect(self._on_search_edited)
        outer.addWidget(self.search_input)

        self._search_list = QListWidget(self)
        self._search_list.setMaximumHeight(165)
        self._search_list.setVisible(False)
        self._search_list.itemClicked.connect(self._on_pick_hit_item)
        outer.addWidget(self._search_list)

        # Main 2-Column Body
        body = QHBoxLayout()
        body.setSpacing(16)

        # Left Scrollable Builder Column
        left_scroll = QScrollArea(self)
        left_scroll.setWidgetResizable(True)
        left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._left_host = ScrollContentWidget(left_scroll)
        left = QVBoxLayout(self._left_host)
        left.setSizeConstraint(QVBoxLayout.SizeConstraint.SetMinimumSize)
        left.setContentsMargins(0, 0, 4, 4)
        left.setSpacing(14)

        # 1. Progressive Cascading Selector Group Card
        self.lbl_sec_cascade = QLabel("分级关卡定位", self._left_host)
        left.addWidget(self.lbl_sec_cascade)

        self.cascade_card = SettingsGroupCard(self._left_host)
        self.cb_sys = QComboBox(self.cascade_card)
        self.cb_sys.setFixedWidth(285)
        self.cb_sys.addItems([s.system_label for s in self._catalog.list_systems()])
        self.cb_sys.currentIndexChanged.connect(self._on_system_changed)
        self.row_sys = self.cascade_card.add_row(
            "玩法系统", "选择主线讨伐、素材关卡、降临遗迹或挑战副本大类。", self.cb_sys, tokens=self._tokens
        )

        self.cb_sub = QComboBox(self.cascade_card)
        self.cb_sub.setFixedWidth(285)
        self.cb_sub.currentIndexChanged.connect(self._on_sub_changed)
        self.row_sub = self.cascade_card.add_row(
            "子分类 / 部数", "仅在该大类包含多个子分区时显示。", self.cb_sub, tokens=self._tokens
        )

        self.cb_area = QComboBox(self.cascade_card)
        self.cb_area.setFixedWidth(285)
        self.cb_area.currentIndexChanged.connect(self._on_area_changed)
        self.row_area = self.cascade_card.add_row(
            "副本 / 章节区域", "目标章节或属性副本名称。", self.cb_area, tokens=self._tokens
        )

        self.cb_stage = QComboBox(self.cascade_card)
        self.cb_stage.setFixedWidth(285)
        self.row_stage = self.cascade_card.add_row(
            "难度 / 具体小关", "单关首领副本自动隐藏此项；多难度副本可指定层数。", self.cb_stage, tokens=self._tokens
        )

        self.lbl_area_meta = QLabel("", self.cascade_card)
        self.lbl_area_meta.setWordWrap(True)
        self.cascade_card.add_block(self.lbl_area_meta)
        left.addWidget(self.cascade_card)

        # 2. Dual Scenario Configuration Card (First Clear vs Daily Farm)
        mode_hdr = QHBoxLayout()
        self.lbl_sec_mode = QLabel("执行场景与次数", self._left_host)
        mode_hdr.addWidget(self.lbl_sec_mode)
        mode_hdr.addStretch(1)
        self.segmented_mode = CodexSegmented(
            [("first_clear", "首次开图 / 开荒补星"), ("daily_farm", "后续日常刷取 / 扫荡")],
            tokens=self._tokens,
            parent=self._left_host,
        )
        self.segmented_mode.setFixedWidth(310)
        self.segmented_mode.changed.connect(self._on_mode_switched)
        mode_hdr.addWidget(self.segmented_mode)
        left.addLayout(mode_hdr)

        self.lbl_mode_notice = QLabel("", self._left_host)
        self.lbl_mode_notice.setVisible(False)
        left.addWidget(self.lbl_mode_notice)

        self.mode_stack = QStackedWidget(self._left_host)

        # Page 0: First Clear
        self.fc_card = SettingsGroupCard(self.mode_stack)
        self.cb_fc_strategy = QComboBox(self.fc_card)
        self.cb_fc_strategy.setFixedWidth(285)
        self.cb_fc_strategy.addItems(["三星优先（达成全部三星条件）", "推图优先（过关就行）"])
        self.fc_card.add_row(
            "开荒目标", "选择「推图优先」时过关即继续，不检查结算星数。", self.cb_fc_strategy, tokens=self._tokens
        )

        self.cb_fc_incomplete = QComboBox(self.fc_card)
        self.cb_fc_incomplete.setFixedWidth(285)
        self.cb_fc_incomplete.addItems(["立刻暂停（推荐：前面拿不到三星后面更难）", "跳过此关继续打下一关"])
        self.row_fc_incomplete = self.fc_card.add_row(
            "未满三星处理", "仅在「三星优先」模式下生效。", self.cb_fc_incomplete, tokens=self._tokens
        )

        self.cb_fc_team = QComboBox(self.fc_card)
        self.cb_fc_team.setFixedWidth(285)
        self.cb_fc_team.addItems(["一键组队（最高战力 + 按条件自动换属性）", "玩家自选阵容（保留当前编队）"])
        self.fc_card.add_row("出战阵容", "出战准备界面的配队策略。", self.cb_fc_team, tokens=self._tokens)
        self.mode_stack.addWidget(self.fc_card)

        # Page 1: Daily Farm
        self.df_card = SettingsGroupCard(self.mode_stack)
        self.cb_df_strategy = QComboBox(self.df_card)
        self.cb_df_strategy.setFixedWidth(285)
        self.cb_df_strategy.addItems([
            "一键扫荡已三星的最高难度",
            "打能打过的最高难度优先（已通未三星则手打）",
            "锁定上方所选的具体小关",
        ])
        self.df_card.add_row("刷取方式", "日常快速清体或手打推进更高难度层。", self.cb_df_strategy, tokens=self._tokens)

        self.sp_df_count = QSpinBox(self.df_card)
        self.sp_df_count.setRange(0, 99)
        self.sp_df_count.setValue(5)
        self.sp_df_count.setSuffix(" 次")
        self.sp_df_count.setSpecialValueText("0 (刷满/清体)")
        self.sp_df_count.setFixedWidth(135)
        self.df_card.add_row("刷取次数", "设为 0 表示刷完今日限次或直至体力耗尽。", self.sp_df_count, tokens=self._tokens)

        self.cb_df_no_ticket = QComboBox(self.df_card)
        self.cb_df_no_ticket.setFixedWidth(285)
        self.cb_df_no_ticket.addItems(["安全跳过并记入战报（推荐）", "自动转为进图手打完成剩余次数"])
        self.row_ticket_policy = self.df_card.add_row(
            "无扫荡券处理", "仅消耗扫荡券的一键扫荡模式生效。", self.cb_df_no_ticket, tokens=self._tokens
        )

        self.cb_df_team = QComboBox(self.df_card)
        self.cb_df_team.setFixedWidth(285)
        self.cb_df_team.addItems(["一键组队（最高战力 + 按条件自动换属性）", "玩家自选阵容（保留当前编队）"])
        self.row_df_team = self.df_card.add_row(
            "手打时阵容", "需要进图作战时的队伍配置。", self.cb_df_team, tokens=self._tokens
        )
        self.mode_stack.addWidget(self.df_card)

        self.cb_fc_strategy.currentTextChanged.connect(lambda _: self._refresh_scenario_visibility())
        self.cb_df_strategy.currentTextChanged.connect(lambda _: self._refresh_scenario_visibility())
        self.cb_df_no_ticket.currentTextChanged.connect(lambda _: self._refresh_scenario_visibility())

        left.addWidget(self.mode_stack)

        # Action Buttons
        act_row = QHBoxLayout()
        act_row.setSpacing(10)
        self.btn_add = QPushButton("加入刷图清单", self._left_host)
        self.btn_add.setObjectName("AccentBtn")
        self.btn_add.setIconSize(QSize(14, 14))
        self.btn_add.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_add.clicked.connect(self._add_current_to_queue)
        act_row.addWidget(self.btn_add)

        self.btn_run_now = QPushButton("立即单独执行", self._left_host)
        self.btn_run_now.setObjectName("GhostBtn")
        self.btn_run_now.setIconSize(QSize(13, 13))
        self.btn_run_now.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_run_now.clicked.connect(self._run_current_immediately)
        act_row.addWidget(self.btn_run_now)
        act_row.addStretch(1)
        left.addLayout(act_row)
        left.addStretch(1)

        left_scroll.setWidget(self._left_host)
        body.addWidget(left_scroll, 3)

        # Right Staged Queue Column
        self.queue_card = QFrame(self)
        self.queue_card.setObjectName("CodexCard")
        self.queue_card.setMinimumWidth(330)
        q_lay = QVBoxLayout(self.queue_card)
        q_lay.setContentsMargins(0, 0, 0, 12)
        q_lay.setSpacing(0)

        q_hdr = QWidget(self.queue_card)
        q_hdr.setFixedHeight(42)
        qh_lay = QHBoxLayout(q_hdr)
        qh_lay.setContentsMargins(16, 0, 12, 0)
        self.lbl_q_title = QLabel("已选关卡清单", q_hdr)
        qh_lay.addWidget(self.lbl_q_title)
        self.lbl_q_badge = QLabel("0 项", q_hdr)
        qh_lay.addWidget(self.lbl_q_badge)
        qh_lay.addStretch(1)
        self.btn_q_clear = QPushButton("清空", q_hdr)
        self.btn_q_clear.setObjectName("SubtleTextBtn")
        self.btn_q_clear.clicked.connect(self._clear_queue)
        qh_lay.addWidget(self.btn_q_clear)
        q_lay.addWidget(q_hdr)

        q_div = QFrame(self.queue_card)
        q_div.setObjectName("Hairline")
        q_lay.addWidget(q_div)

        self.queue_stack = QStackedWidget(self.queue_card)
        q_empty = QWidget(self.queue_stack)
        qe_lay = QVBoxLayout(q_empty)
        qe_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        qe_lay.setSpacing(6)
        self._q_empty_icon = QLabel(q_empty)
        self._q_empty_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        qe_lay.addWidget(self._q_empty_icon)
        self._q_empty_title = QLabel("清单为空", q_empty)
        self._q_empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        qe_lay.addWidget(self._q_empty_title)
        self._q_empty_sub = QLabel("在左侧搜索或分级定位关卡后\n点击「加入刷图清单」按顺序联跑", q_empty)
        self._q_empty_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        qe_lay.addWidget(self._q_empty_sub)
        self.queue_stack.addWidget(q_empty)

        q_list_wrap = QWidget(self.queue_stack)
        ql_lay = QVBoxLayout(q_list_wrap)
        ql_lay.setContentsMargins(12, 10, 12, 6)
        self._queue_list = QListWidget(q_list_wrap)
        self._queue_list.setWordWrap(True)
        self._queue_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        ql_lay.addWidget(self._queue_list)
        self.queue_stack.addWidget(q_list_wrap)
        q_lay.addWidget(self.queue_stack, 1)

        q_tools = QHBoxLayout()
        q_tools.setContentsMargins(14, 4, 14, 0)
        q_tools.setSpacing(6)
        self.btn_q_up = QPushButton("上移", self.queue_card)
        self.btn_q_up.setObjectName("GhostBtn")
        self.btn_q_up.clicked.connect(lambda: self._move_queue(-1))
        q_tools.addWidget(self.btn_q_up)

        self.btn_q_dn = QPushButton("下移", self.queue_card)
        self.btn_q_dn.setObjectName("GhostBtn")
        self.btn_q_dn.clicked.connect(lambda: self._move_queue(1))
        q_tools.addWidget(self.btn_q_dn)

        self.btn_q_del = QPushButton("移除选中", self.queue_card)
        self.btn_q_del.setObjectName("GhostBtn")
        self.btn_q_del.clicked.connect(self._remove_selected_queue)
        q_tools.addWidget(self.btn_q_del)
        q_lay.addLayout(q_tools)

        body.addWidget(self.queue_card, 2)
        outer.addLayout(body, 1)

    def _init_cascading_defaults(self) -> None:
        if self.cb_sys.count() > 2:
            self.cb_sys.setCurrentIndex(2)
        else:
            self._on_system_changed()

    def _active_system_key(self) -> str:
        chosen = self.cb_sys.currentText()
        for s in self._catalog.list_systems():
            if s.system_label == chosen:
                return s.system_key
        return "crusade"

    def _on_system_changed(self) -> None:
        if self._updating_combos:
            return
        self._updating_combos = True
        try:
            s_key = self._active_system_key()
            subs = self._catalog.list_subcategories(s_key)
            self.cb_sub.clear()
            if len(subs) > 1:
                self.cb_sub.addItems([lbl for _, lbl in subs])
                self.row_sub.setVisible(True)
            else:
                if subs:
                    self.cb_sub.addItem(subs[0][1])
                self.row_sub.setVisible(False)
        finally:
            self._updating_combos = False
        self._on_sub_changed()

    def _on_sub_changed(self) -> None:
        if self._updating_combos:
            return
        self._updating_combos = True
        try:
            s_key = self._active_system_key()
            subs = dict(self._catalog.list_subcategories(s_key))
            sub_key = next((k for k, v in subs.items() if v == self.cb_sub.currentText()), "")
            self._current_areas = self._catalog.list_areas(s_key, sub_key)
            self.cb_area.clear()
            if self._current_areas:
                self.cb_area.addItems([a.display_title for a in self._current_areas])
                self.row_area.setVisible(True)
            else:
                self.row_area.setVisible(False)
        finally:
            self._updating_combos = False
        self._on_area_changed()

    def _on_area_changed(self) -> None:
        if self._updating_combos:
            return
        title = self.cb_area.currentText()
        area = next((a for a in self._current_areas if a.display_title == title), None)
        self._selected_area = area
        if area is None:
            self.row_stage.setVisible(False)
            self.lbl_area_meta.setText("请选择关卡区域")
            return

        self.cb_stage.clear()
        if area.is_single_stage:
            self.cb_stage.addItem(area.stages[0].name if area.stages else "默认关卡")
            self.row_stage.setVisible(False)
        else:
            opts = ["自动最高可用难度（开荒则按顺序推进）"] + [
                f"{st.stage_no}. {st.name}（耗 {st.energy_cost} {area.cost_type if st.energy_cost else ''}）"
                for st in area.stages
            ]
            self.cb_stage.addItems(opts)
            self.row_stage.setVisible(True)

        lim_zh = f"{area.daily_limit} 次/日" if area.daily_limit > 0 else "无每日限次"
        sw_zh = (
            "支持三星扫荡（耗扫荡券）"
            if (area.supports_sweep and area.uses_sweep_ticket)
            else ("支持三星免费扫荡（免扫荡券）" if area.supports_sweep else "一次性首通 / 爬塔挑战（无重复扫荡）")
        )
        note_part = f"  ·  {area.note}" if area.note else ""
        self.lbl_area_meta.setText(f"消耗：{area.cost_type}  ·  限次：{lim_zh}  ·  {sw_zh}{note_part}")

        if not area.supports_sweep:
            self.segmented_mode.set_option_enabled("daily_farm", False)
            self.lbl_mode_notice.setText("该副本为一次性首通或爬塔挑战（无重复扫荡），已自动切换至「首次开图 / 开荒补星」。")
            self.lbl_mode_notice.setVisible(True)
            self._on_mode_switched("first_clear")
            self.segmented_mode.set_current("first_clear")
        else:
            self.segmented_mode.set_option_enabled("daily_farm", True)
            self.lbl_mode_notice.setVisible(False)
            self.segmented_mode.set_current(self._exec_mode)
            self._on_mode_switched(self._exec_mode)
        self._refresh_scenario_visibility()

    def _refresh_scenario_visibility(self) -> None:
        fc_three_star = "推图优先" not in self.cb_fc_strategy.currentText()
        self.fc_card.set_row_visible(self.row_fc_incomplete, fc_three_star)

        is_sweep = "一键扫荡" in self.cb_df_strategy.currentText()
        uses_ticket = bool(self._selected_area and self._selected_area.uses_sweep_ticket)
        show_ticket = is_sweep and uses_ticket
        self.df_card.set_row_visible(self.row_ticket_policy, show_ticket)
        may_fight = (not is_sweep) or (show_ticket and "转" in self.cb_df_no_ticket.currentText())
        self.df_card.set_row_visible(self.row_df_team, may_fight)

    def _on_mode_switched(self, key: str) -> None:
        if key == "daily_farm" and self._selected_area and not self._selected_area.supports_sweep:
            key = "first_clear"
        self._exec_mode = "first_clear" if key == "first_clear" else "daily_farm"
        self.mode_stack.setCurrentIndex(0 if self._exec_mode == "first_clear" else 1)

    def _sync_search_from_box(self) -> None:
        val = str(self.var_search.get())
        if self.search_input.text() != val:
            self.search_input.setText(val)

    def _on_search_edited(self, text: str) -> None:
        self.var_search.set(text)
        self._on_search_typed()

    def _on_search_typed(self) -> None:
        q = self.search_input.text().strip() or str(self.var_search.get()).strip()
        if not q:
            self._search_list.setVisible(False)
            return
        self._search_hits = self._catalog.search(q, limit=25)
        self._search_list.clear()
        if not self._search_hits:
            self._search_list.addItem(f"未找到包含「{q}」的关卡，请换个关键词重试")
        else:
            for hit in self._search_hits:
                self._search_list.addItem(hit.display_label)
        self._search_list.setVisible(True)

    def search_hit_count(self) -> int:
        return len(self._search_hits)

    def pick_search_hit_index(self, idx: int) -> None:
        if not self._search_hits or not (0 <= idx < len(self._search_hits)):
            return
        hit = self._search_hits[idx]
        area = hit.area
        self.cb_sys.setCurrentText(area.system_label)
        if area.sub_label and self.cb_sub.findText(area.sub_label) >= 0:
            self.cb_sub.setCurrentText(area.sub_label)
        if self.cb_area.findText(area.display_title) >= 0:
            self.cb_area.setCurrentText(area.display_title)
        if hit.matched_stage is not None and not area.is_single_stage:
            prefix = f"{hit.matched_stage.stage_no}."
            for i in range(self.cb_stage.count()):
                if self.cb_stage.itemText(i).startswith(prefix):
                    self.cb_stage.setCurrentIndex(i)
                    break
        self._search_list.setVisible(False)

    def _on_pick_hit_item(self, item: QListWidgetItem) -> None:
        row = self._search_list.row(item)
        self.pick_search_hit_index(row)

    def build_current_item(self) -> StageQueueItem | None:
        area = self._selected_area
        if area is None:
            return None
        st_raw = self.cb_stage.currentText().strip()
        stage_no = 0
        stage_name = "自动最高可用难度"
        if "." in st_raw and st_raw.split(".", 1)[0].isdigit():
            stage_no = int(st_raw.split(".", 1)[0])
            stage_name = st_raw.split(".", 1)[1].split("（")[0].strip()

        df_strat_txt = self.cb_df_strategy.currentText()
        if "打能打过的最高难度" in df_strat_txt:
            farm_strat: Literal["sweep_three_star", "fight_highest", "fixed_stage"] = "fight_highest"
        elif "锁定" in df_strat_txt:
            farm_strat = "fixed_stage"
        else:
            farm_strat = "sweep_three_star"

        team_txt = (
            self.cb_fc_team.currentText()
            if self._exec_mode == "first_clear"
            else self.cb_df_team.currentText()
        )
        return StageQueueItem(
            system_key=area.system_key,
            system_label=area.system_label,
            sub_key=area.sub_key,
            sub_label=area.sub_label,
            area_id=area.area_id,
            area_name=area.display_title,
            stage_no=stage_no,
            stage_name=stage_name,
            exec_mode=self._exec_mode,
            farm_strategy=farm_strat,
            run_count=int(self.sp_df_count.value()),
            on_no_sweep_ticket="manual_fight" if "转" in self.cb_df_no_ticket.currentText() else "skip",
            clear_strategy="push_only" if "推图优先" in self.cb_fc_strategy.currentText() else "three_star",
            incomplete_three_star_action=(
                "skip_next" if "跳过" in self.cb_fc_incomplete.currentText() else "pause"
            ),
            team_build_mode="player_custom" if "自选" in team_txt else "auto_power",
        )

    def _refresh_queue_ui(self) -> None:
        self._queue_list.clear()
        for idx, item in enumerate(self._queue_items, start=1):
            self._queue_list.addItem(f"{idx}. {item.summary_line()}")
        self.lbl_q_badge.setText(f"{len(self._queue_items)} 项")
        self.queue_stack.setCurrentIndex(1 if self._queue_items else 0)
        self._on_queue_changed(list(self._queue_items))

    def _add_current_to_queue(self) -> None:
        item = self.build_current_item()
        if item is not None:
            self._queue_items.append(item)
            self._refresh_queue_ui()

    def _run_current_immediately(self) -> None:
        item = self.build_current_item()
        if item is not None:
            self._on_run_single_now(item)

    def _remove_selected_queue(self) -> None:
        row = self._queue_list.currentRow()
        if 0 <= row < len(self._queue_items):
            self._queue_items.pop(row)
            self._refresh_queue_ui()

    def _clear_queue(self) -> None:
        self._queue_items.clear()
        self._refresh_queue_ui()

    def _move_queue(self, delta: int) -> None:
        row, target = self._queue_list.currentRow(), self._queue_list.currentRow() + delta
        if 0 <= row < len(self._queue_items) and 0 <= target < len(self._queue_items):
            self._queue_items[row], self._queue_items[target] = self._queue_items[target], self._queue_items[row]
            self._refresh_queue_ui()
            self._queue_list.setCurrentRow(target)

    def set_tokens(self, tokens: ThemeTokens) -> None:
        self._tokens = tokens
        self.lbl_title.setStyleSheet(f"font-size: 21px; font-weight: 700; color: {tokens.text_primary};")
        self.lbl_subtitle.setStyleSheet(f"font-size: 12.5px; color: {tokens.text_muted};")
        self.search_input.set_tokens(tokens)
        self.segmented_mode.set_tokens(tokens)
        sec_css = f"font-size: 12.5px; font-weight: 600; color: {tokens.text_secondary};"
        self.lbl_sec_cascade.setStyleSheet(sec_css)
        self.lbl_sec_mode.setStyleSheet(sec_css)
        self.lbl_area_meta.setStyleSheet(f"font-size: 12px; color: {tokens.text_muted};")
        self.lbl_mode_notice.setStyleSheet(
            f"background-color: {tokens.warning_soft}; color: {tokens.warning}; border-radius: 8px; padding: 7px 12px; font-size: 12px;"
        )
        self.btn_add.setIcon(codex_icon("plus", "#FFFFFF", 14))
        self.btn_run_now.setIcon(codex_icon("play", tokens.text_primary, 12))
        self.lbl_q_title.setStyleSheet(f"font-size: 13px; font-weight: 600; color: {tokens.text_primary};")
        self.lbl_q_badge.setStyleSheet(
            f"background-color: {tokens.surface_raised}; color: {tokens.text_muted}; border-radius: 9px; padding: 2px 8px; font-size: 11.5px;"
        )
        self._q_empty_icon.setPixmap(codex_pixmap("layers", tokens.text_muted, 26))
        self._q_empty_title.setStyleSheet(f"font-size: 13.5px; font-weight: 600; color: {tokens.text_secondary};")
        self._q_empty_sub.setStyleSheet(f"font-size: 12px; color: {tokens.text_muted};")
