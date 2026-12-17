from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from .advent_events import AdventEventsPlanner, detail_header
from .daily_models import ExecutionReport, StageQueueItem
from .models import ActionKind, ActionPlan, FrameObservation, OcrBox, RunConfig, ScreenState, StopReason
from .navigation import (
    extract_remaining_attempts,
    find_all_boxes,
    find_box,
    is_on_main_lobby,
    navigate_back_to_lobby,
    screen_joined_norm,
    try_dismiss_reward_or_popup,
)
from .safety import DiamondSafetyGuard, normalize_text

# 素材关卡 → 角色素材 icon column (centres measured live 2026-12-12), top to bottom.
_MATERIAL_AREA_ICONS: tuple[tuple[str, float], ...] = (
    ("镇守", 0.297), ("冲锋", 0.375), ("精准", 0.455), ("应援", 0.531),
    ("轰炸", 0.609), ("礼物", 0.688), ("经验书", 0.767),
)
# 素材关卡 → 元素试炼 (live 2026-12-13, 1136x640 canvas). The ≡ button right of the category name
# (top-left) opens a menu: 角色素材 / 元素试炼. Tower icons share the role icons' y; a tower's
# stage rows (关卡1-4, then named stages) open by their sword button at x 0.826.
_MATERIAL_MENU_BTN = (0.127, 0.163)
_CATEGORY_LABEL_ROI = (0.0, 0.12, 0.115, 0.21)
_CATEGORY_MENU_ROI = (0.115, 0.20, 0.26, 0.34)
_TOWER_ICON_Y = {"火": 0.297, "水": 0.375, "风": 0.453, "土": 0.531, "光": 0.609, "暗": 0.688}
# Stage rows with the list at its top (live 2026-12-13). Stage 6 sits below the fold: scrolled to the
# bottom the list moves up 0.055 (rows 2-6 at 0.408/0.500/0.592/0.686/0.777). Rows 5-6 carry a hint
# (「尽快施放技能吧！」) instead of 「关卡N」, so the scroll is read from the 「关卡N」 labels.
_TOWER_ROW_Y = (0.364, 0.456, 0.550, 0.644, 0.734, 0.828)
_TOWER_SWORD_X = 0.826
_TOWER_STAGES = len(_TOWER_ROW_Y)
_TOWER_ROWS_TOP, _TOWER_ROWS_BOTTOM = 0.34, 0.80  # a row centre outside this is cut off
_TOWER_LABEL_RE = re.compile(r"^关卡([1-6])$")


def _tower_list_offset(obs: FrameObservation) -> float:
    """How far the stage list is scrolled up (≤ 0), from a 「关卡N」 label; 0 when none is read."""
    for b in obs.ocr_boxes:
        m = _TOWER_LABEL_RE.match(normalize_text(b.text))
        if m and 0.50 <= b.norm_x <= 0.62 and 0.25 <= b.norm_y <= 0.85:
            return round(b.norm_y - 0.005 - _TOWER_ROW_Y[int(m.group(1)) - 1], 3)
    return 0.0


def is_tower_job(job: "_FarmJob") -> bool:
    return job.sub_label_hint == "元素试炼"


from .state_machine import PRE_BATTLE_PAGE_CUES, CrusadeStateMachine

_STAGE_NUM_RE = re.compile(r"(?:关卡|挑战|试炼|第)\s*(\d{1,3})")

_VICTORY_CUES = ("获得经验", "获得道具", "章节完成", "秒后返回")
# 「Battle Failed」 is drawn art; its page reads only the shortcuts 培养英雄 / 召唤更多英雄 / 购买礼包 / 市集
# (live 2026-12-13 火之遗迹 关卡3: missed, so a lost fight was reported as "area not found").
_DEFEAT_CUES = ("失败了", "战斗失败", "挑战失败", "召唤更多英雄", "召唤更多角色")
_BATTLE_TIMER_RE = re.compile(r"^\d{1,2}\s*:\s*\d{2}$")
# Screens every next fight passes through (detail page, team page, battle HUD). Only these re-arm the
# result counter: a first-clear reward popup (「Congratulations / 请点击任一处」) or a half-drawn frame
# between two looks at the same result page is not "left the result" (live 2026-12-13: the light
# tower's result, seen again after its reward popup, was counted as the dark tower's clear).
_DETAIL_TITLE_RE = re.compile(r"(关卡|挑战)\d+$")
_NEXT_FIGHT_CUES = ("战斗准备", "星等条件", "战斗开始", "一键组队")


def _count_victory_earned_stars(obs: FrameObservation) -> int | None:
    """Lit stars on `BattleResult_Main`, or None when the 3 star rows were not detected."""
    stars = obs.star_conditions
    if len(stars) != 3:
        return None
    return sum(1 for c in stars if c.achieved)


def _relic_key(text: str) -> str:
    """`火之遗迹（物理）` / `【火之遗迹(物理)】` / `火之遗迹－物理` -> `火之遗迹物理`."""
    return re.sub(r"[()（）【】\[\]－\-\s·]", "", text)


# 挑战关卡 left category icons (x 0.085), live 2026-12-11: card tag -> icon y. Names the catalog
# files under 降临 (英雄降临 / 水晶灵脉) actually live here.
_CHALLENGE_CATEGORIES = (
    ("战术关卡", "战术教学", 0.195),
    ("英雄降临", "常驻降临", 0.269),
    ("封印的挑战", "常驻降临", 0.269),  # live 2026-12-11: listed after the heroes
    ("水晶灵脉", "水晶灵脉", 0.341),
)
_CARD_TAG_RE = re.compile(r"^(常驻活动|战术教学|常驻降临|水晶灵脉|循环活动|期间活动|限时活动|复刻活动)$")
# 降临 page category icons on the left edge (live 2026-12-17): 期间活动 (hourglass, only while such
# events run), 循环活动 (green arrows, where the 遗迹 are), then a gamepad. The game keeps the last
# category: after the 期间活动 task the list held only event cards and the 遗迹 scan found nothing.
# Without the hourglass the arrows move up one slot, so the slots are tried in this order.
_RELIC_CATEGORY_SLOTS = (0.198, 0.130, 0.270)


def _card_tags(obs: FrameObservation) -> list[str]:
    """Category tags on the left card list; OCR reads the hourglass in front as 区 / 口 at times."""
    out = []
    for b in obs.ocr_boxes:
        if 0.10 <= b.norm_x <= 0.22 and 0.12 <= b.norm_y <= 0.97:
            t = normalize_text(b.text).lstrip("区口")
            if _CARD_TAG_RE.match(t):
                out.append(t)
    return out


# OCR glyph confusions seen on area titles (live 2026-12-11: `封印的挑战（土）` read as `（士）`).
# Fuzzy matching is not safe here: `水晶灵脉（火）` / `（水）` differ by exactly the glyph that matters.
_OCR_CONFUSIONS = str.maketrans({"士": "土"})


def _area_title_matches(want: str, got: str) -> bool:
    """Catalog area name vs OCR'd centre title (`封印的挑战(风) ─【疯帽子】` vs `封印的挑战（风）`)."""
    want, got = want.translate(_OCR_CONFUSIONS), got.translate(_OCR_CONFUSIONS)
    return want == got or (len(got) >= 4 and (got in want or want in got))


def _challenge_category(area_name: str) -> tuple[str | None, float]:
    for word, tag, ny in _CHALLENGE_CATEGORIES:
        if word in area_name:
            return tag, ny
    return None, 0.125  # first icon = all categories


def _activity_page_for(job: "_FarmJob") -> tuple[str, str]:
    """(page title, 降临 entrance card) for a universal activity job."""
    if job.system_key == "challenge" or _challenge_category(job.area_name)[0] is not None:
        return "挑战关卡", ""
    if job.system_key == "memory":
        return "记忆档案馆", "记忆档案馆"
    return "降临", "降临"


def _pick_activity_row(job: "_FarmJob", rows) -> tuple[object | None, str, bool]:
    """Stage medal for the job: (row, why-not, job-already-done)."""
    unlocked = [r for r in rows if r.unlocked]
    if job.target_stage_no > 0:
        row = next((r for r in rows if r.stage_no == job.target_stage_no), None)
        if row is None:
            return None, f"右侧只看得到前 {len(rows)} 关，关卡{job.target_stage_no}在列表下方（暂不支持翻右侧列表）", False
        if not row.unlocked:
            return None, f"关卡{job.target_stage_no}还没解锁", False
        if job.exec_mode == "first_clear" and row.stars == 3:
            return None, f"关卡{job.target_stage_no}已经三星通关，无需再打", True
        return row, "", False
    if job.exec_mode == "first_clear":
        todo = sorted((r for r in unlocked if r.stars < 3), key=lambda r: r.stage_no)
        if not todo:
            return None, "可见关卡都已三星通关", True
        return todo[0], "", False
    if job.strategy == "fight_highest" or job.force_manual:
        pool = unlocked
    else:
        pool = [r for r in unlocked if r.stars == 3]
    if not pool:
        return None, "还没有满三星的关卡，不能扫荡（可改为「手打最高难度」先开荒）", False
    pool.sort(key=lambda r: r.stage_no, reverse=True)
    return pool[min(job.difficulty_offset, len(pool) - 1)], "", False


