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


def _detect_embedded_webgl_canvas(gray: np.ndarray) -> Rect | None:
    """Detect a horizontally-centered 16:9 (1136x640) Unity WebGL canvas inside a browser frame.

    Distinguishes the true embedded canvas rectangle from full-width Chrome/EROLABS header bars by
    requiring (1) tight horizontal symmetry around window center, and (2) strong horizontal edge
    inside [lx, rx] that does NOT span the full window width outside [lx, rx].
    """
    h, w = gray.shape
    if w < 1200 or h < 700:
        return None

    y_browser_skip = int(h * 0.14)
    gf = gray.astype(np.float32)
    gx = np.abs(np.diff(gf, axis=1))
    gy = np.abs(np.diff(gf, axis=0))

    col_hits = (gx[y_browser_skip:, :] > 15.0).sum(axis=0)
    min_v_hits = int((h - y_browser_skip) * 0.38)
    left_cands = [int(x) for x in np.where(col_hits[: int(w * 0.45)] >= min_v_hits)[0]]
    right_cands = [
        int(x + int(w * 0.55))
        for x in np.where(col_hits[int(w * 0.55) : w - 15] >= min_v_hits)[0]
    ]
    if not left_cands or not right_cands:
        return None

    left_peaks = sorted(left_cands, key=lambda x: int(col_hits[x]), reverse=True)[:10]
    right_peaks = sorted(right_cands, key=lambda x: int(col_hits[x]), reverse=True)[:10]

    best_rect: Rect | None = None
    best_score = 0.0
    mid_x = w / 2.0
    max_center_err = max(20.0, w * 0.02)

    for lx in left_peaks:
        for rx in right_peaks:
            cw = rx - lx
            if cw < 800 or cw > w - 40:
                continue
            if abs((lx + rx) / 2.0 - mid_x) > max_center_err:
                continue

            exp_h = int(round(cw * 640.0 / 1136.0))
            if exp_h < 400 or exp_h > h - y_browser_skip:
                continue

            max_ty = h - exp_h + 16
            if max_ty <= y_browser_skip:
                continue

            # Reject full-width browser/navbar horizontal lines: canvas top edge is strong inside
            # [lx, rx] and weak outside [lx, rx]. Check all qualifying top rows (not just argmax,
            # since inner search-bar borders like y=182 may score high on top alone but lack a
            # matching bottom border at ty + exp_h).
            in_row = (gy[y_browser_skip:max_ty, lx:rx] > 14.0).mean(axis=1)
            out_cols = np.concatenate(
                [
                    gy[y_browser_skip:max_ty, 10 : max(lx - 10, 11)],
                    gy[y_browser_skip:max_ty, min(rx + 10, w - 12) : w - 10],
                ],
                axis=1,
            )
            out_row = (out_cols > 14.0).mean(axis=1) if out_cols.size else np.zeros_like(in_row)
            valid_top_rels = np.where((in_row >= 0.45) & (out_row <= 0.35))[0]
            if valid_top_rels.size == 0:
                continue

            # Rank candidate top rows by contrast and test top 12 for a matching 4-sided rectangle
            ranked_rels = sorted(
                (int(r) for r in valid_top_rels),
                key=lambda r: float(in_row[r] - 1.2 * out_row[r]),
                reverse=True,
            )[:12]

            for top_rel in ranked_rels:
                ty = y_browser_skip + top_rel
                by = min(ty + exp_h, h)

                v_left = float((gx[ty:by, lx] > 14.0).mean())
                v_right = float((gx[ty:by, rx] > 14.0).mean())
                if v_left < 0.45 or v_right < 0.45:
                    continue

                b_lo = max(by - 12, ty + 100)
                b_hi = min(by + 12, h - 2)
                bot_edge_ratio = (
                    float((gy[b_lo:b_hi, lx:rx] > 14.0).mean(axis=1).max())
                    if b_hi > b_lo
                    else 0.0
                )
                if bot_edge_ratio < 0.30:
                    continue

                score = float(in_row[top_rel]) + bot_edge_ratio + v_left + v_right
                if score > best_score:
                    best_score = score
                    best_rect = Rect(lx, ty, rx, by)

    return best_rect


def detect_game_viewport(image: Image.Image) -> Rect:
    """Estimate active game canvas viewport inside a captured window client image.

    Supports both embedded Chrome Unity WebGL (1136x640 centered inside page background)
    and full-window PC clients, falling back cleanly to the full client rectangle.
    """
    w, h = image.size
    if w < 100 or h < 100:
        return Rect(0, 0, w, h)

    arr = np.asarray(image.convert("RGB"), dtype=np.uint8)
    gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)

    embedded = _detect_embedded_webgl_canvas(gray)
    if embedded is not None:
        return embedded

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
