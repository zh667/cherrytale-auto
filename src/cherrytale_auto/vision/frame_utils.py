from __future__ import annotations

import hashlib

import cv2
import numpy as np
from PIL import Image, ImageDraw

from cherrytale_auto.domain.models import ActionPlan, FrameObservation, Rect


def is_mostly_black(image: Image.Image, threshold: int = 12) -> tuple[bool, float]:
    """Return (mostly_black, non_black_ratio) to detect failed PrintWindow captures."""
    arr = np.asarray(image.convert("RGB"), dtype=np.uint8)
    if arr.size == 0:
        return True, 0.0
    non_black = float(np.mean(arr.max(axis=2) > threshold))
    return non_black < 0.02, non_black


def detect_game_viewport(image: Image.Image) -> Rect:
    """Estimate active content viewport inside a captured window client image.

    Falls back cleanly to the full client rectangle so OCR buttons near edges are never lost.
    """
    w, h = image.size
    if w < 100 or h < 100:
        return Rect(0, 0, w, h)

    arr = np.asarray(image.convert("RGB"), dtype=np.uint8)
    gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)

    # Trim dark near-uniform letterbox margins only if clearly larger than 4% of dimension.
    row_std = gray.std(axis=1)
    col_std = gray.std(axis=0)
    active_rows = np.where(row_std > 6.0)[0]
    active_cols = np.where(col_std > 6.0)[0]
    if len(active_rows) < h * 0.4 or len(active_cols) < w * 0.4:
        return Rect(0, 0, w, h)

    top = int(active_rows[0])
    bottom = int(active_rows[-1]) + 1
    left = int(active_cols[0])
    right = int(active_cols[-1]) + 1

    # Keep full rect if margins are small to avoid clipping subtle edge UI.
    if left < int(w * 0.04) and (w - right) < int(w * 0.04):
        left, right = 0, w
    if top < int(h * 0.04) and (h - bottom) < int(h * 0.04):
        top, bottom = 0, h

    return Rect(left, top, right, bottom)


def compute_frame_hash(image: Image.Image) -> str:
    """Compute a coarse perceptual hash resilient to tiny animation/compression jitter."""
    small = image.convert("L").resize((24, 14), Image.Resampling.BILINEAR)
    arr = np.asarray(small, dtype=np.uint8)
    # Quantize to 16 luminance levels (4-bit) so minor UI glow/shimmer doesn't flip hash wildly.
    quantized = (arr // 16).tobytes()
    return hashlib.sha1(quantized).hexdigest()[:16]


def render_debug_overlay(
    image: Image.Image,
    observation: FrameObservation,
    plan: ActionPlan | None = None,
    *,
    guard_blocked: bool = False,
) -> Image.Image:
    """Render OCR boxes, viewport outline, and planned click target onto a copy of the frame."""
    canvas = image.convert("RGB").copy()
    draw = ImageDraw.Draw(canvas)

    vp = observation.viewport
    draw.rectangle([vp.left, vp.top, vp.right - 1, vp.bottom - 1], outline=(99, 102, 241), width=2)

    for box in observation.ocr_boxes:
        b = box.bbox
        is_matched = plan is not None and plan.matched_box is box
        color = (239, 68, 68) if (guard_blocked and is_matched) else (
            (34, 197, 94) if is_matched else (56, 189, 248)
        )
        width = 3 if is_matched else 1
        draw.rectangle([b.left, b.top, b.right, b.bottom], outline=color, width=width)

    if plan is not None and plan.target_px is not None:
        tx, ty = plan.target_px
        ring_color = (239, 68, 68) if guard_blocked else (16, 185, 129)
        r = 14
        draw.ellipse([tx - r, ty - r, tx + r, ty + r], outline=ring_color, width=3)
        draw.line([tx - 20, ty, tx + 20, ty], fill=ring_color, width=2)
        draw.line([tx, ty - 20, tx, ty + 20], fill=ring_color, width=2)

    return canvas