@dataclass
class _FarmJob:
    task_key: str  # "material" | "relic" | "universal_stages" | "advent_events"
    system_key: str
    sub_label_hint: str
    area_name: str
    route: tuple[str, ...]
    exec_mode: Literal["first_clear", "daily_farm"]
    strategy: Literal["sweep_three_star", "fight_highest", "fixed_stage"]
    target_stage_no: int  # 0 = highest available (farm) or sequential progression (first_clear)
    target_runs: int  # 0 = exhaust attempts / stamina
    on_no_sweep_ticket: Literal["skip", "manual_fight"]
    clear_strategy: Literal["three_star", "push_only"]
    incomplete_action: Literal["pause", "skip_next"]
    team_build_mode: Literal["auto_power", "player_custom"]
    runs_done: int = 0
    route_idx: int = 0
    in_area: bool = False
    difficulty_offset: int = 0  # 0 = highest visible, 1 = second highest, etc.
    force_manual: bool = False
    ticks_without_progress: int = 0
    tab_clicks: int = 0
    icon_clicks: int = 0
    transition_waits: int = 0  # consecutive title-less (loading / transition) frames
    # 挑战关卡 / 降临 universal jobs: category tab, cards already tried, titles seen, list drags.
    category_clicks: int = 0
    category_ok: bool = False
    cards_tried: list[float] = field(default_factory=list)
    seen_titles: list[str] = field(default_factory=list)
    seen_at_last_drag: int = -1
    drags: int = 0
    entry_clicks: int = 0
    at_top: bool = False  # card list dragged back to its top (the game keeps the last scroll)
    top_drags: int = 0
    top_signature: tuple[float, ...] = ()
    # Card click awaiting its effect: clicks while the list still glides after a drag are
    # swallowed by the game (live 2026-12-11 skipped 乐佩), so a card counts as tried only
    # once the centre title changed, or after one retry.
    pending_card_y: float | None = None
    title_before: str = ""
    card_retry: int = 0
    # 元素试炼: stage cursor (1-based), clicks on its row that opened nothing, menu/icon clicks.
    tower_stage: int = 1
    tower_drags: int = 0
    tower_opens: int = 0
    menu_clicks: int = 0
    detail_waits: int = 0


def _build_jobs_for_task(
    config: RunConfig,
    task_key: Literal["material", "relic", "universal_stages", "advent_events"],
) -> list[_FarmJob]:
    jobs: list[_FarmJob] = []
    if task_key == "material":
        mcfg = config.daily.material
        # Towers first: the user's first clears matter more than a few more role materials, and
        # both draw on the same 10 attempts a day.
        for area_name in mcfg.tower_areas:
            push = mcfg.tower_strategy == "push"
            jobs.append(
                _FarmJob(
                    task_key="material",
                    system_key="material",
                    sub_label_hint="元素试炼",
                    area_name=area_name,
                    route=("冒险", "素材关卡"),
                    exec_mode="first_clear" if push else "daily_farm",
                    strategy="sweep_three_star",
                    target_stage_no=0,
                    target_runs=mcfg.tower_count,
                    on_no_sweep_ticket="manual_fight",
                    clear_strategy="push_only",
                    incomplete_action="skip_next",
                    team_build_mode=mcfg.team_build_mode,
                )
            )
        for area_name in mcfg.selected_areas:
            sub_hint = "元素试炼" if "试炼塔" in area_name else "角色素材"
            jobs.append(
                _FarmJob(
                    task_key="material",
                    system_key="material",
                    sub_label_hint=sub_hint,
                    area_name=area_name,
                    route=("冒险", "素材关卡"),
                    exec_mode="daily_farm",
                    strategy=mcfg.strategy,
                    target_stage_no=0,
                    target_runs=mcfg.count_per_area,
                    on_no_sweep_ticket="manual_fight",  # Material stages use 0 sweep tickets
                    clear_strategy="three_star",
                    incomplete_action="skip_next",
                    team_build_mode=mcfg.team_build_mode,
                )
            )
    elif task_key == "relic":
        rcfg = config.daily.relic
        for area_name in rcfg.selected_areas:
            jobs.append(
                _FarmJob(
                    task_key="relic",
                    system_key="advent",
                    sub_label_hint="遗迹",
                    area_name=area_name,
                    # Live 2026-12-11: lobby `降临` (right side, above 冒险) -> `降临` card -> area list.
                    route=("降临", "降临"),
                    exec_mode="daily_farm",
                    strategy=rcfg.strategy,
                    target_stage_no=0,
                    target_runs=rcfg.count_per_area,
                    on_no_sweep_ticket=rcfg.on_no_sweep_ticket,
                    clear_strategy="three_star",
                    incomplete_action="skip_next",
                    team_build_mode=rcfg.team_build_mode,
                )
            )
    elif task_key == "advent_events":
        # One job walks every 期间活动 card; AdventEventsPlanner holds the per-event state.
        jobs.append(
            _FarmJob(
                task_key="advent_events",
                system_key="advent_event",
                sub_label_hint="期间活动",
                area_name="降临活动",
                route=("降临", "降临"),
                exec_mode="first_clear",
                strategy="fight_highest",
                target_stage_no=0,
                target_runs=0,
                on_no_sweep_ticket="manual_fight",
                clear_strategy="push_only",
                incomplete_action="skip_next",
                team_build_mode=config.team_build_mode,
            )
        )
    else:
        for item in config.daily.universal_queue:
            jobs.append(_job_from_queue_item(item))
    return jobs


def _job_from_queue_item(item: StageQueueItem) -> _FarmJob:
    route_map: dict[str, tuple[str, ...]] = {
        "crusade": ("冒险", "讨伐"),
        "material": ("冒险", "素材关卡"),
        "advent": ("降临", "降临"),  # lobby right edge, not 冒险 (live 2026-12-11)
        "challenge": ("冒险", "挑战关卡"),
        "grandline": ("冒险", "辉煌航迹"),
        "memory": ("降临", "记忆档案馆"),
        "purify": ("黑森林净化",),
    }
    sub_hint = item.sub_label.split("（")[0]
    return _FarmJob(
        task_key="universal_stages",
        system_key=item.system_key,
        sub_label_hint=sub_hint,
        area_name=item.area_name,
        route=route_map.get(item.system_key, ("冒险",)),
        exec_mode=item.exec_mode,
        strategy=item.farm_strategy,
        target_stage_no=item.stage_no,
        target_runs=1 if item.exec_mode == "first_clear" and item.stage_no > 0 else item.run_count,
        on_no_sweep_ticket=item.on_no_sweep_ticket,
        clear_strategy=item.clear_strategy,
        incomplete_action=item.incomplete_three_star_action,
        team_build_mode=item.team_build_mode,
    )


