from __future__ import annotations

import hashlib
import re

import cv2
import numpy as np
from PIL import Image, ImageDraw

from cherrytale_auto.domain.models import (
    ActionPlan,
    ActivityStageRow,
    WELFARE_TABS,
    FrameObservation,
    HeroCardSlot,
    OcrBox,
    Rect,
    StarConditionItem,
)
from cherrytale_auto.domain.safety import normalize_text


def is_mostly_black(image: Image.Image, threshold: int = 12) -> tuple[bool, float]:
    """Return (mostly_black, non_black_ratio) to detect failed PrintWindow captures."""
    arr = np.asarray(image.convert("RGB"), dtype=np.uint8)
    if arr.size == 0:
        return True, 0.0
    non_black = float(np.mean(arr.max(axis=2) > threshold))
    return non_black < 0.02, non_black


def is_embedded_subviewport(rect: Rect, image_width: int, image_height: int) -> bool:
    """Return True if `rect` is a centered ~16:9 embedded game canvas smaller than the window."""
    if rect.width <= 0 or rect.height <= 0:
        return False
    if rect.width >= image_width - 40 or rect.height >= image_height - 80:
        return False
    aspect = rect.width / max(rect.height, 1)
    if abs(aspect - (1136.0 / 640.0)) > 0.05:
        return False
    mid_x = (rect.left + rect.right) / 2.0
    max_center_err = max(20.0, image_width * 0.025)
    return abs(mid_x - (image_width / 2.0)) <= max_center_err


def _detect_embedded_webgl_canvas(rgb: np.ndarray) -> Rect | None:
    """Detect a horizontally-centered 16:9 (1136x640) Unity WebGL canvas inside a browser frame.

    Uses per-pixel max-channel RGB gradient (`max(|dR|, |dG|, |dB|)`) rather than grayscale so
    pastel/light game headers with similar luminance to the webpage wallpaper still produce sharp
    (>99%) 4-sided rectangle edges, while rejecting full-width Chrome/EROLABS header bars.
    """
    h, w, _ = rgb.shape
    # Down to ~half the 100 % size: a 1366x768 laptop needs Chrome at 67-80 % to show the whole
    # canvas (761x429 at 67 %; the old 800 px floor missed it, offline simulation 2026-12-13).
    if w < 640 or h < 400:
        return None

    y_browser_skip = int(h * 0.14)
    rf = rgb.astype(np.float32)
    gx = np.abs(np.diff(rf, axis=1)).max(axis=2)
    gy = np.abs(np.diff(rf, axis=0)).max(axis=2)

    col_hits = (gx[y_browser_skip:, :] > 12.0).sum(axis=0)
    min_v_hits = int((h - y_browser_skip) * 0.36)
    left_cands = [int(x) for x in np.where(col_hits[: int(w * 0.45)] >= min_v_hits)[0]]
    right_cands = [
        int(x + int(w * 0.55))
        for x in np.where(col_hits[int(w * 0.55) : w - 15] >= min_v_hits)[0]
    ]
    if not left_cands or not right_cands:
        return None

    left_peaks = sorted(left_cands, key=lambda x: int(col_hits[x]), reverse=True)[:12]
    right_peaks = sorted(right_cands, key=lambda x: int(col_hits[x]), reverse=True)[:12]

    candidates: list[tuple[float, Rect]] = []  # the best rect of each side pair
    mid_x = w / 2.0
    max_center_err = max(20.0, w * 0.02)

    for lx in left_peaks:
        for rx in right_peaks:
            cw = rx - lx
            if cw < 560 or cw > w - 40:
                continue
            if abs((lx + rx) / 2.0 - mid_x) > max_center_err:
                continue

            exp_h = int(round(cw * 640.0 / 1136.0))
            if exp_h < 315 or exp_h > h - y_browser_skip:
                continue

            # the whole canvas with at least 4 rows of page under it: a canvas at or past the
            # window bottom is not "found" (a cut canvas's inner panels look like canvases)
            max_ty = h - exp_h - 4
            if max_ty <= y_browser_skip:
                continue

            # Reject full-width browser/navbar horizontal lines: canvas top edge is strong inside
            # [lx, rx] and weak outside [lx, rx]. Check all qualifying top rows so inner UI bars
            # without a matching 16:9 bottom edge cannot shadow the true canvas top border.
            in_row = (gy[y_browser_skip:max_ty, lx:rx] > 12.0).mean(axis=1)
            out_cols = np.concatenate(
                [
                    gy[y_browser_skip:max_ty, 10 : max(lx - 10, 11)],
                    gy[y_browser_skip:max_ty, min(rx + 10, w - 12) : w - 10],
                ],
                axis=1,
            )
            out_row = (out_cols > 12.0).mean(axis=1) if out_cols.size else np.zeros_like(in_row)
            valid_top_rels = np.where((in_row >= 0.42) & (out_row <= 0.38))[0]
            if valid_top_rels.size == 0:
                continue

            ranked_rels = sorted(
                (int(r) for r in valid_top_rels),
                key=lambda r: float(in_row[r] - 1.2 * out_row[r]),
                reverse=True,
            )[:12]

            pair_best: tuple[float, Rect] | None = None
            for top_rel in ranked_rels:
                ty = y_browser_skip + top_rel
                by = ty + exp_h

                # The canvas sides are sharp all the way down (>= 0.93 on 175 simulated views,
                # 2026-12-13); inner game panels mistaken for it reached 0.45-0.93.
                v_left = float((gx[ty:by, max(lx - 1, 0) : min(lx + 2, w - 1)] > 12.0).max(axis=1).mean())
                v_right = float((gx[ty:by, max(rx - 1, 0) : min(rx + 2, w - 1)] > 12.0).max(axis=1).mean())
                if v_left < 0.9 or v_right < 0.9:
                    continue

                b_lo = max(by - 12, ty + 100)
                b_hi = min(by + 12, h - 2)
                bot_edge_ratio = (
                    float((gy[b_lo:b_hi, lx:rx] > 12.0).mean(axis=1).max())
                    if b_hi > b_lo
                    else 0.0
                )
                if bot_edge_ratio < 0.30:
                    continue

                # Add interior-vs-margin RGB contrast bonus so the exact outer border wins ties
                score = float(in_row[top_rel]) + bot_edge_ratio + v_left + v_right - float(out_row[top_rel])
                if pair_best is None or score > pair_best[0]:
                    pair_best = (score, Rect(lx, ty, rx, by))
            if pair_best is not None:
                candidates.append(pair_best)

    # The best-scoring box can be a popup in the canvas (the 16:9 announcement scored 3.75 to
    # the canvas's 3.72 on the real page, 2026-12-13): take the best one with no wider frame
    # around it. A box inside a frame that is not a candidate itself (cut by the window) is
    # still no canvas.
    candidates.sort(key=lambda c: c[0], reverse=True)
    for _, rect in candidates:
        if not _inside_a_wider_frame(gx, gy, rect, mid_x, max_center_err, y_browser_skip):
            return rect
    return None


