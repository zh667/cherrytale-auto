from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, Field


class SafetyRules(BaseModel):
    stamina_stop_phrases: list[str] = Field(min_length=1)
    hard_spend_stop_phrases: list[str] = Field(min_length=1)
    promo_dismiss_phrases: list[str] = Field(default_factory=list)
    lobby_marker_phrases: list[str] = Field(default_factory=list)
    forbidden_click_keywords: list[str] = Field(min_length=1)
    click_proximity_radius_norm: float = Field(default=0.085, gt=0.0, le=0.5)


class ButtonRules(BaseModel):
    next_stage: list[str] = Field(min_length=1)
    ready_battle: list[str] = Field(default_factory=lambda: ["战斗准备"])
    start_battle: list[str] = Field(min_length=1)
    team_filter: list[str] = Field(default_factory=lambda: ["选别", "筛选"])
    one_touch_team: list[str] = Field(default_factory=list)
    latest_progress: list[str] = Field(default_factory=list)
    enter_stage_hint: list[str] = Field(default_factory=list)
    enter_crusade: list[str] = Field(min_length=1)
    enter_adventure: list[str] = Field(min_length=1)
    skip_story: list[str] = Field(min_length=1)
    story_watch_marker: list[str] = Field(default_factory=list)
    skip_battle_anim: list[str] = Field(default_factory=list)
    retry_battle: list[str] = Field(default_factory=list)
    battle_exit: list[str] = Field(default_factory=list)
    continue_or_leave: list[str] = Field(default_factory=list)
    safe_dismiss: list[str] = Field(min_length=1)
    confirm_non_spend: list[str] = Field(min_length=1)


class TimingRules(BaseModel):
    poll_interval_sec: float = Field(default=1.2, ge=0.2, le=10.0)
    post_click_delay_sec: float = Field(default=1.0, ge=0.1, le=10.0)
    battle_wait_sec: float = Field(default=2.0, ge=0.3, le=15.0)
    reconnect_wait_sec: float = Field(default=4.0, ge=0.5, le=30.0)
    click_jitter_px: int = Field(default=4, ge=0, le=20)


class CrusadeRules(BaseModel):
    schema_version: int = 2
    game: str
    mode: str
    safety: SafetyRules
    disconnect_phrases: list[str] = Field(default_factory=list)
    chapter_end_phrases: list[str] = Field(default_factory=list)
    defeat_phrases: list[str] = Field(default_factory=list)
    victory_phrases: list[str] = Field(default_factory=list)
    battle_active_phrases: list[str] = Field(default_factory=list)
    wrong_subpage_headers: list[str] = Field(default_factory=list)
    part_select_titles: list[str] = Field(default_factory=list)
    part_select_close_phrases: list[str] = Field(default_factory=list)
    stage_locked_phrases: list[str] = Field(default_factory=list)
    crusade_map_phrases: list[str] = Field(default_factory=list)
    stage_prep_phrases: list[str] = Field(default_factory=list)
    reward_popup_phrases: list[str] = Field(default_factory=list)
    buttons: ButtonRules
    roi_hints: dict[str, tuple[float, float, float, float]] = Field(default_factory=dict)
    ocr_replace: list[tuple[str, str]] = Field(default_factory=list)
    star_chest_slots: list[tuple[float, float, float, float]] = Field(default_factory=list)
    timings: TimingRules = Field(default_factory=TimingRules)


def default_config_path() -> Path:
    """Resolve configs/crusade_zhcn.json relative to the repository root."""
    # .../src/cherrytale_auto/domain/config_loader.py -> repo root is 4 levels up
    repo_root = Path(__file__).resolve().parents[3]
    candidate = repo_root / "configs" / "crusade_zhcn.json"
    if candidate.exists():
        return candidate
    cwd_candidate = Path.cwd() / "configs" / "crusade_zhcn.json"
    if cwd_candidate.exists():
        return cwd_candidate
    return candidate


def load_crusade_rules(path: Path | None = None) -> CrusadeRules:
    cfg_path = path or default_config_path()
    raw = json.loads(cfg_path.read_text(encoding="utf-8"))
    return CrusadeRules.model_validate(raw)
