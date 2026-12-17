from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field

DEFAULT_DAILY_TASK_ORDER: tuple[str, ...] = (
    "wakeup",
    "banquet_idle",
    "material",
    "relic",
    "advent_events",
    "arena",
    "crusade",
    "universal_stages",
    "awards",
)

TASK_TITLES_ZH: dict[str, str] = {
    "wakeup": "开始唤醒",
    "banquet_idle": "体力与挂机补给",
    "material": "素材关卡日常",
    "relic": "降临 · 遗迹日常",
    "advent_events": "降临活动（期间活动推图）",
    "arena": "竞技日常（炼成阵/竞技场/天命/荣耀之巅）",
    "crusade": "主线讨伐",
    "universal_stages": "总关卡刷取清单",
    "awards": "奖励一键领取",
    "guard": "异常与消费守护",
}

ROLE_MATERIAL_TYPES: tuple[str, ...] = (
    "镇守挑战",
    "冲锋挑战",
    "精准挑战",
    "应援挑战",
    "轰炸挑战",
    "礼物挑战",
    "经验书挑战",
)

# 素材关卡 → 元素试炼 (the ≡ menu top-left switches between 角色素材 and 元素试炼; both share the
# page's 「关卡可进行 N/10」 daily attempts). Six towers, left icon column top to bottom.
ELEMENT_TOWER_TYPES: tuple[str, ...] = (
    "火之元素试炼塔",
    "水之元素试炼塔",
    "风之元素试炼塔",
    "土之元素试炼塔",
    "光之元素试炼塔",
    "暗之元素试炼塔",
)

RELIC_AREA_TYPES: tuple[str, ...] = (
    "火之遗迹(物理)",
    "火之遗迹(魔法)",
    "水之遗迹(物理)",
    "水之遗迹(魔法)",
    "风之遗迹(物理)",
    "风之遗迹(魔法)",
    "土之遗迹(物理)",
    "土之遗迹(魔法)",
    "光之遗迹(物理)",
    "光之遗迹(魔法)",
    "暗之遗迹(物理)",
    "暗之遗迹(魔法)",
)


class BanquetIdleConfig(BaseModel):
    """Settings for Banquet stamina meals + idle resource collectors."""

    eat_banquet: bool = True
    # Optional explicit diamond switch requested by user:
    # False = free solo meal only (0 diamonds, +120 stamina);
    # True  = allow clicking "一键邀请" inside Banquet UI (7~31 diamonds, up to +168 stamina).
    allow_banquet_diamond_invite: bool = False
    claim_training_dummy: bool = True
    claim_grandline_supply: bool = True
    claim_top_pvp_orb: bool = True


class MaterialFarmConfig(BaseModel):
    """Settings for daily Material Stages (`SpecialDailyArea_UIView`, 0 stamina, 0 sweep tickets)."""

    selected_areas: list[str] = Field(default_factory=lambda: ["经验书挑战", "礼物挑战"])
    count_per_area: int = Field(default=5, ge=0, le=50)  # 0 = exhaust remaining daily free attempts
    # 元素试炼 towers, run before the 角色素材 areas (they share the daily attempts).
    tower_areas: list[str] = Field(default_factory=list)
    # push: the lowest stage never cleared (no star yet), a win moves on; sweep: like 角色素材
    tower_strategy: Literal["push", "sweep_three_star"] = "push"
    tower_count: int = Field(default=2, ge=0, le=10)  # attempts per tower; 0 = until attempts run out
    strategy: Literal["sweep_three_star", "fight_highest"] = "sweep_three_star"
    team_build_mode: Literal["auto_power", "player_custom"] = "auto_power"


class RelicFarmConfig(BaseModel):
    """Settings for Advent Relic Stages (`遗迹挑战`, consumes stamina + sweep tickets when sweeping)."""

    selected_areas: list[str] = Field(default_factory=lambda: ["火之遗迹(物理)"])
    count_per_area: int = Field(default=5, ge=0, le=99)  # 0 = until stamina exhausted
    strategy: Literal["sweep_three_star", "fight_highest"] = "sweep_three_star"
    on_no_sweep_ticket: Literal["skip", "manual_fight"] = "skip"
    team_build_mode: Literal["auto_power", "player_custom"] = "auto_power"


