from __future__ import annotations

import re

from .battle_auto import BattleAutoKeeper
from .catalog import CrusadeAreaInfo, CrusadeCatalog, load_crusade_catalog
from .config_loader import CrusadeRules
from .models import (
    ActionKind,
    ActionPlan,
    FrameObservation,
    OcrBox,
    RunConfig,
    RunStats,
    ScreenState,
    StarConditionItem,
    StopReason,
)
from .navigation import close_opening_screens, find_box, navigate_back_to_lobby
from .safety import DiamondSafetyGuard, normalize_text

_BLANK_FRAMES_BEFORE_WAKE = 6
_SWEEP_REWIND_MAX_STEPS = 24


def _is_blank_frame(obs: FrameObservation) -> bool:
    """No readable UI text: single glyphs from the artwork and the scrolling server ticker
    (top band, e.g. 「…将SSR织女的契约调教完成了」) do not count."""
    return not any(
        len(normalize_text(b.text)) >= 2 and not (b.norm_y <= 0.13 and 0.25 <= b.norm_x <= 0.80)
        for b in obs.ocr_boxes
    )

# Pages of other systems: crusade only leaves them (back arrow / home), never acts on them.
_OTHER_PAGE_TITLES = (
    "公会", "公会挖矿", "公会大厅", "公会签到", "竞技", "竞技场", "天命对决", "失控炼成阵", "市集",
    "任务", "信箱", "福利", "背包", "英雄", "合成", "图鉴", "传送门", "契约", "特惠礼包", "好友",
)

_STAGE_WAVE_RE = re.compile(r"^stage[1-9]\d*$")
_PREREQ_STAGE_RE = re.compile(r"通关章节[:：]?(\d+)[-－—–](\d+)\D*?关卡(\d+)")  # raw text: normalize_text drops '-'
_LEVEL_LOCK_RE = re.compile(r"^l?v(\d+)$")
_REQ_LV_TEXT_RE = re.compile(r"达到(\d+)级")
_PEOPLE_LIMIT_RE = re.compile(r"以([1-4])人完成关卡")
_HERO_LV_RE = re.compile(r"^l?v(\d+)$")
# Field hero HUD power line, e.g. 「战力：4250」 (OCR sometimes prefixes a stray digit: 「5战力：54373」).
_FIELD_POWER_RE = re.compile(r"战力(\d{3,})")
# Pages before a fight that carry a 「跳过战斗演出」 switch label (live 2026-12-13 荣耀之巅: taken for a
# battle, the label was clicked 15 times). Their own words say they are not a battle.
PRE_BATTLE_PAGE_CUES = ("今日可挑战次数", "赛季倒数", "防守阵容")
_FIELD_ROI = (0.05, 0.12, 0.66, 0.70)
_SWAP_MAX_ATTEMPTS = 3
# A start tap that took was seen to need up to 12 s to leave the team page (live 2026-12-12, 75
# starts); every second tap at 4 s came while the first was still loading.
_START_RETRY_AFTER_SEC = 15.0
# No-progress rule: this many taps/drags in a row made of at most two distinct actions over more
# than this long means the run is going round in circles (live: 14 min on the battle pause page).
_NO_PROGRESS_WINDOW = 16
_NO_PROGRESS_MIN_SEC = 60.0
_VICTORY_STAR_WAITS = 3
# `< 讨伐` book rows (see `_sweep_pick_from_book`), measured 2026-12-12.
_BOOK_ROW_PITCH = 0.111
_BOOK_ROW1_Y = (0.250, 0.350)
_BOOK_VISIBLE_MAX_Y = 0.840
_BOOK_ROW_TRIES = 2
# One star of 18 is 0.056 of the bar; live full bars read 0.98-0.99, 17/18 read 0.93.
_AREA_BAR_FULL = 0.97
_STAGE_DIGIT_RE = re.compile(r"^[1-9]$")
_DROP_LIMIT_RE = re.compile(r"^\d+/\d+$")

# Live-verified `Fight_team_Anime` 7-circle element bar (`y_norm = 0.177`, 48px pitch, 7th = ALL at 0.958)
_ELEMENT_FILTER_NORM_X: dict[str, float] = {
    "火": 0.706,
    "土": 0.748,
    "风": 0.790,
    "水": 0.833,
    "光": 0.875,
    "暗": 0.917,
}
_ELEMENT_ALL_NORM_X = 0.958
_SUB_CHAPTER_CIRCLE_X0 = 0.175
_SUB_CHAPTER_CIRCLE_PITCH = 0.0528
_SUB_CHAPTER_CIRCLE_Y = 0.950

_ELEMENT_PATTERNS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("火系", "火属性"), "火"),
    (("土系", "土属性", "地系", "地属性"), "土"),
    (("风系", "风属性"), "风"),
    (("水系", "水属性"), "水"),
    (("光系", "光属性"), "光"),
    (("暗系", "暗属性"), "暗"),
)

# Verified against BOTH `Role0_team_Filter` UI prefab labels and `JobData` localized job names
_FILTER_MODAL_PATTERNS: tuple[tuple[tuple[str, ...], tuple[str, ...], str], ...] = (
    (("物攻",), ("物攻",), "物攻"),
    (("魔攻",), ("魔攻",), "魔攻"),
    (("冲锋", "前排攻击", "前排强袭"), ("前排强袭攻击", "冲锋"), "冲锋"),
    (("镇守", "防护"), ("防护", "镇守"), "镇守"),
    (("指定攻击", "狙击", "精准"), ("狙击", "精准"), "精准"),
    (("范围攻击", "毁灭", "轰炸"), ("毁灭", "轰炸"), "轰炸"),
    (("辅助", "应援"), ("辅助", "应援"), "应援"),
)