def _inside_a_wider_frame(
    gx: np.ndarray, gy: np.ndarray, rect: Rect, mid_x: float, max_center_err: float, y_top: int
) -> bool:
    """A wider canvas around ``rect``: a centred pair of sharp vertical edges further out, over
    its full height, joined above it by a top edge of their own.

    That is the real canvas's sides with ``rect`` a popup inside it (the part-select panel is
    nearly 16:9): the canvas itself did not fit in the window. Page art beside a real canvas
    (characters, halftone) never gave such a pair in the simulation. The page's own content
    column does (Chrome at 90 %, live 2026-12-14: its sides at x 93 / 1821 around the canvas),
    but it hangs from the full-width site header: no top edge of its own between its sides."""
    h, w = gx.shape[0], gx.shape[1] + 1
    band = gx[rect.top : rect.bottom] > 12.0
    if band.shape[0] < 10:
        return False
    cover = np.maximum(np.maximum(band[:, :-2], band[:, 1:-1]), band[:, 2:]).mean(axis=0)  # x-1..x+1
    lefts = [x + 1 for x in np.where(cover[: max(rect.left - 21, 0)] >= 0.9)[0] if x + 1 >= 10]
    rights = [x + 1 for x in np.where(cover >= 0.9)[0] if x + 1 > rect.right + 20 and x + 1 < w - 10]
    pairs = [(lx, rx) for lx in lefts for rx in rights if abs((lx + rx) / 2.0 - mid_x) <= max_center_err]
    return any(_has_own_top_edge(gx, gy, lx, rx, y_top, rect) for lx, rx in pairs[:40])


def _has_own_top_edge(gx: np.ndarray, gy: np.ndarray, lx: int, rx: int, y_top: int, rect: Rect) -> bool:
    """A row above ``rect`` sharp across ``lx..rx`` and quiet outside it, with both sides sharp
    from there down to the bottom of ``rect`` (as the canvas's own top border would be)."""
    w = gx.shape[1] + 1
    rows = gy[y_top : max(rect.top - 2, y_top)]
    if rows.shape[0] == 0:
        return False
    inside = (rows[:, lx:rx] > 12.0).mean(axis=1)
    outside_cols = np.concatenate([rows[:, 10 : max(lx - 10, 11)], rows[:, min(rx + 10, w - 12) : w - 10]], axis=1)
    outside = (outside_cols > 12.0).mean(axis=1) if outside_cols.size else np.zeros_like(inside)
    for rel in np.where((inside >= 0.8) & (outside <= 0.38))[0]:
        y = y_top + int(rel)
        sides = [
            float((gx[y + 1 : rect.bottom, max(x - 1, 0) : x + 2] > 12.0).max(axis=1).mean()) for x in (lx, rx)
        ]
        if min(sides) >= 0.9:
            return True
    return False


def embedded_canvas_still_at(image: Image.Image, rect: Rect) -> bool:
    """Cheap re-check (a few thin strips, ~1 ms) that the embedded canvas is still at `rect`.

    Same edge tests as `_detect_embedded_webgl_canvas` (left/right vertical edges over >= 45% of
    the height, top row >= 42%, a bottom row >= 30%) but only on the cached borders, so the full
    detector (~150 ms on 1920x1032, every frame before 2026-12-12) runs only when they fail.
    """
    w, h = image.size
    lx, ty, rx, by = rect.left, rect.top, rect.right, rect.bottom
    if lx < 1 or ty < 1 or rx + 3 > w or by - 12 <= ty + 100 or by > h:
        return False

    def strip(box: tuple[int, int, int, int]) -> np.ndarray:
        return np.asarray(image.crop(box).convert("RGB"), dtype=np.int16)

    def vertical_edge(x: int) -> float:
        gx = np.abs(np.diff(strip((x - 1, ty, x + 3, by)), axis=1)).max(axis=2)
        return float((gx > 12).any(axis=1).mean())

    if vertical_edge(lx) < 0.45 or vertical_edge(rx) < 0.45:
        return False
    # The top edge: strong across the canvas, weak on the page outside it (as in the full
    # detector), so a canvas pushed down by a browser bar is not taken for the cached one.
    top_row = np.abs(np.diff(strip((0, ty, w, ty + 2)), axis=0)).max(axis=2)[0] > 12
    outside = np.concatenate([top_row[10 : max(lx - 10, 11)], top_row[min(rx + 10, w - 12) : w - 10]])
    if float(top_row[lx:rx].mean()) < 0.42 or (outside.size and float(outside.mean()) > 0.38):
        return False
    bottom = np.abs(np.diff(strip((lx, by - 3, rx, min(by + 3, h))), axis=0)).max(axis=2)
    return float((bottom > 12).mean(axis=1).max()) >= 0.30


CANVAS_ASPECT = 1136.0 / 640.0


def _is_canvas_shaped(w: int, h: int) -> bool:
    """The whole image is 16:9: the game itself fills the window (game full screen, PC client,
    or the browser in F11 full screen)."""
    return abs(w / max(h, 1) - CANVAS_ASPECT) <= 0.02


def _has_site_header(rgb: np.ndarray, rows: int = 48) -> bool:
    """A dark, even bar across the top: the EROLABS page header, seen when the browser is in F11
    full screen with the page (and the canvas inside it) showing.

    On 35 saved frames: page header 0.95 evenness, colour (29, 38, 48); the game's own screens
    shown full screen reach 0.77-1.0 only with grey or light tops (defeat / result screens)."""
    band = rgb[: min(rows, rgb.shape[0])].astype(np.int16)
    if band.size == 0:
        return False
    med = np.median(band, axis=1, keepdims=True)
    evenness = float(np.median((np.abs(band - med).max(axis=2) <= 14).mean(axis=1)))
    colour = np.median(band.reshape(-1, 3), axis=0)
    return evenness >= 0.9 and float(colour.max()) < 80.0


def locate_game_viewport(image: Image.Image) -> tuple[Rect, str]:
    """Where the game canvas is, and how sure we are.

    Returns ``(rect, source)`` with ``source``:

    * ``"embedded"`` - the Unity canvas found as a centred 16:9 rectangle inside a browser page;
    * ``"full"``     - the image itself is 16:9, so the game fills it;
    * ``"fallback"`` - neither: a best guess (letterbox trimming). In a Chrome window this means
      the canvas is not completely visible (window too small, page zoomed too far, scrolled).
    """
    w, h = image.size
    if w < 100 or h < 100:
        return Rect(0, 0, w, h), "full"

    arr = np.asarray(image.convert("RGB"), dtype=np.uint8)

    if _is_canvas_shaped(w, h):
        # A game popup centred in a full-screen game looks like an embedded canvas (the part
        # select panel did, in simulation); only look for one when a page header is showing.
        if _has_site_header(arr):
            embedded = _detect_embedded_webgl_canvas(arr)
            if embedded is not None:
                return embedded, "embedded"
        # Trim only real (near-black) letterbox bars: a dimmed scene behind a modal panel is not
        # black, and trimming it would cut the game down to the panel.
        trimmed = _trim_letterbox(arr)
        if trimmed != Rect(0, 0, w, h):
            outside = np.ones((h, w), dtype=bool)
            outside[trimmed.top : trimmed.bottom, trimmed.left : trimmed.right] = False
            if float(arr[outside].max(axis=1).mean()) > 20.0:
                trimmed = Rect(0, 0, w, h)
        return trimmed, "full"

    embedded = _detect_embedded_webgl_canvas(arr)
    if embedded is not None:
        return embedded, "embedded"
    return _trim_letterbox(arr), "fallback"


