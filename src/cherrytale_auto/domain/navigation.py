from __future__ import annotations

import re

from .models import WELFARE_TABS, ActionKind, ActionPlan, FrameObservation, OcrBox, ScreenState
from .safety import DiamondSafetyGuard, normalize_text

_LOBBY_KEYWORDS = (
    "冒险",
    "竞技",
    "公会",
    "任务",
    "信箱",
    "福利",
    "好友",
    "英雄",
    "背包",
    "锻炼",
    "总战力",
    "在线奖励",
    "传送门",
)

_REWARD_POPUP_CUES = (
    "恭喜获得",
    "达成成就",
    "奖励已送至信箱",
    "请点击任一处",
    "请点任意处",
    "点击任一处",
    "点选任一处",
    "点击任意处",
    "congratulations",
    "congrat",
    "ulations",
    "获得奖励",
    "签到成功",
    "已签到完毕",
    "扫荡完成",
)

_SUBPAGE_HEADERS = (
    "讨伐",
    "素材关卡",
    "挑战关卡",
    "降临",
    "辉煌航迹",
    "记忆档案馆",
    "黑森林净化",
    "竞技场",
    "天命对决",
    "失控炼成阵",
    "荣耀之巅",
    "公会",
    "任务",
    "信箱",
    "好友",
    "锻炼",
    "福利",
    "宴席",
)

_COUNT_FRACTION_RE = re.compile(r"(\d{1,3})\s*/\s*(\d{1,3})")
_POWER_LABELED_RE = re.compile(r"(?:攻队战力|防守战力|队伍总战斗力|总战力|战力)\s*[:：]?\s*([0-9][0-9,\s]{1,11})")
_PURE_POWER_INT_RE = re.compile(r"^[1-9][0-9,]{2,10}$")


def screen_joined_norm(obs: FrameObservation) -> str:
    return " ".join(normalize_text(b.text) for b in obs.ocr_boxes if b.text)


def find_box(
    obs: FrameObservation,
    keywords: tuple[str, ...] | list[str],
    *,
    roi: tuple[float, float, float, float] | None = None,
    exact: bool = False,
) -> OcrBox | None:
    """Find highest-priority OCR box matching `keywords` inside optional normalized ROI."""
    norm_kws = [normalize_text(k) for k in keywords if normalize_text(k)]
    if not norm_kws:
        return None
    for kw in norm_kws:
        best: OcrBox | None = None
        for b in obs.ocr_boxes:
            if roi is not None:
                x1, y1, x2, y2 = roi
                if not (x1 <= b.norm_x <= x2 and y1 <= b.norm_y <= y2):
                    continue
            bn = normalize_text(b.text)
            if not bn:
                continue
            matched = (bn == kw) if exact else (kw in bn)
            if matched and (best is None or b.confidence > best.confidence):
                best = b
        if best is not None:
            return best
    return None


def find_all_boxes(
    obs: FrameObservation,
    keywords: tuple[str, ...] | list[str],
    *,
    roi: tuple[float, float, float, float] | None = None,
) -> list[OcrBox]:
    norm_kws = [normalize_text(k) for k in keywords if normalize_text(k)]
    matches: list[OcrBox] = []
    for b in obs.ocr_boxes:
        if roi is not None:
            x1, y1, x2, y2 = roi
            if not (x1 <= b.norm_x <= x2 and y1 <= b.norm_y <= y2):
                continue
        bn = normalize_text(b.text)
        if bn and any(kw in bn for kw in norm_kws):
            matches.append(b)
    return matches


