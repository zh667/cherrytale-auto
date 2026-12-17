from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Literal

from .daily_models import ExecutionReport
from .models import WELFARE_TABS, ActionKind, ActionPlan, FrameObservation, OcrBox, RunConfig, ScreenState
from .navigation import (
    find_box,
    is_on_main_lobby,
    navigate_back_to_lobby,
    screen_joined_norm,
    try_dismiss_reward_or_popup,
)
from .safety import DiamondSafetyGuard, banquet_paid_cost, normalize_text


# 特惠礼包 tabs with a free daily card: (tab label, card word, name in the report, top tab holding
# the cards or ""). 订阅/月卡 → 月卡免费礼包 (live 2026-12-17): one 「每日免费赠礼」 card per month
# card; an owned card has 「领取」, the others read 「购买『[订阅]白银月卡』开放」. It sits near the
# top of the list, so it goes first.
_DAILY_FREE_TABS: tuple[tuple[str, str, str, str], ...] = (
    ("订阅/月卡", "每日免费赠礼", "月卡每日免费赠礼", "月卡免费礼包"),
    ("钻石", "每日免费钻石", "每日免费钻石", ""),
    ("资源", "每日免费赠礼", "「资源」每日免费赠礼", ""),
)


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
    banquet_looks: int = 0
    invite_slot_clicks: int = 0
    banquet_panel_closes: int = 0
    sub_tab_idx: int = 0
    wait_ticks: int = 0
    tab_claims: int = 0
    entry_misses: int = 0
    # Something was written to the report for this step (claim, "nothing to claim", skip...).
    reported: bool = False
    # Click awaiting confirmation: (label, norm_x, norm_y, action_zh, reward_zh).
    pending: tuple[str, float, float, str, str] | None = None
    pending_looked: bool = False
    # Other spots of the same 冒险里程 stage cell, tried in turn when a click brings no popup.
    cell_alts: list[tuple[float, float, str]] = field(default_factory=list)
    # Buttons that stayed in place after a click (greyed out / not claimable).
    dead: list[tuple[float, float]] = field(default_factory=list)
    tabs: tuple[str, ...] = ()
    cur_tab: str = ""
    done_tabs: list[str] = field(default_factory=list)
    # Badged labels visited beyond `tabs` (e.g. 主线 sub-pages such as 知己知彼).
    extra_tabs: int = 0
    # A popup we did not cause (level-up 「Congratulations」) came after a tab click: the page
    # behind it may be another tab, so that tab is clicked again before it counts as checked.
    tab_popup: bool = False
    tab_reclicks: int = 0
    collapse_tries: int = 0
    # Right-hand list as it was when a tab was clicked; the tab counts as open once it changed.
    tab_sig: tuple[str, ...] | None = None
    tab_waits: int = 0
    tab_sig_reclicked: bool = False
    friend_retries: int = 0
    # 公会签到: daily sign-in clicked; bingo line rewards already clicked (badge positions).
    signed: bool = False
    bingo_clicked: list[str] = field(default_factory=list)
    cell_clicks: int = 0
    mail_oneclick: int = 0
    # 公会挖矿: claims clicked and list drags done.
    mining_claims: int = 0
    mining_drags: int = 0
    mining_dispatched: bool = False
    # 任务 每日/每周 activity chests and 公会大厅 贡献奖励 chests clicked.
    chest_clicks: int = 0
    # 公会大厅 frames looked at for 「捐献次数」 (live 2026-12-14: the first frame was still loading).
    donate_looks: int = 0
    # 团队挖矿: rows opened on this screen of the list, slots clicked, result pending.
    team_tab_clicks: int = 0
    personal_tab_clicks: int = 0
    team_top: bool = False
    team_rows_done: list[float] = field(default_factory=list)
    team_scrolled: bool = False
    team_opened: int = 0
    team_slot_clicks: int = 0
    team_tried: list[tuple[float, float]] = field(default_factory=list)
    team_pending: tuple[float, float] | None = None
    # 特惠礼包 → 免费礼包: sub-tab (0 等级, 1 VIP), top tab index, gifts tried, outcomes.
    gift_sub: int = -1
    gift_tab: int = 0
    gift_tab_open: bool = False
    gift_tab_clicks: int = 0
    gift_tried: list[str] = field(default_factory=list)
    gift_waits: int = 0
    gift_key: str = ""
    gift_menu_clicks: int = 0
    # 循环优惠 → 钻石 → 「每日免费钻石」 (after the 免费礼包 walk).
    gift_packs_done: bool = False
    gift_up_drags: int = 0
    diamond_tab_clicks: int = 0
    diamond_drags: int = 0
    diamond_waits: int = 0
    diamond_clicked: bool = False
    diamond_up_drags: int = 0
    # Which of _DAILY_FREE_TABS is being looked at, and what happened there.
    daily_idx: int = 0
    daily_claims: int = 0
    daily_top_clicks: int = 0
    gift_notes: list[str] = field(default_factory=list)
    team_placed: int = 0
    team_done: bool = False
    contrib_opens: int = 0


# Lobby entries drawn as icons without text (or with labels OCR often misses).
# Measured on a live 1136x640 WebGL lobby frame (2026-12-11 17:38).
_LOBBY_ICON_FALLBACK: dict[str, tuple[float, float]] = {
    "信箱": (0.970, 0.045),  # envelope, top-right icon row
    "好友": (0.924, 0.045),  # two chicks with a heart, top-right icon row
    "公会": (0.657, 0.975),  # bottom bar between 合成 and 图鉴
    # Labelled icons whose text OCR misses on some frames (measured 2026-12-11).
    "竞技": (0.950, 0.631),
    "冒险": (0.939, 0.966),
    "任务": (0.511, 0.977),
}
# Pages the game opens by itself (a shop push after the login popups): their top-left title.
# 帐号 is the lobby avatar's page: a page's 「返回」 arrow sits on the avatar, so a 返回 meant for a
# page that has just closed opens it (live 2026-12-15: the 宴席 step waited 12 frames on it).
_PUSHED_PAGES = frozenset(normalize_text(t) for t in ("特惠礼包", "市集", "召唤", "帐号"))
# Supply ship (搜集物资) on the 辉煌航迹 map, bottom-left; shows a lock while not unlocked.
_GRANDLINE_SHIP = (0.085, 0.895)
_LEVEL_LOCK_RE = re.compile(r"(\d+)\s*级开放")

# `任务` page tabs (left column), top to bottom.
_MISSION_TABS = ("每日", "每周", "征途指引", "主线", "公会")
# Visit order: 征途指引 / 主线 unfold sub-pages that push the tabs below them off-screen
# (live 2026-12-11: 公会 was never found after 征途指引 unfolded its nine sub-pages).
_MISSION_VISIT_ORDER = ("每日", "每周", "公会", "主线", "征途指引")
_PROGRESS_RE = re.compile(r"^\s*(\d+)\s*/\s*(\d+)\s*$")
_ZERO_FRIENDS_RE = re.compile(r"我的好友\s*[（(]\s*0\s*/")
# Top-left back arrow on full-screen sub-pages.
_BACK_ARROW = (0.045, 0.056)
# 特惠礼包 → 免费礼包 (live 2026-12-12): 「4周年庆免费礼包[Rank 30]」 and its 「免费」 button; a
# gift above the account's level only flashes 「需要冒险团等级30」 for ~1.5 s.
_GIFT_KEY_RE = re.compile(r"[\[【]([^\]】]+)[\]】]")
_GIFT_NEED_RE = re.compile(r"要(冒险团等级|vip等级|vip)\s*(\d+)", re.IGNORECASE)
_GIFT_SUBTABS = ("等级免费礼包", "VIP免费礼包")
_CLOCK_RE = re.compile(r"\d{1,2}:\d{2}:\d{2}")


# 福利 tabs whose reward cells this bot knows how to locate (layouts measured live 2026-12-11).
_WELFARE_AUTO_TABS = ("15日签到", "7日登入", "期间登入奖励", "成长应援", "冒险里程", "新手返利")
_WELFARE_OTHER_TABS = {
    "宴席": "宴席由「宴席体力餐」一项负责",
    "VIP特权": "VIP 页只有付费礼包",
    "友情羁绊": "友情羁绊码奖励需要别人输入邀请码",
}
_DAY_LABEL_RE = re.compile(r"^第([一二三四五六七八九十]|\d{1,2})天$")
_CN_DIGITS = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
_LEVEL_HEADER_RE = re.compile(r"^lv\.?\d+$", re.IGNORECASE)
_STAGE_HEADER_RE = re.compile(r"^\d+-\d+-\d+$")
_ITEM_COUNT_RE = re.compile(r"^[x×]\d+$")


def _welfare_cell(tab: str, obs: FrameObservation) -> tuple[float, float, str] | None:
    """First reward cell of `tab` not yet stamped `GET` (rewards are claimed in order)."""
    cells = _welfare_cells(tab, obs)
    return cells[0] if cells else None


def _welfare_cells(tab: str, obs: FrameObservation) -> list[tuple[float, float, str]]:
    """Spots to click for the first unclaimed reward of `tab`, best first (usually one).

    Only called while the tab's badge is lit, so that reward is the claimable one.
    """
    one = _welfare_cell_spot(tab, obs)
    if one is None or tab != "冒险里程":
        return [one] if one is not None else []
    return _mileage_spots(obs) or [one]


def _mileage_spots(obs: FrameObservation) -> list[tuple[float, float, str]]:
    """冒险里程: a stage's free row holds one or two items (live: 5-1-3 two, 5-6-3 one).

    The counts under the icons (`x20000`) give the icons' x when read; without them the two-item
    spots come first, then the middle (live 2026-12-17: 5-6-3's single item sits under the
    header, the left spot missed it and no popup came).
    """
    free = find_box(obs, ("免费",), roi=(0.2, 0.3, 0.33, 0.8), exact=True)
    if free is None:
        return []
    gets = [b for b in obs.ocr_boxes if normalize_text(b.text) == "get"]
    y = free.norm_y + 0.014
    headers = sorted(
        (b for b in obs.ocr_boxes if _STAGE_HEADER_RE.match(b.text.strip()) and 0.33 <= b.norm_x <= 0.78 and b.norm_y < free.norm_y),
        key=lambda b: b.norm_x,
    )
    for h in headers:
        counted = sorted(
            b.norm_x
            for b in obs.ocr_boxes
            if _ITEM_COUNT_RE.match(normalize_text(b.text))
            and abs(b.norm_x - h.norm_x) <= 0.05
            and free.norm_y - 0.01 <= b.norm_y <= free.norm_y + 0.07
        )
        guesses = [h.norm_x - 0.027, h.norm_x + 0.027, h.norm_x]
        xs = counted + [g for g in guesses if all(abs(g - c) > 0.015 for c in counted)]
        if any(abs(g.norm_x - h.norm_x) < 0.06 and abs(g.norm_y - y) < 0.06 for g in gets):
            continue  # this stage is claimed (stamped)
        return [(x, y, f"{h.text.strip()} 免费档") for x in xs[:3]]
    return []


