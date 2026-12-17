from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from .battle_auto import BattleAutoKeeper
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

_WIN_TITLE_RE = re.compile(r"ba[a-z]{0,4}win")
_LOADING_RE = re.compile(r"^\d{1,3}%$")
_MODE_TITLES = ("竞技场", "天命对决", "失控炼成阵", "竞技", "荣耀之巅")
# 荣耀之巅 pages, measured on the 1136x640 canvas (live 2026-12-15).
_GLORY_ATTEMPTS_ROI = (0.15, 0.60, 0.35, 0.70)  # 「今日可挑战次数」 「4/ 5」; its 「+」 buys more: never
_GLORY_CHALLENGE_ROI = (0.08, 0.66, 0.32, 0.80)
_GLORY_SWITCH = (0.083, 0.817)  # 「跳过战斗演出」 radio; a click on its label started 挑战 instead
_GLORY_TEAM_POWER_ROI = (0.40, 0.85, 0.62, 0.92)  # 「⚔217799」 under the 组队 field (0 is not read)
_GLORY_RESULT_EXIT = (0.4595, 0.809)  # 积分结算: 统计 | 离开 (door) | 重新配对
_GLORY_MAX_WAITS = 240  # 3 rounds of up to 180 s at X1 when the battles are played out


def _page_title(obs: FrameObservation) -> str | None:
    """Top-left page title (`竞技场`, `天命对决`, `组队` ...); battles and loading screens have none."""
    for b in obs.ocr_boxes:
        if b.norm_x < 0.16 and b.norm_y < 0.07:
            t = normalize_text(b.text)
            if t:
                return t
    return None
_LOSS_TITLE_RE = re.compile(r"ba[a-z]{0,4}fail")


def _in_roi(b: OcrBox, roi: tuple[float, float, float, float]) -> bool:
    return roi[0] <= b.norm_x <= roi[2] and roi[1] <= b.norm_y <= roi[3]


@dataclass
class _ArenaModeJob:
    mode_key: Literal["yimo", "pvp", "wudou", "glory"]
    title: str
    entry_label: str
    route_idx: int = 0
    fights_done: int = 0
    wins: int = 0
    losses: int = 0
    refreshes_done: int = 0
    claimed_boxes: bool = False
    box_pending: bool = False
    # Frames in a row where the mode handler found nothing to do (page still loading).
    idle_frames: int = 0
    one_touch_clicked: bool = False
    exit_clicks: int = 0
    skip_clicks: int = 0
    last_fight_start_ts: float = 0.0
    ticks_idle: int = 0
    entry_wait: int = 0
    lobby_misses: int = 0
    reported: bool = False
    # Set when this sub-mode starts a fight; only then does a settlement screen count for it.
    battle_pending: bool = False
    battle_waits: int = 0
    # 每日奖励 (wins-based) panel of 竞技场 / 天命对决: opened once, rows claimed, then closed.
    daily_opened: bool = False
    daily_closed: bool = False
    daily_clicks: int = 0
    daily_claimed: int = 0
    daily_pending: tuple[float, float] | None = None
    daily_dead: list[tuple[float, float]] = field(default_factory=list)
    daily_tabs_seen: list[str] = field(default_factory=list)
    # 荣耀之巅: 组队 page clicks for the match being prepared, frames the 组队 page stayed up after
    # 开始配对, 开始配对 clicks in all, switch clicks.
    team_fills: int = 0
    next_team_clicks: int = 0
    prep_frames: int = 0
    starts: int = 0
    switch_clicks: int = 0


