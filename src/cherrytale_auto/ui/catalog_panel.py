from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import ttk

from cherrytale_auto.domain.catalog import CrusadeAreaInfo, CrusadeCatalog, load_crusade_catalog
from cherrytale_auto.ui.theme import (
    BG_INPUT,
    BG_PANEL,
    BG_ROOT,
    BORDER,
    FG_MAIN,
    FG_MUTED,
    FG_SUB,
    FONT_FAMILY,
    MAA_BLUE,
    MAA_BLUE_HOVER,
    SAFE_GREEN,
    make_card_frame,
    make_flat_button,
)


class StageCatalogPanel(tk.Frame):
    """Tab 2: Decompiled 90-chapter / 537-stage Crusade browser + 300-hero attribute table."""

    def __init__(
        self,
        parent: tk.Widget,
        *,
        target_area_var: tk.StringVar,
        on_select_target: Callable[[str], None] | None = None,
        catalog: CrusadeCatalog | None = None,
    ) -> None:
        super().__init__(parent, bg=BG_ROOT)
        self._catalog = catalog or load_crusade_catalog()
        self._target_area_var = target_area_var
        self._on_select_target = on_select_target
        self._displayed_areas: list[CrusadeAreaInfo] = []

        self._var_part_filter = tk.StringVar(value="全部")
        self._var_area_query = tk.StringVar(value="")
        self._var_elem_filter = tk.StringVar(value="全部")
        self._var_hero_query = tk.StringVar(value="")

        self._build_area_card()
        self._build_hero_card()
        self.refresh_areas()
        self.refresh_heroes()

    def _build_area_card(self) -> None:
        total_stages = sum(a.stage_count for a in self._catalog.areas)
        card = make_card_frame(
            self,
            f"讨伐章节索引（反编译 StageAreaData 核验：{len(self._catalog.areas)} 小章 / {total_stages} 关）",
            fill="both",
            expand=True,
        )

        bar = tk.Frame(card, bg=BG_PANEL)
        bar.pack(fill="x", padx=12, pady=(0, 6))

        tk.Label(bar, text="部数：", bg=BG_PANEL, fg=FG_SUB, font=(FONT_FAMILY, 9)).pack(side="left")
        part_cb = ttk.Combobox(
            bar,
            textvariable=self._var_part_filter,
            values=["全部", "第一部", "第二部"],
            state="readonly",
            width=9,
        )
        part_cb.pack(side="left", padx=(2, 10))
        part_cb.bind("<<ComboboxSelected>>", lambda _e: self.refresh_areas())

        tk.Label(bar, text="搜索章节/元素：", bg=BG_PANEL, fg=FG_SUB, font=(FONT_FAMILY, 9)).pack(side="left")
        q_entry = tk.Entry(
            bar,
            textvariable=self._var_area_query,
            width=22,
            bg=BG_INPUT,
            fg=FG_MAIN,
            insertbackground=FG_MAIN,
            relief="flat",
            highlightthickness=1,
            highlightbackground=BORDER,
            font=(FONT_FAMILY, 9),
        )
        q_entry.pack(side="left", padx=(4, 8))
        q_entry.bind("<KeyRelease>", lambda _e: self.refresh_areas())

        make_flat_button(
            bar,
            "设为推图终点目标",
            self._apply_selected_as_target,
            bg=MAA_BLUE,
            active_bg=MAA_BLUE_HOVER,
            font=(FONT_FAMILY, 9, "bold"),
        ).pack(side="right", padx=(6, 0))
        make_flat_button(
            bar,
            "清除终点限制",
            self._clear_target,
        ).pack(side="right")

        self._target_hint = tk.Label(
            card,
            text=self._format_target_hint(),
            bg=BG_PANEL,
            fg=SAFE_GREEN,
            font=(FONT_FAMILY, 8),
            anchor="w",
        )
        self._target_hint.pack(fill="x", padx=12, pady=(0, 4))

        tree_wrap = tk.Frame(card, bg=BG_INPUT)
        tree_wrap.pack(fill="both", expand=True, padx=12, pady=(0, 10))

        cols = ("part", "code", "title", "unlock", "stages", "elements", "chests")
        self.area_tree = ttk.Treeview(
            tree_wrap,
            columns=cols,
            show="headings",
            style="Maa.Treeview",
            height=9,
        )
        headings = {
            "part": ("部数", 70),
            "code": ("代号", 62),
            "title": ("小章节名称", 150),
            "unlock": ("解锁等级", 82),
            "stages": ("关卡数", 66),
            "elements": ("本小章三星元素要求", 180),
            "chests": ("星数宝箱", 110),
        }
        for cid, (label, width) in headings.items():
            self.area_tree.heading(cid, text=label)
            self.area_tree.column(cid, width=width, anchor="center" if cid != "title" else "w")

        yscroll = ttk.Scrollbar(tree_wrap, orient="vertical", command=self.area_tree.yview)
        self.area_tree.configure(yscrollcommand=yscroll.set)
        yscroll.pack(side="right", fill="y")
        self.area_tree.pack(side="left", fill="both", expand=True)
        self.area_tree.bind("<Double-1>", lambda _e: self._apply_selected_as_target())

    def _build_hero_card(self) -> None:
        card = make_card_frame(
            self,
            f"全角色属性表（反编译 RoleInfoData 核验：{len(self._catalog.heroes)} 名角色，用于编队零点击预判）",
            fill="both",
            expand=True,
            pady=(0, 0),
        )

        bar = tk.Frame(card, bg=BG_PANEL)
        bar.pack(fill="x", padx=12, pady=(0, 6))

        tk.Label(bar, text="元素：", bg=BG_PANEL, fg=FG_SUB, font=(FONT_FAMILY, 9)).pack(side="left")
        elem_cb = ttk.Combobox(
            bar,
            textvariable=self._var_elem_filter,
            values=["全部", "火", "水", "风", "土", "光", "暗", "无"],
            state="readonly",
            width=8,
        )
        elem_cb.pack(side="left", padx=(2, 10))
        elem_cb.bind("<<ComboboxSelected>>", lambda _e: self.refresh_heroes())

        tk.Label(bar, text="角色名/职业搜索：", bg=BG_PANEL, fg=FG_SUB, font=(FONT_FAMILY, 9)).pack(side="left")
        h_entry = tk.Entry(
            bar,
            textvariable=self._var_hero_query,
            width=22,
            bg=BG_INPUT,
            fg=FG_MAIN,
            insertbackground=FG_MAIN,
            relief="flat",
            highlightthickness=1,
            highlightbackground=BORDER,
            font=(FONT_FAMILY, 9),
        )
        h_entry.pack(side="left", padx=(4, 8))
        h_entry.bind("<KeyRelease>", lambda _e: self.refresh_heroes())

        tk.Label(
            bar,
            text="说明：出战准备识别到场上角色名时，直接查此表核对三星条件，满足则零点击直接开战",
            bg=BG_PANEL,
            fg=FG_MUTED,
            font=(FONT_FAMILY, 8),
        ).pack(side="right")

        tree_wrap = tk.Frame(card, bg=BG_INPUT)
        tree_wrap.pack(fill="both", expand=True, padx=12, pady=(0, 10))

        cols = ("name", "element", "attack", "job")
        self.hero_tree = ttk.Treeview(
            tree_wrap,
            columns=cols,
            show="headings",
            style="Maa.Treeview",
            height=6,
        )
        for cid, label, width in (
            ("name", "角色简体名称", 210),
            ("element", "元素属性", 100),
            ("attack", "攻击类型", 110),
            ("job", "职业定位", 130),
        ):
            self.hero_tree.heading(cid, text=label)
            self.hero_tree.column(cid, width=width, anchor="w" if cid == "name" else "center")

        yscroll = ttk.Scrollbar(tree_wrap, orient="vertical", command=self.hero_tree.yview)
        self.hero_tree.configure(yscrollcommand=yscroll.set)
        yscroll.pack(side="right", fill="y")
        self.hero_tree.pack(side="left", fill="both", expand=True)

    def _format_target_hint(self) -> str:
        val = self._target_area_var.get().strip()
        if not val:
            return (
                f"当前目标设置：不限（持续推进；注：第二部 1-1 最低需 Lv.{self._catalog.part2_min_unlock_lv} 解锁，"
                "未满 40 级遇等级锁将自动回溯第一部补满三星）"
            )
        parsed = self._catalog.parse_area_spec(val)
        if len(parsed) > 1:
            return (
                f"当前目标队列（BAAS 区间模式）：共 {len(parsed)} 个小章节 "
                f"（{parsed[0].display_name} → {parsed[-1].display_name}，全部完成后自动停机）"
            )
        if len(parsed) == 1:
            matched = parsed[0]
            part_zh = "第一部" if matched.part == "part1" else "第二部"
            return f"当前终点设置：{part_zh} {matched.code}「{matched.title}」（通关第 {matched.stage_count} 关后自动停机）"
        return f"当前终点设置：{val}"

    def refresh_areas(self) -> None:
        for item in self.area_tree.get_children():
            self.area_tree.delete(item)
        self._displayed_areas.clear()

        part_f = self._var_part_filter.get()
        query = self._var_area_query.get().strip().lower()

        for area in self._catalog.areas:
            part_zh = "第一部" if area.part == "part1" else "第二部"
            if part_f != "全部" and part_zh != part_f:
                continue
            elem_str = " / ".join(f"{e}系" for e in area.required_elements) if area.required_elements else "无特定元素"
            chests_str = " / ".join(f"{s}★" for s in area.star_chests)
            hay = f"{part_zh} {area.code} {area.title} lv.{area.unlock_lv} {elem_str}".lower()
            if query and query not in hay:
                continue
            self._displayed_areas.append(area)
            self.area_tree.insert(
                "",
                "end",
                iid=f"{area.part}:{area.code}",
                values=(
                    part_zh,
                    area.code,
                    area.title,
                    f"Lv.{area.unlock_lv}",
                    f"{area.stage_count} 关",
                    elem_str,
                    chests_str,
                ),
            )
        self._target_hint.configure(text=self._format_target_hint())

    def refresh_heroes(self) -> None:
        for item in self.hero_tree.get_children():
            self.hero_tree.delete(item)
        elem_f = self._var_elem_filter.get()
        query = self._var_hero_query.get().strip().lower()
        for name in sorted(self._catalog.heroes):
            info = self._catalog.heroes[name]
            if elem_f != "全部" and info.element != elem_f:
                continue
            hay = f"{info.name} {info.element} {info.attack_type} {info.job}".lower()
            if query and query not in hay:
                continue
            self.hero_tree.insert(
                "",
                "end",
                values=(info.name, info.element or "-", info.attack_type or "-", info.job or "-"),
            )

    def _apply_selected_as_target(self) -> None:
        sel = self.area_tree.selection()
        if not sel:
            return
        iid = sel[0]
        part_raw, code = iid.split(":", 1)
        part_zh = "第一部" if part_raw == "part1" else "第二部"
        target_text = f"{part_zh} {code}"
        self._target_area_var.set(target_text)
        self._target_hint.configure(text=self._format_target_hint())
        if self._on_select_target is not None:
            self._on_select_target(target_text)

    def _clear_target(self) -> None:
        self._target_area_var.set("")
        self._target_hint.configure(text=self._format_target_hint())
        if self._on_select_target is not None:
            self._on_select_target("")
