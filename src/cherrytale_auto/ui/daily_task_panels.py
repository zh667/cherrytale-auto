from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, Signal

from cherrytale_auto.domain.daily_models import (
    ELEMENT_TOWER_TYPES,
    ROLE_MATERIAL_TYPES,
    AdventEventPref,
    AdventEventsConfig,
    ArenaDailyConfig,
    AwardsClaimConfig,
    BanquetIdleConfig,
    MaterialFarmConfig,
    NotificationConfig,
    RelicFarmConfig,
    event_title_norm,
)

# 降临 → 期间活动 (AdventEventsConfig.strategy follow_crusade / push_only / three_star)
ADVENT_STRAT_OPTS = ["跟主线讨伐的设置", "推图优先（过关就行）", "三星优先（有星级的关补满三星）"]
# Per event on the 活动 page (AdventEventPref.strategy default / push_only / three_star)
ADVENT_EVENT_STRAT_OPTS = ["跟任务设置", "推图优先", "三星优先"]

# 素材关卡 → 元素试炼 play styles (MaterialFarmConfig.tower_strategy push / sweep_three_star)
TOWER_STRAT_OPTS = ["推图：从还没通关的最低一关往上打", "扫荡已三星的最高关"]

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
        self.tower_vars: dict[str, ValueBox] = {t: ValueBox(False, emit) for t in ELEMENT_TOWER_TYPES}
        self.var_tower_strategy = ValueBox(TOWER_STRAT_OPTS[0], emit)
        self.var_tower_count = ValueBox(2, emit)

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

        # 3b. 降临 → 期间活动 (per-event choices are set on the 活动 page)
        self.var_adv_strategy = ValueBox(ADVENT_STRAT_OPTS[0], emit)
        self.var_adv_max_defeats = ValueBox(2, emit)
        self.var_adv_new_on = ValueBox(True, emit)
        self.advent_prefs: dict[str, AdventEventPref] = {}
        # 4. Coliseum Arena
        self.var_arena_yimo = ValueBox(True, emit)
        self.var_yimo_team = ValueBox("一键组队（默认最高战力）", emit)
        self.var_pvp_team = ValueBox("一键组队（默认最高战力）", emit)
        self.var_yimo_boxes = ValueBox(True, emit)
        self.var_arena_pvp = ValueBox(True, emit)
        self.var_arena_wudou = ValueBox(True, emit)
        self.var_arena_glory = ValueBox(True, emit)
        self.var_glory_skip = ValueBox(True, emit)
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
            towers = [t[:1] + "塔" for t, v in self.tower_vars.items() if v.get()]
            chosen = towers + [m.replace("挑战", "") for m, v in self.material_vars.items() if v.get()]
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
                    (self.var_arena_glory, "荣耀之巅"),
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
        if key == "advent_events":
            txt = str(self.var_adv_strategy.get())
            if "跟主线" in txt:
                is_sweep = is_sweep_from_start_text(str(app_state.var_sweep_mode.get()))
                push = (not is_sweep) and is_push_only_text(str(app_state.var_clear_strategy.get()))
                strat = f"跟主线：{'推图优先' if push else '三星优先'}"
            else:
                strat = "推图优先" if "推图" in txt else "三星优先"
            off = sum(1 for p in self.advent_prefs.values() if not p.enabled)
            tail = f" · {off} 个活动设为不打" if off else ""
            return (f"降临 → 期间活动逐个推图 · {strat}{tail}", strat.replace("跟主线：", ""))
        if key == "universal_stages":
            items = app_state._get_universal_queue_items()
            if not items:
                return ("去「关卡」页搜索或逐级添加关卡", "0 项")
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

    def set_advent_pref(self, title: str, *, enabled: bool | None = None, strategy: str | None = None) -> None:
        title = next((k for k in self.advent_prefs if event_title_norm(k) == event_title_norm(title)), title)
        cur = self.advent_prefs.get(title) or AdventEventPref(enabled=bool(self.var_adv_new_on.get()))
        upd = cur.model_copy(update={k: v for k, v in (("enabled", enabled), ("strategy", strategy)) if v is not None})
        if upd != self.advent_prefs.get(title):
            self.advent_prefs[title] = upd
            self.changed.emit()

    def build_advent_config(self) -> AdventEventsConfig:
        txt = str(self.var_adv_strategy.get())
        strategy = "push_only" if "推图" in txt else ("three_star" if "三星" in txt else "follow_crusade")
        return AdventEventsConfig(
            strategy=strategy,  # type: ignore[arg-type]
            max_defeats=min(max(int(self.var_adv_max_defeats.get() or 2), 1), 10),
            new_events_enabled=bool(self.var_adv_new_on.get()),
            events=dict(self.advent_prefs),
        )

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
            tower_areas=[t for t, v in self.tower_vars.items() if v.get()],
            tower_strategy="sweep_three_star" if "扫荡" in str(self.var_tower_strategy.get()) else "push",
            tower_count=min(max(int(self.var_tower_count.get() or 0), 0), 10),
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
            pvp_team_mode="player_custom" if "自选" in str(self.var_pvp_team.get()) else "auto_power",
            enable_glory=bool(self.var_arena_glory.get()),
            glory_skip_anim=bool(self.var_glory_skip.get()),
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