class ArenaDailyConfig(BaseModel):
    """Settings for the 竞技 modes (`失控炼成阵` / `竞技场` / `天命对决` / `荣耀之巅`)."""

    enable_yimo: bool = True
    yimo_team_mode: Literal["auto_power", "player_custom"] = "auto_power"
    yimo_claim_boxes: bool = True

    enable_pvp: bool = True
    enable_wudou: bool = True
    # 竞技场 / 天命对决 attack team. These used to fight with whatever team the game kept (live 2026-12-17:
    # 竞技场 at 232,191 while 天命对决's team was 260,300); 一键组队 puts the strongest heroes in first.
    pvp_team_mode: Literal["auto_power", "player_custom"] = "auto_power"
    max_refresh_times: int = Field(default=5, ge=0, le=15)
    power_ratio_limit: float = Field(default=1.0, ge=0.5, le=1.2)
    # Verified optimal conclusion: losing against rank #1 vs lowest power yields identical loss rewards,
    # while fighting lowest power fulfills daily/weekly mission counts and gives upset win chances.
    on_all_opponents_stronger: Literal["fight_lowest", "skip_keep_streak"] = "fight_lowest"

    # 荣耀之巅: three teams against three, 5 free matches a day; every match pays its reward, a lost one
    # too (live 2026-12-15). `glory_skip_anim` switches the mode's own 「跳过战斗演出」 on.
    enable_glory: bool = True
    glory_skip_anim: bool = True


class AwardsClaimConfig(BaseModel):
    """Settings for end-of-routine 0-diamond reward collection."""

    claim_daily_weekly_missions: bool = True
    claim_mail: bool = True
    claim_welfare_checkins: bool = True
    claim_free_gift_pack: bool = True
    claim_friend_gifts: bool = True
    claim_guild_signin: bool = True
    claim_guild_gold_donate: bool = True  # Strictly 初级捐献 (5,000 gold), blocks 50/200-diamond tiers!
    claim_guild_mining: bool = True
    # 团队挖矿: try each recruiting project's empty slots (~2 min when no hero qualifies).
    claim_guild_team_mining: bool = True
    claim_ceremony_pass: bool = True


class StageQueueItem(BaseModel):
    """A single stage task created from the progressive Universal Stage Selector."""

    system_key: str = "crusade"
    system_label: str = "主线讨伐"
    sub_key: str = "part1"
    sub_label: str = "第一部（第 1~10 章）"
    area_id: int = 0
    area_name: str = ""
    stage_no: int = Field(default=0, ge=0, le=999)  # 0 = auto highest / full area progression
    stage_name: str = "自动最高可用难度"
    exec_mode: Literal["first_clear", "daily_farm"] = "daily_farm"
    farm_strategy: Literal["sweep_three_star", "fight_highest", "fixed_stage"] = "sweep_three_star"
    run_count: int = Field(default=5, ge=0, le=999)  # 0 = until attempts/stamina exhausted
    on_no_sweep_ticket: Literal["skip", "manual_fight"] = "skip"
    clear_strategy: Literal["three_star", "push_only"] = "three_star"
    incomplete_three_star_action: Literal["pause", "skip_next"] = "pause"
    sweep_from_start: bool = False
    team_build_mode: Literal["auto_power", "player_custom"] = "auto_power"

    def summary_line(self) -> str:
        if self.exec_mode == "first_clear":
            strat = "三星优先" if self.clear_strategy == "three_star" else "推图优先"
            inc = "未三星暂停" if self.incomplete_three_star_action == "pause" else "未三星跳过"
            st_part = f" → {self.stage_name}" if self.stage_no > 0 else "（整区开荒）"
            return f"[首次开荒] {self.system_label.split('（')[0]} · {self.area_name}{st_part} | {strat}·{inc}"
        f_strat = {
            "sweep_three_star": "一键扫荡已三星",
            "fight_highest": "手打最高可过难度",
            "fixed_stage": f"指定 {self.stage_name}",
        }[self.farm_strategy]
        cnt_zh = f"{self.run_count}次" if self.run_count > 0 else "刷满次数/体力"
        return f"[日常刷取] {self.system_label.split('（')[0]} · {self.area_name} | {f_strat} × {cnt_zh}"


class AdventEventPref(BaseModel):
    """The player's choice for one 降临 期间活动, keyed by its title in `AdventEventsConfig.events`."""

    enabled: bool = True
    strategy: Literal["default", "push_only", "three_star"] = "default"


class AdventEventsConfig(BaseModel):
    """降临 → 期间活动: every event card is read live (title, progress), so new events need no update.

    `strategy` "follow_crusade" takes the 主线讨伐 过关策略 / 结算未满三星时 (user decision 2026-12-16).
    Events with no star conditions (四周年纪念, 纪念塔) are done once every stage is cleared.
    """

    strategy: Literal["follow_crusade", "push_only", "three_star"] = "follow_crusade"
    max_defeats: int = Field(default=2, ge=1, le=10)  # losses in a row on one stage, then the next event
    new_events_enabled: bool = True
    events: dict[str, AdventEventPref] = Field(default_factory=dict)

    def pref_for(self, title: str) -> AdventEventPref:
        # OCR reads the same title with full- or half-width brackets on different days.
        want = event_title_norm(title)
        for saved, pref in self.events.items():
            if event_title_norm(saved) == want:
                return pref
        return AdventEventPref(enabled=self.new_events_enabled)


