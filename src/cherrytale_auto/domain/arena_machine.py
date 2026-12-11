from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from .daily_models import ExecutionReport
from .models import ActionKind, ActionPlan, FrameObservation, OcrBox, RunConfig, ScreenState
from .navigation import (
    extract_remaining_attempts,
    find_all_boxes,
    find_box,
    is_on_main_lobby,
    navigate_back_to_lobby,
    parse_player_and_opponent_powers,
    screen_joined_norm,
    try_dismiss_reward_or_popup,
)
from .safety import DiamondSafetyGuard, normalize_text


@dataclass
class _ArenaModeJob:
    mode_key: Literal["yimo", "pvp", "wudou"]
    title: str
    entry_label: str
    route_idx: int = 0
    fights_done: int = 0
    wins: int = 0
    losses: int = 0
    refreshes_done: int = 0
    claimed_boxes: bool = False
    one_touch_clicked: bool = False
    last_fight_start_ts: float = 0.0
    ticks_idle: int = 0


@dataclass
class ArenaStateMachine:
    """Visual state machine for Coliseum 3 daily modes (`失控炼成阵` / `竞技场` / `天命对决`)."""

    config: RunConfig
    guard: DiamondSafetyGuard
    report: ExecutionReport
    _jobs: list[_ArenaModeJob] = field(default_factory=list)
    _idx: int = 0
    _nav_back_ticks: int = 0
    _cached_self_power: int | None = None
    # The settlement screen stays visible for several ticks; count each fight once.
    _result_counted: bool = False
    _finished: bool = False

    def __post_init__(self) -> None:
        acfg = self.config.daily.arena
        if acfg.enable_yimo:
            self._jobs.append(_ArenaModeJob("yimo", "失控炼成阵", "失控炼成阵"))
        if acfg.enable_pvp:
            self._jobs.append(_ArenaModeJob("pvp", "竞技场", "竞技场"))
        if acfg.enable_wudou:
            self._jobs.append(_ArenaModeJob("wudou", "天命对决", "天命对决"))
        if not self._jobs:
            self._finished = True
            self.report.record_task(
                "arena",
                status="skipped",
                skip_reason="未勾选任何竞技子玩法（炼成阵/竞技场/天命对决），已跳过",
            )

    @property
    def is_finished(self) -> bool:
        return self._finished

    def _next_job(self) -> None:
        self._idx += 1
        self._nav_back_ticks = 0
        if self._idx >= len(self._jobs):
            self._finished = True

    def decide(self, obs: FrameObservation) -> ActionPlan | None:
        if self._finished or self._idx >= len(self._jobs):
            self._finished = True
            return None

        job = self._jobs[self._idx]
        state_enum = ScreenState.ARENA_YIMO if job.mode_key == "yimo" else ScreenState.ARENA_PVP
        joined = screen_joined_norm(obs)

        # 1. Handle WuDou post-victory 3-card flip (`wudoupvp_card_anima`)
        if job.mode_key == "wudou" and any(k in joined for k in ("翻牌", "请选择", "抽取奖励")):
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason="【天命对决】胜利三选一翻牌动画，点击中间奖励卡牌领取",
                target_px=obs.viewport.to_px(0.50, 0.50),
                target_label="天命对决翻牌",
                wait_sec=1.3,
            )

        # 2. Clear generic reward / rank-up popups
        pop = try_dismiss_reward_or_popup(obs, self.guard, state=state_enum)
        if pop is not None:
            return pop

        # 3. Handle active PvP/Yimo battle & settlement screens
        combat_plan = self._handle_active_or_settled_battle(job, obs, joined, state_enum)
        if combat_plan is not None:
            return combat_plan

        # 4. Detect level-lock / rest-time truce messages
        if any(k in joined for k in ("休战中", "休战结算中", "尚未开放", "不在开放时间")):
            self.report.record_task(
                "arena",
                status="partial" if job.fights_done > 0 else "skipped",
                skip_reason=f"「{job.title}」当前处于系统结算/休战时段（如 23:00 结算期），已自动跳过",
            )
            self._next_job()
            return self.decide(obs)

        if any(k in joined for k in ("等级不足", "尚未开启", "需冒险团")):
            self.report.record_task(
                "arena",
                status="partial",
                skip_reason=f"「{job.title}」当前冒险团等级尚未解锁，已跳过",
            )
            self._next_job()
            return self.decide(obs)

        # 5. Watchdog per arena sub-mode
        job.ticks_idle += 1
        if job.ticks_idle > 22:
            self.report.record_task(
                "arena",
                status="partial" if job.fights_done > 0 else "skipped",
                skip_reason=f"「{job.title}」页面长时间无可用挑战目标，已安全跳过",
            )
            self._next_job()
            return self.decide(obs)

        if job.mode_key == "yimo":
            return self._decide_yimo(job, obs, joined, state_enum)
        return self._decide_pvp_or_wudou(job, obs, joined, state_enum)

    def _handle_active_or_settled_battle(
        self, job: _ArenaModeJob, obs: FrameObservation, joined: str, state_enum: ScreenState
    ) -> ActionPlan | None:
        # Battle victory / defeat settlement
        is_win = any(k in joined for k in ("胜利", "战斗胜利", "挑战成功", "排名提升", "获得积分"))
        is_loss = any(k in joined for k in ("失败", "战斗失败", "挑战失败"))
        if not (is_win or is_loss):
            self._result_counted = False
        if is_win or is_loss:
            if not self._result_counted:
                self._result_counted = True
                job.fights_done += 1
                job.refreshes_done = 0
                job.one_touch_clicked = False
                job.ticks_idle = 0
                if is_win and not is_loss:
                    job.wins += 1
                    self.report.record_task(
                        "arena",
                        status="completed",
                        action=f"「{job.title}」完成第 {job.fights_done} 场挑战：胜利（累计 {job.wins}胜 {job.losses}负）",
                        reward=f"「{job.title}」挑战积分与代币奖励",
                    )
                else:
                    job.losses += 1
                    self.report.record_task(
                        "arena",
                        status="completed",
                        action=f"「{job.title}」完成第 {job.fights_done} 场挑战：结束（累计 {job.wins}胜 {job.losses}负，已计入日常次数）",
                    )
            btn = find_box(obs, ("确定", "确认", "离开", "返回", "继续"))
            t_px = btn.bbox.center if btn is not None else obs.viewport.to_px(0.50, 0.86)
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason=f"【{job.title}】本场对决结算完毕，点击返回列表",
                target_px=t_px,
                target_label=btn.text if btn else "返回竞技列表",
                wait_sec=1.4,
            )

        # Team Prep screen (`role0_team_yimo` / `arena_edit_force`)
        if any(k in joined for k in ("队伍总战斗力", "一键组队", "战斗开始", "开始战斗")):
            job.ticks_idle = 0
            acfg = self.config.daily.arena
            if (
                job.mode_key == "yimo"
                and acfg.yimo_team_mode == "auto_power"
                and not job.one_touch_clicked
            ):
                ot = find_box(obs, ("一键组队",))
                if ot is not None:
                    job.one_touch_clicked = True
                    return ActionPlan(
                        kind=ActionKind.CLICK,
                        state=state_enum,
                        reason="【失控炼成阵】按设定点击「一键组队（最高战力优先）」",
                        target_px=ot.bbox.center,
                        target_label=ot.text,
                        matched_box=ot,
                        wait_sec=1.0,
                    )
            start_btn = find_box(obs, ("战斗开始", "开始战斗", "出战"))
            if start_btn is not None:
                job.last_fight_start_ts = obs.timestamp
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=state_enum,
                    reason=f"【{job.title}】阵容就绪，点击「{start_btn.text}」发起对决",
                    target_px=start_btn.bbox.center,
                    target_label=start_btn.text,
                    matched_box=start_btn,
                    wait_sec=2.0,
                )

        # In-battle skip / wait
        if any(k in joined for k in ("自动战斗中", "跳过战斗演出", "跳过该场次战斗", "致命技能吟唱")):
            job.ticks_idle = 0
            skip_btn = find_box(obs, ("跳过该场次战斗", "跳过战斗演出", "跳过"))
            if skip_btn is not None:
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=state_enum,
                    reason=f"【{job.title}】点击「{skip_btn.text}」快速结算战斗",
                    target_px=skip_btn.bbox.center,
                    target_label=skip_btn.text,
                    matched_box=skip_btn,
                    wait_sec=1.2,
                )
            return ActionPlan(
                kind=ActionKind.WAIT,
                state=state_enum,
                reason=f"【{job.title}】自动对决进行中，等待结算...",
                wait_sec=2.0,
            )
        return None

    def _navigate_to_coliseum_mode(
        self, job: _ArenaModeJob, obs: FrameObservation, joined: str, state_enum: ScreenState
    ) -> ActionPlan | None:
        # Check if mode card (`失控炼成阵` / `竞技场` / `天命对决`) is already visible inside `竞技` (`Coliseum_UIView`)
        mode_card = find_box(obs, (job.entry_label,))
        if mode_card is not None and not is_on_main_lobby(obs):
            job.route_idx = 2
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason=f"【竞技日常】点击进入「{mode_card.text}」",
                target_px=mode_card.bbox.center,
                target_label=mode_card.text,
                matched_box=mode_card,
                wait_sec=1.4,
            )

        if not is_on_main_lobby(obs):
            self._nav_back_ticks += 1
            return navigate_back_to_lobby(
                obs, self.guard, purpose_zh=f"前往{job.title}", step_count=self._nav_back_ticks
            )

        col_btn = find_box(obs, ("竞技",))
        if col_btn is not None:
            job.route_idx = 1
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason=f"【竞技日常】从主页点击「{col_btn.text}」准备进入{job.title}",
                target_px=col_btn.bbox.center,
                target_label=col_btn.text,
                matched_box=col_btn,
                wait_sec=1.3,
            )
        return None

    def _decide_yimo(
        self, job: _ArenaModeJob, obs: FrameObservation, joined: str, state_enum: ScreenState
    ) -> ActionPlan | None:
        in_yimo = any(k in joined for k in ("暴走锡樵夫", "失控炼成阵", "部位", "跳过战斗")) and not is_on_main_lobby(obs)
        if not in_yimo or ("竞技场" in joined and "天命对决" in joined):
            return self._navigate_to_coliseum_mode(job, obs, joined, state_enum)

        # Claim server-wide Yimo kill chests if present
        if self.config.daily.arena.yimo_claim_boxes and not job.claimed_boxes:
            claim_box = find_box(obs, ("一键领取", "领取奖励", "领取"))
            if claim_box is not None:
                job.claimed_boxes = True
                self.report.record_task(
                    "arena",
                    status="completed",
                    action="已领取失控炼成阵全服讨伐进度宝箱",
                    reward="失控炼成阵全服讨伐宝箱",
                )
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=state_enum,
                    reason="【失控炼成阵】点击领取全服讨伐宝箱奖励",
                    target_px=claim_box.bbox.center,
                    target_label=claim_box.text,
                    matched_box=claim_box,
                    wait_sec=1.1,
                )
            job.claimed_boxes = True

        # Check remaining free attempts (`0/5` -> never buy attempts, finish cleanly!)
        rem = extract_remaining_attempts(obs)
        if (rem is not None and rem[0] == 0) or "次数已达上限" in joined or "次数不足" in joined:
            if job.fights_done == 0:
                self.report.record_task(
                    "arena",
                    status="completed",
                    action="失控炼成阵今日免费次数已全部打完（0/5）",
                )
            self._next_job()
            return self.decide(obs)

        atk_btn = find_box(obs, ("战斗准备", "开始挑战", "挑战", "讨伐"))
        if atk_btn is not None:
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason=f"【失控炼成阵】点击「{atk_btn.text}」挑战暴走锡樵夫",
                target_px=atk_btn.bbox.center,
                target_label=atk_btn.text,
                matched_box=atk_btn,
                wait_sec=1.3,
            )
        return None

    def _decide_pvp_or_wudou(
        self, job: _ArenaModeJob, obs: FrameObservation, joined: str, state_enum: ScreenState
    ) -> ActionPlan | None:
        other_header = "天命对决" if job.mode_key == "pvp" else "竞技场"
        in_hub = "失控炼成阵" in joined and other_header in joined
        in_target = (job.entry_label in joined or "刷新" in joined or "攻队战力" in joined) and not in_hub and not is_on_main_lobby(obs)
        if not in_target:
            return self._navigate_to_coliseum_mode(job, obs, joined, state_enum)

        # Check remaining free attempts (`0/5` or `"本日竞技次数已达上限"`) -> NEVER buy tickets!
        rem = extract_remaining_attempts(obs)
        if (
            (rem is not None and rem[0] == 0)
            or "次数已达上限" in joined
            or "挑战次数不足" in joined
            or "次数已用尽" in joined
        ):
            if job.fights_done == 0:
                self.report.record_task(
                    "arena",
                    status="completed",
                    action=f"「{job.title}」今日免费挑战次数已打完（0次），绝不花钻买票",
                )
            self._next_job()
            return self.decide(obs)

        # Respect WuDou 10-second challenge cooldown starting from previous match start!
        if job.mode_key == "wudou":
            if "冷却中" in joined and "刷新冷却中" not in joined:
                return ActionPlan(
                    kind=ActionKind.WAIT,
                    state=state_enum,
                    reason="【天命对决】内置 10 秒挑战冷却倒计时中，稍候片刻...",
                    wait_sec=2.5,
                )
            if job.last_fight_start_ts > 0 and (obs.timestamp - job.last_fight_start_ts) < 10.5:
                rem_cd = max(10.5 - (obs.timestamp - job.last_fight_start_ts), 1.0)
                return ActionPlan(
                    kind=ActionKind.WAIT,
                    state=state_enum,
                    reason=f"【天命对决】等待 10 秒挑战冷却结束（剩余约 {rem_cd:.1f} 秒）",
                    wait_sec=min(rem_cd, 3.0),
                )

        # BAAS-style Opponent Power Weak-Picking!
        self_power, opponents = parse_player_and_opponent_powers(obs)
        if self_power is not None:
            self._cached_self_power = self_power
        eff_self_power = self_power or self._cached_self_power

        acfg = self.config.daily.arena
        if eff_self_power is not None and opponents:
            limit_power = int(eff_self_power * acfg.power_ratio_limit)
            weaker = [(p, b) for p, b in opponents if p < limit_power]
            if weaker:
                chosen_p, chosen_box = min(weaker, key=lambda x: x[0])
                click_px, click_lbl = self._resolve_challenge_button_for_row(obs, chosen_box)
                job.ticks_idle = 0
                job.last_fight_start_ts = obs.timestamp
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=state_enum,
                    reason=(
                        f"【{job.title}】我方战力 {eff_self_power:,} → "
                        f"挑中战力更低的最弱对手（战力 {chosen_p:,}），发起挑战"
                    ),
                    target_px=click_px,
                    target_label=click_lbl,
                    wait_sec=1.6,
                )

            # All visible opponents have power >= player_power!
            if job.refreshes_done < acfg.max_refresh_times:
                if "刷新冷却中" in joined:
                    return ActionPlan(
                        kind=ActionKind.WAIT,
                        state=state_enum,
                        reason=f"【{job.title}】当前对手战力均高于我方（{eff_self_power:,}），等待刷新冷却结束...",
                        wait_sec=2.2,
                    )
                ref_btn = find_box(obs, ("手动刷新", "刷新"))
                if ref_btn is not None:
                    job.refreshes_done += 1
                    job.ticks_idle = 0
                    return ActionPlan(
                        kind=ActionKind.CLICK,
                        state=state_enum,
                        reason=(
                            f"【{job.title}】当前列表对手战力均高于我方（{eff_self_power:,}），"
                            f"点击刷新寻找低战力对手（第 {job.refreshes_done}/{acfg.max_refresh_times} 次）"
                        ),
                        target_px=ref_btn.bbox.center,
                        target_label=ref_btn.text,
                        matched_box=ref_btn,
                        wait_sec=1.4,
                    )

            # Reached max_refresh_times (or no refresh button) and ALL opponents are stronger!
            if acfg.on_all_opponents_stronger == "skip_keep_streak":
                self.report.record_task(
                    "arena",
                    status="partial" if job.fights_done > 0 else "skipped",
                    skip_reason=(
                        f"「{job.title}」连续刷新 {job.refreshes_done} 次后对手战力仍全部高于我方"
                        f"（我方 {eff_self_power:,}），按「保连胜跳过」设置安全跳过剩余场次"
                    ),
                )
                self._next_job()
                return self.decide(obs)

            # Default optimal conclusion ("fight_lowest"): challenge lowest-power opponent on board!
            lowest_p, lowest_box = min(opponents, key=lambda x: x[0])
            click_px, click_lbl = self._resolve_challenge_button_for_row(obs, lowest_box)
            job.refreshes_done = 0
            job.ticks_idle = 0
            job.last_fight_start_ts = obs.timestamp
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason=(
                    f"【{job.title}】已刷新 {acfg.max_refresh_times} 次仍无低于 {eff_self_power:,} 的对手 → "
                    f"按最优收益策略挑全场最低战力（{lowest_p:,}）对决（混满日常任务次数并搏克制取胜）"
                ),
                target_px=click_px,
                target_label=click_lbl,
                wait_sec=1.6,
            )

        # If on overview screen before entering opponent list (e.g. WuDou home has a "挑战" button to open list)
        enter_list = find_box(obs, ("进行竞技场挑战", "挑战对手", "挑战"))
        if enter_list is not None and not opponents:
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason=f"【{job.title}】点击「{enter_list.text}」打开候选对手列表",
                target_px=enter_list.bbox.center,
                target_label=enter_list.text,
                matched_box=enter_list,
                wait_sec=1.3,
            )
        return None

    def _resolve_challenge_button_for_row(
        self, obs: FrameObservation, power_box: OcrBox
    ) -> tuple[tuple[int, int], str]:
        """Find the '挑战' button aligned horizontally with `power_box`'s opponent card row."""
        chal_btns = find_all_boxes(obs, ("挑战",), roi=(0.55, 0.14, 0.98, 0.94))
        aligned = [b for b in chal_btns if abs(b.norm_y - power_box.norm_y) <= 0.11]
        if aligned:
            best = min(aligned, key=lambda b: abs(b.norm_y - power_box.norm_y))
            return best.bbox.center, best.text
        return power_box.bbox.center, "挑战对手"