def is_on_main_lobby(obs: FrameObservation) -> bool:
    """Return True when currently on `Home_UIView` main lobby (not inside a sub-system or battle)."""
    top_left_boxes = [b for b in obs.ocr_boxes if b.norm_x <= 0.26 and b.norm_y <= 0.12]
    for b in top_left_boxes:
        bn = normalize_text(b.text)
        if any(bn == normalize_text(h) or bn.endswith(normalize_text(h)) for h in _SUBPAGE_HEADERS):
            return False

    joined = screen_joined_norm(obs)
    if any(cue in joined for cue in ("战斗准备", "战斗开始", "一键组队", "自动战斗中", "获得经验")):
        return False

    adv = find_box(obs, ("冒险",), roi=(0.65, 0.65, 1.0, 1.0))
    hits = sum(1 for kw in _LOBBY_KEYWORDS if normalize_text(kw) in joined)
    return (adv is not None and hits >= 2) or hits >= 4


# The game announcement shown at login (title 「游戏公告」, left menu 最新/重要/活动/提示 and an
# 自动关闭 switch). Its × has no text: measured at (0.905, 0.080) of the canvas, the same at 100 %
# and 125 % page zoom (live 2026-12-13 12:20; a 主线讨伐 run starting on it waited 45 s and stopped).
GAME_NOTICE_CLOSE = (0.905, 0.080)


def close_game_notice(obs: FrameObservation, *, state: ScreenState = ScreenState.LOBBY_NAV) -> ActionPlan | None:
    if find_box(obs, ("游戏公告",), roi=(0.35, 0.03, 0.65, 0.18)) is None:
        return None
    if find_box(obs, ("自动关闭", "最新", "重要"), roi=(0.05, 0.10, 0.35, 0.98)) is None:
        return None
    return ActionPlan(
        kind=ActionKind.CLICK,
        state=state,
        reason="检测到「游戏公告」，点击右上角 × 关闭",
        target_px=obs.viewport.to_px(*GAME_NOTICE_CLOSE),
        target_label="关闭",
        allow_on_promo_dismiss=True,
        wait_sec=1.0,
    )


def enter_from_title(obs: FrameObservation, *, state: ScreenState = ScreenState.LOBBY_NAV) -> ActionPlan | None:
    """The login title screen: 「进入游戏」 bottom centre, 「切换语系」 and 「清除暂存」 bottom left
    (live 2026-12-13 12:41, behind the announcement; nothing clicked it). Never 清除暂存."""
    enter = find_box(obs, ("进入游戏",), roi=(0.35, 0.82, 0.65, 0.98), exact=True)
    if enter is None:
        return None
    if find_box(obs, ("切换语系",), roi=(0.0, 0.82, 0.35, 0.98)) is None:
        return None
    if find_box(obs, ("清除暂存",), roi=(0.0, 0.82, 0.40, 0.98)) is None:
        return None
    return ActionPlan(
        kind=ActionKind.CLICK,
        state=state,
        reason="在登录标题页，点击「进入游戏」",
        target_px=enter.bbox.center,
        target_label=enter.text,
        matched_box=enter,
        wait_sec=3.0,
    )


def close_ad_carousel(obs: FrameObservation, *, state: ScreenState = ScreenState.LOBBY_NAV) -> ActionPlan | None:
    """Activity ad carousel ("冒险里程 / 梦幻50连召唤", "今日不再显示" bottom-left) that pops up on
    the first visit of a new day. Its × has no text, so it sits at a measured spot (1136x640
    canvas, live 2026-12-12 00:05: the 宴席 step took it for a loading 福利 page and waited 9
    frames; 2026-12-13 12:44 the × measured (0.857, 0.211) again)."""
    if find_box(obs, ("今日不再显示",), roi=(0.05, 0.75, 0.45, 0.95)) is None:
        return None
    return ActionPlan(
        kind=ActionKind.CLICK,
        state=state,
        reason="检测到活动广告弹窗（左下角有「今日不再显示」），点击右上角 × 关闭",
        target_px=obs.viewport.to_px(0.857, 0.209),
        target_label="关闭",
        allow_on_promo_dismiss=True,
        wait_sec=1.0,
    )