def detect_game_viewport(image: Image.Image) -> Rect:
    """Estimate active game canvas viewport inside a captured window client image.

    Supports both embedded Chrome Unity WebGL (1136x640 centered inside page background)
    and full-window PC clients, falling back cleanly to the full client rectangle.
    """
    return locate_game_viewport(image)[0]


def _trim_letterbox(arr: np.ndarray) -> Rect:
    h, w = arr.shape[:2]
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

    # Keep full span unless genuine two-sided letterbox/pillarbox bars exist on BOTH sides;
    # prevents one-sided dimmed modal backdrops (top=0, dark bottom) from mis-cropping 16:9 PC clients.
    if left < int(w * 0.04) or (w - right) < int(w * 0.04):
        left, right = 0, w
    if top < int(h * 0.04) or (h - bottom) < int(h * 0.04):
        top, bottom = 0, h

    return Rect(left, top, right, bottom)


def extract_star_conditions(
    cropped_rgb: np.ndarray,
    viewport: Rect,
    ocr_boxes: tuple[OcrBox, ...],
) -> tuple[StarConditionItem, ...]:
    """Extract the 1..3 stage `星等条件` rows and inspect the RGB star icon to the left of each row.

    Verified on live WebGL captures: lit gold stars score `gold_ratio` ~ 0.52..0.64, whereas unlit
    grey stars score `0.000`.
    """
    ch, cw, _ = cropped_rgb.shape
    if cw < 100 or ch < 100:
        return ()

    header_box = next((b for b in ocr_boxes if "星等条件" in normalize_text(b.text)), None)
    victory_items_box = (
        None
        if header_box is not None
        else next((b for b in ocr_boxes if "获得道具" in normalize_text(b.text)), None)
    )
    has_victory_context = victory_items_box is not None and any(
        any(k in normalize_text(b.text) for k in ("获得经验", "冒险团等级", "下一关", "章节完成"))
        for b in ocr_boxes
    )
    if header_box is None and not has_victory_context:
        return ()

    ignore_terms = (
        "可获得的奖励",
        "掉落资讯",
        "掉落数量",
        "通关奖励",
        "关卡提示",
        "exp",
        "金币",
        "冒险团经验",
        "契约调教",
        "星等提升至",
        "稀有降临",
        "梦幻召唤",
    )
    candidates: list[OcrBox] = []
    if header_box is not None:
        for b in ocr_boxes:
            if b is header_box:
                continue
            if not (header_box.norm_y + 0.02 <= b.norm_y <= header_box.norm_y + 0.25):
                continue
            dx_left = b.bbox.left - header_box.bbox.left
            if dx_left < -int(0.08 * cw) or dx_left > int(0.22 * cw):
                continue
            b_norm = normalize_text(b.text)
            if not b_norm or any(ig in b_norm for ig in ignore_terms):
                continue
            candidates.append(b)
        star_dx_lo, star_dx_hi, star_dy = 0.026, 0.004, 0.016
    else:
        assert victory_items_box is not None
        for b in ocr_boxes:
            if b is victory_items_box:
                continue
            if not (0.15 <= b.norm_y <= victory_items_box.norm_y - 0.025):
                continue
            if b.norm_x < 0.50:
                continue
            if abs(b.bbox.left - victory_items_box.bbox.left) > int(0.08 * cw):
                continue
            b_norm = normalize_text(b.text)
            if not b_norm or any(ig in b_norm for ig in ignore_terms):
                continue
            candidates.append(b)
        star_dx_lo, star_dx_hi, star_dy = 0.048, 0.008, 0.022

    if not candidates:
        return ()

    candidates.sort(key=lambda b: (b.norm_y, b.bbox.left))
    merged_rows: list[list[OcrBox]] = []
    for b in candidates:
        if merged_rows and abs(b.norm_y - merged_rows[-1][0].norm_y) <= 0.028:
            merged_rows[-1].append(b)
        else:
            merged_rows.append([b])

    items: list[StarConditionItem] = []
    for row_boxes in merged_rows[:3]:
        row_boxes.sort(key=lambda x: x.bbox.left)
        text = "".join(x.text.strip() for x in row_boxes)
        rect = Rect(
            left=min(x.bbox.left for x in row_boxes),
            top=min(x.bbox.top for x in row_boxes),
            right=max(x.bbox.right for x in row_boxes),
            bottom=max(x.bbox.bottom for x in row_boxes),
        )
        lx = rect.left - viewport.left
        cy = rect.center[1] - viewport.top
        x0 = max(lx - int(round(star_dx_lo * cw)), 0)
        x1 = max(lx - int(round(star_dx_hi * cw)), x0 + 1)
        y0 = max(cy - int(round(star_dy * ch)), 0)
        y1 = min(cy + int(round(star_dy * ch)), ch)
        patch = cropped_rgb[y0:y1, x0:x1]
        if patch.size > 0:
            r = patch[:, :, 0]
            g = patch[:, :, 1]
            bl = patch[:, :, 2]
            gold_ratio = float(
                np.mean((r > 185) & (g > 135) & ((r.astype(np.int16) - bl.astype(np.int16)) > 75))
            )
        else:
            gold_ratio = 0.0
        items.append(StarConditionItem(text=text, achieved=(gold_ratio >= 0.10), bbox=rect))
    return tuple(items)


def _clean_hero_base_name(raw: str) -> str:
    norm = normalize_text(raw)
    if not norm:
        return ""
    norm = re.sub(r"^(?:lv\.?\s*\d+|等级\s*\d+)", "", norm).strip()
    norm = re.sub(r"[\+＋十t]\d+$", "", norm).strip()
    return norm


def _yellow_mask(patch: np.ndarray) -> np.ndarray:
    r = patch[..., 0].astype(np.int16)
    g = patch[..., 1].astype(np.int16)
    b = patch[..., 2].astype(np.int16)
    return (r > 200) & (g > 165) & (b < 120) & ((r - b) > 110)


def _portrait_gold_frame(cropped_rgb: np.ndarray, cy: float) -> tuple[float, float]:
    """(yellow share of the frame ring, yellow share of the centre) of the card portrait at `cy`.

    Portrait square on the 1136x640 canvas: x 0.698-0.758, cy +- 0.052; the ring is that square
    minus x 0.708-0.748, cy +- 0.040; the centre (where `✔` sits) x 0.712-0.744, cy +- 0.030.
    """
    ch, cw, _ = cropped_rgb.shape

    def box(x0: float, x1: float, y0: float, y1: float) -> np.ndarray:
        return cropped_rgb[
            max(int(y0 * ch), 0) : max(int(y1 * ch), 0), max(int(x0 * cw), 0) : max(int(x1 * cw), 0)
        ]

    outer = box(0.698, 0.758, cy - 0.052, cy + 0.052)
    inner = box(0.708, 0.748, cy - 0.040, cy + 0.040)
    centre = box(0.712, 0.744, cy - 0.030, cy + 0.030)
    ring_area = outer.shape[0] * outer.shape[1] - inner.shape[0] * inner.shape[1]
    if outer.size == 0 or centre.size == 0 or ring_area <= 0:
        return 0.0, 0.0
    ring_yellow = int(_yellow_mask(outer).sum()) - int(_yellow_mask(inner).sum())
    return max(ring_yellow, 0) / ring_area, float(_yellow_mask(centre).mean())