class CrusadeStateMachine:
    """Declarative priority state machine for Cherry Tale main-story Crusade progression.

    Pure domain component verified against decompiled Unity UI prefabs (`Level_Top_OB`,
    `Level_Main_Select`, `Level_return_Main_new`, `Level_LevelClass_close`, `Role0_team`,
    `Fight_team_Anime`, `Role0_team_Filter`, `Story_PerfromUI`, `Global_TeachSkip`,
    `Global_TextDialog`, `Battle_Main`, `BattleResult_Main`, `BattleFail_Main`,
    `Global_MainUI_UseEnergy`, `Global_NoneStackUI_All`).
    """

    _TOP_LEFT_HEADER_ROI = (0.0, 0.0, 0.26, 0.12)
    _TOP_CURRENCY_BAR_ROI = (0.26, 0.0, 0.80, 0.10)
    _BACKTRACK_CHAPTER_ICON_YS = (0.391, 0.297)

    def __init__(
        self,
        rules: CrusadeRules,
        config: RunConfig,
        *,
        catalog: CrusadeCatalog | None = None,
    ) -> None:
        self._rules = rules
        self._config = config
        self._catalog = catalog if catalog is not None else load_crusade_catalog()
        parsed_targets = self._catalog.parse_area_spec(config.target_area_code)
        self._area_queue: list[CrusadeAreaInfo] = list(parsed_targets)
        self._target_area: CrusadeAreaInfo | None = (
            self._area_queue[-1] if self._area_queue else None
        )
        self._completed_areas: set[str] = set()
        self._guard = DiamondSafetyGuard(rules.safety)
        self._battle_auto = BattleAutoKeeper()
        self.stats = RunStats()

        self._last_frame_hash: str = ""
        self._last_progress_ts: float | None = None
        self._last_click_sig: tuple[ScreenState, str, str] | None = None
        self._last_click_ts: float = -999.0
        self._tap_anywhere_cursor: int = 0
        self._blank_frames: int = 0
        self._blank_wake_taps: int = 0
        self._victory_counted_for_screen: bool = False
        self._victory_star_rechecked: bool = False
        self._victory_star_waits: int = 0
        self._victory_counted_incomplete: bool = False
        # Taps on a book row this run; a tap during the sub-chapter's slide-in can miss (live 4-5).
        self._book_rows_tried: dict[tuple[str, int], int] = {}
        self._advance_note: str = ""
        self._recent_actions: list[tuple[float, str]] = []
        self._just_finished_area: CrusadeAreaInfo | None = None
        self._defeat_counted_for_screen: bool = False

        # Part & Crusade map navigation state
        self._active_part_choice: str = ""
        self._level_blocked_parts: set[str] = set()
        self._current_chapter_locked: bool = False
        self._last_locked_req_lv: int = 0
        self._locked_chapter_backtracks: int = 0
        self._news_clicked_on_crusade_visit: bool = False
        self._crusade_map_attempts: int = 0
        self._advance_to_next_area: bool = False
        self._area_tab_cursor: int = 1  # 0..5 for bottom small-chapter circles 1..6
        self._claimed_chests_on_visit: set[tuple[int, int]] = set()
        self._sweep_rewind_done: bool = not config.sweep_from_start
        self._sweep_rewind_steps: int = 0
        self._pending_select_first_sub_area: bool = False
        self._chapter_list_scrolled_down: bool = False
        self._last_requested_sub_no: int = 0

        # Stage detail (`< 关卡`) 3-star skip, target tracking & condition tracking
        self._last_skipped_3star_title: str = ""
        # `>` clicks repeated because the detail page still showed the same stage (a dropped click).
        self._next_arrow_retries: int = 0
        # Sub-chapters gone back to because the next one asks for a stage there (`通关章节：5-2…关卡6`).
        self._prereq_backtracks: int = 0
        self._stage_detail_next_clicks: int = 0
        self._active_stage_area: CrusadeAreaInfo | None = None
        self._active_stage_no: int = 0
        self._active_stage_title: str = ""
        self._attempted_incomplete_stages: set[tuple[str, int]] = set()
        self._attempted_incomplete_titles: set[str] = set()

        # Team prep (`Role0_team`) requirement & auto-swap state
        self._pending_req_elements: list[str] = []
        self._pending_req_filters: list[tuple[tuple[str, ...], str]] = []
        self._pending_req_hero_names: list[str] = []
        self._pending_max_team_size: int = 0
        self._team_checked_elements: set[str] = set()
        self._team_checked_filters: set[str] = set()
        self._team_swap_phase: str = "need_filter"
        self._active_check_target: str = ""
        self._active_filter_candidates: tuple[str, ...] = ()
        self._filter_reset_clicked: bool = False
        self._filter_option_clicked: bool = False
        self._toggled_element_icon: str = ""
        self._pre_deploy_power: str = ""
        self._one_touch_clicked_for_stage: bool = False
        self._start_clicks_in_session: int = 0
        self._empty_team_retry_done: bool = False
        self._undeploy_slot_cursor: int = 0
        self._swap_attempts: int = 0
        self._last_start_click_ts: float = -1e9
        self._one_touch_settle: int = 0
        self._one_touch_last_sig: tuple[int, ...] | None = None

        self._stage_prep_same_hash: str = ""
        self._stage_prep_clicks_on_hash: int = 0

    @property
    def guard(self) -> DiamondSafetyGuard:
        return self._guard

    def _screen_text_joined(self, observation: FrameObservation) -> str:
        return " ".join(normalize_text(b.text) for b in observation.ocr_boxes)

    def _has_any_phrase(self, joined: str, phrases: list[str]) -> str | None:
        for phrase in phrases:
            norm = normalize_text(phrase)
            if norm and norm in joined:
                return phrase
        return None

    def _in_roi(self, box: OcrBox, roi: tuple[float, float, float, float] | None) -> bool:
        if roi is None:
            return True
        x1, y1, x2, y2 = roi
        return x1 <= box.norm_x <= x2 and y1 <= box.norm_y <= y2

    def _is_in_top_left_header(self, box: OcrBox) -> bool:
        roi = self._rules.roi_hints.get("top_left_header", self._TOP_LEFT_HEADER_ROI)
        return self._in_roi(box, roi)

    def _is_in_top_currency_bar(self, box: OcrBox) -> bool:
        roi = self._rules.roi_hints.get("top_currency_bar", self._TOP_CURRENCY_BAR_ROI)
        return self._in_roi(box, roi)

    def _top_left_back_px(self, observation: FrameObservation) -> tuple[int, int]:
        for b in observation.ocr_boxes:
            if self._is_in_top_left_header(b):
                return b.bbox.center
        vp = observation.viewport
        return (vp.left + int(round(0.05 * vp.width)), vp.top + int(round(0.042 * vp.height)))

    def _find_button(
        self,
        observation: FrameObservation,
        candidates: list[str],
        *,
        exact: bool = True,
        roi_key: str | None = None,
        exclude_substrings: tuple[str, ...] = (),
        allow_top_header: bool = False,
    ) -> tuple[OcrBox, str] | None:
        roi = self._rules.roi_hints.get(roi_key) if roi_key else None
        norm_excludes = tuple(normalize_text(x) for x in exclude_substrings if normalize_text(x))

        passes = [roi, None] if roi is not None else [None]
        for active_roi in passes:
            for label in candidates:
                target_norm = normalize_text(label)
                if not target_norm:
                    continue
                matches: list[OcrBox] = []
                for box in observation.ocr_boxes:
                    if self._is_in_top_currency_bar(box):
                        continue
                    if not allow_top_header and self._is_in_top_left_header(box):
                        continue
                    if not self._in_roi(box, active_roi):
                        continue
                    b_norm = normalize_text(box.text)
                    if not b_norm:
                        continue
                    if any(ex in b_norm for ex in norm_excludes):
                        continue
                    if exact:
                        if b_norm == target_norm:
                            matches.append(box)
                    else:
                        if target_norm in b_norm:
                            matches.append(box)
                if matches:
                    best = max(matches, key=lambda b: b.confidence)
                    return best, label
        return None

    def parse_team_requirements(
        self,
        star_conditions: tuple[StarConditionItem, ...],
    ) -> tuple[list[str], list[tuple[tuple[str, ...], str]], list[str], int]:
        """Extract unmet `(elements, filter_specs, hero_names, max_team_size)` from `星等条件`."""
        elements: list[str] = []
        filters: list[tuple[tuple[str, ...], str]] = []
        hero_names: list[str] = []
        max_team_size = 0

        for cond in star_conditions:
            if cond.achieved:
                continue
            norm = normalize_text(cond.text)
            if not norm:
                continue

            m_limit = _PEOPLE_LIMIT_RE.search(norm)
            if m_limit:
                lim = int(m_limit.group(1))
                max_team_size = lim if max_team_size == 0 else min(max_team_size, lim)

            for triggers, elem in _ELEMENT_PATTERNS:
                if any(t in norm for t in triggers) and elem not in elements:
                    elements.append(elem)

            for triggers, btn_candidates, canonical in _FILTER_MODAL_PATTERNS:
                if "不能有" in norm:
                    continue
                if any(t in norm for t in triggers):
                    spec = (btn_candidates, canonical)
                    if spec not in filters:
                        filters.append(spec)

            named_hero = self._catalog.extract_named_hero_from_condition(cond.text)
            if named_hero is not None:
                if named_hero.name not in hero_names:
                    hero_names.append(named_hero.name)
                if named_hero.element in _ELEMENT_FILTER_NORM_X and named_hero.element not in elements:
                    elements.append(named_hero.element)

        return elements, filters, hero_names, max_team_size

    def _reset_team_prep_session(self) -> None:
        self._team_checked_elements.clear()
        self._team_checked_filters.clear()
        self._team_swap_phase = "need_filter"
        self._active_check_target = ""
        self._active_filter_candidates = ()
        self._filter_reset_clicked = False
        self._filter_option_clicked = False
        self._toggled_element_icon = ""
        self._pre_deploy_power = ""
        self._one_touch_clicked_for_stage = False
        self._start_clicks_in_session = 0
        self._empty_team_retry_done = False
        self._swap_attempts = 0
        self._undeploy_slot_cursor = 0
        self._one_touch_settle = 0
        self._one_touch_last_sig = None

    def _record_attempted_incomplete_stage(self) -> None:
        if self._active_stage_area is not None and self._active_stage_no > 0:
            self._attempted_incomplete_stages.add(
                (self._area_key(self._active_stage_area), self._active_stage_no)
            )
        if self._active_stage_title:
            self._attempted_incomplete_titles.add(self._active_stage_title)

    def _should_skip_stage_stars(
        self,
        stars: tuple[StarConditionItem, ...],
        area: CrusadeAreaInfo | None,
        stage_no: int,
        stage_title: str,
        *,
        check_attempted: bool = True,
    ) -> tuple[bool, str]:
        """Decide whether a stage in `< 关卡` / `< 组队` should be skipped without spending stamina."""
        if (
            (self._config.skip_three_star_stages or self._config.sweep_from_start)
            and len(stars) >= 3
            and all(c.achieved for c in stars)
        ):
            # Checked first so the log tells a finished stage apart from one merely fought already.
            return True, "已满 3/3 星，跳过不重复打"
        if check_attempted and (
            (
                area is not None
                and stage_no > 0
                and (self._area_key(area), stage_no) in self._attempted_incomplete_stages
            )
            or (stage_title and stage_title in self._attempted_incomplete_titles)
        ):
            return True, "本轮已经打过该关（按设定不重打，跳往下一关）"

        if len(stars) < 3:
            return False, ""

        earned_count = sum(1 for c in stars if c.achieved)
        if self._config.clear_strategy == "push_only" and not self._config.sweep_from_start:
            if stars[0].achieved or earned_count >= 1:
                return True, f"已通关（当前 {earned_count}/3 星，按「推图优先」不重复攻打）"
            return False, ""

        if (self._config.skip_three_star_stages or self._config.sweep_from_start) and earned_count == 3:
            return True, "已满 3/3 星，跳过不重复打"

        return False, ""

    def _detect_wrong_subpage_header(self, observation: FrameObservation) -> tuple[OcrBox, str] | None:
        """Check if top-left `ReturnBtn_Root` shows a non-Crusade mode (e.g. `< 挑战关卡`)."""
        for header in self._rules.wrong_subpage_headers:
            h_norm = normalize_text(header)
            if not h_norm:
                continue
            for box in observation.ocr_boxes:
                if not self._is_in_top_left_header(box):
                    continue
                b_norm = normalize_text(box.text)
                if b_norm == h_norm or h_norm in b_norm:
                    return box, header
        return None

    def _detect_new_hero_splash(self, observation: FrameObservation) -> str | None:
        """Detect full-screen `Gacha` new/milestone hero acquisition splash (e.g. `SSR / New铁钩船长 / 虎克`)."""
        left_hero_name: str | None = None
        has_rarity_or_new_title = False
        for b in observation.ocr_boxes:
            if b.norm_x > 0.34:
                continue
            norm = normalize_text(b.text)
            if not norm:
                continue
            if 0.05 <= b.norm_y <= 0.45 and (
                norm in {"ssr", "sr", "osr", "ur"}
                or (norm.startswith("new") and len(norm) >= 4)
            ):
                has_rarity_or_new_title = True
            if 0.25 <= b.norm_y <= 0.55:
                hero = self._catalog.lookup_hero(b.text)
                if hero is not None and normalize_text(hero.name) == norm:
                    left_hero_name = hero.name
        if left_hero_name and has_rarity_or_new_title:
            return f"获得英雄展示:{left_hero_name}"
        return None

    def _has_top_left_header_word(self, observation: FrameObservation, word: str) -> bool:
        w_norm = normalize_text(word)
        for box in observation.ocr_boxes:
            if not self._is_in_top_left_header(box):
                continue
            b_norm = normalize_text(box.text)
            if b_norm == w_norm or (w_norm in b_norm and "购买" not in b_norm):
                return True
        return False

    def _is_battle_victory_screen(
        self, observation: FrameObservation, joined: str
    ) -> tuple[str | None, tuple[OcrBox, str] | None]:
        """Detect `BattleResult_Main` (where '胜利' is a sprite, localized texts are 获得经验/获得道具/下一关)."""
        if "星等条件" in joined and ("战斗准备" in joined or "扫荡" in joined):
            # Stage detail page: 「可以获得经验书。」 holds 获得经验 (live 2026-12-12).
            return None, None
        next_btn = self._find_button(
            observation,
            self._rules.buttons.next_stage,
            exact=True,
            roi_key="bottom_actions",
            exclude_substrings=("无下一关", "自动进入"),
        )
        strong_phrases = [p for p in self._rules.victory_phrases if normalize_text(p) != "胜利"]
        strong_hit = self._has_any_phrase(joined, strong_phrases)
        if strong_hit is not None:
            return strong_hit, next_btn
        if next_btn is not None:
            return next_btn[1], next_btn
        for box in observation.ocr_boxes:
            if normalize_text(box.text) in ("胜利", "战斗胜利"):
                return box.text, next_btn
        return None, None

    def _chapter_column_drag(self, vp: Rect, reason: str) -> ActionPlan:
        """Scroll the `< 讨伐` chapter column so the chapters above come into view."""
        return ActionPlan(
            kind=ActionKind.DRAG,
            state=ScreenState.CRUSADE_MAP,
            reason=reason,
            # Start low on the column itself: the 5-1 map has a 「启程献礼」 gift button at (0.111, 0.367)
            # and the guard refused a drag starting at (0.055, 0.40) next to it (live 2026-12-12).
            target_px=vp.to_px(0.030, 0.46),
            drag_to_px=vp.to_px(0.030, 0.82),
            target_label="左侧章节栏",
            wait_sec=self._rules.timings.post_click_delay_sec,
        )

    def _sweep_rewind_gave_up(self, code: str) -> ActionPlan:
        return ActionPlan(
            kind=ActionKind.STOP,
            state=ScreenState.CRUSADE_MAP,
            reason=f"从头查漏补星：翻了 {_SWEEP_REWIND_MAX_STEPS} 次章节栏仍回不到 1-1（停在 {code}），安全停机",
            stop_reason=StopReason.STUCK_TIMEOUT,
        )

    def _is_battle_defeat_screen(self, observation: FrameObservation, joined: str) -> str | None:
        """Detect `BattleFail_Main` (explicit defeat phrase or STATS/Redo/EXIT without victory text)."""
        hit = self._has_any_phrase(joined, self._rules.defeat_phrases)
        if hit is not None:
            return hit

        bottom_norms = {
            normalize_text(b.text)
            for b in observation.ocr_boxes
            if b.norm_y >= 0.72 and not self._is_in_top_left_header(b)
        }
        if {"redo", "exit"}.issubset(bottom_norms) or (
            "redo" in bottom_norms and "stats" in bottom_norms
        ):
            vic_hit, _ = self._is_battle_victory_screen(observation, joined)
            if vic_hit is None:
                return "Redo/EXIT 战败结算栏"
        return None

    def _detect_active_battle(self, observation: FrameObservation, joined: str) -> str | None:
        """Detect `Battle_Main` via combat phrases or HUD (`Stage 1..9` top-left, `Auto` bottom-left)."""
        hit = self._has_any_phrase(joined, self._rules.battle_active_phrases)
        if hit is not None and not any(normalize_text(k) in joined for k in PRE_BATTLE_PAGE_CUES):
            return hit
        for box in observation.ocr_boxes:
            b_norm = normalize_text(box.text)
            if b_norm == "auto" and box.norm_x <= 0.22 and box.norm_y >= 0.72:
                return "Auto 战斗栏"
            if _STAGE_WAVE_RE.match(b_norm) and box.norm_x <= 0.32 and box.norm_y <= 0.22:
                return box.text
        return None

    def _find_story_icon_skip(
        self, observation: FrameObservation, joined: str
    ) -> tuple[tuple[int, int], OcrBox] | None:
        """Locate icon-only `SkipBtn` on `Story_PerfromUI` from `BtnGroup` `OFF`/`ON` anchor."""
        if self._guard.screen_has_any_spend_keyword(observation):
            return None
        if any(self._is_in_top_left_header(b) for b in observation.ocr_boxes):
            return None

        non_story_markers = (
            self._rules.safety.lobby_marker_phrases
            + self._rules.crusade_map_phrases
            + self._rules.stage_prep_phrases
            + self._rules.buttons.start_battle
            + self._rules.buttons.ready_battle
            + self._rules.buttons.enter_crusade
            + self._rules.buttons.enter_adventure
            + ["挑战关卡", "素材关卡", "辉煌航迹", "获得经验", "获得道具", "下一关"]
        )
        if self._has_any_phrase(joined, non_story_markers) is not None:
            return None

        roi = self._rules.roi_hints.get("story_btn_group", (0.58, 0.70, 0.86, 0.88))
        vp = observation.viewport
        for box in observation.ocr_boxes:
            if not self._in_roi(box, roi):
                continue
            b_norm = normalize_text(box.text)
            if b_norm not in ("off", "on"):
                continue
            dx_ratio = 0.206 if b_norm == "off" else 0.231
            raw_tx = box.bbox.center[0] + int(round(dx_ratio * vp.width))
            min_tx = vp.left + int(round(0.88 * vp.width))
            max_tx = vp.right - int(round(0.02 * vp.width))
            tx = min(max(raw_tx, min_tx), max_tx)
            ty = box.bbox.center[1]
            return (tx, ty), box
        return None

    def _decide_team_filter_modal(
        self, observation: FrameObservation, joined: str
    ) -> ActionPlan | None:
        """Operate `Role0_team_Filter` (`筛选` modal) for attack-type / job star conditions."""
        norms = {normalize_text(b.text) for b in observation.ocr_boxes if b.text}
        if not ("筛选" in norms and "重置" in norms and ("确定" in norms or "确认" in norms)):
            return None

        target_term = self._active_check_target
        if not target_term:
            confirm = self._find_button(observation, self._rules.buttons.confirm_non_spend, exact=True)
            if confirm is not None:
                box, label = confirm
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=ScreenState.TEAM_FILTER,
                    reason="关闭筛选弹窗返回编队",
                    target_px=box.bbox.center,
                    target_label=label,
                    wait_sec=self._rules.timings.post_click_delay_sec,
                    matched_box=box,
                )
            return None

        if not self._filter_reset_clicked:
            reset_btn = self._find_button(observation, ["重置"], exact=True)
            if reset_btn is not None:
                box, label = reset_btn
                self._filter_reset_clicked = True
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=ScreenState.TEAM_FILTER,
                    reason=f"筛选弹窗先点击「{label}」清空旧筛选条件",
                    target_px=box.bbox.center,
                    target_label=label,
                    wait_sec=0.7,
                    matched_box=box,
                )

        if not self._filter_option_clicked:
            candidates = list(self._active_filter_candidates) if self._active_filter_candidates else [target_term]
            opt = self._find_button(observation, candidates, exact=False)
            if opt is not None:
                box, matched_label = opt
                self._filter_option_clicked = True
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=ScreenState.TEAM_FILTER,
                    reason=f"筛选弹窗勾选三星条件所需的「{matched_label}」",
                    target_px=box.bbox.center,
                    target_label=matched_label,
                    wait_sec=0.7,
                    matched_box=box,
                )
            # Option text not found -> mark filter checked so we don't loop
            self._team_checked_filters.add(target_term)
            self._filter_option_clicked = True

        confirm = self._find_button(observation, self._rules.buttons.confirm_non_spend, exact=True)
        if confirm is not None:
            box, label = confirm
            self._team_swap_phase = "inspect_filtered"
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=ScreenState.TEAM_FILTER,
                reason=f"已选择「{target_term}」，点击「{label}」查看符合条件的角色列表",
                target_px=box.bbox.center,
                target_label=label,
                wait_sec=self._rules.timings.post_click_delay_sec,
                matched_box=box,
            )
        return None

    def _find_team_power_str(self, observation: FrameObservation) -> str:
        for b in observation.ocr_boxes:
            if 0.42 <= b.norm_x <= 0.65 and 0.78 <= b.norm_y <= 0.90:
                norm = normalize_text(b.text)
                if norm.isdigit():
                    return norm
        return ""

    def _find_lowest_deployed_hero_px(self, observation: FrameObservation) -> tuple[tuple[int, int], str]:
        """Locate a deployed hero's clickable `Role_Btn` body on the left/center formation field."""
        vp = observation.viewport
        # The HUD power line above each field hero reads reliably (the Lv line often comes out as
        # 「+Lv.28★」/「Ly28★南」, and the old fixed fallback spots were off the field - live
        # 2026-12-12 the 2-1-4 wind swap never happened). Tapping a field hero takes it off.
        powered = self._field_hero_powers(observation)
        if powered:
            power, pbox = powered[self._undeploy_slot_cursor % len(powered)]
            self._undeploy_slot_cursor += 1
            ty = min(pbox.bbox.center[1] + int(round(0.12 * vp.height)), vp.top + int(round(0.75 * vp.height)))
            return (pbox.bbox.center[0], ty), f"战力 {power} 的角色"
        lv_candidates: list[tuple[int, OcrBox]] = []
        for b in observation.ocr_boxes:
            if not (0.05 <= b.norm_x <= 0.66 and 0.12 <= b.norm_y <= 0.68):
                continue
            m = _HERO_LV_RE.match(normalize_text(b.text))
            if m:
                lv_candidates.append((int(m.group(1)), b))

        if lv_candidates:
            lv_candidates.sort(key=lambda item: item[0])
            pick_lv, pick_box = lv_candidates[self._undeploy_slot_cursor % len(lv_candidates)]
            self._undeploy_slot_cursor += 1
            ty = min(
                pick_box.bbox.center[1] + int(round(0.13 * vp.height)),
                vp.top + int(round(0.75 * vp.height)),
            )
            return (pick_box.bbox.center[0], ty), f"Lv.{pick_lv}"

        # Fallback formation slot anchors on the 5-hero isometric grid (back/side slots first)
        fallback_slots = (
            (0.18, 0.46),
            (0.18, 0.64),
            (0.36, 0.55),
            (0.36, 0.36),
            (0.54, 0.46),
        )
        nx, ny = fallback_slots[self._undeploy_slot_cursor % len(fallback_slots)]
        self._undeploy_slot_cursor += 1
        return (
            vp.left + int(round(nx * vp.width)),
            vp.top + int(round(ny * vp.height)),
        ), "场上末位角色"

    def _field_hero_powers(self, observation: FrameObservation) -> list[tuple[int, OcrBox]]:
        """(power, box) of each field hero's HUD power line, weakest first."""
        x0, y0, x1, y1 = _FIELD_ROI
        out: list[tuple[int, OcrBox]] = []
        for b in observation.ocr_boxes:
            if not (x0 <= b.norm_x <= x1 and y0 <= b.norm_y <= y1):
                continue
            m = _FIELD_POWER_RE.search(normalize_text(b.text))
            if m:
                out.append((int(m.group(1)), b))
        return sorted(out, key=lambda item: item[0])

    def _is_filtered_hero_already_in_team(self, observation: FrameObservation) -> bool:
        """Return True if any hero in the filtered right-hand list is already deployed on the team."""
        if any(c.is_deployed for c in observation.hero_cards):
            return True
        field_heroes = {
            h.name
            for b in observation.ocr_boxes
            if 0.04 <= b.norm_x <= 0.66
            and 0.10 <= b.norm_y <= 0.78
            for h in (self._catalog.lookup_hero(b.text),)
            if h is not None
        }
        field_norms = {
            normalize_text(b.text)
            for b in observation.ocr_boxes
            if 0.04 <= b.norm_x <= 0.66
            and 0.10 <= b.norm_y <= 0.78
            and len(normalize_text(b.text)) >= 2
            and not _HERO_LV_RE.match(normalize_text(b.text))
        }
        for card in observation.hero_cards:
            card_hero = self._catalog.lookup_hero(card.label)
            if card_hero is not None and card_hero.name in field_heroes:
                return True
            c_norm = normalize_text(card.label)
            if len(c_norm) >= 2 and not c_norm.startswith("战力") and c_norm in field_norms:
                return True
        return False

    def _field_hero_satisfying(
        self, observation: FrameObservation, *, req_kind: str, canonical_target: str
    ) -> str | None:
        """Zero-click check against decompiled 300-hero attribute index using field HUD names."""
        if self._pending_req_hero_names:
            wanted = {normalize_text(n) for n in self._pending_req_hero_names}
            for b in observation.ocr_boxes:
                if not (0.04 <= b.norm_x <= 0.66 and 0.10 <= b.norm_y <= 0.78):
                    continue
                hero = self._catalog.lookup_hero(b.text)
                if hero is not None and normalize_text(hero.name) in wanted:
                    return hero.name
                if normalize_text(b.text) in wanted:
                    return b.text
            return None

        for b in observation.ocr_boxes:
            if not (0.04 <= b.norm_x <= 0.66 and 0.10 <= b.norm_y <= 0.78):
                continue
            hero = self._catalog.lookup_hero(b.text)
            if hero is None:
                continue
            if req_kind == "elem" and hero.element == canonical_target:
                return hero.name
            if req_kind == "filt" and (
                hero.attack_type == canonical_target or hero.job == canonical_target
            ):
                return hero.name
        return None

    def _pick_preferred_card(self, observation: FrameObservation):
        if self._pending_req_hero_names:
            wanted = {normalize_text(n) for n in self._pending_req_hero_names}
            for c in observation.hero_cards:
                hero = self._catalog.lookup_hero(c.label)
                if (hero is not None and normalize_text(hero.name) in wanted) or (
                    normalize_text(c.label) in wanted
                ):
                    return c
        for c in observation.hero_cards:
            if not c.is_deployed:
                return c
        return observation.hero_cards[0]

    def _decide_stage_prep(
        self, observation: FrameObservation, start_box: OcrBox, start_label: str
    ) -> ActionPlan:
        """Handle `Role0_team` + `Fight_team_Anime`: 3-star guard, one-touch/custom team, requirement swap, and start."""
        # 0. If `从头查漏补星` was requested while standing inside `< 组队`, back out to `< 讨伐` to rewind to 1-1 first
        if self._config.sweep_from_start and not self._sweep_rewind_done:
            back_px = self._top_left_back_px(observation)
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=ScreenState.STAGE_PREP,
                reason="从头查漏补星模式：先从编队页返回讨伐地图以便回退至第 1 章 1-1",
                target_px=back_px,
                target_label="返回(回退1-1)",
                wait_sec=self._rules.timings.post_click_delay_sec,
            )

        # 1. If `Role0_team` shows stage already satisfies skip rule (e.g. 3/3 stars or push_only already cleared), back out!
        should_skip, skip_why = self._should_skip_stage_stars(
            observation.star_conditions,
            self._active_stage_area,
            self._active_stage_no,
            self._active_stage_title,
            # Not here: right after 「战斗开始」 the team page lingers a frame or two while the battle
            # loads, and a back tap then would abort the fight (live 2026-12-12). The detail page
            # (`< 关卡`) is where an already-fought stage gets skipped.
            check_attempted=False,
        )
        if should_skip:
            self.stats.skipped_three_star_stages += 1
            self._pending_req_elements.clear()
            self._pending_req_filters.clear()
            self._pending_req_hero_names.clear()
            self._pending_max_team_size = 0
            self._reset_team_prep_session()
            back_px = self._top_left_back_px(observation)
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=ScreenState.STAGE_PREP,
                reason=f"检测到当前备战关卡{skip_why}，点击左上角返回选关",
                target_px=back_px,
                target_label="返回(跳过本关)",
                wait_sec=self._rules.timings.post_click_delay_sec,
            )

        # 2. Populate requirements from `Role0_team`'s left-hand `星等条件` if not already set from `< 关卡`
        if (
            not self._pending_req_elements
            and not self._pending_req_filters
            and not self._pending_max_team_size
            and observation.star_conditions
        ):
            elems, filts, h_names, max_sz = self.parse_team_requirements(observation.star_conditions)
            self._pending_req_elements = elems
            self._pending_req_filters = filts
            self._pending_req_hero_names = h_names
            self._pending_max_team_size = max_sz

        # 2.5 Base team strategy: `一键组队（战力优先）` vs `玩家自选阵容`
        if (
            self._config.team_build_mode == "auto_power"
            and not self._one_touch_clicked_for_stage
            and self._rules.buttons.one_touch_team
        ):
            auto_team = self._find_button(
                observation,
                self._rules.buttons.one_touch_team,
                exact=True,
                roi_key="bottom_actions",
            )
            if auto_team is not None:
                t_box, t_label = auto_team
                self._one_touch_clicked_for_stage = True
                self._toggled_element_icon = ""
                self._one_touch_settle = 1
                self._one_touch_last_sig = None  # the pre-click line-up must not count as "settled"
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=ScreenState.STAGE_PREP,
                    reason=f"推图阵容策略为「一键组队（战力优先）」，先点击「{t_label}」上阵最高战力主力",
                    target_px=t_box.bbox.center,
                    target_label=t_label,
                    wait_sec=self._rules.timings.post_click_delay_sec,
                    matched_box=t_box,
                )
            self._one_touch_clicked_for_stage = True

        # 2.6 Let the one-touch line-up settle: a frame grabbed mid-animation still shows the old
        # team, and the catalog pre-check then "finds" a hero who is about to leave (live
        # 2026-12-12 2-2-2: 唐吉诃德 from the previous stage → wind marked met → fought without
        # wind). Wait until the field power lines read the same twice in a row.
        if self._one_touch_settle:
            sig = tuple(p for p, _ in self._field_hero_powers(observation))
            if sig != self._one_touch_last_sig and self._one_touch_settle <= 4:
                self._one_touch_settle += 1
                self._one_touch_last_sig = sig
                return ActionPlan(
                    kind=ActionKind.WAIT,
                    state=ScreenState.STAGE_PREP,
                    reason="等待「一键组队」换人动画结束、场上阵容稳定后再核对三星条件",
                    wait_sec=0.6,
                )
            self._one_touch_settle = 0

        # 3. Auto-check & swap team for unmet element/type/people-limit star conditions
        if self._config.auto_adjust_team:
            for _ in range(5):
                next_elem = next(
                    (e for e in self._pending_req_elements if e not in self._team_checked_elements),
                    None,
                )
                next_filt_spec = (
                    None
                    if next_elem is not None
                    else next(
                        (
                            spec
                            for spec in self._pending_req_filters
                            if spec[1] not in self._team_checked_filters
                        ),
                        None,
                    )
                )
                req_kind = "elem" if next_elem is not None else ("filt" if next_filt_spec is not None else "")
                req_target = next_elem or (next_filt_spec[1] if next_filt_spec is not None else "")
                if not req_target:
                    break

                # Zero-click pre-verification via decompiled 300-hero attribute catalog!
                if self._team_swap_phase == "need_filter":
                    matched_field_hero = self._field_hero_satisfying(
                        observation, req_kind=req_kind, canonical_target=req_target
                    )
                    if matched_field_hero is not None:
                        if req_kind == "elem":
                            self._team_checked_elements.add(req_target)
                        else:
                            self._team_checked_filters.add(req_target)
                        continue

                vp = observation.viewport
                if self._active_check_target != req_target:
                    self._active_check_target = req_target
                    self._active_filter_candidates = (
                        next_filt_spec[0] if next_filt_spec is not None else (req_target,)
                    )
                    self._team_swap_phase = "need_filter"
                    self._filter_reset_clicked = False
                    self._filter_option_clicked = False

                def _element_bar_y() -> int:
                    sort_anchor = self._find_button(
                        observation,
                        ["选别", "筛选", "等级", "战力", "稀有度", "降序", "升序"],
                        exact=False,
                    )
                    if sort_anchor is not None and 0.65 <= sort_anchor[0].norm_x <= 0.99:
                        return sort_anchor[0].bbox.center[1] + int(round(0.056 * vp.height))
                    return vp.top + int(round(0.177 * vp.height))

                def _mark_current_req_done() -> None:
                    if req_kind == "elem":
                        self._team_checked_elements.add(req_target)
                    else:
                        self._team_checked_filters.add(req_target)
                    self._team_swap_phase = "need_filter"
                    self._active_check_target = ""
                    self._active_filter_candidates = ()

                if self._team_swap_phase == "need_filter":
                    if req_kind == "elem" and req_target in _ELEMENT_FILTER_NORM_X:
                        bar_y = _element_bar_y()
                        if self._toggled_element_icon and self._toggled_element_icon != req_target:
                            prev_elem = self._toggled_element_icon
                            self._toggled_element_icon = ""
                            all_x = vp.left + int(round(_ELEMENT_ALL_NORM_X * vp.width))
                            return ActionPlan(
                                kind=ActionKind.CLICK,
                                state=ScreenState.STAGE_PREP,
                                reason=f"重置上一项「{prev_elem}」属性筛选至全属性，准备核对下一项三星条件",
                                target_px=(all_x, bar_y),
                                target_label="重置全属性筛选",
                                wait_sec=0.7,
                            )
                        bar_x = vp.left + int(round(_ELEMENT_FILTER_NORM_X[req_target] * vp.width))
                        self._toggled_element_icon = req_target
                        self._team_swap_phase = "inspect_filtered"
                        return ActionPlan(
                            kind=ActionKind.CLICK,
                            state=ScreenState.STAGE_PREP,
                            reason=(
                                f"本关未达成三星条件要求「{req_target}」系英雄，"
                                f"点击右侧「{req_target}」属性图标核对当前队伍"
                            ),
                            target_px=(bar_x, bar_y),
                            target_label=f"筛选({req_target}系)",
                            wait_sec=self._rules.timings.post_click_delay_sec,
                        )

                    # Open `选别` (`Role0_team_Filter`, whose `重置` also clears any element toggle)
                    self._toggled_element_icon = ""
                    filter_btn = self._find_button(
                        observation, self._rules.buttons.team_filter, exact=False
                    )
                    f_px = (
                        filter_btn[0].bbox.center
                        if filter_btn is not None
                        else (
                            vp.left + int(round(0.732 * vp.width)),
                            vp.top + int(round(0.256 * vp.height)),
                        )
                    )
                    return ActionPlan(
                        kind=ActionKind.CLICK,
                        state=ScreenState.STAGE_PREP,
                        reason=f"本关三星条件要求「{req_target}」，点击「选别」打开角色筛选",
                        target_px=f_px,
                        target_label="选别",
                        wait_sec=self._rules.timings.post_click_delay_sec,
                    )

                if self._team_swap_phase == "inspect_filtered":
                    if not observation.hero_cards:
                        _mark_current_req_done()
                        continue
                    already_ok = (
                        any(
                            c.is_deployed
                            and normalize_text(c.label)
                            in {normalize_text(n) for n in self._pending_req_hero_names}
                            for c in observation.hero_cards
                        )
                        if self._pending_req_hero_names
                        else self._is_filtered_hero_already_in_team(observation)
                    )
                    if already_ok:
                        _mark_current_req_done()
                        rem_e = [e for e in self._pending_req_elements if e not in self._team_checked_elements]
                        rem_f = [
                            s for s in self._pending_req_filters if s[1] not in self._team_checked_filters
                        ]
                        if not rem_e and not rem_f and not (0 < self._pending_max_team_size < 5):
                            if self._config.incomplete_three_star_action == "skip_next":
                                self._record_attempted_incomplete_stage()
                            return ActionPlan(
                                kind=ActionKind.CLICK,
                                state=ScreenState.STAGE_PREP,
                                reason=f"核对完成：当前队伍中已有「{req_target}」角色，无需换人，点击「{start_label}」！",
                                target_px=start_box.bbox.center,
                                target_label=start_label,
                                wait_sec=self._rules.timings.post_click_delay_sec,
                                matched_box=start_box,
                            )
                        continue

                    # Team lacks this required attribute! Check if team already has 5 deployed heroes
                    lv_count = max(
                        sum(
                            1
                            for b in observation.ocr_boxes
                            if 0.05 <= b.norm_x <= 0.66
                            and 0.12 <= b.norm_y <= 0.68
                            and _HERO_LV_RE.match(normalize_text(b.text))
                        ),
                        len(self._field_hero_powers(observation)),
                    )
                    slot_cap = (
                        self._pending_max_team_size
                        if 0 < self._pending_max_team_size < 5
                        else 5
                    )
                    if lv_count >= slot_cap:
                        undep_px, undep_desc = self._find_lowest_deployed_hero_px(observation)
                        self._team_swap_phase = "deploy_top_card"
                        return ActionPlan(
                            kind=ActionKind.CLICK,
                            state=ScreenState.STAGE_PREP,
                            reason=(
                                f"当前队伍缺少「{req_target}」角色且人数已达上限 ({lv_count}/{slot_cap})，"
                                f"先点击下阵 {undep_desc} 腾出空位"
                            ),
                            target_px=undep_px,
                            target_label=f"下阵({undep_desc})",
                            wait_sec=self._rules.timings.post_click_delay_sec,
                        )
                    top_card = self._pick_preferred_card(observation)
                    self._pre_deploy_power = self._find_team_power_str(observation)
                    self._team_swap_phase = "verify_after_deploy"
                    self.stats.team_swaps += 1
                    return ActionPlan(
                        kind=ActionKind.CLICK,
                        state=ScreenState.STAGE_PREP,
                        reason=f"当前队伍缺少「{req_target}」角色，点击上阵右侧角色（{top_card.label}）",
                        target_px=top_card.center_px,
                        target_label=f"上阵({top_card.label})",
                        wait_sec=self._rules.timings.post_click_delay_sec,
                    )

                if self._team_swap_phase == "verify_or_undeploy":
                    now_power = self._find_team_power_str(observation)
                    deployed_ok = self._is_filtered_hero_already_in_team(observation) or (
                        bool(now_power) and bool(self._pre_deploy_power) and now_power != self._pre_deploy_power
                    )
                    if deployed_ok:
                        _mark_current_req_done()
                        continue
                    undep_px, undep_desc = self._find_lowest_deployed_hero_px(observation)
                    self._team_swap_phase = "deploy_top_card"
                    return ActionPlan(
                        kind=ActionKind.CLICK,
                        state=ScreenState.STAGE_PREP,
                        reason=(
                            f"队伍已满无法直接上阵「{req_target}」角色，"
                            f"先点击下阵 {undep_desc} 腾出位置"
                        ),
                        target_px=undep_px,
                        target_label=f"下阵({undep_desc})",
                        wait_sec=self._rules.timings.post_click_delay_sec,
                    )

                if self._team_swap_phase == "verify_after_deploy":
                    # Only a gold-framed card in the filtered list proves the swap happened.
                    if self._is_filtered_hero_already_in_team(observation):
                        _mark_current_req_done()
                        continue
                    if self._swap_attempts + 1 >= _SWAP_MAX_ATTEMPTS:
                        _mark_current_req_done()
                        self.stats.report.record_task(
                            "crusade",
                            status="partial",
                            skip_reason=(
                                f"{self._active_stage_title or '当前关'}：试了 {_SWAP_MAX_ATTEMPTS} 次都没能把"
                                f"「{req_target}」角色换上场，这一条三星条件本轮未满足"
                            ),
                        )
                        continue
                    self._swap_attempts += 1
                    if self._field_hero_powers(observation):
                        undep_px, undep_desc = self._find_lowest_deployed_hero_px(observation)
                        self._team_swap_phase = "deploy_top_card"
                        return ActionPlan(
                            kind=ActionKind.CLICK,
                            state=ScreenState.STAGE_PREP,
                            reason=(
                                f"「{req_target}」角色还没上场（第 {self._swap_attempts} 次重试），"
                                f"先点击下阵{undep_desc}腾出位置"
                            ),
                            target_px=undep_px,
                            target_label=f"下阵({undep_desc})",
                            wait_sec=self._rules.timings.post_click_delay_sec,
                        )
                    self._team_swap_phase = "deploy_top_card"
                    continue

                if self._team_swap_phase == "deploy_top_card":
                    if observation.hero_cards:
                        top_card = self._pick_preferred_card(observation)
                        self._team_swap_phase = "verify_after_deploy"
                        self.stats.team_swaps += 1
                        return ActionPlan(
                            kind=ActionKind.CLICK,
                            state=ScreenState.STAGE_PREP,
                            reason=f"已腾出队伍空位，点击上阵「{req_target}」角色（{top_card.label}）满足三星条件",
                            target_px=top_card.center_px,
                            target_label=f"上阵({top_card.label})",
                            wait_sec=self._rules.timings.post_click_delay_sec,
                        )
                    _mark_current_req_done()
                    continue

            # 3.5 Enforce `conditionType=6` (`以 N 人完成关卡`) if extra heroes remain on field
            if 0 < self._pending_max_team_size < 5:
                lv_count = sum(
                    1
                    for b in observation.ocr_boxes
                    if 0.05 <= b.norm_x <= 0.66
                    and 0.12 <= b.norm_y <= 0.68
                    and _HERO_LV_RE.match(normalize_text(b.text))
                )
                if lv_count > self._pending_max_team_size:
                    undep_px, undep_desc = self._find_lowest_deployed_hero_px(observation)
                    return ActionPlan(
                        kind=ActionKind.CLICK,
                        state=ScreenState.STAGE_PREP,
                        reason=(
                            f"三星条件要求「以 {self._pending_max_team_size} 人完成关卡」，"
                            f"当前场上 {lv_count} 人，点击下阵 {undep_desc}"
                        ),
                        target_px=undep_px,
                        target_label=f"下阵({undep_desc})",
                        wait_sec=self._rules.timings.post_click_delay_sec,
                    )

        # 4. Empty-team safety fallback + Launch Battle (`战斗开始`)
        # The team page lingers while the battle loads, and OCR can take 6-7 s on a busy PC; a second
        # tap then lands inside the battle on the 「目标连线」 pause button (live 2026-12-12 2-4-5).
        since_start = observation.timestamp - self._last_start_click_ts
        if 0 <= since_start < _START_RETRY_AFTER_SEC:
            return ActionPlan(
                kind=ActionKind.WAIT,
                state=ScreenState.STAGE_PREP,
                reason=f"刚点过「{start_label}」，等待进入战斗（{since_start:.1f} 秒）",
                wait_sec=1.0,
            )
        if observation.frame_hash and observation.frame_hash == self._stage_prep_same_hash:
            self._stage_prep_clicks_on_hash += 1
        else:
            self._stage_prep_same_hash = observation.frame_hash
            self._stage_prep_clicks_on_hash = 1

        # 「战斗开始」 did not start a fight and nobody stands on the field: the team is empty (the
        # frame-identical check below never fires on this animated page). Fill it once.
        if (
            self._start_clicks_in_session >= 1
            and not self._empty_team_retry_done
            and not self._field_hero_powers(observation)
            and self._rules.buttons.one_touch_team
        ):
            auto_team = self._find_button(
                observation, self._rules.buttons.one_touch_team, exact=True, roi_key="bottom_actions"
            )
            if auto_team is not None:
                t_box, t_label = auto_team
                self._empty_team_retry_done = True
                self._one_touch_settle = 1
                self._one_touch_last_sig = None
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=ScreenState.STAGE_PREP,
                    reason=f"点了「{start_label}」没有进入战斗，场上也没有英雄（队伍是空的），先点「{t_label}」上阵",
                    target_px=t_box.bbox.center,
                    target_label=t_label,
                    wait_sec=self._rules.timings.post_click_delay_sec,
                    matched_box=t_box,
                )

        if self._stage_prep_clicks_on_hash == 3 and self._rules.buttons.one_touch_team:
            auto_team = self._find_button(
                observation,
                self._rules.buttons.one_touch_team,
                exact=True,
                roi_key="bottom_actions",
            )
            if auto_team is not None:
                t_box, t_label = auto_team
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=ScreenState.STAGE_PREP,
                    reason=f"点击「{start_label}」未进入战斗（可能队伍为空），尝试点击「{t_label}」自动编队",
                    target_px=t_box.bbox.center,
                    target_label=t_label,
                    wait_sec=self._rules.timings.post_click_delay_sec,
                    matched_box=t_box,
                )

        if self._config.incomplete_three_star_action == "skip_next":
            # Fought once this run: not again, even if the result screen's stars were misread
            # (live 2026-12-12: 2-1-4 was fought three times in one sweep).
            self._record_attempted_incomplete_stage()
        self._last_start_click_ts = observation.timestamp
        self._start_clicks_in_session += 1
        return ActionPlan(
            kind=ActionKind.CLICK,
            state=ScreenState.STAGE_PREP,
            reason=f"编队备战就绪，点击「{start_label}」进入战斗",
            target_px=start_box.bbox.center,
            target_label=start_label,
            wait_sec=self._rules.timings.post_click_delay_sec,
            matched_box=start_box,
        )

    def _find_stage_detail_title(self, observation: FrameObservation) -> str:
        for b in observation.ocr_boxes:
            if 0.50 <= b.norm_x <= 0.92 and 0.14 <= b.norm_y <= 0.23:
                if "关卡" in b.text or "-" in b.text:
                    return b.text.strip()
        return ""

    @staticmethod
    def _extract_locked_req_lv(joined: str, lock_boxes: list[OcrBox]) -> int:
        m_txt = _REQ_LV_TEXT_RE.search(joined)
        if m_txt:
            return int(m_txt.group(1))
        lvs: list[int] = []
        for b in lock_boxes:
            m = _LEVEL_LOCK_RE.match(normalize_text(b.text))
            if m:
                lvs.append(int(m.group(1)))
        return min(lvs) if lvs else 0

    def _decide_stage_detail(self, observation: FrameObservation, joined: str) -> ActionPlan | None:
        """Handle `Level_LevelClass_close` (`< 关卡` screen with `星等条件` & `战斗准备`)."""
        has_header = self._has_top_left_header_word(observation, "关卡") and not any(
            self._has_top_left_header_word(observation, w) for w in self._rules.wrong_subpage_headers
        )
        ready_btn = self._find_button(
            observation,
            self._rules.buttons.ready_battle,
            exact=True,
            roi_key="bottom_actions",
        )
        locked_hit = (
            "关卡未解锁" in joined or "需冒险团达到" in joined
        )
        if not has_header and ready_btn is None and not locked_hit:
            return None

        vp = observation.viewport
        stage_title = self._find_stage_detail_title(observation)
        matched_area, matched_stage_no = self._catalog.match_screen_stage_to_area(
            stage_title, self._active_part_choice
        )
        # The battle result shows 「关卡6」 top-left as well and passes the header test; overwriting
        # with its non-match left 「章节完成」 not knowing the sub-chapter it closed (live 2026-12-12).
        if matched_area is not None or ready_btn is not None:
            self._active_stage_area = matched_area
            self._active_stage_no = matched_stage_no
            self._active_stage_title = stage_title
        if matched_area is not None and 1 <= matched_area.sub_no <= 6:
            self._area_tab_cursor = matched_area.sub_no

        # 0a. If `从头查漏补星` has not rewound to `1-1` yet, back out to `< 讨伐` unless already on `1-1`
        if self._config.sweep_from_start and not self._sweep_rewind_done:
            if matched_area is not None and matched_area.code == "1-1":
                self._sweep_rewind_done = True
            else:
                back_px = self._top_left_back_px(observation)
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=ScreenState.STAGE_DETAIL,
                    reason=(
                        f"从头查漏补星模式：当前在「{stage_title or '非1-1关卡'}」，"
                        "先点击左上角返回讨伐地图回退至第 1 章 1-1"
                    ),
                    target_px=back_px,
                    target_label="返回(回退1-1)",
                    wait_sec=self._rules.timings.post_click_delay_sec,
                )

        # 0b. Check if we already passed a user-configured target small-chapter
        if self._target_area is not None and matched_area is not None:
            cur_idx = self._catalog.area_order_index(matched_area)
            tgt_idx = self._catalog.area_order_index(self._target_area)
            if cur_idx > tgt_idx >= 0:
                return ActionPlan(
                    kind=ActionKind.STOP,
                    state=ScreenState.STAGE_DETAIL,
                    reason=(
                        f"当前已推进至「{matched_area.display_name}」，"
                        f"设定的目标章节「{self._target_area.display_name}」已完成，安全停机"
                    ),
                    stop_reason=StopReason.TARGET_STAGE_REACHED,
                )

        # 1. Stage is locked (e.g. `4-1 意外的待遇 关卡1` -> `关卡未解锁 需冒险团达到22级`)
        if locked_hit or (ready_btn is None and "星等条件" in joined):
            self._current_chapter_locked = True
            req_lv = self._extract_locked_req_lv(joined, [])
            if req_lv > 0:
                self._last_locked_req_lv = req_lv
            back_px = self._top_left_back_px(observation)
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=ScreenState.STAGE_DETAIL,
                reason=(
                    f"关卡「{stage_title or '当前关'}」未解锁"
                    f"{f'（需 Lv.{req_lv}）' if req_lv > 0 else '（等级或前置受限）'}，"
                    "点击左上角返回讨伐地图寻找可打的未满三星关卡"
                ),
                target_px=back_px,
                target_label="返回(关卡未解锁)",
                wait_sec=self._rules.timings.post_click_delay_sec,
            )

        # 2. Skip stage via right `>` (`NextArea_btn`) if already 3/3 stars, or >=1 star in `push_only`,
        # or already attempted once in `incomplete_three_star_action == "skip_next"`
        stars = observation.star_conditions
        earned_count = sum(1 for c in stars if c.achieved)
        should_skip, skip_why = self._should_skip_stage_stars(
            stars, matched_area, matched_stage_no, stage_title
        )
        if should_skip:
            max_area_stages = matched_area.stage_count if matched_area is not None else 6
            # Still the stage `>` was clicked on: the last stage, or a click the game dropped (live
            # 2026-12-16: 5-2 关卡4 read twice, 关卡5-6 never checked, the run stopped at locked 5-3).
            same_title = bool(stage_title) and stage_title == self._last_skipped_3star_title
            retry_next = (
                same_title
                and self._next_arrow_retries < 2
                and (0 < matched_stage_no < max_area_stages or (matched_stage_no == 0 and self._next_arrow_retries < 1))
            )
            if not same_title:
                self._next_arrow_retries = 0
            at_area_end = (
                self._stage_detail_next_clicks >= max_area_stages
                or (matched_stage_no > 0 and matched_stage_no >= max_area_stages)
                or (same_title and not retry_next)
            )
            if at_area_end and matched_area is not None:
                if self._mark_area_completed(matched_area):
                    return ActionPlan(
                        kind=ActionKind.STOP,
                        state=ScreenState.STAGE_DETAIL,
                        reason=f"设定目标章节「{matched_area.display_name}」已全部处理完毕，目标队列完成并安全停机",
                        stop_reason=StopReason.TARGET_STAGE_REACHED,
                    )

            if at_area_end:
                self._last_skipped_3star_title = ""
                self._stage_detail_next_clicks = 0
                self._advance_to_next_area = True
                back_px = self._top_left_back_px(observation)
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=ScreenState.STAGE_DETAIL,
                    reason="当前小章关卡均已检查完毕，点击左上角返回选关页切换下一小章",
                    target_px=back_px,
                    target_label="返回(切换小章)",
                    wait_sec=self._rules.timings.post_click_delay_sec,
                )

            next_arrow_px = (
                vp.left + int(round(0.985 * vp.width)),
                vp.top + int(round(0.492 * vp.height)),
            )
            if retry_next:
                self._next_arrow_retries += 1
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=ScreenState.STAGE_DETAIL,
                    reason=f"点了「>」还是「{stage_title}」（游戏没接到点击），再点一次「>」",
                    target_px=next_arrow_px,
                    target_label="下一关箭头(>)",
                    wait_sec=self._rules.timings.post_click_delay_sec,
                )
            self.stats.skipped_three_star_stages += 1
            self._last_skipped_3star_title = stage_title
            self._stage_detail_next_clicks += 1
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=ScreenState.STAGE_DETAIL,
                reason=f"关卡「{stage_title or '当前关'}」{skip_why}，点击右侧「>」检查下一关",
                target_px=next_arrow_px,
                target_label="下一关箭头(>)",
                wait_sec=self._rules.timings.post_click_delay_sec,
            )

        # 3. Playable (< 3 stars or 3-star skip disabled) -> record unmet conditions & click `战斗准备`
        if ready_btn is not None:
            r_box, r_label = ready_btn
            self._last_skipped_3star_title = ""
            self._stage_detail_next_clicks = 0
            self._current_chapter_locked = False

            elems, filts, h_names, max_sz = self.parse_team_requirements(stars)
            self._pending_req_elements = elems
            self._pending_req_filters = filts
            self._pending_req_hero_names = h_names
            self._pending_max_team_size = max_sz
            self._reset_team_prep_session()

            unmet_texts = [c.text for c in stars if not c.achieved]
            star_desc = (
                f"当前 {earned_count}/{len(stars)} 星"
                + (f"，待达成：{'、'.join(unmet_texts)}" if unmet_texts else "")
                if stars
                else "可挑战"
            )
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=ScreenState.STAGE_DETAIL,
                reason=f"关卡「{stage_title or '当前关'}」（{star_desc}），点击「{r_label}」进入编队",
                target_px=r_box.bbox.center,
                target_label=r_label,
                wait_sec=self._rules.timings.post_click_delay_sec,
                matched_box=r_box,
            )

        return None

    def _decide_crusade_part_select(
        self, observation: FrameObservation, joined: str
    ) -> ActionPlan | None:
        """Select Part 1 / Part 2 card on `Level_Main_Select` popup after clicking `讨伐`."""
        if not self._rules.part_select_titles:
            return None
        if self._has_any_phrase(joined, self._rules.crusade_map_phrases) is not None:
            return None

        card_roi = self._rules.roi_hints.get("crusade_part_cards", (0.18, 0.12, 0.85, 0.42))
        part_cards: dict[str, OcrBox] = {}
        for title in self._rules.part_select_titles:
            t_norm = normalize_text(title)
            if not t_norm:
                continue
            matches = [
                b
                for b in observation.ocr_boxes
                if self._in_roi(b, card_roi) and normalize_text(b.text) == t_norm
            ]
            if matches:
                part_cards[title] = max(matches, key=lambda b: b.confidence)

        if not part_cards:
            return None

        has_close_hint = (
            self._has_any_phrase(joined, self._rules.part_select_close_phrases) is not None
        )
        if not has_close_hint and len(part_cards) < 2:
            return None

        def _is_card_hundred_percent(card_box: OcrBox) -> bool:
            for b in observation.ocr_boxes:
                if b.norm_y <= card_box.norm_y or abs(b.norm_x - card_box.norm_x) > 0.16:
                    continue
                raw_compact = b.text.replace(" ", "")
                if "100%" in raw_compact or "%100" in raw_compact:
                    return True
            return False

        chosen_title: str | None = None
        if self._target_area is not None:
            t_part_zh = "第二部" if self._target_area.part == "part2" else "第一部"
            if t_part_zh in part_cards:
                chosen_title = t_part_zh
        if chosen_title is None:
            if self._config.crusade_part == "part1" and "第一部" in part_cards:
                chosen_title = "第一部"
            elif self._config.crusade_part == "part2" and "第二部" in part_cards:
                chosen_title = "第二部"
            else:
                for title in self._rules.part_select_titles:
                    if (
                        title in part_cards
                        and title not in self._level_blocked_parts
                        and not _is_card_hundred_percent(part_cards[title])
                    ):
                        chosen_title = title
                        break
                if chosen_title is None:
                    for title in self._rules.part_select_titles:
                        if title in part_cards and title not in self._level_blocked_parts:
                            chosen_title = title
                            break
                if chosen_title is None:
                    chosen_title = list(part_cards.keys())[0]

        self._active_part_choice = chosen_title
        chosen_box = part_cards[chosen_title]
        vp = observation.viewport
        tx = chosen_box.bbox.center[0]
        ty = min(
            chosen_box.bbox.center[1] + int(round(0.18 * vp.height)),
            vp.top + int(round(0.75 * vp.height)),
        )
        mode_note = (
            "按你指定的部数"
            if self._config.crusade_part in ("part1", "part2")
            else (
                "第一部受等级限制，自动切换第二部"
                if "第一部" in self._level_blocked_parts and chosen_title == "第二部"
                else "自动按未满 100% 进度优先"
            )
        )
        return ActionPlan(
            kind=ActionKind.CLICK,
            state=ScreenState.CRUSADE_PART_SELECT,
            reason=f"检测到讨伐选部界面（{mode_note}），点击「{chosen_title}」卡片进入章节选关",
            target_px=(tx, ty),
            target_label=chosen_title,
            wait_sec=self._rules.timings.post_click_delay_sec,
            matched_box=chosen_box,
        )

    def _detect_current_part_on_map(self, observation: FrameObservation) -> str:
        for b in observation.ocr_boxes:
            if b.norm_x <= 0.16 and 0.14 <= b.norm_y <= 0.30:
                norm = normalize_text(b.text)
                for title in ("第一部", "第二部", "第三部"):
                    if normalize_text(title) in norm:
                        return title
        return self._active_part_choice

    @staticmethod
    def _area_key(area: CrusadeAreaInfo) -> str:
        return f"{area.part}:{area.code}"

    def _mark_area_completed(self, area: CrusadeAreaInfo | None) -> bool:
        """Record an area as completed for this run; returns True if the user's target queue is now done."""
        if area is None:
            return False
        self._completed_areas.add(self._area_key(area))
        if not self._area_queue:
            return False
        self._area_queue = [a for a in self._area_queue if a.area_id != area.area_id]
        if not self._area_queue:
            return True
        self._target_area = self._area_queue[-1]
        return False

    def _detect_crusade_map_area(
        self, observation: FrameObservation, current_part: str
    ) -> CrusadeAreaInfo | None:
        """BAAS `to_region`-style map reader: identify the active small-chapter from the golden ribbon banner."""
        banner_tokens = [
            b.text.strip()
            for b in observation.ocr_boxes
            if 0.16 <= b.norm_x <= 0.56 and 0.63 <= b.norm_y <= 0.80 and b.text.strip()
        ]
        if not banner_tokens:
            return None
        combined = " ".join(banner_tokens)
        matched, _ = self._catalog.match_screen_stage_to_area(combined, current_part)
        if matched is not None:
            return matched
        part_prefix = f"{current_part} " if current_part in ("第一部", "第二部") else ""
        for tok in banner_tokens:
            found = self._catalog.find_area(part_prefix + tok)
            if found is not None:
                return found
        return None

    def _sweep_give_up_stage(self, observation: FrameObservation) -> ActionPlan:
        """Sweep: leave a stage lost `max_consecutive_defeats` times in a row and go on to the next one."""
        lost = self.stats.consecutive_defeats
        self.stats.consecutive_defeats = 0
        self._record_attempted_incomplete_stage()
        name = (
            f"{self._active_stage_area.display_name} 关卡{self._active_stage_no}"
            if (self._active_stage_area is not None and self._active_stage_no > 0)
            else (self._active_stage_title or "当前关")
        )
        self.stats.report.record_task(
            "crusade",
            status="partial",
            skip_reason=f"{name}：连输 {lost} 次，本轮跳过（当前阵容可能打不过）",
        )
        exit_btn = self._find_button(
            observation,
            self._rules.buttons.battle_exit,
            exact=False,
            roi_key="bottom_actions",
        )
        vp = observation.viewport
        if exit_btn is not None:
            target_px, label, box = exit_btn[0].bbox.center, exit_btn[1], exit_btn[0]
        else:
            # `BattleFail_Main` bottom-right icons: stats (0.825), retry (0.874), exit (0.940).
            target_px, label, box = vp.to_px(0.940, 0.937), "退出战斗图标(→)", None
        return ActionPlan(
            kind=ActionKind.CLICK,
            state=ScreenState.BATTLE_DEFEAT,
            reason=f"「{name}」连输 {lost} 次，本轮跳过，退出战斗去查下一个缺星的关",
            target_px=target_px,
            target_label=label,
            wait_sec=self._rules.timings.post_click_delay_sec,
            matched_box=box,
        )

    def note_progress(self) -> None:
        """A caller that handles results itself (FarmingStateMachine) reports a win or loss: the prep
        clicks seen so far were not a loop (live 2026-12-16: 8 降临 fights in a row read as stuck)."""
        self._recent_actions.clear()

    def _no_progress_stop(self, observation: FrameObservation, plan: ActionPlan) -> ActionPlan | None:
        """Generic watchdog: the same one or two taps over and over with nothing else happening."""
        if plan.kind not in (ActionKind.CLICK, ActionKind.DRAG):
            return None
        self._recent_actions.append((observation.timestamp, f"{plan.state.zh_label}·{plan.target_label}"))
        del self._recent_actions[:-_NO_PROGRESS_WINDOW]
        if len(self._recent_actions) < _NO_PROGRESS_WINDOW:
            return None
        kinds = list(dict.fromkeys(a for _, a in self._recent_actions))
        span = self._recent_actions[-1][0] - self._recent_actions[0][0]
        if len(kinds) > 2 or span < _NO_PROGRESS_MIN_SEC:
            return None
        self._recent_actions.clear()
        return ActionPlan(
            kind=ActionKind.STOP,
            state=plan.state,
            reason=(
                f"{span:.0f} 秒里反复只做「{'」「'.join(kinds)}」{_NO_PROGRESS_WINDOW} 次，"
                "画面没有推进，判定卡住，已停机（截图已保存，便于排查）"
            ),
            stop_reason=StopReason.STUCK_TIMEOUT,
        )

    def _sweep_pick_from_book(
        self,
        observation: FrameObservation,
        area: CrusadeAreaInfo,
        stage_x: int,
        lock_min_y: float,
    ) -> ActionPlan | None:
        """Sweep shortcut on the map: a full star bar means nothing to do in this sub-chapter; otherwise
        tap the first stage row in the book still short of 3 stars. None = fall back to walking from stage 1."""
        key = self._area_key(area)
        fill = observation.area_star_fill
        if fill is not None and fill >= _AREA_BAR_FULL:
            self._completed_areas.add(key)
            self._advance_to_next_area = True
            self._advance_note = f"（星数条已满 {fill:.2f}）"
            self.stats.skipped_three_star_stages += area.stage_count
            return None
        rows = observation.book_stage_stars
        if not rows:
            return None
        # The book shows ~5.5 rows and keeps its own scroll: stage k's row sits at
        # y = offset + (k-1)·pitch with offset in [0.255, 0.345] (5-1 scrolled down: 0.263;
        # 4-5 / 2-6 at the top: 0.336). Those bands don't overlap, so y alone names the stage.
        by_stage: dict[int, tuple[float, int]] = {}
        offsets: list[float] = []
        for ny, earned in rows:
            k = int((ny - _BOOK_ROW1_Y[0]) // _BOOK_ROW_PITCH) + 1
            off = ny - (k - 1) * _BOOK_ROW_PITCH
            if not (1 <= k <= area.stage_count and _BOOK_ROW1_Y[0] <= off <= _BOOK_ROW1_Y[1]):
                return None
            by_stage[k] = (ny, earned)
            offsets.append(off)
        if max(offsets) - min(offsets) > 0.02:
            return None
        offset = sum(offsets) / len(offsets)

        def usable(no: int) -> bool:
            return (key, no) not in self._attempted_incomplete_stages and self._book_rows_tried.get((key, no), 0) < _BOOK_ROW_TRIES

        pick: tuple[int, float, str] | None = None
        for no in sorted(by_stage):
            ny, earned = by_stage[no]
            if earned < 3 and ny < lock_min_y - 0.04 and usable(no):
                pick = (no, ny, f"{earned}/3 星")
                break
        hidden = [no for no in range(1, area.stage_count + 1) if no not in by_stage]
        if pick is None and hidden:
            visible_missing = sum(3 - e for _, e in by_stage.values())
            total_missing = None if fill is None else round((1.0 - fill) * 3 * area.stage_count)
            if total_missing is None or total_missing > visible_missing:
                for no in hidden:
                    if usable(no):
                        ny = min(max(offset + (no - 1) * _BOOK_ROW_PITCH, 0.25), _BOOK_VISIBLE_MAX_Y)
                        if ny < lock_min_y - 0.04:
                            pick = (no, ny, "在书页外，按星数条推断缺星")
                        break
        stars_txt = " ".join(f"{no}:{by_stage[no][1]}" for no in sorted(by_stage))
        if pick is None:
            self._completed_areas.add(key)
            self._advance_to_next_area = True
            self._advance_note = (
                f"（星数条 {fill if fill is None else round(fill, 2)}，各关星数 {stars_txt}，缺星的关本轮都已处理）"
            )
            return None
        no, ny, why = pick
        self._book_rows_tried[(key, no)] = self._book_rows_tried.get((key, no), 0) + 1
        vp = observation.viewport
        return ActionPlan(
            kind=ActionKind.CLICK,
            state=ScreenState.CRUSADE_MAP,
            reason=(
                f"从头查漏补星：「{area.display_name}」星数条 {fill if fill is None else round(fill, 2)}，"
                f"各关星数 {stars_txt}，直接进入缺星的第 {no} 关（{why}）"
            ),
            target_px=(stage_x, vp.top + int(round(ny * vp.height))),
            target_label=f"讨伐第{no}关(缺星)",
            wait_sec=self._rules.timings.post_click_delay_sec,
        )

    def _sub_chapter_circle_px(self, vp, sub_no_1based: int) -> tuple[int, int]:
        idx = max(0, min(sub_no_1based - 1, 5))
        nx = _SUB_CHAPTER_CIRCLE_X0 + idx * _SUB_CHAPTER_CIRCLE_PITCH
        return (
            vp.left + int(round(nx * vp.width)),
            vp.top + int(round(_SUB_CHAPTER_CIRCLE_Y * vp.height)),
        )

    def _decide_crusade_map(self, observation: FrameObservation, joined: str) -> ActionPlan:
        """Select an unlocked `< 3`-star or frontier stage on `Level_return_Main_new` (`< 讨伐`)."""
        vp = observation.viewport
        stage_x = vp.left + int(round(0.85 * vp.width))
        current_part = self._detect_current_part_on_map(observation)
        map_area = self._detect_crusade_map_area(observation, current_part)
        if self._just_finished_area is not None:
            # Right after 「章节完成」 the map keeps the finished sub-chapter selected; when its ribbon
            # is misread (live: 「无实的叛徒」), assume that one instead of walking it again from stage 1.
            if map_area is None:
                map_area = self._just_finished_area
            self._just_finished_area = None

        # -1. `从头查漏补星` (`sweep_from_start`): rewind left chapter column + sub-chapter circle to `1-1` first!
        if self._config.sweep_from_start and not self._sweep_rewind_done:
            if map_area is not None:
                if map_area.chapter_no == 1 and map_area.sub_no == 1:
                    self._sweep_rewind_done = True
                    self._area_tab_cursor = 1
                    self._last_requested_sub_no = 0
                elif map_area.chapter_no == 1 and map_area.sub_no > 1:
                    self._sweep_rewind_steps += 1
                    self._area_tab_cursor = 1
                    return ActionPlan(
                        kind=ActionKind.CLICK,
                        state=ScreenState.CRUSADE_MAP,
                        reason=f"从头查漏补星：当前在 {map_area.code}，点击底部第 1 小章圆标回到 1-1 起点",
                        target_px=self._sub_chapter_circle_px(vp, 1),
                        target_label="小章(1)",
                        wait_sec=self._rules.timings.post_click_delay_sec,
                    )
                else:
                    self._sweep_rewind_steps += 1
                    sel_ny = observation.selected_chapter_norm_y
                    steps_up = map_area.chapter_no - 1
                    if sel_ny is not None and (sel_ny - steps_up * 0.095) >= 0.275:
                        est_ny = sel_ny - steps_up * 0.095
                        return ActionPlan(
                            kind=ActionKind.CLICK,
                            state=ScreenState.CRUSADE_MAP,
                            reason=f"从头查漏补星：当前在 {map_area.code}，点击左侧第 1 章图标回到起点",
                            target_px=(
                                vp.left + int(round(0.025 * vp.width)),
                                vp.top + int(round(est_ny * vp.height)),
                            ),
                            target_label="回到第1章",
                            wait_sec=self._rules.timings.post_click_delay_sec,
                        )
                    if sel_ny is not None and sel_ny > 0.34:
                        return ActionPlan(
                            kind=ActionKind.CLICK,
                            state=ScreenState.CRUSADE_MAP,
                            reason=f"从头查漏补星：当前在第 {map_area.chapter_no} 章，点击左侧上方可见章节向上回退",
                            target_px=(
                                vp.left + int(round(0.025 * vp.width)),
                                vp.top + int(round(0.297 * vp.height)),
                            ),
                            target_label="向上回退章节",
                            wait_sec=self._rules.timings.post_click_delay_sec,
                        )
                    # The chapters above the selected one are scrolled out of the column (live
                    # 2026-12-12: at 2-6 the selected tab sat half-hidden at the top; taps on the
                    # `^` spot and on the tab did nothing, 138 times). Drag the column down.
                    if self._sweep_rewind_steps > _SWEEP_REWIND_MAX_STEPS:
                        return self._sweep_rewind_gave_up(map_area.code)
                    return self._chapter_column_drag(
                        vp, f"从头查漏补星：左侧章节栏往下拖，露出上面的章节（当前 {map_area.code}）"
                    )
            else:
                self._sweep_rewind_steps += 1
                if self._sweep_rewind_steps <= 4:
                    return self._chapter_column_drag(vp, "从头查漏补星：左侧章节栏往下拖，回到第 1 章")
                self._sweep_rewind_done = True
                self._area_tab_cursor = 1
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=ScreenState.CRUSADE_MAP,
                    reason="从头查漏补星：点击底部第 1 小章圆标确认回到 1-1",
                    target_px=self._sub_chapter_circle_px(vp, 1),
                    target_label="小章(1)",
                    wait_sec=self._rules.timings.post_click_delay_sec,
                )

        lock_boxes = [
            b
            for b in observation.ocr_boxes
            if 0.76 <= b.norm_x <= 0.89
            and 0.15 <= b.norm_y <= 0.88
            and _LEVEL_LOCK_RE.match(normalize_text(b.text))
        ]
        lock_min_y = min((b.norm_y for b in lock_boxes), default=1.0)

        chapter_locked_on_map = (
            self._current_chapter_locked
            or "解锁条件" in joined
            or "冒险团达到" in joined
            or (bool(lock_boxes) and lock_min_y <= 0.34)
        )

        # 0. Current displayed chapter is level-gated (e.g. `4-1` needing `冒险团达到22级` or `8-1` needing `Lv.50`)
        if chapter_locked_on_map:
            self._current_chapter_locked = False
            # Or gated by a stage: `解锁条件： 通关章节：5-2森林中的重逢关卡6` (live 2026-12-16). Go back to
            # that sub-chapter of the same chapter instead of stopping as if a level were missing.
            prereq = next(
                (m for b in observation.ocr_boxes if (m := _PREREQ_STAGE_RE.search(re.sub(r"\s", "", b.text)))),
                None,
            )
            if prereq is not None:
                pre_ch, pre_sub = int(prereq.group(1)), int(prereq.group(2))
                if (
                    map_area is not None
                    and map_area.chapter_no == pre_ch
                    and 1 <= pre_sub < map_area.sub_no
                    and self._prereq_backtracks < 2
                ):
                    self._prereq_backtracks += 1
                    self._completed_areas.discard(f"{map_area.part}:{pre_ch}-{pre_sub}")
                    self._advance_to_next_area = False
                    self._pending_select_first_sub_area = False
                    self._area_tab_cursor = pre_sub
                    self._last_requested_sub_no = pre_sub
                    self._crusade_map_attempts = 0
                    return ActionPlan(
                        kind=ActionKind.CLICK,
                        state=ScreenState.CRUSADE_MAP,
                        reason=(
                            f"「{map_area.code}」要先通关 {pre_ch}-{pre_sub} 关卡{prereq.group(3)}，"
                            f"回到第 {pre_sub} 小章去打"
                        ),
                        target_px=self._sub_chapter_circle_px(vp, pre_sub),
                        target_label=f"小章({pre_sub})",
                        wait_sec=self._rules.timings.post_click_delay_sec,
                    )
            self._pending_select_first_sub_area = False
            req_lv = self._extract_locked_req_lv(joined, lock_boxes) or self._last_locked_req_lv
            if req_lv > 0:
                self._last_locked_req_lv = req_lv

            # Sweep: both parts reached their frontier (live 2026-12-12: 第一部 done at 5-1, 第二部 needs
            # Lv.40, and switching back restarted the whole sweep from 1-1 for a second idle pass).
            other_part_name = "第二部" if current_part == "第一部" else "第一部"
            if (
                self._config.sweep_from_start
                and current_part in ("第一部", "第二部")
                and other_part_name in self._level_blocked_parts
            ):
                return ActionPlan(
                    kind=ActionKind.STOP,
                    state=ScreenState.CHAPTER_END,
                    reason=(
                        f"从头查漏补星已查完{other_part_name}已解锁的章节；{current_part}前沿受冒险团等级限制"
                        f"{f'（需 Lv.{req_lv}）' if req_lv > 0 else ''}，全部查完，安全停机"
                    ),
                    stop_reason=StopReason.CHAPTER_END,
                )

            # Verified decompiled truth (`StageAreaData`): `第二部 1-1「通道」` requires `unlockLV = 40`!
            can_try_other_part = (
                self._config.crusade_part == "auto"
                and self._target_area is None
                and current_part in ("第一部", "第二部")
                and current_part not in self._level_blocked_parts
                and (
                    current_part == "第二部"
                    or req_lv == 0
                    or req_lv > self._catalog.part2_min_unlock_lv
                )
            )
            if can_try_other_part:
                self._level_blocked_parts.add(current_part)
                if self._config.sweep_from_start:
                    self._sweep_rewind_done = False
                    self._sweep_rewind_steps = 0
                other_part = "第二部" if current_part == "第一部" else "第一部"
                back_px = self._top_left_back_px(observation)
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=ScreenState.CRUSADE_MAP,
                    reason=(
                        f"{current_part}当前前沿章节受冒险团等级限制"
                        f"{f'（需 Lv.{req_lv}）' if req_lv > 0 else ''}，"
                        f"自动退回选部界面切换至{other_part}"
                    ),
                    target_px=back_px,
                    target_label=f"返回切换{other_part}",
                    wait_sec=self._rules.timings.post_click_delay_sec,
                )

            if self._config.sweep_from_start and self._sweep_rewind_done:
                return ActionPlan(
                    kind=ActionKind.STOP,
                    state=ScreenState.CHAPTER_END,
                    reason="已从头完成全部已解锁章节的未三星查漏与补星，前方章节受冒险团等级限制尚未开放，安全停机",
                    stop_reason=StopReason.CHAPTER_END,
                )

            # Backtrack up the left chapter column (`x=0.025`, `y=0.391`, `0.297`) to check
            # earlier unlocked chapters for `< 3`-star stages before stopping
            if (
                self._config.clear_strategy != "push_only"
                and self._locked_chapter_backtracks < len(self._BACKTRACK_CHAPTER_ICON_YS)
            ):
                ny = self._BACKTRACK_CHAPTER_ICON_YS[self._locked_chapter_backtracks]
                self._locked_chapter_backtracks += 1
                self._area_tab_cursor = 0
                lv_note = (
                    f"（需 Lv.{req_lv}，第二部需 Lv.{self._catalog.part2_min_unlock_lv} 亦未开放）"
                    if (current_part == "第一部" and 0 < req_lv <= self._catalog.part2_min_unlock_lv)
                    else (f"（需 Lv.{req_lv}）" if req_lv > 0 else "")
                )
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=ScreenState.CRUSADE_MAP,
                    reason=f"当前前沿章节受等级限制未开放{lv_note}，点击左侧上一章节图标查漏补满未三星关卡",
                    target_px=(
                        vp.left + int(round(0.025 * vp.width)),
                        vp.top + int(round(ny * vp.height)),
                    ),
                    target_label="切换上一章节",
                    wait_sec=self._rules.timings.post_click_delay_sec,
                )

            return ActionPlan(
                kind=ActionKind.STOP,
                state=ScreenState.CHAPTER_END,
                reason=(
                    f"当前前沿章节要先通关 {prereq.group(1)}-{prereq.group(2)} 关卡{prereq.group(3)}（打不过或没找到），安全停机"
                    if prereq is not None
                    else "当前前沿章节受冒险团等级限制尚未开放，且前序章节已无可推进关卡，安全停机"
                ),
                stop_reason=StopReason.CHAPTER_END,
            )

        # 0.1 After advancing to a new big chapter `(X+1)`, ensure sub-chapter circle `1` (`(X+1)-1`) is selected!
        if self._pending_select_first_sub_area:
            self._pending_select_first_sub_area = False
            if map_area is None or map_area.sub_no != 1:
                self._area_tab_cursor = 1
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=ScreenState.CRUSADE_MAP,
                    reason="已切换至下一大章，点击底部第 1 小章圆标从头依次检查该章",
                    target_px=self._sub_chapter_circle_px(vp, 1),
                    target_label="小章(1)",
                    wait_sec=self._rules.timings.post_click_delay_sec,
                )

        # 0.2 Claim glowing Area Star Chest (`Setp1..3_Chest/Chest_open_all/RedDot`) if enabled
        if (
            self._config.claim_star_chests
            and observation.claimable_star_chest_px is not None
            and observation.claimable_star_chest_px not in self._claimed_chests_on_visit
        ):
            chest_px = observation.claimable_star_chest_px
            self._claimed_chests_on_visit.add(chest_px)
            self.stats.star_chests_claimed += 1
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=ScreenState.CRUSADE_MAP,
                reason="检测到当前小章有可领取的星数宝箱（红点亮起），点击领取章节奖励",
                target_px=chest_px,
                target_label="章节星数宝箱",
                wait_sec=self._rules.timings.post_click_delay_sec,
            )

        # 0.3 BAAS `to_region` map banner sync & completed 3-star area skip:
        if map_area is not None and 1 <= map_area.sub_no <= 6:
            if (
                self._config.sweep_from_start
                and self._last_requested_sub_no > map_area.sub_no
                and self._area_key(map_area) in self._completed_areas
            ):
                # Clicking `小章(k)` stayed on `map_area` -> `小章(k)` is still locked!
                self._last_requested_sub_no = 0
                return ActionPlan(
                    kind=ActionKind.STOP,
                    state=ScreenState.CHAPTER_END,
                    reason=f"从头查漏补星已检查至「{map_area.display_name}」，后续小章尚未解锁，安全停机",
                    stop_reason=StopReason.CHAPTER_END,
                )
            self._last_requested_sub_no = 0
            self._area_tab_cursor = map_area.sub_no
            has_unplayed_marker = any(
                (normalize_text(b.text) == "new" and 0.780 <= b.norm_x <= 0.865 and 0.14 <= b.norm_y <= 0.86)
                or (normalize_text(b.text) == "x50" and b.norm_x >= 0.91 and 0.24 <= b.norm_y <= 0.86 and b.norm_y < (lock_min_y - 0.04))
                for b in observation.ocr_boxes
            )
            if self._config.sweep_from_start and self._sweep_rewind_done:
                # The first-clear 「x50」 label is still read under the COMPLETE stamp, so it can't
                # tell an unplayed stage here; the sweep goes by what it checked this run.
                if self._area_key(map_area) in self._completed_areas:
                    self._advance_to_next_area = True
                elif not self._advance_to_next_area:
                    book_plan = self._sweep_pick_from_book(observation, map_area, stage_x, lock_min_y)
                    if book_plan is not None:
                        return book_plan
            elif (
                (self._config.skip_three_star_stages or self._config.sweep_from_start)
                and self._area_key(map_area) in self._completed_areas
                and not has_unplayed_marker
            ):
                self._advance_to_next_area = True

        # 0.5 Advance to next sub-chapter circle `1..6`, or step to next/previous big chapter at `X-6`
        if self._advance_to_next_area:
            self._advance_to_next_area = False
            advance_note, self._advance_note = self._advance_note, ""
            if self._area_tab_cursor < 6:
                area_no = self._area_tab_cursor + 1
                self._area_tab_cursor = area_no
                self._last_requested_sub_no = area_no
                self._crusade_map_attempts = 0
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=ScreenState.CRUSADE_MAP,
                    reason=f"当前小章已检查完毕{advance_note}，点击底部第 {area_no} 小章圆标继续检查",
                    target_px=self._sub_chapter_circle_px(vp, area_no),
                    target_label=f"小章({area_no})",
                    wait_sec=self._rules.timings.post_click_delay_sec,
                )

            # Reached end of sub-chapters (`X-6` completed):
            self._area_tab_cursor = 1
            self._last_requested_sub_no = 0
            self._crusade_map_attempts = 0
            want_next_big_chapter = self._config.sweep_from_start or (
                self._target_area is not None
                and map_area is not None
                and map_area.part == self._target_area.part
                and map_area.chapter_no < self._target_area.chapter_no
            )
            if want_next_big_chapter:
                sel_ny = observation.selected_chapter_norm_y
                if sel_ny is not None and sel_ny <= 0.72:
                    next_ny = min(sel_ny + 0.095, 0.785)
                    self._pending_select_first_sub_area = True
                    return ActionPlan(
                        kind=ActionKind.CLICK,
                        state=ScreenState.CRUSADE_MAP,
                        reason=f"当前大章 6 个小章均已检查完毕{advance_note}，点击左侧下一大章图标继续推进",
                        target_px=(
                            vp.left + int(round(0.025 * vp.width)),
                            vp.top + int(round(next_ny * vp.height)),
                        ),
                        target_label="切换下一大章",
                        wait_sec=self._rules.timings.post_click_delay_sec,
                    )
                if not self._chapter_list_scrolled_down:
                    self._chapter_list_scrolled_down = True
                    self._advance_to_next_area = True
                    self._area_tab_cursor = 6
                    return ActionPlan(
                        kind=ActionKind.CLICK,
                        state=ScreenState.CRUSADE_MAP,
                        reason="左侧章节栏已到底部可见槽位，先点击下箭头向下滚动章节列表",
                        target_px=(
                            vp.left + int(round(0.025 * vp.width)),
                            vp.top + int(round(0.835 * vp.height)),
                        ),
                        target_label="下滚章节栏(v)",
                        wait_sec=self._rules.timings.post_click_delay_sec,
                    )
                self._chapter_list_scrolled_down = False
                self._pending_select_first_sub_area = True
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=ScreenState.CRUSADE_MAP,
                    reason="章节栏已向下滚动，点击下一大章图标继续推进",
                    target_px=(
                        vp.left + int(round(0.025 * vp.width)),
                        vp.top + int(round(0.775 * vp.height)),
                    ),
                    target_label="切换下一大章",
                    wait_sec=self._rules.timings.post_click_delay_sec,
                )

            if self._locked_chapter_backtracks > 0 and self._locked_chapter_backtracks < len(
                self._BACKTRACK_CHAPTER_ICON_YS
            ):
                ny = self._BACKTRACK_CHAPTER_ICON_YS[self._locked_chapter_backtracks]
                self._locked_chapter_backtracks += 1
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=ScreenState.CRUSADE_MAP,
                    reason="当前大章所有小章均已满三星，继续点击左侧上一大章图标查漏补星",
                    target_px=(
                        vp.left + int(round(0.025 * vp.width)),
                        vp.top + int(round(ny * vp.height)),
                    ),
                    target_label="切换上一章节",
                    wait_sec=self._rules.timings.post_click_delay_sec,
                )
            self._news_clicked_on_crusade_visit = False

        # 0.8 In `从头查漏补星` mode, always enter Stage 1 (top row) of the current sub-chapter so `< 关卡`
        # scans `关卡1 -> ... -> 关卡6` in strict ascending order without jumping past earlier 1/2-star stages!
        if self._config.sweep_from_start:
            top_digit_rows = sorted(
                [
                    b
                    for b in observation.ocr_boxes
                    if 0.78 <= b.norm_x <= 0.87
                    and 0.18 <= b.norm_y <= 0.86
                    and b.norm_y < (lock_min_y - 0.04)
                    and _STAGE_DIGIT_RE.match(normalize_text(b.text))
                ],
                key=lambda b: b.norm_y,
            )
            self._crusade_map_attempts += 1
            if top_digit_rows:
                first_row = top_digit_rows[0]
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=ScreenState.CRUSADE_MAP,
                    reason=f"从头查漏补星：进入当前小章首个关卡（{first_row.text}）按顺序逐关检查三星",
                    target_px=(stage_x, first_row.bbox.center[1]),
                    target_label=f"讨伐关卡({first_row.text})",
                    wait_sec=self._rules.timings.post_click_delay_sec,
                    matched_box=first_row,
                )
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=ScreenState.CRUSADE_MAP,
                reason=(
                    "从头查漏补星：点击当前小章第 1 关卡片，按顺序逐关检查三星状态"
                    f"（地图上没读全星数：星数条={observation.area_star_fill if observation.area_star_fill is None else round(observation.area_star_fill, 2)}，"
                    f"关卡行={[e for _, e in observation.book_stage_stars]}）"
                ),
                target_px=(stage_x, vp.top + int(round(0.28 * vp.height))),
                target_label="讨伐第1关卡片",
                wait_sec=self._rules.timings.post_click_delay_sec,
            )

        # 1. Explicit tutorial/frontier arrow text `点击进入关卡`
        hint = self._find_button(
            observation, self._rules.buttons.enter_stage_hint, exact=False
        )
        if hint is not None:
            box, label = hint
            ty = (
                min(
                    box.bbox.center[1] + int(round(0.18 * vp.height)),
                    vp.top + int(round(0.80 * vp.height)),
                )
                if box.norm_y < 0.16
                else box.bbox.center[1]
            )
            self._crusade_map_attempts += 1
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=ScreenState.CRUSADE_MAP,
                reason=f"讨伐选关页检测到引导提示 '{label}'，点击进入当前前沿关卡",
                target_px=(stage_x, ty),
                target_label=label,
                wait_sec=self._rules.timings.post_click_delay_sec,
                matched_box=box,
            )

        # 2. Unplayed frontier stage `New` badge inside `Section/LevelView` (`norm_x` 0.78..0.865)
        stage_new_boxes = [
            b
            for b in observation.ocr_boxes
            if normalize_text(b.text) == "new"
            and 0.780 <= b.norm_x <= 0.865
            and 0.14 <= b.norm_y <= 0.86
            and b.norm_y < (lock_min_y - 0.04)
        ]
        if stage_new_boxes:
            target_new = min(stage_new_boxes, key=lambda b: b.norm_y)
            ty = min(
                target_new.bbox.center[1] + int(round(0.042 * vp.height)),
                vp.bottom - 16,
            )
            self._crusade_map_attempts += 1
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=ScreenState.CRUSADE_MAP,
                reason="讨伐选关页右侧列表检测到未通关「New」关卡，点击查看关卡详情",
                target_px=(stage_x, ty),
                target_label="讨伐新关卡(New)",
                wait_sec=self._rules.timings.post_click_delay_sec,
                matched_box=target_new,
            )

        # 2.5 Unplayed 0-star stage `x50` first-clear reward badge above the `Lv.XX` lock line
        unplayed_x50 = [
            b
            for b in observation.ocr_boxes
            if normalize_text(b.text) == "x50"
            and b.norm_x >= 0.91
            and 0.24 <= b.norm_y <= 0.86
            and b.norm_y < (lock_min_y - 0.04)
            and not any(abs(lb.norm_y - b.norm_y) <= 0.07 for lb in lock_boxes)
            # A claimed reward has a `COMPLETE` stamp over it (read `COMPLETE` / `COMPLEIE` ~0.03 higher)
            # and its `x50` is still read: 5-2-1 was opened as unplayed (live 2026-12-16).
            and not any(
                normalize_text(cb.text).lower().startswith("compl")
                and cb.norm_x >= 0.90
                and -0.06 <= cb.norm_y - b.norm_y <= 0.02
                for cb in observation.ocr_boxes
            )
        ]
        if unplayed_x50:
            first_unplayed = min(unplayed_x50, key=lambda b: b.norm_y)
            self._crusade_map_attempts += 1
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=ScreenState.CRUSADE_MAP,
                reason="讨伐选关页检测到首通未打关卡（x50 首通奖励未领），点击进入关卡详情",
                target_px=(stage_x, first_unplayed.bbox.center[1]),
                target_label="讨伐未首通关卡",
                wait_sec=self._rules.timings.post_click_delay_sec,
                matched_box=first_unplayed,
            )

        # 3. Click `最新进度` (`Botton_NewsSection`) once per Crusade map visit if visible
        if not self._news_clicked_on_crusade_visit and self._locked_chapter_backtracks == 0:
            latest_btn = self._find_button(
                observation, self._rules.buttons.latest_progress, exact=True
            )
            if latest_btn is not None:
                box, label = latest_btn
                self._news_clicked_on_crusade_visit = True
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=ScreenState.CRUSADE_MAP,
                    reason="讨伐选关页点击「最新进度」定位最新解锁章节",
                    target_px=box.bbox.center,
                    target_label=label,
                    wait_sec=self._rules.timings.post_click_delay_sec,
                    matched_box=box,
                )

        # 4. Enter first unlocked stage row in `Section/LevelView` so `< 关卡` can scan 3-star status
        digit_rows = [
            b
            for b in observation.ocr_boxes
            if 0.78 <= b.norm_x <= 0.87
            and 0.18 <= b.norm_y <= 0.86
            and b.norm_y < (lock_min_y - 0.04)
            and _STAGE_DIGIT_RE.match(normalize_text(b.text))
        ]
        drop_rows = [
            b
            for b in observation.ocr_boxes
            if 0.83 <= b.norm_x <= 0.92
            and 0.18 <= b.norm_y <= 0.86
            and b.norm_y < (lock_min_y - 0.04)
            and _DROP_LIMIT_RE.match(normalize_text(b.text))
        ]
        unlocked_rows = digit_rows if digit_rows else drop_rows

        if unlocked_rows:
            # Start from top row when skipping 3-star stages (`>` in `< 关卡` scans 1..6 cleanly),
            # or bottom row when 3-star skip is disabled.
            ordered = sorted(
                unlocked_rows,
                key=lambda b: b.norm_y,
                reverse=not self._config.skip_three_star_stages,
            )
            candidates: list[tuple[int, str, OcrBox | None]] = [
                (b.bbox.center[1], f"讨伐关卡({b.text})", b) for b in ordered
            ]
            pick_y, pick_label, pick_box = candidates[self._crusade_map_attempts % len(candidates)]
            self._crusade_map_attempts += 1
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=ScreenState.CRUSADE_MAP,
                reason=f"讨伐选关页点击右侧已解锁关卡「{pick_label}」核对星等与条件",
                target_px=(stage_x, pick_y),
                target_label=pick_label,
                wait_sec=self._rules.timings.post_click_delay_sec,
                matched_box=pick_box,
            )

        # 5. Pure-icon fallback inside right-hand `Section/LevelView` (`norm_x=0.85`)
        candidate_ys = [y for y in (0.31, 0.43, 0.55, 0.67, 0.78) if y < (lock_min_y - 0.04)]
        if candidate_ys:
            norm_y = candidate_ys[self._crusade_map_attempts % len(candidate_ys)]
            self._crusade_map_attempts += 1
            ty = vp.top + int(round(norm_y * vp.height))
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=ScreenState.CRUSADE_MAP,
                reason="讨伐选关页点击右侧关卡卡片进入关卡详情核对三星状态",
                target_px=(stage_x, ty),
                target_label="讨伐关卡卡片",
                wait_sec=self._rules.timings.post_click_delay_sec,
            )

        return ActionPlan(
            kind=ActionKind.WAIT,
            state=ScreenState.CRUSADE_MAP,
            reason="讨伐选关页等待关卡列表加载",
            wait_sec=self._config.poll_interval_sec,
        )

    def _update_stuck_tracker(self, observation: FrameObservation, state: ScreenState) -> bool:
        now = observation.timestamp
        if self._last_progress_ts is None:
            self._last_progress_ts = now
            self._last_frame_hash = observation.frame_hash
            return False

        frame_changed = bool(
            observation.frame_hash and observation.frame_hash != self._last_frame_hash
        )
        if frame_changed:
            self._last_frame_hash = observation.frame_hash

        if state == ScreenState.BATTLE_ACTIVE:
            battle_limit = max(self._config.stuck_timeout_sec * 3.0, 180.0)
            if frame_changed:
                self._last_progress_ts = now
                return False
            return (now - self._last_progress_ts) >= battle_limit

        if state != ScreenState.UNKNOWN and state != self.stats.last_state:
            self._last_progress_ts = now
            return False

        if state != ScreenState.UNKNOWN and frame_changed:
            self._last_progress_ts = now
            return False

        return (now - self._last_progress_ts) >= self._config.stuck_timeout_sec

    def _finalize(self, observation: FrameObservation, plan: ActionPlan) -> ActionPlan:
        # BAAS `co_detect` same-target click cooldown debounce: avoid double-clicking a button
        # while Unity WebGL is still awaiting server response on the exact same frame hash (< 1.5s).
        if (
            plan.kind == ActionKind.CLICK
            and observation.frame_hash
            and self._last_click_sig == (plan.state, plan.target_label, observation.frame_hash)
            and 0.0 <= (observation.timestamp - self._last_click_ts) < 1.5
        ):
            plan = ActionPlan(
                kind=ActionKind.WAIT,
                state=plan.state,
                reason=f"刚刚已点击「{plan.target_label}」，等待游戏响应界面切换",
                wait_sec=0.8,
            )
        elif plan.kind == ActionKind.CLICK:
            self._last_click_sig = (plan.state, plan.target_label, observation.frame_hash)
            self._last_click_ts = observation.timestamp
        elif plan.state != self.stats.last_state:
            self._last_click_sig = None

        no_progress = self._no_progress_stop(observation, plan)
        if no_progress is not None:
            plan = no_progress

        if plan.kind != ActionKind.STOP and plan.state != ScreenState.BATTLE_ACTIVE:
            if self._update_stuck_tracker(observation, plan.state):
                plan = ActionPlan(
                    kind=ActionKind.STOP,
                    state=plan.state,
                    reason=(
                        f"画面在状态「{plan.state.zh_label}」停留或无变化超过 "
                        f"{self._config.stuck_timeout_sec:.0f} 秒"
                        "（若后台点击未生效，请尝试切换前台模式或重新点击扫描校准）"
                    ),
                    stop_reason=StopReason.STUCK_TIMEOUT,
                )

        if plan.state not in (ScreenState.CRUSADE_MAP, ScreenState.STAGE_DETAIL, ScreenState.REWARD_OR_CONTINUE, ScreenState.UNKNOWN):
            self._news_clicked_on_crusade_visit = False
            self._crusade_map_attempts = 0
            self._claimed_chests_on_visit.clear()
        if plan.state not in (ScreenState.STAGE_PREP, ScreenState.TEAM_FILTER, ScreenState.UNKNOWN):
            self._stage_prep_same_hash = ""
            self._stage_prep_clicks_on_hash = 0
        if plan.state in (ScreenState.BATTLE_ACTIVE, ScreenState.BATTLE_VICTORY, ScreenState.CRUSADE_MAP):
            self._pending_req_elements.clear()
            self._pending_req_filters.clear()
            self._pending_req_hero_names.clear()
            self._pending_max_team_size = 0
            self._reset_team_prep_session()

        self.stats.last_state = plan.state
        if plan.kind == ActionKind.STOP:
            self.stats.stop_reason = plan.stop_reason
        # A reward popup over the result screen (or a loading frame) is still the same victory: live
        # 2026-12-12 the 「下一关」 tap hit a 「请点击任一处」 layer, and 5-1-5 was counted twice.
        if plan.state not in (ScreenState.BATTLE_VICTORY, ScreenState.REWARD_OR_CONTINUE, ScreenState.UNKNOWN):
            self._victory_counted_for_screen = False
            self._victory_star_rechecked = False
            self._victory_star_waits = 0
            self._victory_counted_incomplete = False
        if plan.state != ScreenState.BATTLE_DEFEAT:
            self._defeat_counted_for_screen = False
        return plan

    def decide(self, observation: FrameObservation) -> ActionPlan:
        """Evaluate current observation and return next action."""
        self.stats.ticks += 1
        if _is_blank_frame(observation):
            self._blank_frames += 1
        else:
            self._blank_frames = 0
            self._blank_wake_taps = 0

        if self._config.max_ticks > 0 and self.stats.ticks > self._config.max_ticks:
            return self._finalize(
                observation,
                ActionPlan(
                    kind=ActionKind.STOP,
                    state=self.stats.last_state,
                    reason=f"已达到最大轮询次数 ({self._config.max_ticks})，安全停止",
                    stop_reason=StopReason.MAX_TICKS_REACHED,
                ),
            )

        # --- Priority 0: Browser Native WebGL Crash / Out-of-Memory Alert ---
        if observation.browser_alert_text:
            return self._finalize(
                observation,
                ActionPlan(
                    kind=ActionKind.STOP,
                    state=ScreenState.DISCONNECT_MODAL,
                    reason=(
                        "检测到浏览器弹出 Unity WebGL 内存溢出错误（Out of memory）："
                        "网页版连续战斗后单标签页内存触顶，请点网页弹窗「确定」并按 F5 刷新页面后再继续"
                        "（若需长时间挂机，也可直接打开本地 PC 客户端 E:\\game\\CherryTale 绑定挂机）"
                    ),
                    stop_reason=StopReason.WEBGL_CRASH,
                ),
            )

        # --- Priority 1: Hard Safety Inspection (Stamina / Spend / Promo) ---
        safety = self._guard.inspect_screen(observation)
        if safety.blocking_state == ScreenState.STAMINA_EXHAUSTED:
            return self._finalize(
                observation,
                ActionPlan(
                    kind=ActionKind.STOP,
                    state=ScreenState.STAMINA_EXHAUSTED,
                    reason=safety.reason,
                    stop_reason=StopReason.STAMINA_EXHAUSTED,
                ),
            )

        if safety.blocking_state == ScreenState.SPEND_MODAL_BLOCKED:
            self.stats.safety_blocks += 1
            return self._finalize(
                observation,
                ActionPlan(
                    kind=ActionKind.STOP,
                    state=ScreenState.SPEND_MODAL_BLOCKED,
                    reason=safety.reason,
                    stop_reason=StopReason.DIAMOND_GUARD,
                ),
            )

        if safety.blocking_state == ScreenState.PROMO_POPUP:
            dismiss = self._find_button(
                observation, self._rules.buttons.safe_dismiss, exact=True
            )
            if dismiss is not None:
                box, label = dismiss
                return self._finalize(
                    observation,
                    ActionPlan(
                        kind=ActionKind.CLICK,
                        state=ScreenState.PROMO_POPUP,
                        reason=f"{safety.reason}，点击安全按钮 '{label}'",
                        target_px=box.bbox.center,
                        target_label=label,
                        wait_sec=self._rules.timings.post_click_delay_sec,
                        matched_box=box,
                        allow_on_promo_dismiss=True,
                    ),
                )
            self.stats.safety_blocks += 1
            return self._finalize(
                observation,
                ActionPlan(
                    kind=ActionKind.STOP,
                    state=ScreenState.PROMO_POPUP,
                    reason=f"{safety.reason}，但未找到安全关闭按钮，为防误点立即停机",
                    stop_reason=StopReason.DIAMOND_GUARD,
                ),
            )

        joined = self._screen_text_joined(observation)

        # --- Priority 2: Disconnect / Reconnect Modal ---
        disconnect_hit = self._has_any_phrase(joined, self._rules.disconnect_phrases)
        if disconnect_hit is not None:
            if self.stats.reconnect_attempts >= self._config.max_reconnects:
                return self._finalize(
                    observation,
                    ActionPlan(
                        kind=ActionKind.STOP,
                        state=ScreenState.DISCONNECT_MODAL,
                        reason=(
                            f"断线重连次数已达上限 ({self._config.max_reconnects})，安全停机"
                        ),
                        stop_reason=StopReason.RECONNECT_LIMIT,
                    ),
                )
            confirm = self._find_button(
                observation, self._rules.buttons.confirm_non_spend, exact=True
            )
            if confirm is not None:
                box, label = confirm
                self.stats.reconnect_attempts += 1
                self.stats.reconnects_total += 1
                return self._finalize(
                    observation,
                    ActionPlan(
                        kind=ActionKind.CLICK,
                        state=ScreenState.DISCONNECT_MODAL,
                        reason=(
                            f"检测到断线提示 '{disconnect_hit}'，"
                            f"第 {self.stats.reconnect_attempts}/{self._config.max_reconnects} 次重连"
                        ),
                        target_px=box.bbox.center,
                        target_label=label,
                        wait_sec=self._rules.timings.reconnect_wait_sec,
                        matched_box=box,
                    ),
                )
            return self._finalize(
                observation,
                ActionPlan(
                    kind=ActionKind.WAIT,
                    state=ScreenState.DISCONNECT_MODAL,
                    reason=f"检测到断线提示 '{disconnect_hit}'，等待确认按钮出现",
                    wait_sec=self._rules.timings.reconnect_wait_sec,
                ),
            )

        # --- Priority 3: Chapter End / No Next Stage ---
        chapter_end_hit = self._has_any_phrase(joined, self._rules.chapter_end_phrases)
        if chapter_end_hit is not None:
            return self._finalize(
                observation,
                ActionPlan(
                    kind=ActionKind.STOP,
                    state=ScreenState.CHAPTER_END,
                    reason=f"检测到章节终点提示 '{chapter_end_hit}'，主线推进完成并停机",
                    stop_reason=StopReason.CHAPTER_END,
                ),
            )

        # --- Priority 4: Battle Defeat (`BattleFail_Main`) ---
        defeat_hit = self._is_battle_defeat_screen(observation, joined)
        if defeat_hit is not None:
            if not self._defeat_counted_for_screen:
                self.stats.consecutive_defeats += 1
                self.stats.total_defeats += 1
                self._defeat_counted_for_screen = True

            if (
                self.stats.consecutive_defeats >= self._config.max_consecutive_defeats
                and self._config.sweep_from_start
            ):
                # The sweep looks for missing stars anywhere: one stage the team can't beat must not
                # end the round for every stage after it (live 2026-12-12: 4-6-6 stopped the run
                # before 5-1). A lost fight costs no stamina, only time.
                return self._finalize(observation, self._sweep_give_up_stage(observation))
            if self.stats.consecutive_defeats >= self._config.max_consecutive_defeats:
                return self._finalize(
                    observation,
                    ActionPlan(
                        kind=ActionKind.STOP,
                        state=ScreenState.BATTLE_DEFEAT,
                        reason=(
                            f"连续战败达到阈值 "
                            f"({self.stats.consecutive_defeats}/{self._config.max_consecutive_defeats})，"
                            "当前阵容打不过这一关，后面也推不下去，已停机"
                        ),
                        stop_reason=StopReason.DEFEAT_LIMIT,
                    ),
                )

            retry = self._find_button(
                observation,
                self._rules.buttons.retry_battle,
                exact=True,
                roi_key="bottom_actions",
            )
            if retry is not None:
                box, label = retry
                return self._finalize(
                    observation,
                    ActionPlan(
                        kind=ActionKind.CLICK,
                        state=ScreenState.BATTLE_DEFEAT,
                        reason=(
                            f"战败 ({self.stats.consecutive_defeats}/"
                            f"{self._config.max_consecutive_defeats})，点击 '{label}' 重新挑战"
                        ),
                        target_px=box.bbox.center,
                        target_label=label,
                        wait_sec=self._rules.timings.post_click_delay_sec,
                        matched_box=box,
                    ),
                )

            exit_btn = self._find_button(
                observation,
                self._rules.buttons.battle_exit + self._rules.buttons.continue_or_leave,
                exact=False,
                roi_key="bottom_actions",
            )
            if exit_btn is not None:
                box, label = exit_btn
                return self._finalize(
                    observation,
                    ActionPlan(
                        kind=ActionKind.CLICK,
                        state=ScreenState.BATTLE_DEFEAT,
                        reason=f"战败页未见重试按钮，点击 '{label}' 返回",
                        target_px=box.bbox.center,
                        target_label=label,
                        wait_sec=self._rules.timings.post_click_delay_sec,
                        matched_box=box,
                    ),
                )

            # Pure-icon fallback for `BattleFail_Main/Button/Btn_Replay` (`RedoText` has `m_IsActive=False` in live build)
            vp = observation.viewport
            replay_icon_px = (
                vp.left + int(round(0.874 * vp.width)),
                vp.top + int(round(0.936 * vp.height)),
            )
            return self._finalize(
                observation,
                ActionPlan(
                    kind=ActionKind.CLICK,
                    state=ScreenState.BATTLE_DEFEAT,
                    reason=(
                        f"战败 ({self.stats.consecutive_defeats}/"
                        f"{self._config.max_consecutive_defeats})，点击右下角重试圆钮重新挑战"
                    ),
                    target_px=replay_icon_px,
                    target_label="重新挑战图标(↻)",
                    wait_sec=self._rules.timings.post_click_delay_sec,
                ),
            )

        # --- Priority 5: Battle Victory (`BattleResult_Main`) ---
        victory_hit, next_btn = self._is_battle_victory_screen(observation, joined)
        if victory_hit is not None:
            self.stats.consecutive_defeats = 0
            self.stats.reconnect_attempts = 0
            if not self._victory_counted_for_screen:
                self.stats.stages_cleared += 1
                self._victory_counted_for_screen = True

            # Verify 3-star completion on `BattleResult_Main` when `三星优先` (`three_star`) or `从头查漏补星` is active!
            v_stars = observation.star_conditions
            v_earned = sum(1 for c in v_stars if c.achieved)
            incomplete_note = ""
            # Only the sweep skips a stage for the rest of the run once fought, so only there can a missed
            # star go unnoticed; elsewhere the detail page is read again on the next visit.
            if self._config.sweep_from_start and len(v_stars) != 3:
                # The condition rows fade in after the result frame first shows; live 2026-12-12 4-4-6
                # was left at 2/3 because 「章节完成」 was pressed before they appeared.
                if self._victory_star_waits < _VICTORY_STAR_WAITS:
                    self._victory_star_waits += 1
                    return self._finalize(
                        observation,
                        ActionPlan(
                            kind=ActionKind.WAIT,
                            state=ScreenState.BATTLE_VICTORY,
                            reason=(
                                f"结算页还没读到三条星级条件（第 {self._victory_star_waits} 次），"
                                "等待面板显示完再核对星数"
                            ),
                            wait_sec=0.8,
                        ),
                    )
                if self._victory_star_waits == _VICTORY_STAR_WAITS:
                    self._victory_star_waits += 1
                    self.stats.report.record_task(
                        "crusade",
                        status="partial",
                        skip_reason=f"{self._active_stage_title or '当前关'}：结算页没读到星级条件，星数未确认",
                    )
                incomplete_note = "（结算页没读到星级条件，星数未确认）"
            if (
                (self._config.clear_strategy == "three_star" or self._config.sweep_from_start)
                and len(v_stars) == 3
                and v_earned < 3
            ):
                if not self._victory_star_rechecked:
                    self._victory_star_rechecked = True
                    return self._finalize(
                        observation,
                        ActionPlan(
                            kind=ActionKind.WAIT,
                            state=ScreenState.BATTLE_VICTORY,
                            reason=f"战斗胜利结算星级复核中（当前识别 {v_earned}/3 星），等待 0.8 秒确认星标动画稳定",
                            wait_sec=0.8,
                        ),
                    )
                unmet_v = [c.text for c in v_stars if not c.achieved]
                unmet_desc = f"（未达成：{'、'.join(unmet_v)}）" if unmet_v else ""
                st_name = (
                    f"{self._active_stage_area.display_name} 关卡{self._active_stage_no}"
                    if (self._active_stage_area is not None and self._active_stage_no > 0)
                    else (self._active_stage_title or "当前关卡")
                )
                if self._config.incomplete_three_star_action == "pause":
                    return self._finalize(
                        observation,
                        ActionPlan(
                            kind=ActionKind.STOP,
                            state=ScreenState.BATTLE_VICTORY,
                            reason=(
                                f"「{st_name}」虽已过关但仅获 {v_earned}/3 星{unmet_desc}，"
                                "按「三星优先 → 未满三星直接暂停」策略已安全暂停"
                            ),
                            stop_reason=StopReason.THREE_STAR_INCOMPLETE,
                        ),
                    )
                self._record_attempted_incomplete_stage()
                incomplete_note = f"（本场 {v_earned}/3 星{unmet_desc}，按设定本轮不重打该关）"
                if not self._victory_counted_incomplete:
                    self._victory_counted_incomplete = True
                    self.stats.report.record_task(
                        "crusade",
                        status="partial",
                        skip_reason=f"{st_name}：打赢了但本场只有 {v_earned}/3 星{unmet_desc}，本轮不重打",
                    )

            if (
                self._active_stage_area is not None
                and self._active_stage_no >= self._active_stage_area.stage_count
            ):
                if self._mark_area_completed(self._active_stage_area):
                    return self._finalize(
                        observation,
                        ActionPlan(
                            kind=ActionKind.STOP,
                            state=ScreenState.BATTLE_VICTORY,
                            reason=(
                                f"已成功通关设定目标章节「{self._active_stage_area.display_name}」"
                                f"第 {self._active_stage_no} 关，目标队列全部完成，安全停止"
                            ),
                            stop_reason=StopReason.TARGET_STAGE_REACHED,
                        ),
                    )

            if self._config.max_stages > 0 and self.stats.stages_cleared >= self._config.max_stages:
                return self._finalize(
                    observation,
                    ActionPlan(
                        kind=ActionKind.STOP,
                        state=ScreenState.BATTLE_VICTORY,
                        reason=(
                            f"已通关 {self.stats.stages_cleared} 关，"
                            f"达到本次设定上限 ({self._config.max_stages})，安全停止"
                        ),
                        stop_reason=StopReason.MAX_STAGES_REACHED,
                    ),
                )

            if next_btn is not None:
                box, label = next_btn
                is_sec_complete = "章节完成" in normalize_text(label)
                if is_sec_complete and self._locked_chapter_backtracks > 0:
                    self._advance_to_next_area = True
                if is_sec_complete and self._active_stage_area is not None:
                    self._completed_areas.add(self._area_key(self._active_stage_area))
                    self._just_finished_area = self._active_stage_area
                reason_msg = (
                    f"战斗胜利{incomplete_note}，当前小章节已通关（累计通关 {self.stats.stages_cleared} 关），点击 '{label}' 返回选关推进下一小章"
                    if is_sec_complete
                    else f"战斗胜利{incomplete_note}（累计通关 {self.stats.stages_cleared} 关），点击 '{label}' 推进下一关"
                )
                return self._finalize(
                    observation,
                    ActionPlan(
                        kind=ActionKind.CLICK,
                        state=ScreenState.BATTLE_VICTORY,
                        reason=reason_msg,
                        target_px=box.bbox.center,
                        target_label=label,
                        wait_sec=self._rules.timings.post_click_delay_sec,
                        matched_box=box,
                    ),
                )

            exit_or_cont = self._find_button(
                observation,
                self._rules.buttons.battle_exit + self._rules.buttons.continue_or_leave,
                exact=True,
                roi_key="bottom_actions",
            )
            if exit_or_cont is not None and "自动进入" not in joined:
                box, label = exit_or_cont
                return self._finalize(
                    observation,
                    ActionPlan(
                        kind=ActionKind.CLICK,
                        state=ScreenState.BATTLE_VICTORY,
                        reason=f"战斗胜利结算页未出现「下一关」，点击 '{label}' 返回选关页继续推进新区域",
                        target_px=box.bbox.center,
                        target_label=label,
                        wait_sec=self._rules.timings.post_click_delay_sec,
                        matched_box=box,
                    ),
                )

            # Fallback if `Btn_Next` text was missed by OCR on second consecutive victory observation
            if self.stats.last_state == ScreenState.BATTLE_VICTORY and "自动进入" not in joined:
                vp = observation.viewport
                fallback_next_px = (
                    vp.left + int(round(0.880 * vp.width)),
                    vp.top + int(round(0.953 * vp.height)),
                )
                return self._finalize(
                    observation,
                    ActionPlan(
                        kind=ActionKind.CLICK,
                        state=ScreenState.BATTLE_VICTORY,
                        reason=f"战斗胜利结算完毕（累计通关 {self.stats.stages_cleared} 关），点击右下角结算前进按钮",
                        target_px=fallback_next_px,
                        target_label="结算前进按钮",
                        wait_sec=self._rules.timings.post_click_delay_sec,
                    ),
                )

            return self._finalize(
                observation,
                ActionPlan(
                    kind=ActionKind.WAIT,
                    state=ScreenState.BATTLE_VICTORY,
                    reason="战斗胜利结算中，等待「下一关」按钮或自动切换倒计时",
                    wait_sec=self._config.poll_interval_sec,
                ),
            )

        # --- Priority 6: BAAS `deal_with_pop_ups` Celebration / First-Clear / Level-Up Overlays ---
        # Filter out top world-broadcast marquee (`SR32将限定SSR...星等提升至6星`) so marquee announcements
        # on `< 关卡` / `< 组队` never masquerade as a level-up modal!
        non_marquee_joined = " ".join(
            normalize_text(b.text)
            for b in observation.ocr_boxes
            if "星等提升至" not in normalize_text(b.text)
            and "契约调教" not in normalize_text(b.text)
        )
        is_part_select_overlay = (
            "第一部" in non_marquee_joined
            and "第二部" in non_marquee_joined
            and "空白处关闭" in non_marquee_joined
        )
        reward_hit = (
            None
            if is_part_select_overlay
            else (
                self._has_any_phrase(non_marquee_joined, self._rules.reward_popup_phrases)
                or self._detect_new_hero_splash(observation)
            )
        )
        if reward_hit is not None and not self._guard.screen_has_any_spend_keyword(observation):
            vp = observation.viewport
            # 6a. Framed dialog confirmation buttons (`确认` / `确定` / `OK` / `点击离开` / `继续`)
            framed_ack = self._find_button(
                observation,
                self._rules.buttons.confirm_non_spend + ["点击离开", "继续"],
                exact=True,
            )
            if framed_ack is not None:
                box, _ = framed_ack
                return self._finalize(
                    observation,
                    ActionPlan(
                        kind=ActionKind.CLICK,
                        state=ScreenState.REWARD_OR_CONTINUE,
                        reason=f"检测到奖励/升级弹窗（{reward_hit}），点击 '{box.text}' 继续推进",
                        target_px=box.bbox.center,
                        target_label=box.text,
                        wait_sec=self._rules.timings.post_click_delay_sec,
                        matched_box=box,
                    ),
                )

            # 6b. Tap-anywhere celebration / achievement / milestone overlays (`Global_CongratulationGet_Frame`,
            # `达成成就`, `完成主线章节 SSR英雄免费纳入囊中`):
            # IMPORTANT live-verified geometry: `请点击任一处` sits at `norm_y ≈ 0.97` BELOW the clickable
            # `Img_Click_toClose` collider (`[0.09..0.91]`), whereas `(0.50, 0.88)` (`y=835`) is BOTH inside
            # the `达成成就` collider AND in the outer `ClickAnyClose` backdrop below centered milestone cards!
            has_primary_page_chrome = any(
                self._has_top_left_header_word(observation, h)
                for h in ("讨伐", "关卡", "组队", "冒险")
            ) or any(
                k in non_marquee_joined
                for k in ("战斗开始", "战斗准备", "每日限量", "最新进度", "获得经验")
            )
            if not has_primary_page_chrome:
                is_wide_milestone_card = (
                    "完成主线章节" in non_marquee_joined or "免费纳入囊中" in non_marquee_joined
                )
                backdrop_anchors = (
                    ((0.05, 0.50), (0.50, 0.92))
                    if is_wide_milestone_card
                    else ((0.50, 0.88), (0.06, 0.50))
                )
                nx, ny = backdrop_anchors[self._tap_anywhere_cursor % len(backdrop_anchors)]
                self._tap_anywhere_cursor += 1
                tap_px = (
                    vp.left + int(round(nx * vp.width)),
                    vp.top + int(round(ny * vp.height)),
                )
                return self._finalize(
                    observation,
                    ActionPlan(
                        kind=ActionKind.CLICK,
                        state=ScreenState.REWARD_OR_CONTINUE,
                        reason=f"检测到全屏奖励/成就弹层（{reward_hit}），点击热区内安全空白处关闭并继续",
                        target_px=tap_px,
                        target_label="空白处关闭弹层",
                        wait_sec=self._rules.timings.post_click_delay_sec,
                    ),
                )

        # --- Priority 7: Story Skip (`Story_PerfromUI`, `Global_TeachSkip`, `观看剧情` dialog) ---
        if self._config.auto_skip_story:
            no_spend_on_screen = not self._guard.screen_has_any_spend_keyword(observation)

            # 7a. `要观看战斗展演吗？` -> click `略过展演`
            if no_spend_on_screen and ("战斗展演" in joined or "略过展演" in joined):
                skip_exhibit = self._find_button(observation, ["略过展演"], exact=True)
                if skip_exhibit is not None:
                    box, label = skip_exhibit
                    return self._finalize(
                        observation,
                        ActionPlan(
                            kind=ActionKind.CLICK,
                            state=ScreenState.STORY_SKIP,
                            reason=f"检测到战斗展演询问弹窗，点击「{label}」直接跳过",
                            target_px=box.bbox.center,
                            target_label=label,
                            wait_sec=self._rules.timings.post_click_delay_sec,
                            matched_box=box,
                        ),
                    )

            # 7b. Story / tutorial skip confirmation modal (`观看剧情` + `确认` / `跳过整段教学` + `确认`)
            watch_story_hit = self._has_any_phrase(joined, self._rules.buttons.story_watch_marker)
            has_skip_dialog = watch_story_hit is not None or (
                "跳过" in joined and "已开启" not in joined
            )
            if has_skip_dialog and no_spend_on_screen:
                confirm_skip = self._find_button(
                    observation,
                    self._rules.buttons.confirm_non_spend,
                    exact=True,
                    roi_key="center_modal",
                )
                if confirm_skip is not None:
                    box, label = confirm_skip
                    return self._finalize(
                        observation,
                        ActionPlan(
                            kind=ActionKind.CLICK,
                            state=ScreenState.STORY_SKIP,
                            reason=f"检测到剧情跳过确认弹窗，点击 '{label}' 跳过剧情",
                            target_px=box.bbox.center,
                            target_label=label,
                            wait_sec=self._rules.timings.post_click_delay_sec,
                            matched_box=box,
                        ),
                    )

            # 7c. Explicit `SKIP` / `跳过` / `跳过教学` OCR button
            skip_btn = self._find_button(
                observation,
                self._rules.buttons.skip_story,
                exact=False,
                roi_key="skip_top_right",
                exclude_substrings=("跳过战斗演出", "已开启", "已关闭"),
            )
            if skip_btn is not None:
                box, _ = skip_btn
                return self._finalize(
                    observation,
                    ActionPlan(
                        kind=ActionKind.CLICK,
                        state=ScreenState.STORY_SKIP,
                        reason=f"检测到剧情跳过按钮 '{box.text}'，点击跳过",
                        target_px=box.bbox.center,
                        target_label=box.text,
                        wait_sec=self._rules.timings.post_click_delay_sec,
                        matched_box=box,
                    ),
                )

            # 7c2. In-battle 「目标连线」 pause page (battle frozen): top-left 「返回战斗」. Only the arrow
            # icon left of the text reacts to taps (live 2026-12-12). Its white icon row also fooled
            # the story ⏩ detector below for 14 minutes.
            back_to_battle = next(
                (
                    b for b in observation.ocr_boxes
                    if b.norm_x <= 0.30 and b.norm_y <= 0.25 and "返回战斗" in normalize_text(b.text)
                ),
                None,
            )
            if back_to_battle is not None and any(
                k in joined for k in ("战斗类型", "攻击目标", "显示被动效果")
            ):
                vp = observation.viewport
                arrow_x = back_to_battle.bbox.left - int(round(0.030 * vp.width))
                return self._finalize(
                    observation,
                    ActionPlan(
                        kind=ActionKind.CLICK,
                        state=ScreenState.BATTLE_ACTIVE,
                        reason="战斗被暂停在「目标连线」说明页，点击左上角「返回战斗」继续战斗",
                        target_px=(max(arrow_x, vp.left + 2), back_to_battle.bbox.center[1]),
                        target_label="返回战斗",
                        wait_sec=self._rules.timings.post_click_delay_sec,
                    ),
                )

            # 7d. Visual `Story_PerfromUI` bottom-right green `⏩` button inside 5 white-ringed icons
            # (Main-story dialogue hides `Title_Story` `OFF`/`ON`, leaving only the 5 pure icons!)
            if observation.story_skip_icon_px is not None and no_spend_on_screen:
                return self._finalize(
                    observation,
                    ActionPlan(
                        kind=ActionKind.CLICK,
                        state=ScreenState.STORY_SKIP,
                        reason="检测到剧情对话右下角圆标工具栏，点击绿色「⏩」快进跳过按钮",
                        target_px=observation.story_skip_icon_px,
                        target_label="剧情快进跳过(⏩)",
                        wait_sec=self._rules.timings.post_click_delay_sec,
                    ),
                )

            # 7e. Fallback `OFF`/`ON` horizontal anchor offset (HCG Spine mode)
            icon_skip = self._find_story_icon_skip(observation, joined)
            if icon_skip is not None:
                target_px, anchor_box = icon_skip
                return self._finalize(
                    observation,
                    ActionPlan(
                        kind=ActionKind.CLICK,
                        state=ScreenState.STORY_SKIP,
                        reason=(
                            f"检测到剧情演出底栏（锚点 '{anchor_box.text}'），"
                            "点击右侧快进跳过图标"
                        ),
                        target_px=target_px,
                        target_label="剧情跳过图标",
                        wait_sec=self._rules.timings.post_click_delay_sec,
                        matched_box=anchor_box,
                    ),
                )

        # --- Priority 8: Active Battle (`Battle_Main`) ---
        battle_hit = self._detect_active_battle(observation, joined)
        auto_plan = self._battle_auto.plan(observation, ScreenState.BATTLE_ACTIVE)
        if battle_hit is not None and auto_plan is not None:
            return self._finalize(observation, auto_plan)
        if battle_hit is not None:
            if self._update_stuck_tracker(observation, ScreenState.BATTLE_ACTIVE):
                return self._finalize(
                    observation,
                    ActionPlan(
                        kind=ActionKind.STOP,
                        state=ScreenState.BATTLE_ACTIVE,
                        reason="战斗画面长时间静止超时，安全停机",
                        stop_reason=StopReason.STUCK_TIMEOUT,
                    ),
                )
            if self._config.auto_skip_battle_anim:
                skip_battle = self._find_button(
                    observation,
                    self._rules.buttons.skip_battle_anim,
                    exact=True,
                    exclude_substrings=("已开启", "已关闭"),
                )
                if skip_battle is not None:
                    box, label = skip_battle
                    return self._finalize(
                        observation,
                        ActionPlan(
                            kind=ActionKind.CLICK,
                            state=ScreenState.BATTLE_ACTIVE,
                            reason=f"战斗中点击 '{label}'",
                            target_px=box.bbox.center,
                            target_label=label,
                            wait_sec=self._rules.timings.battle_wait_sec,
                            matched_box=box,
                        ),
                    )
            return self._finalize(
                observation,
                ActionPlan(
                    kind=ActionKind.WAIT,
                    state=ScreenState.BATTLE_ACTIVE,
                    reason=f"战斗自动进行中（{battle_hit}），等待战斗结算",
                    wait_sec=self._rules.timings.battle_wait_sec,
                ),
            )

        # --- Priority 8.5: Team Filter Modal (`Role0_team_Filter`) ---
        filter_plan = self._decide_team_filter_modal(observation, joined)
        if filter_plan is not None:
            return self._finalize(observation, filter_plan)

        # --- Priority 9: Team Preparation / Start Battle (`Role0_team` + `Fight_team_Anime`) ---
        start_btn = self._find_button(
            observation,
            self._rules.buttons.start_battle,
            exact=True,
            roi_key="bottom_actions",
        )
        if start_btn is not None:
            s_box, s_label = start_btn
            return self._finalize(observation, self._decide_stage_prep(observation, s_box, s_label))

        # --- Priority 9.5: Stage Detail / Star Condition Check (`Level_LevelClass_close` / `< 关卡`) ---
        detail_plan = self._decide_stage_detail(observation, joined)
        if detail_plan is not None:
            return self._finalize(observation, detail_plan)

        # --- Priority 10: Wrong Sub-Page Recovery (e.g. `< 挑战关卡` / `< 素材关卡`) ---
        wrong_header = self._detect_wrong_subpage_header(observation)
        if wrong_header is not None:
            box, header_name = wrong_header
            return self._finalize(
                observation,
                ActionPlan(
                    kind=ActionKind.CLICK,
                    state=ScreenState.WRONG_SUBPAGE,
                    reason=f"当前位于「{header_name}」而非主线讨伐，点击左上角返回按钮退回冒险页",
                    target_px=box.bbox.center,
                    target_label=f"返回({header_name})",
                    wait_sec=self._rules.timings.post_click_delay_sec,
                    matched_box=box,
                ),
            )

        # --- Priority 10.5: Crusade Part Selection Popup (`Level_Main_Select`: `第一部` / `第二部`) ---
        part_plan = self._decide_crusade_part_select(observation, joined)
        if part_plan is not None:
            return self._finalize(observation, part_plan)

        # --- Priority 11: Crusade Stage Select Screen (`Level_return_Main_new`) ---
        if (
            self._has_top_left_header_word(observation, "讨伐")
            or self._has_any_phrase(joined, self._rules.crusade_map_phrases) is not None
        ):
            return self._finalize(observation, self._decide_crusade_map(observation, joined))

        # --- Priority 12: Adventure Screen -> Enter Crusade (`Level_Top_OB`) ---
        if self._config.enable_wakeup_nav:
            crusade_btn = self._find_button(
                observation, self._rules.buttons.enter_crusade, exact=True
            )
            if crusade_btn is not None:
                box, label = crusade_btn
                return self._finalize(
                    observation,
                    ActionPlan(
                        kind=ActionKind.CLICK,
                        state=ScreenState.CRUSADE_ENTRY,
                        reason=f"冒险页检测到主线「{label}」入口，点击进入讨伐选关",
                        target_px=box.bbox.center,
                        target_label=label,
                        wait_sec=self._rules.timings.post_click_delay_sec,
                        matched_box=box,
                    ),
                )

            # --- Priority 13: Main Lobby -> Enter Adventure ---
            adv_btn = self._find_button(
                observation, self._rules.buttons.enter_adventure, exact=True
            )
            if adv_btn is not None:
                box, label = adv_btn
                return self._finalize(
                    observation,
                    ActionPlan(
                        kind=ActionKind.CLICK,
                        state=ScreenState.ADVENTURE_ENTRY,
                        reason=f"主界面检测到「{label}」入口，点击进入冒险地图",
                        target_px=box.bbox.center,
                        target_label=label,
                        wait_sec=self._rules.timings.post_click_delay_sec,
                        matched_box=box,
                    ),
                )

        # --- Priority 14: Safe Generic Continue / Close ---
        if not self._guard.screen_has_any_spend_keyword(observation):
            cont_btn = self._find_button(
                observation, self._rules.buttons.continue_or_leave, exact=True
            )
            if cont_btn is not None:
                box, label = cont_btn
                return self._finalize(
                    observation,
                    ActionPlan(
                        kind=ActionKind.CLICK,
                        state=ScreenState.REWARD_OR_CONTINUE,
                        reason=f"检测到继续/关闭提示 '{label}'，点击继续",
                        target_px=box.bbox.center,
                        target_label=label,
                        wait_sec=self._rules.timings.post_click_delay_sec,
                        matched_box=box,
                    ),
                )

        # --- Priority 15: a known non-crusade sub-page (game left on 公会挖矿 etc.) ---
        # Live 2026-12-12: a crusade-only run started there waited 45 s and stopped stuck.
        title = find_box(observation, _OTHER_PAGE_TITLES, roi=(0.0, 0.0, 0.22, 0.09), exact=True)
        if title is not None:
            return self._finalize(
                observation,
                navigate_back_to_lobby(observation, self._guard, purpose_zh=f"从「{title.text}」回大厅去推主线"),
            )

        # --- Priority 16: the lobby hid its whole UI after sitting idle (only the background CG
        # and the server ticker are left; live 2026-12-12 16:14: crusade waited 45 s and stopped
        # stuck). Any tap brings the UI back. Only after several text-free frames, so a loading
        # screen gets its time first, and at most 3 taps per blank stretch.
        if self._blank_frames >= _BLANK_FRAMES_BEFORE_WAKE and self._blank_wake_taps < 3:
            self._blank_wake_taps += 1
            self._blank_frames = 0
            return self._finalize(
                observation,
                ActionPlan(
                    kind=ActionKind.CLICK,
                    state=ScreenState.LOBBY_NAV,
                    reason="画面上一个按钮都没有（大厅放久了会隐藏界面），点一下画面中间把界面叫回来",
                    target_px=observation.viewport.to_px(0.5, 0.5),
                    target_label="唤醒界面",
                    wait_sec=1.5,
                ),
            )

        # The title screen, announcement and ad carousel, when 主线讨伐 runs without 开始唤醒 (the
        # CLI, or wake-up unticked; live 2026-12-13 it waited on each and stopped as stuck)
        notice = close_opening_screens(observation)
        if notice is not None:
            return self._finalize(observation, notice)

        # --- Fallback: Unknown / Loading + Stuck Guard (handled in _finalize) ---
        return self._finalize(
            observation,
            ActionPlan(
                kind=ActionKind.WAIT,
                state=ScreenState.UNKNOWN,
                reason="当前画面无匹配按钮（可能在加载或过场动画中），继续等待",
                wait_sec=self._config.poll_interval_sec,
            ),
        )
