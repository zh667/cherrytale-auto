from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from typing import Any

from cherrytale_auto.domain.daily_models import (
    ArenaDailyConfig,
    AwardsClaimConfig,
    BanquetIdleConfig,
    MaterialFarmConfig,
    NotificationConfig,
    ROLE_MATERIAL_TYPES,
    RelicFarmConfig,
)
from cherrytale_auto.ui.theme import (
    BG_ELEVATED,
    BG_INPUT,
    BG_PANEL,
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
    make_flat_button,
    make_labeled_combo,
    make_labeled_entry,
)

RELIC_ELEMENTS: tuple[str, ...] = ("火", "水", "风", "土", "光", "暗")


def _make_check(
    parent: tk.Misc,
    text: str,
    var: tk.BooleanVar,
    *,
    fg: str = FG_MAIN,
    bold: bool = False,
) -> tk.Checkbutton:
    cb = tk.Checkbutton(
        parent,
        text=text,
        variable=var,
        bg=BG_PANEL,
        fg=fg,
        activebackground=BG_PANEL,
        activeforeground=fg,
        selectcolor=BG_INPUT,
        font=(FONT_FAMILY, 9, "bold" if bold else "normal"),
        anchor="w",
        bd=0,
        cursor="hand2",
    )
    cb.pack(fill="x", padx=12, pady=2)
    return cb


