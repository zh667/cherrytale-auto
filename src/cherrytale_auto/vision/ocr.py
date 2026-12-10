from __future__ import annotations

import re
import time
from typing import Any

import numpy as np
from PIL import Image

from cherrytale_auto.domain.config_loader import load_crusade_rules
from cherrytale_auto.domain.models import FrameObservation, OcrBox, Rect
from cherrytale_auto.vision.frame_utils import (
    compute_frame_hash,
    detect_game_viewport,
    extract_claimable_star_chest,
    extract_hero_cards,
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

            self._engine = RapidOCR()
        return self._engine

    def _resolve_viewport(self, image: Image.Image) -> Rect:
        w, h = image.size
        detected = detect_game_viewport(image)
        if is_embedded_subviewport(detected, w, h):
            self._cached_viewports[(w, h)] = detected
            return detected
        cached = self._cached_viewports.get((w, h))
        if cached is not None:
            return cached
        return detected

    def observe(
        self,
        image: Image.Image,
        *,
        timestamp: float | None = None,
    ) -> FrameObservation:
        ts = time.time() if timestamp is None else timestamp
        w, h = image.size
        viewport = self._resolve_viewport(image)
        cropped = image.crop((viewport.left, viewport.top, viewport.right, viewport.bottom))
        frame_hash = compute_frame_hash(cropped)

        rgb = np.asarray(cropped.convert("RGB"), dtype=np.uint8)
        engine = self._ensure_engine()
        result, _ = engine(rgb)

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

        return FrameObservation(
            timestamp=ts,
            image_width=w,
            image_height=h,
            viewport=viewport,
            frame_hash=frame_hash,
            ocr_boxes=box_tuple,
            star_conditions=star_conditions,
            hero_cards=hero_cards,
            claimable_star_chest_px=claimable_chest,
            story_skip_icon_px=story_skip_px,
        )
