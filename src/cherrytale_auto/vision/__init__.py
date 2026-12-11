"""Vision layer: RapidOCR wrapper, viewport detection, frame hashing, and debug overlay."""

from .frame_utils import (
    compute_frame_hash,
    detect_game_viewport,
    extract_claimable_star_chest,
    extract_hero_cards,
    extract_selected_chapter_norm_y,
    extract_star_conditions,
    extract_story_skip_button,
    is_mostly_black,
    render_debug_overlay,
)
from .ocr import OcrEngine

__all__ = [
    "OcrEngine",
    "compute_frame_hash",
    "detect_game_viewport",
    "extract_claimable_star_chest",
    "extract_hero_cards",
    "extract_selected_chapter_norm_y",
    "extract_star_conditions",
    "extract_story_skip_button",
    "is_mostly_black",
    "render_debug_overlay",
]