def event_title_norm(title: str) -> str:
    """Same event whatever brackets / spaces OCR read: `四周年纪念塔（初级）` == `四周年纪念塔(初级)`."""
    return re.sub(r"[()（）【】\[\]\s·:：「」『』]", "", title)


class AdventEventSeen(BaseModel):
    """What a run saw of one event card, shown on the 活动 page until the next run."""

    title: str
    done: int | None = None  # cleared stages (card `1/5`)
    total: int | None = None
    lock_level: int = 0  # every stage locked behind this account level (`LV.50`)
    time_left: str = ""  # centre countdown, e.g. `27d21:54`
    stars_event: bool | None = None  # None = not known yet (nothing cleared)
    status: str = ""  # 已全部通关 / 需要 Lv.50 / 推到关卡3 / 已关闭 ...
    seen_at: str = ""


class NotificationConfig(BaseModel):
    """MAA-style post-task Windows notification & detailed report settings."""

    enable_windows_toast: bool = True
    play_sound: bool = True
    show_report_dialog: bool = True


class DailyRoutineConfig(BaseModel):
    """Master configuration for multi-task daily routine & universal stage selector."""

    task_order: list[str] = Field(default_factory=lambda: list(DEFAULT_DAILY_TASK_ORDER))
    enabled_tasks: list[str] = Field(default_factory=lambda: ["wakeup", "crusade"])
    banquet_idle: BanquetIdleConfig = Field(default_factory=BanquetIdleConfig)
    material: MaterialFarmConfig = Field(default_factory=MaterialFarmConfig)
    relic: RelicFarmConfig = Field(default_factory=RelicFarmConfig)
    arena: ArenaDailyConfig = Field(default_factory=ArenaDailyConfig)
    awards: AwardsClaimConfig = Field(default_factory=AwardsClaimConfig)
    advent: AdventEventsConfig = Field(default_factory=AdventEventsConfig)
    universal_queue: list[StageQueueItem] = Field(default_factory=list)
    notification: NotificationConfig = Field(default_factory=NotificationConfig)

    def ordered_active_tasks(self) -> tuple[str, ...]:
        enabled_set = set(self.enabled_tasks)
        ordered = [t for t in self.task_order if t in enabled_set and t != "guard"]
        for t in self.enabled_tasks:
            if t not in ordered and t != "guard":
                ordered.append(t)
        return tuple(ordered)


@dataclass
class TaskExecutionSummary:
    """Structured execution record for one task in the MAA-style queue."""

    task_key: str
    task_title: str
    status: Literal["completed", "partial", "skipped", "paused", "failed"] = "completed"
    actions_done: list[str] = field(default_factory=list)
    rewards_gained: list[str] = field(default_factory=list)
    skipped_or_failed_reasons: list[str] = field(default_factory=list)

    @property
    def status_badge_zh(self) -> str:
        return {
            "completed": "✅ 已完成",
            "partial": "⚠️ 部分完成",
            "skipped": "⏭️ 已跳过",
            "paused": "⏹️ 已暂停",
            "failed": "❌ 未能完成",
        }[self.status]