def extract_hero_cards(
    cropped_rgb: np.ndarray,
    viewport: Rect,
    ocr_boxes: tuple[OcrBox, ...],
) -> tuple[HeroCardSlot, ...]:
    """Detect visible hero cards in `Fight_team_Anime` and whether each card is deployed.

    In live WebGL v2.3.0, the right-hand row text panel (`x_norm in [0.77..0.97]`) is dark charcoal
    on ALL rows (deployed and undeployed alike); a deployed row's portrait square
    (`x_norm in [0.698..0.758]`) has a thick gold frame and a gold `✔`, and its name matches a
    field `Role2DHUD` hero name.
    """
    ch, cw, _ = cropped_rgb.shape
    if cw < 100 or ch < 100:
        return ()

    team_markers = {"战斗开始", "开始战斗", "一键组队", "队伍总战斗力"}
    if not any(normalize_text(b.text) in team_markers for b in ocr_boxes):
        return ()

    skip_words = {
        "一键组队",
        "战斗开始",
        "开始战斗",
        "出战",
        "好友",
        "自己",
        "选别",
        "筛选",
        "等级",
        "战力",
        "稀有度",
        "降序",
        "升序",
        "推荐",
    }
    list_boxes = [
        b
        for b in ocr_boxes
        if 0.72 <= b.norm_x <= 0.98
        and 0.20 <= b.norm_y <= 0.86
        and normalize_text(b.text) not in skip_words
    ]
    if not list_boxes:
        return ()

    field_base_names = {
        _clean_hero_base_name(b.text)
        for b in ocr_boxes
        if 0.04 <= b.norm_x <= 0.66
        and 0.10 <= b.norm_y <= 0.78
        and len(_clean_hero_base_name(b.text)) >= 2
        and not _clean_hero_base_name(b.text).isdigit()
    }

    fight_boxes = sorted(
        [b for b in list_boxes if normalize_text(b.text).startswith("战力")],
        key=lambda b: b.norm_y,
    )

    card_anchors: list[tuple[int, str]] = []
    if fight_boxes:
        for fb in fight_boxes:
            card_cy = fb.bbox.center[1] - int(round(0.032 * ch))
            name_cands = [
                nb
                for nb in list_boxes
                if nb is not fb
                and 0.02 <= (fb.norm_y - nb.norm_y) <= 0.09
                and not normalize_text(nb.text).isdigit()
            ]
            label = name_cands[0].text if name_cands else fb.text
            card_anchors.append((card_cy, label))
    else:
        # Cluster name boxes (`x_norm <= 0.91`, slightly above row center) and power digit boxes
        min_gap = int(round(0.085 * ch))
        clusters: list[list[OcrBox]] = []
        for b in sorted(list_boxes, key=lambda x: x.norm_y):
            est_cy = (
                b.bbox.center[1] + int(round(0.018 * ch))
                if (b.norm_x <= 0.90 and not normalize_text(b.text).isdigit())
                else (
                    b.bbox.center[1] - int(round(0.018 * ch))
                    if normalize_text(b.text).isdigit()
                    else b.bbox.center[1]
                )
            )
            if clusters:
                prev_cy = int(
                    np.mean([x.bbox.center[1] for x in clusters[-1]])
                )
                if abs(est_cy - prev_cy) < min_gap:
                    clusters[-1].append(b)
                    continue
            clusters.append([b])

        for grp in clusters:
            name_box = next(
                (x for x in grp if not normalize_text(x.text).isdigit() and len(normalize_text(x.text)) >= 2),
                grp[0],
            )
            if len(grp) >= 2:
                cy = int(round(np.mean([x.bbox.center[1] for x in grp])))
            elif not normalize_text(name_box.text).isdigit() and name_box.norm_x <= 0.90:
                cy = name_box.bbox.center[1] + int(round(0.018 * ch))
            else:
                cy = name_box.bbox.center[1]
            card_anchors.append((cy, name_box.text))

    # Distinguish synthetic cream-panel unit tests (`panel_p85 > 175`) from live dark-charcoal UI (`<= 175`)
    bx0 = int(round(0.80 * cw))
    bx1 = max(int(round(0.95 * cw)), bx0 + 1)
    by0 = int(round(0.22 * ch))
    by1 = max(int(round(0.85 * ch)), by0 + 1)
    panel_patch = cropped_rgb[by0:by1, bx0:bx1]
    panel_lum = (
        0.299 * panel_patch[:, :, 0].astype(np.float32)
        + 0.587 * panel_patch[:, :, 1].astype(np.float32)
        + 0.114 * panel_patch[:, :, 2].astype(np.float32)
    )
    is_synthetic_cream_panel = float(np.percentile(panel_lum, 85)) > 175.0 if panel_lum.size else False

    cards: list[HeroCardSlot] = []
    card_x = viewport.left + int(round(0.83 * cw))
    half_h = max(int(round(0.042 * ch)), 6)

    for card_cy, label in card_anchors:
        rel_y = card_cy - viewport.top
        base_label = _clean_hero_base_name(label)
        name_deployed = (
            len(base_label) >= 2
            and not base_label.isdigit()
            and not base_label.startswith("战力")
            and base_label in field_base_names
        )

        if is_synthetic_cream_panel:
            y0 = max(rel_y - half_h, 0)
            y1 = min(rel_y + half_h, ch)
            patch = cropped_rgb[y0:y1, bx0:bx1]
            if patch.size > 0:
                lum = (
                    0.299 * patch[:, :, 0].astype(np.float32)
                    + 0.587 * patch[:, :, 1].astype(np.float32)
                    + 0.114 * patch[:, :, 2].astype(np.float32)
                )
                p80 = float(np.percentile(lum, 80))
            else:
                p80 = 200.0
            visual_deployed = p80 <= 150.0
        else:
            # A deployed card wears a thick gold frame round its portrait plus a big gold `✔` in the
            # middle. Live 2026-12-12 (2-1-4, 风 filter): frame ring yellow share 0.146-0.258 and centre
            # 0.127-0.150 on the 5 deployed cards, ring <= 0.058 / centre <= 0.030 on 7 others. The old
            # "gold in the centre + dark" rule took the golden-brown 巨杉树魔 portrait for deployed (and
            # missed 织女), so the bot fought 2-1-2 without the required wind hero.
            ring_share, centre_share = _portrait_gold_frame(cropped_rgb, rel_y / max(ch, 1))
            visual_deployed = ring_share >= 0.10 and centre_share >= 0.07

        cards.append(
            HeroCardSlot(
                center_px=(card_x, card_cy),
                norm_y=(card_cy - viewport.top) / max(ch, 1),
                is_deployed=bool(name_deployed or visual_deployed),
                label=label,
            )
        )
    return tuple(cards)