# Login-bonus screens of a new day (live 2026-12-15, after the first lobby frame). The day's reward
# is granted when the screen opens; nothing on it has to be clicked except the way out.
# - 「七天连续登入奖励」 (新手 7 days, a framed popup over the lobby): its × reads as `X` only now and
#   then; measured (0.970, 0.052) of the canvas. A 信箱 step waited 15 frames under it.
# - full-screen event pages (「欢庆4周年登入奖励」, 「4周年前夜祭登入奖励」: ribbon title top-left,
#   第1天..第7天 with GET stamps, no ×). A tap on the top-left corner closed one.
# - 「每日出席活动」 (15-day attendance board, popup; title centre-right): × reads `X` at
#   (0.964, 0.180), below the usual popup-cross band, so back / home were tried under it first.
LOGIN_BONUS_CLOSE = (0.970, 0.052)
ATTENDANCE_CLOSE = (0.964, 0.180)
_LOGIN_BONUS_CORNER = (0.045, 0.056)
_DAY_LABEL_RE = re.compile(r"第[1-7一二三四五六七]天")


def _on_welfare_page(obs: FrameObservation) -> bool:
    """The 福利 page shows the same boards next to its tab column."""
    tabs = {normalize_text(t) for t in WELFARE_TABS}
    return sum(1 for b in obs.ocr_boxes if b.norm_x <= 0.25 and normalize_text(b.text) in tabs) >= 2


def close_login_bonus(obs: FrameObservation, *, state: ScreenState = ScreenState.LOBBY_NAV) -> ActionPlan | None:
    if (
        find_box(obs, ("每日出席活动",), roi=(0.45, 0.10, 0.95, 0.32)) is not None
        and sum(1 for b in obs.ocr_boxes if normalize_text(b.text) == "get") >= 3
        and not _on_welfare_page(obs)
    ):
        cross = find_box(obs, ("×", "x"), roi=(0.90, 0.10, 1.0, 0.26), exact=True)
        return ActionPlan(
            kind=ActionKind.CLICK,
            state=state,
            reason="检测到「每日出席活动」弹窗（当天奖励打开时已自动盖章），点击右上角 × 关闭",
            target_px=cross.bbox.center if cross is not None else obs.viewport.to_px(*ATTENDANCE_CLOSE),
            target_label="关闭",
            matched_box=cross,
            allow_on_promo_dismiss=True,
            wait_sec=1.0,
        )
    title = next(
        (b for b in obs.ocr_boxes if "登入奖励" in normalize_text(b.text) and b.norm_y <= 0.30 and b.norm_x <= 0.60),
        None,
    )
    if title is None:
        return None
    if len(_DAY_LABEL_RE.findall("".join(b.text for b in obs.ocr_boxes))) < 4:
        return None
    if _on_welfare_page(obs):
        return None
    if "七天连续" in normalize_text(title.text):
        cross = find_box(obs, ("×", "x"), roi=(0.90, 0.0, 1.0, 0.14), exact=True)
        return ActionPlan(
            kind=ActionKind.CLICK,
            state=state,
            reason="检测到「七天连续登入奖励」弹窗（当天奖励打开时已自动发放），点击右上角 × 关闭",
            target_px=cross.bbox.center if cross is not None else obs.viewport.to_px(*LOGIN_BONUS_CLOSE),
            target_label="关闭",
            matched_box=cross,
            allow_on_promo_dismiss=True,
            wait_sec=1.0,
        )
    return ActionPlan(
        kind=ActionKind.CLICK,
        state=state,
        reason=f"检测到全屏「{title.text}」页（当天奖励已自动发放，没有 ×），点左上角空白处关闭",
        target_px=obs.viewport.to_px(*_LOGIN_BONUS_CORNER),
        target_label="关闭",
        allow_on_promo_dismiss=True,
        wait_sec=1.2,
    )


def close_opening_screens(obs: FrameObservation, *, state: ScreenState = ScreenState.LOBBY_NAV) -> ActionPlan | None:
    """What stands between login and the lobby: the ad carousel, the announcement, the title,
    the daily login-bonus screens."""
    return (
        close_ad_carousel(obs, state=state)
        or close_game_notice(obs, state=state)
        or enter_from_title(obs, state=state)
        or close_login_bonus(obs, state=state)
    )