def _welfare_cell_spot(tab: str, obs: FrameObservation) -> tuple[float, float, str] | None:
    gets = [b for b in obs.ocr_boxes if normalize_text(b.text) == "get"]

    def stamped(x: float, y: float) -> bool:
        return any(abs(g.norm_x - x) < 0.035 and abs(g.norm_y - y) < 0.06 for g in gets)

    if tab == "15日签到":
        # Fixed 5x3 grid; day headers are often hidden by the stamps, so use positions.
        for n in range(15):
            x, y = 0.269 + 0.0985 * (n % 5), 0.408 + 0.178 * (n // 5)
            if not stamped(x, y):
                return x, y, f"第{n + 1}天"
        return None
    if tab in ("7日登入", "期间登入奖励"):
        days: list[tuple[int, OcrBox]] = []
        for b in obs.ocr_boxes:
            m = _DAY_LABEL_RE.match(normalize_text(b.text))
            if m and b.norm_y > 0.5 and b.norm_x > 0.2:
                days.append((_CN_DIGITS.get(m.group(1)) or int(m.group(1)), b))
        for n, b in sorted(days, key=lambda d: d[0]):
            # Stamp sits ~0.09 under the label; click the icon's upper half so the item name
            # under it (e.g. `钻石`) stays outside the guard's proximity radius.
            if not stamped(b.norm_x, b.norm_y + 0.09):
                return b.norm_x, b.norm_y + 0.07, f"第{n}天"
        return None
    if tab in ("成长应援", "冒险里程"):
        free = find_box(obs, ("免费",), roi=(0.2, 0.3, 0.33, 0.8), exact=True)
        if free is None:
            return None
        header_re = _LEVEL_HEADER_RE if tab == "成长应援" else _STAGE_HEADER_RE
        headers = sorted(
            (b for b in obs.ocr_boxes if header_re.match(b.text.strip()) and 0.33 <= b.norm_x <= 0.78 and b.norm_y < free.norm_y),
            key=lambda b: b.norm_x,
        )
        # 成长应援: one free cell per level column; 冒险里程: two per stage column.
        offsets = (0.0,) if tab == "成长应援" else (-0.027, 0.027)
        dy = 0.0 if tab == "成长应援" else 0.014
        for h in headers:
            for dx in offsets:
                x, y = h.norm_x + dx, free.norm_y + dy
                if not stamped(x, y):
                    return x, y, f"{h.text.strip()} 免费档"
        return None
    if tab == "新手返利":
        btn = find_box(obs, ("领取",), roi=(0.7, 0.3, 0.95, 0.95), exact=True)
        if btn is not None:
            return btn.norm_x, btn.norm_y, "「领取」"
    return None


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
                tabs = tuple(t for t in _MISSION_VISIT_ORDER if not (acfg.claim_ceremony_pass and t == "征途指引"))
                steps.append(_SubStep("missions", "日常/周常任务与成就宝箱", ("任务",), max_ticks=40, tabs=tabs))
            if acfg.claim_welfare_checkins:
                steps.append(_SubStep("welfare", "福利页签到/登入/成长奖励", ("福利",), max_ticks=30))
            if acfg.claim_friend_gifts:
                steps.append(_SubStep("friends", "好友一键收送礼", ("好友",), max_ticks=10))
            if (
                acfg.claim_guild_signin
                or acfg.claim_guild_gold_donate
                or acfg.claim_guild_mining
                or acfg.claim_guild_team_mining
            ):
                steps.append(_SubStep("guild", "公会签到/金币捐献/挖矿", ("公会",), max_ticks=80))
            if acfg.claim_free_gift_pack:
                steps.append(_SubStep("free_gift", "特惠礼包免费礼/每日免费钻石", ("特惠礼包",), max_ticks=80))
            if acfg.claim_ceremony_pass:
                # 征途指引 is a tab of the 任务 page (冒险里程 lives in 福利, see `_decide_welfare`).
                # After the steps above: it also takes every badged tab, and 好友 gifts, guild
                # donations and the like finish daily/weekly tasks after the first 任务 visit
                # (live 2026-12-15: rows finished by them were left).
                steps.append(
                    _SubStep("ceremony", "征途指引任务奖励", ("任务",), max_ticks=30, tabs=("征途指引",))
                )
            if acfg.claim_mail:
                # Last: the steps above can trigger reward mails (achievements, guild), and the
                # arena's daily ranking reward is mailed at 23:00 while the run may be going.
                steps.append(_SubStep("mail", "信箱邮件一键领取", ("信箱",), max_ticks=18))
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
            if cur.pending is not None:
                # A reward popup right after our click confirms the claim.
                _, _, _, action, reward = cur.pending
                cur.pending, cur.pending_looked = None, False
                cur.claimed = True
                self._record(cur, status="completed", action=action, reward=reward)
            elif cur.key in ("missions", "ceremony") and cur.cur_tab:
                cur.tab_popup = True
            return popup

        step = self._steps[self._idx]
        step.ticks_spent += 1
        if step.ticks_spent > step.max_ticks:
            if not step.claimed:
                self._record(
                    step,
                    status="partial",
                    skip_reason=f"{step.title}：{step.max_ticks} 轮内没有完成，已停止该项（未确认领到奖励）",
                )
            self._advance_step()
            return self.decide(obs)

        # Dispatch specialized handler when already inside target screen, or navigate from lobby
        plan = self._handle_step(step, obs, state_enum)
        if plan is not None:
            return plan

        if not step.reported:
            # Never let a sub-step end silently: the report must say what happened.
            self._record(
                step,
                status="partial",
                skip_reason=f"{step.title}：没有找到可执行的领取操作，未领取任何东西",
            )
        self._advance_step()
        return self.decide(obs)

    def _record(self, step: _SubStep, **kwargs: str) -> None:
        step.reported = True
        self.report.record_task(self.mode, **kwargs)  # type: ignore[arg-type]

    def _click(
        self,
        step: _SubStep,
        box: OcrBox,
        state_enum: ScreenState,
        reason: str,
        *,
        confirm: tuple[str, str] | None = None,
        wait_sec: float = 1.2,
    ) -> ActionPlan:
        """Click `box`; with `confirm=(action, reward)` the claim is recorded only once verified."""
        if confirm is not None:
            step.pending = (box.text, box.norm_x, box.norm_y, confirm[0], confirm[1])
            step.pending_looked = False
        return ActionPlan(
            kind=ActionKind.CLICK,
            state=state_enum,
            reason=reason,
            target_px=box.bbox.center,
            target_label=box.text,
            matched_box=box,
            wait_sec=wait_sec,
        )

    def _resolve_pending(self, step: _SubStep, obs: FrameObservation, *, grace: bool = True) -> bool:
        """Previous click confirmed if its button is gone; still there = greyed out, never retry it.

        With `grace`, a button still in place gets one more look first and True is returned (the
        caller waits): the 任务 page repaints slowly (live 2026-12-12: 1.2 s after 「领取」 the row still
        read 领取, a frame later COMPLETE, and the 100-diamond claim was reported as nothing).
        """
        if step.pending is None:
            return False
        label, x, y, action, reward = step.pending
        want = normalize_text(label)
        still = any(
            normalize_text(b.text) == want and math.hypot(b.norm_x - x, b.norm_y - y) < 0.02
            for b in obs.ocr_boxes
        )
        if still and grace and not step.pending_looked:
            step.pending_looked = True
            return True
        step.pending = None
        step.pending_looked = False
        if still:
            step.dead.append((x, y))
            return False
        step.claimed = True
        self._record(step, status="completed", action=action, reward=reward)
        return False

    @staticmethod
    def _wait_claim(state_enum: ScreenState) -> ActionPlan:
        return ActionPlan(kind=ActionKind.WAIT, state=state_enum, reason="刚点了领取，画面还没刷新，再看一次", wait_sec=0.8)

    @staticmethod
    def _is_dead(step: _SubStep, box: OcrBox) -> bool:
        return any(math.hypot(box.norm_x - x, box.norm_y - y) < 0.02 for x, y in step.dead)

    @staticmethod
    def _row_unfinished(obs: FrameObservation, btn: OcrBox) -> bool:
        """True when the row's progress counter (e.g. `2/5`, left of the button) is not full."""
        for b in obs.ocr_boxes:
            m = _PROGRESS_RE.match(b.text)
            if m is None:
                continue
            if b.norm_x < btn.norm_x - 0.2 and -0.06 <= b.norm_y - btn.norm_y <= 0.10:
                return int(m.group(1)) < int(m.group(2))
        return False

    @staticmethod
    def _badged_left_labels(obs: FrameObservation) -> list[OcrBox]:
        """Left-column tab / sub-tab labels with an orange badge at their top-right (任务 page).

        Measured: badge 0.066 right of and 0.022-0.028 above the label centre.
        """
        out: list[OcrBox] = []
        for b in obs.ocr_boxes:
            if not (0.05 <= b.norm_x <= 0.25 and 0.10 <= b.norm_y <= 0.95 and len(normalize_text(b.text)) >= 2):
                continue
            if any(0.03 <= bx - b.norm_x <= 0.11 and -0.05 <= by - b.norm_y <= 0.0 for bx, by in obs.reward_badges):
                out.append(b)
        return sorted(out, key=lambda b: b.norm_y)

    @staticmethod
    def _back_arrow(obs: FrameObservation, state_enum: ScreenState, why: str) -> ActionPlan:
        return ActionPlan(
            kind=ActionKind.CLICK,
            state=state_enum,
            reason=why,
            target_px=obs.viewport.to_px(*_BACK_ARROW),
            target_label="返回",
            wait_sec=1.2,
        )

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
        on_lobby = is_on_main_lobby(obs)
        if direct is not None and step.route_idx < len(step.route) and (on_lobby or step.route_idx > 0):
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
            icon = _LOBBY_ICON_FALLBACK.get(hop)
            if icon is not None and is_on_main_lobby(obs):
                step.route_idx += 1
                step.wait_ticks = 0
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=state_enum,
                    reason=f"【{step.title}】大厅上「{hop}」是无文字图标，按实测位置点击",
                    target_px=obs.viewport.to_px(*icon),
                    target_label=hop,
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
            # OCR misses labels on single frames: look again before giving up.
            step.entry_misses += 1
            if step.entry_misses < 3:
                return ActionPlan(
                    kind=ActionKind.WAIT,
                    state=state_enum,
                    reason=f"【{step.title}】这一帧没认出「{step.route[0]}」入口，再看一次",
                    wait_sec=0.8,
                )
            if step.key == "training":
                # 锻炼草人 opens with the player level: no lobby entry means not unlocked yet.
                self._record(
                    step,
                    status="skipped",
                    skip_reason="锻炼草人：大厅上还没有「锻炼」入口（多半是等级不够、功能还没开放），已跳过",
                )
                return None
            self._record(
                step,
                status="partial",
                skip_reason=f"{step.title}：在大厅上没找到「{step.route[0]}」入口，已跳过",
            )
            return None

        # An entry was clicked but the target page is not recognised yet: wait for it.
        step.wait_ticks += 1
        # Unless the game put another system's page up by itself (live 2026-12-15: right after the
        # login popups it opened 特惠礼包, and the 信箱 step waited 15 frames on it): leave, retry.
        foreign = next(
            (
                b.text
                for b in obs.ocr_boxes
                if b.norm_x <= 0.22 and b.norm_y <= 0.08 and normalize_text(b.text) in _PUSHED_PAGES
            ),
            None,
        )
        if foreign is not None and normalize_text(foreign) not in {normalize_text(h) for h in step.route}:
            if step.wait_ticks >= 2:
                step.route_idx = 0
                step.wait_ticks = 0
                self._nav_back_ticks += 1
                return navigate_back_to_lobby(
                    obs, self.guard, purpose_zh=f"前往{step.title}（游戏自己打开了「{foreign}」）",
                    step_count=self._nav_back_ticks,
                )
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
        # (Not the 团队挖矿 project popup: its 「角色等级不足。」 toast is about one hero slot.)
        if "上阵额外奖励" not in joined and any(
            k in joined for k in ("尚未开启", "未开放", "等级不足", "解锁条件", "尚未加入公会")
        ):
            self._record(
                step,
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
        if step.key in ("missions", "ceremony"):
            return self._decide_missions(step, obs, joined, state_enum)
        if step.key == "mail":
            return self._decide_mail(step, obs, joined, state_enum)
        if step.key == "welfare":
            return self._decide_welfare(step, obs, joined, state_enum)
        if step.key == "friends":
            return self._decide_friends(step, obs, joined, state_enum)
        if step.key == "guild":
            return self._decide_guild(step, obs, joined, state_enum)
        if step.key == "free_gift":
            return self._decide_free_gift(step, obs, joined, state_enum)
        return self._decide_generic_claim(step, obs, state_enum)

    def _decide_free_gift(
        self, step: _SubStep, obs: FrameObservation, joined: str, state_enum: ScreenState
    ) -> ActionPlan | None:
        """特惠礼包 → 免费礼包: press each gift's 「免费」 once; never anything with a price.

        The top tab strip scrolls the selected gift to its left edge and only shows 「[VIP]」 /
        「[Rank]」, so gifts are told apart by the content title: after each one the tab just right
        of the selection is opened, moving one further right while that shows a gift already seen.
        """
        if find_box(obs, ("特惠礼包",), roi=(0.0, 0.0, 0.22, 0.09), exact=True) is None:
            return self._navigate_into_route(step, obs, state_enum)
        if step.gift_packs_done:
            return self._decide_daily_diamond(step, obs, state_enum)
        need = _GIFT_NEED_RE.search(joined)
        if step.pending is not None:
            if need is not None:
                step.pending = None
                what = "冒险团等级" if need.group(1) == "冒险团等级" else "VIP"
                step.gift_notes.append(f"{step.gift_key}需要{what}{need.group(2)}")
            elif step.gift_waits < 2:
                step.gift_waits += 1
                return ActionPlan(kind=ActionKind.WAIT, state=state_enum, reason="【特惠礼包免费礼】等领取结果", wait_sec=0.6)
            else:
                self._resolve_pending(step, obs, grace=False)
                if step.dead:
                    step.dead.clear()
                    step.gift_notes.append(f"{step.gift_key}点了「免费」没有反应（多半条件未达到）")
        subs = {k: find_box(obs, (k,), roi=(0.0, 0.10, 0.22, 0.95), exact=True) for k in _GIFT_SUBTABS}
        if subs[_GIFT_SUBTABS[0]] is None:
            tab = find_box(obs, ("免费礼包",), roi=(0.0, 0.10, 0.22, 0.95), exact=True)
            if tab is None and step.gift_up_drags < 2:
                step.gift_up_drags += 1
                return ActionPlan(
                    kind=ActionKind.DRAG,
                    state=state_enum,
                    reason="【特惠礼包免费礼】左侧页签往上翻，找「免费礼包」",
                    target_px=obs.viewport.to_px(0.10, 0.25),
                    drag_to_px=obs.viewport.to_px(0.10, 0.85),
                    target_label="左侧页签列表",
                    wait_sec=1.2,
                )
            if tab is None or step.gift_menu_clicks >= 2:
                step.gift_packs_done = True
                return self._decide_daily_diamond(step, obs, state_enum)
            step.gift_menu_clicks += 1
            return self._click(step, tab, state_enum, "【特惠礼包免费礼】打开左侧「免费礼包」页签", wait_sec=1.2)
        if step.gift_sub < 0:
            step.gift_sub, step.gift_tab, step.gift_tab_open = 0, 1, True
            return self._click(step, subs[_GIFT_SUBTABS[0]], state_enum, "【特惠礼包免费礼】切到「等级免费礼包」", wait_sec=1.2)
        if step.gift_tab_open:
            # A tab (or sub-tab) was just opened: look at the gift it shows.
            step.gift_tab_open = False
            title = find_box(obs, ("免费礼包",), roi=(0.25, 0.25, 0.75, 0.40))
            m = _GIFT_KEY_RE.search(title.text) if title is not None else None
            key = f"「{m.group(1).replace(' ', '') if m else title.text}」" if title is not None else ""
            if not key or key in step.gift_tried:
                step.gift_tab += 1
            else:
                step.gift_tried.append(key)
                step.gift_tab = 1
                free = find_box(obs, ("免费",), roi=(0.30, 0.72, 0.60, 0.84), exact=True)
                if free is not None:  # no 「免费」: already claimed, or priced (never touched)
                    step.gift_key, step.gift_waits = key, 0
                    return self._click(
                        step, free, state_enum, f"【特惠礼包免费礼】{key}点「免费」领取（0 钻石）",
                        confirm=(f"特惠礼包免费礼：领取{key}", f"免费礼包{key}"), wait_sec=0.5,
                    )
        tops = sorted(
            (
                b for b in obs.ocr_boxes
                if 0.11 <= b.norm_y <= 0.15 and b.norm_x >= 0.25 and len(normalize_text(b.text)) >= 2
            ),
            key=lambda b: b.norm_x,
        )
        step.gift_tab_clicks += 1
        if step.gift_tab < len(tops) and step.gift_tab_clicks <= 16:
            step.gift_tab_open = True
            return self._click(
                step, tops[step.gift_tab], state_enum,
                f"【特惠礼包免费礼】打开下一档免费礼（第 {step.gift_tab + 1} 个可见页签）", wait_sec=1.2,
            )
        if step.gift_sub == 0 and subs[_GIFT_SUBTABS[1]] is not None:
            step.gift_sub, step.gift_tab, step.gift_tab_open, step.gift_tab_clicks = 1, 1, True, 0
            return self._click(step, subs[_GIFT_SUBTABS[1]], state_enum, "【特惠礼包免费礼】切到「VIP免费礼包」", wait_sec=1.2)
        step.gift_packs_done = True
        return self._decide_daily_diamond(step, obs, state_enum)

    def _decide_daily_diamond(self, step: _SubStep, obs: FrameObservation, state_enum: ScreenState) -> ActionPlan | None:
        """特惠礼包: the daily free card of each tab in _DAILY_FREE_TABS, one tab after the other."""
        while step.daily_idx < len(_DAILY_FREE_TABS):
            plan = self._decide_daily_free_tab(step, obs, state_enum, *_DAILY_FREE_TABS[step.daily_idx])
            if plan is not None:
                return plan
            step.daily_idx += 1
            step.diamond_clicked, step.diamond_waits = False, 0
            step.diamond_tab_clicks = step.diamond_drags = step.diamond_up_drags = 0
            step.daily_claims = step.daily_top_clicks = 0
        return self._finish_free_gift(step)

    def _decide_daily_free_tab(
        self,
        step: _SubStep,
        obs: FrameObservation,
        state_enum: ScreenState,
        tab_name: str,
        card_word: str,
        what: str,
        top_tab: str = "",
    ) -> ActionPlan | None:
        """One 特惠礼包 tab's free cards (「钻石」→「每日免费钻石」 live 2026-12-12, 「资源」→「每日免费赠礼」
        live 2026-12-14, 「订阅/月卡」 one per owned month card). None once this tab is done."""
        if step.diamond_clicked:
            if step.pending is not None:  # no reward popup seen (it would have recorded the claim)
                if step.diamond_waits < 2:
                    step.diamond_waits += 1
                    return ActionPlan(kind=ActionKind.WAIT, state=state_enum, reason=f"【{what}】等领取结果", wait_sec=0.6)
                self._resolve_pending(step, obs, grace=False)
                if step.dead:
                    step.dead.clear()
                    step.gift_notes.append(f"「{what}」点了「领取」没有反应")
                return None
            # Claimed (the popup recorded it): another owned card may still have its 「领取」.
            step.daily_claims += 1
            step.diamond_clicked, step.diamond_waits = False, 0
            if step.daily_claims >= 4:
                return None
        # The card: header with the card word (y ~0.14 / ~0.27) and, until claimed, the same words
        # mid-card; its foot holds 「领取」 or, once claimed, the countdown to the next one (13:44:23).
        tab_box = find_box(obs, (tab_name,), roi=(0.0, 0.09, 0.20, 0.98), exact=True)
        cards = [b for b in obs.ocr_boxes if card_word in normalize_text(b.text) and b.norm_x >= 0.22]
        if cards and step.diamond_tab_clicks > 0:
            def _under(b: OcrBox) -> bool:
                return any(abs(b.norm_x - c.norm_x) <= 0.08 and 0.02 <= b.norm_y - c.norm_y <= 0.36 for c in cards)

            btn = next((b for b in obs.ocr_boxes if normalize_text(b.text) == "领取" and _under(b)), None)
            if btn is None:
                if step.daily_claims:
                    return None  # the claims are in the report already
                timer = next((b for b in obs.ocr_boxes if _CLOCK_RE.search(b.text) and _under(b)), None)
                left = f"，{_CLOCK_RE.search(timer.text).group(0)} 后可再领" if timer is not None else ""
                locked = [b for b in obs.ocr_boxes if "开放" in normalize_text(b.text) and "购买" in normalize_text(b.text) and _under(b)]
                if timer is None and len(locked) >= len(cards):
                    self._record(step, status="completed", action=f"{what}：没有开通的（{len(locked)} 张都显示「购买…开放」），不用领")
                else:
                    self._record(step, status="completed", action=f"{what}：今天已经领过{left}")
                return None
            step.diamond_clicked = True
            return self._click(
                step, btn, state_enum, f"【{what}】点「领取」（0 钻石，每日一次）",
                confirm=(f"特惠礼包：已领取{what}", what), wait_sec=0.8,
            )
        if top_tab and step.diamond_tab_clicks > 0 and step.daily_top_clicks < 2:
            # The game keeps the last top tab: the cards are on 「月卡免费礼包」, not the 「[订阅]…」 ones.
            top = find_box(obs, (top_tab,), roi=(0.22, 0.08, 1.0, 0.18))
            if top is not None:
                step.daily_top_clicks += 1
                return self._click(step, top, state_enum, f"【{what}】切到上方「{top_tab}」页签", wait_sec=1.2)
        if tab_box is not None and step.diamond_tab_clicks < 2:
            step.diamond_tab_clicks += 1
            return self._click(step, tab_box, state_enum, f"【{what}】打开左侧「{tab_name}」页签", wait_sec=1.5)
        # 订阅/月卡 sits near the top of the list, 钻石 / 资源 low: look the likelier way first.
        up_first = tab_name == "订阅/月卡" and step.diamond_up_drags < 2
        if tab_box is None and step.diamond_drags < 3 and not up_first:
            step.diamond_drags += 1
            return ActionPlan(
                kind=ActionKind.DRAG,
                state=state_enum,
                reason=f"【{what}】左侧页签往下翻，找「{tab_name}」",
                target_px=obs.viewport.to_px(0.10, 0.85),
                drag_to_px=obs.viewport.to_px(0.10, 0.30),
                target_label="左侧页签列表",
                wait_sec=1.2,
            )
        if tab_box is None and step.diamond_up_drags < 2:  # 资源 sits above 钻石: maybe scrolled past
            step.diamond_up_drags += 1
            return ActionPlan(
                kind=ActionKind.DRAG,
                state=state_enum,
                reason=f"【{what}】左侧页签往上翻，找「{tab_name}」",
                target_px=obs.viewport.to_px(0.10, 0.30),
                drag_to_px=obs.viewport.to_px(0.10, 0.60),
                target_label="左侧页签列表",
                wait_sec=1.2,
            )
        step.gift_notes.append(f"没找到「{tab_name}」页签里的「{card_word}」")
        return None

    def _finish_free_gift(self, step: _SubStep) -> None:
        if step.gift_notes:
            self._record(step, status="skipped", skip_reason="特惠礼包免费礼：" + "；".join(step.gift_notes))
        elif not step.reported:
            self._record(step, status="completed", action="特惠礼包免费礼：没有可以免费领取的礼包")
        return None

    def _decide_banquet(
        self, step: _SubStep, obs: FrameObservation, joined: str, state_enum: ScreenState
    ) -> ActionPlan | None:
        on_page = find_box(obs, ("宴席",), roi=(0.0, 0.0, 0.15, 0.09), exact=True) is not None
        in_banquet = on_page or any(
            k in joined for k in ("开动", "免费开动", "已完成当前宴席", "下次宴席", "下次开动", "非宴席时间", "一键邀请")
        )
        if not in_banquet:
            return self._navigate_into_route(step, obs, state_enum)
        if step.claimed:
            return None  # meal eaten (reward popup already dismissed)

        if any(k in joined for k in ("已完成当前宴席", "非宴席时间", "下次宴席开启时间", "下次开动")):
            if not step.claimed:
                self._record(
                    step,
                    status="completed",
                    action="检查宴席状态：本时段宴席已享用或处于候餐时段",
                )
            return None

        allow_invite = self.config.daily.banquet_idle.allow_banquet_diamond_invite
        cost = banquet_paid_cost(obs)
        # Inviting (live 2026-12-17): the four 「+」 seats beside our avatar open the 「选择好友」
        # panel; its 「一键邀请」 seats the four closest friends at once; then 「31 开动」. The
        # diamonds go on 开动, with no confirmation dialog.
        if allow_invite and not step.invited_banquet and "错过开动时间" not in joined:
            inv_btn = find_box(obs, ("一键邀请",))
            if inv_btn is not None:
                step.invited_banquet = True
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=state_enum,
                    reason="【宴席】按设定邀请好友：点「一键邀请」，把 4 个空位坐满（开动时花 7~31 钻，多得最多 48 体力）",
                    target_px=inv_btn.bbox.center,
                    target_label=inv_btn.text,
                    matched_box=inv_btn,
                    allow_banquet_invite=True,
                    wait_sec=1.2,
                )
            free = find_box(obs, ("免费开动",))
            if free is not None and step.invite_slot_clicks < 2:
                step.invite_slot_clicks += 1
                # The seats sit under the meal being served: the left plate for 06:10~13:59
                # (button x 0.377, seat 0.241), the right one for 14:00~06:00 (button 0.767).
                # Live 2026-12-17 14:41: the fixed left spot did nothing at the second meal.
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=state_enum,
                    reason="【宴席】按设定邀请好友：点头像左边的「+」空位，打开「选择好友」",
                    target_px=obs.viewport.to_px(free.norm_x - 0.136, free.norm_y + 0.119),
                    target_label="邀请好友空位",
                    allow_banquet_invite=True,
                    wait_sec=1.5,
                )

        eat_btn = find_box(obs, ("免费开动", "我要开动了", "开动", "进行宴席"))
        if eat_btn is not None:
            paid = cost is not None and "免费" not in normalize_text(eat_btn.text)
            # 5 diners (4 friends) is the most there is: 31 diamonds (ExtraEnergyData).
            if paid and (not allow_invite or cost > 31):
                why = "没开「宴席花钻邀请好友」开关" if not allow_invite else "比坐满 5 人的 31 钻还多，不对劲"
                step.claimed = True
                self._record(step, status="skipped", skip_reason=f"宴席已选了好友，开动要花 {cost} 钻（{why}），没点")
                return None
            m = re.search(r"可获得体力\s*(\d+)", joined)
            gain = f"+{m.group(1)} 体力" if m else "体力"
            step.claimed = True
            missed = ""
            if allow_invite and not paid:
                missed = (
                    "；点了一键邀请，但没有好友坐上来" if step.invited_banquet
                    else f"；点了 {step.invite_slot_clicks} 次「+」空位没打开好友面板，没邀请成"
                )
            self._record(
                step,
                status="completed",
                action=(
                    f"邀请好友一起开动宴席（花 {cost} 钻，{gain}）" if paid else f"免费单人享用宴席（0 钻，{gain}{missed}）"
                ),
                reward="宴席体力补给",
            )
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason=f"【宴席】点击「{eat_btn.text}」领取宴席体力" + (f"（花 {cost} 钻）" if paid else ""),
                target_px=eat_btn.bbox.center,
                target_label=eat_btn.text,
                matched_box=eat_btn,
                allow_banquet_invite=paid,
                wait_sec=1.4,
            )
        # The friend panel opens on the right and may cover the second meal's button (that plate is
        # on the right too): close it, the seated friends stay.
        if step.invited_banquet and "选择好友" in joined and step.banquet_panel_closes < 2:
            step.banquet_panel_closes += 1
            close = find_box(obs, ("×",), roi=(0.90, 0.05, 1.0, 0.20), exact=True)
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason="【宴席】好友面板挡住了「开动」，先点右上角 × 关掉面板（已坐上的好友不会走）",
                target_px=close.bbox.center if close is not None else obs.viewport.to_px(0.977, 0.119),
                target_label="关闭",
                allow_on_promo_dismiss=True,
                wait_sec=1.2,
            )
        if step.banquet_looks < 3:
            # The page fills in over ~2 s (live 2026-12-12 14:42: the first frame had no plates or
            # button, the meal was reported as eaten while 「免费开动」 was open).
            step.banquet_looks += 1
            return ActionPlan(kind=ActionKind.WAIT, state=state_enum, reason="【宴席】页面还在加载，再看一次", wait_sec=0.8)
        self._record(step, status="completed", action="检查宴席：本时段已吃过或未到开饭时间（页面没有「免费开动」）")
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
            self._record(
                step,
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
        self._record(step, status="completed", action="检查锻炼草人：当前暂无可领经验")
        return None

    def _decide_grandline_supply(
        self, step: _SubStep, obs: FrameObservation, joined: str, state_enum: ScreenState
    ) -> ActionPlan | None:
        on_map = find_box(obs, ("辉煌航迹",), roi=(0.0, 0.0, 0.18, 0.09), exact=True) is not None
        if not on_map and "搜集物资" not in joined:
            return self._navigate_into_route(step, obs, state_enum)
        if self._resolve_pending(step, obs):
            return self._wait_claim(state_enum)
        if step.claimed:
            return None
        # Locked ship: tapping it shows e.g. `通关初始试炼第42关之后解锁` (live 2026-12-11).
        lock = next((b for b in obs.ocr_boxes if "解锁" in b.text), None)
        if lock is not None:
            self._record(step, status="skipped", skip_reason=f"{step.title}：尚未解锁（游戏提示：{lock.text}）")
            return None
        claim_btn = find_box(obs, ("一键领取", "领取"), roi=(0.20, 0.45, 0.80, 0.92), exact=True)
        if claim_btn is not None and step.sub_tab_idx >= 1 and not self._is_dead(step, claim_btn):
            return self._click(
                step,
                claim_btn,
                state_enum,
                "【辉煌航迹】点击领取船舱累积挂机物资",
                confirm=("已领取辉煌航迹船舱「搜集物资」挂机产出", "辉煌航迹搜集物资奖励"),
            )
        if step.sub_tab_idx == 0:
            step.sub_tab_idx = 1
            supply_btn = find_box(obs, ("搜集物资",))
            if supply_btn is not None:
                return self._click(step, supply_btn, state_enum, "【辉煌航迹】打开「搜集物资」船舱面板")
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason="【辉煌航迹】点击左下角搜集物资船",
                target_px=obs.viewport.to_px(*_GRANDLINE_SHIP),
                target_label="搜集物资船",
                wait_sec=0.6,  # the lock hint is a short toast
            )
        if step.sub_tab_idx < 3:
            step.sub_tab_idx += 1
            return ActionPlan(kind=ActionKind.WAIT, state=state_enum, reason="【辉煌航迹】等待船舱面板", wait_sec=0.8)
        self._record(step, status="partial", skip_reason=f"{step.title}：打开船舱后没找到领取按钮，未领取")
        return None

    def _decide_top_pvp_orb(
        self, step: _SubStep, obs: FrameObservation, joined: str, state_enum: ScreenState
    ) -> ActionPlan | None:
        title = next(
            (t for t in ("竞技", "荣耀之巅") if find_box(obs, (t,), roi=(0.0, 0.0, 0.18, 0.09), exact=True)),
            None,
        )
        if title is None:
            return self._navigate_into_route(step, obs, state_enum)
        if title == "竞技":
            entry = find_box(obs, ("荣耀之巅",), roi=(0.15, 0.10, 1.0, 0.95), exact=True)
            if entry is None:
                self._record(step, status="partial", skip_reason=f"{step.title}：竞技页上没找到「荣耀之巅」")
                return None
            lock = next(
                (b for b in obs.ocr_boxes if _LEVEL_LOCK_RE.search(b.text) and abs(b.norm_y - entry.norm_y) < 0.12),
                None,
            )
            if lock is not None:
                self._record(step, status="skipped", skip_reason=f"{step.title}：荣耀之巅{lock.text}，账号未到等级")
                return None
            if step.sub_tab_idx == 0:
                step.sub_tab_idx = 1
                return self._click(step, entry, state_enum, "【荣耀之巅】进入荣耀之巅", wait_sec=1.5)
            return ActionPlan(kind=ActionKind.WAIT, state=state_enum, reason="【荣耀之巅】等待页面", wait_sec=1.0)
        if self._resolve_pending(step, obs):
            return self._wait_claim(state_enum)
        if step.claimed:
            return None
        claim_btn = find_box(obs, ("一键领取", "领取奖励", "领取"), roi=(0.05, 0.25, 0.95, 0.92), exact=True)
        if claim_btn is not None and not self._is_dead(step, claim_btn):
            return self._click(
                step,
                claim_btn,
                state_enum,
                "【荣耀之巅】点击领取挂机累积宝珠宝箱（不消耗挑战次数）",
                confirm=("已领取荣耀之巅挂机宝珠宝箱", "荣耀斗士宝珠"),
            )
        self._record(step, status="completed", action="检查荣耀之巅：当前没有可领的挂机宝珠")
        return None

    def _decide_missions(
        self, step: _SubStep, obs: FrameObservation, joined: str, state_enum: ScreenState
    ) -> ActionPlan | None:
        """`任务` page: claim each finished row on every tab in `step.tabs`, verifying each claim."""
        title = find_box(obs, ("任务",), roi=(0.0, 0.0, 0.15, 0.09), exact=True)
        tab_boxes = {t: find_box(obs, (t,), roi=(0.0, 0.08, 0.32, 0.95), exact=True) for t in _MISSION_TABS}
        if title is None or not any(tab_boxes.values()):
            return self._navigate_into_route(step, obs, state_enum)
        if self._resolve_pending(step, obs):
            return self._wait_claim(state_enum)

        if step.tab_popup:
            # live 2026-12-12: 主线 was clicked, the account levelled up, and after closing the
            # 「Congratulations」 popup the page showed 每日 - 主线 was then counted as checked and its
            # new 「冒险团等级达到29级」 row (100 diamonds) was left behind.
            step.tab_popup = False
            again = find_box(obs, (step.cur_tab,), roi=(0.0, 0.08, 0.32, 0.95), exact=True)
            if again is not None and step.cur_tab not in step.done_tabs and step.tab_reclicks < 2:
                step.tab_reclicks += 1
                step.tab_claims = 0
                return self._click(
                    step, again, state_enum, f"【任务领奖】弹窗打断了切换，重新点开「{step.cur_tab}」", wait_sec=1.0
                )

        if step.tab_sig is not None:
            # live 2026-12-15: 每周 was clicked, the next frame still showed 每日's list, and 每周
            # was counted as checked with its rewards left. Wait until the list changes.
            if step.tab_sig and self._mission_list_sig(obs) == step.tab_sig:
                if step.tab_waits < 2:
                    step.tab_waits += 1
                    return ActionPlan(
                        kind=ActionKind.WAIT,
                        state=state_enum,
                        reason=f"【任务领奖】「{step.cur_tab}」页还没切过来，再看一次",
                        wait_sec=1.0,
                    )
                # Live 2026-12-15: the 公会 click went to a reward popup closing over it; the
                # page stayed on 每周 for three frames. Click the tab once more.
                again = find_box(obs, (step.cur_tab,), roi=(0.0, 0.08, 0.32, 0.95), exact=True)
                if again is not None and not step.tab_sig_reclicked:
                    step.tab_sig_reclicked = True
                    step.tab_waits = 0
                    return self._click(
                        step, again, state_enum, f"【任务领奖】「{step.cur_tab}」没切过来，再点一次", wait_sec=1.0
                    )
            step.tab_sig = None

        if step.cur_tab and step.cur_tab not in step.done_tabs:
            buttons = [
                b
                for b in obs.ocr_boxes
                if normalize_text(b.text) in ("领取", "一键领取")
                and 0.75 <= b.norm_x <= 1.0
                and 0.15 <= b.norm_y <= 0.95
                and obs.button_lit(b)  # grey 领取 = not claimable yet (前置任务 / unfinished)
                and not self._is_dead(step, b)
                and not self._row_unfinished(obs, b)
            ]
            if buttons and step.tab_claims < 12:
                btn = min(buttons, key=lambda b: b.norm_y)
                step.tab_claims += 1
                tab = step.cur_tab
                return self._click(
                    step,
                    btn,
                    state_enum,
                    f"【任务领奖】在「{tab}」页点击「{btn.text}」",
                    confirm=(f"已领取「{tab}」任务奖励", f"{tab}任务奖励"),
                )
            # Activity chests above the list (1/3/5/7/9 points) carry the same orange badge when
            # ready; one click opens every ready chest (live 2026-12-12: never clicked before,
            # 15000 gold and materials a day left behind). The badge row is y 0.07-0.105: a
            # decoration at y 0.115 also reads as a badge and stays after the claim.
            chests = obs.badges_in(0.38, 0.07, 0.85, 0.105) if step.cur_tab in ("每日", "每周") else []
            if chests and step.chest_clicks < 3:
                step.chest_clicks += 1
                bx, by = min(chests)
                if step.chest_clicks == 1:
                    step.claimed = True
                    self._record(
                        step,
                        status="completed",
                        action=f"已领取「{step.cur_tab}」任务活跃度宝箱",
                        reward=f"{step.cur_tab}活跃度宝箱",
                    )
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=state_enum,
                    reason=f"【任务领奖】「{step.cur_tab}」活跃度宝箱亮着角标，点击领取",
                    target_px=obs.viewport.to_px(bx - 0.018, by + 0.037),
                    target_label="活跃度宝箱",
                    wait_sec=1.5,
                )
            if step.cur_tab not in step.done_tabs:
                step.done_tabs.append(step.cur_tab)

        # Labels with the orange badge hold claimable rows, including 主线's sub-pages
        # (live 2026-12-11: 知己知彼 had a 100-diamond row the bot never opened). 征途指引 unfolds
        # nine sub-pages that push 每周 / 公会 / 主线 off-screen (live 2026-12-15: opened first
        # because its badge was higher up, and 每周 was then never found): it goes last.
        badged = [lab for lab in self._badged_left_labels(obs) if lab.text not in step.done_tabs]
        journey = [lab for lab in badged if normalize_text(lab.text).startswith("征途指引")]
        for lab in [lab for lab in badged if lab not in journey]:
            if step.extra_tabs < 8:
                step.extra_tabs += 1
                return self._open_mission_tab(step, lab, obs, state_enum, f"「{lab.text}」有可领奖励角标，点开检查")

        for tab in step.tabs:
            box = tab_boxes.get(tab)
            if tab not in step.done_tabs and box is not None:
                return self._open_mission_tab(step, box, obs, state_enum, f"切换到「{tab}」页签检查可领奖励")

        for lab in journey:
            if step.extra_tabs < 8:
                step.extra_tabs += 1
                return self._open_mission_tab(step, lab, obs, state_enum, f"「{lab.text}」有可领奖励角标，点开检查")

        missing = [t for t in step.tabs if t not in step.done_tabs]
        if missing and step.collapse_tries < 2:
            # A tab may sit below an unfolded sub-page list: click a top tab to fold it, look again.
            top = tab_boxes.get("每日") or tab_boxes.get("每周")
            if top is not None:
                step.collapse_tries += 1
                step.cur_tab = top.text
                return self._click(
                    step, top, state_enum, f"【任务领奖】收起展开的子页，再找「{'、'.join(missing)}」", wait_sec=1.0
                )
        if missing:
            self._record(
                step,
                status="partial",
                skip_reason=f"{step.title}：任务页上没找到「{'、'.join(missing)}」页签，未检查",
            )
        elif not step.claimed:
            self._record(
                step,
                status="completed",
                action=f"检查任务页「{'、'.join(step.tabs)}」：没有可领取的任务奖励",
            )
        return None

    @staticmethod
    def _mission_list_sig(obs: FrameObservation) -> tuple[str, ...]:
        """The 任务 page's right-hand list, without numbers (timers and counters tick on)."""
        return tuple(
            normalize_text(b.text)
            for b in obs.ocr_boxes
            if b.norm_x >= 0.30 and 0.15 <= b.norm_y <= 0.95 and not any(c.isdigit() for c in b.text)
        )

    def _open_mission_tab(
        self, step: _SubStep, box: OcrBox, obs: FrameObservation, state_enum: ScreenState, why: str
    ) -> ActionPlan:
        # The page opens on 每日: the first tab clicked may already be showing, nothing to wait for.
        step.tab_sig = self._mission_list_sig(obs) if step.cur_tab else None
        step.tab_waits = 0
        step.tab_sig_reclicked = False
        step.cur_tab = box.text
        step.tab_claims = 0
        return self._click(step, box, state_enum, f"【任务领奖】{why}", wait_sec=1.0)

    def _decide_mail(
        self, step: _SubStep, obs: FrameObservation, joined: str, state_enum: ScreenState
    ) -> ActionPlan | None:
        title = find_box(obs, ("信箱",), roi=(0.35, 0.03, 0.65, 0.18), exact=True)
        in_mail = (title is not None or "一键领取最多" in joined) and not is_on_main_lobby(obs)
        if not in_mail:
            return self._navigate_into_route(step, obs, state_enum)
        # Unclaimed mails show their own `领取` button (claimed ones show `已领取`).
        rows = [b for b in obs.ocr_boxes if normalize_text(b.text) == "领取" and b.norm_x >= 0.75 and 0.10 <= b.norm_y <= 0.90]
        # The real button, not the hint text `一键领取最多只能领取30封…` left of it. OCR also reads
        # it as "键领取" (live 2026-12-12), so match the tail and fall back to its measured spot.
        btn = next(
            (
                b for b in obs.ocr_boxes
                if normalize_text(b.text) in ("一键领取", "键领取") and b.norm_x >= 0.75 and b.norm_y >= 0.88
            ),
            None,
        )
        unread = next(
            (
                int(b.text) for b in obs.ocr_boxes
                if b.text.strip().isdigit() and 0.10 <= b.norm_x <= 0.25 and b.norm_y >= 0.90
            ),
            None,
        )
        if step.tab_claims == 0:
            if not rows:
                self._record(step, status="completed", action="检查信箱：没有未领取的奖励邮件")
                return None
            step.sub_tab_idx = unread if unread is not None else len(rows)
        if rows and step.mail_oneclick < 2:
            # 一键领取 first (claims up to 30, also the mails below the fold).
            step.mail_oneclick += 1
            step.tab_claims += 1
            if btn is not None:
                return self._click(step, btn, state_enum, f"【信箱】点击「一键领取」领取未领邮件（{len(rows)} 封可见）", wait_sec=1.6)
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason=f"【信箱】点击右下角「一键领取」（按实测位置）领取未领邮件（{len(rows)} 封可见）",
                target_px=obs.viewport.to_px(0.864, 0.941),
                target_label="一键领取",
                wait_sec=1.6,
            )
        if rows and step.tab_claims < 12:
            # One-click left some: claim them one by one, topmost first.
            step.tab_claims += 1
            row = min(rows, key=lambda b: b.norm_y)
            return self._click(step, row, state_enum, f"【信箱】一键领取后还剩 {len(rows)} 封，逐封点「领取」", wait_sec=1.6)
        if rows:
            self._record(
                step,
                status="partial",
                skip_reason=(
                    f"{step.title}：点了 {step.mail_oneclick} 次「一键领取」和 "
                    f"{step.tab_claims - step.mail_oneclick} 次单封「领取」后仍有 {len(rows)} 封邮件未领"
                ),
            )
        else:
            step.claimed = True
            self._record(
                step,
                status="completed",
                action=f"已一键领取信箱奖励邮件（{step.sub_tab_idx} 封）",
                reward="信箱附件奖励",
            )
        return None

    def _decide_welfare(
        self, step: _SubStep, obs: FrameObservation, joined: str, state_enum: ScreenState
    ) -> ActionPlan | None:
        """Visit every 福利 tab with a lit badge and claim its next reward cell.

        Cells are icons without text: the badge says something is ready, the first cell not
        stamped `GET` is the one; a claim only counts once the reward popup shows (handled in
        `decide`). No popup -> report and leave the tab, never click further cells blindly.
        """
        tab_boxes = {
            normalize_text(b.text): b
            for b in obs.ocr_boxes
            if b.norm_x < 0.20 and b.norm_y > 0.09 and normalize_text(b.text) in {normalize_text(t) for t in WELFARE_TABS}
        }
        title = find_box(obs, WELFARE_TABS, roi=(0.0, 0.0, 0.22, 0.09), exact=True)
        if title is None or len(tab_boxes) < 3:
            return self._navigate_into_route(step, obs, state_enum)
        shown = next(t for t in WELFARE_TABS if normalize_text(t) == normalize_text(title.text))

        if step.pending is not None:
            step.wait_ticks += 1
            if step.wait_ticks <= 2:
                return ActionPlan(
                    kind=ActionKind.WAIT, state=state_enum, reason=f"【福利】等待「{step.cur_tab}」领取结果...", wait_sec=1.0
                )
            label = step.pending[0]
            step.pending = None
            if step.cell_alts:
                nx, ny, what = step.cell_alts.pop(0)
                step.wait_ticks = 0
                step.pending = (what, nx, ny, f"领取福利「{step.cur_tab}」{what}奖励", f"福利「{step.cur_tab}」奖励")
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=state_enum,
                    reason=f"【福利】「{step.cur_tab}」{what}这一格点了没反应，换同一格的另一处再点",
                    target_px=obs.viewport.to_px(nx, ny),
                    target_label=f"{step.cur_tab}{what}",
                    wait_sec=1.5,
                )
            self._record(
                step,
                status="partial",
                skip_reason=f"福利「{step.cur_tab}」：点了{label}的奖励格但没有弹出获得奖励，已离开该页签（未重复点击）",
            )
            step.done_tabs.append(step.cur_tab)
            step.cur_tab = ""

        if step.cur_tab and step.cur_tab == shown and step.cur_tab not in obs.welfare_badges:
            step.done_tabs.append(step.cur_tab)  # badge gone: everything there is claimed
            step.cur_tab = ""

        while not step.cur_tab:
            nxt = next((t for t in obs.welfare_badges if t not in step.done_tabs), None)
            if nxt is None:
                if not step.reported:
                    self._record(
                        step,
                        status="completed",
                        action="检查福利页：没有亮角标的页签（签到、登入等奖励今天都已领过）",
                    )
                return None
            if nxt not in _WELFARE_AUTO_TABS:
                step.done_tabs.append(nxt)
                self._record(
                    step,
                    status="partial",
                    skip_reason=f"福利「{nxt}」亮着角标，但{_WELFARE_OTHER_TABS.get(nxt, '这个页签还不能自动领取')}，未点击",
                )
                continue
            step.cur_tab, step.sub_tab_idx, step.tab_claims = nxt, 0, 0

        if shown != step.cur_tab:
            step.sub_tab_idx += 1
            box = tab_boxes.get(normalize_text(step.cur_tab))
            if box is None or step.sub_tab_idx > 3:
                self._record(step, status="partial", skip_reason=f"福利「{step.cur_tab}」：切换不到这个页签，未领取")
                step.done_tabs.append(step.cur_tab)
                step.cur_tab = ""
                return self._decide_welfare(step, obs, joined, state_enum)
            # The tab's hit area sits a little above its label (clicking 期间登入奖励 dead centre misses).
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason=f"【福利】「{step.cur_tab}」亮着可领取角标，切换到该页签",
                target_px=obs.viewport.to_px(box.norm_x, box.norm_y - 0.025),
                target_label=step.cur_tab,
                wait_sec=1.3,
            )

        cells = _welfare_cells(step.cur_tab, obs) if step.tab_claims < 8 else []
        cell = cells[0] if cells else None
        step.cell_alts = cells[1:]
        if cell is None:
            self._record(
                step,
                status="partial",
                skip_reason=f"福利「{step.cur_tab}」亮着角标，但没认出可领取的奖励格，未点击",
            )
            step.done_tabs.append(step.cur_tab)
            step.cur_tab = ""
            return self._decide_welfare(step, obs, joined, state_enum)
        nx, ny, what = cell
        step.tab_claims += 1
        step.wait_ticks = 0
        step.pending = (what, nx, ny, f"领取福利「{step.cur_tab}」{what}奖励", f"福利「{step.cur_tab}」奖励")
        return ActionPlan(
            kind=ActionKind.CLICK,
            state=state_enum,
            reason=f"【福利】「{step.cur_tab}」点击{what}的奖励格领取",
            target_px=obs.viewport.to_px(nx, ny),
            target_label=f"{step.cur_tab}{what}",
            wait_sec=1.5,
        )

    def _decide_friends(
        self, step: _SubStep, obs: FrameObservation, joined: str, state_enum: ScreenState
    ) -> ActionPlan | None:
        title = find_box(obs, ("好友",), roi=(0.0, 0.0, 0.15, 0.09), exact=True)
        if title is None or "好友列表" not in joined:
            return self._navigate_into_route(step, obs, state_enum)
        if any(_ZERO_FRIENDS_RE.search(b.text) for b in obs.ocr_boxes):
            self._record(step, status="skipped", skip_reason=f"{step.title}：好友列表为空（0 位好友），没有可收送的礼物")
            return None
        # OCR often drops the 一 (live 2026-12-15: 「键领取」, so 一键领取 was never pressed).
        for idx, labels in enumerate((("一键领取", "键领取"), ("一键赠送", "键赠送"))):
            if step.sub_tab_idx != idx:
                continue
            step.sub_tab_idx += 1
            label = labels[0]
            btn = find_box(obs, labels, roi=(0.60, 0.85, 1.0, 1.0), exact=True)
            if btn is not None:
                step.claimed = True
                return self._click(step, btn, state_enum, f"【好友】点击「{label}」", wait_sec=1.0)
        # A press right after the gift popups close can be lost (live 2026-12-15: 一键赠送 did
        # nothing, one friend kept 「赠送」). A row still showing 「领取」 / 「赠送」 (done rows read
        # 已领取 / 已赠送) gets its one-touch button again.
        if step.claimed and step.friend_retries < 2:
            for row_label, labels in (("领取", ("一键领取", "键领取")), ("赠送", ("一键赠送", "键赠送"))):
                rows = [
                    b for b in obs.ocr_boxes
                    if normalize_text(b.text) == row_label and b.norm_x >= 0.78 and 0.15 <= b.norm_y <= 0.85
                ]
                btn = find_box(obs, labels, roi=(0.60, 0.85, 1.0, 1.0), exact=True)
                if rows and btn is not None:
                    step.friend_retries += 1
                    return self._click(
                        step, btn, state_enum, f"【好友】还有好友显示「{row_label}」，再点一次「{labels[0]}」", wait_sec=1.0
                    )
        if step.claimed:
            self._record(
                step,
                status="completed",
                action="已点击好友「一键领取」「一键赠送」（按钮为灰色时表示今天没有可收送的）",
                reward="友情点/好友体力",
            )
        return None

    @staticmethod
    def _best_bingo_cell(obs: FrameObservation):
        """The unsigned 6x6 bingo cell whose row/column/diagonal is closest to complete.

        Unsigned cells show their number (1..36, row by row); signed ones show a portrait. A
        number OCR missed only makes a line look fuller than it is: the click still lands on a
        number that was read, so the worst case is a less useful cell, never a wrong target.
        """
        cells = {}
        for b in obs.ocr_boxes:
            t = b.text.strip()
            if t.isdigit() and 1 <= int(t) <= 36 and 0.34 <= b.norm_x <= 0.68 and 0.22 <= b.norm_y <= 0.80:
                cells.setdefault(int(t), b)
        if not cells:
            return None
        signed = set(range(1, 37)) - set(cells)

        def lines(n: int) -> list[set[int]]:
            r, c = divmod(n - 1, 6)
            out = [{r * 6 + k + 1 for k in range(6)}, {k * 6 + c + 1 for k in range(6)}]
            if r == c:
                out.append({k * 7 + 1 for k in range(6)})
            if r + c == 5:
                out.append({k * 5 + 6 for k in range(6)})
            return out

        best = max(sorted(cells), key=lambda n: max(len(line & signed) for line in lines(n)))
        return cells[best]

    def _decide_guild_contrib_popup(
        self, step: _SubStep, obs: FrameObservation, state_enum: ScreenState
    ) -> ActionPlan:
        """`贡献奖励` popup: click a badged chest (one click opens all ready ones), then close it."""
        chests = obs.badges_in(0.33, 0.44, 0.78, 0.53) + [
            (x, y) for x, y in obs.large_reward_badges if 0.33 <= x <= 0.78 and 0.44 <= y <= 0.53
        ]
        if chests and step.chest_clicks < 3:
            step.chest_clicks += 1
            if step.chest_clicks == 1:
                step.claimed = True
                self._record(step, status="completed", action="已领取公会贡献奖励宝箱", reward="公会贡献奖励宝箱")
            bx, by = min(chests)
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason="【公会贡献奖励】宝箱亮着角标，点击领取",
                target_px=obs.viewport.to_px(bx - 0.02, by + 0.035),
                target_label="贡献奖励宝箱",
                wait_sec=1.5,
            )
        step.sub_tab_idx += 1  # done with 贡献奖励: close the popup (measured ×)
        if step.chest_clicks == 0:
            self._record(step, status="completed", action="检查公会贡献奖励：没有可领的宝箱")
        return ActionPlan(
            kind=ActionKind.CLICK,
            state=state_enum,
            reason="【公会贡献奖励】关闭弹窗（右上角 ×）",
            target_px=obs.viewport.to_px(0.727, 0.270),
            target_label="关闭",
            allow_on_promo_dismiss=True,
            wait_sec=1.0,
        )

    def _decide_guild(
        self, step: _SubStep, obs: FrameObservation, joined: str, state_enum: ScreenState
    ) -> ActionPlan | None:
        """Guild: 签到 (bingo page) -> 初级捐献 (公会大厅, 5000 gold) -> 公会挖矿 (collect, then 一键挖矿)."""
        acfg = self.config.daily.awards
        phases = [
            name
            for name, on in (
                ("signin", acfg.claim_guild_signin),
                ("donate", acfg.claim_guild_gold_donate),
                # 公会大厅 → 贡献奖励: chests for the guild's daily contribution (free; live
                # 2026-12-12 four chests were left unclaimed).
                ("contrib", acfg.claim_guild_gold_donate),  # same page as the donation
                ("mining", acfg.claim_guild_mining),
                ("team", acfg.claim_guild_team_mining),  # 团队 tab of the same page
            )
            if on
        ]
        top_left = {
            name: find_box(obs, (name,), roi=(0.0, 0.0, 0.22, 0.09), exact=True)
            for name in ("公会", "公会签到", "公会大厅", "公会挖矿")
        }
        page = next((name for name, box in top_left.items() if box is not None), None)
        if page is None and "连线" in joined and find_box(obs, ("公会签到",), roi=(0.40, 0.14, 0.62, 0.26), exact=True):
            # The sign-in board also opens as a popup without the top bar (× at the top right;
            # live 2026-12-12: not recognised, the step waited 27 frames and gave up).
            page = "公会签到"
        if (
            page is None
            and step.sub_tab_idx < len(phases)
            and phases[step.sub_tab_idx] == "signin"
            and "是否要进行签到" in joined
        ):
            # Free sign-in confirmation after picking a bingo cell (no currency on this dialog;
            # the guard still refuses 确认 if any spend word shows).
            ok = find_box(obs, ("确认", "确定"), roi=(0.40, 0.55, 0.75, 0.80), exact=True)
            if ok is not None:
                step.signed = True
                step.claimed = True
                self._record(step, status="completed", action="已完成公会每日签到（点选宾果格子）", reward="公会签到奖励")
                return self._click(step, ok, state_enum, "【公会签到】确认签到")
        if (
            step.sub_tab_idx < len(phases)
            and phases[step.sub_tab_idx] == "contrib"
            and "公会今日贡献值" in joined
            and find_box(obs, ("贡献奖励",), roi=(0.40, 0.20, 0.62, 0.32), exact=True) is not None
        ):
            return self._decide_guild_contrib_popup(step, obs, state_enum)
        if (
            step.sub_tab_idx < len(phases)
            and phases[step.sub_tab_idx] == "team"
            and top_left["公会挖矿"] is None
            and (
                "上阵额外奖励" in joined
                or "玩家资讯" in joined
                or find_box(obs, ("发布",), roi=(0.40, 0.74, 0.60, 0.84), exact=True) is not None
                # The frame right after a slot click: the popup is still up even if OCR
                # missed both marks (live 2026-12-12: navigation clicked the home corner).
                or step.team_pending is not None
            )
        ):
            return self._decide_team_mining_popup(step, obs, joined, state_enum)
        if page is None:
            return self._navigate_into_route(step, obs, state_enum)
        if step.sub_tab_idx >= len(phases):
            return None
        phase = phases[step.sub_tab_idx]
        want_page = {"signin": "公会签到", "donate": "公会大厅", "contrib": "公会大厅", "mining": "公会挖矿", "team": "公会挖矿"}[phase]

        if page != want_page:
            if page == "公会":
                entry = find_box(obs, (want_page,), roi=(0.10, 0.10, 1.0, 0.95), exact=True)
                if entry is not None:
                    return self._click(step, entry, state_enum, f"【公会】进入「{want_page}」", wait_sec=1.5)
                self._record(step, status="partial", skip_reason=f"公会：主页上没找到「{want_page}」入口")
                step.sub_tab_idx += 1
                return self._decide_guild(step, obs, joined, state_enum)
            if page == "公会签到" and top_left["公会签到"] is None:
                # Popup board: no back arrow, only the × at the top right (measured).
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=state_enum,
                    reason="【公会】关闭签到弹窗（右上角 ×）回到公会主页",
                    target_px=obs.viewport.to_px(0.968, 0.059),
                    target_label="关闭",
                    allow_on_promo_dismiss=True,
                    wait_sec=1.2,
                )
            return self._back_arrow(obs, state_enum, f"【公会】从「{page}」返回公会主页")

        if phase == "signin":
            if step.pending is not None and step.pending[0] == "连线奖励":
                # No reward popup came: the claim counts only if that badge went away.
                _, px, py, action, reward = step.pending
                step.pending = None
                if not obs.badges_in(px - 0.02, py - 0.02, px + 0.02, py + 0.02):
                    step.claimed = True
                    self._record(step, status="completed", action=action, reward=reward)
            if not step.signed and ("请点选格子签到" in joined or "尚未签到" in joined) and step.cell_clicks < 3:
                cell = self._best_bingo_cell(obs)
                if cell is not None:
                    step.cell_clicks += 1
                    return self._click(
                        step, cell, state_enum, f"【公会签到】今天还没签到，点选宾果格子「{cell.text}」签到"
                    )
            if "签到完成" not in joined and not step.signed:
                btn = find_box(obs, ("签到",), roi=(0.70, 0.70, 1.0, 0.90), exact=True)
                if btn is not None:
                    step.signed = True
                    step.claimed = True
                    self._record(step, status="completed", action="已点击公会每日签到", reward="公会签到与宾果奖励")
                    return self._click(step, btn, state_enum, "【公会】点击每日免费「签到」")
            # Bingo line rewards (left column) carry the orange badge once the guild has
            # completed the line (live 2026-12-11: four lines left unclaimed).
            for bx, by in sorted(obs.badges_in(0.20, 0.05, 0.34, 0.80), key=lambda p: p[1]):
                if len(step.bingo_clicked) >= 8:
                    break
                # Keyed by the row's 「N条连线」: claimed lines move to the bottom, so the next one
                # takes the clicked badge's place (live 2026-12-12: 3条/4条 left with their badges).
                label = next(
                    (
                        b for b in obs.ocr_boxes
                        if b.norm_x <= 0.22 and abs(b.norm_y - (by + 0.03)) <= 0.05 and "条连线" in b.text
                    ),
                    None,
                )
                key = normalize_text(label.text) if label is not None else f"{bx:.2f},{by:.2f}"
                if key in step.bingo_clicked:
                    continue
                step.bingo_clicked.append(key)
                step.pending = ("连线奖励", bx, by, "已领取公会签到宾果连线奖励", "公会签到连线奖励")
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=state_enum,
                    reason="【公会签到】左侧连线奖励亮着角标，点击领取",
                    target_px=obs.viewport.to_px(bx - 0.029, by + 0.036),  # icon centre, measured
                    target_label="连线奖励",
                    wait_sec=1.3,
                )
            step.sub_tab_idx += 1
            if not step.signed:
                if "签到完成" in joined:
                    self._record(step, status="completed", action="公会签到：今日已签到（签到页显示「签到完成」）")
                else:
                    self._record(step, status="partial", skip_reason="公会签到：签到页上没找到「签到」按钮")
            return self._decide_guild(step, obs, joined, state_enum)

        if phase == "donate":
            # Once a day (user 2026-12-12). The counter shows the donations LEFT (`捐献次数：3/5`
            # after two); one 初级捐献 gives 10 contribution, enough for the 贡献奖励 chests.
            left = re.search(r"捐献次数[:：]?\s*(\d+)\s*/\s*(\d+)", joined)
            if left is None and step.donate_looks < 2:
                step.donate_looks += 1
                return ActionPlan(
                    kind=ActionKind.WAIT, state=state_enum,
                    reason="【公会大厅】还没读到「捐献次数」，等页面加载完再看一次", wait_sec=1.0,
                )
            step.sub_tab_idx += 1  # donate at most once per run
            if left is None:
                self._record(step, status="partial", skip_reason="公会捐献：没读到「捐献次数」，不确定今天捐没捐过，未捐献")
                return self._decide_guild(step, obs, joined, state_enum)
            if int(left.group(1)) < int(left.group(2)):
                self._record(
                    step,
                    status="completed",
                    action=f"公会捐献：今天已经捐过（剩余 {left.group(1)}/{left.group(2)} 次），每天只捐一次",
                )
                return self._decide_guild(step, obs, joined, state_enum)
            low = find_box(obs, ("初级捐献",), exact=True)
            mid = find_box(obs, ("中级捐献",), exact=True)
            btn = None
            if low is not None:
                y_max = mid.norm_y if mid is not None else low.norm_y + 0.20
                btn = next(
                    (
                        b
                        for b in obs.ocr_boxes
                        if normalize_text(b.text) == "捐献" and low.norm_y < b.norm_y < y_max and b.norm_x > 0.70
                    ),
                    None,
                )
            if btn is None:
                self._record(step, status="partial", skip_reason="公会捐献：没找到初级（金币）捐献按钮，未捐献")
                return self._decide_guild(step, obs, joined, state_enum)
            step.claimed = True
            self._record(
                step,
                status="completed",
                action="已点击公会初级捐献（5000 金币；中级/高级钻石捐献一律不点）",
                reward="公会贡献",
            )
            return self._click(step, btn, state_enum, "【公会捐献】只点初级捐献的「捐献 5000 金币」按钮")

        if phase == "contrib":
            btn = find_box(obs, ("贡献奖励",), roi=(0.05, 0.58, 0.40, 0.72), exact=True)
            lit = btn is not None and obs.badges_in(btn.norm_x, btn.norm_y - 0.06, btn.norm_x + 0.12, btn.norm_y)
            if lit and step.contrib_opens < 2:
                step.contrib_opens += 1
                return self._click(step, btn, state_enum, "【公会】「贡献奖励」亮着角标，点开领取宝箱", wait_sec=1.3)
            if step.chest_clicks == 0:
                self._record(step, status="completed", action="检查公会贡献奖励：没有可领的宝箱")
            step.sub_tab_idx += 1
            return self._decide_guild(step, obs, joined, state_enum)

        if phase == "team":
            return self._decide_team_mining(step, obs, joined, state_enum)

        # mining: claim every finished dig (each row has its own 领取), then dispatch idle heroes.
        # Live 2026-12-11: "可执行个人数量 0/8" was read as "all dispatched" while four finished
        # digs waited to be claimed.
        if self._on_team_tab(obs, joined):
            # The page reopens on the tab it was left on (live 2026-12-12: 团队, and the
            # personal 一键挖矿 was "not found").
            tab = find_box(obs, ("个人",), roi=(0.40, 0.10, 0.62, 0.19), exact=True)
            if tab is not None and step.personal_tab_clicks < 2:
                step.personal_tab_clicks += 1
                return self._click(step, tab, state_enum, "【公会挖矿】切到「个人」页签", wait_sec=1.2)
        if self._resolve_pending(step, obs):
            return self._wait_claim(state_enum)
        rows = [
            b
            for b in obs.ocr_boxes
            if normalize_text(b.text) in ("领取", "一键领取")
            and b.norm_x >= 0.75
            and 0.15 <= b.norm_y <= 0.90
            # The page fades in: right after opening it a ready 领取 still reads grey, while its
            # badge (top-right of the button) is already there (live 2026-12-12: 牛刀小试 skipped).
            and (obs.button_lit(b) or obs.badges_in(b.norm_x, b.norm_y - 0.06, b.norm_x + 0.08, b.norm_y))
            and not self._is_dead(step, b)
        ]
        if rows and step.mining_claims < 12:
            btn = min(rows, key=lambda b: b.norm_y)
            step.mining_claims += 1
            return self._click(
                step,
                btn,
                state_enum,
                "【公会挖矿】领取已挖完的一队",
                confirm=("已领取公会挖矿奖励", "公会挖矿奖励"),
            )
        if step.mining_drags < 1 and "已完成" in joined:
            # Up to 8 digs, 4 visible: look below once for more finished ones.
            step.mining_drags += 1
            step.dead.clear()
            return ActionPlan(
                kind=ActionKind.DRAG,
                state=state_enum,
                reason="【公会挖矿】往下翻看还有没有挖完的队伍",
                target_px=obs.viewport.to_px(0.62, 0.80),
                drag_to_px=obs.viewport.to_px(0.62, 0.30),
                target_label="挖矿列表",
                wait_sec=2.0,
            )
        none_left = re.search(r"可执行个人数量[:：]\s*0\s*/", " ".join(b.text for b in obs.ocr_boxes)) is not None
        dispatch = find_box(obs, ("一键挖矿", "键挖矿"), roi=(0.50, 0.85, 0.90, 1.0))
        if dispatch is not None and obs.button_lit(dispatch) and not none_left and not step.mining_dispatched:
            step.mining_dispatched = True
            step.claimed = True
            self._record(step, status="completed", action="已一键派遣公会挖矿", reward="公会挖矿（2 小时后可收）")
            return self._click(step, dispatch, state_enum, "【公会挖矿】点击「一键挖矿」（不点 100 钻石的刷新）")
        step.sub_tab_idx += 1
        if not step.mining_dispatched:
            if none_left:
                self._record(step, status="completed", action="公会挖矿：个人挖矿次数已全部派出")
            elif dispatch is None:
                self._record(step, status="partial", skip_reason="公会挖矿：没找到「一键挖矿」按钮")
            else:
                self._record(step, status="completed", action="公会挖矿：「一键挖矿」是灰的，没有可派遣的队伍")
        return self._decide_guild(step, obs, joined, state_enum)

    def _decide_team_mining(
        self, step: _SubStep, obs: FrameObservation, joined: str, state_enum: ScreenState
    ) -> ActionPlan | None:
        """团队 tab of 公会挖矿: open each recruiting project and try its empty hero slots.

        A slot names a hero and a minimum level; clicking it places our copy of that hero, or
        the game answers with a toast (live 2026-12-12: 「角色等级不足。」 for Lv26/29 slots).
        The required level cannot be read from the frame, so the slots are simply tried.
        """
        def finish(action: str) -> ActionPlan | None:
            step.team_done = True
            step.sub_tab_idx += 1
            if action:
                self._record(step, status="completed", action=action)
            return self._decide_guild(step, obs, joined, state_enum)

        if step.team_done:
            return finish("")
        if not self._on_team_tab(obs, joined):
            tab = find_box(obs, ("团队",), roi=(0.68, 0.10, 0.92, 0.19), exact=True)
            if tab is None or step.team_tab_clicks >= 2:
                step.team_done = True
                step.sub_tab_idx += 1
                self._record(step, status="partial", skip_reason="公会团队挖矿：没找到「团队」页签，未上阵")
                return self._decide_guild(step, obs, joined, state_enum)
            step.team_tab_clicks += 1
            return self._click(step, tab, state_enum, "【团队挖矿】切到「团队」页签", wait_sec=1.2)
        if not step.team_top:
            # The list keeps its scroll position between visits: start from the top.
            step.team_top = True
            return ActionPlan(
                kind=ActionKind.DRAG,
                state=state_enum,
                reason="【团队挖矿】把项目列表拉回最上面",
                target_px=obs.viewport.to_px(0.70, 0.30),
                drag_to_px=obs.viewport.to_px(0.70, 0.88),
                target_label="团队挖矿列表",
                wait_sec=1.2,
            )
        left = re.search(r"可执行团队数量[:：]?\s*(\d+)\s*/\s*(\d+)", joined)
        if left is not None and int(left.group(1)) == 0:
            done = "" if step.team_placed else f"团队挖矿：今天的 {left.group(2)} 次都已上阵"
            return finish(done)
        rows = [
            b
            for b in obs.ocr_boxes
            if normalize_text(b.text) == "挖矿"
            and b.norm_x >= 0.83
            and 0.18 <= b.norm_y <= 0.90
            and not any(abs(b.norm_y - y) < 0.03 for y in step.team_rows_done)
        ]
        if rows and step.team_slot_clicks < self._TEAM_MAX_SLOT_CLICKS:
            btn = min(rows, key=lambda b: b.norm_y)
            step.team_rows_done.append(btn.norm_y)
            step.team_opened += 1
            step.team_tried.clear()
            return self._click(step, btn, state_enum, "【团队挖矿】打开一个招人中的项目，看有没有能上阵的空位", wait_sec=1.2)
        if not step.team_scrolled and step.team_slot_clicks < self._TEAM_MAX_SLOT_CLICKS:
            step.team_scrolled = True
            step.team_rows_done.clear()
            return ActionPlan(
                kind=ActionKind.DRAG,
                state=state_enum,
                reason="【团队挖矿】往下翻看后面的项目",
                target_px=obs.viewport.to_px(0.70, 0.80),
                drag_to_px=obs.viewport.to_px(0.70, 0.25),
                target_label="团队挖矿列表",
                wait_sec=1.5,
            )
        if step.team_placed:
            return finish("")
        return finish(
            f"团队挖矿：试了 {step.team_opened} 个项目的 {step.team_slot_clicks} 个空位，"
            "都没有等级够的指定英雄（游戏提示「角色等级不足」等），今天没上阵"
        )

    @staticmethod
    def _on_team_tab(obs: FrameObservation, joined: str) -> bool:
        return "团队挖矿每个项目最多" in joined or sum(normalize_text(b.text) == "额外" for b in obs.ocr_boxes) >= 3

    # Hero slots of the project popup (icon centres, measured live 2026-12-12): 2 columns x 3 rows.
    _TEAM_SLOTS = tuple((x, y) for y in (0.489, 0.589, 0.689) for x in (0.251, 0.528))
    _TEAM_SLOT_FAIL = ("等级不足", "未拥有该角色", "其他玩家已上阵", "今日已上阵过", "条件不符")
    _TEAM_FULL = ("可上阵的团队挖矿数量已达上限", "团队挖矿已达执行上限")
    _TEAM_MAX_SLOT_CLICKS = 24

    def _decide_team_mining_popup(
        self, step: _SubStep, obs: FrameObservation, joined: str, state_enum: ScreenState
    ) -> ActionPlan | None:
        title = next(
            (b.text for b in obs.ocr_boxes if 0.35 <= b.norm_x <= 0.65 and 0.17 <= b.norm_y <= 0.25), "项目"
        )

        def named(sx: float, sy: float) -> bool:
            return any(
                sx + 0.04 < b.norm_x < sx + 0.26 and abs(b.norm_y - sy) < 0.03 and normalize_text(b.text)
                for b in obs.ocr_boxes
            )

        if "玩家资讯" in joined:
            # A slot whose member name OCR missed: clicking it opens that player's profile
            # (live 2026-12-12). Close the profile with its own ×; the slot stays "tried".
            step.team_pending = None
            x_box = find_box(obs, ("×", "x", "X"), exact=True)
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason="【团队挖矿】点到的是已有成员的位置（打开了玩家资讯），关掉",
                target_px=x_box.bbox.center if x_box is not None else obs.viewport.to_px(0.976, 0.048),
                target_label="关闭",
                matched_box=x_box,
                allow_on_promo_dismiss=True,
                wait_sec=0.8,
            )

        def close(reason: str) -> ActionPlan:
            step.team_pending = None
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason=f"【团队挖矿】{reason}，关闭项目弹窗",
                target_px=obs.viewport.to_px(0.797, 0.198),
                target_label="关闭",
                allow_on_promo_dismiss=True,
                wait_sec=0.8,
            )

        if any(k in joined for k in self._TEAM_FULL):
            step.team_done = True
            if not step.team_placed:
                self._record(step, status="completed", action="团队挖矿：今天能上阵的次数已经用完")
            return close("今天能上阵的次数已用完")
        if "该挖矿已上阵其他角色" in joined:
            return close("这个项目我们已经上阵过一名角色")
        if step.team_pending is not None:
            sx, sy = step.team_pending
            step.team_pending = None
            if not any(k in joined for k in self._TEAM_SLOT_FAIL) and named(sx, sy):
                step.team_placed += 1
                step.claimed = True
                self._record(
                    step,
                    status="completed",
                    action=f"团队挖矿「{title}」：已上阵一名角色",
                    reward="团队挖矿上阵额外奖励（项目开挖完成后发放）",
                )
                return close("已上阵（每个项目只能上阵一名）")
        free = [s for s in self._TEAM_SLOTS if not named(*s) and s not in step.team_tried]
        if free and step.team_slot_clicks < self._TEAM_MAX_SLOT_CLICKS:
            sx, sy = free[0]
            step.team_tried.append((sx, sy))
            step.team_pending = (sx, sy)
            step.team_slot_clicks += 1
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state_enum,
                reason=f"【团队挖矿】「{title}」点空位尝试上阵（等级不够游戏会提示）",
                target_px=obs.viewport.to_px(sx, sy),
                target_label="团队挖矿空位",
                wait_sec=0.4,
            )
        return close("这个项目没有能上阵的空位")

    def _decide_generic_claim(
        self, step: _SubStep, obs: FrameObservation, state_enum: ScreenState
    ) -> ActionPlan | None:
        if step.route_idx == 0:
            nav = self._navigate_into_route(step, obs, state_enum)
            if nav is not None:
                return nav
            return None
        btn = find_box(obs, ("一键领取", "全部领取", "免费领取"))
        if btn is not None and not step.claimed:
            step.claimed = True
            self._record(
                step,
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