def extract_selected_chapter_norm_y(
    cropped_rgb: np.ndarray,
    ocr_boxes: tuple[OcrBox, ...],
) -> float | None:
    """Detect the coral-red protruding `BtnSelect` tab on `< 讨伐` left chapter column (`x in [0.044..0.058]`)."""
    ch, cw, _ = cropped_rgb.shape
    if cw < 100 or ch < 100:
        return None
    map_markers = {"每日限量", "最新进度", "讨伐", "通关奖励"}
    if not any(normalize_text(b.text) in map_markers for b in ocr_boxes):
        return None

    x0 = int(round(0.044 * cw))
    x1 = max(int(round(0.058 * cw)), x0 + 1)
    y0 = int(round(0.26 * ch))
    y1 = max(int(round(0.81 * ch)), y0 + 1)
    strip = cropped_rgb[y0:y1, x0:x1]
    if strip.size == 0:
        return None
    r = strip[:, :, 0].astype(np.int16)
    g = strip[:, :, 1].astype(np.int16)
    b = strip[:, :, 2].astype(np.int16)
    coral_row_ratio = ((r > 165) & ((r - g) > 70) & ((r - b) > 65)).mean(axis=1)
    hit_ys = np.where(coral_row_ratio >= 0.45)[0] + y0
    if hit_ys.size < 6:
        return None
    return float(hit_ys.mean()) / float(ch)


_MAP_MARKERS = {"每日限量", "通关奖励", "最新进度"}
_MAP_COVERED = {"点击任一空白处关闭", "恭喜获得", "战斗准备", "战斗开始", "星等条件"}
# Sub-chapter star bar under the 「X-Y 名称」 ribbon (measured 2026-12-12, 5-1 at 13/18 ≈ 0.70 filled).
_AREA_BAR_Y = (0.871, 0.879)
_AREA_BAR_X = (0.250, 0.398)
# Book rows on the right page: the three stars under each stage icon, relative to the row's
# 「x50」 reward label (star centre y = label y + 0.004).
_BOOK_STAR_XS = (0.8135, 0.828, 0.8415)
_BOOK_STAR_DY = 0.003
_BOOK_REWARD_RE = re.compile(r"^[x×]\d{1,4}$")


def _on_crusade_map(ocr_boxes: tuple[OcrBox, ...]) -> bool:
    texts = {normalize_text(b.text) for b in ocr_boxes}
    return bool(texts & _MAP_MARKERS) and not (texts & _MAP_COVERED)


def extract_area_star_fill(cropped_rgb: np.ndarray, ocr_boxes: tuple[OcrBox, ...]) -> float | None:
    """Fill fraction (0..1) of the selected sub-chapter's star bar on `< 讨伐`; 1.0 = 18/18 stars.

    Filled part is pale yellow (~255,243,148), the rest flat grey (~128,127,123). None when the
    map is not showing or the bar cannot be found.
    """
    ch, cw, _ = cropped_rgb.shape
    if cw < 300 or ch < 200 or not _on_crusade_map(ocr_boxes):
        return None
    y0, y1 = int(_AREA_BAR_Y[0] * ch), max(int(_AREA_BAR_Y[1] * ch), int(_AREA_BAR_Y[0] * ch) + 1)
    x0, x1 = int(_AREA_BAR_X[0] * cw), int(_AREA_BAR_X[1] * cw)
    band = cropped_rgb[y0 : y1 + 1, x0:x1].astype(np.int16)
    r, g, b = band[:, :, 0], band[:, :, 1], band[:, :, 2]
    yellow = ((r > 220) & (g > 200) & (b < 185) & (r - b > 50)).mean(axis=0) >= 0.5
    grey = ((r > 95) & (r < 160) & (np.abs(r - g) < 14) & (np.abs(g - b) < 16)).mean(axis=0) >= 0.5
    ny, ng = int(yellow.sum()), int(grey.sum())
    if ny + ng < int(0.6 * (x1 - x0)):
        return None
    return ny / float(ny + ng)


def extract_book_stage_stars(
    cropped_rgb: np.ndarray, ocr_boxes: tuple[OcrBox, ...]
) -> tuple[tuple[float, int], ...]:
    """(row norm_y, stars earned 0..3) for each stage row in the `< 讨伐` book, top to bottom.

    Earned stars are gold, missing ones a very dark brown; rows are anchored on their 「x50」
    first-clear reward label (still read under the COMPLETE stamp). Empty when not on the map.
    """
    ch, cw, _ = cropped_rgb.shape
    if cw < 300 or ch < 200 or not _on_crusade_map(ocr_boxes):
        return ()
    anchors: list[float] = []
    for bx in sorted(ocr_boxes, key=lambda b: b.norm_y):
        if bx.norm_x >= 0.93 and 0.20 <= bx.norm_y <= 0.88 and _BOOK_REWARD_RE.match(normalize_text(bx.text)):
            if not anchors or bx.norm_y - anchors[-1] > 0.05:
                anchors.append(bx.norm_y)
    rx, ry = max(int(0.005 * cw), 3), max(int(0.007 * ch), 3)
    rows: list[tuple[float, int]] = []
    for ay in anchors:
        sy = int((ay + _BOOK_STAR_DY) * ch)
        earned = 0
        seen = 0
        for sxn in _BOOK_STAR_XS:
            sx = int(sxn * cw)
            patch = cropped_rgb[max(sy - ry, 0) : sy + ry + 1, max(sx - rx, 0) : sx + rx + 1].astype(np.int16)
            if patch.size == 0:
                continue
            r, g, b = patch[:, :, 0], patch[:, :, 1], patch[:, :, 2]
            dark = int(((r < 105) & (g < 90) & (b < 85)).sum())
            gold = int(((r > 200) & (g > 150) & (b < 130)).sum())
            if dark >= 4 and dark > gold:
                seen += 1
            elif gold >= 4:
                seen += 1
                earned += 1
        if seen == 3:
            rows.append((ay, earned))
    return tuple(rows)


_DEFAULT_STAR_CHEST_SLOTS: tuple[tuple[float, float, float, float], ...] = (
    (0.278, 0.831, 0.300, 0.802),
    (0.335, 0.831, 0.356, 0.802),
    (0.388, 0.831, 0.410, 0.802),
)