def try_dismiss_reward_or_popup(
    obs: FrameObservation,
    guard: DiamondSafetyGuard,
    *,
    state: ScreenState = ScreenState.REWARD_OR_CONTINUE,
) -> ActionPlan | None:
    """Safely dismiss reward splash / '请点击任一处' / non-spend confirmation dialogs."""
    opening = close_opening_screens(obs, state=state)
    if opening is not None:
        return opening
    joined = screen_joined_norm(obs)
    if any(normalize_text(cue) in joined for cue in _REWARD_POPUP_CUES):
        # First check explicit safe close / confirm button if zero spend terms exist on screen
        close_box = find_box(obs, ("点选关闭", "关闭", "离开", "继续"), roi=(0.15, 0.45, 0.85, 0.96))
        if close_box is not None:
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=state,
                reason=f"检测到奖励或完成提示弹窗，点击「{close_box.text}」收起",
                target_px=close_box.bbox.center,
                target_label=close_box.text,
                matched_box=close_box,
                wait_sec=1.0,
            )
        if not guard.screen_has_any_spend_keyword(obs):
            ok_box = find_box(obs, ("确定", "确认", "OK"), roi=(0.25, 0.50, 0.75, 0.92), exact=True)
            if ok_box is not None:
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=state,
                    reason="检测到无消费字样的结果提示框，点击确认收起",
                    target_px=ok_box.bbox.center,
                    target_label=ok_box.text,
                    matched_box=ok_box,
                    wait_sec=1.0,
                )
        # Tap safe lower-center blank collider `(0.50, 0.88)` verified in Unity prefab `[0.09..0.91]`
        return ActionPlan(
            kind=ActionKind.CLICK,
            state=state,
            reason="检测到全屏获得奖励/完成提示，点击安全空白区域收起",
            target_px=obs.viewport.to_px(0.50, 0.88),
            target_label="点击空白处收起奖励",
            wait_sec=1.0,
        )
    return None


