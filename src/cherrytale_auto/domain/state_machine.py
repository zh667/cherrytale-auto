from __future__ import annotations

import re

from .config_loader import CrusadeRules
from .models import (
    ActionKind,
    ActionPlan,
    FrameObservation,
    OcrBox,
    RunConfig,
    RunStats,
    ScreenState,
    StopReason,
)
from .safety import DiamondSafetyGuard, normalize_text

_STAGE_WAVE_RE = re.compile(r"^stage[1-9]\d*$")
_LEVEL_LOCK_RE = re.compile(r"^lv\d+$")
_STAGE_DIGIT_RE = re.compile(r"^[1-9]$")
_DROP_LIMIT_RE = re.compile(r"^\d+/\d+$")


class CrusadeStateMachine:
    """Declarative priority state machine for Cherry Tale main-story Crusade progression.

    Pure domain component verified against decompiled Unity UI prefabs (`Level_Top_OB`,
    `Level_return_Main_new`, `Role0_team`, `Fight_team_Anime`, `Story_PerfromUI`,
    `Global_TeachSkip`, `Global_TextDialog`, `Battle_Main`, `BattleResult_Main`,
    `BattleFail_Main`, `Global_MainUI_UseEnergy`, `Global_NoneStackUI_All`).
    """

    _TOP_LEFT_HEADER_ROI = (0.0, 0.0, 0.26, 0.12)
    _TOP_CURRENCY_BAR_ROI = (0.26, 0.0, 0.80, 0.10)

    def __init__(self, rules: CrusadeRules, config: RunConfig) -> None:
        self._rules = rules
        self._config = config
        self._guard = DiamondSafetyGuard(rules.safety)
        self.stats = RunStats()

        self._last_frame_hash: str = ""
        self._last_progress_ts: float | None = None
        self._victory_counted_for_screen: bool = False
        self._defeat_counted_for_screen: bool = False

        # Per-visit Crusade map & team prep state trackers
        self._news_clicked_on_crusade_visit: bool = False
        self._crusade_map_attempts: int = 0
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

        # Two passes if ROI hint given: prefer ROI match first, fallback to full frame.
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

    def _has_top_left_crusade_header(self, observation: FrameObservation) -> bool:
        for box in observation.ocr_boxes:
            if not self._is_in_top_left_header(box):
                continue
            b_norm = normalize_text(box.text)
            if b_norm == "讨伐" or ("讨伐" in b_norm and "购买" not in b_norm):
                return True
        return False

    def _is_battle_victory_screen(
        self, observation: FrameObservation, joined: str
    ) -> tuple[str | None, tuple[OcrBox, str] | None]:
        """Detect `BattleResult_Main` (where '胜利' is a sprite, localized texts are 获得经验/获得道具/下一关)."""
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

    def _is_battle_defeat_screen(self, observation: FrameObservation, joined: str) -> str | None:
        """Detect `BattleFail_Main` (explicit defeat phrase or STATS/Redo/EXIT without victory text)."""
        hit = self._has_any_phrase(joined, self._rules.defeat_phrases)
        if hit is not None:
            return hit

        # On BattleFail_Main, "失败" is an art sprite while bottom buttons are STATS + Redo + EXIT.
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
        if hit is not None:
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
        """Locate icon-only `SkipBtn` on `Story_PerfromUI` from `BtnGroup` `OFF`/`ON` anchor.

        Decompiled `Story_PerfromUI/BackGround_FullScreen/BtnGroup` uses a `MiddleRight`
        `HorizontalLayoutGroup` (`spacing=10`): `Title_Story(130)` -> `Root_word(45)` ->
        `Root_Auto(45)` -> `Root_Close(45)` -> `Root_Skip(45)`. Because `Root_info` sits to the
        right of `Root_Skip`, the offset from `Btn_Story` (`OFF`/`ON`) to `SkipBtn` is invariant:
        `+0.206 * viewport.width` from `OFF` and `+0.231 * viewport.width` from `ON` at identical Y.
        """
        if self._guard.screen_has_any_spend_keyword(observation):
            return None

        # Never trigger on screens with top-left `<` back headers or known non-story UI markers
        if any(self._is_in_top_left_header(b) for b in observation.ocr_boxes):
            return None

        non_story_markers = (
            self._rules.safety.lobby_marker_phrases
            + self._rules.crusade_map_phrases
            + self._rules.stage_prep_phrases
            + self._rules.buttons.start_battle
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

    def _decide_crusade_part_select(
        self, observation: FrameObservation, joined: str
    ) -> ActionPlan | None:
        """Select Part 1 / Part 2 card on `Level_Main_Select` popup after clicking `讨伐`.

        Excludes `Level_return_Main_new`'s top-left Part switcher dropdown (`norm_x=0.043`) by
        requiring card titles inside `crusade_part_cards` (`0.18 <= norm_x <= 0.85`) and absence
        of `crusade_map_phrases` (`最新进度` / `每日限量`).
        """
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
        if self._config.crusade_part == "part1" and "第一部" in part_cards:
            chosen_title = "第一部"
        elif self._config.crusade_part == "part2" and "第二部" in part_cards:
            chosen_title = "第二部"
        else:
            for title in self._rules.part_select_titles:
                if title in part_cards and not _is_card_hundred_percent(part_cards[title]):
                    chosen_title = title
                    break
            if chosen_title is None:
                # Fallback to the latest visible Part card
                chosen_title = list(part_cards.keys())[-1]

        chosen_box = part_cards[chosen_title]
        vp = observation.viewport
        tx = chosen_box.bbox.center[0]
        # Click center of `StoryCg` inside `Story_BG` (0.18 * canvas height below `Text_Title`)
        ty = min(
            chosen_box.bbox.center[1] + int(round(0.18 * vp.height)),
            vp.top + int(round(0.75 * vp.height)),
        )
        mode_note = (
            "按你指定的部数"
            if self._config.crusade_part in ("part1", "part2")
            else "自动按未满 100% 进度优先"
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

    def _decide_crusade_map(self, observation: FrameObservation) -> ActionPlan:
        """Select the frontier stage on `Level_return_Main_new` (`讨伐` stage list)."""
        vp = observation.viewport
        stage_x = vp.left + int(round(0.85 * vp.width))

        # 1. Explicit tutorial/frontier arrow text `点击进入关卡`
        hint = self._find_button(
            observation, self._rules.buttons.enter_stage_hint, exact=False
        )
        if hint is not None:
            box, label = hint
            if box.norm_y < 0.16:
                ty = min(
                    box.bbox.center[1] + int(round(0.18 * vp.height)),
                    vp.top + int(round(0.80 * vp.height)),
                )
            else:
                ty = box.bbox.center[1]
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
        # Strictly right of `StoryBox` (`norm_x=0.749`) so HCG preview is never clicked.
        stage_new_boxes = [
            b
            for b in observation.ocr_boxes
            if normalize_text(b.text) == "new"
            and 0.780 <= b.norm_x <= 0.865
            and 0.14 <= b.norm_y <= 0.86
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
                reason="讨伐选关页右侧列表检测到新解锁关卡「New」，点击进入关卡备战",
                target_px=(stage_x, ty),
                target_label="讨伐新关卡(New)",
                wait_sec=self._rules.timings.post_click_delay_sec,
                matched_box=target_new,
            )

        # 3. Click `最新进度` (`Botton_NewsSection`) once per Crusade map visit to jump to frontier
        if not self._news_clicked_on_crusade_visit:
            latest_btn = self._find_button(
                observation, self._rules.buttons.latest_progress, exact=True
            )
            if latest_btn is not None:
                box, label = latest_btn
                self._news_clicked_on_crusade_visit = True
                return ActionPlan(
                    kind=ActionKind.CLICK,
                    state=ScreenState.CRUSADE_MAP,
                    reason="讨伐选关页未见「New」标记，先点击「最新进度」跳转到最新解锁章节",
                    target_px=box.bbox.center,
                    target_label=label,
                    wait_sec=self._rules.timings.post_click_delay_sec,
                    matched_box=box,
                )

        # 4. Inspect right-side `Section/LevelView` unlocked stage rows vs `Lv.XX` level locks
        lock_boxes = [
            b
            for b in observation.ocr_boxes
            if 0.78 <= b.norm_x <= 0.89
            and 0.15 <= b.norm_y <= 0.88
            and _LEVEL_LOCK_RE.match(normalize_text(b.text))
        ]
        lock_min_y = min((b.norm_y for b in lock_boxes), default=1.0)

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
            ordered = sorted(unlocked_rows, key=lambda b: b.norm_y, reverse=True)
            candidates: list[tuple[int, str, OcrBox | None]] = [
                (b.bbox.center[1], f"讨伐关卡({b.text})", b) for b in ordered
            ]
            bottom_row = ordered[0]
            boss_slot_norm_y = bottom_row.norm_y + 0.128
            if boss_slot_norm_y < min(lock_min_y - 0.04, 0.84):
                candidates.insert(
                    1,
                    (
                        vp.top + int(round(boss_slot_norm_y * vp.height)),
                        "讨伐前沿Boss关卡",
                        None,
                    ),
                )
            pick_y, pick_label, pick_box = candidates[self._crusade_map_attempts % len(candidates)]
            self._crusade_map_attempts += 1
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=ScreenState.CRUSADE_MAP,
                reason=f"讨伐选关页选择右侧已解锁关卡「{pick_label}」进入备战",
                target_px=(stage_x, pick_y),
                target_label=pick_label,
                wait_sec=self._rules.timings.post_click_delay_sec,
                matched_box=pick_box,
            )

        if lock_boxes and lock_min_y <= 0.28 and self._crusade_map_attempts >= 2:
            return ActionPlan(
                kind=ActionKind.STOP,
                state=ScreenState.CHAPTER_END,
                reason=f"当前前沿关卡受等级限制（{lock_boxes[0].text}）尚未开放，已安全停机",
                stop_reason=StopReason.CHAPTER_END,
            )

        # 5. Pure-icon fallback inside right-hand `Section/LevelView` (`norm_x=0.85`, safe stage column)
        candidate_ys = [y for y in (0.24, 0.37, 0.50, 0.63, 0.76) if y < (lock_min_y - 0.04)]
        if candidate_ys:
            norm_y = candidate_ys[self._crusade_map_attempts % len(candidate_ys)]
            self._crusade_map_attempts += 1
            ty = vp.top + int(round(norm_y * vp.height))
            return ActionPlan(
                kind=ActionKind.CLICK,
                state=ScreenState.CRUSADE_MAP,
                reason="讨伐选关页右侧列表未识别到文字编号，点击前沿关卡卡片区域进入备战",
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

        # Active battle gets a wider timeout (at least 3 minutes) so long boss fights don't abort.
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

        if plan.state != ScreenState.CRUSADE_MAP and plan.state != ScreenState.UNKNOWN:
            self._news_clicked_on_crusade_visit = False
            self._crusade_map_attempts = 0
        if plan.state != ScreenState.STAGE_PREP:
            self._stage_prep_same_hash = ""
            self._stage_prep_clicks_on_hash = 0

        self.stats.last_state = plan.state
        if plan.kind == ActionKind.STOP:
            self.stats.stop_reason = plan.stop_reason
        if plan.state != ScreenState.BATTLE_VICTORY:
            self._victory_counted_for_screen = False
        if plan.state != ScreenState.BATTLE_DEFEAT:
            self._defeat_counted_for_screen = False
        return plan

    def decide(self, observation: FrameObservation) -> ActionPlan:
        """Evaluate current observation and return next action."""
        self.stats.ticks += 1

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

            if self.stats.consecutive_defeats >= self._config.max_consecutive_defeats:
                return self._finalize(
                    observation,
                    ActionPlan(
                        kind=ActionKind.STOP,
                        state=ScreenState.BATTLE_DEFEAT,
                        reason=(
                            f"连续战败达到阈值 "
                            f"({self.stats.consecutive_defeats}/{self._config.max_consecutive_defeats})，"
                            "安全停机防止卡关耗体"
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

            return self._finalize(
                observation,
                ActionPlan(
                    kind=ActionKind.WAIT,
                    state=ScreenState.BATTLE_DEFEAT,
                    reason="检测到战败结算，等待按钮加载",
                    wait_sec=self._config.poll_interval_sec,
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
                return self._finalize(
                    observation,
                    ActionPlan(
                        kind=ActionKind.CLICK,
                        state=ScreenState.BATTLE_VICTORY,
                        reason=f"战斗胜利（累计通关 {self.stats.stages_cleared} 关），点击 '{label}' 推进下一关",
                        target_px=box.bbox.center,
                        target_label=label,
                        wait_sec=self._rules.timings.post_click_delay_sec,
                        matched_box=box,
                    ),
                )

            # Area-end victory screen may show STATS/Redo/EXIT without `下一关`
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

            return self._finalize(
                observation,
                ActionPlan(
                    kind=ActionKind.WAIT,
                    state=ScreenState.BATTLE_VICTORY,
                    reason="战斗胜利结算中，等待「下一关」按钮或自动切换倒计时",
                    wait_sec=self._config.poll_interval_sec,
                ),
            )

        # --- Priority 6: Reward / Level-Up Popup (`Global_CongratulationGet_Frame` / `VipUP`) ---
        reward_hit = self._has_any_phrase(joined, self._rules.reward_popup_phrases)
        if reward_hit is not None and not self._guard.screen_has_any_spend_keyword(observation):
            ack = self._find_button(
                observation,
                self._rules.buttons.confirm_non_spend + self._rules.buttons.continue_or_leave,
                exact=False,
            )
            if ack is not None:
                box, label = ack
                return self._finalize(
                    observation,
                    ActionPlan(
                        kind=ActionKind.CLICK,
                        state=ScreenState.REWARD_OR_CONTINUE,
                        reason=f"检测到奖励/升级弹窗（{reward_hit}），点击 '{box.text}' 继续",
                        target_px=box.bbox.center,
                        target_label=box.text,
                        wait_sec=self._rules.timings.post_click_delay_sec,
                        matched_box=box,
                    ),
                )

        # --- Priority 7: Story Skip (`Story_PerfromUI`, `Global_TeachSkip`, `观看剧情` dialog) ---
        if self._config.auto_skip_story:
            watch_story_hit = self._has_any_phrase(joined, self._rules.buttons.story_watch_marker)
            has_skip_dialog = watch_story_hit is not None or (
                "跳过" in joined and "已开启" not in joined
            )
            if has_skip_dialog and not self._guard.screen_has_any_spend_keyword(observation):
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

        # --- Priority 9: Team Preparation / Start Battle (`Role0_team` + `Fight_team_Anime`) ---
        start_btn = self._find_button(
            observation,
            self._rules.buttons.start_battle,
            exact=True,
            roi_key="bottom_actions",
        )
        if start_btn is not None:
            box, label = start_btn
            if observation.frame_hash and observation.frame_hash == self._stage_prep_same_hash:
                self._stage_prep_clicks_on_hash += 1
            else:
                self._stage_prep_same_hash = observation.frame_hash
                self._stage_prep_clicks_on_hash = 1

            # If clicking `战斗开始` twice didn't start because team slot is empty, click `一键组队` once
            if self._stage_prep_clicks_on_hash == 3 and self._rules.buttons.one_touch_team:
                auto_team = self._find_button(
                    observation,
                    self._rules.buttons.one_touch_team,
                    exact=True,
                    roi_key="bottom_actions",
                )
                if auto_team is not None:
                    t_box, t_label = auto_team
                    return self._finalize(
                        observation,
                        ActionPlan(
                            kind=ActionKind.CLICK,
                            state=ScreenState.STAGE_PREP,
                            reason=f"点击「{label}」未进入战斗（可能队伍为空），尝试点击「{t_label}」自动编队",
                            target_px=t_box.bbox.center,
                            target_label=t_label,
                            wait_sec=self._rules.timings.post_click_delay_sec,
                            matched_box=t_box,
                        ),
                    )

            return self._finalize(
                observation,
                ActionPlan(
                    kind=ActionKind.CLICK,
                    state=ScreenState.STAGE_PREP,
                    reason=f"编队备战页检测到「{label}」，点击开始战斗",
                    target_px=box.bbox.center,
                    target_label=label,
                    wait_sec=self._rules.timings.post_click_delay_sec,
                    matched_box=box,
                ),
            )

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
            self._has_top_left_crusade_header(observation)
            or self._has_any_phrase(joined, self._rules.crusade_map_phrases) is not None
        ):
            return self._finalize(observation, self._decide_crusade_map(observation))

        # --- Priority 12: Adventure Screen -> Enter Crusade (`Level_Top_OB`) ---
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