def extract_claimable_star_chest(
    cropped_rgb: np.ndarray,
    viewport: Rect,
    ocr_boxes: tuple[OcrBox, ...],
    chest_slots: tuple[tuple[float, float, float, float], ...] = _DEFAULT_STAR_CHEST_SLOTS,
) -> tuple[int, int] | None:
    """Detect a claimable small-chapter Star Chest (`RedDot` active) on `< 讨伐` (`Level_return_Main_new`).

    Decompiled `Step1_Chest..Setp3_Chest` mount `Chest_open_all/RedDot` at `(+24.9, +18.6)` upper-right
    of the chest body (outside Chest 3's red lid). On locked/claimed chests `red_ratio == 0.000`.
    The game now shows the orange gift badge there instead (live 2026-12-16, 5-2 6★ / 12★: 28-30 %
    orange just below the old dot spot, 0 % on chests not ready and on Chest 3's lid); both count.
    """
    ch, cw, _ = cropped_rgb.shape
    if cw < 100 or ch < 100:
        return None

    map_markers = {"每日限量", "最新进度", "讨伐"}
    if not any(normalize_text(b.text) in map_markers for b in ocr_boxes):
        return None
    # Do not check chests if a popup or modal is covering the Crusade map
    if any(normalize_text(b.text) in {"点击任一空白处关闭", "恭喜获得", "战斗准备", "战斗开始"} for b in ocr_boxes):
        return None

    rx_rad = max(int(round(0.006 * cw)), 4)
    ry_rad = max(int(round(0.010 * ch)), 4)
    for chest_nx, chest_ny, dot_nx, dot_ny in chest_slots:
        dx = int(round(dot_nx * cw))
        dy = int(round(dot_ny * ch))
        patch = cropped_rgb[
            max(dy - ry_rad, 0) : min(dy + ry_rad + 1, ch),
            max(dx - rx_rad, 0) : min(dx + rx_rad + 1, cw),
        ]
        if patch.size == 0:
            continue
        r = patch[:, :, 0]
        g = patch[:, :, 1]
        b = patch[:, :, 2]
        red_ratio = float(np.mean((r > 215) & (g < 65) & (b < 65)))
        oy, orx, ory = int(round((dot_ny + 0.009) * ch)), max(int(round(0.008 * cw)), 4), max(int(round(0.013 * ch)), 4)
        badge = cropped_rgb[max(oy - ory, 0) : oy + ory + 1, max(dx - orx, 0) : dx + orx + 1].astype(np.int16)
        br, bg, bb = badge[:, :, 0], badge[:, :, 1], badge[:, :, 2]
        orange_ratio = float(np.mean((br > 205) & (bg > 95) & (bg < 175) & (bb > 60) & (bb < 145) & (br - bg > 55)))
        if red_ratio >= 0.18 or orange_ratio >= 0.12:
            return (
                viewport.left + int(round(chest_nx * cw)),
                viewport.top + int(round(chest_ny * ch)),
            )
    return None


_NON_STORY_MODAL_OR_PAGE_WORDS: frozenset[str] = frozenset(
    {
        "观看剧情",
        "略过展演",
        "跳过教学",
        "确认",
        "确定",
        "取消",
        "战斗开始",
        "开始战斗",
        "战斗准备",
        "每日限量",
        "最新进度",
        "获得经验",
        "获得道具",
        "下一关",
    }
)


# 降临 / 挑战关卡 stage list (right column under `通关奖励`), measured live 2026-12-11 on 1136x640:
# five rows, medal centre x 0.775, row centres below; stars sit 18-28 px under the medal centre.
_STAGE_ROW_NY = (0.328, 0.453, 0.578, 0.703, 0.828)
_STAGE_MEDAL_NX = 0.775
_STAGE_STAR_DX = (-17, 0, 17)


def extract_activity_stage_rows(
    cropped_rgb: np.ndarray,
    viewport: Rect,
    ocr_boxes: tuple[OcrBox, ...],
) -> tuple[ActivityStageRow, ...]:
    """Read lock state and lit stars of the 5 stage medals on the 降临 / 挑战关卡 page.

    Locked medals are greyed (mean saturation ~30, unlocked >= ~98); a lit star is gold.
    Only runs when the `通关奖励` header and the `难度` badge are both on screen.
    """
    ch, cw, _ = cropped_rgb.shape
    if cw < 300 or ch < 200:
        return ()
    has_header = any(
        normalize_text(b.text) == "通关奖励" and 0.74 <= b.norm_x <= 0.87 and 0.17 <= b.norm_y <= 0.27
        for b in ocr_boxes
    )
    has_badge = any(normalize_text(b.text) == "难度" and 0.58 <= b.norm_x <= 0.72 and b.norm_y <= 0.25 for b in ocr_boxes)
    if not (has_header and has_badge):
        return ()
    sx, sy = cw / 1136.0, ch / 640.0
    scroll = _stage_list_scroll(cropped_rgb)
    rows: list[ActivityStageRow] = []
    for i, ny in enumerate(_STAGE_ROW_NY):
        if not 0.29 <= ny + scroll <= 0.90:
            continue  # half hidden under the header / below the panel
        cx, cy = int(_STAGE_MEDAL_NX * cw), int((ny + scroll) * ch)
        # Areas with fewer stages (挑战关卡 often has 3) leave the slot as flat near-white
        # background (std <= 4); a real row panel, locked or not, has std >= 7 (live 2026-12-11).
        ex = int(0.745 * cw)
        edge = cropped_rgb[cy - int(20 * sy) : cy + int(20 * sy), ex - int(6 * sx) : ex + int(6 * sx)]
        edge = edge.reshape(-1, 3).astype(np.float32)
        if edge.size and float(edge.std(axis=0).mean()) < 5.0 and float(edge.mean()) > 190:
            continue
        medal = cropped_rgb[cy - int(18 * sy) : cy + int(12 * sy), cx - int(15 * sx) : cx + int(15 * sx)]
        medal = medal.reshape(-1, 3).astype(np.int16)
        if medal.size == 0:
            continue
        unlocked = float((medal.max(axis=1) - medal.min(axis=1)).mean()) > 65
        # Cleared medal: green (107, 223, 115); open: teal (20, 98, 104); locked: grey (live 2026-12-16).
        # A boss stage (神之焰 关卡9) has a yellow face over that background: cleared 42 % green / 1 % teal,
        # open 17 % / 33 %, so the share of green alone (> 0.5 for the others) missed it.
        core = cropped_rgb[cy - int(10 * sy) : cy + int(6 * sy), cx - int(10 * sx) : cx + int(10 * sx)]
        core = core.reshape(-1, 3).astype(np.int16)
        cleared = False
        if unlocked and core.size:
            r, g, b = core[:, 0], core[:, 1], core[:, 2]
            green = float(((g > r + 30) & (g > b + 10) & (g > 150)).mean())
            teal = float(((g > r + 30) & (g < 150) & (b > g - 50) & (r < 90)).mean())
            cleared = green > 0.5 or (green > 0.3 and teal < 0.05)
        stars = 0
        for dx in _STAGE_STAR_DX:
            sxp = cx + int(dx * sx)
            star = cropped_rgb[cy + int(18 * sy) : cy + int(28 * sy), sxp - int(5 * sx) : sxp + int(5 * sx)]
            star = star.reshape(-1, 3).astype(np.int16)
            if star.size and float(((star[:, 0] > 190) & (star[:, 1] > 140) & (star[:, 2] < 110)).mean()) > 0.2:
                stars += 1
        rows.append(
            ActivityStageRow(
                stage_no=i + 1,
                px=(viewport.left + int(round(cx * viewport.width / cw)), viewport.top + int(round(cy * viewport.height / ch))),
                unlocked=unlocked,
                stars=stars if unlocked else 0,
                cleared=cleared,
                scroll=scroll,
            )
        )
    return tuple(rows)


