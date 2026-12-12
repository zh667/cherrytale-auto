from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from cherrytale_auto.domain.daily_models import (
    ROLE_MATERIAL_TYPES,
    ArenaDailyConfig,
    AwardsClaimConfig,
    BanquetIdleConfig,
    MaterialFarmConfig,
    NotificationConfig,
    RelicFarmConfig,
)
from cherrytale_auto.ui.theme import DARK_TOKENS, ThemeTokens
from cherrytale_auto.ui.widgets import CodexChipGroup, CodexSwitch, SettingsGroupCard

RELIC_ELEMENTS: tuple[str, ...] = ("火", "水", "风", "土", "光", "暗")

POST_ACTION_LABELS: dict[str, str] = {
    "完成后：停留在当前界面": "none",
    "完成后：安全返回游戏主页": "return_home",
    "完成后：播放系统提示音": "beep",
}

CRUSADE_PART_OPTS = ["自动（优先第一部）", "只推第一部", "只推第二部"]
CRUSADE_START_OPTS = ["推进当前 / 最新主线", "从头查漏补星（1-1 起）"]
CRUSADE_STRAT_OPTS = ["三星优先（达成全部条件）", "推图优先（过关就行）"]
CRUSADE_INCOMP_OPTS = ["直接暂停（推荐）", "本轮跳过继续下一关"]
CRUSADE_TEAM_OPTS = ["一键组队（战力优先）", "玩家自选固定阵容"]


def is_sweep_from_start_text(val: str) -> bool:
    s = val.strip()
    return s.startswith("sweep") or "从头" in s or "补星" in s


def is_push_only_text(val: str) -> bool:
    s = val.strip()
    return s.startswith("push_only") or "推图优先" in s


def is_skip_next_text(val: str) -> bool:
    s = val.strip()
    return s.startswith("skip_next") or "跳过" in s


def is_player_custom_text(val: str) -> bool:
    s = val.strip()
    return s.startswith("player_custom") or "自选" in s


class ValueBox:
    """Lightweight observable value wrapper preserving clean `.get()` / `.set()` compatibility."""

    def __init__(self, initial: Any, on_change: Callable[[], None] | None = None) -> None:
        self._val = initial
        self._callbacks: list[Callable[[], None]] = [on_change] if on_change else []

    def get(self) -> Any:
        return self._val

    def set(self, val: Any) -> None:
        if self._val != val:
            self._val = val
            for cb in self._callbacks:
                cb()

    def subscribe(self, cb: Callable[[], None]) -> None:
        self._callbacks.append(cb)