@dataclass
class FarmingStateMachine:
    """Dual-track (3-star sweep vs highest-clearable manual battle + first-clear) dungeon machine."""

    config: RunConfig
    guard: DiamondSafetyGuard
    combat_helper: CrusadeStateMachine
    task_key: Literal["material", "relic", "universal_stages", "advent_events"]
    report: ExecutionReport
    _jobs: list[_FarmJob] = field(default_factory=list)
    _idx: int = 0
    _nav_back_ticks: int = 0
    _in_active_battle: bool = False
    _last_sweep_batch: int = 1
    # A settlement screen stays visible for several ticks; count each appearance once.
    _sweep_counted: bool = False
    # A sweep was clicked and its `扫荡完成` result has not been seen yet: never click sweep again
    # meanwhile (live 2026-12-11: a second click on the still-visible detail page swept 10 instead of 5).
    _sweep_pending: bool = False
    _sweep_waits: int = 0
    _result_counted: bool = False
    _victory_star_waits: int = 0
    _finished: bool = False
    # 素材关卡 attempts left today (「关卡可进行 N/10」, shared by 角色素材 and 元素试炼); None = not read
    _material_left: int | None = None
    _material_cap: int = 10
    _material_left_at_start: tuple[int, int] | None = None
    _material_attempts_reported: bool = False
    _advent: AdventEventsPlanner | None = None

    def __post_init__(self) -> None:
        if self.task_key == "advent_events":
            self._advent = AdventEventsPlanner(self.config, self.report)
        self._jobs = _build_jobs_for_task(self.config, self.task_key)
        if not self._jobs:
            self._finished = True
            self.report.record_task(
                self.task_key,
                status="skipped",
                skip_reason="未选择任何副本类型或刷图清单为空，已跳过",
            )

    @property
    def is_finished(self) -> bool:
        return self._finished

    def _state_tag(self) -> ScreenState:
        if self.task_key == "material":
            return ScreenState.MATERIAL_FARM
        if self.task_key == "relic":
            return ScreenState.RELIC_FARM
        if self.task_key == "advent_events":
            return ScreenState.ADVENT_EVENTS
        return ScreenState.UNIVERSAL_STAGE

    def _next_job(self) -> None:
        self._idx += 1
        self._nav_back_ticks = 0
        self._in_active_battle = False
        if self._idx >= len(self._jobs):
            self._finished = True
            self._report_material_attempts()

    def on_run_end(self) -> None:
        """Stopped mid-way (stuck, user, guard...): the attempts line still goes in the report."""
        self._report_material_attempts()

    def _report_material_attempts(self) -> None:
        if self._material_left_at_start is None or self._material_attempts_reported:
            return
        self._material_attempts_reported = True
        start, cap = self._material_left_at_start
        left = self._material_left if self._material_left is not None else start
        used = sum(j.runs_done for j in self._jobs if j.system_key == "material")  # fights + sweeps this run
        self.report.record_task(
            self.task_key,
            status="completed",
            action=f"素材关卡今日次数：开始时可进行 {start}/{cap} 次，本次用了 {used} 次，最后看到还剩 {left}/{cap} 次",
        )

    def decide(self, obs: FrameObservation) -> ActionPlan | None:
        if self._finished or self._idx >= len(self._jobs):
            self._finished = True
            return None

        job = self._jobs[self._idx]
        state_enum = self._state_tag()
        joined = screen_joined_norm(obs)

        if self._result_counted and (
            any(normalize_text(c) in joined for c in _NEXT_FIGHT_CUES)
            or any(  # the battle clock, top-left; the result page's own clear time 「0:05」 sits lower
                _BATTLE_TIMER_RE.match(b.text.strip()) and b.norm_x <= 0.15 and b.norm_y <= 0.07
                for b in obs.ocr_boxes
            )
        ):
            self._result_counted = False

        # 1. Check sweep completion popup ("扫荡完成" / "已成功扫荡")
        if "扫荡完成" in joined or "已成功扫荡" in joined:
            self._sweep_pending = False
            self._sweep_waits = 0
            if not self._sweep_counted:
                self._sweep_counted = True
                job.runs_done += self._last_sweep_batch
                if self._material_left is not None and job.system_key == "material":
                    self._material_left = max(self._material_left - self._last_sweep_batch, 0)
                job.ticks_without_progress = 0
                self.combat_helper.stats.sweeps_completed += self._last_sweep_batch
                self.report.record_task(
                    self.task_key,
                    status="completed",
                    action=f"「{job.area_name}」完成扫荡（累计 {job.runs_done} 次）",
                    reward=f"「{job.area_name}」扫荡掉落素材",
                )
            pop = try_dismiss_reward_or_popup(obs, self.guard, state=state_enum)
            if pop is not None:
                return pop
        else:
            self._sweep_counted = False

        # 2. Check sweep error toasts / dialogs
        if "扫荡所需道具不足" in joined:
            self._sweep_pending = False
            if job.on_no_sweep_ticket == "skip":
                self.report.record_task(
                    self.task_key,
                    status="skipped" if job.runs_done == 0 else "partial",
                    skip_reason=f"「{job.area_name}」已跳过 —— 背包扫荡券不足（按设置安全跳过）",
                )
                self._next_job()
                return navigate_back_to_lobby(obs, self.guard, purpose_zh="切换下一项日常")
            job.force_manual = True
            self.report.record_task(
                self.task_key,
                status="partial",
                action=f"「{job.area_name}」扫荡券不足，已自动转为进图手打完成剩余次数",
            )

        if any(k in joined for k in ("未达三星不可扫荡", "尚未通关不可扫荡", "该关卡关闭扫荡功能")):
            if job.strategy == "fight_highest" or job.exec_mode == "first_clear":
                job.force_manual = True
            else:
                # Step down 1 difficulty tier to find highest 3-starred stage
                job.difficulty_offset += 1
                if job.difficulty_offset > 5:
                    self.report.record_task(
                        self.task_key,
                        status="skipped",
                        skip_reason=f"「{job.area_name}」尚无已满三星的可扫荡难度，请先开荒或切为「手打最高难度优先」",
                    )
                    self._next_job()
                    return self.decide(obs)

        # 2b. Waiting for the result of a sweep already clicked.
        if self._sweep_pending:
            self._sweep_waits += 1
            pop = try_dismiss_reward_or_popup(obs, self.guard, state=state_enum)
            if pop is not None:
                return pop
            if self._sweep_waits <= 12:
                return ActionPlan(
                    kind=ActionKind.WAIT,
                    state=state_enum,
                    reason=f"【{job.area_name}】已点击扫荡，等待「扫荡完成」结果（不重复点击）",
                    wait_sec=1.2,
                )
            self._sweep_pending = False
            self.report.record_task(
                self.task_key,
                status="partial",
                skip_reason=f"「{job.area_name}」点了扫荡但一直没看到「扫荡完成」，为免重复消耗体力已停止本项，请人工核对",
            )
            self._next_job()
            if self._finished:
                return None
            return navigate_back_to_lobby(obs, self.guard, purpose_zh=f"前往{self._jobs[self._idx].area_name}")

        # 2c. Battle pause menu (`继续` / `重新挑战` / `离开`): the bot never pauses on purpose -> resume.
        pause = {normalize_text(b.text): b for b in obs.ocr_boxes if b.norm_y >= 0.75}
        if all(k in pause for k in ("继续", "重新挑战", "离开")):
            self._in_active_battle = True
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=ScreenState.BATTLE_ACTIVE,
                reason=f"【{job.area_name}】战斗被暂停（关卡提示菜单），点击「继续」恢复战斗",
                target_px=pause["继续"].bbox.center,
                target_label="继续",
                matched_box=pause["继续"],
                wait_sec=1.2,
            )

        # 3. Delegate active combat, story skip, team prep, victory & defeat screens!
        if self._is_combat_or_prep_screen(obs, joined):
            return self._handle_combat_or_prep(job, obs, joined, state_enum)

        # 「关卡可进行：6/10次」 on the 冒险 card and the 素材关卡 page: shared by 角色素材 and 元素试炼.
        shared_seen = False
        if job.system_key == "material":
            shared = extract_remaining_attempts(obs, roi=(0.30, 0.15, 0.75, 0.98))
            if shared is not None and any("可进行" in b.text for b in obs.ocr_boxes):
                if self._material_left_at_start is None:
                    self._material_left_at_start = shared
                self._material_left, self._material_cap = shared
                shared_seen = True

        # 4. Check if target run quota is already satisfied!
        if job.target_runs > 0 and job.runs_done >= job.target_runs:
            self._next_job()
            if self._finished:
                return None
            nxt = self._jobs[self._idx]
            if nxt.system_key == "material" and find_box(obs, ("素材关卡",), roi=(0.0, 0.0, 0.22, 0.09), exact=True):
                return self.decide(obs)  # next material job is on this same page: no trip to the lobby
            return navigate_back_to_lobby(obs, self.guard, purpose_zh=f"前往{nxt.area_name}")

        # 5. Check if daily attempt limit for this area is exhausted ("剩余挑战次数：0/10" or "次数已满")
        # (Relics have no daily attempts; the `2/5` on 降临 cards is clear progress, not attempts.)
        if job.in_area and job.task_key not in ("relic", "advent_events"):
            rem_info = extract_remaining_attempts(obs)
            if (rem_info is not None and rem_info[0] == 0) or "次数已满" in joined or "今日关闭" in joined:
                if job.runs_done == 0:
                    self.report.record_task(
                        self.task_key,
                        status="skipped",
                        skip_reason=f"「{job.area_name}」今日免费挑战次数已用完(0次)或今日未开放，绝不花钻重置，已跳过",
                    )
                else:
                    self.report.record_task(
                        self.task_key,
                        status="completed",
                        action=f"「{job.area_name}」今日免费次数已全部刷完（共 {job.runs_done} 次）",
                    )
                self._next_job()
                return self.decide(obs)

        # 5b. The whole 素材关卡 system is spent for today: the 冒险 card and the 素材关卡 page both say
        # `挑战次数已经用尽` (live 2026-12-11). Skip every remaining material job honestly.
        spent = any(k in joined for k in ("次数已经用尽", "挑战次数已用尽")) or (shared_seen and self._material_left == 0)
        if job.system_key == "material" and spent:
            while not self._finished and self._jobs[self._idx].system_key == "material":
                cur = self._jobs[self._idx]
                self.report.record_task(
                    self.task_key,
                    status="completed" if cur.runs_done > 0 else "skipped",
                    skip_reason=f"「{cur.area_name}」今日素材关卡挑战次数已经用尽，绝不花钻重置，已跳过",
                )
                self._next_job()
            if self._finished:
                return None
            return self.decide(obs)

        # 6. Watchdog per job so an unfound/unopened event never loops forever
        job.ticks_without_progress += 1
        if job.ticks_without_progress > 24:
            self.report.record_task(
                self.task_key,
                status="partial" if job.runs_done > 0 else "skipped",
                skip_reason=f"「{job.area_name}」未在当前开放列表中找到或尚未解锁，已安全跳过",
            )
            self._next_job()
            return self.decide(obs)

        # 7. If target is Crusade first_clear inside Universal Queue, delegate to CrusadeStateMachine
        if job.system_key == "crusade" and job.exec_mode == "first_clear":
            return self._delegate_crusade_first_clear(job, obs)

        # 8. Navigate into area & select difficulty -> Sweep or Manual Battle
        return self._navigate_and_trigger_stage(job, obs, joined, state_enum)

    def _is_combat_or_prep_screen(self, obs: FrameObservation, joined: str) -> bool:
        if obs.story_skip_icon_px is not None:
            return True
        # Battle HUD without any cue word (live 2026-12-11, 战术关卡 fight): `Auto` bottom-left or the
        # `2:57` countdown top-left. Missing this sent the bot "back to lobby" mid-fight, which
        # pressed the top-left pause button.
        if obs.battle_auto_px is not None:
            return True
        for b in obs.ocr_boxes:
            bn = normalize_text(b.text)
            if bn.startswith("auto") and len(bn) <= 5 and b.norm_x <= 0.22 and b.norm_y >= 0.72:
                return True
            if _BATTLE_TIMER_RE.match(b.text.strip()) and b.norm_x <= 0.15 and b.norm_y <= 0.07:
                return True
        combat_cues = (
            "队伍总战斗力",
            "一键组队",
            "战斗开始",
            "开始战斗",
            "自动战斗中",
            "跳过战斗演出",
            "获得经验",
            "获得道具",
            "章节完成",
            "失败了",
            "战斗失败",
            "挑战失败",
            "召唤更多英雄",
            "召唤更多角色",
            "选别",
        )
        # A stage detail page (星等条件 + 扫荡) is not a fight, even when its text holds a cue:
        # 「可以获得经验书。」 contains 获得经验 (live 2026-12-12: 经验书挑战 was handed to combat).
        # Once the day's attempts are gone the buttons give way to 「挑战次数已经用尽」 (live 2026-12-13:
        # after the last sweep the bot clicked "next" on that page 14 times), so 星等条件 alone decides,
        # unless the team page's own words show.
        if "星等条件" in joined and not any(k in joined for k in ("一键组队", "战斗开始", "队伍总战斗力")):
            return False
        if any(normalize_text(k) in joined for k in PRE_BATTLE_PAGE_CUES):
            return False
        return any(normalize_text(c) in joined for c in combat_cues)

    def _handle_combat_or_prep(
        self, job: _FarmJob, obs: FrameObservation, joined: str, state_enum: ScreenState
    ) -> ActionPlan | None:
        # Sync team_build_mode & clear_strategy temporarily onto combat_helper context
        # The stage detail page says 「可以获得经验书。」, which holds the cue 获得经验 (live 2026-12-12:
        # a run "cleared" 经验书挑战4 without fighting, then clicked a missing 返回选关 140 times).
        on_detail_page = "战斗准备" in joined or "星等条件" in joined
        is_victory = any(k in joined for k in _VICTORY_CUES) and not on_detail_page
        is_defeat = any(k in joined for k in _DEFEAT_CUES)

        if is_victory and self._result_counted:
            return self._leave_victory_screen(job, obs)
        if is_victory and not self._in_active_battle:
            # A result page this run never fought for (live 2026-12-13: the run started on the previous
            # run's dark-tower result and booked it as a light-tower clear). Leave it, count nothing.
            self._result_counted = True
            return self._leave_victory_screen(job, obs)
        if is_victory:
            # The result's stars light up one by one: read too early, light tower 关卡3 (3★ on its
            # detail page) was booked as 0★ (live 2026-12-13). Look again before counting.
            v_stars = obs.star_conditions
            if (len(v_stars) != 3 or not all(c.achieved for c in v_stars)) and self._victory_star_waits < 2:
                self._victory_star_waits += 1
                return ActionPlan(
                    kind=ActionKind.WAIT,
                    state=ScreenState.BATTLE_VICTORY,
                    reason=f"【{job.area_name}】结算页的星星还在亮起，等一下再记星数（第 {self._victory_star_waits} 次）",
                    wait_sec=0.8,
                )
            self._victory_star_waits = 0
            self._result_counted = True
            self._in_active_battle = False
            self.combat_helper.note_progress()
            job.runs_done += 1
            job.ticks_without_progress = 0
            self.combat_helper.stats.stages_cleared += 1
            stars = _count_victory_earned_stars(obs)
            if job.system_key == "advent_event" and self._advent is not None:
                stop = self._advent.on_victory(stars, star_event=stars is not None)
                return stop or self._leave_victory_screen(job, obs)
            star_desc = f"（{stars}星）" if stars is not None else ""
            self.report.record_task(
                self.task_key,
                status="completed",
                action=f"「{job.area_name}」通关 1 次{star_desc}（累计 {job.runs_done} 次）",
                reward=f"「{job.area_name}」战斗结算掉落",
            )
            # Check first_clear 3-star priority pause rule!
            if (
                job.exec_mode == "first_clear"
                and job.clear_strategy == "three_star"
                and stars is not None
                and stars < 3
            ):
                if job.incomplete_action == "pause":
                    self.report.record_task(
                        self.task_key,
                        status="paused",
                        skip_reason=f"「{job.area_name}」本关仅获 {stars} 星（开启了三星优先暂停），已安全暂停",
                    )
                    return ActionPlan(
                        kind=ActionKind.STOP,
                        state=ScreenState.BATTLE_VICTORY,
                        reason=f"【{job.area_name}】三星优先模式下本关仅达成 {stars}/3 星，按设定立即安全暂停",
                        stop_reason=StopReason.THREE_STAR_INCOMPLETE,
                    )
                self.report.record_task(
                    self.task_key,
                    status="partial",
                    skip_reason=f"「{job.area_name}」本关 {stars}/3 星未满三星，按设定跳过继续下一关",
                )

            # If achieved 3 stars during fight_highest farming, re-enable fast sweep for remaining runs!
            if stars == 3 and job.exec_mode == "daily_farm":
                job.force_manual = False
            if self._material_left is not None:
                self._material_left = max(self._material_left - 1, 0)
            if is_tower_job(job) and job.exec_mode == "first_clear":
                # 推图: a win is enough to move on (the stars can be fetched later)
                job.tower_stage += 1
                job.tower_opens = 0

            return self._leave_victory_screen(job, obs)

        if is_defeat and self._result_counted:
            return self._leave_defeat_screen(job, obs)
        if is_defeat and not self._in_active_battle:
            # A defeat left over from before the run (live 2026-12-13): leave it, change nothing.
            self._result_counted = True
            return self._leave_defeat_screen(job, obs)
        if is_defeat:
            self._result_counted = True
            self._in_active_battle = False
            self.combat_helper.note_progress()
            self.combat_helper.stats.total_defeats += 1
            if job.system_key == "advent_event" and self._advent is not None:
                job.ticks_without_progress = 0
                self._advent.on_defeat()
                return self._leave_defeat_screen(job, obs)
            job.difficulty_offset += 1
            job.ticks_without_progress = 0
            if job.difficulty_offset > 4 or job.exec_mode == "first_clear":
                self.report.record_task(
                    self.task_key,
                    status="failed" if job.runs_done == 0 else "partial",
                    skip_reason=f"「{job.area_name}」当前战力无法通关该难度，已安全退出防止白耗资源",
                )
                self._next_job()
            else:
                self.report.record_task(
                    self.task_key,
                    status="partial",
                    action=f"「{job.area_name}」当前最高难度战败，自动降一档挑战次高难度",
                )
            return self._leave_defeat_screen(job, obs)

        # Delegate Stage Prep (auto team swap by star conditions + 一键组队/自选阵容) & Active Battle / Story Skip!
        self._in_active_battle = True
        return self.combat_helper.decide(obs)

    def _leave_victory_screen(self, job: _FarmJob, obs: FrameObservation) -> ActionPlan:
        # In first_clear mode, prefer clicking "下一关" if more runs remain; in daily_farm, return to stage panel.
        # Towers go back to their list instead, where the next stage's stars are checked first.
        if (
            job.exec_mode == "first_clear"
            and not is_tower_job(job)
            and job.system_key != "advent_event"  # back to the event page: the next stage is picked there
            and (job.target_runs == 0 or job.runs_done < job.target_runs)
        ):
            nxt = find_box(obs, ("下一关", "章节完成"))
            if nxt is not None:
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=ScreenState.BATTLE_VICTORY,
                    reason=f"【{job.area_name}】开荒胜利，点击「{nxt.text}」继续推进",
                    target_px=nxt.bbox.center,
                    target_label=nxt.text,
                    matched_box=nxt,
                    wait_sec=1.5,
                )
        leave_btn = find_box(obs, ("离开", "返回", "确定", "章节完成"))
        if leave_btn is not None:
            target_px = leave_btn.bbox.center
        else:
            # Icon row bottom-right: 重新挑战 | 离开 (door) | 统计 [| 下一关]. Without 下一关 (last stage of a
            # list, live 2026-12-16 四周年纪念塔 关卡5) the row moves right and 0.735 is empty background.
            nxt = find_box(obs, ("下一关",), roi=(0.70, 0.85, 1.0, 1.0), exact=True)
            target_px = obs.viewport.to_px(0.735 if nxt is not None else 0.858, 0.945)
        return ActionPlan(
            kind=ActionKind.CLICK,
            state=ScreenState.BATTLE_VICTORY,
            reason=f"【{job.area_name}】战斗胜利结算完成，返回副本选关页继续",
            target_px=target_px,
            target_label=leave_btn.text if leave_btn else "返回选关",
            wait_sec=1.5,
        )

    def _leave_defeat_screen(self, job: _FarmJob, obs: FrameObservation) -> ActionPlan:
        exit_btn = find_box(obs, ("EXIT", "离开", "返回"))
        # No button on 「Battle Failed」: the → icon bottom-right leaves it (as the 主线 machine does);
        # the 「Go」 shortcuts beside it open shops.
        t_px = exit_btn.bbox.center if exit_btn is not None else obs.viewport.to_px(0.940, 0.937)
        return ActionPlan(
            kind=ActionKind.CLICK,
            state=ScreenState.BATTLE_DEFEAT,
            reason=f"【{job.area_name}】战斗失利，点击退出结算页（绝不死磕）",
            target_px=t_px,
            target_label="退出战斗",
            wait_sec=1.5,
        )

    def _delegate_crusade_first_clear(self, job: _FarmJob, obs: FrameObservation) -> ActionPlan:
        plan = self.combat_helper.decide(obs)
        if plan.kind == ActionKind.STOP and plan.stop_reason in (
            StopReason.TARGET_STAGE_REACHED,
            StopReason.MAX_STAGES_REACHED,
            StopReason.CHAPTER_END,
        ):
            self.report.record_task(
                self.task_key,
                status="completed",
                action=f"主线开荒任务「{job.area_name}」已推进达成目标",
            )
            self._next_job()
            return navigate_back_to_lobby(obs, self.guard, purpose_zh="完成当前主线清单项")
        return plan

    def _navigate_and_trigger_stage(
        self, job: _FarmJob, obs: FrameObservation, joined: str, state_enum: ScreenState
    ) -> ActionPlan:
        pop = try_dismiss_reward_or_popup(obs, self.guard, state=state_enum)
        if pop is not None:
            return pop

        if job.system_key == "advent_event" and self._advent is not None:
            return self._navigate_advent(job, obs, joined, state_enum)

        # A locked tower stage still opens its detail page, with 「关卡未解锁 请先通过前一关卡」 and
        # no buttons (live 2026-12-13, 光之元素试炼塔 stage 6).
        if (
            is_tower_job(job) and "星等条件" in joined and "未解锁" in joined
            and find_box(obs, (job.area_name,), roi=(0.45, 0.12, 1.0, 0.26)) is not None
        ):
            back = ActionPlan(
                kind=ActionKind.CLICK, state=state_enum, reason=f"【{job.area_name}】这一关还没解锁，返回关卡列表",
                target_px=obs.viewport.to_px(0.045, 0.034), target_label="返回", wait_sec=1.3,
            )
            job.tower_opens = 0
            if job.exec_mode != "first_clear":
                job.difficulty_offset += 1  # sweep: try one stage lower
                return back
            self.report.record_task(
                self.task_key, status="partial" if job.runs_done else "skipped",
                skip_reason=f"「{job.area_name}」第 {job.tower_stage} 关还没解锁（要先通关前一关），这座塔先到这里",
            )
            self._next_job()
            if self._finished:
                return navigate_back_to_lobby(obs, self.guard, purpose_zh="素材关卡结束，返回大厅")
            return back

        # Step A: Are we already inside the Stage Detail / Sweep panel for `job.area_name`?
        has_sweep_or_prep = any(k in joined for k in ("扫荡", "扫荡五次", "战斗准备"))
        if has_sweep_or_prep and job.system_key == "material" and self._foreign_detail(job, obs):
            # Another area's detail page (live 2026-12-13: a tower run began on 火之遗迹 关卡2 and read
            # its stars as tower stage 1; on 0 stars push mode would have fought the relic).
            self._nav_back_ticks += 1
            return navigate_back_to_lobby(obs, self.guard, purpose_zh=f"前往{job.area_name}", step_count=self._nav_back_ticks)
        if has_sweep_or_prep:
            job.in_area = True
            return self._trigger_sweep_or_battle(job, obs, joined, state_enum)

        if is_tower_job(job):
            plan = self._navigate_tower(job, obs, state_enum)
            if plan is not None:
                return plan

        # Relics live on the 降临 activity page: pick the area by its centre title, the stage by its medal.
        if job.task_key == "relic":
            return self._navigate_relic(job, obs, joined, state_enum)
        if job.task_key == "universal_stages" and job.system_key in ("advent", "challenge", "memory"):
            return self._navigate_activity(job, obs, joined, state_enum)

        if job.system_key == "material" and find_box(obs, ("素材关卡",), roi=(0.0, 0.0, 0.22, 0.09), exact=True):
            plan = self._switch_material_category(job, obs, state_enum)
            if plan is not None:
                return plan

        # Step B: Is a difficulty list (`挑战1..4` / `关卡1..6` / `简单/一般/困难`) visible inside the area?
        area_norm = normalize_text(job.area_name.split("（")[0])
        base_short = area_norm.replace("挑战", "")
        if job.in_area or (area_norm and area_norm in joined):
            diff_box = self._pick_difficulty_box(job, obs)
            if diff_box is not None:
                job.in_area = True
                target = diff_box.bbox.center
                if job.system_key == "material" and diff_box.norm_x < 0.70:
                    # The row's name does nothing; its sword button at the right opens the stage
                    # (live 2026-12-12: 19 clicks on 「经验书挑战4」 opened nothing).
                    target = obs.viewport.to_px(0.826, diff_box.norm_y - 0.004)
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=state_enum,
                    reason=f"【{job.area_name}】选择目标难度「{diff_box.text}」",
                    target_px=target,
                    target_label=diff_box.text,
                    matched_box=diff_box,
                    wait_sec=1.1,
                )

        # Step C: Is the area card (`镇守挑战` / `火之遗迹(物理)` / `火之元素试炼塔`) visible on screen?
        search_terms = [job.area_name, job.area_name.split("（")[0]]
        if base_short and len(base_short) >= 2 and job.system_key == "material":
            search_terms.append(base_short)
        area_box = find_box(obs, search_terms)
        if area_box is not None and not is_on_main_lobby(obs):
            job.in_area = True
            job.route_idx = len(job.route)
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason=f"【{job.area_name}】找到副本入口「{area_box.text}」，点击进入",
                target_px=area_box.bbox.center,
                target_label=area_box.text,
                matched_box=area_box,
                wait_sec=1.3,
            )

        # Step C2: 素材关卡 lists its areas as an icon column without text; only the selected area's
        # name shows, and the panel loads slowly (live 2026-12-12: 经验书挑战 and 礼物挑战 were
        # reported "not open today" while both were open; 10/10 attempts stayed unused).
        if job.system_key == "material" and find_box(obs, ("素材关卡",), roi=(0.0, 0.0, 0.22, 0.09), exact=True):
            icon_y = next((y for k, y in _MATERIAL_AREA_ICONS if job.area_name.startswith(k)), None)
            if icon_y is not None and job.icon_clicks < 3:
                job.icon_clicks += 1
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=state_enum,
                    reason=f"【{job.area_name}】点左侧分类图标切到这一类（图标没有文字，面板加载较慢）",
                    target_px=obs.viewport.to_px(0.042, icon_y),
                    target_label=f"{job.area_name}分类图标",
                    wait_sec=2.5,
                )

        # Step D: Click sub-category tab if inside `素材关卡` / `降临` / `挑战关卡` (e.g. `遗迹挑战` / `元素试炼` / `角色体验`)
        if job.route_idx >= len(job.route) and job.sub_label_hint:
            tab_box = find_box(obs, (job.sub_label_hint, "遗迹挑战", "循环活动"))
            if tab_box is not None and job.tab_clicks >= 2:
                # The tab is already open and the area is still not listed: it is not open today.
                self.report.record_task(
                    self.task_key,
                    status="partial" if job.runs_done > 0 else "skipped",
                    skip_reason=f"「{job.area_name}」不在今天「{tab_box.text}」开放的列表里，已跳过",
                )
                self._next_job()
                if self._finished:
                    return None
                return navigate_back_to_lobby(obs, self.guard, purpose_zh=f"前往{self._jobs[self._idx].area_name}")
            if tab_box is not None:
                job.tab_clicks += 1
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=state_enum,
                    reason=f"【{job.area_name}】切换至子分类页签「{tab_box.text}」",
                    target_px=tab_box.bbox.center,
                    target_label=tab_box.text,
                    matched_box=tab_box,
                    wait_sec=1.2,
                )

        # Step E: Follow `job.route` from Main Lobby (`冒险 -> 素材关卡` / `冒险 -> 降临`)
        if job.route_idx == 0 and not is_on_main_lobby(obs):
            self._nav_back_ticks += 1
            return navigate_back_to_lobby(
                obs, self.guard, purpose_zh=f"前往{job.area_name}", step_count=self._nav_back_ticks
            )

        if job.route_idx < len(job.route):
            hop = job.route[job.route_idx]
            hop_box = find_box(obs, (hop,))
            if hop_box is not None:
                job.route_idx += 1
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=state_enum,
                    reason=f"【{job.area_name}】导航点击「{hop_box.text}」",
                    target_px=hop_box.bbox.center,
                    target_label=hop_box.text,
                    matched_box=hop_box,
                    wait_sec=1.3,
                )

        return ActionPlan(
            kind=ActionKind.WAIT,
            state=state_enum,
            reason=f"【{job.area_name}】正在等待副本界面响应...",
            wait_sec=1.1,
        )

    def _skip_material_job(self, job: _FarmJob, obs: FrameObservation, why: str) -> ActionPlan | None:
        self.report.record_task(
            self.task_key, status="partial" if job.runs_done else "skipped", skip_reason=f"「{job.area_name}」{why}"
        )
        self._next_job()
        if self._finished:
            return navigate_back_to_lobby(obs, self.guard, purpose_zh="素材关卡结束，返回大厅")
        return self.decide(obs)

    def _switch_material_category(
        self, job: _FarmJob, obs: FrameObservation, state_enum: ScreenState
    ) -> ActionPlan | None:
        """On the 素材关卡 page, open the job's category (角色素材 / 元素试炼) through the ≡ menu.

        The game remembers the last category, so after the towers the page opens on 元素试炼, where
        the role icons' y would hit tower icons (礼物 → 暗塔). None when the right one is open."""
        want = job.sub_label_hint
        label = find_box(obs, ("元素试炼", "角色素材"), roi=_CATEGORY_LABEL_ROI, exact=True)
        if label is not None and normalize_text(label.text) == want:
            return None
        # Live 2026-12-13: two ≡ clicks went unanswered while the connection was about to drop.
        if job.menu_clicks >= 6:
            return self._skip_material_job(job, obs, f"切不到「{want}」分类（左上角 ≡ 菜单点了 6 次没反应），已跳过")
        job.menu_clicks += 1
        item = find_box(obs, (want,), roi=_CATEGORY_MENU_ROI, exact=True)
        if item is not None:
            return ActionPlan(
                kind=ActionKind.CLICK, state=state_enum,
                reason=f"【{job.area_name}】在左上角菜单里选「{want}」",
                target_px=item.bbox.center, target_label=item.text, matched_box=item, wait_sec=2.0,
            )
        return ActionPlan(
            kind=ActionKind.CLICK, state=state_enum,
            reason=f"【{job.area_name}】点左上角分类名旁的 ≡，打开「角色素材 / 元素试炼」菜单",
            target_px=obs.viewport.to_px(*_MATERIAL_MENU_BTN), target_label="分类菜单", wait_sec=2.0,
        )

    def _navigate_tower(self, job: _FarmJob, obs: FrameObservation, state_enum: ScreenState) -> ActionPlan | None:
        """素材关卡 page → 元素试炼 menu → the tower's icon → a stage row. None when not on that page."""
        if find_box(obs, ("素材关卡",), roi=(0.0, 0.0, 0.22, 0.09), exact=True) is None:
            return None
        job.in_area = True
        job.route_idx = len(job.route)

        def skip(why: str) -> ActionPlan | None:
            return self._skip_material_job(job, obs, why)

        # 1. The category: the label left of ≡ says which one is open; the menu lists both.
        plan = self._switch_material_category(job, obs, state_enum)
        if plan is not None:
            return plan

        # 2. The tower: its name shows on the banner once its icon is picked.
        banner = find_box(obs, (job.area_name,), roi=(0.15, 0.22, 0.55, 0.40))
        if banner is None:
            icon_y = _TOWER_ICON_Y.get(job.area_name[:1])
            if icon_y is None or job.icon_clicks >= 3:
                return skip("左侧图标列里找不到这座塔（可能还没开放），已跳过")
            job.icon_clicks += 1
            return ActionPlan(
                kind=ActionKind.CLICK, state=state_enum,
                reason=f"【{job.area_name}】点左侧元素图标切到这座塔（图标没有文字）",
                target_px=obs.viewport.to_px(0.042, icon_y), target_label=f"{job.area_name}图标", wait_sec=2.0,
            )

        # 3. A stage row. 推图: the cursor stage; 扫荡: the highest visible stage, one lower each
        # time its detail page shows fewer than 3 stars.
        if job.exec_mode == "first_clear":
            stage = job.tower_stage
        else:
            stage = _TOWER_STAGES - job.difficulty_offset
        if stage < 1:
            return skip("还没有满三星的关卡，不能扫荡（可改用「推图」先打）")
        if stage > _TOWER_STAGES:
            return skip(f"全部 {_TOWER_STAGES} 关都已经通关")
        if job.tower_opens >= 3:
            return skip(f"关卡{stage}点了 3 次都没打开（多半还没解锁，要先通关前一关）")
        row_y = _TOWER_ROW_Y[stage - 1] + _tower_list_offset(obs)
        if not _TOWER_ROWS_TOP <= row_y <= _TOWER_ROWS_BOTTOM:
            if job.tower_drags >= 2:
                return skip(f"关卡{stage}翻了 2 次列表还是看不到，已跳过")
            job.tower_drags += 1
            up = row_y > _TOWER_ROWS_BOTTOM
            return ActionPlan(
                kind=ActionKind.DRAG, state=state_enum,
                reason=f"【{job.area_name}】第 {stage} 关不在可见范围，{'往上' if up else '往下'}拖关卡列表",
                target_px=obs.viewport.to_px(0.62, 0.75 if up else 0.40),
                drag_to_px=obs.viewport.to_px(0.62, 0.30 if up else 0.80),
                target_label="关卡列表", wait_sec=1.5,
            )
        job.tower_opens += 1
        job.tower_drags = 0
        job.detail_waits = 0
        return ActionPlan(
            kind=ActionKind.CLICK, state=state_enum,
            reason=f"【{job.area_name}】打开第 {stage} 关（点右侧剑形按钮）",
            target_px=obs.viewport.to_px(_TOWER_SWORD_X, row_y),
            target_label=f"关卡{stage}", wait_sec=1.3,
        )

    @staticmethod
    def _foreign_detail(job: _FarmJob, obs: FrameObservation) -> bool:
        """The detail page's title (「光之元素试炼塔关卡1」, 「经验书挑战经验书挑战3」, upper right) names another area."""
        want = normalize_text(job.area_name)
        for b in obs.ocr_boxes:
            t = normalize_text(b.text)
            if 0.45 <= b.norm_x <= 1.0 and 0.12 <= b.norm_y <= 0.26 and _DETAIL_TITLE_RE.search(t):
                return want not in t
        return False

    def _tower_detail(self, job: _FarmJob, obs: FrameObservation, state_enum: ScreenState) -> ActionPlan | None:
        """On a tower stage's detail page. 推图: cleared before (any star) → back, next stage; else fight.

        Cleared-but-not-3★ stages are left alone: refighting 关卡1 every day for a missing 光系英雄 star
        would spend the shared attempts without getting anywhere."""
        job.tower_opens = 0
        stars = obs.star_conditions
        if len(stars) != 3 and job.detail_waits < 3:
            job.detail_waits += 1
            return ActionPlan(
                kind=ActionKind.WAIT, state=state_enum,
                reason=f"【{job.area_name}】等关卡详情页的三条星级条件显示出来再决定",
                wait_sec=0.8,
            )
        if job.exec_mode == "first_clear" and len(stars) == 3 and any(c.achieved for c in stars):
            job.tower_stage += 1
            got = sum(c.achieved for c in stars)
            return ActionPlan(
                kind=ActionKind.CLICK, state=state_enum,
                reason=f"【{job.area_name}】第 {job.tower_stage - 1} 关已经通关（{got} 星），返回看下一关",
                target_px=obs.viewport.to_px(0.045, 0.056), target_label="返回", wait_sec=1.3,
            )
        return None

    # Left-hand 降临 area cards (centre points, measured live 2026-12-11).

    def _navigate_relic(
        self, job: _FarmJob, obs: FrameObservation, joined: str, state_enum: ScreenState
    ) -> ActionPlan:
        title = next(
            (normalize_text(b.text) for b in obs.ocr_boxes if b.norm_x < 0.16 and b.norm_y < 0.07), ""
        )
        want = _relic_key(job.area_name)

        if title:
            job.transition_waits = 0
        # 1. Activity page with the stage list: is the wanted relic selected? 挑战关卡 has the same list
        # (live 2026-12-13: a run that began there scanned the tactics cards for 火之遗迹 and gave up).
        if obs.activity_stage_rows and title in ("", "降临"):
            centre = next(
                (b for b in obs.ocr_boxes if 0.38 <= b.norm_x <= 0.66 and 0.16 <= b.norm_y <= 0.23 and "遗迹" in b.text),
                None,
            )
            got = _relic_key(centre.text) if centre is not None else ""
            if got and got not in job.seen_titles:
                job.seen_titles.append(got)
                job.ticks_without_progress = 0
            if got != want:
                # Same scan as 挑战关卡 (live 2026-12-11: clicking 5 fixed spots missed 火之遗迹（物理）
                # when the list was scrolled and a click was swallowed).
                kinds = _card_tags(obs)
                if kinds and "循环活动" not in kinds and job.category_clicks < len(_RELIC_CATEGORY_SLOTS):
                    ny = _RELIC_CATEGORY_SLOTS[job.category_clicks]
                    job.category_clicks += 1
                    job.at_top, job.top_drags, job.top_signature = False, 0, ()
                    job.cards_tried.clear()
                    job.pending_card_y = None
                    return ActionPlan(
                        kind=ActionKind.CLICK,
                        state=state_enum,
                        reason=f"【{job.area_name}】列表停在「{kinds[0]}」分类，切到左侧「循环活动」分类（遗迹在这一类）",
                        target_px=obs.viewport.to_px(0.085, ny),
                        target_label="循环活动分类",
                        wait_sec=1.6,
                    )
                tags = [
                    b for b in obs.ocr_boxes
                    if 0.10 <= b.norm_x <= 0.22 and 0.12 <= b.norm_y <= 0.97 and _CARD_TAG_RE.match(normalize_text(b.text))
                ]
                return self._scan_cards(job, obs, tags, got, centre.text if centre else "?", "降临", state_enum)
            job.in_area = True
            unlocked = [r for r in obs.activity_stage_rows if r.unlocked]
            if job.strategy == "fight_highest" or job.force_manual:
                pool = unlocked
            else:
                pool = [r for r in unlocked if r.stars == 3]
            if not pool:
                self.report.record_task(
                    self.task_key,
                    status="partial" if job.runs_done > 0 else "skipped",
                    skip_reason=f"「{job.area_name}」还没有满三星的关卡，不能扫荡（可改为「手打最高难度」先开荒）",
                )
                self._next_job()
                if self._finished:
                    return ActionPlan(kind=ActionKind.WAIT, state=state_enum, reason="遗迹日常结束", wait_sec=0.5)
                return self.decide(obs)
            pool.sort(key=lambda r: r.stage_no, reverse=True)
            row = pool[min(job.difficulty_offset, len(pool) - 1)]
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason=f"【{job.area_name}】选择关卡{row.stage_no}（{row.stars}/3 星）",
                target_px=row.px,
                target_label=f"关卡{row.stage_no}",
                wait_sec=1.4,
            )

        # 2. 降临 entrance page (`降临` and `记忆档案馆` cards): open the 降临 card.
        if title == "降临":
            card = next(
                (b for b in obs.ocr_boxes if normalize_text(b.text) == "降临" and b.norm_y > 0.6),
                None,
            )
            if card is not None:
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=state_enum,
                    reason=f"【{job.area_name}】进入「降临」活动列表",
                    target_px=obs.viewport.to_px(card.norm_x, card.norm_y - 0.04),
                    target_label=card.text,
                    matched_box=card,
                    wait_sec=1.6,
                )
            return ActionPlan(kind=ActionKind.WAIT, state=state_enum, reason=f"【{job.area_name}】等待降临页面加载...", wait_sec=1.2)

        # 3. Lobby: the `降临` entry sits on the right edge, above 冒险.
        if is_on_main_lobby(obs):
            entry = find_box(obs, ("降临",), exact=True, roi=(0.85, 0.65, 1.0, 0.88))
            px = entry.bbox.center if entry is not None else obs.viewport.to_px(0.950, 0.760)
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason=f"【{job.area_name}】从大厅点击「降临」",
                target_px=px,
                target_label="降临",
                matched_box=entry,
                wait_sec=1.6,
            )

        # 4. A title-less frame is the transition animation between pages: wait it out.
        if not title and not is_on_main_lobby(obs):
            job.transition_waits += 1
            if job.transition_waits <= 5:
                return ActionPlan(
                    kind=ActionKind.WAIT, state=state_enum, reason=f"【{job.area_name}】页面切换中...", wait_sec=1.2
                )
        job.transition_waits = 0

        # 5. Anything else (stage detail left behind, other pages): back to the lobby first.
        self._nav_back_ticks += 1
        return navigate_back_to_lobby(obs, self.guard, purpose_zh=f"前往{job.area_name}", step_count=self._nav_back_ticks)

    def _navigate_advent(
        self, job: _FarmJob, obs: FrameObservation, joined: str, state_enum: ScreenState
    ) -> ActionPlan:
        """降临 → 期间活动 (see advent_events.py): entry pages here, the event page in the planner."""
        adv = self._advent
        assert adv is not None
        title = next((normalize_text(b.text) for b in obs.ocr_boxes if b.norm_x < 0.16 and b.norm_y < 0.07), "")
        if title:
            job.transition_waits = 0
        if "战斗准备" in joined and detail_header(obs) is not None:
            plan = adv.detail_page(obs, joined)
            if plan.target_label == "战斗准备":
                self._in_active_battle = True  # this run starts the fight: its result page will count
                job.ticks_without_progress = 0
            return plan
        entrance = title == "降临" and find_box(obs, ("记忆档案馆",), exact=True) is not None
        if title == "降临" and not entrance:
            plan = adv.event_page(obs)
            if plan is None:
                return self._skip_job(job, obs, state_enum, adv.summary(), done=True)
            if plan.kind != ActionKind.WAIT:
                job.ticks_without_progress = 0
            return plan
        if job.entry_clicks > 8:
            return self._skip_job(job, obs, state_enum, "进不去「降临」活动页，已跳过")
        if entrance:
            card = next((b for b in obs.ocr_boxes if normalize_text(b.text) == "降临" and b.norm_y > 0.6), None)
            if card is not None:
                job.entry_clicks += 1
                return ActionPlan(
                    kind=ActionKind.CLICK, state=state_enum, reason="【降临活动】进入「降临」活动列表",
                    target_px=obs.viewport.to_px(card.norm_x, card.norm_y - 0.04), target_label=card.text,
                    matched_box=card, wait_sec=1.6,
                )
        if is_on_main_lobby(obs):
            job.entry_clicks += 1
            entry = find_box(obs, ("降临",), exact=True, roi=(0.85, 0.65, 1.0, 0.88))
            px = entry.bbox.center if entry is not None else obs.viewport.to_px(0.950, 0.760)
            return ActionPlan(
                kind=ActionKind.CLICK, state=state_enum, reason="【降临活动】从大厅点击「降临」",
                target_px=px, target_label="降临", matched_box=entry, wait_sec=1.6,
            )
        if not title:
            job.transition_waits += 1
            # Our own fight shows no page title for its whole length, the victory pose not one word
            # (live 2026-12-16: after ~25 s the back arrow was clicked on that pose).
            if job.transition_waits <= (60 if self._in_active_battle else 5):
                if self._in_active_battle:
                    job.ticks_without_progress = 0  # bounded by the 60 waits instead
                return ActionPlan(kind=ActionKind.WAIT, state=state_enum, reason="【降临活动】页面切换中...", wait_sec=1.2)
        job.transition_waits = 0
        self._nav_back_ticks += 1
        return navigate_back_to_lobby(obs, self.guard, purpose_zh="前往降临活动", step_count=self._nav_back_ticks)

    def _skip_job(self, job: _FarmJob, obs: FrameObservation, state_enum: ScreenState, why: str, *, done: bool = False) -> ActionPlan:
        self.report.record_task(
            self.task_key,
            status="completed" if done else ("partial" if job.runs_done > 0 else "skipped"),
            **({"action": why} if done else {"skip_reason": why}),
        )
        self._next_job()
        if self._finished:
            return ActionPlan(kind=ActionKind.WAIT, state=state_enum, reason="关卡清单执行完毕", wait_sec=0.5)
        return self.decide(obs) or ActionPlan(kind=ActionKind.WAIT, state=state_enum, reason="切换下一项", wait_sec=0.5)

    def _navigate_activity(
        self, job: _FarmJob, obs: FrameObservation, joined: str, state_enum: ScreenState
    ) -> ActionPlan:
        """Universal 挑战关卡 / 降临 / 记忆档案馆 jobs (same ActivityArea page as relics, live 2026-12-11).

        Area cards carry no name: pick the category tab, click cards one by one until the centre
        title matches, dragging the list when every visible card was tried; the stage is a medal
        of the right-hand `通关奖励` column.
        """
        title = next((normalize_text(b.text) for b in obs.ocr_boxes if b.norm_x < 0.16 and b.norm_y < 0.07), "")
        if title:
            job.transition_waits = 0
        page, card_word = _activity_page_for(job)
        want = _relic_key(job.area_name)

        if obs.activity_stage_rows and title == page:
            # 1. Category tab (挑战关卡 only): its cards all carry the category tag.
            tags = [
                b for b in obs.ocr_boxes
                if 0.10 <= b.norm_x <= 0.22 and 0.12 <= b.norm_y <= 0.97 and _CARD_TAG_RE.match(normalize_text(b.text))
            ]
            if page == "挑战关卡" and not job.category_ok:
                tag, icon_ny = _challenge_category(job.area_name)
                if tag is None or (tags and all(normalize_text(t.text) == tag for t in tags)):
                    if tag is None and job.category_clicks == 0:
                        job.category_clicks += 1
                        return ActionPlan(
                            kind=ActionKind.CLICK, state=state_enum, reason=f"【{job.area_name}】选择左侧「全部」分类",
                            target_px=obs.viewport.to_px(0.085, icon_ny), target_label="分类", wait_sec=1.3,
                        )
                    job.category_ok = True
                    job.cards_tried.clear()
                else:
                    if job.category_clicks >= 3:
                        return self._skip_job(job, obs, state_enum, f"「{job.area_name}」切不到「{tag}」分类，已跳过")
                    job.category_clicks += 1
                    return ActionPlan(
                        kind=ActionKind.CLICK, state=state_enum, reason=f"【{job.area_name}】切换左侧「{tag}」分类",
                        target_px=obs.viewport.to_px(0.085, icon_ny), target_label="分类", wait_sec=1.3,
                    )

            # 2. Is the wanted area selected (centre title)?
            centre = next(
                (b for b in obs.ocr_boxes if 0.38 <= b.norm_x <= 0.66 and 0.16 <= b.norm_y <= 0.23 and len(b.text) >= 3),
                None,
            )
            got = _relic_key(centre.text) if centre is not None else ""
            if got and got not in job.seen_titles:
                job.seen_titles.append(got)
                job.ticks_without_progress = 0  # scanning cards is progress: keep the watchdog off
            if not got or not _area_title_matches(want, got):
                return self._scan_cards(job, obs, tags, got, centre.text if centre else "?", page, state_enum)

            # 3. Right area: choose the stage medal.
            job.in_area = True
            row, why, done = _pick_activity_row(job, obs.activity_stage_rows)
            if row is None:
                return self._skip_job(job, obs, state_enum, f"「{job.area_name}」{why}", done=done)
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason=f"【{job.area_name}】选择关卡{row.stage_no}（{row.stars}/3 星）",
                target_px=row.px,
                target_label=f"关卡{row.stage_no}",
                wait_sec=1.4,
            )

        # 4. Entry pages.
        if job.entry_clicks > 8:
            return self._skip_job(job, obs, state_enum, f"「{job.area_name}」进不去「{page}」页，已跳过")
        if page != "挑战关卡" and title == "降临":
            card = next((b for b in obs.ocr_boxes if normalize_text(b.text) == card_word and b.norm_y > 0.6), None)
            if card is not None:
                job.entry_clicks += 1
                return ActionPlan(
                    kind=ActionKind.CLICK, state=state_enum, reason=f"【{job.area_name}】进入「{card_word}」",
                    target_px=obs.viewport.to_px(card.norm_x, card.norm_y - 0.04), target_label=card.text,
                    matched_box=card, wait_sec=1.6,
                )
        if page == "挑战关卡" and title == "冒险":
            entry = find_box(obs, ("挑战关卡",), exact=True)
            if entry is not None:
                job.entry_clicks += 1
                return ActionPlan(
                    kind=ActionKind.CLICK, state=state_enum, reason=f"【{job.area_name}】进入「挑战关卡」",
                    target_px=entry.bbox.center, target_label=entry.text, matched_box=entry, wait_sec=1.6,
                )
        if is_on_main_lobby(obs):
            job.entry_clicks += 1
            if page == "挑战关卡":
                entry = find_box(obs, ("冒险",), exact=True, roi=(0.85, 0.85, 1.0, 1.0))
                px = entry.bbox.center if entry is not None else obs.viewport.to_px(0.939, 0.966)
                label = "冒险"
            else:
                entry = find_box(obs, ("降临",), exact=True, roi=(0.85, 0.65, 1.0, 0.88))
                px = entry.bbox.center if entry is not None else obs.viewport.to_px(0.950, 0.760)
                label = "降临"
            return ActionPlan(
                kind=ActionKind.CLICK, state=state_enum, reason=f"【{job.area_name}】从大厅点击「{label}」",
                target_px=px, target_label=label, matched_box=entry, wait_sec=1.6,
            )
        if not title or title == page:
            job.transition_waits += 1
            if job.transition_waits <= 5:
                return ActionPlan(kind=ActionKind.WAIT, state=state_enum, reason=f"【{job.area_name}】页面切换中...", wait_sec=1.2)
        job.transition_waits = 0
        self._nav_back_ticks += 1
        return navigate_back_to_lobby(obs, self.guard, purpose_zh=f"前往{job.area_name}", step_count=self._nav_back_ticks)

    def _scan_cards(
        self,
        job: _FarmJob,
        obs: FrameObservation,
        tags: list[OcrBox],
        got: str,
        shown: str,
        page: str,
        state_enum: ScreenState,
    ) -> ActionPlan:
        """The selected area is not the wanted one: next card, list drag, or an honest skip."""
        centre_text = shown
        # The list keeps its last scroll position: pull it back to the top first, until the
        # card tags stop moving (live 2026-12-11 a scan started mid-list and missed the top).
        if not job.at_top:
            sig = tuple(round(t.norm_y, 2) for t in sorted(tags, key=lambda b: b.norm_y))
            if (job.top_drags > 0 and sig == job.top_signature) or job.top_drags >= 8:
                job.at_top = True
                job.cards_tried.clear()
            else:
                job.top_signature = sig
                job.top_drags += 1
                return ActionPlan(
                    kind=ActionKind.DRAG,
                    state=state_enum,
                    reason=f"【{job.area_name}】先把卡片列表拉回顶部再逐张查找",
                    target_px=obs.viewport.to_px(0.23, 0.30),
                    drag_to_px=obs.viewport.to_px(0.23, 0.85),
                    target_label="卡片列表",
                    wait_sec=2.5,
                )
        if job.pending_card_y is not None:
            py = job.pending_card_y
            if got == job.title_before and job.card_retry < 1:
                job.card_retry += 1
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=state_enum,
                    reason=f"【{job.area_name}】卡片没反应（列表可能还在滑动），再点一次",
                    target_px=obs.viewport.to_px(0.25, py + 0.07),
                    target_label="区域卡片",
                    wait_sec=1.2,
                )
            job.cards_tried.append(py)
            job.pending_card_y, job.card_retry = None, 0
        fresh = [
            t for t in sorted(tags, key=lambda b: b.norm_y)
            if t.norm_y + 0.07 <= 0.93 and all(abs(t.norm_y - y) > 0.03 for y in job.cards_tried)
        ]
        if fresh:
            t = fresh[0]
            job.pending_card_y, job.title_before, job.card_retry = t.norm_y, got, 0
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason=f"【{job.area_name}】当前是「{centre_text}」，点左侧下一张卡片",
                target_px=obs.viewport.to_px(0.25, t.norm_y + 0.07),
                target_label="区域卡片",
                wait_sec=1.2,
            )
        # Every visible card tried: drag the list up for more; stop when nothing new shows.
        if len(job.seen_titles) == job.seen_at_last_drag or job.drags >= 15:
            return self._skip_job(
                job, obs, state_enum, f"「{job.area_name}」在「{page}」页的卡片里没找到（看过 {len(job.seen_titles)} 个），已跳过"
            )
        job.seen_at_last_drag = len(job.seen_titles)
        job.drags += 1
        job.cards_tried.clear()
        job.pending_card_y = None
        return ActionPlan(
            kind=ActionKind.DRAG,
            state=state_enum,
            reason=f"【{job.area_name}】可见卡片都不是，往下翻卡片列表",
            target_px=obs.viewport.to_px(0.23, 0.85),
            drag_to_px=obs.viewport.to_px(0.23, 0.30),
            target_label="卡片列表",
            wait_sec=2.5,  # let the list stop gliding before clicking a card
        )

    def _pick_difficulty_box(self, job: _FarmJob, obs: FrameObservation) -> OcrBox | None:
        stage_boxes = find_all_boxes(
            obs,
            ("挑战1", "挑战2", "挑战3", "挑战4", "关卡1", "关卡2", "关卡3", "关卡4", "关卡5", "关卡6", "简单", "一般", "困难", "试炼"),
            roi=(0.15, 0.12, 0.96, 0.90),
        )
        if not stage_boxes:
            return None

        # Parse numeric tier so we can sort reliably
        scored: list[tuple[int, float, OcrBox]] = []
        tier_words = {"简单": 1, "一般": 2, "困难": 3}
        for b in stage_boxes:
            bn = normalize_text(b.text)
            if any(locked in bn for locked in ("未解锁", "锁定")):
                continue
            m = _STAGE_NUM_RE.search(bn)
            tier = int(m.group(1)) if m else next((v for k, v in tier_words.items() if k in bn), 0)
            scored.append((tier, b.norm_y, b))

        if not scored:
            return None

        # Fixed target stage
        if job.target_stage_no > 0:
            exact = [b for tier, _, b in scored if tier == job.target_stage_no]
            if exact:
                return exact[0]

        if job.exec_mode == "first_clear":
            # First clear starts from lowest unpassed stage upward
            scored.sort(key=lambda x: (x[0], x[1]))
            idx = min(job.runs_done, len(scored) - 1)
            return scored[idx][2]

        # Daily farm picks HIGHEST unlocked difficulty minus `difficulty_offset`
        scored.sort(key=lambda x: (-x[0], -x[1]))
        idx = min(job.difficulty_offset, len(scored) - 1)
        return scored[idx][2]

    def _trigger_sweep_or_battle(
        self, job: _FarmJob, obs: FrameObservation, joined: str, state_enum: ScreenState
    ) -> ActionPlan:
        if is_tower_job(job):
            plan = self._tower_detail(job, obs, state_enum)
            if plan is not None:
                return plan
        # First verify whether user selected `fight_highest` AND current stage is NOT yet 3-starred!
        unachieved_conds = [c for c in obs.star_conditions if not c.achieved]
        is_not_three_star = bool(obs.star_conditions and len(unachieved_conds) > 0) or ("未达三星" in joined)

        want_manual = (
            job.exec_mode == "first_clear"
            or job.force_manual
            or (job.strategy == "fight_highest" and is_not_three_star)
        )

        if (
            not want_manual
            and job.strategy == "sweep_three_star"
            and is_not_three_star
            and job.difficulty_offset < 4
        ):
            # Sweeping needs 3 stars and this difficulty has fewer (live 2026-12-12: 经验书挑战4
            # is 2★, its sweep buttons are grey): one difficulty lower, back on the list.
            job.difficulty_offset += 1
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason=f"【{job.area_name}】这一难度未满三星不能扫荡，退回选关页改选低一级难度",
                target_px=obs.viewport.to_px(0.045, 0.056),
                target_label="返回",
                wait_sec=1.3,
            )

        if not want_manual:
            rem_needed = (job.target_runs - job.runs_done) if job.target_runs > 0 else 5
            if job.system_key == "material" and self._material_left is not None:
                rem_needed = min(rem_needed, self._material_left)  # attempts shared across the page
            if rem_needed >= 5:
                # Bottom button row only: the result popup's title also reads `扫荡5次`.
                sw5 = find_box(obs, ("扫荡五次", "扫荡5次", "扫荡10次"), exact=True, roi=(0.35, 0.70, 0.95, 0.92))
                if sw5 is not None:
                    self._sweep_pending = True
                    self._sweep_waits = 0
                    self._last_sweep_batch = 10 if "10" in sw5.text else 5
                    return ActionPlan(
                        kind=ActionKind.CLICK,
                        state=state_enum,
                        reason=f"【{job.area_name}】当前关卡已满三星，点击「{sw5.text}」快速扫荡",
                        target_px=sw5.bbox.center,
                        target_label=sw5.text,
                        matched_box=sw5,
                        wait_sec=1.3,
                    )
            sw1 = find_box(obs, ("扫荡",), exact=True, roi=(0.35, 0.70, 0.95, 0.92))
            if sw1 is not None:
                self._sweep_pending = True
                self._sweep_waits = 0
                self._last_sweep_batch = 1
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=state_enum,
                    reason=f"【{job.area_name}】点击「{sw1.text}」执行三星扫荡",
                    target_px=sw1.bbox.center,
                    target_label=sw1.text,
                    matched_box=sw1,
                    wait_sec=1.3,
                )

        prep_btn = find_box(obs, ("战斗准备", "开始挑战", "挑战"))
        if prep_btn is not None:
            why = (
                "该最高难度尚未满三星，进入编队按三星条件配队手打冲三星"
                if (job.strategy == "fight_highest" and is_not_three_star)
                else "进入编队准备手打通关"
            )
            self._in_active_battle = True  # this run starts the fight: its result page will count
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason=f"【{job.area_name}】{why} → 点击「{prep_btn.text}」",
                target_px=prep_btn.bbox.center,
                target_label=prep_btn.text,
                matched_box=prep_btn,
                wait_sec=1.3,
            )

        return ActionPlan(
            kind=ActionKind.WAIT,
            state=state_enum,
            reason=f"【{job.area_name}】正在核对关卡星级与操作按钮...",
            wait_sec=1.0,
        )