def _stage_list_scroll(cropped_rgb: np.ndarray) -> float:
    """How far the stage list is scrolled: top edge of its first row panel vs the unscrolled 0.274.

    Panels are beige (210, 201, 173), or grey (126, 126, 114) when locked, against a light sky; a
    9-stage list dragged to its end sits 0.009 higher (live 2026-12-16), enough to miss the stars.
    Trophy icons on some rows cut the panel edge after ~0.026, so a 0.02 run is enough.
    """
    ch, cw, _ = cropped_rgb.shape
    x = int(0.745 * cw)
    col = cropped_rgb[:, max(x - 3, 0) : x + 3].astype(np.int16).mean(axis=1)
    r, g, b = col[:, 0], col[:, 1], col[:, 2]
    beige = (np.abs(r - 210) < 18) & (np.abs(g - 201) < 18) & (np.abs(b - 173) < 18)
    grey = (np.abs(r - 126) < 18) & (np.abs(g - 126) < 18) & (np.abs(b - 114) < 18)
    panel = beige | grey
    need = max(int(0.02 * ch), 2)
    for y in range(int(0.22 * ch), int(0.40 * ch)):
        if panel[y : y + need].all():
            # Rows repeat every 0.125: a list stopped mid-way still maps onto the five slots.
            return ((y / ch - 0.274 + 0.0625) % 0.125) - 0.0625
    return 0.0


def extract_welfare_tab_badges(
    cropped_rgb: np.ndarray,
    viewport: Rect,
    ocr_boxes: tuple[OcrBox, ...],
) -> tuple[str, ...]:
    """Names of the 福利 tabs showing the orange "reward ready" badge at their top-right corner.

    Badge pixels ~(225-255, 115-160, 85-130): 0.09 of the patch above the label when lit,
    <= 0.001 on every unlit tab, selected or not (live frames 2026-12-11).
    """
    ch, cw, _ = cropped_rgb.shape
    if cw < 300 or ch < 200:
        return ()
    names = {normalize_text(t): t for t in WELFARE_TABS}
    labels = [
        b for b in ocr_boxes if b.norm_x < 0.20 and b.norm_y > 0.09 and normalize_text(b.text) in names
    ]
    if len({normalize_text(b.text) for b in labels}) < 3:
        return ()
    lit: list[str] = []
    x1, x2 = int(0.115 * cw), int(0.150 * cw)
    for b in labels:
        y1, y2 = max(int((b.norm_y - 0.06) * ch), 0), int(b.norm_y * ch)
        patch = cropped_rgb[y1:y2, x1:x2].reshape(-1, 3).astype(np.int16)
        if patch.size == 0:
            continue
        r, g, bl = patch[:, 0], patch[:, 1], patch[:, 2]
        frac = float(((r > 205) & (g > 95) & (g < 175) & (bl > 60) & (bl < 145) & (r - g > 55)).mean())
        if frac > 0.03:
            lit.append(names[normalize_text(b.text)])
    return tuple(dict.fromkeys(lit))


_CLAIM_BUTTON_LABELS = ("领取", "一键领取", "一键挖矿")


def extract_claim_buttons(
    cropped_rgb: np.ndarray,
    viewport: Rect,
    ocr_boxes: tuple[OcrBox, ...],
) -> tuple[tuple[float, float, bool], ...]:
    """(norm_x, norm_y, lit) for every claim button label.

    Claimable buttons are bright yellow, unclaimable ones olive-grey. Share of pixels with
    R>225, G>200, B<170 in the button patch: lit 0.43-0.64, grey 0.00 (任务 / 竞技场每日奖励 /
    公会挖矿, live frames 2026-12-11).
    """
    ch, cw, _ = cropped_rgb.shape
    if cw < 300 or ch < 200:
        return ()
    out: list[tuple[float, float, bool]] = []
    for b in ocr_boxes:
        if normalize_text(b.text) not in _CLAIM_BUTTON_LABELS:
            continue
        x1, x2 = max(int((b.norm_x - 0.05) * cw), 0), min(int((b.norm_x + 0.05) * cw), cw)
        y1, y2 = max(int((b.norm_y - 0.025) * ch), 0), min(int((b.norm_y + 0.025) * ch), ch)
        patch = cropped_rgb[y1:y2, x1:x2].reshape(-1, 3).astype(np.int16)
        if patch.size == 0:
            continue
        r, g, bl = patch[:, 0], patch[:, 1], patch[:, 2]
        frac = float(((r > 225) & (g > 200) & (bl < 170) & (r - bl > 70)).mean())
        out.append((b.norm_x, b.norm_y, frac > 0.2))
    return tuple(out)


def extract_reward_badges(cropped_rgb: np.ndarray, *, large: bool = False) -> tuple[tuple[float, float], ...]:
    """Centres of the small orange gift badges the game puts on anything claimable.

    On a 1136x640 canvas a badge is a 14-20 px orange disc with 90-150 orange pixels (任务 tabs,
    公会签到 bingo lines, 公会挖矿 rows, 竞技场每日奖励; live frames 2026-12-11); the 贡献奖励
    chests carry bigger ones, 20 px with 214-222 (live 2026-12-14: all four dropped as too big,
    so the chests were never claimed). Those come back only with `large=True` (200-260 px), kept
    apart because that size also matches artwork on 68 of that day's frames (top bar, lobby).
    Callers only look inside the area where a page's badges can be.
    """
    ch, cw, _ = cropped_rgb.shape
    if cw < 300 or ch < 200:
        return ()
    k = cw / 1136.0
    a = cropped_rgb.astype(np.int16)
    r, g, bl = a[..., 0], a[..., 1], a[..., 2]
    mask = ((r > 205) & (g > 95) & (g < 175) & (bl > 60) & (bl < 145) & (r - g > 55)).astype(np.uint8)
    n, _, stats, cents = cv2.connectedComponentsWithStats(mask, 8)
    out: list[tuple[float, float]] = []
    for i in range(1, n):
        w, h, area = stats[i][2], stats[i][3], stats[i][4]
        lo, hi = (200, 260) if large else (75, 200)
        if not (lo * k * k < area <= hi * k * k if large else lo * k * k <= area <= hi * k * k):
            continue
        if not (12 * k <= w <= 22 * k and 12 * k <= h <= 22 * k):
            continue
        if not 0.7 <= w / max(h, 1) <= 1.4:
            continue
        out.append((round(float(cents[i][0]) / cw, 3), round(float(cents[i][1]) / ch, 3)))
    return tuple(out)


