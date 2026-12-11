from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import ttk
from typing import Literal

from cherrytale_auto.domain.daily_models import StageQueueItem
from cherrytale_auto.domain.universal_catalog import (
    StageSearchHit,
    UniversalAreaInfo,
    UniversalStageCatalog,
    load_universal_stage_catalog,
)
from cherrytale_auto.ui.theme import (
    BG_ELEVATED,
    BG_INPUT,
    BG_PANEL,
    BG_ROOT,
    BORDER,
    FG_MAIN,
    FG_MUTED,
    FG_SUB,
    FONT_FAMILY,
    INFO_CYAN,
    MAA_BLUE,
    MAA_BLUE_HOVER,
    SAFE_GREEN,
    WARN_AMBER,
    make_card_frame,
    make_flat_button,
    make_labeled_combo,
)


class UniversalStageSelectorPanel(tk.Frame):
    """Tab 2: Progressive cascading Universal Stage Selector + Global Fuzzy Search + Dual Modes."""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        on_queue_changed: Callable[[list[StageQueueItem]], None],
        on_run_single_now: Callable[[StageQueueItem], None],
    ) -> None:
        super().__init__(parent, bg=BG_ROOT)
        self._catalog: UniversalStageCatalog = load_universal_stage_catalog()
        self._on_queue_changed = on_queue_changed
        self._on_run_single_now = on_run_single_now
        self._queue_items: list[StageQueueItem] = []
        self._search_hits: tuple[StageSearchHit, ...] = ()
        self._current_areas: tuple[UniversalAreaInfo, ...] = ()
        self._selected_area: UniversalAreaInfo | None = None
        self._exec_mode: Literal["first_clear", "daily_farm"] = "daily_farm"

        self.var_search = tk.StringVar(value="")
        self.var_sys = tk.StringVar(value="")
        self.var_sub = tk.StringVar(value="")
        self.var_area = tk.StringVar(value="")
        self.var_stage = tk.StringVar(value="")

        # First-clear mode vars
        self.var_fc_strategy = tk.StringVar(value="三星优先（达成全部三星条件）")
        self.var_fc_incomplete = tk.StringVar(value="立刻暂停（推荐：前面拿不到三星后面更难）")
        self.var_fc_team = tk.StringVar(value="一键组队（最高战力 + 按三星条件自动换属性）")

        # Daily-farm mode vars
        self.var_df_strategy = tk.StringVar(value="一键扫荡已三星的最高难度")
        self.var_df_count = tk.StringVar(value="5 次")
        self.var_df_no_ticket = tk.StringVar(value="安全跳过并记入战报（推荐）")
        self.var_df_team = tk.StringVar(value="一键组队（最高战力 + 按三星条件自动换属性）")

        self._build_layout()
        self._init_cascading_defaults()

    def get_queue_items(self) -> list[StageQueueItem]:
        return list(self._queue_items)

    def _build_layout(self) -> None:
        # Left column: Search + Progressive Cascading Dropdowns + Context Mode Panel
        left = tk.Frame(self, bg=BG_ROOT)
        left.pack(side="left", fill="both", expand=True, padx=(0, 10))

        # 1. Global Fuzzy Search Card (collapses results list when empty!)
        s_card = make_card_frame(left, "🔍 全局关卡快速搜索（支持关卡名 / 章节号 / 素材名 / 角色名）")
        s_card.pack(fill="x", pady=(0, 8))

        s_row = tk.Frame(s_card, bg=BG_PANEL)
        s_row.pack(fill="x")
        s_entry = tk.Entry(
            s_row,
            textvariable=self.var_search,
            bg=BG_INPUT,
            fg=FG_MAIN,
            insertbackground=FG_MAIN,
            relief="flat",
            font=(FONT_FAMILY, 10),
            highlightthickness=1,
            highlightbackground=BORDER,
            highlightcolor=MAA_BLUE,
        )
        s_entry.pack(side="left", fill="x", expand=True, ipady=5, padx=(0, 6))
        s_entry.bind("<KeyRelease>", lambda _e: self._on_search_typed())

        make_flat_button(s_row, "清除", self._clear_search, padx=10, pady=4).pack(side="right")
        tk.Label(
            s_card,
            text="示例：输入「火遗迹」、「镇守」、「经验书」、「4-6」、「桃乐丝」、「水晶」、「火山」即可一键定位",
            bg=BG_PANEL,
            fg=FG_MUTED,
            font=(FONT_FAMILY, 8),
            anchor="w",
        ).pack(fill="x", pady=(4, 0))

        self._search_popup_frame = tk.Frame(s_card, bg=BG_PANEL)
        self._search_listbox = tk.Listbox(
            self._search_popup_frame,
            height=6,
            bg=BG_INPUT,
            fg=INFO_CYAN,
            selectbackground=MAA_BLUE,
            selectforeground=FG_MAIN,
            relief="flat",
            font=(FONT_FAMILY, 9),
            highlightthickness=1,
            highlightbackground=MAA_BLUE,
        )
        self._search_listbox.pack(fill="x", pady=(6, 2))
        self._search_listbox.bind("<<ListboxSelect>>", lambda _e: self._on_pick_search_hit())

        # 2. Progressive Cascading Selector Card (only reveals active levels!)
        c_card = make_card_frame(left, "🗂️ 分级关卡选择（按需逐级展开，无需填写的层级自动隐藏）")
        c_card.pack(fill="x", pady=(0, 8))

        sys_labels = [s.system_label for s in self._catalog.list_systems()]
        self._row_sys = tk.Frame(c_card, bg=BG_PANEL)
        self._row_sys.pack(fill="x")
        self._cb_sys = make_labeled_combo(self._row_sys, "① 玩法大类", self.var_sys, sys_labels, width=32)
        self._cb_sys.bind("<<ComboboxSelected>>", lambda _e: self._on_system_changed())

        self._row_sub = tk.Frame(c_card, bg=BG_PANEL)
        self._cb_sub = make_labeled_combo(self._row_sub, "② 子分类/部数", self.var_sub, [], width=32)
        self._cb_sub.bind("<<ComboboxSelected>>", lambda _e: self._on_sub_changed())

        self._row_area = tk.Frame(c_card, bg=BG_PANEL)
        self._cb_area = make_labeled_combo(self._row_area, "③ 副本/章节", self.var_area, [], width=32)
        self._cb_area.bind("<<ComboboxSelected>>", lambda _e: self._on_area_changed())

        self._row_stage = tk.Frame(c_card, bg=BG_PANEL)
        self._cb_stage = make_labeled_combo(self._row_stage, "④ 难度/小关", self.var_stage, [], width=32)

        self._lbl_area_meta = tk.Label(
            c_card,
            text="",
            bg=BG_ELEVATED,
            fg=INFO_CYAN,
            font=(FONT_FAMILY, 9),
            anchor="w",
            padx=10,
            pady=6,
            justify="left",
            wraplength=540,
        )
        self._lbl_area_meta.pack(fill="x", pady=(6, 2))

        # 3. Dual Execution Scenario Card (First Clear vs Daily Farm)
        m_card = make_card_frame(left, "⚙️ 执行场景与次数设定（首次开图 vs 日常刷取）")
        m_card.pack(fill="both", expand=True)

        tab_row = tk.Frame(m_card, bg=BG_PANEL)
        tab_row.pack(fill="x", pady=(0, 6))
        self._btn_mode_fc = make_flat_button(
            tab_row,
            "🌱 情况一：首次开图 / 开荒补星",
            lambda: self._switch_exec_mode("first_clear"),
            padx=14,
            pady=6,
        )
        self._btn_mode_fc.pack(side="left", padx=(0, 6))
        self._btn_mode_df = make_flat_button(
            tab_row,
            "🔁 情况二：后续日常刷取 / 扫荡",
            lambda: self._switch_exec_mode("daily_farm"),
            padx=14,
            pady=6,
        )
        self._btn_mode_df.pack(side="left")

        self._lbl_mode_notice = tk.Label(
            m_card,
            text="",
            bg=BG_PANEL,
            fg=WARN_AMBER,
            font=(FONT_FAMILY, 8),
            anchor="w",
        )
        self._lbl_mode_notice.pack(fill="x", pady=(0, 4))

        # Sub-panel A: First Clear
        self._frame_fc = tk.Frame(m_card, bg=BG_PANEL)
        make_labeled_combo(
            self._frame_fc,
            "开荒目标",
            self.var_fc_strategy,
            ["三星优先（达成全部三星条件）", "推图优先（过关就行）"],
            width=34,
        )
        make_labeled_combo(
            self._frame_fc,
            "未满三星时",
            self.var_fc_incomplete,
            ["立刻暂停（推荐：前面拿不到三星后面更难）", "跳过此关继续打下一关"],
            width=34,
        )
        make_labeled_combo(
            self._frame_fc,
            "出战阵容",
            self.var_fc_team,
            ["一键组队（最高战力 + 按三星条件自动换属性）", "玩家自选阵容（保留当前编队 + 缺属性才补）"],
            width=34,
        )

        # Sub-panel B: Daily Farm
        self._frame_df = tk.Frame(m_card, bg=BG_PANEL)
        make_labeled_combo(
            self._frame_df,
            "刷取方式",
            self.var_df_strategy,
            [
                "一键扫荡已三星的最高难度",
                "打能打过的最高难度优先（已通未三星则看条件配队手打）",
                "锁定上方第④级所选的具体小关",
            ],
            width=34,
        )
        self._cb_df_count = make_labeled_combo(
            self._frame_df,
            "刷取次数",
            self.var_df_count,
            ["1 次", "3 次", "5 次", "10 次", "15 次", "20 次", "0（刷完今日免费次数 / 清空体力）"],
            width=34,
        )
        self._cb_df_count.configure(state="normal")
        self._row_ticket_policy = tk.Frame(self._frame_df, bg=BG_PANEL)
        make_labeled_combo(
            self._row_ticket_policy,
            "无扫荡券时",
            self.var_df_no_ticket,
            ["安全跳过并记入战报（推荐）", "自动转为进图手打完成剩余次数"],
            width=34,
        )
        make_labeled_combo(
            self._frame_df,
            "手打时阵容",
            self.var_df_team,
            ["一键组队（最高战力 + 按三星条件自动换属性）", "玩家自选阵容（保留当前编队）"],
            width=34,
        )

        act_bar = tk.Frame(m_card, bg=BG_PANEL)
        act_bar.pack(side="bottom", fill="x", pady=(8, 2))
        make_flat_button(
            act_bar,
            "➕ 加入日常刷图清单",
            self._add_current_to_queue,
            bg=MAA_BLUE,
            active_bg=MAA_BLUE_HOVER,
            font=(FONT_FAMILY, 9, "bold"),
            padx=14,
            pady=7,
        ).pack(side="left", padx=(0, 8))
        make_flat_button(
            act_bar,
            "▶ 立即单独执行此关卡",
            self._run_current_immediately,
            bg="#0F766E",
            active_bg="#115E59",
            font=(FONT_FAMILY, 9, "bold"),
            padx=14,
            pady=7,
        ).pack(side="left")

        # Right column: Staged Queue List
        right = tk.Frame(self, bg=BG_ROOT, width=420)
        right.pack(side="right", fill="y")
        right.pack_propagate(False)

        q_card = make_card_frame(right, "📋 已选总关卡执行清单（勾选左侧队列「总关卡刷取清单」即可联跑）")
        q_card.pack(fill="both", expand=True)

        self._queue_listbox = tk.Listbox(
            q_card,
            bg=BG_INPUT,
            fg=FG_MAIN,
            selectbackground=MAA_BLUE,
            relief="flat",
            font=(FONT_FAMILY, 9),
            highlightthickness=1,
            highlightbackground=BORDER,
        )
        self._queue_listbox.pack(fill="both", expand=True, pady=(2, 8))

        q_btns = tk.Frame(q_card, bg=BG_PANEL)
        q_btns.pack(fill="x")
        make_flat_button(q_btns, "↑ 上移", lambda: self._move_queue(-1), padx=10, pady=4).pack(
            side="left", padx=(0, 4)
        )
        make_flat_button(q_btns, "↓ 下移", lambda: self._move_queue(1), padx=10, pady=4).pack(
            side="left", padx=(0, 4)
        )
        make_flat_button(q_btns, "删除选中", self._remove_selected_queue, padx=10, pady=4).pack(
            side="left", padx=(0, 4)
        )
        make_flat_button(q_btns, "清空全部", self._clear_queue, padx=10, pady=4).pack(side="right")

        tk.Label(
            q_card,
            text="说明：你可以在这里自由组合不同玩法（例如：先扫荡火遗迹 5 次 → 再打战术教学开荒 → 再刷经验书 5 次），脚本会按顺序自动导航执行。",
            bg=BG_PANEL,
            fg=FG_SUB,
            font=(FONT_FAMILY, 8),
            justify="left",
            wraplength=390,
            anchor="w",
        ).pack(fill="x", pady=(8, 0))

    def _init_cascading_defaults(self) -> None:
        systems = self._catalog.list_systems()
        if systems:
            # Default to Advent/Relic or Material so user immediately sees cascading power
            self.var_sys.set(systems[2].system_label if len(systems) > 2 else systems[0].system_label)
            self._on_system_changed()

    def _active_system_key(self) -> str:
        chosen = self.var_sys.get()
        for s in self._catalog.list_systems():
            if s.system_label == chosen:
                return s.system_key
        return "crusade"

    def _on_system_changed(self) -> None:
        s_key = self._active_system_key()
        subs = self._catalog.list_subcategories(s_key)
        if len(subs) > 1:
            sub_labels = [lbl for _, lbl in subs]
            self._cb_sub["values"] = sub_labels
            self.var_sub.set(sub_labels[0])
            self._row_sub.pack(fill="x", after=self._row_sys)
        else:
            self.var_sub.set(subs[0][1] if subs else "")
            self._row_sub.pack_forget()
        self._on_sub_changed()

    def _on_sub_changed(self) -> None:
        s_key = self._active_system_key()
        subs = dict(self._catalog.list_subcategories(s_key))
        sub_key = next((k for k, v in subs.items() if v == self.var_sub.get()), "")
        self._current_areas = self._catalog.list_areas(s_key, sub_key)
        area_titles = [a.display_title for a in self._current_areas]
        self._cb_area["values"] = area_titles
        if area_titles:
            self.var_area.set(area_titles[0])
            self._row_area.pack(fill="x")
        else:
            self.var_area.set("")
            self._row_area.pack_forget()
        self._on_area_changed()

    def _on_area_changed(self) -> None:
        title = self.var_area.get()
        area = next((a for a in self._current_areas if a.display_title == title), None)
        self._selected_area = area
        if area is None:
            self._row_stage.pack_forget()
            self._lbl_area_meta.configure(text="请选择关卡区域")
            return

        # Progressive Disclosure: hide Level 4 dropdown when the area only has a single stage!
        if area.is_single_stage:
            self.var_stage.set(area.stages[0].name if area.stages else "默认关卡")
            self._row_stage.pack_forget()
        else:
            stage_opts = ["自动最高可用难度（开荒则按顺序推进）"] + [
                f"{st.stage_no}. {st.name}（耗{st.energy_cost}{area.cost_type if st.energy_cost else ''}）"
                for st in area.stages
            ]
            self._cb_stage["values"] = stage_opts
            self.var_stage.set(stage_opts[0])
            self._row_stage.pack(fill="x")

        lim_zh = f"{area.daily_limit} 次/日" if area.daily_limit > 0 else "无每日次数限制"
        sw_zh = (
            "支持三星扫荡（需消耗扫荡券）"
            if (area.supports_sweep and area.uses_sweep_ticket)
            else ("支持三星免费扫荡（不耗扫荡券）" if area.supports_sweep else "一次性首通/爬塔挑战（官方无扫荡）")
        )
        note_part = f"  |  {area.note}" if area.note else ""
        self._lbl_area_meta.configure(
            text=f"📌 消耗类型：{area.cost_type}  |  限次：{lim_zh}  |  {sw_zh}{note_part}"
        )

        # Smart mode auto-adaptation!
        if not area.supports_sweep:
            self._btn_mode_df.configure(state="disabled")
            self._lbl_mode_notice.configure(
                text="💡 该关卡为首通/爬塔挑战（官方关闭了重复扫荡），已自动为你切到「首次开图 / 开荒模式」。"
            )
            self._switch_exec_mode("first_clear")
        else:
            self._btn_mode_df.configure(state="normal")
            self._lbl_mode_notice.configure(text="")
            if area.uses_sweep_ticket:
                self._row_ticket_policy.pack(fill="x")
            else:
                self._row_ticket_policy.pack_forget()
            self._switch_exec_mode(self._exec_mode)

    def _switch_exec_mode(self, mode: Literal["first_clear", "daily_farm"]) -> None:
        if mode == "daily_farm" and self._selected_area and not self._selected_area.supports_sweep:
            mode = "first_clear"
        self._exec_mode = mode
        if mode == "first_clear":
            self._btn_mode_fc.configure(bg=MAA_BLUE, fg=FG_MAIN)
            self._btn_mode_df.configure(bg=BG_ELEVATED, fg=FG_SUB)
            self._frame_df.pack_forget()
            self._frame_fc.pack(fill="x")
        else:
            self._btn_mode_df.configure(bg=MAA_BLUE, fg=FG_MAIN)
            self._btn_mode_fc.configure(bg=BG_ELEVATED, fg=FG_SUB)
            self._frame_fc.pack_forget()
            self._frame_df.pack(fill="x")

    def _on_search_typed(self) -> None:
        q = self.var_search.get().strip()
        if not q:
            self._search_popup_frame.pack_forget()
            return
        self._search_hits = self._catalog.search(q, limit=25)
        self._search_listbox.delete(0, "end")
        if not self._search_hits:
            self._search_listbox.insert("end", f"未找到包含「{q}」的关卡，请换个关键词试试")
        else:
            for hit in self._search_hits:
                self._search_listbox.insert("end", hit.display_label)
        self._search_popup_frame.pack(fill="x")

    def _clear_search(self) -> None:
        self.var_search.set("")
        self._search_popup_frame.pack_forget()

    def _on_pick_search_hit(self) -> None:
        sel = self._search_listbox.curselection()
        if not sel or not self._search_hits or sel[0] >= len(self._search_hits):
            return
        hit = self._search_hits[sel[0]]
        area = hit.area
        self.var_sys.set(area.system_label)
        self._on_system_changed()
        if area.sub_label:
            self.var_sub.set(area.sub_label)
            self._on_sub_changed()
        self.var_area.set(area.display_title)
        self._on_area_changed()
        if hit.matched_stage is not None and not area.is_single_stage:
            for opt in self._cb_stage["values"]:
                if str(opt).startswith(f"{hit.matched_stage.stage_no}."):
                    self.var_stage.set(str(opt))
                    break
        self._search_popup_frame.pack_forget()

    def build_current_item(self) -> StageQueueItem | None:
        area = self._selected_area
        if area is None:
            return None
        st_raw = self.var_stage.get().strip()
        stage_no = 0
        stage_name = "自动最高可用难度"
        if "." in st_raw and st_raw.split(".", 1)[0].isdigit():
            stage_no = int(st_raw.split(".", 1)[0])
            stage_name = st_raw.split(".", 1)[1].split("（")[0].strip()

        raw_cnt = self.var_df_count.get().strip().split()[0].replace("次", "")
        digits = "".join(ch for ch in raw_cnt if ch.isdigit())
        run_count = int(digits) if digits else 5

        df_strat_txt = self.var_df_strategy.get()
        if "打能打过的最高难度" in df_strat_txt:
            farm_strat: Literal["sweep_three_star", "fight_highest", "fixed_stage"] = "fight_highest"
        elif "锁定" in df_strat_txt:
            farm_strat = "fixed_stage"
        else:
            farm_strat = "sweep_three_star"

        team_txt = self.var_fc_team.get() if self._exec_mode == "first_clear" else self.var_df_team.get()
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
            run_count=run_count,
            on_no_sweep_ticket="manual_fight" if "转" in self.var_df_no_ticket.get() else "skip",
            clear_strategy="push_only" if "推图优先" in self.var_fc_strategy.get() else "three_star",
            incomplete_three_star_action="skip_next" if "跳过" in self.var_fc_incomplete.get() else "pause",
            team_build_mode="player_custom" if "自选" in team_txt else "auto_power",
        )

    def _refresh_queue_listbox(self) -> None:
        self._queue_listbox.delete(0, "end")
        for idx, item in enumerate(self._queue_items, start=1):
            self._queue_listbox.insert("end", f"{idx}. {item.summary_line()}")
        self._on_queue_changed(list(self._queue_items))

    def _add_current_to_queue(self) -> None:
        item = self.build_current_item()
        if item is None:
            return
        self._queue_items.append(item)
        self._refresh_queue_listbox()

    def _run_current_immediately(self) -> None:
        item = self.build_current_item()
        if item is not None:
            self._on_run_single_now(item)

    def _remove_selected_queue(self) -> None:
        sel = self._queue_listbox.curselection()
        if sel and 0 <= sel[0] < len(self._queue_items):
            self._queue_items.pop(sel[0])
            self._refresh_queue_listbox()

    def _clear_queue(self) -> None:
        self._queue_items.clear()
        self._refresh_queue_listbox()

    def _move_queue(self, delta: int) -> None:
        sel = self._queue_listbox.curselection()
        if not sel:
            return
        i = sel[0]
        j = i + delta
        if 0 <= j < len(self._queue_items):
            self._queue_items[i], self._queue_items[j] = self._queue_items[j], self._queue_items[i]
            self._refresh_queue_listbox()
            self._queue_listbox.selection_set(j)