class DailyTaskSettingsState(QObject):
    """State store + conflict-free Codex grouped settings builders for all task modules."""

    changed = Signal()

    def __init__(self) -> None:
        super().__init__()
        emit = self.changed.emit

        # 1. Banquet & Idle supplies
        self.var_eat_banquet = ValueBox(True, emit)
        self.var_banquet_diamond_invite = ValueBox(False, emit)
        self.var_claim_training = ValueBox(True, emit)
        self.var_claim_grandline_supply = ValueBox(True, emit)
        self.var_claim_top_pvp_orb = ValueBox(True, emit)

        # 2. Material stages
        self.material_vars: dict[str, ValueBox] = {
            m: ValueBox(m in ("经验书挑战", "礼物挑战"), emit) for m in ROLE_MATERIAL_TYPES
        }
        self.var_mat_count = ValueBox(5, emit)
        self.var_mat_strategy = ValueBox("一键扫荡已三星关卡（极速零损耗）", emit)
        self.var_mat_team = ValueBox("一键组队（战力优先 + 按条件配队）", emit)

        # 3. Advent Relics
        self.relic_elem_vars: dict[str, ValueBox] = {
            el: ValueBox(el == "火", emit) for el in RELIC_ELEMENTS
        }
        self.var_relic_phys = ValueBox(True, emit)
        self.var_relic_magic = ValueBox(False, emit)
        self.var_relic_count = ValueBox(5, emit)
        self.var_relic_strategy = ValueBox("一键扫荡已三星关卡", emit)
        self.var_relic_no_ticket = ValueBox("安全跳过并标明原因（推荐）", emit)
        self.var_relic_team = ValueBox("一键组队（战力优先 + 按条件配队）", emit)

        # 4. Coliseum Arena
        self.var_arena_yimo = ValueBox(True, emit)
        self.var_yimo_team = ValueBox("一键组队（默认最高战力）", emit)
        self.var_yimo_boxes = ValueBox(True, emit)
        self.var_arena_pvp = ValueBox(True, emit)
        self.var_arena_wudou = ValueBox(True, emit)
        self.var_arena_max_refresh = ValueBox(5, emit)
        self.var_arena_all_stronger = ValueBox("挑全场最低战力打完日常次数（最优收益）", emit)

        # 5. Zero-diamond Awards
        self.var_aw_missions = ValueBox(True, emit)
        self.var_aw_mail = ValueBox(True, emit)
        self.var_aw_welfare = ValueBox(True, emit)
        self.var_aw_free_pack = ValueBox(True, emit)
        self.var_aw_friends = ValueBox(True, emit)
        self.var_aw_guild_sign = ValueBox(True, emit)
        self.var_aw_guild_gold = ValueBox(True, emit)
        self.var_aw_guild_mine, self.var_aw_guild_team = ValueBox(True, emit), ValueBox(True, emit)
        self.var_aw_ceremony = ValueBox(True, emit)

        # 6. Windows Toast Notification & Report
        self.var_win_toast = ValueBox(True, emit)
        self.var_toast_sound = ValueBox(True, emit)
        self.var_show_report_dlg = ValueBox(True, emit)

    def summary_for(self, key: str, app_state: Any) -> tuple[str, str]:
        if key == "wakeup":
            return ("从登录页、公告弹窗或大厅自动导航至目标玩法", "自动导航")
        if key == "banquet_idle":
            if not self.var_eat_banquet.get():
                return ("仅收取锻炼草人经验 · 航迹船舱物资 · 荣耀宝珠", "免宴席")
            inv = "含好友邀请(7~31钻)" if self.var_banquet_diamond_invite.get() else "免费独享 0 钻"
            return (f"宴席体力({inv}) · 锻炼草人 · 航迹船舱物资 · 荣耀宝珠", inv)
        if key == "material":
            chosen = [m.replace("挑战", "") for m, v in self.material_vars.items() if v.get()]
            names = "、".join(chosen[:3]) + (f" 等{len(chosen)}类" if len(chosen) > 3 else "")
            strat = "最高难度手打" if "最高难度" in str(self.var_mat_strategy.get()) else "三星扫荡"
            cnt = int(self.var_mat_count.get() or 0)
            return (
                f"{names or '未选素材'} · {strat} {'刷满' if cnt == 0 else f'×{cnt}'}（0 体力 · 免扫荡券）",
                f"{len(chosen)} 类",
            )
        if key == "relic":
            cfg = self.build_relic_config()
            cnt_zh = "清体" if cfg.count_per_area == 0 else f"×{cfg.count_per_area}"
            strat = "最高难度手打" if cfg.strategy == "fight_highest" else "三星扫荡"
            names = "、".join(cfg.selected_areas[:2]) + (
                f" 等{len(cfg.selected_areas)}处" if len(cfg.selected_areas) > 2 else ""
            )
            return (f"{names or '未选遗迹'} · {strat} {cnt_zh}", f"{len(cfg.selected_areas)} 处")
        if key == "arena":
            modes = [
                lbl
                for flag, lbl in (
                    (self.var_arena_yimo, "失控炼成阵"),
                    (self.var_arena_pvp, "竞技场"),
                    (self.var_arena_wudou, "天命对决"),
                )
                if flag.get()
            ]
            fb = "保连胜跳过" if "保竞技场连胜" in str(self.var_arena_all_stronger.get()) else "全高挑最低"
            return (f"{' / '.join(modes) or '未启用子项'} · 优先挑低战力（{fb}）", f"{len(modes)} 模式")
        if key == "crusade":
            is_sweep = is_sweep_from_start_text(str(app_state.var_sweep_mode.get()))
            is_push = (not is_sweep) and is_push_only_text(str(app_state.var_clear_strategy.get()))
            mode = "从头补星" if is_sweep else "推进最新"
            strat = "推图优先(过关即进)" if is_push else "三星优先"
            tgt = str(app_state.var_target_area.get()).strip() or "持续推进"
            return (f"{mode} · {strat} · 终点：{tgt}", "推图优先" if is_push else "三星优先")
        if key == "universal_stages":
            items = app_state._get_universal_queue_items()
            if not items:
                return ("可在「总关卡选择」页搜索或分级添加任意玩法关卡队列", "0 项")
            preview = " → ".join(it.area_name for it in items[:2])
            return (f"队列：{preview}" + (f" 等 {len(items)} 项" if len(items) > 2 else ""), f"{len(items)} 项")
        if key == "awards":
            flags = [box for name, box in vars(self).items() if name.startswith("var_aw_")]
            text = "日常周常 · 邮件 · 福利签到 · 好友收送 · 公会签到与每日一次捐献 · 挖矿"
            return (text, f"{sum(1 for f in flags if f.get())}/{len(flags)} 项")
        if key == "chests":
            return ("识别章节右下角 6★ / 12★ / 18★ 星数宝箱红点并自动领取", "红点核验")
        if key == "guard":
            return ("点击前复核钻石/购买禁词 · 体力不足或吃药弹窗即停 · 断线自动重连", "永久锁定")
        return ("配置任务参数", "")

    @staticmethod
    def _bind_switch(box: ValueBox, tokens: ThemeTokens, parent: QWidget) -> CodexSwitch:
        sw = CodexSwitch(bool(box.get()), tokens=tokens, parent=parent)
        sw.toggled.connect(box.set)
        return sw

    @staticmethod
    def _bind_combo(box: ValueBox, options: list[str], parent: QWidget, width: int = 260) -> QComboBox:
        cb = QComboBox(parent)
        cb.setFixedWidth(width)
        cb.addItems(options)
        cur = str(box.get())
        if cur in options:
            cb.setCurrentText(cur)
        cb.currentTextChanged.connect(box.set)
        return cb

    @staticmethod
    def _bind_spin(box: ValueBox, low: int, high: int, parent: QWidget, suffix: str = "") -> QSpinBox:
        sp = QSpinBox(parent)
        sp.setRange(low, high)
        sp.setFixedWidth(110)
        if suffix:
            sp.setSuffix(suffix)
        sp.setValue(int(box.get() or 0))
        sp.valueChanged.connect(box.set)
        return sp

    def build_editor_widget(
        self,
        key: str,
        app_state: Any,
        *,
        tokens: ThemeTokens = DARK_TOKENS,
        parent: QWidget | None = None,
    ) -> QWidget:
        host = QWidget(parent)
        lay = QVBoxLayout(host)
        lay.setContentsMargins(16, 12, 16, 14)
        lay.setSpacing(10)
        card = SettingsGroupCard(host)
        lay.addWidget(card)

        if key == "wakeup":
            card.add_row(
                "自动唤醒并关闭非消费弹窗",
                "处于标题页、公告或主界面大厅时，自动安全关闭公告并导航进入目标模块。",
                self._bind_switch(app_state.var_enable_wakeup, tokens, card),
                tokens=tokens,
            )
        elif key == "banquet_idle":
            sw_eat = self._bind_switch(self.var_eat_banquet, tokens, card)
            sw_inv = self._bind_switch(self.var_banquet_diamond_invite, tokens, card)
            card.add_row(
                "宴席免费体力餐",
                "每日 06:10~13:59 与 14:00~06:00 免费独享 120 体力（0 钻石消耗）。",
                sw_eat,
                tokens=tokens,
            )
            row_inv = card.add_row(
                "可选：宴席「一键邀请好友」",
                "仅在开启上方宴席时生效；每顿额外消耗 7~31 钻石多领 48 体力，默认关闭。",
                sw_inv,
                tokens=tokens,
            )

            def _sync_banquet(eat_on: bool) -> None:
                if not eat_on and sw_inv.isChecked():
                    sw_inv.setChecked(False, emit=True)
                card.set_row_visible(row_inv, eat_on)

            sw_eat.toggled.connect(_sync_banquet)
            _sync_banquet(sw_eat.isChecked())

            card.add_row("锻炼草人挂机经验", "零消耗一键收取草人累积的角色经验值。",
                         self._bind_switch(self.var_claim_training, tokens, card), tokens=tokens)
            card.add_row("辉煌航迹船舱物资 & 荣耀之巅宝珠", "顺手收取船舱 24h 搜集物资与荣耀之巅每小时挂机宝珠宝箱。",
                         self._bind_switch(self.var_claim_grandline_supply, tokens, card), tokens=tokens)
        elif key == "material":
            self._populate_material_rows(card, tokens)
        elif key == "relic":
            self._populate_relic_rows(card, tokens)
        elif key == "arena":
            self._populate_arena_rows(card, tokens)
        elif key == "crusade":
            self._populate_crusade_rows(card, app_state, tokens)
        elif key == "universal_stages":
            items = app_state._get_universal_queue_items()
            btn = QPushButton("前往总关卡选择器", card)
            btn.setObjectName("AccentBtn")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda: app_state.switch_tab("selector"))
            card.add_row(
                f"当前已排入 {len(items)} 项自定义关卡任务",
                "可在「总关卡选择」中搜索 7 大玩法的任意副本，自由设定首次开图或日常刷取次数。",
                btn,
                tokens=tokens,
            )
        elif key == "awards":
            for title, sub, box in (
                ("日常 / 周常任务与成就", "一键收取每日活跃度、周常宝箱与成就进度奖励。", self.var_aw_missions),
                ("信箱未读奖励邮件", "一键领取所有带附件奖励的系统与活动邮件。", self.var_aw_mail),
                ("福利签到与登入活动", "福利页亮角标的页签：15 日签到、7 日登入、期间登入、成长应援/冒险里程免费档。", self.var_aw_welfare),
                ("特惠礼包每日免费钻石与免费礼", "领「钻石」页的每日免费钻石；免费礼包每档点一次，等级/VIP 不够写进战报。", self.var_aw_free_pack),
                ("好友一键赠送与收取", "收送友情点与好友体力。", self.var_aw_friends),
                ("公会宾果签到", "完成每日免费宾果格签到并领取连线奖励。", self.var_aw_guild_sign),
                ("公会初级金币捐献", "每天只捐一次 5,000 金币初级捐献（顺带领贡献奖励宝箱），封锁 50/200 钻捐献。", self.var_aw_guild_gold),
                ("公会挖矿（个人）", "领取挖完的队伍，再点「一键挖矿」派出（不点 100 钻刷新）。", self.var_aw_guild_mine),
                ("公会团队挖矿上阵", "逐个打开招人中的团队项目点空位，有等级够的指定英雄就上阵；都不够时约花 2 分钟。", self.var_aw_guild_team),
                ("盛典 / 征途指引 / 冒险里程", "领取通行证与征途中的免费档位奖励。", self.var_aw_ceremony),
            ):
                card.add_row(title, sub, self._bind_switch(box, tokens, card), tokens=tokens)
        elif key == "chests":
            card.add_row(
                "自动领取章节右下角星数宝箱",
                "精准识别 6★ / 12★ / 18★ 宝箱右上角红点（避开 18★ 宝箱红盖贴图误判）。",
                self._bind_switch(app_state.var_claim_chests, tokens, card),
                tokens=tokens,
            )
        elif key == "guard":
            sp = QSpinBox(card)
            sp.setRange(1, 10)
            sp.setFixedWidth(110)
            sp.setSuffix(" 次")
            sp.setValue(int(str(app_state.var_max_defeats.get() or "2")))
            sp.valueChanged.connect(lambda v: app_state.var_max_defeats.set(str(v)))
            card.add_row(
                "钻石与消费硬护栏（Fail-Closed 永久生效）",
                "点击前对整屏与落点半径复核钻石/召唤石/购买/礼包禁词；遇体力耗尽或吃药框即刻停机。",
                CodexSwitch(True, locked=True, tokens=tokens, parent=card),
                tokens=tokens,
            )
            card.add_row("连续战败安全停机阈值", "连续战败达到该次数时自动暂停，防止无效损耗。", sp, tokens=tokens)
        return host

    def _populate_material_rows(self, card: SettingsGroupCard, tokens: ThemeTokens) -> None:
        opts = [(m, m.replace("挑战", "")) for m in ROLE_MATERIAL_TYPES]
        sel = {m for m, v in self.material_vars.items() if v.get()}
        chips = CodexChipGroup(opts, sel, columns=4, tokens=tokens, parent=card)
        chips.changed.connect(
            lambda: [box.set(m in set(chips.selected_keys())) for m, box in self.material_vars.items()]
        )
        blk = QWidget(card)
        bl = QVBoxLayout(blk)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(8)
        top = QHBoxLayout()
        lbl = QLabel("角色素材类型（反编译核验：0 体力且免扫荡券）", blk)
        lbl.setStyleSheet("font-weight: 600; font-size: 13px;")
        top.addWidget(lbl)
        top.addStretch(1)
        btn_all = QPushButton("全选", blk)
        btn_all.setObjectName("SubtleTextBtn")
        btn_all.clicked.connect(chips.select_all)
        top.addWidget(btn_all)
        bl.addLayout(top)
        bl.addWidget(chips)
        card.add_block(blk)

        cb_strat = self._bind_combo(
            self.var_mat_strategy,
            ["一键扫荡已三星关卡（极速零损耗）", "打能打过的最高难度优先（未三星看条件手打）"],
            card,
            290,
        )
        card.add_row("刷取策略", "已三星直接扫荡，或挑战能打过的最高难度（未三星自动看条件配队手打）。", cb_strat, tokens=tokens)
        card.add_row("每种刷取次数", "设为 0 表示刷完该素材今日全部剩余免费次数。",
                     self._bind_spin(self.var_mat_count, 0, 99, card, " 次"), tokens=tokens)
        row_team = card.add_row(
            "手打时出战编队",
            "仅在手打推进未三星难度时生效；纯扫荡模式无需编队。",
            self._bind_combo(self.var_mat_team, ["一键组队（战力优先 + 按条件配队）", "玩家自选阵容（保留当前编队）"], card, 290),
            tokens=tokens,
        )
        cb_strat.currentTextChanged.connect(lambda t: card.set_row_visible(row_team, "最高难度" in t))
        card.set_row_visible(row_team, "最高难度" in cb_strat.currentText())

    def _populate_relic_rows(self, card: SettingsGroupCard, tokens: ThemeTokens) -> None:
        el_chips = CodexChipGroup(
            [(el, f"{el}属性") for el in RELIC_ELEMENTS],
            {el for el, v in self.relic_elem_vars.items() if v.get()},
            columns=6, tokens=tokens, parent=card,
        )
        dt_chips = CodexChipGroup(
            [("phys", "物理遗迹"), ("magic", "魔法遗迹")],
            {k for k, v in (("phys", self.var_relic_phys), ("magic", self.var_relic_magic)) if v.get()},
            columns=2, tokens=tokens, parent=card,
        )

        def _sync_relic() -> None:
            es, ds = set(el_chips.selected_keys()), set(dt_chips.selected_keys())
            for el, box in self.relic_elem_vars.items():
                box.set(el in es)
            self.var_relic_phys.set("phys" in ds)
            self.var_relic_magic.set("magic" in ds)

        el_chips.changed.connect(_sync_relic)
        dt_chips.changed.connect(_sync_relic)
        blk = QWidget(card)
        bl = QVBoxLayout(blk)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(8)
        lbl = QLabel("遗迹属性与伤害类型组合", blk)
        lbl.setStyleSheet("font-weight: 600; font-size: 13px;")
        bl.addWidget(lbl)
        bl.addWidget(el_chips)
        bl.addWidget(dt_chips)
        card.add_block(blk)

        cb_strat = self._bind_combo(
            self.var_relic_strategy, ["一键扫荡已三星关卡", "打能打过的最高难度优先（未三星手打）"], card, 280
        )
        cb_ticket = self._bind_combo(
            self.var_relic_no_ticket, ["安全跳过并标明原因（推荐）", "自动转进图手打完成次数"], card, 280
        )
        card.add_row("刷取策略", "优先一键扫荡已三星最高层，或进图手打最高可通关难度。", cb_strat, tokens=tokens)
        card.add_row("每处刷取次数", "设为 0 表示按顺序刷至体力耗尽自动安全停机。",
                     self._bind_spin(self.var_relic_count, 0, 99, card, " 次"), tokens=tokens)
        row_ticket = card.add_row("扫荡券不足时", "仅在一键扫荡模式下生效；手打最高难度不消耗扫荡券。", cb_ticket, tokens=tokens)
        row_team = card.add_row(
            "手打时出战编队",
            "需要进图手打时采用的配队基准。",
            self._bind_combo(self.var_relic_team, ["一键组队（战力优先 + 按条件配队）", "玩家自选阵容（保留当前编队）"], card, 280),
            tokens=tokens,
        )

        def _sync_relic_vis() -> None:
            is_sweep = "一键扫荡" in cb_strat.currentText()
            card.set_row_visible(row_ticket, is_sweep)
            card.set_row_visible(row_team, (not is_sweep) or ("转" in cb_ticket.currentText()))

        cb_strat.currentTextChanged.connect(lambda _: _sync_relic_vis())
        cb_ticket.currentTextChanged.connect(lambda _: _sync_relic_vis())
        _sync_relic_vis()

    def _populate_arena_rows(self, card: SettingsGroupCard, tokens: ThemeTokens) -> None:
        sw_yimo = self._bind_switch(self.var_arena_yimo, tokens, card)
        sw_pvp = self._bind_switch(self.var_arena_pvp, tokens, card)
        sw_wudou = self._bind_switch(self.var_arena_wudou, tokens, card)
        card.add_row("失控炼成阵", "每日 01:00~23:00 免费挑战 5 次，顺手领取全服讨伐宝箱。", sw_yimo, tokens=tokens)
        row_yimo_team = card.add_row(
            "炼成阵出战阵容",
            "默认点击一键组队上阵最高战力，也可保留玩家自选阵容。",
            self._bind_combo(self.var_yimo_team, ["一键组队（默认最高战力）", "玩家自选阵容（保留当前编队）"], card, 270),
            tokens=tokens,
        )
        card.add_row("竞技场（只挑低战力对手）", "对比我方与对手战力，优先挑全场战力最低的软柿子挑战。", sw_pvp, tokens=tokens)
        card.add_row("天命对决（只挑低战力 · 自动翻牌）", "消耗每日免费次数，战后自动完成三选一翻牌与 10 秒冷却等待。", sw_wudou, tokens=tokens)
        row_ref = card.add_row("免费刷新上限", "当前列表对手战力全高于我方时，最多等待冷却刷新几次。",
                               self._bind_spin(self.var_arena_max_refresh, 0, 15, card, " 次"), tokens=tokens)
        row_fb = card.add_row(
            "刷新后仍全比我方高时",
            "反编译核验败场奖励与对手排名无关，挑最低战力打满日常次数收益最高。",
            self._bind_combo(self.var_arena_all_stronger, ["挑全场最低战力打完日常次数（最优收益）", "直接安全跳过（保竞技场连胜）"], card, 290),
            tokens=tokens,
        )

        def _sync_arena_vis() -> None:
            card.set_row_visible(row_yimo_team, sw_yimo.isChecked())
            has_match = sw_pvp.isChecked() or sw_wudou.isChecked()
            card.set_row_visible(row_ref, has_match)
            card.set_row_visible(row_fb, has_match)

        for sw in (sw_yimo, sw_pvp, sw_wudou):
            sw.toggled.connect(lambda _: _sync_arena_vis())
        _sync_arena_vis()

    def _populate_crusade_rows(self, card: SettingsGroupCard, app_state: Any, tokens: ThemeTokens) -> None:
        cb_part = self._bind_combo(app_state.var_crusade_part, CRUSADE_PART_OPTS, card, 260)
        cb_start = self._bind_combo(app_state.var_sweep_mode, CRUSADE_START_OPTS, card, 260)
        cb_strat = self._bind_combo(app_state.var_clear_strategy, CRUSADE_STRAT_OPTS, card, 260)
        cb_incomp = self._bind_combo(app_state.var_incomplete_action, CRUSADE_INCOMP_OPTS, card, 260)
        cb_team = self._bind_combo(app_state.var_team_build_mode, CRUSADE_TEAM_OPTS, card, 260)

        card.add_row("讨伐部数", "第二部 1-1 需 Lv.40 解锁；未满级遇锁自动回溯第一部补星。", cb_part, tokens=tokens)
        card.add_row("推图起点模式", "推进最新主线进度，或从 1-1 起逐章查漏补齐未满三星关卡。", cb_start, tokens=tokens)
        card.add_row("过关策略", "选择「推图优先」时过关即继续，不检查星数；从头补星模式固定为三星优先。", cb_strat, tokens=tokens)
        row_incomp = card.add_row("结算未满三星时", "仅在「三星优先」或「从头补星」下生效：前面拿不到三星建议直接暂停。", cb_incomp, tokens=tokens)
        card.add_row("出战编队基准", "默认一键组队（战力优先），也可保留你当前在游戏内设好的固定阵容。", cb_team, tokens=tokens)

        tgt_wrap = QWidget(card)
        tl = QHBoxLayout(tgt_wrap)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.setSpacing(6)
        ed = QLineEdit(str(app_state.var_target_area.get()), tgt_wrap)
        ed.setPlaceholderText("留空=不限，如 第一部 3-6")
        ed.setFixedWidth(165)
        ed.textChanged.connect(app_state.var_target_area.set)
        btn_pick = QPushButton("章节索引", tgt_wrap)
        btn_pick.setObjectName("GhostBtn")
        btn_pick.clicked.connect(lambda: app_state.switch_tab("catalog"))
        tl.addWidget(ed)
        tl.addWidget(btn_pick)
        card.add_row("目标终点章节 / 区间", "通关指定章节后自动停机（支持区间，如 2-1~2-6）。", tgt_wrap, tokens=tokens)

        row_auto_team = card.add_row(
            "按三星条件自动检查 / 补齐属性角色",
            "出战前通过 300 角色属性表预判场上阵容，已满足则零点击直接开战。",
            self._bind_switch(app_state.var_auto_adjust_team, tokens, card),
            tokens=tokens,
        )
        card.add_row(
            "跳过已满三星关卡 & 自动跳过剧情演出",
            "避免重复攻打已满三星旧关卡，并在剧情对话和战斗结算时自动快进。",
            self._bind_switch(app_state.var_skip_three_star, tokens, card),
            tokens=tokens,
        )

        def _sync_crusade_conflict_state() -> None:
            sweep_all = is_sweep_from_start_text(cb_start.currentText())
            if sweep_all:
                if is_push_only_text(cb_strat.currentText()):
                    cb_strat.setCurrentIndex(0)
                cb_strat.setEnabled(False)
            else:
                cb_strat.setEnabled(True)
            need_three_star = sweep_all or not is_push_only_text(cb_strat.currentText())
            card.set_row_visible(row_incomp, need_three_star)
            card.set_row_visible(row_auto_team, need_three_star)

        cb_start.currentTextChanged.connect(lambda _: _sync_crusade_conflict_state())
        cb_strat.currentTextChanged.connect(lambda _: _sync_crusade_conflict_state())
        _sync_crusade_conflict_state()

    def build_banquet_config(self) -> BanquetIdleConfig:
        eat = bool(self.var_eat_banquet.get())
        return BanquetIdleConfig(
            eat_banquet=eat,
            allow_banquet_diamond_invite=eat and bool(self.var_banquet_diamond_invite.get()),
            claim_training_dummy=bool(self.var_claim_training.get()),
            claim_grandline_supply=bool(self.var_claim_grandline_supply.get()),
            claim_top_pvp_orb=bool(self.var_claim_top_pvp_orb.get()),
        )

    def build_material_config(self) -> MaterialFarmConfig:
        return MaterialFarmConfig(
            selected_areas=[m for m, v in self.material_vars.items() if v.get()],
            count_per_area=max(int(self.var_mat_count.get() or 0), 0),
            strategy="fight_highest" if "最高难度" in str(self.var_mat_strategy.get()) else "sweep_three_star",
            team_build_mode="player_custom" if "自选" in str(self.var_mat_team.get()) else "auto_power",
        )

    def build_relic_config(self) -> RelicFarmConfig:
        areas = [
            f"{el}之遗迹({dt})"
            for el, v in self.relic_elem_vars.items()
            if v.get()
            for dt, flag in (("物理", self.var_relic_phys), ("魔法", self.var_relic_magic))
            if flag.get()
        ]
        return RelicFarmConfig(
            selected_areas=areas,
            count_per_area=max(int(self.var_relic_count.get() or 0), 0),
            strategy="fight_highest" if "最高难度" in str(self.var_relic_strategy.get()) else "sweep_three_star",
            on_no_sweep_ticket="manual_fight" if "转" in str(self.var_relic_no_ticket.get()) else "skip",
            team_build_mode="player_custom" if "自选" in str(self.var_relic_team.get()) else "auto_power",
        )

    def build_arena_config(self) -> ArenaDailyConfig:
        ref = int(self.var_arena_max_refresh.get() or 0)
        return ArenaDailyConfig(
            enable_yimo=bool(self.var_arena_yimo.get()),
            yimo_team_mode="player_custom" if "自选" in str(self.var_yimo_team.get()) else "auto_power",
            yimo_claim_boxes=bool(self.var_yimo_boxes.get()),
            enable_pvp=bool(self.var_arena_pvp.get()),
            enable_wudou=bool(self.var_arena_wudou.get()),
            max_refresh_times=max(min(ref, 15), 0),
            on_all_opponents_stronger=(
                "skip_keep_streak"
                if "保竞技场连胜" in str(self.var_arena_all_stronger.get())
                else "fight_lowest"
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
            claim_guild_team_mining=bool(self.var_aw_guild_team.get()),
            claim_ceremony_pass=bool(self.var_aw_ceremony.get()),
        )

    def build_notification_config(self) -> NotificationConfig:
        return NotificationConfig(
            enable_windows_toast=bool(self.var_win_toast.get()),
            play_sound=bool(self.var_toast_sound.get()),
            show_report_dialog=bool(self.var_show_report_dlg.get()),
        )