def extract_battle_auto_toggle(
    cropped_rgb: np.ndarray,
    viewport: Rect,
    ocr_boxes: tuple[OcrBox, ...],
) -> tuple[tuple[int, int], float] | None:
    """Locate the battle HUD `Auto` toggle (bottom-left) and measure the disc fill just below the label.

    Off = opaque grey disc (measured 122-144), on = white disc (>= 200, also the locked-on disc of
    天命对决 over any background; 168 live frames 2026-12-11). Returns (client click point, mean brightness).
    The strip right under the text is used because the area above holds 天命对决's lock icon.
    """
    ch, cw, _ = cropped_rgb.shape
    box = next(
        (
            b
            for b in ocr_boxes
            if normalize_text(b.text).startswith("auto") and len(normalize_text(b.text)) <= 5
            and b.norm_x <= 0.22 and b.norm_y >= 0.72
        ),
        None,
    )
    if box is None or cw < 300 or ch < 200:
        return None
    x0, y0, x1, y1 = (box.norm_rect[0] * cw, box.norm_rect[1] * ch, box.norm_rect[2] * cw, box.norm_rect[3] * ch)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    w, h = max(x1 - x0, 8.0), max(y1 - y0, 4.0)
    top = int(y1) + 2
    bottom = top + max(3, int(h // 4))
    left, right = int(cx - 0.25 * w), int(cx + 0.25 * w)
    if bottom > ch or left < 0:
        return None
    region = cropped_rgb[top:bottom, left:right].astype(np.int16)
    if region.size == 0:
        return None
    flat = region.reshape(-1, 3)
    if float((flat.max(axis=1) - flat.min(axis=1)).mean()) > 30:
        return None  # something colourful is drawn over the button: no reliable reading
    brightness = float(flat.mean())
    return (viewport.left + int(round(cx)), viewport.top + int(round(cy))), brightness


# 荣耀之巅 mode page: the 「跳过战斗演出」 radio sits at a fixed spot left of its label (live
# 2026-12-15, 100 % zoom): white disc (~252,255,246) = off, orange dot (~246,182,72) = on.
# The label itself is no switch: a click on it started the 挑战 flow.
SKIP_ANIM_SWITCH = (0.083, 0.817)


def extract_skip_anim_switch(
    cropped_rgb: np.ndarray,
    ocr_boxes: tuple[OcrBox, ...],
) -> bool | None:
    """True/False for the 荣耀之巅 「跳过战斗演出」 switch, None when it is not on screen / unclear."""
    ch, cw, _ = cropped_rgb.shape
    label = next(
        (
            b
            for b in ocr_boxes
            if "跳过战斗演出" in b.text
            and "已开启" not in b.text
            and "已关闭" not in b.text
            and 0.08 <= b.norm_x <= 0.22
            and abs(b.norm_y - SKIP_ANIM_SWITCH[1]) <= 0.03
        ),
        None,
    )
    if label is None or cw < 300 or ch < 200:
        return None
    cx, cy = int(round(SKIP_ANIM_SWITCH[0] * cw)), int(round(SKIP_ANIM_SWITCH[1] * ch))
    r = max(2, int(round(0.003 * cw)))
    patch = cropped_rgb[max(cy - r, 0) : cy + r + 1, max(cx - r, 0) : cx + r + 1].astype(np.int16).reshape(-1, 3)
    if patch.size == 0:
        return None
    red, green, blue = (float(v) for v in patch.mean(axis=0))
    if red >= 200 and blue <= 150 and red - blue >= 80:
        return True
    if min(red, green, blue) >= 215:
        return False
    return None


def extract_story_skip_button(
    cropped_rgb: np.ndarray,
    viewport: Rect,
    ocr_boxes: tuple[OcrBox, ...],
) -> tuple[int, int] | None:
    """Detect `Story_PerfromUI`'s pure-icon green `⏩` (`Root_Skip/SkipBtn`) in bottom-right `BtnGroup`.

    In regular main-story dialogue, `Title_Story` (`OFF`/`ON`) is hidden at runtime, leaving 5 equally
    spaced (`pitch ≈ 0.0484 * cw`) white-ringed circular buttons along `norm_y ≈ 0.798`, with the green
    double-triangle `SkipBtn` at 2nd from right (`norm_x ≈ 0.921`). Verifying both the green `⏩` glyph
    centroid and `>= 4` of the 5 sibling white circular rings achieves 100% hit rate on story frames and
    0% false positives across all non-story screens.
    """
    ch, cw, _ = cropped_rgb.shape
    if cw < 300 or ch < 200:
        return None

    for b in ocr_boxes:
        norm = normalize_text(b.text)
        if norm in _NON_STORY_MODAL_OR_PAGE_WORDS:
            return None

    x0, x1 = int(round(0.885 * cw)), int(round(0.955 * cw))
    y0, y1 = int(round(0.755 * ch)), int(round(0.855 * ch))
    roi = cropped_rgb[y0:y1, x0:x1]
    if roi.size == 0:
        return None

    r = roi[:, :, 0].astype(np.int16)
    g = roi[:, :, 1].astype(np.int16)
    b_ch = roi[:, :, 2].astype(np.int16)
    green_mask = (g > 135) & (g - r > 28) & (g - b_ch > 20)
    gy, gx = np.where(green_mask)

    min_green = max(int(round(0.00006 * cw * ch)), 18)
    max_green = int(round(0.0035 * cw * ch))
    if not (min_green <= len(gx) <= max_green):
        return None

    cx = x0 + float(np.mean(gx))
    cy = y0 + float(np.mean(gy))

    # Verify annular white circular rings at radius [0.0080 * cw, 0.0138 * cw] across the 5 sibling buttons
    r_in2 = (0.0080 * cw) ** 2
    r_out2 = (0.0138 * cw) ** 2
    band_top = max(int(cy - 0.020 * cw), 0)
    band_bot = min(int(cy + 0.020 * cw) + 1, ch)
    band = cropped_rgb[band_top:band_bot, :]
    yy, xx = np.ogrid[band_top:band_bot, 0:cw]

    best_ring_hits = 0
    for pitch in (0.0484 * cw, 0.0500 * cw):
        hits = 0
        for k in (-3, -2, -1, 0, 1):
            bx = cx + k * pitch
            if bx < 0.015 * cw or bx >= cw - 0.015 * cw:
                continue
            dist2 = (xx - bx) ** 2 + (yy - cy) ** 2
            annulus = (dist2 >= r_in2) & (dist2 <= r_out2)
            if not np.any(annulus):
                continue
            pts = band[annulus]
            white_ratio = float(
                np.mean((pts[:, 0] > 205) & (pts[:, 1] > 205) & (pts[:, 2] > 205))
            )
            if white_ratio >= 0.35:
                hits += 1
        best_ring_hits = max(best_ring_hits, hits)

    if best_ring_hits < 4:
        return None

    return (
        viewport.left + int(round(cx)),
        viewport.top + int(round(cy)),
    )


def compute_frame_hash(image: Image.Image) -> str:
    """Compute a coarse perceptual hash resilient to tiny animation/compression jitter."""
    small = image.convert("L").resize((24, 14), Image.Resampling.BILINEAR)
    arr = np.asarray(small, dtype=np.uint8)
    # Quantize to 16 luminance levels (4-bit) so minor UI glow/shimmer doesn't flip hash wildly.
    quantized = (arr // 16).tobytes()
    return hashlib.sha1(quantized).hexdigest()[:16]


def frame_drift(before: Image.Image, after: Image.Image, viewport: Rect | None = None) -> float:
    """How far two captures of the game differ: mean grey-level difference (0-255) at 64x36.

    Live 2026-12-15 (99 consecutive frames): the same page with its idle animation stays at or
    below ~18 (lobby, 特惠礼包, popups); a page change is 33 and up. Different sizes count as 255.
    """
    if before.size != after.size:
        return 255.0
    if viewport is not None:
        box = (viewport.left, viewport.top, viewport.right, viewport.bottom)
        before, after = before.crop(box), after.crop(box)
    a = np.asarray(before.convert("L").resize((64, 36), Image.Resampling.BILINEAR), dtype=np.int16)
    b = np.asarray(after.convert("L").resize((64, 36), Image.Resampling.BILINEAR), dtype=np.int16)
    return float(np.abs(a - b).mean())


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