@dataclass
class ArenaStateMachine:
    """Visual state machine for the 竞技 daily modes (`失控炼成阵` / `竞技场` / `天命对决` / `荣耀之巅`)."""

    config: RunConfig
    guard: DiamondSafetyGuard
    report: ExecutionReport
    _jobs: list[_ArenaModeJob] = field(default_factory=list)
    _idx: int = 0
    _nav_back_ticks: int = 0
    _cached_self_power: int | None = None
    # The settlement screen stays visible for several ticks; count each fight once.
    _result_counted: bool = False
    _auto: BattleAutoKeeper = field(default_factory=BattleAutoKeeper)
    _finished: bool = False

    def __post_init__(self) -> None:
        acfg = self.config.daily.arena
        if acfg.enable_yimo:
            self._jobs.append(_ArenaModeJob("yimo", "失控炼成阵", "失控炼成阵"))
        if acfg.enable_pvp:
            self._jobs.append(_ArenaModeJob("pvp", "竞技场", "竞技场"))
        if acfg.enable_wudou:
            self._jobs.append(_ArenaModeJob("wudou", "天命对决", "天命对决"))
        if acfg.enable_glory:
            self._jobs.append(_ArenaModeJob("glory", "荣耀之巅", "荣耀之巅"))
        if not self._jobs:
            self._finished = True
            self.report.record_task(
                "arena",
                status="skipped",
                skip_reason="未勾选任何竞技子玩法（炼成阵/竞技场/天命对决/荣耀之巅），已跳过",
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

        # 失控炼成阵 kill chest clicked last tick: the game either pays out (reward popup) or says
        # "此宝箱已领" with a 确认 (its badges stay lit after the claim, live 2026-12-12).
        if job.box_pending:
            if "此宝箱已领" in joined:
                job.box_pending = False
                self._rec(job, status="completed", action="失控炼成阵全服击杀宝箱：今天已经领过")
                ok = find_box(obs, ("确认", "确定"), exact=True)
                if ok is not None:
                    return ActionPlan(
                        kind=ActionKind.CLICK,
                        state=state_enum,
                        reason="【失控炼成阵】击杀宝箱已领过，点「确认」关闭",
                        target_px=ok.bbox.center,
                        target_label=ok.text,
                        matched_box=ok,
                        wait_sec=1.0,
                    )
            elif "请点击任一处" in joined or "congratulations" in joined:
                job.box_pending = False
                self._rec(
                    job,
                    status="completed",
                    action="已领取失控炼成阵全服击杀宝箱",
                    reward="失控炼成阵全服击杀宝箱",
                )

        # 2. Clear generic reward / rank-up popups
        pop = try_dismiss_reward_or_popup(obs, self.guard, state=state_enum)
        if pop is not None:
            return pop

        # 荣耀之巅 has its own pages; the generic battle code below would take its mode page's
        # 「跳过战斗演出」 label for a skip button (and that label click starts a match).
        if job.mode_key == "glory":
            return self._decide_glory(job, obs, joined, state_enum)

        # 失控炼成阵 battles have a top-left "Skip" (跳过该场次战斗, added with the 炼成阵 update):
        # a fight run out at X1 took ~4 minutes (live 2026-12-12), so skip it right away.
        if job.mode_key == "yimo" and job.battle_pending and job.skip_clicks < 3:
            skip = next(
                (
                    b for b in obs.ocr_boxes
                    if normalize_text(b.text) == "skip" and b.norm_x <= 0.08 and 0.08 <= b.norm_y <= 0.20
                ),
                None,
            )
            if skip is not None:
                job.skip_clicks += 1
                job.ticks_idle = 0
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=state_enum,
                    reason="【失控炼成阵】战斗已开始，点左上角「Skip」跳过战斗演出直接结算",
                    target_px=skip.bbox.center,
                    target_label="Skip",
                    matched_box=skip,
                    wait_sec=2.0,
                )

        # 3. Handle active PvP/Yimo battle & settlement screens
        combat_plan = self._handle_active_or_settled_battle(job, obs, joined, state_enum)
        if combat_plan is not None:
            job.entry_wait = 0  # a recognised arena screen: the mode page is not "still loading"
            job.battle_waits = 0
            return combat_plan

        # The part picked was destroyed by other players before the fight began: the game says
        # "部位已被破坏" with one 确认 (live 2026-12-12: the run waited 45 frames on it).
        if job.mode_key == "yimo" and "部位已被破坏" in joined:
            ok = find_box(obs, ("确认", "确定"), exact=True)
            if ok is not None:
                job.battle_pending = False
                job.battle_waits = 0
                job.one_touch_clicked = False
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=state_enum,
                    reason="【失控炼成阵】选的部位刚被别人打掉了，点「确认」回去重选部位",
                    target_px=ok.bbox.center,
                    target_label=ok.text,
                    matched_box=ok,
                    wait_sec=1.2,
                )

        # A fight this sub-mode started is still loading / running on an unreadable frame:
        # wait here instead of navigating away (a back click mid-battle opens the pause menu).
        if job.battle_pending and _page_title(obs) is None:
            job.battle_waits += 1
            if job.battle_waits <= 45:
                job.ticks_idle = 0
                return ActionPlan(
                    kind=ActionKind.WAIT,
                    state=state_enum,
                    reason=f"【{job.title}】对决载入或进行中，等待结算...",
                    wait_sec=2.0,
                )
            job.battle_pending = False

        # 4. Detect level-lock / rest-time truce messages
        if any(k in joined for k in ("休战中", "休战结算中", "尚未开放", "不在开放时间")):
            self._rec(
                job,
                status="partial" if job.fights_done > 0 else "skipped",
                skip_reason=f"「{job.title}」当前处于系统结算/休战时段（如 23:00 结算期），已自动跳过",
            )
            self._next_job()
            return self.decide(obs)

        if any(k in joined for k in ("等级不足", "尚未开启", "需冒险团")):
            self._rec(
                job,
                status="partial",
                skip_reason=f"「{job.title}」当前冒险团等级尚未解锁，已跳过",
            )
            self._next_job()
            return self.decide(obs)

        # 5. Watchdog per arena sub-mode
        job.ticks_idle += 1
        if job.ticks_idle > 22:
            self._rec(
                job,
                status="partial" if job.fights_done > 0 else "skipped",
                skip_reason=f"「{job.title}」页面长时间无可用挑战目标，已安全跳过",
            )
            self._next_job()
            return self.decide(obs)

        if job.mode_key == "yimo":
            plan = self._decide_yimo(job, obs, joined, state_enum)
        else:
            plan = self._decide_pvp_or_wudou(job, obs, joined, state_enum)
        if plan is not None or self._finished or self._jobs[self._idx] is not job:
            job.idle_frames = 0
            return plan
        # A page that names itself before its content loads (live 天命对决 2026-12-12: title and
        # currencies only) gets a few more looks before the sub-mode is given up. Also after a
        # fight (live 竞技场 2026-12-15: the list loading after the result ended the sub-mode, and
        # the 每日奖励 chest of that win was left for the player).
        job.idle_frames += 1
        if job.idle_frames <= 3 and (not job.reported or job.fights_done > 0):
            return ActionPlan(
                kind=ActionKind.WAIT,
                state=state_enum,
                reason=f"【{job.title}】页面内容还没加载完，再看一次",
                wait_sec=1.0,
            )
        # The handler found nothing to do: never end a sub-mode without a report line,
        # and move on to the next sub-mode instead of ending the whole arena task.
        if not job.reported:
            self._rec(
                job,
                status="partial" if job.fights_done > 0 else "skipped",
                skip_reason=f"「{job.title}」没有找到可执行的操作，已停止该项（已打 {job.fights_done} 场）",
            )
        self._next_job()
        return self.decide(obs)

    def _kill_chest_plan(
        self, job: _ArenaModeJob, obs: FrameObservation, joined: str, state_enum: ScreenState
    ) -> ActionPlan | None:
        """Click the first 本日全服击杀 chest once per run, when leaving 失控炼成阵.

        The bar holds three icon chests without text (live 2026-12-12: the old search for a 领取
        label never matched; 60000 gold + 36000 EXP potion were waiting). One click opens every
        ready chest. Their badges stay lit after the claim and the badge detector does not see
        them reliably there, so the answer (payout / "此宝箱已领") is read on the next frame.
        Done last because more chests open as the server's kills grow during our own fights.
        """
        if not self.config.daily.arena.yimo_claim_boxes or job.claimed_boxes or "本日全服击杀" not in joined:
            return None
        job.claimed_boxes = True
        job.box_pending = True
        return ActionPlan(
            kind=ActionKind.CLICK,
            state=state_enum,
            reason="【失控炼成阵】点「本日全服击杀」第一个宝箱领取（已领过会提示，点确认关掉）",
            target_px=obs.viewport.to_px(0.468, 0.945),
            target_label="全服击杀宝箱",
            wait_sec=1.5,
        )

    @staticmethod
    def _daily_reward_entry(obs: FrameObservation) -> tuple[int, int] | None:
        """Click point of the bottom-left 每日奖励 chest when it carries the orange badge.

        Measured on 竞技场: label (0.311, 0.969), badge (0.329, 0.860), chest icon ~(0.311, 0.910).
        """
        label = find_box(obs, ("每日奖励",), roi=(0.0, 0.85, 0.6, 1.0), exact=True)
        if label is None:
            return None
        badges = obs.badges_in(label.norm_x - 0.01, label.norm_y - 0.14, label.norm_x + 0.06, label.norm_y - 0.06)
        if not badges:
            return None
        return obs.viewport.to_px(label.norm_x, label.norm_y - 0.06)

    def _claim_daily_panel(self, job: _ArenaModeJob, obs: FrameObservation, state_enum: ScreenState) -> ActionPlan:
        if job.daily_pending is not None:
            px, py = job.daily_pending
            job.daily_pending = None
            still = any(
                normalize_text(b.text) == "领取"
                and abs(b.norm_x - px) < 0.02
                and abs(b.norm_y - py) < 0.02
                and obs.button_lit(b)
                for b in obs.ocr_boxes
            )
            if still:
                job.daily_dead.append((px, py))
            else:
                job.daily_claimed += 1
        lit = [
            b
            for b in obs.ocr_boxes
            if normalize_text(b.text) == "领取"
            and b.norm_x >= 0.60
            and 0.15 <= b.norm_y <= 0.95
            and obs.button_lit(b)
            and not any(abs(b.norm_x - x) < 0.02 and abs(b.norm_y - y) < 0.02 for x, y in job.daily_dead)
        ]
        if lit and job.daily_clicks < 12:
            btn = min(lit, key=lambda b: b.norm_y)
            job.daily_clicks += 1
            job.daily_pending = (btn.norm_x, btn.norm_y)
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason=f"【{job.title}】每日奖励：领取亮着的一档",
                target_px=btn.bbox.center,
                target_label="领取",
                matched_box=btn,
                wait_sec=1.3,
            )
        # The panel's second tab (今日连胜) can hold rewards too: open it once when badged.
        for name in ("今日胜场", "今日连胜"):
            tab = find_box(obs, (name,), roi=(0.10, 0.08, 0.60, 0.20))
            if tab is None or name in job.daily_tabs_seen:
                continue
            job.daily_tabs_seen.append(name)
            near = obs.badges_in(tab.norm_x - 0.02, tab.norm_y - 0.06, tab.norm_x + 0.16, tab.norm_y)
            if near and name != "今日胜场":
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=state_enum,
                    reason=f"【{job.title}】每日奖励：「{name}」页有可领角标",
                    target_px=tab.bbox.center,
                    target_label=name,
                    matched_box=tab,
                    wait_sec=1.2,
                )
        if not job.daily_closed:
            job.daily_closed = True
            done_rows = sum(1 for b in obs.ocr_boxes if normalize_text(b.text) == "已领取" and b.norm_x >= 0.60)
            if job.daily_claimed:
                # One 领取 claims every ready tier at once (live: 1 click -> tiers 1 and 2).
                self._rec(
                    job,
                    status="completed",
                    action=f"「{job.title}」已领取每日胜场奖励（面板上 {max(done_rows, job.daily_claimed)} 档显示已领取）",
                    reward=f"{job.title}每日胜场奖励",
                )
            else:
                self._rec(job, status="partial", skip_reason=f"「{job.title}」每日奖励：点了领取但没确认领到")
        return ActionPlan(
            kind=ActionKind.CLICK,
            state=state_enum,
            reason=f"【{job.title}】每日奖励已领完，关闭面板",
            target_px=obs.viewport.to_px(0.045, 0.056),
            target_label="返回",
            wait_sec=1.2,
        )

    def _rec(self, job: _ArenaModeJob, **kwargs: str) -> None:
        job.reported = True
        self.report.record_task("arena", **kwargs)  # type: ignore[arg-type]

    def _handle_active_or_settled_battle(
        self, job: _ArenaModeJob, obs: FrameObservation, joined: str, state_enum: ScreenState
    ) -> ActionPlan | None:
        # Pause menu (opened by a stray back click mid-battle): always resume, never `离开` (= forfeit).
        if "游戏暂停" in joined:
            cont = find_box(obs, ("继续",), exact=True)
            if cont is not None:
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=state_enum,
                    reason=f"【{job.title}】战斗被暂停，点击「继续」（不点离开，离开等于认输）",
                    target_px=cont.bbox.center,
                    target_label=cont.text,
                    matched_box=cont,
                    wait_sec=1.0,
                )
        # Settlement (live 竞技场 2026-12-11: `Battle Failed` + `获得积分 +7` + 召唤/英雄 shortcuts;
        # the hint `这场战斗你没有获得胜利` contains 胜利, and 获得积分 shows on wins and losses alike).
        # OCR garbles the English title (`BattueWin`, `BatteWin`), so match it loosely.
        # The two 「召唤」「英雄」 shortcut buttons are only on the loss page, and they show before the
        # `Battle Failed` title has faded in (live 2026-12-14: 「召唤」「获得积分」「英雄」 alone was
        # reported as "胜负没认出来"). The lobby has the same icons, hence 获得积分.
        words = {normalize_text(b.text) for b in obs.ocr_boxes}
        is_loss = bool(_LOSS_TITLE_RE.search(joined)) or any(
            k in joined for k in ("战斗失败", "挑战失败", "没有获得胜利")
        ) or ("获得积分" in joined and ({"召唤", "英雄"} <= words or "召唤更多英雄" in joined))
        is_win = not is_loss and (
            bool(_WIN_TITLE_RE.search(joined))
            or any(k in joined for k in ("victory", "战斗胜利", "挑战成功", "排名提升"))
        )
        # `获得积分` is on every 竞技场 result screen: count the fight even if the title is unreadable.
        # The battle HUD (Skip / Auto bar) is never a result screen: 失控炼成阵 shows a live
        # "获得积分" counter there (live 2026-12-12: taken for the result, the exit corner was
        # clicked every 3 s through a 3-minute fight and the fight counted before it ended).
        in_battle_hud = "skip" in joined or any(
            normalize_text(b.text).startswith("auto") and b.norm_x < 0.15 and b.norm_y > 0.80 for b in obs.ocr_boxes
        )
        unknown_result = (
            not (is_win or is_loss)
            and job.mode_key != "yimo"
            and not in_battle_hud
            and "获得积分" in joined
            and "攻队战力" not in joined
        )
        # 失控炼成阵 has no win/loss: "Challenge Completed" + 本次积分 (live 2026-12-12).
        yimo_done = job.mode_key == "yimo" and ("challengecompleted" in joined or "本次积分" in joined)
        if not (is_win or is_loss or unknown_result or yimo_done):
            self._result_counted = False
            job.exit_clicks = 0
        if is_win or is_loss or unknown_result or yimo_done:
            if not self._result_counted and not job.battle_pending:
                # Left over from an earlier run or another sub-mode: just leave it, count nothing.
                self._result_counted = True
            if not self._result_counted:
                self._result_counted = True
                job.battle_pending = False
                job.battle_waits = 0
                job.fights_done += 1
                job.refreshes_done = 0
                job.one_touch_clicked = False
                job.ticks_idle = 0
                if yimo_done:
                    pts_label = find_box(obs, ("本次积分",), exact=True)
                    pts = next(
                        (
                            b.text for b in obs.ocr_boxes
                            if pts_label is not None and b.text.strip().isdigit()
                            and abs(b.norm_y - pts_label.norm_y) < 0.03 and b.norm_x > pts_label.norm_x
                        ),
                        None,
                    )
                    self._rec(
                        job,
                        status="completed",
                        action=f"「{job.title}」完成第 {job.fights_done} 次攻击" + (f"（本次积分 {pts}）" if pts else ""),
                        reward=f"「{job.title}」攻击积分与道具",
                    )
                elif unknown_result:
                    self._rec(
                        job,
                        status="completed",
                        action=f"「{job.title}」完成第 {job.fights_done} 场挑战（胜负没认出来）",
                    )
                elif is_win and not is_loss:
                    job.wins += 1
                    self._rec(
                        job,
                        status="completed",
                        action=f"「{job.title}」完成第 {job.fights_done} 场挑战：胜利（累计 {job.wins}胜 {job.losses}负）",
                        reward=f"「{job.title}」挑战积分与代币奖励",
                    )
                else:
                    job.losses += 1
                    self._rec(
                        job,
                        status="completed",
                        action=f"「{job.title}」完成第 {job.fights_done} 场挑战：结束（累计 {job.wins}胜 {job.losses}负，已计入日常次数）",
                    )
            btn = find_box(obs, ("确定", "确认", "返回"), exact=True)
            # Otherwise the exit-door icon at the bottom-right (measured per mode: the 炼成阵 door
            # sits further left, live 2026-12-12 20 clicks at the 竞技场 spot did nothing); never
            # the 召唤/英雄 shortcuts. Still there after a few clicks: try the next measured spot.
            spots = [(0.957, 0.941), (0.968, 0.947)] if job.mode_key == "yimo" else [(0.968, 0.947), (0.957, 0.941)]
            spot = spots[(job.exit_clicks // 3) % len(spots)]
            job.exit_clicks += 1
            t_px = btn.bbox.center if btn is not None else obs.viewport.to_px(*spot)
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason=f"【{job.title}】本场对决结算完毕，点击右下角离开结算",
                target_px=t_px,
                target_label=btn.text if btn else "离开结算",
                wait_sec=1.6,
            )

        # Team Prep screen (`role0_team_yimo` / `arena_edit_force`)
        if any(k in joined for k in ("队伍总战斗力", "一键组队", "战斗开始", "开始战斗")):
            job.ticks_idle = 0
            acfg = self.config.daily.arena
            team_mode = acfg.yimo_team_mode if job.mode_key == "yimo" else acfg.pvp_team_mode
            if (
                job.mode_key in ("yimo", "pvp", "wudou")
                and team_mode == "auto_power"
                and not job.one_touch_clicked
            ):
                ot = find_box(obs, ("一键组队",))
                if ot is not None:
                    job.one_touch_clicked = True
                    return ActionPlan(
                        kind=ActionKind.CLICK,
                        state=state_enum,
                        reason=f"【{job.title}】按设定点击「一键组队（最高战力优先）」",
                        target_px=ot.bbox.center,
                        target_label=ot.text,
                        matched_box=ot,
                        wait_sec=1.0,
                    )
            start_btn = find_box(obs, ("战斗开始", "开始战斗", "出战"))
            if start_btn is not None:
                job.last_fight_start_ts = obs.timestamp
                job.battle_pending = True
                job.skip_clicks = 0
                job.battle_waits = 0
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=state_enum,
                    reason=f"【{job.title}】阵容就绪，点击「{start_btn.text}」发起对决",
                    target_px=start_btn.bbox.center,
                    target_label=start_btn.text,
                    matched_box=start_btn,
                    wait_sec=2.0,
                )

        # Battle loading screen: only a percentage and a tip line.
        if any(_LOADING_RE.match(normalize_text(b.text)) and b.norm_y > 0.70 for b in obs.ocr_boxes):
            job.ticks_idle = 0
            return ActionPlan(
                kind=ActionKind.WAIT,
                state=state_enum,
                reason=f"【{job.title}】对决载入中...",
                wait_sec=1.5,
            )

        # In-battle skip / wait (live battle HUD: only HP / timer numbers and the `Auto` toggle bottom-left)
        auto_toggle = any(
            normalize_text(b.text).startswith("auto") and b.norm_x < 0.15 and b.norm_y > 0.80 for b in obs.ocr_boxes
        )
        auto_plan = self._auto.plan(obs, state_enum)
        if auto_plan is not None:
            job.ticks_idle = 0
            return auto_plan
        if auto_toggle or any(k in joined for k in ("自动战斗中", "跳过战斗演出", "跳过该场次战斗", "致命技能吟唱")):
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
        on_hub = find_box(obs, ("竞技",), roi=(0.0, 0.0, 0.15, 0.09), exact=True) is not None
        if on_hub:
            card = find_box(obs, (job.entry_label,), roi=(0.15, 0.10, 1.0, 0.95), exact=True)
            if card is None:
                self._rec(job, status="partial", skip_reason=f"「{job.title}」竞技页上没找到这个模式的入口")
                return None
            # Between seasons the card shows "开启倒数：01:50:10" instead of the attempts and does
            # not open (live 2026-12-11 23:09: clicked 20 times until the watchdog skipped it).
            closed = next(
                (b for b in obs.ocr_boxes if "开启倒数" in b.text and abs(b.norm_y - card.norm_y) < 0.04),
                None,
            )
            if closed is not None:
                left = closed.text.split("倒数", 1)[-1].lstrip(":：").replace("：", ":")
                self._rec(job, status="skipped", skip_reason=f"「{job.title}」本期未开放（距离开启还有 {left}），已跳过")
                return None
            job.route_idx = 2
            job.entry_wait = 0
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason=f"【竞技日常】点击进入「{card.text}」",
                target_px=card.bbox.center,
                target_label=card.text,
                matched_box=card,
                wait_sec=1.4,
            )

        lobby = is_on_main_lobby(obs)
        if job.route_idx == 2 and not lobby:
            # Mode card clicked: the next frames may still be loading.
            job.entry_wait += 1
            if job.entry_wait <= 5:
                return ActionPlan(
                    kind=ActionKind.WAIT,
                    state=state_enum,
                    reason=f"【竞技日常】等待「{job.title}」页面加载...",
                    wait_sec=1.0,
                )
            self._rec(job, status="partial", skip_reason=f"「{job.title}」点进去后没认出页面，已停止该项")
            return None

        if not lobby:
            job.route_idx = 0
            self._nav_back_ticks += 1
            return navigate_back_to_lobby(
                obs, self.guard, purpose_zh=f"前往{job.title}", step_count=self._nav_back_ticks
            )

        col_btn = find_box(obs, ("竞技",), roi=(0.80, 0.45, 1.0, 0.80), exact=True)
        target_px = col_btn.bbox.center if col_btn is not None else None
        if target_px is None:
            # OCR misses the label on some frames; the icon sits at a measured spot.
            job.lobby_misses += 1
            if job.lobby_misses < 2:
                return ActionPlan(kind=ActionKind.WAIT, state=state_enum, reason="【竞技日常】再看一次大厅", wait_sec=0.8)
            target_px = obs.viewport.to_px(0.950, 0.631)
        job.route_idx = 1
        return ActionPlan(
            kind=ActionKind.CLICK,
            state=state_enum,
            reason=f"【竞技日常】从主页点击「竞技」准备进入{job.title}",
            target_px=target_px,
            target_label="竞技",
            matched_box=col_btn,
            wait_sec=1.3,
        )

    @staticmethod
    def _weakest_part_attack(obs: FrameObservation):
        """The `攻击` button of the boss part with the lowest HP left (its `NN%` sits ~0.06 up-right)."""
        pct_re = re.compile(r"^(\d{1,3})%$")
        best = None
        for b in obs.ocr_boxes:
            if normalize_text(b.text) != "攻击" or b.norm_y > 0.85:
                continue
            pct = None
            for p in obs.ocr_boxes:
                m = pct_re.match(p.text.strip())
                if m and -0.02 <= p.norm_x - b.norm_x <= 0.12 and -0.12 <= p.norm_y - b.norm_y <= 0.0:
                    pct = int(m.group(1))
                    break
            key = pct if pct is not None and pct > 0 else 101
            if best is None or key < best[0]:
                best = (key, b)
        return best[1] if best else None

    def _decide_yimo(
        self, job: _ArenaModeJob, obs: FrameObservation, joined: str, state_enum: ScreenState
    ) -> ActionPlan | None:
        in_yimo = any(k in joined for k in ("暴走锡樵夫", "失控炼成阵", "部位", "跳过战斗")) and not is_on_main_lobby(obs)
        if not in_yimo or ("竞技场" in joined and "天命对决" in joined):
            return self._navigate_to_coliseum_mode(job, obs, joined, state_enum)

        # Claim server-wide Yimo kill chests if present
        # Check remaining free attempts (`0/5` -> never buy attempts, finish cleanly!)
        rem = extract_remaining_attempts(obs)
        if (rem is not None and rem[0] == 0) or "次数已达上限" in joined or "次数不足" in joined:
            chest = self._kill_chest_plan(job, obs, joined, state_enum)
            if chest is not None:
                return chest
            if job.fights_done == 0:
                self._rec(
                    job,
                    status="completed",
                    action="失控炼成阵今日免费次数已全部打完（0/5）",
                )
            self._next_job()
            return self.decide(obs)

        atk_btn = find_box(obs, ("战斗准备", "开始挑战", "挑战", "讨伐"))
        if atk_btn is None:
            # The boss page has one `攻击` per body part, each under the part's HP percentage
            # (live 2026-12-12: none of the labels above exist there, 0 of 5 attempts were used).
            atk_btn = self._weakest_part_attack(obs)
        if atk_btn is None and "已破坏" in joined and find_box(obs, ("攻击次数",), exact=True) is not None:
            chest = self._kill_chest_plan(job, obs, joined, state_enum)
            if chest is not None:
                return chest
            self._rec(
                job,
                status="partial" if job.fights_done else "skipped",
                skip_reason=f"「{job.title}」暴走锡樵夫的部位都已被破坏，没有可攻击的部位（已打 {job.fights_done} 场）",
            )
            self._next_job()
            return self.decide(obs)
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
        title = _page_title(obs)
        if title in _MODE_TITLES:
            # The page names itself: never fight 竞技场 opponents as 天命对决 (live 2026-12-11).
            in_target = title == normalize_text(job.entry_label)
        else:
            in_target = (job.entry_label in joined or "刷新" in joined) and not in_hub and not is_on_main_lobby(obs)
        if not in_target:
            return self._navigate_to_coliseum_mode(job, obs, joined, state_enum)
        job.entry_wait = 0

        # The mode's rules panel opens on first entry (live 天命对决 2026-12-11): close it with its `×`.
        close = find_box(obs, ("×", "x", "X"), exact=True, roi=(0.80, 0.06, 0.98, 0.26))
        if close is not None:
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason=f"【{job.title}】关闭规则说明面板",
                target_px=close.bbox.center,
                target_label="关闭",
                matched_box=close,
                wait_sec=1.0,
            )

        # The wins-based 每日奖励 panel is open: claim its lit rows, then close it.
        if "今日胜场" in joined or "今日连胜" in joined:
            return self._claim_daily_panel(job, obs, state_enum)

        # Check remaining free attempts (`0/5` or `"本日竞技次数已达上限"`) -> NEVER buy tickets!
        rem = extract_remaining_attempts(obs)
        if (
            (rem is not None and rem[0] == 0)
            or "次数已达上限" in joined
            or "挑战次数不足" in joined
            or "次数已用尽" in joined
        ):
            # Before leaving: the bottom-left 每日奖励 chest wears the orange badge when a wins
            # milestone is ready (live 2026-12-11: 1-win and 2-win rewards left unclaimed).
            entry = self._daily_reward_entry(obs)
            if entry is not None and not job.daily_opened:
                job.daily_opened = True
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=state_enum,
                    reason=f"【{job.title}】「每日奖励」有可领角标，打开领取胜场奖励",
                    target_px=entry,
                    target_label="每日奖励",
                    wait_sec=1.4,
                )
            if job.fights_done == 0:
                self._rec(
                    job,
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

        # 天命对决 home: the `出战` button opens the opponent list. Exact labels only, so the
        # `今日可挑战次数：4` caption next to it is never mistaken for a button. Checked before the
        # powers are read: the home page can list last week's ranking with a 战力 on every row
        # (live 2026-12-15), which is no opponent list (no 挑战 button per row).
        enter_list = find_box(obs, ("出战", "进行竞技场挑战"), exact=True, roi=(0.55, 0.75, 1.0, 1.0))
        if enter_list is not None and not self._row_challenge_buttons(obs):
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason=f"【{job.title}】点击「{enter_list.text}」打开候选对手列表",
                target_px=enter_list.bbox.center,
                target_label=enter_list.text,
                matched_box=enter_list,
                wait_sec=1.3,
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
                job.battle_pending = True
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
                self._rec(
                    job,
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
            refreshed = job.refreshes_done
            refresh_note = f"已刷新 {refreshed} 次" if refreshed else "列表上没有可用的刷新"
            job.refreshes_done = 0
            job.ticks_idle = 0
            job.last_fight_start_ts = obs.timestamp
            job.battle_pending = True
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason=(
                    f"【{job.title}】{refresh_note}，仍无低于 {eff_self_power:,} 的对手 → "
                    f"按最优收益策略挑全场最低战力（{lowest_p:,}）对决（混满日常任务次数并搏克制取胜）"
                ),
                target_px=click_px,
                target_label=click_lbl,
                wait_sec=1.6,
            )

        return None

    def _glory_give_up(self, job: _ArenaModeJob, obs: FrameObservation, why: str) -> ActionPlan | None:
        self._rec(job, status="partial" if job.fights_done else "skipped", skip_reason=why)
        self._next_job()
        return self.decide(obs)

    def _decide_glory(
        self, job: _ArenaModeJob, obs: FrameObservation, joined: str, state_enum: ScreenState
    ) -> ActionPlan | None:
        """荣耀之巅: mode page 「挑战」 → 组队 (three teams: 一键组队 / 下一队 / 开始配对) → matching,
        three battles (VERSUS, Round N, WIN / LOSE) → rank card 「点选任一处继续」 (the popup
        handler taps it) → 积分结算 (第1~3场 胜利/失败, total, rewards) → door back to the mode page.
        Only the free daily attempts are used; the 「+」 next to them is never touched."""
        title = _page_title(obs)

        if "游戏暂停" in joined:
            cont = find_box(obs, ("继续",), exact=True)
            if cont is not None:
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=state_enum,
                    reason="【荣耀之巅】战斗被暂停，点击「继续」（不点离开，离开等于认输）",
                    target_px=cont.bbox.center,
                    target_label=cont.text,
                    matched_box=cont,
                    wait_sec=1.0,
                )

        # Match result.
        if "积分结算" in joined and ("重新配对" in joined or "积分总和" in joined):
            job.ticks_idle = 0
            if job.battle_pending:
                job.battle_pending = False
                job.battle_waits = 0
                job.fights_done += 1
                rounds = sorted(
                    (b for b in obs.ocr_boxes if normalize_text(b.text) in ("胜利", "失败") and 0.36 <= b.norm_y <= 0.42),
                    key=lambda b: b.norm_x,
                )
                won = sum(1 for b in rounds if normalize_text(b.text) == "胜利")
                overall = next(
                    (
                        normalize_text(b.text)
                        for b in obs.ocr_boxes
                        if normalize_text(b.text) in ("胜利", "失败") and 0.43 <= b.norm_y <= 0.48 and b.norm_x < 0.45
                    ),
                    None,
                )
                if overall is None and len(rounds) == 3:
                    overall = "胜利" if won >= 2 else "失败"
                pts = next(
                    (
                        b.text.strip()
                        for b in obs.ocr_boxes
                        if re.fullmatch(r"[+-]?\d{1,4}", b.text.strip()) and 0.43 <= b.norm_y <= 0.48 and b.norm_x > 0.55
                    ),
                    None,
                )
                if overall == "胜利":
                    job.wins += 1
                elif overall == "失败":
                    job.losses += 1
                detail = f"三队 {won} 胜 {len(rounds) - won} 负" if len(rounds) == 3 else "各队胜负没读全"
                self._rec(
                    job,
                    status="completed",
                    action=(
                        f"「荣耀之巅」完成第 {job.fights_done} 场配对：{overall or '胜负没认出来'}（{detail}"
                        + (f"，积分 {pts}" if pts and pts != "0" else "")
                        + f"；累计 {job.wins}胜 {job.losses}负）"
                    ),
                    reward="荣耀之巅结算奖励（输了也发）",
                )
            # The door, not 「重新配对」: the attempts left are read again on the mode page.
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason="【荣耀之巅】积分结算看完，点「离开」回荣耀之巅首页",
                target_px=obs.viewport.to_px(*_GLORY_RESULT_EXIT),
                target_label="离开结算",
                wait_sec=1.6,
            )

        # 组队: three teams; the game keeps them between matches and opens on the last one.
        on_prep = title == "组队" and find_box(obs, ("队伍1",)) is not None and (
            "开始配对" in joined or "下一队" in joined
        )
        if on_prep:
            job.ticks_idle = 0
            if job.battle_pending:
                # Matching runs on this page, and it flashes up again between the last battle and
                # the rank card (live 2026-12-15): never start another match from it.
                job.prep_frames += 1
                if job.prep_frames <= 8:
                    return ActionPlan(
                        kind=ActionKind.WAIT, state=state_enum, reason="【荣耀之巅】配对中 / 等待对决…", wait_sec=2.0
                    )
                job.battle_pending = False  # the 开始配对 click did not take
            job.prep_frames = 0
            power = next(
                (
                    int(m.group(1))
                    for b in obs.ocr_boxes
                    if _in_roi(b, _GLORY_TEAM_POWER_ROI) and (m := re.search(r"(\d{3,})", b.text)) is not None
                ),
                None,
            )
            one_touch = find_box(obs, ("一键组队",), exact=True)
            if power is None and one_touch is not None and job.team_fills < 6:
                job.team_fills += 1
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=state_enum,
                    reason="【荣耀之巅】这一队还是空的，点「一键组队」",
                    target_px=one_touch.bbox.center,
                    target_label=one_touch.text,
                    matched_box=one_touch,
                    wait_sec=1.2,
                )
            nxt = find_box(obs, ("下一队",), exact=True)
            if nxt is not None and job.next_team_clicks < 3:
                job.next_team_clicks += 1
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=state_enum,
                    reason="【荣耀之巅】这一队已上阵，点「下一队」",
                    target_px=nxt.bbox.center,
                    target_label=nxt.text,
                    matched_box=nxt,
                    wait_sec=1.2,
                )
            start = find_box(obs, ("开始配对",), exact=True)
            if start is None or power is None:
                return self._glory_give_up(job, obs, "「荣耀之巅」组队页三队没排满（英雄不够或页面没认出），已跳过")
            if job.starts >= job.fights_done + 2:
                return self._glory_give_up(job, obs, f"「荣耀之巅」点了「开始配对」没开打，已停止（已打 {job.fights_done} 场）")
            job.starts += 1
            job.battle_pending = True
            job.battle_waits = 0
            job.team_fills = 0
            job.next_team_clicks = 0
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason=f"【荣耀之巅】三队就绪（当前队战力 {power:,}），点「开始配对」",
                target_px=start.bbox.center,
                target_label=start.text,
                matched_box=start,
                wait_sec=3.0,
            )

        # Mode page.
        if title == normalize_text("荣耀之巅"):
            job.entry_wait = 0
            rem = extract_remaining_attempts(obs, roi=_GLORY_ATTEMPTS_ROI)
            if rem is None:
                job.ticks_idle += 1
                if job.ticks_idle > 4:
                    return self._glory_give_up(job, obs, "「荣耀之巅」首页没读到今日可挑战次数，已跳过")
                return ActionPlan(kind=ActionKind.WAIT, state=state_enum, reason="【荣耀之巅】首页还没加载完，再看一次", wait_sec=1.0)
            job.ticks_idle = 0
            if job.battle_pending:
                job.battle_pending = False  # back on the mode page without a 积分结算 seen
            if rem[0] == 0:
                if job.fights_done == 0:
                    self._rec(job, status="completed", action="「荣耀之巅」今日免费挑战次数已打完（0/5），绝不花钻买次数")
                self._next_job()
                return self.decide(obs)
            if self.config.daily.arena.glory_skip_anim and obs.skip_anim_on is False and job.switch_clicks < 2:
                job.switch_clicks += 1
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=state_enum,
                    reason="【荣耀之巅】按设定打开「跳过战斗演出」（只是不播战斗动画）",
                    target_px=obs.viewport.to_px(*_GLORY_SWITCH),
                    target_label="跳过战斗演出开关",
                    wait_sec=1.0,
                )
            btn = find_box(obs, ("挑战",), exact=True, roi=_GLORY_CHALLENGE_ROI)
            if btn is None:
                job.ticks_idle += 1
                if job.ticks_idle > 4:
                    return self._glory_give_up(job, obs, "「荣耀之巅」首页没找到「挑战」按钮，已跳过")
                return ActionPlan(kind=ActionKind.WAIT, state=state_enum, reason="【荣耀之巅】再看一次「挑战」按钮", wait_sec=1.0)
            job.team_fills = 0
            job.next_team_clicks = 0
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason=f"【荣耀之巅】今日还可挑战 {rem[0]}/{rem[1]} 次，点「挑战」去组队",
                target_px=btn.bbox.center,
                target_label=btn.text,
                matched_box=btn,
                wait_sec=2.5,
            )

        # Matching, VERSUS, battles, banners, loading: wait for the result.
        if job.battle_pending:
            job.battle_waits += 1
            if job.battle_waits <= _GLORY_MAX_WAITS:
                return ActionPlan(
                    kind=ActionKind.WAIT, state=state_enum, reason="【荣耀之巅】三场对决进行中，等待结算…", wait_sec=3.0
                )
            job.battle_pending = False
            return self._glory_give_up(job, obs, f"「荣耀之巅」对决等了太久没看到结算，已停止（已打 {job.fights_done} 场）")

        plan = self._navigate_to_coliseum_mode(job, obs, joined, state_enum)
        if plan is not None:
            return plan
        self._next_job()
        return self.decide(obs)

    @staticmethod
    def _row_challenge_buttons(obs: FrameObservation) -> list[OcrBox]:
        """The per-row `挑战` buttons of an opponent list; never the `今日可挑战次数` caption."""
        return [b for b in find_all_boxes(obs, ("挑战",), roi=(0.55, 0.14, 0.98, 0.94)) if "次数" not in b.text]

    def _resolve_challenge_button_for_row(
        self, obs: FrameObservation, power_box: OcrBox
    ) -> tuple[tuple[int, int], str]:
        """Find the '挑战' button aligned horizontally with `power_box`'s opponent card row."""
        chal_btns = self._row_challenge_buttons(obs)
        aligned = [b for b in chal_btns if abs(b.norm_y - power_box.norm_y) <= 0.11]
        if aligned:
            best = min(aligned, key=lambda b: abs(b.norm_y - power_box.norm_y))
            return best.bbox.center, best.text
        return power_box.bbox.center, "挑战对手"