class DailyTaskSettingsState:
    """Holds Tkinter variables & renders clean progressive gear panels for all daily routine tasks."""

    def __init__(self) -> None:
        # 1. Banquet & Idle supplies
        self.var_eat_banquet = tk.BooleanVar(value=True)
        self.var_banquet_diamond_invite = tk.BooleanVar(value=False)  # Explicit opt-in switch!
        self.var_claim_training = tk.BooleanVar(value=True)
        self.var_claim_grandline_supply = tk.BooleanVar(value=True)
        self.var_claim_top_pvp_orb = tk.BooleanVar(value=True)

        # 2. Material stages (7 role materials)
        self.material_vars: dict[str, tk.BooleanVar] = {
            m: tk.BooleanVar(value=(m in ("经验书挑战", "礼物挑战"))) for m in ROLE_MATERIAL_TYPES
        }
        self.var_mat_count = tk.StringVar(value="5")
        self.var_mat_strategy = tk.StringVar(value="一键扫荡已三星关卡（极速零损耗）")
        self.var_mat_team = tk.StringVar(value="一键组队（战力优先 + 按条件配队）")

        # 3. Advent Relics (6 elements x 物理/魔法)
        self.relic_elem_vars: dict[str, tk.BooleanVar] = {
            el: tk.BooleanVar(value=(el == "火")) for el in RELIC_ELEMENTS
        }
        self.var_relic_phys = tk.BooleanVar(value=True)
        self.var_relic_magic = tk.BooleanVar(value=False)
        self.var_relic_count = tk.StringVar(value="5")
        self.var_relic_strategy = tk.StringVar(value="一键扫荡已三星关卡")
        self.var_relic_no_ticket = tk.StringVar(value="安全跳过并标明原因（推荐）")
        self.var_relic_team = tk.StringVar(value="一键组队（战力优先 + 按条件配队）")

        # 4. Coliseum Arena 3 modes
        self.var_arena_yimo = tk.BooleanVar(value=True)
        self.var_yimo_team = tk.StringVar(value="一键组队（默认最高战力）")
        self.var_yimo_boxes = tk.BooleanVar(value=True)
        self.var_arena_pvp = tk.BooleanVar(value=True)
        self.var_arena_wudou = tk.BooleanVar(value=True)
        self.var_arena_max_refresh = tk.StringVar(value="5")
        self.var_arena_all_stronger = tk.StringVar(value="挑全场最低战力打完日常次数（最优收益）")

        # 5. Zero-diamond Awards
        self.var_aw_missions = tk.BooleanVar(value=True)
        self.var_aw_mail = tk.BooleanVar(value=True)
        self.var_aw_welfare = tk.BooleanVar(value=True)
        self.var_aw_free_pack = tk.BooleanVar(value=True)
        self.var_aw_friends = tk.BooleanVar(value=True)
        self.var_aw_guild_sign = tk.BooleanVar(value=True)
        self.var_aw_guild_gold = tk.BooleanVar(value=True)
        self.var_aw_guild_mine = tk.BooleanVar(value=True)
        self.var_aw_ceremony = tk.BooleanVar(value=True)

        # 6. MAA-style Windows Toast Notification & Report
        self.var_win_toast = tk.BooleanVar(value=True)
        self.var_toast_sound = tk.BooleanVar(value=True)
        self.var_show_report_dlg = tk.BooleanVar(value=True)

    def render_banquet_idle(self, body: tk.Frame) -> None:
        _make_check(body, "享用宴席免费体力餐（06:10~13:59 / 14:00~06:00）", self.var_eat_banquet, bold=True)
        _make_check(
            body,
            "⚡ 可选：启用宴席「一键邀请好友」（每顿耗 7~31 钻多领 48 体力）",
            self.var_banquet_diamond_invite,
            fg=WARN_AMBER,
        )
        tk.Frame(body, bg=BORDER, height=1).pack(fill="x", padx=12, pady=6)
        _make_check(body, "锻炼草人：一键领取挂机角色经验值（零消耗）", self.var_claim_training)
        _make_check(body, "辉煌航迹：领取船舱「搜集物资」挂机产出（24h上限）", self.var_claim_grandline_supply)
        _make_check(body, "荣耀之巅：领取每小时累积宝珠宝箱（Lv.30）", self.var_claim_top_pvp_orb)
        tk.Label(
            body,
            text="说明：把此项排在队列最前面，可先把免费体力领到手再去刷遗迹/讨伐。默认关闭钻石邀请（0 钻白嫖 120 体力）。",
            bg=BG_PANEL,
            fg=FG_SUB,
            font=(FONT_FAMILY, 8),
            justify="left",
            wraplength=315,
            anchor="w",
        ).pack(fill="x", padx=12, pady=8)

    def render_material(self, body: tk.Frame) -> None:
        hdr = tk.Frame(body, bg=BG_PANEL)
        hdr.pack(fill="x", padx=12, pady=(4, 2))
        tk.Label(hdr, text="选择要刷的角色素材类型：", bg=BG_PANEL, fg=FG_SUB, font=(FONT_FAMILY, 9)).pack(side="left")
        make_flat_button(
            hdr,
            "全选",
            lambda: [v.set(True) for v in self.material_vars.values()],
            padx=6,
            pady=1,
        ).pack(side="right")

        grid = tk.Frame(body, bg=BG_PANEL)
        grid.pack(fill="x", padx=12, pady=2)
        for idx, m_name in enumerate(ROLE_MATERIAL_TYPES):
            cb = tk.Checkbutton(
                grid,
                text=m_name.replace("挑战", ""),
                variable=self.material_vars[m_name],
                bg=BG_PANEL,
                fg=FG_MAIN,
                activebackground=BG_PANEL,
                selectcolor=BG_INPUT,
                font=(FONT_FAMILY, 9),
                bd=0,
            )
            cb.grid(row=idx // 4, column=idx % 4, sticky="w", padx=(0, 8), pady=2)

        cfg_box = tk.Frame(body, bg=BG_PANEL)
        cfg_box.pack(fill="x", padx=12, pady=6)
        make_labeled_combo(
            cfg_box,
            "刷取策略",
            self.var_mat_strategy,
            ["一键扫荡已三星关卡（极速零损耗）", "打能打过的最高难度优先（未三星看条件手打）"],
            width=23,
        )
        make_labeled_entry(cfg_box, "每种次数 (0=刷满)：", self.var_mat_count, width=8)
        make_labeled_combo(
            cfg_box,
            "手打阵容",
            self.var_mat_team,
            ["一键组队（战力优先 + 按条件配队）", "玩家自选阵容（保留当前编队）"],
            width=23,
        )
        tk.Label(
            body,
            text="反编译验证：素材关卡不耗体力（0体），且扫荡不消耗扫荡券！如需开荒「元素试炼塔」，可在顶部「总关卡选择器」中选择。",
            bg=BG_PANEL,
            fg=INFO_CYAN,
            font=(FONT_FAMILY, 8),
            justify="left",
            wraplength=315,
            anchor="w",
        ).pack(fill="x", padx=12, pady=4)

    def render_relic(self, body: tk.Frame) -> None:
        tk.Label(
            body,
            text="勾选遗迹属性与伤害类型（自由组合）：",
            bg=BG_PANEL,
            fg=FG_SUB,
            font=(FONT_FAMILY, 9),
            anchor="w",
        ).pack(fill="x", padx=12, pady=(4, 2))

        el_row = tk.Frame(body, bg=BG_PANEL)
        el_row.pack(fill="x", padx=12)
        for el in RELIC_ELEMENTS:
            tk.Checkbutton(
                el_row,
                text=f"{el}",
                variable=self.relic_elem_vars[el],
                bg=BG_PANEL,
                fg=FG_MAIN,
                activebackground=BG_PANEL,
                selectcolor=BG_INPUT,
                font=(FONT_FAMILY, 9),
                bd=0,
            ).pack(side="left", padx=(0, 6))

        dt_row = tk.Frame(body, bg=BG_PANEL)
        dt_row.pack(fill="x", padx=12, pady=(2, 4))
        tk.Checkbutton(
            dt_row,
            text="物理遗迹",
            variable=self.var_relic_phys,
            bg=BG_PANEL,
            fg=FG_MAIN,
            activebackground=BG_PANEL,
            selectcolor=BG_INPUT,
            font=(FONT_FAMILY, 9),
            bd=0,
        ).pack(side="left", padx=(0, 12))
        tk.Checkbutton(
            dt_row,
            text="魔法遗迹",
            variable=self.var_relic_magic,
            bg=BG_PANEL,
            fg=FG_MAIN,
            activebackground=BG_PANEL,
            selectcolor=BG_INPUT,
            font=(FONT_FAMILY, 9),
            bd=0,
        ).pack(side="left")

        cfg_box = tk.Frame(body, bg=BG_PANEL)
        cfg_box.pack(fill="x", padx=12, pady=4)
        make_labeled_combo(
            cfg_box,
            "刷取策略",
            self.var_relic_strategy,
            ["一键扫荡已三星关卡", "打能打过的最高难度优先（未三星手打）"],
            width=23,
        )
        make_labeled_entry(cfg_box, "每种次数 (0=清体)：", self.var_relic_count, width=8)
        make_labeled_combo(
            cfg_box,
            "无扫荡券",
            self.var_relic_no_ticket,
            ["安全跳过并标明原因（推荐）", "自动转进图手打完成次数"],
            width=23,
        )
        make_labeled_combo(
            cfg_box,
            "手打阵容",
            self.var_relic_team,
            ["一键组队（战力优先 + 按条件配队）", "玩家自选阵容（保留当前编队）"],
            width=23,
        )

    def render_arena(self, body: tk.Frame) -> None:
        _make_check(body, "失控炼成阵（每日免费 5 次 · 01:00~23:00）", self.var_arena_yimo, bold=True)
        y_box = tk.Frame(body, bg=BG_PANEL)
        y_box.pack(fill="x", padx=12)
        make_labeled_combo(
            y_box,
            "炼成阵阵容",
            self.var_yimo_team,
            ["一键组队（默认最高战力）", "玩家自选阵容（保留当前编队）"],
            width=22,
        )
        _make_check(body, "顺手领取炼成阵全服讨伐宝箱（3 份）", self.var_yimo_boxes)

        tk.Frame(body, bg=BORDER, height=1).pack(fill="x", padx=12, pady=6)
        _make_check(body, "竞技场（只挑比我方战力低的对手）", self.var_arena_pvp, bold=True)
        _make_check(body, "天命对决（只挑比我方战力低的对手 · 自动翻牌）", self.var_arena_wudou, bold=True)

        p_box = tk.Frame(body, bg=BG_PANEL)
        p_box.pack(fill="x", padx=12, pady=4)
        make_labeled_entry(p_box, "最多刷新 (次)：", self.var_arena_max_refresh, width=8)
        make_labeled_combo(
            p_box,
            "全比我高时",
            self.var_arena_all_stronger,
            ["挑全场最低战力打完日常次数（最优收益）", "直接安全跳过（保竞技场连胜）"],
            width=22,
        )
        tk.Label(
            body,
            text="安全保证：严格只用每日免费次数，0 次时立刻收工，绝不花钻买门票。",
            bg=BG_PANEL,
            fg=SAFE_GREEN,
            font=(FONT_FAMILY, 8),
            justify="left",
            wraplength=315,
            anchor="w",
        ).pack(fill="x", padx=12, pady=4)

    def render_universal_summary(
        self,
        body: tk.Frame,
        items: list[Any],
        on_open_selector: Callable[[], None],
    ) -> None:
        tk.Label(
            body,
            text=f"当前已配置总关卡任务：{len(items)} 项",
            bg=BG_PANEL,
            fg=INFO_CYAN,
            font=(FONT_FAMILY, 9, "bold"),
            anchor="w",
        ).pack(fill="x", padx=12, pady=(8, 4))

        for idx, it in enumerate(items[:6], start=1):
            tk.Label(
                body,
                text=f"{idx}. {it.summary_line()}",
                bg=BG_ELEVATED,
                fg=FG_MAIN,
                font=(FONT_FAMILY, 8),
                anchor="w",
                padx=8,
                pady=4,
                wraplength=305,
                justify="left",
            ).pack(fill="x", padx=12, pady=2)

        make_flat_button(
            body,
            "🗺️ 打开「总关卡选择器」搜索/添加关卡",
            on_open_selector,
            bg=MAA_BLUE,
            active_bg=MAA_BLUE_HOVER,
            font=(FONT_FAMILY, 9, "bold"),
            pady=8,
        ).pack(fill="x", padx=12, pady=10)

    def render_awards(self, body: tk.Frame) -> None:
        _make_check(body, "日常 / 周常任务与活跃宝箱 + 成就一键领取", self.var_aw_missions, bold=True)
        _make_check(body, "信箱：未读奖励邮件一键领取", self.var_aw_mail, bold=True)
        _make_check(body, "福利 / 15日签到 / 7日登入 / 在线奖励", self.var_aw_welfare)
        _make_check(body, "商城：仅领每日「免费」特惠礼（严格0钻）", self.var_aw_free_pack)
        _make_check(body, "好友：一键赠送与收取友情点/体力", self.var_aw_friends)
        _make_check(body, "公会：每日免费宾果格子签到", self.var_aw_guild_sign)
        _make_check(body, "公会：初级金币捐献（5000金币 · 禁钻石档）", self.var_aw_guild_gold)
        _make_check(body, "公会：收取已完成挖矿奖励", self.var_aw_guild_mine)
        _make_check(body, "盛典 / 嘉年华 / 征途指引 / 冒险里程免费档", self.var_aw_ceremony)

    def render_notification_extras(
        self,
        parent: tk.Frame,
        on_test_toast: Callable[[], None],
        on_show_last_report: Callable[[], None],
    ) -> None:
        tk.Frame(parent, bg=BORDER, height=1).pack(fill="x", pady=8)
        _make_check(parent, "🔔 任务结束发送 Windows 系统通知（MAA 样式）", self.var_win_toast, bold=True)
        _make_check(parent, "🔊 发送系统通知时伴随提示音", self.var_toast_sound)
        _make_check(parent, "📊 任务结束自动弹出详细战报窗口（含未做原因）", self.var_show_report_dlg)

        row = tk.Frame(parent, bg=BG_PANEL)
        row.pack(fill="x", padx=12, pady=8)
        make_flat_button(row, "🔔 测试 Windows 通知", on_test_toast, padx=10, pady=5).pack(
            side="left", padx=(0, 6)
        )
        make_flat_button(row, "📋 查看上次详细战报", on_show_last_report, padx=10, pady=5).pack(
            side="left"
        )

    def build_banquet_config(self) -> BanquetIdleConfig:
        return BanquetIdleConfig(
            eat_banquet=bool(self.var_eat_banquet.get()),
            allow_banquet_diamond_invite=bool(self.var_banquet_diamond_invite.get()),
            claim_training_dummy=bool(self.var_claim_training.get()),
            claim_grandline_supply=bool(self.var_claim_grandline_supply.get()),
            claim_top_pvp_orb=bool(self.var_claim_top_pvp_orb.get()),
        )

    def build_material_config(self) -> MaterialFarmConfig:
        chosen = [m for m, v in self.material_vars.items() if v.get()]
        cnt = int(self.var_mat_count.get().strip() or "5")
        return MaterialFarmConfig(
            selected_areas=chosen,
            count_per_area=max(cnt, 0),
            strategy="fight_highest" if "最高难度" in self.var_mat_strategy.get() else "sweep_three_star",
            team_build_mode="player_custom" if "自选" in self.var_mat_team.get() else "auto_power",
        )

    def build_relic_config(self) -> RelicFarmConfig:
        areas: list[str] = []
        for el, v in self.relic_elem_vars.items():
            if not v.get():
                continue
            if self.var_relic_phys.get():
                areas.append(f"{el}之遗迹(物理)")
            if self.var_relic_magic.get():
                areas.append(f"{el}之遗迹(魔法)")
        cnt = int(self.var_relic_count.get().strip() or "5")
        return RelicFarmConfig(
            selected_areas=areas,
            count_per_area=max(cnt, 0),
            strategy="fight_highest" if "最高难度" in self.var_relic_strategy.get() else "sweep_three_star",
            on_no_sweep_ticket="manual_fight" if "转" in self.var_relic_no_ticket.get() else "skip",
            team_build_mode="player_custom" if "自选" in self.var_relic_team.get() else "auto_power",
        )

    def build_arena_config(self) -> ArenaDailyConfig:
        ref = int(self.var_arena_max_refresh.get().strip() or "5")
        return ArenaDailyConfig(
            enable_yimo=bool(self.var_arena_yimo.get()),
            yimo_team_mode="player_custom" if "自选" in self.var_yimo_team.get() else "auto_power",
            yimo_claim_boxes=bool(self.var_yimo_boxes.get()),
            enable_pvp=bool(self.var_arena_pvp.get()),
            enable_wudou=bool(self.var_arena_wudou.get()),
            max_refresh_times=max(min(ref, 15), 0),
            on_all_opponents_stronger=(
                "skip_keep_streak" if "保竞技场连胜" in self.var_arena_all_stronger.get() else "fight_lowest"
            ),
        )

    def build_awards_config(self) -> AwardsClaimConfig:
        return AwardsClaimConfig(
            claim_daily_weekly_missions=bool(self.var_aw_missions.get()),
            claim_mail=bool(self.var_aw_mail.get()),
            claim_welfare_checkins=bool(self.var_aw_welfare.get()),
            claim_free_gift_pack=bool(self.var_aw_free_pack.get()),
            claim_friend_gifts=bool(self.var_aw_friends.get()),
            claim_guild_signin=bool(self.var_aw_guild_sign.get()),
            claim_guild_gold_donate=bool(self.var_aw_guild_gold.get()),
            claim_guild_mining=bool(self.var_aw_guild_mine.get()),
            claim_ceremony_pass=bool(self.var_aw_ceremony.get()),
        )

    def build_notification_config(self) -> NotificationConfig:
        return NotificationConfig(
            enable_windows_toast=bool(self.var_win_toast.get()),
            play_sound=bool(self.var_toast_sound.get()),
            show_report_dialog=bool(self.var_show_report_dlg.get()),
        )
