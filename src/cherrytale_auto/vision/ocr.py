from __future__ import annotations

import time
from typing import Any

import numpy as np
from PIL import Image

from cherrytale_auto.domain.models import FrameObservation, OcrBox, Rect
from cherrytale_auto.vision.frame_utils import compute_frame_hash, detect_game_viewport


class OcrEngine:
    """Lazy RapidOCR wrapper returning pure `FrameObservation` instances."""

    def __init__(self, *, min_confidence: float = 0.55) -> None:
        self._min_confidence = min_confidence
        self._engine: Any = None

    def _ensure_engine(self) -> Any:
        if self._engine is None:
            from rapidocr_onnxruntime import RapidOCR

            self._engine = RapidOCR()
        return self._engine

    def observe(
        self,
        image: Image.Image,
        *,
        timestamp: float | None = None,
    ) -> FrameObservation:
        ts = time.time() if timestamp is None else timestamp
        w, h = image.size
        viewport = detect_game_viewport(image)
        frame_hash = compute_frame_hash(image)

        rgb = np.asarray(image.convert("RGB"), dtype=np.uint8)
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
                xs = [int(round(pt[0])) for pt in polygon]
                ys = [int(round(pt[1])) for pt in polygon]
                rect = Rect(
                    left=max(min(xs), 0),
                    top=max(min(ys), 0),
                    right=min(max(xs), w),
                    bottom=min(max(ys), h),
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
                        text=text.strip(),
                        confidence=conf,
                        bbox=rect,
                        norm_x=norm_x,
                        norm_y=norm_y,
                        norm_rect=norm_rect,
                    )
                )

        return FrameObservation(
            timestamp=ts,
            image_width=w,
            image_height=h,
            viewport=viewport,
            frame_hash=frame_hash,
            ocr_boxes=tuple(boxes),
        )