def navigate_back_to_lobby(
    obs: FrameObservation,
    guard: DiamondSafetyGuard,
    *,
    purpose_zh: str,
    step_count: int = 0,
) -> ActionPlan:
    """Universal back-to-Home navigator from any game subpage."""
    popup = try_dismiss_reward_or_popup(obs, guard)
    if popup is not None:
        return popup

    # Information dialog ("系统讯息" with a single 确认, e.g. "部位已被破坏"): back / home clicks do
    # nothing under it (live 2026-12-12: 20 such clicks). Only when there is no 取消 (a choice)
    # and no spend word anywhere on screen; the guard re-checks the 确认 click as well.
    if "系统讯息" in "".join(b.text for b in obs.ocr_boxes) and not guard.screen_has_any_spend_keyword(obs):
        ok = find_box(obs, ("确认", "确定"), roi=(0.25, 0.50, 0.75, 0.85), exact=True)
        if ok is not None and find_box(obs, ("取消",), exact=True) is None:
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=ScreenState.LOBBY_NAV,
                reason=f"准备{purpose_zh}：先关掉「系统讯息」提示框（点「{ok.text}」）",
                target_px=ok.bbox.center,
                target_label=ok.text,
                matched_box=ok,
                wait_sec=1.0,
            )

    close_btn = find_box(obs, ("点选关闭", "关闭", "取消"), roi=(0.10, 0.08, 0.95, 0.95), exact=True)
    if close_btn is not None:
        return ActionPlan(
            kind=ActionKind.CLICK,
            state=ScreenState.LOBBY_NAV,
            reason=f"准备{purpose_zh}：先关闭当前子窗口「{close_btn.text}」",
            target_px=close_btn.bbox.center,
            target_label=close_btn.text,
            matched_box=close_btn,
            allow_on_promo_dismiss=True,
            wait_sec=1.0,
        )

    # Popup windows (信箱 etc.) have a `×` at the top-right instead of back / home buttons.
    cross = find_box(obs, ("×", "x"), roi=(0.85, 0.03, 0.99, 0.16), exact=True)
    if cross is not None:
        return ActionPlan(
            kind=ActionKind.CLICK,
            state=ScreenState.LOBBY_NAV,
            reason=f"准备{purpose_zh}：点击弹窗右上角「×」关闭",
            target_px=cross.bbox.center,
            target_label="关闭",
            matched_box=cross,
            allow_on_promo_dismiss=True,
            wait_sec=1.0,
        )
    # The 信箱 popup's × is a small glyph OCR misses on a zoomed-out page (live 2026-12-14: Chrome
    # at 67 % never read it in 30 tries, back / home under the popup did nothing; at 80 % it was
    # read on the 5th try). It sits at a fixed spot: (0.930, 0.092) at 75 % and 80 %.
    if find_box(obs, ("信箱",), roi=(0.35, 0.03, 0.65, 0.18), exact=True) is not None and any(
        normalize_text(b.text) in ("领取", "已领取") and b.norm_x >= 0.75 for b in obs.ocr_boxes
    ):
        return ActionPlan(
            kind=ActionKind.CLICK,
            state=ScreenState.LOBBY_NAV,
            reason=f"准备{purpose_zh}：「信箱」弹窗的 × 没认出字，按实测位置点右上角关闭",
            target_px=obs.viewport.to_px(0.930, 0.092),
            target_label="关闭",
            allow_on_promo_dismiss=True,
            wait_sec=1.0,
        )

    # Battle result screens have neither Back nor Home (live 2026-12-11: a paused crusade left the
    # game on the 2★ victory screen and the next run clicked the empty corners for minutes).
    joined = "".join(b.text for b in obs.ocr_boxes)
    if "获得经验" in joined and ("获得道具" in joined or "关卡通关" in joined) and "星等条件" not in joined:
        nxt = find_box(obs, ("下一关",), roi=(0.70, 0.85, 1.0, 1.0), exact=True)
        if nxt is not None:
            # Bottom-right icon row: 重新挑战 | 离开 (door) | 统计 | 下一关. Measured on 1136x640.
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=ScreenState.LOBBY_NAV,
                reason=f"准备{purpose_zh}：战斗结算页没有返回键，点击右下角「离开」图标",
                target_px=obs.viewport.to_px(0.720, 0.948),
                target_label="离开结算",
                wait_sec=1.5,
            )
    # The stage-defeat page (`Battle Failed` + 培养英雄 / 召唤更多英雄 / 购买礼包 / 市集 rows) has no
    # Back or Home either: its bottom-right icons are 统计 | 重新挑战 | 离开 (door). Live 2026-12-17:
    # crusade stopped on it after two defeats and the awards step clicked the empty corners for
    # 23 minutes. The rows stay readable when a server toast garbles the title.
    if "培养英雄" in joined and "召唤更多英雄" in joined:
        return ActionPlan(
            kind=ActionKind.CLICK,
            state=ScreenState.LOBBY_NAV,
            reason=f"准备{purpose_zh}：战败页没有返回键，点击右下角「离开」图标",
            target_px=obs.viewport.to_px(0.935, 0.937),
            target_label="离开战败页",
            wait_sec=1.5,
        )
    exit_btn = find_box(obs, ("EXIT",), roi=(0.0, 0.6, 1.0, 1.0), exact=True)
    if exit_btn is not None:
        return ActionPlan(
            kind=ActionKind.CLICK,
            state=ScreenState.LOBBY_NAV,
            reason=f"准备{purpose_zh}：点击结算页「EXIT」离开",
            target_px=exit_btn.bbox.center,
            target_label="EXIT",
            matched_box=exit_btn,
            wait_sec=1.5,
        )

    # Alternate between the top-right Home icon and the top-left Back arrow.
    # Home icon centre measured on live 1136x640 sub-pages (任务 / 公会签到): (0.977, 0.045).
    if step_count % 2 == 0:
        return ActionPlan(
            kind=ActionKind.CLICK,
            state=ScreenState.LOBBY_NAV,
            reason=f"准备{purpose_zh}：点击右上角主页图标返回游戏大厅",
            target_px=obs.viewport.to_px(0.977, 0.045),
            target_label="返回主页",
            wait_sec=1.2,
        )
    return ActionPlan(
        kind=ActionKind.CLICK,
        state=ScreenState.LOBBY_NAV,
        reason=f"准备{purpose_zh}：点击左上角返回箭头退回上一层",
        target_px=obs.viewport.to_px(0.045, 0.056),
        target_label="返回",
        wait_sec=1.2,
    )


