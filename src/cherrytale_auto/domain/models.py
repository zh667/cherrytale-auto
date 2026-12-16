from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field

from .daily_models import DailyRoutineConfig, ExecutionReport


@dataclass(frozen=True)
class Rect:
    """Pixel-space rectangle (left, top, right, bottom)."""

    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return max(self.right - self.left, 0)

    @property
    def height(self) -> int:
        return max(self.bottom - self.top, 0)

    @property
    def center(self) -> tuple[int, int]:
        return ((self.left + self.right) // 2, (self.top + self.bottom) // 2)

    def contains(self, x: int, y: int) -> bool:
        return self.left <= x <= self.right and self.top <= y <= self.bottom

    def to_px(self, norm_x: float, norm_y: float) -> tuple[int, int]:
        return (
            int(round(self.left + self.width * norm_x)),
            int(round(self.top + self.height * norm_y)),
        )


@dataclass(frozen=True)
class OcrBox:
    """Single OCR detection in both pixel coordinates and viewport-normalized coordinates."""

    text: str
    confidence: float
    bbox: Rect
    norm_x: float
    norm_y: float
    norm_rect: tuple[float, float, float, float]



# Left tab column of the 福利 page, top to bottom (live 2026-12-11).
WELFARE_TABS: tuple[str, ...] = (
    "新手返利", "VIP特权", "期间登入奖励", "成长应援", "冒险里程", "宴席", "15日签到", "7日登入", "友情羁绊",
)

@dataclass(frozen=True)
class ActivityStageRow:
    """One stage row of the 降临/挑战关卡 right-hand list (`通关奖励`): medal click point, lock, stars.

    `stage_no` is the slot (1 = top visible row); it is the stage number only while the list is not
    scrolled (`scroll` ~0). `cleared`: the medal turned green (a stage cleared once; 降临 event stages
    without star conditions show nothing else).
    """

    stage_no: int
    px: tuple[int, int]
    unlocked: bool
    stars: int
    cleared: bool = False
    scroll: float = 0.0


@dataclass(frozen=True)
class StarConditionItem:
    """Single stage star condition parsed from `< 关卡` or `Role0_team` with lit/unlit star state."""

    text: str
    achieved: bool
    bbox: Rect


@dataclass(frozen=True)
class HeroCardSlot:
    """Single hero card in `Fight_team_Anime` right-hand list (`is_deployed` via `Image_dark`)."""

    center_px: tuple[int, int]
    norm_y: float
    is_deployed: bool
    label: str = ""


@dataclass(frozen=True)
class FrameObservation:
    """Pure observation passed from vision layer into domain state machine."""

    timestamp: float
    image_width: int
    image_height: int
    viewport: Rect
    frame_hash: str
    ocr_boxes: tuple[OcrBox, ...] = ()
    # "embedded" (canvas found inside a browser page), "full" (the game fills the image) or
    # "fallback" (a guess: in a Chrome window the canvas is not completely visible).
    viewport_source: str = "full"
    star_conditions: tuple[StarConditionItem, ...] = ()
    hero_cards: tuple[HeroCardSlot, ...] = ()
    claimable_star_chest_px: tuple[int, int] | None = None
    story_skip_icon_px: tuple[int, int] | None = None
    selected_chapter_norm_y: float | None = None
    browser_alert_text: str = ""
    # Battle HUD `Auto` toggle: click point and mean brightness of the disc around the label
    # (off = opaque grey ~135-145, on = translucent white >= ~165; measured 2026-12-11).
    battle_auto_px: tuple[int, int] | None = None
    battle_auto_brightness: float = -1.0
    activity_stage_rows: tuple[ActivityStageRow, ...] = ()
    # 福利 page tabs whose top-right corner shows the orange "reward ready" badge.
    welfare_badges: tuple[str, ...] = ()
    # Every 「领取」/「一键领取」/「一键挖矿」 OCR box as (norm_x, norm_y, lit): lit = bright yellow
    # button (claimable), not lit = olive-grey (not claimable yet). Empty when pixels were not read.
    claim_buttons: tuple[tuple[float, float, bool], ...] = ()
    # Centres of the small orange "reward ready" gift badges anywhere on the canvas.
    reward_badges: tuple[tuple[float, float], ...] = ()
    # Same badges, a size up (200-260 px): only the 贡献奖励 chests use these (live 2026-12-14).
    large_reward_badges: tuple[tuple[float, float], ...] = ()
    # `< 讨伐` map: fill of the selected sub-chapter's star bar (1.0 = all 18 stars), and the stars
    # under each stage row of the right-hand book as (row norm_y, earned 0..3), top to bottom.
    area_star_fill: float | None = None
    book_stage_stars: tuple[tuple[float, int], ...] = ()
    # 荣耀之巅 「跳过战斗演出」 switch: True on, False off, None not on screen / unreadable.
    skip_anim_on: bool | None = None

    def button_lit(self, box: OcrBox) -> bool:
        """False only when the pixels say this claim button is greyed out (unknown counts as lit)."""
        for x, y, lit in self.claim_buttons:
            if abs(x - box.norm_x) < 0.01 and abs(y - box.norm_y) < 0.01:
                return lit
        return True

    def badges_in(self, x1: float, y1: float, x2: float, y2: float) -> list[tuple[float, float]]:
        return [(x, y) for x, y in self.reward_badges if x1 <= x <= x2 and y1 <= y <= y2]

    @classmethod
    def from_boxes(
        cls,
        *,
        timestamp: float,
        image_width: int,
        image_height: int,
        ocr_boxes: list[OcrBox] | tuple[OcrBox, ...],
        viewport: Rect | None = None,
        frame_hash: str = "",
        star_conditions: list[StarConditionItem] | tuple[StarConditionItem, ...] = (),
        hero_cards: list[HeroCardSlot] | tuple[HeroCardSlot, ...] = (),
        claimable_star_chest_px: tuple[int, int] | None = None,
        story_skip_icon_px: tuple[int, int] | None = None,
        selected_chapter_norm_y: float | None = None,
        browser_alert_text: str = "",
        battle_auto_px: tuple[int, int] | None = None,
        battle_auto_brightness: float = -1.0,
        activity_stage_rows: tuple[ActivityStageRow, ...] = (),
        welfare_badges: tuple[str, ...] = (),
        claim_buttons: tuple[tuple[float, float, bool], ...] = (),
        reward_badges: tuple[tuple[float, float], ...] = (),
        large_reward_badges: tuple[tuple[float, float], ...] = (),
        area_star_fill: float | None = None,
        book_stage_stars: tuple[tuple[float, int], ...] = (),
        skip_anim_on: bool | None = None,
    ) -> FrameObservation:
        vp = viewport or Rect(0, 0, image_width, image_height)
        return cls(
            timestamp=timestamp,
            image_width=image_width,
            image_height=image_height,
            viewport=vp,
            frame_hash=frame_hash,
            ocr_boxes=tuple(ocr_boxes),
            star_conditions=tuple(star_conditions),
            hero_cards=tuple(hero_cards),
            claimable_star_chest_px=claimable_star_chest_px,
            story_skip_icon_px=story_skip_icon_px,
            selected_chapter_norm_y=selected_chapter_norm_y,
            browser_alert_text=browser_alert_text,
            battle_auto_px=battle_auto_px,
            battle_auto_brightness=battle_auto_brightness,
            activity_stage_rows=tuple(activity_stage_rows),
            welfare_badges=tuple(welfare_badges),
            claim_buttons=tuple(claim_buttons),
            area_star_fill=area_star_fill,
            book_stage_stars=tuple(book_stage_stars),
            reward_badges=tuple(reward_badges),
            large_reward_badges=tuple(large_reward_badges),
            skip_anim_on=skip_anim_on,
        )


class ScreenState(str, Enum):
    STAMINA_EXHAUSTED = "stamina_exhausted"
    SPEND_MODAL_BLOCKED = "spend_modal_blocked"
    PROMO_POPUP = "promo_popup"
    DISCONNECT_MODAL = "disconnect_modal"
    CHAPTER_END = "chapter_end"
    BATTLE_DEFEAT = "battle_defeat"
    BATTLE_VICTORY = "battle_victory"
    STORY_SKIP = "story_skip"
    BATTLE_ACTIVE = "battle_active"
    TEAM_FILTER = "team_filter"
    STAGE_PREP = "stage_prep"
    STAGE_DETAIL = "stage_detail"
    WRONG_SUBPAGE = "wrong_subpage"
    CRUSADE_PART_SELECT = "crusade_part_select"
    CRUSADE_MAP = "crusade_map"
    CRUSADE_ENTRY = "crusade_entry"
    ADVENTURE_ENTRY = "adventure_entry"
    LOBBY_NAV = "lobby_nav"
    BANQUET_IDLE = "banquet_idle"
    DAILY_REWARDS = "daily_rewards"
    MATERIAL_FARM = "material_farm"
    RELIC_FARM = "relic_farm"
    ARENA_YIMO = "arena_yimo"
    ARENA_PVP = "arena_pvp"
    UNIVERSAL_STAGE = "universal_stage"
    ADVENT_EVENTS = "advent_events"
    REWARD_OR_CONTINUE = "reward_or_continue"
    UNKNOWN = "unknown"

    @property
    def zh_label(self) -> str:
        return _SCREEN_STATE_ZH.get(self, self.value)


_SCREEN_STATE_ZH: dict[ScreenState, str] = {
    ScreenState.STAMINA_EXHAUSTED: "体力不足（安全停机）",
    ScreenState.SPEND_MODAL_BLOCKED: "消费/钻石弹窗（已硬拦截）",
    ScreenState.PROMO_POPUP: "促销/礼包弹窗",
    ScreenState.DISCONNECT_MODAL: "网络断线弹窗",
    ScreenState.CHAPTER_END: "章节终点（已无下一关）",
    ScreenState.BATTLE_DEFEAT: "战斗失败结算",
    ScreenState.BATTLE_VICTORY: "战斗胜利结算",
    ScreenState.STORY_SKIP: "剧情对话（可跳过）",
    ScreenState.BATTLE_ACTIVE: "正在战斗中",
    ScreenState.TEAM_FILTER: "编队筛选弹窗（按三星条件选人）",
    ScreenState.STAGE_PREP: "编队备战页（核对阵容并开战）",
    ScreenState.STAGE_DETAIL: "关卡详情页（核对三星与条件）",
    ScreenState.WRONG_SUBPAGE: "其他模式页面（自动返回冒险）",
    ScreenState.CRUSADE_PART_SELECT: "讨伐选部界面（第一部/第二部）",
    ScreenState.CRUSADE_MAP: "主线讨伐选关页",
    ScreenState.CRUSADE_ENTRY: "冒险页（准备进入讨伐）",
    ScreenState.ADVENTURE_ENTRY: "主界面（准备进入冒险）",
    ScreenState.LOBBY_NAV: "全局导航（返回大厅/进入目标系统）",
    ScreenState.BANQUET_IDLE: "体力与挂机补给（宴席/草人/船舱物资）",
    ScreenState.DAILY_REWARDS: "日常奖励一键领取（任务/信箱/福利/公会）",
    ScreenState.MATERIAL_FARM: "素材关卡（扫荡/最高难度挑战）",
    ScreenState.RELIC_FARM: "降临遗迹（扫荡/最高难度挑战）",
    ScreenState.ARENA_YIMO: "失控炼成阵（自动挑战/领讨伐宝箱）",
    ScreenState.ARENA_PVP: "竞技对决（战力择弱/刷新挑战）",
    ScreenState.UNIVERSAL_STAGE: "总关卡队列执行中",
    ScreenState.ADVENT_EVENTS: "降临活动（期间活动推图）",
    ScreenState.REWARD_OR_CONTINUE: "奖励/提示弹窗",
    ScreenState.UNKNOWN: "过渡或加载中",
}


class ActionKind(str, Enum):
    CLICK = "click"
    WAIT = "wait"
    STOP = "stop"
    # Press at `target_px`, move to `drag_to_px`, release: scrolls WebGL lists (the canvas ignores
    # wheel messages, live 2026-12-11). Both ends pass the same guard check as a click.
    DRAG = "drag"

    @property
    def zh_label(self) -> str:
        return {
            ActionKind.CLICK: "点击操作",
            ActionKind.WAIT: "继续等待",
            ActionKind.STOP: "停止运行",
            ActionKind.DRAG: "拖动列表",
        }[self]


class StopReason(str, Enum):
    NONE = "none"
    ALL_TASKS_DONE = "all_tasks_done"
    USER_STOPPED = "user_stopped"
    MAX_STAGES_REACHED = "max_stages_reached"
    TARGET_STAGE_REACHED = "target_stage_reached"
    MAX_TICKS_REACHED = "max_ticks_reached"
    STAMINA_EXHAUSTED = "stamina_exhausted"
    DIAMOND_GUARD = "diamond_guard"
    DEFEAT_LIMIT = "defeat_limit"
    THREE_STAR_INCOMPLETE = "three_star_incomplete"
    CHAPTER_END = "chapter_end"
    RECONNECT_LIMIT = "reconnect_limit"
    STUCK_TIMEOUT = "stuck_timeout"
    WEBGL_CRASH = "webgl_crash"
    WINDOW_LOST = "window_lost"
    VIEWPORT_INCOMPLETE = "viewport_incomplete"
    SESSION_LOCKED = "session_locked"
    INTERNAL_ERROR = "internal_error"

    @property
    def zh_label(self) -> str:
        return _STOP_REASON_ZH.get(self, self.value)


_STOP_REASON_ZH: dict[StopReason, str] = {
    StopReason.NONE: "运行中",
    StopReason.ALL_TASKS_DONE: "已勾选的全部日常/关卡队列执行完毕",
    StopReason.USER_STOPPED: "已手动停止",
    StopReason.MAX_STAGES_REACHED: "已达到本次设定的通关数量上限",
    StopReason.TARGET_STAGE_REACHED: "已达成设定的目标章节/关卡，安全停机",
    StopReason.MAX_TICKS_REACHED: "已达到最大检测轮数",
    StopReason.STAMINA_EXHAUSTED: "体力不足，按安全策略自动停机（不买钻、不自动喝药）",
    StopReason.DIAMOND_GUARD: "触发钻石/消费硬护栏，已紧急停机防止误花",
    StopReason.DEFEAT_LIMIT: "连续战败次数达到上限，当前阵容打不过、无法继续推进，已停机",
    StopReason.THREE_STAR_INCOMPLETE: "三星优先模式下本关未能达成满三星，已按设定安全暂停",
    StopReason.CHAPTER_END: "已推到当前章节终点，无后续关卡",
    StopReason.RECONNECT_LIMIT: "网络断线重连次数超限，已安全停机",
    StopReason.STUCK_TIMEOUT: "画面长时间静止或无响应，已自动防卡死停机",
    StopReason.WEBGL_CRASH: "网页版 Unity WebGL 内存溢出弹窗（请按 F5 刷新网页或改用本地客户端）",
    StopReason.SESSION_LOCKED: "电脑锁屏了：锁屏后浏览器不再更新游戏画面，没法继续（挂机时请关掉自动锁屏和屏保）",
    StopReason.VIEWPORT_INCOMPLETE: "Chrome 窗口里的游戏画面没有完整显示（请把窗口拉大，或按 Ctrl+减号 缩小网页，或点游戏右下角的全屏按钮）",
    StopReason.WINDOW_LOST: "目标游戏窗口已关闭、失效或被最小化",
    StopReason.INTERNAL_ERROR: "程序内部异常（已停机，详情见日志）",
}


@dataclass(frozen=True)
class ActionPlan:
    """Decision output produced by CrusadeStateMachine."""

    kind: ActionKind
    state: ScreenState
    reason: str
    target_px: tuple[int, int] | None = None
    target_label: str | None = None
    wait_sec: float = 1.0
    stop_reason: StopReason = StopReason.NONE
    matched_box: OcrBox | None = None
    allow_on_promo_dismiss: bool = False
    allow_on_stamina_dismiss: bool = False
    allow_banquet_invite: bool = False
    drag_to_px: tuple[int, int] | None = None


@dataclass(frozen=True)
class GuardVerdict:
    """Result returned by DiamondSafetyGuard before any click is emitted."""

    allowed: bool
    reason: str
    matched_terms: tuple[str, ...] = ()


class RunConfig(BaseModel):
    """Runtime parameters for a Crusade automation session.

    Safety invariants (diamond_guard_enabled=True, stamina_policy="stop") are locked by schema
    so neither CLI flags nor UI edits can accidentally disable spending protection.
    """

    window_target: Literal["auto", "chrome", "pc_client"] = "auto"
    window_title_contains: str = ""
    input_mode: Literal["background", "foreground"] = "background"
    crusade_part: Literal["auto", "part1", "part2"] = "auto"
    target_area_code: str = ""
    sweep_from_start: bool = False
    clear_strategy: Literal["three_star", "push_only"] = "three_star"
    incomplete_three_star_action: Literal["pause", "skip_next"] = "pause"
    team_build_mode: Literal["auto_power", "player_custom"] = "auto_power"
    dry_run: bool = False
    max_stages: int = Field(default=0, ge=0, le=9999)
    max_ticks: int = Field(default=0, ge=0, le=100000)
    max_consecutive_defeats: int = Field(default=2, ge=1, le=10)
    max_reconnects: int = Field(default=3, ge=0, le=20)
    stuck_timeout_sec: float = Field(default=45.0, ge=10.0, le=600.0)
    enable_wakeup_nav: bool = True
    auto_skip_story: bool = True
    auto_skip_battle_anim: bool = True
    skip_three_star_stages: bool = True
    auto_adjust_team: bool = True
    claim_star_chests: bool = True
    post_action: Literal["none", "return_home", "beep"] = "none"
    poll_interval_sec: float = Field(default=1.2, ge=0.3, le=10.0)
    click_jitter_px: int = Field(default=4, ge=0, le=20)
    save_debug_frames: bool = False
    diamond_guard_enabled: Literal[True] = True
    stamina_policy: Literal["stop"] = "stop"
    daily: DailyRoutineConfig = Field(default_factory=DailyRoutineConfig)


@dataclass
class RunStats:
    """Mutable counters owned exclusively by CrusadeStateMachine / CrusadeRunner."""

    ticks: int = 0
    stages_cleared: int = 0
    skipped_three_star_stages: int = 0
    team_swaps: int = 0
    star_chests_claimed: int = 0
    consecutive_defeats: int = 0
    total_defeats: int = 0
    reconnect_attempts: int = 0
    reconnects_total: int = 0  # whole run; reconnect_attempts resets once back online
    clicks_executed: int = 0
    clicks_dry_run: int = 0
    safety_blocks: int = 0
    sweeps_completed: int = 0
    arena_wins: int = 0
    arena_losses: int = 0
    rewards_claimed_count: int = 0
    active_task_key: str = "crusade"
    last_state: ScreenState = ScreenState.UNKNOWN
    stop_reason: StopReason = StopReason.NONE
    recent_events: list[str] = field(default_factory=list)
    report: ExecutionReport = field(default_factory=ExecutionReport)
