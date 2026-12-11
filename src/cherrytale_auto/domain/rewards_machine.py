from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from .daily_models import ExecutionReport
from .models import ActionKind, ActionPlan, FrameObservation, OcrBox, RunConfig, ScreenState
from .navigation import (
    find_box,
    is_on_main_lobby,
    navigate_back_to_lobby,
    screen_joined_norm,
    try_dismiss_reward_or_popup,
)
from .safety import DiamondSafetyGuard, normalize_text


@dataclass
class _SubStep:
    key: str
    title: str
    route: tuple[str, ...]
    max_ticks: int = 12
    ticks_spent: int = 0
    route_idx: int = 0
    claimed: bool = False
    invited_banquet: bool = False
    sub_tab_idx: int = 0
    wait_ticks: int = 0


def _find_entry(obs: FrameObservation, label: str) -> OcrBox | None:
    """Prefer an exact label (lobby has both `任务` and `征途任务`), then fall back to substring."""
    return find_box(obs, (label,), exact=True) or find_box(obs, (label,))


@dataclass
class RewardsStateMachine:
    """Visual state machine for `banquet_idle` (stamina/AFK collectors) & `awards` (all 0-diamond claims)."""

    config: RunConfig
    guard: DiamondSafetyGuard
    mode: Literal["banquet_idle", "awards"]
    report: ExecutionReport
    _steps: list[_SubStep] = field(default_factory=list)
    _idx: int = 0
    _nav_back_ticks: int = 0
    _finished: bool = False

    def __post_init__(self) -> None:
        self._steps = self._build_steps()
        if not self._steps:
            self._finished = True
            self.report.record_task(
                self.mode,
                status="skipped",
                skip_reason="未勾选任何子领取项目，已跳过",
            )

    @property
    def is_finished(self) -> bool:
        return self._finished

    def _build_steps(self) -> list[_SubStep]:
        steps: list[_SubStep] = []
        if self.mode == "banquet_idle":
            cfg = self.config.daily.banquet_idle
            if cfg.eat_banquet:
                steps.append(_SubStep("banquet", "宴席体力餐", ("福利", "宴席"), max_ticks=14))
            if cfg.claim_training_dummy:
                steps.append(_SubStep("training", "锻炼草人经验", ("锻炼",), max_ticks=10))
            if cfg.claim_grandline_supply:
                steps.append(_SubStep("grandline_supply", "辉煌航迹搜集物资", ("冒险", "辉煌航迹"), max_ticks=14))
            if cfg.claim_top_pvp_orb:
                steps.append(_SubStep("top_pvp_orb", "荣耀之巅挂机宝珠", ("竞技", "荣耀之巅"), max_ticks=14))
        else:
            acfg = self.config.daily.awards
            if acfg.claim_daily_weekly_missions:
                steps.append(_SubStep("missions", "日常/周常任务与成就宝箱", ("任务",), max_ticks=16))
            if acfg.claim_mail:
                steps.append(_SubStep("mail", "信箱邮件一键领取", ("信箱",), max_ticks=10))
            if acfg.claim_welfare_checkins or acfg.claim_free_gift_pack:
                steps.append(_SubStep("welfare", "福利签到与在线/免费礼", ("福利",), max_ticks=14))
            if acfg.claim_friend_gifts:
                steps.append(_SubStep("friends", "好友一键收送礼", ("好友",), max_ticks=10))
            if acfg.claim_guild_signin or acfg.claim_guild_gold_donate or acfg.claim_guild_mining:
                steps.append(_SubStep("guild", "公会签到/金币捐献/收矿", ("公会",), max_ticks=18))
            if acfg.claim_ceremony_pass:
                steps.append(_SubStep("ceremony", "征途指引与冒险里程", ("征途指引",), max_ticks=10))
        return steps

    def _advance_step(self) -> None:
        self._idx += 1
        self._nav_back_ticks = 0
        if self._idx >= len(self._steps):
            self._finished = True

    def decide(self, obs: FrameObservation) -> ActionPlan | None:
        """Return next `ActionPlan`, or `None` once all sub-steps in this task have completed."""
        if self._finished or self._idx >= len(self._steps):
            self._finished = True
            return None

        state_enum = (
            ScreenState.BANQUET_IDLE if self.mode == "banquet_idle" else ScreenState.DAILY_REWARDS
        )

        # Always clear reward popups first ("恭喜获得" / "请点击任一处")
        popup = try_dismiss_reward_or_popup(obs, self.guard, state=state_enum)
        if popup is not None:
            cur = self._steps[self._idx]
            if cur.claimed:
                self.report.record_task(
                    self.mode,
                    status="completed",
                    action=f"已完成「{cur.title}」领取交互",
                    reward=f"「{cur.title}」奖励已入账",
                )
            return popup

        step = self._steps[self._idx]
        step.ticks_spent += 1
        if step.ticks_spent > step.max_ticks:
            if not step.claimed:
                self.report.record_task(
                    self.mode,
                    status="partial",
                    skip_reason=f"{step.title}：界面未发现可领取红点或尚未解锁，已自动跳过",
                )
            self._advance_step()
            return self.decide(obs)

        # Dispatch specialized handler when already inside target screen, or navigate from lobby
        plan = self._handle_step(step, obs, state_enum)
        if plan is not None:
            return plan

        # Step finished cleanly -> move to next sub-step
        self._advance_step()
        return self.decide(obs)

    def _navigate_into_route(
        self, step: _SubStep, obs: FrameObservation, state_enum: ScreenState
    ) -> ActionPlan | None:
        """Navigate from lobby through `step.route` (e.g. `('冒险', '辉煌航迹')`).

        Returns None only when the entry cannot be found (the skip is recorded in the report);
        after an entry was clicked it keeps waiting for the target page instead of treating
        a still-loading frame as "step finished" (bounded by `step.max_ticks`).
        """
        # Check if a direct shortcut exists on screen (e.g. "宴席" directly on lobby!)
        last_target = step.route[-1]
        direct = _find_entry(obs, last_target)
        if direct is not None and step.route_idx < len(step.route):
            step.route_idx = len(step.route)
            step.wait_ticks = 0
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason=f"【{step.title}】检测到入口「{direct.text}」，点击进入",
                target_px=direct.bbox.center,
                target_label=direct.text,
                matched_box=direct,
                wait_sec=1.3,
            )

        if step.route_idx == 0 and not is_on_main_lobby(obs):
            self._nav_back_ticks += 1
            return navigate_back_to_lobby(
                obs, self.guard, purpose_zh=f"前往{step.title}", step_count=self._nav_back_ticks
            )

        if step.route_idx < len(step.route):
            hop = step.route[step.route_idx]
            hop_box = _find_entry(obs, hop)
            if hop_box is not None:
                step.route_idx += 1
                step.wait_ticks = 0
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=state_enum,
                    reason=f"【{step.title}】点击导航入口「{hop_box.text}」",
                    target_px=hop_box.bbox.center,
                    target_label=hop_box.text,
                    matched_box=hop_box,
                    wait_sec=1.3,
                )
            # Check alternative lobby labels for ceremony / pass / online bonus
            if step.key == "ceremony":
                alt = find_box(obs, ("征途", "冒险里程", "盛典", "嘉年华", "在线奖励"))
                if alt is not None:
                    step.route_idx = len(step.route)
                    step.wait_ticks = 0
                    return ActionPlan(
                        kind=ActionKind.CLICK,
                        state=state_enum,
                        reason=f"【{step.title}】点击首页活动/征途入口「{alt.text}」",
                        target_px=alt.bbox.center,
                        target_label=alt.text,
                        matched_box=alt,
                        wait_sec=1.3,
                    )

        if step.route_idx == 0:
            self.report.record_task(
                self.mode,
                status="partial",
                skip_reason=f"{step.title}：在大厅上没找到「{step.route[0]}」入口，已跳过",
            )
            return None

        # An entry was clicked but the target page is not recognised yet: wait for it.
        step.wait_ticks += 1
        if is_on_main_lobby(obs) and step.wait_ticks >= 3:
            # The click did not take effect (still on lobby) -> retry from the first hop.
            step.route_idx = 0
            step.wait_ticks = 0
        return ActionPlan(
            kind=ActionKind.WAIT,
            state=state_enum,
            reason=f"【{step.title}】已点击入口，等待页面加载...",
            wait_sec=1.0,
        )

    def _handle_step(
        self, step: _SubStep, obs: FrameObservation, state_enum: ScreenState
    ) -> ActionPlan | None:
        joined = screen_joined_norm(obs)

        # Detect system-locked hints immediately (e.g. "需冒险团等级16开启")
        if any(k in joined for k in ("尚未开启", "未开放", "等级不足", "解锁条件", "尚未加入公会")):
            self.report.record_task(
                self.mode,
                status="partial",
                skip_reason=f"{step.title}：当前账号等级未解锁或未加入公会，已跳过",
            )
            return None

        if step.key == "banquet":
            return self._decide_banquet(step, obs, joined, state_enum)
        if step.key == "training":
            return self._decide_training(step, obs, joined, state_enum)
        if step.key == "grandline_supply":
            return self._decide_grandline_supply(step, obs, joined, state_enum)
        if step.key == "top_pvp_orb":
            return self._decide_top_pvp_orb(step, obs, joined, state_enum)
        if step.key == "missions":
            return self._decide_missions(step, obs, joined, state_enum)
        if step.key == "mail":
            return self._decide_mail(step, obs, joined, state_enum)
        if step.key == "welfare":
            return self._decide_welfare(step, obs, joined, state_enum)
        if step.key == "friends":
            return self._decide_friends(step, obs, joined, state_enum)
        if step.key == "guild":
            return self._decide_guild(step, obs, joined, state_enum)
        return self._decide_generic_claim(step, obs, state_enum)

    def _decide_banquet(
        self, step: _SubStep, obs: FrameObservation, joined: str, state_enum: ScreenState
    ) -> ActionPlan | None:
        in_banquet = any(
            k in joined for k in ("开动", "免费开动", "已完成当前宴席", "下次宴席", "下次开动", "非宴席时间", "一键邀请")
        )
        if not in_banquet:
            return self._navigate_into_route(step, obs, state_enum)

        if any(k in joined for k in ("已完成当前宴席", "非宴席时间", "下次宴席开启时间", "下次开动")):
            if not step.claimed:
                self.report.record_task(
                    self.mode,
                    status="completed",
                    action="检查宴席状态：本时段宴席已享用或处于候餐时段",
                )
            return None

        allow_invite = self.config.daily.banquet_idle.allow_banquet_diamond_invite
        if allow_invite and not step.invited_banquet and "错过开动时间" not in joined:
            inv_btn = find_box(obs, ("一键邀请",))
            if inv_btn is not None:
                step.invited_banquet = True
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=state_enum,
                    reason="【宴席】已开启可选「一键邀请好友」开关（消耗 7~31 钻换额外体力），点击一键邀请",
                    target_px=inv_btn.bbox.center,
                    target_label=inv_btn.text,
                    matched_box=inv_btn,
                    allow_banquet_invite=True,
                    wait_sec=1.0,
                )

        eat_btn = find_box(obs, ("免费开动", "我要开动了", "开动", "进行宴席"))
        if eat_btn is not None:
            step.claimed = True
            desc = (
                "已一键邀请好友并享用宴席（约 +168 体力）"
                if step.invited_banquet
                else "已免费单人享用宴席（0 钻石，+120 体力）"
            )
            self.report.record_task(
                self.mode,
                status="completed",
                action=desc,
                reward="宴席体力补给",
            )
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason=f"【宴席】点击「{eat_btn.text}」领取宴席体力",
                target_px=eat_btn.bbox.center,
                target_label=eat_btn.text,
                matched_box=eat_btn,
                allow_banquet_invite=step.invited_banquet,
                wait_sec=1.4,
            )
        return None

    def _decide_training(
        self, step: _SubStep, obs: FrameObservation, joined: str, state_enum: ScreenState
    ) -> ActionPlan | None:
        in_train = any(k in joined for k in ("草人", "一键领取经验值", "升级草人"))
        if not in_train:
            return self._navigate_into_route(step, obs, state_enum)
        btn = find_box(obs, ("一键领取经验值", "一键领取", "领取经验"))
        if btn is not None and not step.claimed:
            step.claimed = True
            self.report.record_task(
                self.mode,
                status="completed",
                action="已一键领取锻炼草人挂机经验",
                reward="锻炼草人角色经验值",
            )
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason="【锻炼草人】点击「一键领取经验值」（不点击升级草人，零消耗）",
                target_px=btn.bbox.center,
                target_label=btn.text,
                matched_box=btn,
                wait_sec=1.2,
            )
        self.report.record_task(self.mode, status="completed", action="检查锻炼草人：当前暂无可领经验")
        return None

    def _decide_grandline_supply(
        self, step: _SubStep, obs: FrameObservation, joined: str, state_enum: ScreenState
    ) -> ActionPlan | None:
        if "通关任一属性试炼" in joined:
            self.report.record_task(
                self.mode,
                status="partial",
                skip_reason="辉煌航迹搜集物资：需先通关任一属性试炼 1 关后开启，已跳过",
            )
            return None
        in_gl = any(k in joined for k in ("辉煌航迹", "搜集物资", "初始试炼", "属性试炼", "火山试炼"))
        if not in_gl:
            return self._navigate_into_route(step, obs, state_enum)

        claim_btn = find_box(obs, ("一键领取", "领取"), roi=(0.20, 0.45, 0.80, 0.92), exact=True)
        if claim_btn is not None and step.sub_tab_idx >= 1 and not step.claimed:
            step.claimed = True
            self.report.record_task(
                self.mode,
                status="completed",
                action="已领取辉煌航迹船舱「搜集物资」挂机产出",
                reward="辉煌航迹搜集物资奖励",
            )
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason="【辉煌航迹】点击领取船舱累积挂机物资",
                target_px=claim_btn.bbox.center,
                target_label=claim_btn.text,
                matched_box=claim_btn,
                wait_sec=1.2,
            )

        supply_btn = find_box(obs, ("搜集物资",))
        if supply_btn is not None and step.sub_tab_idx == 0:
            step.sub_tab_idx = 1
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason="【辉煌航迹】点击打开「搜集物资」船舱挂机面板",
                target_px=supply_btn.bbox.center,
                target_label=supply_btn.text,
                matched_box=supply_btn,
                wait_sec=1.2,
            )
        return None

    def _decide_top_pvp_orb(
        self, step: _SubStep, obs: FrameObservation, joined: str, state_enum: ScreenState
    ) -> ActionPlan | None:
        in_top = any(k in joined for k in ("荣耀之巅", "勇者", "统领", "传说", "宝珠"))
        if not in_top:
            return self._navigate_into_route(step, obs, state_enum)
        claim_btn = find_box(obs, ("一键领取", "领取奖励", "领取"), roi=(0.05, 0.25, 0.95, 0.92))
        if claim_btn is not None and not step.claimed:
            step.claimed = True
            self.report.record_task(
                self.mode,
                status="completed",
                action="已领取荣耀之巅每小时挂机宝珠宝箱",
                reward="荣耀斗士宝珠",
            )
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason="【荣耀之巅】点击领取挂机累积宝珠宝箱（不消耗挑战次数）",
                target_px=claim_btn.bbox.center,
                target_label=claim_btn.text,
                matched_box=claim_btn,
                wait_sec=1.2,
            )
        return None

    def _decide_missions(
        self, step: _SubStep, obs: FrameObservation, joined: str, state_enum: ScreenState
    ) -> ActionPlan | None:
        in_mis = any(k in joined for k in ("每日任务", "每周任务", "一键领取", "活跃", "成就")) and not is_on_main_lobby(obs)
        if not in_mis:
            return self._navigate_into_route(step, obs, state_enum)

        claim_btn = find_box(obs, ("一键领取", "全部领取"))
        if claim_btn is not None and step.sub_tab_idx in (0, 2, 4):
            step.claimed = True
            tab_name = {0: "每日任务", 2: "每周任务", 4: "成就"}[step.sub_tab_idx]
            step.sub_tab_idx += 1
            self.report.record_task(
                self.mode,
                status="completed",
                action=f"已一键领取{tab_name}与活跃宝箱",
                reward=f"{tab_name}达标奖励",
            )
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason=f"【任务领奖】在{tab_name}页点击「{claim_btn.text}」",
                target_px=claim_btn.bbox.center,
                target_label=claim_btn.text,
                matched_box=claim_btn,
                wait_sec=1.2,
            )

        # Switch Daily -> Weekly -> Achievement tabs
        if step.sub_tab_idx < 2:
            step.sub_tab_idx = 2
            wk = find_box(obs, ("每周任务", "每周", "周常"))
            if wk is not None:
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=state_enum,
                    reason="【任务领奖】切换至「每周任务」页签检查可领宝箱",
                    target_px=wk.bbox.center,
                    target_label=wk.text,
                    matched_box=wk,
                    wait_sec=1.0,
                )
        if step.sub_tab_idx < 4:
            step.sub_tab_idx = 4
            ach = find_box(obs, ("成就",), roi=(0.0, 0.08, 0.35, 0.90))
            if ach is not None:
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=state_enum,
                    reason="【任务领奖】切换至「成就」页签检查可领奖励",
                    target_px=ach.bbox.center,
                    target_label=ach.text,
                    matched_box=ach,
                    wait_sec=1.0,
                )
        return None

    def _decide_mail(
        self, step: _SubStep, obs: FrameObservation, joined: str, state_enum: ScreenState
    ) -> ActionPlan | None:
        in_mail = ("信箱" in joined or "邮件" in joined) and not is_on_main_lobby(obs)
        if not in_mail:
            return self._navigate_into_route(step, obs, state_enum)
        btn = find_box(obs, ("一键领取", "全部领取", "领取全部"))
        if btn is not None and not step.claimed:
            step.claimed = True
            self.report.record_task(
                self.mode,
                status="completed",
                action="已一键领取信箱全部未读奖励邮件",
                reward="信箱附件奖励",
            )
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason=f"【信箱】点击「{btn.text}」收取所有未读奖励邮件",
                target_px=btn.bbox.center,
                target_label=btn.text,
                matched_box=btn,
                wait_sec=1.3,
            )
        self.report.record_task(self.mode, status="completed", action="检查信箱：当前无未领奖励邮件")
        return None

    def _decide_welfare(
        self, step: _SubStep, obs: FrameObservation, joined: str, state_enum: ScreenState
    ) -> ActionPlan | None:
        # Check lobby "在线奖励" shortcut first if still on lobby
        if is_on_main_lobby(obs) and step.sub_tab_idx == 0:
            online_btn = find_box(obs, ("在线奖励", "15日签到", "7日登入"))
            if online_btn is not None:
                step.sub_tab_idx = 1
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=state_enum,
                    reason=f"【福利签到】点击首页「{online_btn.text}」检查可领奖励",
                    target_px=online_btn.bbox.center,
                    target_label=online_btn.text,
                    matched_box=online_btn,
                    wait_sec=1.2,
                )
        if is_on_main_lobby(obs):
            return self._navigate_into_route(step, obs, state_enum)

        # Strictly click ONLY free claim / check-in buttons (never priced buttons)
        free_btn = find_box(obs, ("免费领取", "一键领取", "签到", "领取福利"))
        if free_btn is not None and not step.claimed:
            if not self.guard.screen_has_any_spend_keyword(obs) or "免费" in normalize_text(free_btn.text):
                step.claimed = True
                self.report.record_task(
                    self.mode,
                    status="completed",
                    action=f"已领取福利/签到项「{free_btn.text}」（零钻石消耗）",
                    reward="每日签到/免费福利",
                )
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=state_enum,
                    reason=f"【福利签到】点击免费项「{free_btn.text}」",
                    target_px=free_btn.bbox.center,
                    target_label=free_btn.text,
                    matched_box=free_btn,
                    wait_sec=1.2,
                )
        return None

    def _decide_friends(
        self, step: _SubStep, obs: FrameObservation, joined: str, state_enum: ScreenState
    ) -> ActionPlan | None:
        in_fr = "好友" in joined and not is_on_main_lobby(obs)
        if not in_fr:
            return self._navigate_into_route(step, obs, state_enum)
        btn = find_box(obs, ("一键领取", "一键送礼", "全部领取", "一键赠送"))
        if btn is not None and step.sub_tab_idx < 2:
            step.sub_tab_idx += 1
            step.claimed = True
            self.report.record_task(
                self.mode,
                status="completed",
                action="已完成好友赠礼一键收送",
                reward="友情点/好友体力",
            )
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason=f"【好友】点击「{btn.text}」收送好友礼物",
                target_px=btn.bbox.center,
                target_label=btn.text,
                matched_box=btn,
                wait_sec=1.0,
            )
        return None

    def _decide_guild(
        self, step: _SubStep, obs: FrameObservation, joined: str, state_enum: ScreenState
    ) -> ActionPlan | None:
        in_guild = ("公会" in joined or "挖矿" in joined or "初级捐献" in joined or "宾果" in joined) and not is_on_main_lobby(obs)
        if not in_guild:
            return self._navigate_into_route(step, obs, state_enum)

        acfg = self.config.daily.awards
        # Sub-phase 0: Guild Bingo Sign-in
        if acfg.claim_guild_signin and step.sub_tab_idx == 0:
            if "今天已经签到过" in joined or "已签到完毕" in joined:
                step.sub_tab_idx = 1
            else:
                sign_btn = find_box(obs, ("公会签到", "请点选格子签到", "签到"))
                if sign_btn is not None:
                    step.sub_tab_idx = 1
                    step.claimed = True
                    self.report.record_task(
                        self.mode,
                        status="completed",
                        action="已完成公会每日免费宾果签到",
                        reward="公会签到与宾果奖励",
                    )
                    return ActionPlan(
                        kind=ActionKind.CLICK,
                        state=state_enum,
                        reason=f"【公会】点击「{sign_btn.text}」执行每日免费公会签到",
                        target_px=sign_btn.bbox.center,
                        target_label=sign_btn.text,
                        matched_box=sign_btn,
                        wait_sec=1.2,
                    )
                step.sub_tab_idx = 1

        # Sub-phase 1: Guild Gold Donation ONLY (初级捐献 = 5000 gold; HARD BLOCK 中级/高级!)
        if acfg.claim_guild_gold_donate and step.sub_tab_idx <= 2:
            gold_donate = find_box(obs, ("初级捐献",))
            if gold_donate is not None and step.sub_tab_idx < 2:
                step.sub_tab_idx = 2
                step.claimed = True
                self.report.record_task(
                    self.mode,
                    status="completed",
                    action="已执行公会「初级捐献（5000金币）」（严格屏蔽中/高级钻石捐献）",
                    reward="公会贡献与公会胸章",
                )
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=state_enum,
                    reason="【公会捐献】仅点击「初级捐献（5000金币）」，绝不触碰中/高级钻石捐献",
                    target_px=gold_donate.bbox.center,
                    target_label="初级捐献",
                    matched_box=gold_donate,
                    wait_sec=1.1,
                )
            donate_entry = find_box(obs, ("公会捐献", "捐献"))
            if donate_entry is not None and step.sub_tab_idx == 1:
                step.sub_tab_idx = 2
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=state_enum,
                    reason="【公会】打开公会捐献窗口检查初级金币捐献",
                    target_px=donate_entry.bbox.center,
                    target_label=donate_entry.text,
                    matched_box=donate_entry,
                    wait_sec=1.1,
                )
            step.sub_tab_idx = 3

        # Sub-phase 3: Guild Mining harvest
        if acfg.claim_guild_mining and step.sub_tab_idx <= 4:
            harvest = find_box(obs, ("一键领取", "领取奖励"))
            if harvest is not None and step.sub_tab_idx == 4:
                step.sub_tab_idx = 5
                step.claimed = True
                self.report.record_task(
                    self.mode,
                    status="completed",
                    action="已收取公会挖矿产出奖励",
                    reward="公会挖矿奖励",
                )
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=state_enum,
                    reason="【公会挖矿】点击领取已完成矿点奖励",
                    target_px=harvest.bbox.center,
                    target_label=harvest.text,
                    matched_box=harvest,
                    wait_sec=1.1,
                )
            mine_entry = find_box(obs, ("挖矿", "个人挖矿"))
            if mine_entry is not None and step.sub_tab_idx == 3:
                step.sub_tab_idx = 4
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=state_enum,
                    reason="【公会】打开公会挖矿页面检查已完工矿产",
                    target_px=mine_entry.bbox.center,
                    target_label=mine_entry.text,
                    matched_box=mine_entry,
                    wait_sec=1.2,
                )
        return None

    def _decide_generic_claim(
        self, step: _SubStep, obs: FrameObservation, state_enum: ScreenState
    ) -> ActionPlan | None:
        if is_on_main_lobby(obs) and step.route_idx == 0:
            nav = self._navigate_into_route(step, obs, state_enum)
            if nav is not None:
                return nav
            return None
        btn = find_box(obs, ("一键领取", "全部领取", "免费领取"))
        if btn is not None and not step.claimed:
            step.claimed = True
            self.report.record_task(
                self.mode,
                status="completed",
                action=f"已领取「{step.title}」达标奖励",
                reward=f"{step.title}奖励",
            )
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason=f"【{step.title}】点击「{btn.text}」领取免费达标奖励",
                target_px=btn.bbox.center,
                target_label=btn.text,
                matched_box=btn,
                wait_sec=1.2,
            )
        return None
