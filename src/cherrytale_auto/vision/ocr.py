from __future__ import annotations

import os
import re
import time
from typing import Any

import numpy as np
from PIL import Image

from cherrytale_auto.domain.config_loader import load_crusade_rules
from cherrytale_auto.domain.models import FrameObservation, OcrBox, Rect
from cherrytale_auto.vision.frame_utils import (
    extract_activity_stage_rows,
    extract_welfare_tab_badges,
    extract_claim_buttons,
    extract_reward_badges,
    extract_battle_auto_toggle,
    compute_frame_hash,
    locate_game_viewport,
    embedded_canvas_still_at,
    extract_claimable_star_chest,
    extract_hero_cards,
    extract_selected_chapter_norm_y,
    extract_area_star_fill,
    extract_book_stage_stars,
    extract_skip_anim_switch,
    extract_star_conditions,
    extract_story_skip_button,
    is_embedded_subviewport,
)


class OcrEngine:
    """Lazy RapidOCR wrapper returning pure `FrameObservation` instances.

    Caches confirmed embedded WebGL canvas bounds per `(window_width, window_height)` so fade-to-black
    or low-contrast transition frames never drop back to OCRing outer browser chrome, and applies
    MAA-style declarative `ocr_replace` regex rules from `crusade_zhcn.json`.
    """

    def __init__(
        self,
        *,
        min_confidence: float = 0.55,
        ocr_replace: list[tuple[str, str]] | None = None,
    ) -> None:
        self._min_confidence = min_confidence
        self._engine: Any = None
        self._cached_viewports: dict[tuple[int, int], Rect] = {}
        raw_rules = ocr_replace if ocr_replace is not None else load_crusade_rules().ocr_replace
        self._ocr_replace: tuple[tuple[re.Pattern[str], str], ...] = tuple(
            (re.compile(pat), rep) for pat, rep in raw_rules
        )

    def _apply_ocr_replace(self, text: str) -> str:
        cleaned = text.strip()
        for pat, rep in self._ocr_replace:
            cleaned = pat.sub(rep, cleaned)
        return cleaned

    def _ensure_engine(self) -> Any:
        if self._engine is None:
            from rapidocr_onnxruntime import RapidOCR

            # Cap ONNX Runtime threads: with all cores it fights any other busy process (a background
            # Blender bake made recognition 8-15 s/frame on 2026-12-11; 4 threads: ~4 s, idle ~1 s).
            self._engine = RapidOCR(intra_op_num_threads=min(4, os.cpu_count() or 4))
        return self._engine

    def _resolve_viewport(self, image: Image.Image) -> tuple[Rect, str]:
        w, h = image.size
        cached = self._cached_viewports.get((w, h))
        if cached is not None and embedded_canvas_still_at(image, cached):
            return cached, "embedded"
        detected, source = locate_game_viewport(image)
        if source == "embedded" and is_embedded_subviewport(detected, w, h):
            self._cached_viewports[(w, h)] = detected
            return detected, "embedded"
        cached = self._cached_viewports.get((w, h))
        if cached is not None:
            return cached, "embedded"  # fade to black etc.: the canvas found earlier is still there
        return detected, ("fallback" if source == "embedded" else source)

    def observe(
        self,
        image: Image.Image,
        *,
        timestamp: float | None = None,
    ) -> FrameObservation:
        ts = time.time() if timestamp is None else timestamp
        w, h = image.size
        viewport, viewport_source = self._resolve_viewport(image)
        cropped = image.crop((viewport.left, viewport.top, viewport.right, viewport.bottom))
        frame_hash = compute_frame_hash(cropped)

        rgb = np.asarray(cropped.convert("RGB"), dtype=np.uint8)
        engine = self._ensure_engine()
        # No text-angle classifier: game UI text is never upside down, and on 150 saved frames the
        # classifier only flipped readable text into garbage ("0/9" -> "6/0", "X1" -> "TEX.");
        # skipping it is ~10% faster (2026-12-12).
        result, _ = engine(rgb, use_cls=False)

        boxes: list[OcrBox] = []
        vp_w = max(viewport.width, 1)
        vp_h = max(viewport.height, 1)

        if result:
            for item in result:
                if len(item) < 3:
                    continue
                polygon, text, conf_raw = item[0], str(item[1]), item[2]
                conf = float(conf_raw)
                if conf < self._min_confidence or not text.strip():
                    continue
                xs = [int(round(pt[0])) + viewport.left for pt in polygon]
                ys = [int(round(pt[1])) + viewport.top for pt in polygon]
                rect = Rect(
                    left=max(min(xs), viewport.left),
                    top=max(min(ys), viewport.top),
                    right=min(max(xs), viewport.right),
                    bottom=min(max(ys), viewport.bottom),
                )
                cx, cy = rect.center
                norm_x = (cx - viewport.left) / vp_w
                norm_y = (cy - viewport.top) / vp_h
                norm_rect = (
                    (rect.left - viewport.left) / vp_w,
                    (rect.top - viewport.top) / vp_h,
                    (rect.right - viewport.left) / vp_w,
                    (rect.bottom - viewport.top) / vp_h,
                )
                boxes.append(
                    OcrBox(
                        text=self._apply_ocr_replace(text),
                        confidence=conf,
                        bbox=rect,
                        norm_x=norm_x,
                        norm_y=norm_y,
                        norm_rect=norm_rect,
                    )
                )

        box_tuple = tuple(boxes)
        star_conditions = extract_star_conditions(rgb, viewport, box_tuple)
        hero_cards = extract_hero_cards(rgb, viewport, box_tuple)
        claimable_chest = extract_claimable_star_chest(rgb, viewport, box_tuple)
        story_skip_px = extract_story_skip_button(rgb, viewport, box_tuple)
        selected_ch_ny = extract_selected_chapter_norm_y(rgb, box_tuple)
        browser_alert = self._detect_browser_webgl_alert(image, viewport, engine)
        auto_toggle = extract_battle_auto_toggle(rgb, viewport, box_tuple)
        stage_rows = extract_activity_stage_rows(rgb, viewport, box_tuple)
        welfare_badges = extract_welfare_tab_badges(rgb, viewport, box_tuple)
        claim_buttons = extract_claim_buttons(rgb, viewport, box_tuple)
        reward_badges = extract_reward_badges(rgb)
        large_reward_badges = extract_reward_badges(rgb, large=True)
        area_star_fill = extract_area_star_fill(rgb, box_tuple)
        book_stage_stars = extract_book_stage_stars(rgb, box_tuple)
        skip_anim_on = extract_skip_anim_switch(rgb, box_tuple)

        return FrameObservation(
            timestamp=ts,
            image_width=w,
            image_height=h,
            viewport=viewport,
            viewport_source=viewport_source,
            frame_hash=frame_hash,
            ocr_boxes=box_tuple,
            star_conditions=star_conditions,
            hero_cards=hero_cards,
            claimable_star_chest_px=claimable_chest,
            story_skip_icon_px=story_skip_px,
            selected_chapter_norm_y=selected_ch_ny,
            browser_alert_text=browser_alert,
            battle_auto_px=auto_toggle[0] if auto_toggle else None,
            battle_auto_brightness=auto_toggle[1] if auto_toggle else -1.0,
            activity_stage_rows=stage_rows,
            welfare_badges=welfare_badges,
            claim_buttons=claim_buttons,
            reward_badges=reward_badges,
            large_reward_badges=large_reward_badges,
            area_star_fill=area_star_fill,
            book_stage_stars=book_stage_stars,
            skip_anim_on=skip_anim_on,
        )

    @staticmethod
    def _detect_browser_webgl_alert(image: Image.Image, viewport: Rect, engine: Any) -> str:
        """Fast (<0.1ms) check for Chrome native JS `alert()` (`Out of memory`) above embedded WebGL canvas."""
        w, h = image.size
        if viewport.top < 140 or w < 900 or h < 600:
            return ""
        px0, px1 = int(0.42 * w), int(0.58 * w)
        py0, py1 = max(0, viewport.top - 140), max(0, viewport.top - 80)
        if px1 <= px0 or py1 <= py0:
            return ""
        probe = np.asarray(image.crop((px0, py0, px1, py1)).convert("RGB"), dtype=np.uint8)
        white_ratio = float(
            np.mean((probe[:, :, 0] > 235) & (probe[:, :, 1] > 235) & (probe[:, :, 2] > 235))
        )
        if white_ratio < 0.45:
            return ""
        ay0, ay1 = max(0, viewport.top - 220), min(h, viewport.top + 10)
        alert_crop = np.asarray(
            image.crop((int(0.35 * w), ay0, int(0.65 * w), ay1)).convert("RGB"),
            dtype=np.uint8,
        )
        res, _ = engine(alert_crop)
        if not res:
            return ""
        alert_str = " ".join(str(item[1]) for item in res if len(item) >= 2)
        low = alert_str.lower()
        if "out of memory" in low or "webgl" in low or "内存" in low:
            return alert_str.strip()
        return ""
