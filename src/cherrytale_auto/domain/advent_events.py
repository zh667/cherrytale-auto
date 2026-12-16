"""降临 → 期间活动: play every event card's stages (推图优先 / 三星优先), reading the cards live.

Live 2026-12-16 (四周年): the 降临 card opens a page with event cards on the left (tag 「期间活动」,
progress 「1/5」 = stages cleared, no name on the card), the selected event in the centre (title,
countdown 「27d21:54」) and its stage medals on the right under 「通关奖励」 (5 visible, the list
scrolls). Medal colours: cleared green, open teal, locked grey (some with 「LV.50」). Events without
star conditions (四周年纪念, 纪念塔) are done once every stage is cleared; 神之焰-style events have
stars under the medals.

`AdventEventsPlanner` decides on that page and on a stage's detail page; the fight itself (team page,
battle, result) stays with `FarmingStateMachine`, which reports results back through
`on_victory` / `on_defeat`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime

from .daily_models import AdventEventSeen, ExecutionReport
from .models import ActionKind, ActionPlan, FrameObservation, OcrBox, RunConfig, ScreenState, StopReason
from .safety import normalize_text

TASK_KEY = "advent_events"
STATE = ScreenState.ADVENT_EVENTS

_CARD_TAG_SUFFIXES = ("期间活动", "常驻活动", "循环活动", "限时活动", "复刻活动", "常驻降临", "战术教学", "水晶灵脉")
_PROGRESS_RE = re.compile(r"^(\d{1,2})\s*/\s*(\d{1,2})$")
_LOCK_RE = re.compile(r"^lv\.?(\d{1,3})$")
_STAGE_RE = re.compile(r"关卡\s*(\d{1,2})")
_TIME_LEFT_RE = re.compile(r"^(\d{1,3})[dD](\d{1,2})[:：.](\d{2})")  # on the raw text: normalize_text drops `:`
_HOURGLASS = (0.085, 0.130)  # 期间活动 category icon, left edge (live 2026-12-16)


def event_key(text: str) -> str:
    """`四周年纪念塔（初级）` / `四周年纪念塔(初级)` / `【四周年纪念塔 初级】` -> `四周年纪念塔初级`."""
    return re.sub(r"[()（）【】\[\]\s·:：「」『』]", "", normalize_text(text))


def card_tags(obs: FrameObservation) -> list[OcrBox]:
    """Category tags on the left card list; OCR reads the hourglass in front as 区 / 口 at times."""
    out = []
    for b in obs.ocr_boxes:
        t = normalize_text(b.text)
        if 0.10 <= b.norm_x <= 0.22 and 0.12 <= b.norm_y <= 0.97 and len(t) <= 7 and t.endswith(_CARD_TAG_SUFFIXES):
            out.append(b)
    return sorted(out, key=lambda b: b.norm_y)


def is_period_tag(box: OcrBox) -> bool:
    return normalize_text(box.text).endswith("期间活动")


def centre_title(obs: FrameObservation) -> OcrBox | None:
    return next(
        (b for b in obs.ocr_boxes if 0.38 <= b.norm_x <= 0.66 and 0.16 <= b.norm_y <= 0.23 and len(b.text) >= 3),
        None,
    )


def card_progress(obs: FrameObservation, tag_y: float) -> tuple[int, int] | None:
    """「N/M」 at the bottom right of the card whose tag sits at `tag_y` (0.12 below it)."""
    for b in obs.ocr_boxes:
        if 0.26 <= b.norm_x <= 0.36 and abs(b.norm_y - (tag_y + 0.123)) <= 0.035:
            m = _PROGRESS_RE.match(normalize_text(b.text).replace(" ", ""))
            if m and int(m.group(2)) > 0 and int(m.group(1)) <= int(m.group(2)):
                return int(m.group(1)), int(m.group(2))
    return None


def lock_level(obs: FrameObservation) -> int:
    """Account level the locked medals ask for (`LV.50` beside them), 0 if none shows."""
    levels = []
    for b in obs.ocr_boxes:
        if 0.73 <= b.norm_x <= 0.82 and 0.28 <= b.norm_y <= 0.92:
            m = _LOCK_RE.match(normalize_text(b.text).lower().replace(" ", ""))
            if m:
                levels.append(int(m.group(1)))
    return min(levels) if levels else 0


def time_left(obs: FrameObservation) -> str:
    """Centre countdown `27d21:25:00` -> `27d21:25` (days, hours:minutes)."""
    for b in obs.ocr_boxes:
        if 0.42 <= b.norm_x <= 0.64 and 0.22 <= b.norm_y <= 0.29:
            m = _TIME_LEFT_RE.match(re.sub(r"\s", "", b.text))
            if m:
                return f"{int(m.group(1))}d{int(m.group(2)):02d}:{m.group(3)}"
    return ""


def card_finished(obs: FrameObservation, tag_y: float) -> bool:
    """A card whose stages are all cleared shows `FINISH` where `N/M` was (live 2026-12-16, 初级); its tick
    is read as a `V` now and then (`VFINISH`). A star event shows `CLEAR ★24/27` instead (神之焰, read
    `CLEAR724/27`)."""
    for b in obs.ocr_boxes:
        if 0.26 <= b.norm_x <= 0.36 and abs(b.norm_y - (tag_y + 0.123)) <= 0.035:
            t = normalize_text(b.text).lower()
            if "finish" in t or t.startswith("clear"):
                return True
    return False


def detail_header(obs: FrameObservation) -> tuple[str, int] | None:
    """Stage detail page header `四周年纪念 关卡1` -> (`四周年纪念`, 1)."""
    for b in obs.ocr_boxes:
        if 0.45 <= b.norm_x <= 0.98 and 0.12 <= b.norm_y <= 0.26:
            m = _STAGE_RE.search(normalize_text(b.text))
            if m:
                return normalize_text(b.text)[: m.start()], int(m.group(1))
    return None


def resolve_strategy(config: RunConfig, pref_strategy: str) -> str:
    """`push_only` / `three_star`: the event's own choice, else the setting, else 主线讨伐's."""
    if pref_strategy in ("push_only", "three_star"):
        return pref_strategy
    s = config.daily.advent.strategy
    if s in ("push_only", "three_star"):
        return s
    return "push_only" if config.clear_strategy == "push_only" else "three_star"


@dataclass
class _Scan:
    """Walking the card list for the next event not handled yet (same idea as 挑战关卡 cards)."""

    at_top: bool = False
    top_drags: int = 0
    top_signature: tuple[float, ...] = ()
    tried: list[float] = field(default_factory=list)
    pending_y: float | None = None
    title_before: str = ""
    retry: int = 0
    prog_tries: int = 0  # looks at a clicked card whose `N/M` OCR did not read
    drags: int = 0
    titles_at_last_drag: int = -1


@dataclass
class AdventEventsPlanner:
    config: RunConfig
    report: ExecutionReport
    seen: dict[str, AdventEventSeen] = field(default_factory=dict)  # key -> record, in the order met
    finished: set[str] = field(default_factory=set)
    finish_cards: set[str] = field(default_factory=set)  # cards showing FINISH (every stage cleared)
    cur: str = ""  # key of the event being played
    cur_name: str = ""  # its title as shown
    cur_stage: int = 0  # from the detail page header
    cleared: list[int] = field(default_factory=list)  # stages won this run, current event
    defeats: int = 0
    col_drags: int = 0  # stage list drags since the page was last opened
    col_topped: bool = False  # stage list pulled back to stage 1 for the event being played
    medal_clicks: int = 0  # medal clicks that did not open the detail page
    first_clear: bool = False  # the stage being fought was not cleared yet (progress +1 on a win)
    pick: tuple[int, float] | None = None  # (slot, list scroll) of the medal clicked last
    # Slots won this run. Back from a win the page still shows the old medal (live 2026-12-16: 初级
    # 关卡1 and 关卡2 were each fought twice, the medal turned green only after the repeat).
    won_slots: list[tuple[int, float]] = field(default_factory=list)
    settle: bool = False  # just back from a win: give the page a moment to show it
    stale_backs: int = 0  # detail pages of a stage already won this run, left without fighting
    col_sig: tuple = ()  # stage rows as they stood when the list was dragged down
    col_retries: int = 0  # downward drags repeated because the list had not moved
    chests_clicked: list[float] = field(default_factory=list)  # star chests (x) claimed this run, this event
    waits: int = 0
    category_clicks: int = 0
    entry_clicks: int = 0
    scan: _Scan = field(default_factory=_Scan)
    stopped: bool = False

    # ---- bookkeeping -------------------------------------------------------------------------

    def _record(self, key: str, name: str) -> AdventEventSeen:
        rec = self.seen.get(key)
        if rec is None:
            rec = AdventEventSeen(title=name, seen_at=datetime.now().strftime("%Y-%m-%d %H:%M"))
            self.seen[key] = rec
        self.report.advent_events = list(self.seen.values())
        return rec

    def _finish(self, key: str, status: str, *, skipped: bool = False) -> None:
        rec = self.seen.get(key)
        if rec is not None:
            rec.status = status
            if status.startswith("已全部") and rec.total is not None:
                rec.done = rec.total
        self.finished.add(key)
        name = rec.title if rec is not None else key
        won = f"，本次通关关卡{'、'.join(str(n) for n in self.cleared)}" if key == self.cur and self.cleared else ""
        prog = f"（进度 {rec.done}/{rec.total}）" if rec is not None and rec.total else ""
        if skipped and not won:
            self.report.record_task(TASK_KEY, status="skipped", skip_reason=f"「{name}」{status}{prog}")
        else:
            self.report.record_task(TASK_KEY, status="completed", action=f"「{name}」{status}{won}{prog}")
        if key == self.cur:
            self.cur, self.cur_name, self.cleared, self.defeats, self.col_drags = "", "", [], 0, 0
        self.report.advent_events = list(self.seen.values())

    # ---- results from the fight ---------------------------------------------------------------

    def on_victory(self, stars: int | None, star_event: bool) -> ActionPlan | None:
        """A win on `cur_stage`; STOP plan when 三星优先 + 暂停 and the stage fell short."""
        self.defeats = 0
        self.col_drags = 0
        self.scan = _Scan()
        if self.cur_stage and self.cur_stage not in self.cleared:
            self.cleared.append(self.cur_stage)
        if self.pick is not None:
            self.won_slots.append(self.pick)
            self.pick = None
        self.settle = True
        rec = self.seen.get(self.cur)
        if rec is not None and self.first_clear and rec.done is not None and rec.total and rec.done < rec.total:
            rec.done += 1
        self.first_clear = False
        if rec is not None and star_event:
            rec.stars_event = True
        pref = self.config.daily.advent.pref_for(self.cur_name)
        if (
            star_event and stars is not None and stars < 3
            and resolve_strategy(self.config, pref.strategy) == "three_star"
            and self.cur
        ):
            name = self.cur_name
            if self.config.incomplete_three_star_action == "pause":
                self._finish(self.cur, f"关卡{self.cur_stage} 只拿到 {stars} 星，三星优先设置为暂停，已停下")
                self.stopped = True
                return ActionPlan(
                    kind=ActionKind.STOP,
                    state=ScreenState.BATTLE_VICTORY,
                    reason=f"【降临活动】「{name}」关卡{self.cur_stage} 只拿到 {stars}/3 星，按三星优先设置暂停",
                    stop_reason=StopReason.THREE_STAR_INCOMPLETE,
                )
            self._finish(self.cur, f"关卡{self.cur_stage} 只拿到 {stars} 星，按设置先换下一个活动")
        return None

    def _star_chest(self, obs: FrameObservation, name: str) -> ActionPlan | None:
        """Star chests under the event art (神之焰: 9 / 18 / 27★). A claimable one carries the orange badge
        at its top right; the badge stays a few seconds after the claim, so each chest is clicked once.
        Star events only: the towers have an `EVENT 任务` button there that can carry a badge too."""
        for bx, by in sorted(obs.badges_in(0.40, 0.72, 0.60, 0.85)):
            cx, cy = bx - 0.013, by + 0.017
            if any(abs(cx - x) < 0.02 for x in self.chests_clicked) or len(self.chests_clicked) >= 3:
                continue
            self.chests_clicked.append(cx)
            self.report.record_task(TASK_KEY, status="completed", action=f"「{name}」领取星数宝箱", reward=f"「{name}」星数宝箱")
            return ActionPlan(
                kind=ActionKind.CLICK, state=STATE, reason=f"【降临活动】「{name}」星数宝箱有可领角标，点开领取",
                target_px=obs.viewport.to_px(cx, cy), target_label="星数宝箱", wait_sec=1.6,
            )
        return None

    def on_defeat(self) -> None:
        self.defeats += 1
        self.col_drags = 0
        self.scan = _Scan()
        if self.cur and self.defeats >= self.config.daily.advent.max_defeats:
            self._finish(self.cur, f"关卡{self.cur_stage} 连输 {self.defeats} 次，战力不够，先换下一个活动")

    # ---- pages ---------------------------------------------------------------------------------

    def detail_page(self, obs: FrameObservation, joined: str) -> ActionPlan:
        """Stage detail (`<活动> 关卡N` + 战斗准备): fight it if it is the stage just picked."""
        back = ActionPlan(
            kind=ActionKind.CLICK, state=STATE, reason="【降临活动】不是要打的关卡，返回活动页",
            target_px=obs.viewport.to_px(0.045, 0.034), target_label="返回", wait_sec=1.3,
        )
        head = detail_header(obs)
        if head is None or not self.cur or not event_key(head[0]).startswith(self.cur[: max(len(self.cur) - 1, 2)]):
            return back
        self.medal_clicks = 0
        if head[1] in self.cleared:
            # The page still showed this stage as open (live 2026-12-16: 四周年纪念 关卡3 won, the list
            # 0.02 lower than when it was picked, so the slot memory missed it and it was fought again).
            self.stale_backs += 1
            if self.pick is not None:
                self.won_slots.append(self.pick)
                self.pick = None
            if self.stale_backs > 4:
                self._finish(self.cur, "活动页一直没刷新通关状态，先换下一个活动")
            return ActionPlan(
                kind=ActionKind.CLICK, state=STATE,
                reason=f"【降临活动】关卡{head[1]}本次已经打过（活动页还没刷新），不重打，返回",
                target_px=obs.viewport.to_px(0.045, 0.034), target_label="返回", wait_sec=1.6,
            )
        self.cur_stage = head[1]
        if "未解锁" in joined:
            self._finish(self.cur, f"关卡{head[1]}还没解锁")
            return back
        prep = next((b for b in obs.ocr_boxes if normalize_text(b.text) == "战斗准备"), None)
        if prep is None:
            return ActionPlan(kind=ActionKind.WAIT, state=STATE, reason="【降临活动】等关卡详情加载", wait_sec=1.0)
        return ActionPlan(
            kind=ActionKind.CLICK, state=STATE,
            reason=f"【降临活动】「{self.cur_name}」关卡{head[1]}：点「战斗准备」",
            target_px=prep.bbox.center, target_label=prep.text, matched_box=prep, wait_sec=1.3,
        )

    def event_page(self, obs: FrameObservation) -> ActionPlan | None:
        """The 降临 page with cards and stage medals. None = every event is handled."""
        if self.stopped:
            return None
        tags = card_tags(obs)
        if tags and not any(is_period_tag(t) for t in tags):
            if self.category_clicks >= 3:
                return None
            self.category_clicks += 1
            return ActionPlan(
                kind=ActionKind.CLICK, state=STATE, reason="【降临活动】切到左侧「期间活动」分类（沙漏图标）",
                target_px=obs.viewport.to_px(*_HOURGLASS), target_label="期间活动", wait_sec=1.4,
            )
        title_box = centre_title(obs)
        got = event_key(title_box.text) if title_box is not None else ""
        if not got:
            self.waits += 1
            if self.waits <= 5:
                return ActionPlan(kind=ActionKind.WAIT, state=STATE, reason="【降临活动】等活动页加载", wait_sec=1.2)
            return None
        self.waits = 0

        # A card clicked during the scan: its progress belongs to the title now shown.
        sc = self.scan
        if sc.pending_y is not None:
            if got != sc.title_before:
                prog = card_progress(obs, sc.pending_y)
                done = card_finished(obs, sc.pending_y)
                if prog is None and not done and sc.prog_tries < 2:
                    # The selected card's small `N/M` is missed now and then: look once or twice more.
                    sc.prog_tries += 1
                    return ActionPlan(kind=ActionKind.WAIT, state=STATE, reason="【降临活动】再读一次活动卡片上的进度", wait_sec=0.6)
                rec = self._record(got, title_box.text)
                if prog is not None:
                    rec.done, rec.total = prog
                elif done and rec.total is not None:
                    rec.done = rec.total
                if done:
                    self.finish_cards.add(got)
                sc.tried.append(sc.pending_y)
                sc.pending_y, sc.retry, sc.prog_tries = None, 0, 0
            elif sc.retry < 1:
                sc.retry += 1
                return ActionPlan(
                    kind=ActionKind.CLICK, state=STATE, reason="【降临活动】卡片没反应（列表可能还在滑），再点一次",
                    target_px=obs.viewport.to_px(0.25, sc.pending_y + 0.07), target_label="活动卡片", wait_sec=1.2,
                )
            else:
                sc.tried.append(sc.pending_y)
                sc.pending_y, sc.retry = None, 0

        if got not in self.finished:
            plan = self._play(got, title_box.text, obs)
            if plan is not None:
                return plan
        return self._next_card(obs, tags, got)

    def _play(self, key: str, name: str, obs: FrameObservation) -> ActionPlan | None:
        if key != self.cur:
            self.cur, self.cur_name, self.cur_stage = key, name, 0
            self.cleared, self.defeats, self.col_drags, self.medal_clicks = [], 0, 0, 0
            self.col_topped, self.won_slots, self.pick, self.stale_backs = False, [], None, 0
            self.col_sig, self.col_retries, self.chests_clicked = (), 0, []
        rec = self._record(key, name)
        if not rec.time_left:
            rec.time_left = time_left(obs)
        pref = self.config.daily.advent.pref_for(name)
        if not pref.enabled:
            self._finish(key, "已在「活动」页设为不打", skipped=True)
            return None
        rows = obs.activity_stage_rows
        if not rows:
            self.waits += 1
            if self.waits <= 3:
                return ActionPlan(kind=ActionKind.WAIT, state=STATE, reason=f"【降临活动】「{name}」等关卡列表", wait_sec=1.0)
            self._finish(key, "读不到右侧关卡列表，先跳过", skipped=True)
            return None
        if not any(r.unlocked for r in rows):
            lv = lock_level(obs)
            rec.lock_level = lv
            self._finish(key, f"需要 Lv.{lv} 才能打" if lv else "关卡都还没解锁", skipped=True)
            return None
        if any(r.cleared and r.stars > 0 for r in rows):
            rec.stars_event = True
        elif rec.stars_event is None and any(r.cleared for r in rows):
            rec.stars_event = False
        if key in self.finish_cards and resolve_strategy(self.config, pref.strategy) != "three_star":
            # Nothing left to push (only 三星优先 still looks for stages short of stars): claim a star
            # chest if one is waiting and move on, without dragging the list both ways.
            chest = self._star_chest(obs, name) if rec.stars_event else None
            if chest is not None:
                return chest
            self._finish(key, "已全部通关")
            return None
        if not self.col_topped and any(r.unlocked for r in rows):
            # The game keeps the list where it was left (live 2026-12-16: 初级 opened on stages 5-9 and
            # 关卡5 was fought first). Back to stage 1 once per event.
            self.col_topped = True
            return ActionPlan(
                kind=ActionKind.DRAG, state=STATE, reason=f"【降临活动】「{name}」先把关卡列表拉回第 1 关",
                target_px=obs.viewport.to_px(0.86, 0.30), drag_to_px=obs.viewport.to_px(0.86, 0.82),
                target_label="关卡列表", wait_sec=2.0,
            )
        if self.settle:
            self.settle = False
            return ActionPlan(kind=ActionKind.WAIT, state=STATE, reason=f"【降临活动】「{name}」等活动页刷新通关状态", wait_sec=2.0)
        chest = self._star_chest(obs, name) if rec.stars_event else None
        if chest is not None:
            return chest
        strategy = resolve_strategy(self.config, pref.strategy)
        want_stars = strategy == "three_star" and bool(rec.stars_event)
        won = [r for r in rows if any(n == r.stage_no and abs(sc - r.scroll) < 0.005 for n, sc in self.won_slots)]
        todo = [r for r in rows if r.unlocked and r not in won and (not r.cleared or (want_stars and r.stars < 3))]
        if todo and self.medal_clicks < 2:
            r = todo[0]
            self.medal_clicks += 1
            self.first_clear = not r.cleared
            self.pick = (r.stage_no, r.scroll)
            state = "还没通关" if not r.cleared else f"{r.stars}/3 星"
            return ActionPlan(
                kind=ActionKind.CLICK, state=STATE,
                reason=f"【降临活动】「{name}」右侧第 {r.stage_no} 格关卡{state}（{'三星优先' if want_stars else '推图优先'}），点开",
                target_px=r.px, target_label="关卡", wait_sec=1.4,
            )
        if todo:
            self._finish(key, "点关卡打不开详情页，先跳过", skipped=True)
            return None
        # Nothing to do among the visible medals: the list may hold more below (9 stages, 5 shown).
        # After a fight the list may stand anywhere: look at its end, then at its start.
        complete = rec.total is not None and rec.done == rec.total and not want_stars
        whole = rec.total is not None and rec.total <= len(rows)  # every stage on screen: nothing to scroll
        sig = tuple((r.unlocked, r.cleared, r.stars, round(r.scroll, 2)) for r in rows)
        at_top = abs(rows[0].scroll) < 0.006  # a lost drag leaves it there; a list at its end stands lower
        if self.col_drags == 1 and sig == self.col_sig and at_top and self.col_retries < 2 and not complete and not whole:
            # The page refreshes a few seconds after a win and puts the list back at the top; a drag
            # made just before that is lost (live 2026-12-16: 神之焰 5/9 booked as all cleared).
            self.col_retries += 1
            return ActionPlan(
                kind=ActionKind.DRAG, state=STATE, reason=f"【降临活动】「{name}」关卡列表没动，再往下拉一次",
                target_px=obs.viewport.to_px(0.86, 0.82), drag_to_px=obs.viewport.to_px(0.86, 0.30),
                target_label="关卡列表", wait_sec=2.5,
            )
        if self.col_drags < 2 and not complete and not whole:
            self.col_drags += 1
            down = self.col_drags == 1
            if down:
                self.col_sig = sig
            return ActionPlan(
                kind=ActionKind.DRAG, state=STATE,
                reason=f"【降临活动】「{name}」看得到的关卡都打完了，把关卡列表{'往下拉' if down else '拉回开头'}再看",
                target_px=obs.viewport.to_px(0.86, 0.82 if down else 0.30),
                drag_to_px=obs.viewport.to_px(0.86, 0.30 if down else 0.82),
                target_label="关卡列表", wait_sec=2.0,
            )
        locked = [r for r in rows if not r.unlocked]
        if locked:
            lv = lock_level(obs)
            rec.lock_level = lv
            status = f"能打的都打完了，后面的关卡要 Lv.{lv}" if lv else "能打的都打完了，后面的关卡还没解锁"
        elif want_stars:
            status = "已全部三星"
        elif rec.total is not None and rec.done is not None and rec.done < rec.total:
            status = f"能打的都打完了，还有 {rec.total - rec.done} 关没看到（下次再看）"
        else:
            status = "已全部通关"
        self._finish(key, status)
        return None

    def _next_card(self, obs: FrameObservation, tags: list[OcrBox], got: str) -> ActionPlan | None:
        sc = self.scan
        if not sc.at_top:
            sig = tuple(round(t.norm_y, 2) for t in tags)
            if (sc.top_drags > 0 and sig == sc.top_signature) or sc.top_drags >= 6:
                sc.at_top = True
                sc.tried.clear()
            else:
                sc.top_signature = sig
                sc.top_drags += 1
                return ActionPlan(
                    kind=ActionKind.DRAG, state=STATE, reason="【降临活动】把活动卡片列表拉回顶部，逐张查看",
                    target_px=obs.viewport.to_px(0.23, 0.30), drag_to_px=obs.viewport.to_px(0.23, 0.85),
                    target_label="活动卡片列表", wait_sec=2.5,
                )
        fresh = [
            t for t in tags
            if is_period_tag(t) and t.norm_y + 0.07 <= 0.93 and all(abs(t.norm_y - y) > 0.03 for y in sc.tried)
        ]
        if fresh:
            t = fresh[0]
            sc.pending_y, sc.title_before, sc.retry = t.norm_y, got, 0
            return ActionPlan(
                kind=ActionKind.CLICK, state=STATE, reason="【降临活动】点下一张活动卡片",
                target_px=obs.viewport.to_px(0.25, t.norm_y + 0.07), target_label="活动卡片", wait_sec=1.4,
            )
        if len(self.seen) == sc.titles_at_last_drag or sc.drags >= 6:
            return None
        sc.titles_at_last_drag = len(self.seen)
        sc.drags += 1
        sc.tried.clear()
        return ActionPlan(
            kind=ActionKind.DRAG, state=STATE, reason="【降临活动】看得到的卡片都查过了，往下翻卡片列表",
            target_px=obs.viewport.to_px(0.23, 0.85), drag_to_px=obs.viewport.to_px(0.23, 0.30),
            target_label="活动卡片列表", wait_sec=2.5,
        )

    def summary(self) -> str:
        n = len(self.seen)
        done = sum(1 for r in self.seen.values() if r.status.startswith("已全部"))
        return f"降临期间活动查看了 {n} 个，{done} 个已全部打完"
