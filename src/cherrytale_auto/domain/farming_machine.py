from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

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
from .state_machine import CrusadeStateMachine

_STAGE_NUM_RE = re.compile(r"(?:关卡|挑战|试炼|第)\s*(\d{1,3})")

_VICTORY_CUES = ("获得经验", "获得道具", "章节完成", "秒后返回")
_DEFEAT_CUES = ("失败了", "战斗失败", "挑战失败")


def _count_victory_earned_stars(obs: FrameObservation) -> int | None:
    """Lit stars on `BattleResult_Main`, or None when the 3 star rows were not detected."""
    stars = obs.star_conditions
    if len(stars) != 3:
        return None
    return sum(1 for c in stars if c.achieved)


def _relic_key(text: str) -> str:
    """`火之遗迹（物理）` / `【火之遗迹(物理)】` / `火之遗迹－物理` -> `火之遗迹物理`."""
    return re.sub(r"[()（）【】\[\]－\-\s·]", "", text)


@dataclass
class _FarmJob:
    task_key: str  # "material" | "relic" | "universal_stages"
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
    card_idx: int = 0  # 降临 left-hand area card currently being tried
    transition_waits: int = 0  # consecutive title-less (loading / transition) frames


def _build_jobs_for_task(
    config: RunConfig,
    task_key: Literal["material", "relic", "universal_stages"],
) -> list[_FarmJob]:
    jobs: list[_FarmJob] = []
    if task_key == "material":
        mcfg = config.daily.material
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
    else:
        for item in config.daily.universal_queue:
            jobs.append(_job_from_queue_item(item))
    return jobs