# `Global_TextDialog` (系统讯息) has a pure-icon close button at the right end of its title bar.
# Measured on a live 1136x640 WebGL frame: title centre (0.501, 0.331), close icon (0.750, 0.310).
_TEXT_DIALOG_CLOSE_OFFSET = (0.249, -0.021)


def dismiss_stamina_popup(obs: FrameObservation) -> ActionPlan | None:
    """Plan a click that only closes a stamina / buy-stamina dialog (never `购买体力` / `使用道具`)."""
    close_btn = find_box(obs, ("关闭", "取消"), roi=(0.10, 0.10, 0.95, 0.95), exact=True)
    if close_btn is not None:
        return ActionPlan(
            kind=ActionKind.CLICK,
            state=ScreenState.STAMINA_EXHAUSTED,
            reason=f"体力已耗尽：点击「{close_btn.text}」收起体力弹窗（不买体力、不喝药）",
            target_px=close_btn.bbox.center,
            target_label=close_btn.text,
            matched_box=close_btn,
            allow_on_stamina_dismiss=True,
            wait_sec=1.0,
        )
    title = find_box(obs, ("系统讯息",), exact=True)
    if title is not None and abs(title.norm_x - 0.5) <= 0.08 and 0.20 <= title.norm_y <= 0.45:
        dx, dy = _TEXT_DIALOG_CLOSE_OFFSET
        return ActionPlan(
            kind=ActionKind.CLICK,
            state=ScreenState.STAMINA_EXHAUSTED,
            reason="体力已耗尽：点击「系统讯息」弹窗右上角的关闭图标（不买体力、不喝药）",
            target_px=obs.viewport.to_px(title.norm_x + dx, title.norm_y + dy),
            target_label="关闭",
            allow_on_stamina_dismiss=True,
            wait_sec=1.0,
        )
    return None


def extract_remaining_attempts(
    obs: FrameObservation,
    *,
    context_keywords: tuple[str, ...] = ("次数", "剩余", "免费", "挑战"),
    roi: tuple[float, float, float, float] | None = None,
) -> tuple[int, int] | None:
    """Parse `(remaining, total)` attempts (e.g. `5/10` or `(0/5)免费次数`), avoiding top stamina bar."""
    candidates: list[tuple[int, int, int]] = []
    for b in obs.ocr_boxes:
        # Exclude top currency/stamina bar `60/85+` at y < 0.10
        if b.norm_y < 0.10 and 0.25 <= b.norm_x <= 0.82:
            continue
        if roi is not None:
            x1, y1, x2, y2 = roi
            if not (x1 <= b.norm_x <= x2 and y1 <= b.norm_y <= y2):
                continue
        m = _COUNT_FRACTION_RE.search(b.text)
        if not m:
            continue
        rem, cap = int(m.group(1)), int(m.group(2))
        if cap <= 0 or cap > 50 or rem > cap:
            continue
        bn = normalize_text(b.text)
        has_kw = 1 if any(normalize_text(k) in bn for k in context_keywords) else 0
        candidates.append((has_kw, cap, rem))

    if not candidates:
        return None
    candidates.sort(key=lambda item: (-item[0], item[1]))
    _, best_cap, best_rem = candidates[0]
    return best_rem, best_cap