@dataclass
class ExecutionReport:
    """Complete MAA-style post-run report backing both Windows Toast & detailed report dialog."""

    headline_status: str = "任务已完成"
    stop_reason_zh: str = "全部勾选任务执行完毕"
    elapsed_sec: float = 0.0
    dry_run: bool = False
    is_alert: bool = False
    task_summaries: list[TaskExecutionSummary] = field(default_factory=list)
    log_path: str = ""
    report_path: str = ""
    advent_events: list[AdventEventSeen] = field(default_factory=list)  # 降临活动 cards seen this run

    def record_task(
        self,
        task_key: str,
        *,
        status: Literal["completed", "partial", "skipped", "paused", "failed"] = "completed",
        action: str = "",
        reward: str = "",
        skip_reason: str = "",
    ) -> TaskExecutionSummary:
        existing = next((t for t in self.task_summaries if t.task_key == task_key), None)
        if existing is None:
            existing = TaskExecutionSummary(
                task_key=task_key,
                task_title=TASK_TITLES_ZH.get(task_key, task_key),
                status=status,
            )
            self.task_summaries.append(existing)
        else:
            # Escalate status if needed
            priority = {"completed": 0, "skipped": 1, "partial": 2, "paused": 3, "failed": 4}
            if {status, existing.status} == {"completed", "skipped"}:
                # Some sub-steps done, some skipped: the module is partly done, not "skipped".
                existing.status = "partial"
            elif priority.get(status, 0) > priority.get(existing.status, 0):
                existing.status = status
        if action and action not in existing.actions_done:
            existing.actions_done.append(action)
        if reward and reward not in existing.rewards_gained:
            existing.rewards_gained.append(reward)
        if skip_reason and skip_reason not in existing.skipped_or_failed_reasons:
            existing.skipped_or_failed_reasons.append(skip_reason)
        return existing

    @property
    def all_actions_done(self) -> list[str]:
        out: list[str] = []
        for t in self.task_summaries:
            for a in t.actions_done:
                out.append(f"【{t.task_title}】{a}")
        return out

    @property
    def all_rewards_gained(self) -> list[str]:
        out: list[str] = []
        for t in self.task_summaries:
            for r in t.rewards_gained:
                out.append(f"【{t.task_title}】{r}")
        return out

    @property
    def all_skipped_or_failed(self) -> list[str]:
        out: list[str] = []
        for t in self.task_summaries:
            for s in t.skipped_or_failed_reasons:
                out.append(f"【{t.task_title}】{s}")
        return out

    def format_duration_zh(self) -> str:
        sec = int(round(max(self.elapsed_sec, 0.0)))
        if sec < 60:
            return f"{sec} 秒"
        mins, rem = divmod(sec, 60)
        return f"{mins} 分 {rem} 秒"

    def to_toast_payload(self) -> tuple[str, str]:
        """Format compact title + 3-line body for Windows 10/11 Native Toast Notification."""
        prefix = "🧪 [演练] " if self.dry_run else ("⚠️ " if self.is_alert else "✅ ")
        title = f"{prefix}樱境物语助手 — {self.headline_status}（{self.format_duration_zh()}）"

        done_cnt = sum(1 for t in self.task_summaries if t.status in ("completed", "partial"))
        issue_items = self.all_skipped_or_failed
        reward_cnt = len(self.all_rewards_gained)

        done_names = "、".join(
            t.task_title for t in self.task_summaries if t.status in ("completed", "partial")
        )
        line1 = f"✔ 已执行 {done_cnt} 项：{done_names or '无'}"
        if len(line1) > 58:
            line1 = line1[:55] + "..."

        line2 = (
            f"🎁 记录奖励/产出 {reward_cnt} 项 | 结束原因：{self.stop_reason_zh}"
            if reward_cnt > 0
            else f"结束原因：{self.stop_reason_zh}"
        )
        if len(line2) > 58:
            line2 = line2[:55] + "..."

        if issue_items:
            first_issue = issue_items[0]
            more = f" 等 {len(issue_items)} 项" if len(issue_items) > 1 else ""
            line3 = f"⏭ 未做/跳过：{first_issue[:42]}{more}"
        else:
            line3 = "✨ 所有已勾选任务均顺利完成，无跳过或异常项"

        return title, f"{line1}\n{line2}\n{line3}"

    def to_detailed_markdown(self) -> str:
        """Render full human-readable Chinese report (Done / Rewards / Skipped & Failed reasons)."""
        mode_tag = "（只读干跑演练）" if self.dry_run else ""
        lines = [
            f"# 樱境物语自动化执行战报{mode_tag}",
            f"- **最终状态**：{self.headline_status}（{self.stop_reason_zh}）",
            f"- **总计耗时**：{self.format_duration_zh()}",
        ]
        if self.log_path:
            lines.append(f"- **完整日志**：`{self.log_path}`")
        lines.append("")

        lines.append("## 一、✅ 已完成事项清单")
        actions = self.all_actions_done
        if actions:
            for idx, item in enumerate(actions, start=1):
                lines.append(f"{idx}. {item}")
        else:
            lines.append("- （本次未执行具体通关或操作事项）")
        lines.append("")

        lines.append("## 二、🎁 获得与领取奖励汇总")
        rewards = self.all_rewards_gained
        if rewards:
            for idx, item in enumerate(rewards, start=1):
                lines.append(f"{idx}. {item}")
        else:
            lines.append("- （本次未识别到新增奖励领取记录）")
        lines.append("")

        lines.append("## 三、⏭️ 未做 / 跳过 / 失败项及原因")
        issues = self.all_skipped_or_failed
        if issues:
            for idx, item in enumerate(issues, start=1):
                lines.append(f"{idx}. {item}")
        else:
            lines.append("- 无（所有勾选任务均已正常执行完毕）")
        lines.append("")

        lines.append("## 四、📋 各模块状态总览")
        for t in self.task_summaries:
            lines.append(
                f"- {t.status_badge_zh} **{t.task_title}**："
                f"完成 {len(t.actions_done)} 项 | 奖励 {len(t.rewards_gained)} 项 | "
                f"跳过/异常 {len(t.skipped_or_failed_reasons)} 项"
            )
        return "\n".join(lines)