def _job_from_queue_item(item: StageQueueItem) -> _FarmJob:
    route_map: dict[str, tuple[str, ...]] = {
        "crusade": ("冒险", "讨伐"),
        "material": ("冒险", "素材关卡"),
        "advent": ("冒险", "降临"),
        "challenge": ("冒险", "挑战关卡"),
        "grandline": ("冒险", "辉煌航迹"),
        "memory": ("冒险", "降临", "记忆档案馆"),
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
    task_key: Literal["material", "relic", "universal_stages"]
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
    _finished: bool = False

    def __post_init__(self) -> None:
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
        return ScreenState.UNIVERSAL_STAGE

    def _next_job(self) -> None:
        self._idx += 1
        self._nav_back_ticks = 0
        self._in_active_battle = False
        if self._idx >= len(self._jobs):
            self._finished = True

    def decide(self, obs: FrameObservation) -> ActionPlan | None:
        if self._finished or self._idx >= len(self._jobs):
            self._finished = True
            return None

        job = self._jobs[self._idx]
        state_enum = self._state_tag()
        joined = screen_joined_norm(obs)

        if not any(normalize_text(c) in joined for c in _VICTORY_CUES + _DEFEAT_CUES):
            self._result_counted = False

        # 1. Check sweep completion popup ("扫荡完成" / "已成功扫荡")
        if "扫荡完成" in joined or "已成功扫荡" in joined:
            self._sweep_pending = False
            self._sweep_waits = 0
            if not self._sweep_counted:
                self._sweep_counted = True
                job.runs_done += self._last_sweep_batch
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

        # 3. Delegate active combat, story skip, team prep, victory & defeat screens!
        if self._is_combat_or_prep_screen(obs, joined):
            return self._handle_combat_or_prep(job, obs, joined, state_enum)

        # 4. Check if target run quota is already satisfied!
        if job.target_runs > 0 and job.runs_done >= job.target_runs:
            self._next_job()
            if self._finished:
                return None
            return navigate_back_to_lobby(obs, self.guard, purpose_zh=f"前往{self._jobs[self._idx].area_name}")

        # 5. Check if daily attempt limit for this area is exhausted ("剩余挑战次数：0/10" or "次数已满")
        # (Relics have no daily attempts; the `2/5` on 降临 cards is clear progress, not attempts.)
        if job.in_area and job.task_key != "relic":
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
        if job.system_key == "material" and any(k in joined for k in ("次数已经用尽", "挑战次数已用尽")):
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
            "选别",
        )
        return any(normalize_text(c) in joined for c in combat_cues)

    def _handle_combat_or_prep(
        self, job: _FarmJob, obs: FrameObservation, joined: str, state_enum: ScreenState
    ) -> ActionPlan | None:
        # Sync team_build_mode & clear_strategy temporarily onto combat_helper context
        is_victory = any(k in joined for k in _VICTORY_CUES)
        is_defeat = any(k in joined for k in _DEFEAT_CUES)

        if is_victory and self._result_counted:
            return self._leave_victory_screen(job, obs)
        if is_victory:
            self._result_counted = True
            self._in_active_battle = False
            job.runs_done += 1
            job.ticks_without_progress = 0
            self.combat_helper.stats.stages_cleared += 1
            stars = _count_victory_earned_stars(obs)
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

            return self._leave_victory_screen(job, obs)

        if is_defeat and self._result_counted:
            return self._leave_defeat_screen(job, obs)
        if is_defeat:
            self._result_counted = True
            self._in_active_battle = False
            self.combat_helper.stats.total_defeats += 1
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
        # In first_clear mode, prefer clicking "下一关" if more runs remain; in daily_farm, return to stage panel
        if job.exec_mode == "first_clear" and (job.target_runs == 0 or job.runs_done < job.target_runs):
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
        target_px = leave_btn.bbox.center if leave_btn is not None else obs.viewport.to_px(0.735, 0.945)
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
        t_px = exit_btn.bbox.center if exit_btn is not None else obs.viewport.to_px(0.39, 0.87)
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

        # Step A: Are we already inside the Stage Detail / Sweep panel for `job.area_name`?
        has_sweep_or_prep = any(k in joined for k in ("扫荡", "扫荡五次", "战斗准备"))
        if has_sweep_or_prep:
            job.in_area = True
            return self._trigger_sweep_or_battle(job, obs, joined, state_enum)

        # Relics live on the 降临 activity page: pick the area by its centre title, the stage by its medal.
        if job.task_key == "relic":
            return self._navigate_relic(job, obs, joined, state_enum)

        # Step B: Is a difficulty list (`挑战1..4` / `关卡1..6` / `简单/一般/困难`) visible inside the area?
        area_norm = normalize_text(job.area_name.split("（")[0])
        base_short = area_norm.replace("挑战", "")
        if job.in_area or (area_norm and area_norm in joined):
            diff_box = self._pick_difficulty_box(job, obs)
            if diff_box is not None:
                job.in_area = True
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=state_enum,
                    reason=f"【{job.area_name}】选择目标难度「{diff_box.text}」",
                    target_px=diff_box.bbox.center,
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

    # Left-hand 降临 area cards (centre points, measured live 2026-12-11).
    _ADVENT_CARD_NY = (0.22, 0.38, 0.54, 0.70, 0.86)

    def _navigate_relic(
        self, job: _FarmJob, obs: FrameObservation, joined: str, state_enum: ScreenState
    ) -> ActionPlan:
        title = next(
            (normalize_text(b.text) for b in obs.ocr_boxes if b.norm_x < 0.16 and b.norm_y < 0.07), ""
        )
        want = _relic_key(job.area_name)

        if title:
            job.transition_waits = 0
        # 1. Activity page with the stage list: is the wanted relic selected?
        if obs.activity_stage_rows:
            centre = next(
                (b for b in obs.ocr_boxes if 0.38 <= b.norm_x <= 0.66 and 0.16 <= b.norm_y <= 0.23 and "遗迹" in b.text),
                None,
            )
            if centre is None or _relic_key(centre.text) != want:
                if job.card_idx >= len(self._ADVENT_CARD_NY):
                    self.report.record_task(
                        self.task_key,
                        status="partial" if job.runs_done > 0 else "skipped",
                        skip_reason=f"「{job.area_name}」不在降临页左侧当前开放的遗迹里，已跳过",
                    )
                    self._next_job()
                    if self._finished:
                        return ActionPlan(kind=ActionKind.WAIT, state=state_enum, reason="遗迹日常结束", wait_sec=0.5)
                    return self.decide(obs)
                ny = self._ADVENT_CARD_NY[job.card_idx]
                job.card_idx += 1
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=state_enum,
                    reason=f"【{job.area_name}】当前选中「{centre.text if centre else '?'}」，切换左侧第 {job.card_idx} 张遗迹卡",
                    target_px=obs.viewport.to_px(0.23, ny),
                    target_label="遗迹卡",
                    wait_sec=1.2,
                )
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
        # First verify whether user selected `fight_highest` AND current stage is NOT yet 3-starred!
        unachieved_conds = [c for c in obs.star_conditions if not c.achieved]
        is_not_three_star = bool(obs.star_conditions and len(unachieved_conds) > 0) or ("未达三星" in joined)

        want_manual = (
            job.exec_mode == "first_clear"
            or job.force_manual
            or (job.strategy == "fight_highest" and is_not_three_star)
        )

        if not want_manual:
            rem_needed = (job.target_runs - job.runs_done) if job.target_runs > 0 else 5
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