def parse_player_and_opponent_powers(
    obs: FrameObservation,
) -> tuple[int | None, list[tuple[int, OcrBox]]]:
    """Extract `(player_power, [(opponent_power, box), ...])` for BAAS-style Arena/WuDou weak-picking.

    Player power appears on the left/top summary (`攻队战力` / `总战力` / `战力`, norm_x < 0.42 or norm_y < 0.24),
    while candidate opponents appear in the right/center list (`norm_x >= 0.40`, `0.18 <= norm_y <= 0.90`).
    """
    player_power: int | None = None
    opponents: list[tuple[int, OcrBox]] = []
    glued_score: set[int] = set()  # ids of boxes read as `<power>积分` (竞技场 column)

    boxes = obs.ocr_boxes
    # OCR sometimes splits one power in two (`1046733` + `3积分`, live 2026-12-11): glue the digits back.
    merged: dict[int, str] = {}
    consumed: set[int] = set()
    for i, b in enumerate(boxes):
        if not re.fullmatch(r"[\d,]+", b.text.strip()):
            continue
        for j, other in enumerate(boxes):
            if j == i or j in consumed:
                continue
            gap = other.norm_rect[0] - b.norm_rect[2]
            if abs(other.norm_y - b.norm_y) <= 0.012 and -0.015 <= gap <= 0.02 and re.fullmatch(
                r"\d+积分", other.text.strip()
            ):
                merged[i] = b.text.strip() + other.text.strip()
                consumed.add(j)
                break

    for i, b in enumerate(boxes):
        # Skip top currency bar (gold/diamonds)
        if b.norm_y < 0.10 or i in consumed:
            continue
        raw = merged.get(i, b.text).strip().translate(str.maketrans({"戰": "战", "總": "总", "隊": "队"}))
        # Live 竞技场 rows glue the power to the next column's label: `4173374积分`.
        is_glued = raw.endswith("积分")
        raw = re.sub(r"积分$", "", raw)
        val: int | None = None
        own_label = False
        m_lbl = _POWER_LABELED_RE.search(raw)
        if m_lbl:
            digits = re.sub(r"\D", "", m_lbl.group(1))
            if len(digits) >= 3:
                val = int(digits)
        else:
            compact = raw.replace(" ", "")
            if _PURE_POWER_INT_RE.match(compact):
                # Check if adjacent left box says "战力"
                labels = [
                    normalize_text(other.text)
                    for j, other in enumerate(obs.ocr_boxes)
                    if j != i
                    and "战力" in normalize_text(other.text)
                    and abs(other.norm_y - b.norm_y) <= 0.05
                    and 0 <= (b.norm_x - other.norm_x) <= 0.22
                ]
                if labels:
                    val = int(compact.replace(",", ""))
                    # `攻队战力 142600` sits top-right on the live 竞技场 page.
                    own_label = any("攻队战力" in lb or "总战力" in lb for lb in labels)

        if val is None or val < 100:
            continue

        is_self_zone = b.norm_x < 0.38 or (b.norm_y < 0.22 and b.norm_x < 0.55)
        if own_label or "攻队战力" in raw or "总战力" in raw or is_self_zone:
            if player_power is None or "攻队战力" in raw or own_label:
                player_power = val
        elif b.norm_x >= 0.38 and 0.16 <= b.norm_y <= 0.92:
            opponents.append((val, b))
            if is_glued:
                glued_score.add(id(b))

    # The power column is left-aligned: a box starting clearly right of the others lost its leading
    # digits (`3023积分` for a 7-digit power, live 2026-12-11), so its value is not trustworthy.
    glued = [b for _, b in opponents if id(b) in glued_score]
    if len(glued) >= 3:
        lefts = sorted(b.norm_rect[0] for b in glued)
        median_left = lefts[len(lefts) // 2]
        opponents = [
            (p, b) for p, b in opponents if id(b) not in glued_score or b.norm_rect[0] <= median_left + 0.005
        ]
    opponents.sort(key=lambda item: item[1].norm_y)
    return player_power, opponents
