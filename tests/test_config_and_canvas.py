from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from cherrytale_auto.adapters.storage import RunStorage
from cherrytale_auto.application.diagnostics import replay_image
from cherrytale_auto.domain import (
    ActionKind,
    ActionPlan,
    FrameObservation,
    OcrBox,
    Rect,
    ScreenState,
    load_crusade_catalog,
    load_crusade_rules,
)
from cherrytale_auto.vision import (
    OcrEngine,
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


class _FakeOcr:
    def observe(self, image: Image.Image, *, timestamp: float | None = None) -> FrameObservation:
        r = Rect(800, 520, 960, 580)
        b = OcrBox("下一关", 0.99, r, 880 / 1136, 550 / 640, (800 / 1136, 520 / 640, 960 / 1136, 580 / 640))
        return FrameObservation.from_boxes(
            timestamp=timestamp or 1.0,
            image_width=image.width,
            image_height=image.height,
            ocr_boxes=[b],
            frame_hash="fakehash",
        )


class TestConfigAndVisionUtils(unittest.TestCase):
    def test_load_default_crusade_rules(self) -> None:
        rules = load_crusade_rules()
        self.assertEqual(rules.schema_version, 2)
        self.assertIn("体力不足", rules.safety.stamina_stop_phrases)
        self.assertIn("确认消费钻石", rules.safety.hard_spend_stop_phrases)
        self.assertIn("战斗开始", rules.buttons.start_battle)
        self.assertNotIn("挑战关卡", rules.buttons.start_battle)
        self.assertNotIn("挑战", rules.buttons.start_battle)

    def test_rgb_webgl_canvas_detection_with_isoluminant_pastel_top_bar(self) -> None:
        # Regression test for tick_0012 (挑战关卡): pastel pink wallpaper (250, 200, 232) and
        # light gray-blue game top bar (210, 219, 224) share nearly identical grayscale luminance,
        # which previously defeated grayscale edge detection.
        img = Image.new("RGB", (1920, 1032), (250, 200, 232))
        draw = ImageDraw.Draw(img)
        # Simulated Chrome/EROLABS full-width top bars
        draw.rectangle([0, 0, 1920, 120], fill=(242, 244, 248))
        draw.rectangle([0, 120, 1920, 196], fill=(24, 28, 36))
        # Centered 1136x640 Unity WebGL canvas at (388, 272, 1524, 912) — symmetric center=(960, _)
        # Note: (392 + 1528)/2 = 960
        draw.rectangle([392, 272, 1527, 911], fill=(210, 219, 224))
        vp = detect_game_viewport(img)
        self.assertAlmostEqual(vp.left, 392, delta=2)
        self.assertAlmostEqual(vp.top, 272, delta=2)
        self.assertAlmostEqual(vp.width, 1136, delta=4)
        self.assertAlmostEqual(vp.height, 640, delta=4)

        # Also verify OcrEngine caches confirmed 1136x640 viewport across dark transition frames
        engine = OcrEngine()
        resolved_1, source_1 = engine._resolve_viewport(img)
        self.assertAlmostEqual(resolved_1.width, 1136, delta=4)
        self.assertEqual(source_1, "embedded")
        fade_black = Image.new("RGB", (1920, 1032), (5, 5, 5))
        self.assertEqual(engine._resolve_viewport(fade_black), (resolved_1, "embedded"))

    def test_cached_viewport_skips_full_detection_until_the_canvas_moves(self) -> None:
        from unittest import mock

        import cherrytale_auto.vision.ocr as ocr_mod

        def page(top: int) -> Image.Image:
            img = Image.new("RGB", (1920, 1032), (250, 200, 232))
            draw = ImageDraw.Draw(img)
            draw.rectangle([0, 0, 1920, 120], fill=(242, 244, 248))
            draw.rectangle([0, 120, 1920, 196], fill=(24, 28, 36))
            draw.rectangle([392, top, 1527, top + 639], fill=(210, 219, 224))
            return img

        engine = OcrEngine()
        first = engine._resolve_viewport(page(272))
        with mock.patch.object(ocr_mod, "locate_game_viewport", wraps=ocr_mod.locate_game_viewport) as full:
            self.assertEqual(engine._resolve_viewport(page(272)), first)
            self.assertEqual(full.call_count, 0)
            moved, _ = engine._resolve_viewport(page(312))  # e.g. a browser bar pushed the page down
            self.assertEqual(full.call_count, 1)
        self.assertAlmostEqual(moved.top, 312, delta=2)

    @staticmethod
    def _page(w: int, h: int, canvas: tuple[int, int, int, int], *, bar: int = 120, header: tuple[int, int] = (120, 196)) -> Image.Image:
        """A Chrome window: light browser bar, dark site header, pink wallpaper, a busy canvas."""
        rng = np.random.default_rng(7)
        img = Image.new("RGB", (w, h), (250, 200, 232))
        draw = ImageDraw.Draw(img)
        if bar:
            draw.rectangle([0, 0, w, bar], fill=(242, 244, 248))
        draw.rectangle([0, header[0], w, header[1]], fill=(29, 38, 48))
        l, t, r, b = canvas
        cw, ch = max(r - l, 1), max(b - t, 1)
        # a game scene: smooth shading plus a few UI panels and buttons (not per-pixel noise)
        gx = np.linspace(60, 160, cw, dtype=np.float32)[None, :, None]
        gy = np.linspace(0, 50, ch, dtype=np.float32)[:, None, None]
        scene = Image.fromarray(np.clip(gx + gy + np.array([10, 30, 50], np.float32), 0, 255).astype(np.uint8))
        sd = ImageDraw.Draw(scene)
        for _ in range(8):
            x0, y0 = int(rng.integers(0, cw - 120)), int(rng.integers(0, ch - 60))
            sd.rectangle([x0, y0, x0 + 110, y0 + 50], fill=tuple(int(c) for c in rng.integers(30, 250, 3)))
        img.paste(scene, (l, t))
        return img

    def test_zoomed_out_canvas_in_a_small_window_is_found(self) -> None:
        from cherrytale_auto.vision.frame_utils import locate_game_viewport

        # Chrome at 67 %: the 1136x640 canvas is 761x429 (the old 800 px floor missed it)
        rect, source = locate_game_viewport(self._page(1366, 728, (302, 222, 1063, 651), header=(120, 170)))
        self.assertEqual(source, "embedded")
        self.assertAlmostEqual(rect.width, 761, delta=4)
        self.assertAlmostEqual(rect.top, 222, delta=4)

    def test_canvas_cut_by_the_window_is_reported_as_a_guess(self) -> None:
        from cherrytale_auto.vision.frame_utils import locate_game_viewport

        # 1280x640 window at 100 %: the canvas runs past the bottom edge
        _, source = locate_game_viewport(self._page(1280, 640, (72, 272, 1208, 912)))
        self.assertEqual(source, "fallback")

    def test_popup_inside_a_canvas_cut_by_the_window_is_not_taken_for_the_canvas(self) -> None:
        from cherrytale_auto.vision.frame_utils import locate_game_viewport

        # Chrome at 125 %: the canvas (245..1665) runs off the bottom; the part-select panel
        # inside it is nearly 16:9 and fully visible (simulation 2026-12-13 took it for the canvas)
        img = self._page(1920, 1032, (245, 310, 1665, 1032))
        draw = ImageDraw.Draw(img)
        draw.rectangle([490, 445, 1418, 968], fill=(236, 228, 214))
        draw.rectangle([520, 480, 930, 930], fill=(90, 140, 200))
        draw.rectangle([980, 480, 1390, 930], fill=(160, 60, 70))
        rect, source = locate_game_viewport(img)
        self.assertEqual(source, "fallback", rect)

    def test_popup_in_a_whole_canvas_does_not_hide_the_canvas(self) -> None:
        from cherrytale_auto.vision.frame_utils import locate_game_viewport

        # Real page 2026-12-13 at 100 %: the 16:9 announcement scored a bit higher than the
        # canvas around it; picking it and then finding the wider frame gave "no canvas".
        img = self._page(1920, 1032, (388, 272, 1524, 912))
        draw = ImageDraw.Draw(img)
        for y in range(240, 300):  # page art (a head) beside the canvas top: that row is not quiet
            draw.line([60, y, 260, y], fill=(200, 120, 170) if y % 2 else (120, 60, 90))
        draw.rectangle([485, 353, 1430, 885], fill=(236, 228, 214))  # the announcement
        draw.rectangle([520, 400, 700, 860], fill=(200, 190, 170))
        rect, source = locate_game_viewport(img)
        self.assertEqual(source, "embedded")
        for got, want in ((rect.left, 388), (rect.top, 272), (rect.right, 1524)):
            self.assertAlmostEqual(got, want, delta=2)

    def test_page_column_around_a_zoomed_out_canvas_is_no_wider_canvas(self) -> None:
        from cherrytale_auto.vision.frame_utils import locate_game_viewport

        # Live 2026-12-14, Chrome at 90 %: the page's pink content column (x 93..1821, hanging
        # from the full-width site header) shows around the canvas; it was taken for a wider
        # canvas and the whole canvas went unfound ("no complete game view", tool stopped).
        img = self._page(1920, 1032, (446, 303, 1468, 879), header=(120, 192))
        draw = ImageDraw.Draw(img)
        draw.rectangle([0, 193, 92, 1032], fill=(246, 246, 248))
        draw.rectangle([1822, 193, 1920, 1032], fill=(246, 246, 248))
        draw.rectangle([412, 150, 1494, 175], outline=(90, 100, 110))  # the site's search box
        for y in range(240, 1000):  # page art (a character) left of the canvas
            draw.line([150, y, 400, y], fill=(200, 120, 170) if y % 3 else (120, 60, 90))
        rect, source = locate_game_viewport(img)
        self.assertEqual(source, "embedded", rect)
        for got, want in ((rect.left, 446), (rect.top, 303), (rect.right, 1468), (rect.bottom, 879)):
            self.assertAlmostEqual(got, want, delta=2)

    def test_canvas_a_few_rows_past_the_window_bottom_is_not_found(self) -> None:
        from cherrytale_auto.vision.frame_utils import locate_game_viewport

        # the canvas (640 tall from y 272) loses its last 12 rows in a 900 px window
        _, source = locate_game_viewport(self._page(1920, 900, (392, 272, 1528, 912)))
        self.assertEqual(source, "fallback")
        # only 2 rows of page under it: too close to the edge to tell a cut canvas from a whole one
        _, source = locate_game_viewport(self._page(1920, 914, (392, 272, 1528, 912)))
        self.assertEqual(source, "fallback")
        _, source = locate_game_viewport(self._page(1920, 930, (392, 272, 1528, 912)))
        self.assertEqual(source, "embedded")

    def test_frame_whose_sides_stop_halfway_is_not_the_canvas(self) -> None:
        from cherrytale_auto.vision.frame_utils import locate_game_viewport

        # top and bottom lines of a 16:9 box, side lines over its upper 60 % only (a game panel
        # pattern, not a canvas: canvas sides are sharp all the way down)
        img = Image.new("RGB", (1920, 1032), (250, 200, 232))
        draw = ImageDraw.Draw(img)
        draw.rectangle([0, 0, 1920, 120], fill=(242, 244, 248))
        draw.rectangle([0, 120, 1920, 196], fill=(29, 38, 48))
        draw.rectangle([392, 272, 1528, 280], fill=(40, 40, 40))
        draw.rectangle([392, 904, 1528, 912], fill=(40, 40, 40))
        for x in (392, 1520):
            draw.rectangle([x, 272, x + 8, 656], fill=(40, 40, 40))
        _, source = locate_game_viewport(img)
        self.assertEqual(source, "fallback")

    def test_popup_in_a_full_screen_game_is_not_taken_for_the_canvas(self) -> None:
        from cherrytale_auto.vision.frame_utils import locate_game_viewport

        # the game dims its scene behind a modal panel: smooth dark backdrop, a bright 16:9 panel
        gx = np.linspace(20, 60, 1920, dtype=np.float32)[None, :, None]
        gy = np.linspace(0, 20, 1080, dtype=np.float32)[:, None, None]
        scene = Image.fromarray(np.clip(gx + gy + np.array([5, 10, 20], np.float32), 0, 255).astype(np.uint8))
        draw = ImageDraw.Draw(scene)
        draw.rectangle([334, 182, 1586, 887], fill=(236, 228, 214))  # the 16:9 part-select panel
        for x in (420, 980):  # its two big buttons
            draw.rectangle([x, 420, x + 500, 700], fill=(120, 90, 160))
        rect, source = locate_game_viewport(scene)
        self.assertEqual((source, rect), ("full", Rect(0, 0, 1920, 1080)))

    def test_f11_page_with_its_header_still_finds_the_canvas(self) -> None:
        from cherrytale_auto.vision.frame_utils import locate_game_viewport

        rect, source = locate_game_viewport(self._page(1920, 1080, (392, 152, 1528, 792), bar=0, header=(0, 76)))
        self.assertEqual(source, "embedded")
        self.assertAlmostEqual(rect.left, 392, delta=4)

    def test_black_detection_and_frame_hash(self) -> None:
        black = Image.new("RGB", (640, 360), (0, 0, 0))
        mostly_black, ratio = is_mostly_black(black)
        self.assertTrue(mostly_black)
        self.assertEqual(ratio, 0.0)

        bright = Image.new("RGB", (640, 360), (40, 120, 200))
        mostly_black2, ratio2 = is_mostly_black(bright)
        self.assertFalse(mostly_black2)
        self.assertGreater(ratio2, 0.99)
        self.assertNotEqual(compute_frame_hash(black), compute_frame_hash(bright))

    def test_viewport_and_debug_overlay(self) -> None:
        img = Image.new("RGB", (1136, 640), (10, 10, 10))
        draw = ImageDraw.Draw(img)
        draw.rectangle([120, 80, 1000, 580], fill=(80, 110, 140))
        draw.line([120, 80, 1000, 580], fill=(240, 240, 240), width=4)
        vp = detect_game_viewport(img)
        self.assertGreaterEqual(vp.left, 100)
        self.assertLessEqual(vp.right, 1010)

        obs = _FakeOcr().observe(img)
        plan = ActionPlan(
            kind=ActionKind.CLICK,
            state=ScreenState.BATTLE_VICTORY,
            reason="click next",
            target_px=(880, 550),
            target_label="下一关",
            matched_box=obs.ocr_boxes[0],
        )
        out = render_debug_overlay(img, obs, plan)
        self.assertEqual(out.size, img.size)

    def test_offline_replay_image(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            sample_png = tmp_path / "sample.png"
            Image.new("RGB", (1136, 640), (60, 70, 90)).save(sample_png)

            rep = replay_image(
                sample_png,
                rules=load_crusade_rules(),
                storage=RunStorage(root_dir=tmp_path),
                ocr=_FakeOcr(),  # type: ignore[arg-type]
            )
            self.assertEqual(rep.plan.state, ScreenState.BATTLE_VICTORY)
            self.assertEqual(rep.plan.kind, ActionKind.CLICK)
            self.assertTrue(rep.guard_verdict.allowed)
            self.assertTrue(rep.saved_paths["annotated"].exists())

    def test_extract_star_conditions_gold_vs_grey_stars(self) -> None:
        img = Image.new("RGB", (1136, 640), (242, 236, 224))
        draw = ImageDraw.Draw(img)
        vp = Rect(0, 0, 1136, 640)

        def _mk_box(txt: str, l: int, t: int, r: int, b: int) -> OcrBox:
            rc = Rect(l, t, r, b)
            cx, cy = rc.center
            return OcrBox(txt, 0.98, rc, cx / 1136, cy / 640, (l / 1136, t / 640, r / 1136, b / 640))

        # Row 1: gold star (achieved), Row 2: grey star (unmet), Row 3: gold star (achieved)
        draw.rectangle([528, 170, 548, 188], fill=(245, 200, 55))
        draw.rectangle([528, 204, 548, 222], fill=(145, 145, 142))
        draw.rectangle([528, 238, 548, 256], fill=(242, 196, 52))

        boxes = (
            _mk_box("星等条件", 526, 136, 616, 156),
            _mk_box("可获得的奖励", 885, 136, 1000, 156),
            _mk_box("关卡通关", 554, 169, 634, 189),
            _mk_box("EXP", 884, 168, 920, 188),
            _mk_box("队伍中有", 554, 203, 634, 223),
            _mk_box("风系英雄", 638, 203, 718, 223),
            _mk_box("在60秒内通关", 554, 237, 680, 257),
        )
        import numpy as np

        stars = extract_star_conditions(np.asarray(img, dtype=np.uint8), vp, boxes)
        self.assertEqual(len(stars), 3)
        self.assertEqual([(s.text, s.achieved) for s in stars], [
            ("关卡通关", True),
            ("队伍中有风系英雄", False),
            ("在60秒内通关", True),
        ])

    def test_extract_hero_cards_deployed_dark_mask_vs_undeployed(self) -> None:
        img = Image.new("RGB", (1136, 640), (60, 65, 75))
        draw = ImageDraw.Draw(img)
        vp = Rect(0, 0, 1136, 640)

        # Card 1 (y ~ 275): deployed (`Image_dark` dark overlay -> luminance ~ 105 <= 150)
        draw.rectangle([790, 235, 1100, 325], fill=(108, 102, 100))
        # Card 2 (y ~ 390): undeployed cream card plate -> luminance ~ 225 > 150
        draw.rectangle([790, 350, 1100, 440], fill=(232, 226, 214))

        def _mk_box(txt: str, l: int, t: int, r: int, b: int) -> OcrBox:
            rc = Rect(l, t, r, b)
            cx, cy = rc.center
            return OcrBox(txt, 0.96, rc, cx / 1136, cy / 640, (l / 1136, t / 640, r / 1136, b / 640))

        boxes = (
            _mk_box("战斗开始", 913, 550, 1007, 598),
            _mk_box("仙度瑞拉", 910, 255, 995, 278),
            _mk_box("战力 5420", 910, 290, 1010, 312),
            _mk_box("彼得潘", 910, 370, 980, 393),
            _mk_box("战力 4810", 910, 405, 1010, 427),
        )
        import numpy as np

        cards = extract_hero_cards(np.asarray(img, dtype=np.uint8), vp, boxes)
        self.assertEqual(len(cards), 2)
        self.assertTrue(cards[0].is_deployed)
        self.assertEqual(cards[0].label, "仙度瑞拉")
        self.assertFalse(cards[1].is_deployed)
        self.assertEqual(cards[1].label, "彼得潘")

    def test_decompiled_crusade_catalog_and_hero_attributes(self) -> None:
        cat = load_crusade_catalog()
        self.assertEqual(len(cat.areas), 90)
        self.assertEqual(sum(a.stage_count for a in cat.areas), 537)
        self.assertEqual(cat.part2_min_unlock_lv, 40)
        self.assertGreaterEqual(len(cat.heroes), 295)

        area_1_1 = cat.find_area("第一部 1-1")
        self.assertIsNotNone(area_1_1)
        assert area_1_1 is not None
        self.assertEqual(area_1_1.stage_count, 3)

        area_2_6 = cat.find_area("2-6")
        self.assertIsNotNone(area_2_6)
        assert area_2_6 is not None
        self.assertEqual(area_2_6.stage_count, 6)
        self.assertEqual(area_2_6.star_chests, (6, 12, 18))

        matched_area, matched_stage = cat.match_screen_stage_to_area("2-6隐藏之力关卡6")
        self.assertIsNotNone(matched_area)
        assert matched_area is not None
        self.assertEqual((matched_area.code, matched_stage), ("2-6", 6))

        named_hero = cat.extract_named_hero_from_condition("队伍中有 仙度瑞拉")
        self.assertIsNotNone(named_hero)
        assert named_hero is not None
        self.assertEqual(named_hero.name, "仙度瑞拉")
        hero = cat.lookup_hero("彼得潘")
        self.assertIsNotNone(hero)
        assert hero is not None
        self.assertEqual(hero.element, "风")

        # BAAS-style chapter list & range spec parser
        q_range = cat.parse_area_spec("1-2..1-5")
        self.assertEqual([a.code for a in q_range], ["1-2", "1-3", "1-4", "1-5"])
        q_list = cat.parse_area_spec("第一部 1-4, 2-6")
        self.assertEqual([a.code for a in q_list], ["1-4", "2-6"])

    def test_ocr_replace_and_claimable_star_chest_red_dot_outside_red_lid(self) -> None:
        rules = load_crusade_rules()
        eng = OcrEngine(ocr_replace=rules.ocr_replace)
        self.assertEqual(eng._apply_ocr_replace("V.22"), "Lv.22")
        self.assertEqual(eng._apply_ocr_replace("Lv.22)"), "Lv.22")
        self.assertEqual(eng._apply_ocr_replace("%0"), "0%")

        import numpy as np

        # Locked Chest 3 has a red lid around (0.388, 0.831), while its RedDot anchor (0.410, 0.802) is grey
        img = Image.new("RGB", (1136, 640), (195, 195, 198))
        draw = ImageDraw.Draw(img)
        vp = Rect(0, 0, 1136, 640)
        map_ocr = (
            OcrBox("每日限量", 0.99, Rect(965, 110, 1055, 138), 0.89, 0.19, (0.85, 0.17, 0.93, 0.22)),
        )
        cx3, cy3 = int(0.388 * 1136), int(0.831 * 640)
        draw.rectangle([cx3 - 14, cy3 - 14, cx3 + 14, cy3 + 14], fill=(225, 42, 42))
        self.assertIsNone(
            extract_claimable_star_chest(
                np.asarray(img, dtype=np.uint8), vp, map_ocr, rules.star_chest_slots
            )
        )

        # Drawing the actual claimable RedDot at (0.410, 0.802) triggers Chest 3 click center!
        dx3, dy3 = int(0.410 * 1136), int(0.802 * 640)
        draw.ellipse([dx3 - 5, dy3 - 5, dx3 + 5, dy3 + 5], fill=(240, 35, 35))
        claim_px = extract_claimable_star_chest(
            np.asarray(img, dtype=np.uint8), vp, map_ocr, rules.star_chest_slots
        )
        self.assertIsNotNone(claim_px)
        assert claim_px is not None
        self.assertAlmostEqual(claim_px[0], cx3, delta=3)
        self.assertAlmostEqual(claim_px[1], cy3, delta=3)

    def test_claimable_star_chest_orange_gift_badge(self) -> None:
        """Live 2026-12-16: 5-2's 6★ and 12★ chests carried the orange gift badge (no red dot) and were
        never claimed. Badge centre (0.300, 0.811), RGB about (235, 140, 105)."""
        import numpy as np

        rules = load_crusade_rules()
        img = Image.new("RGB", (1136, 640), (195, 195, 198))
        draw = ImageDraw.Draw(img)
        vp = Rect(0, 0, 1136, 640)
        map_ocr = (OcrBox("每日限量", 0.99, Rect(965, 110, 1055, 138), 0.89, 0.19, (0.85, 0.17, 0.93, 0.22)),)
        cx3, cy3 = int(0.388 * 1136), int(0.831 * 640)
        draw.rectangle([cx3 - 14, cy3 - 14, cx3 + 14, cy3 + 14], fill=(225, 42, 42))  # Chest 3's red lid
        self.assertIsNone(extract_claimable_star_chest(np.asarray(img, dtype=np.uint8), vp, map_ocr, rules.star_chest_slots))
        bx, by = int(0.356 * 1136), int(0.811 * 640)
        draw.ellipse([bx - 8, by - 8, bx + 8, by + 8], fill=(235, 140, 105))
        claim_px = extract_claimable_star_chest(np.asarray(img, dtype=np.uint8), vp, map_ocr, rules.star_chest_slots)
        self.assertEqual(claim_px, (int(round(0.335 * 1136)), int(round(0.831 * 640))))

    def test_extract_story_skip_button_green_fast_forward_inside_five_white_rings(self) -> None:
        import numpy as np

        img = Image.new("RGB", (1136, 640), (38, 52, 68))
        draw = ImageDraw.Draw(img)
        vp = Rect(0, 0, 1136, 640)
        cy = 511  # norm_y = 0.798
        skip_cx = 1046  # norm_x = 0.921 (2nd from right)
        pitch = 55  # 0.0484 * 1136

        # Draw 5 white-ringed circular buttons (-3, -2, -1, 0, +1 around skip_cx)
        for k in (-3, -2, -1, 0, 1):
            bx = skip_cx + k * pitch
            draw.ellipse([bx - 13, cy - 13, bx + 13, cy + 13], fill=(248, 248, 248))
            draw.ellipse([bx - 9, cy - 9, bx + 9, cy + 9], fill=(165, 165, 165))
        # Draw green `⏩` inside button 0 (`skip_cx`)
        draw.polygon([(skip_cx - 6, cy - 6), (skip_cx - 6, cy + 6), (skip_cx + 1, cy)], fill=(85, 195, 95))
        draw.polygon([(skip_cx + 1, cy - 6), (skip_cx + 1, cy + 6), (skip_cx + 7, cy)], fill=(85, 195, 95))

        subtitle_only = (
            OcrBox("将那娇小的身躯挺起，加百列自鸣得意地等待着", 0.98, Rect(90, 560, 920, 595), 0.44, 0.90, (0.08, 0.87, 0.81, 0.93)),
        )
        hit = extract_story_skip_button(np.asarray(img, dtype=np.uint8), vp, subtitle_only)
        self.assertIsNotNone(hit)
        assert hit is not None
        self.assertAlmostEqual(hit[0], skip_cx, delta=4)
        self.assertAlmostEqual(hit[1], cy, delta=4)

        # Suppressed when confirmation modal (`确认` / `取消`) is already open over the story screen
        modal_ocr = (
            *subtitle_only,
            OcrBox("确认", 0.99, Rect(660, 370, 760, 405), 0.62, 0.60, (0.58, 0.58, 0.67, 0.63)),
        )
        self.assertIsNone(extract_story_skip_button(np.asarray(img, dtype=np.uint8), vp, modal_ocr))

    def test_victory_stars_dark_charcoal_hero_cards_chapter_tab_and_plus_grade_lookup(self) -> None:
        import numpy as np

        cat = load_crusade_catalog()
        h1 = cat.lookup_hero("仙度瑞拉+2")
        self.assertIsNotNone(h1)
        assert h1 is not None
        self.assertEqual(h1.name, "仙度瑞拉")
        self.assertEqual(h1.element, "光")
        h2 = cat.lookup_hero("Lv.26 米娅+3")
        self.assertIsNotNone(h2)

        # 1. `BattleResult_Main` victory star extraction (2 gold stars + 1 grey star, no `星等条件` header)
        vic_img = Image.new("RGB", (1136, 640), (235, 226, 218))
        v_draw = ImageDraw.Draw(vic_img)
        vp = Rect(0, 0, 1136, 640)
        # Star 1 & Star 2 lit gold at x in [605..635], Star 3 grey
        v_draw.rectangle([605, 132, 635, 156], fill=(248, 200, 48))
        v_draw.rectangle([605, 174, 635, 198], fill=(248, 200, 48))
        v_draw.rectangle([605, 216, 635, 240], fill=(145, 145, 148))
        vic_ocr = (
            OcrBox("获得经验", 0.99, Rect(80, 195, 160, 218), 0.11, 0.32, (0.07, 0.30, 0.14, 0.34)),
            OcrBox("关卡通关", 0.99, Rect(648, 134, 725, 154), 0.60, 0.22, (0.57, 0.21, 0.64, 0.24)),
            OcrBox("队伍中有水系英雄", 0.99, Rect(648, 176, 795, 196), 0.63, 0.29, (0.57, 0.27, 0.70, 0.31)),
            OcrBox("在60秒内通关", 0.99, Rect(648, 218, 765, 238), 0.62, 0.36, (0.57, 0.34, 0.67, 0.37)),
            OcrBox("获得道具", 0.99, Rect(650, 265, 725, 286), 0.60, 0.43, (0.57, 0.41, 0.64, 0.45)),
        )
        v_stars = extract_star_conditions(np.asarray(vic_img, dtype=np.uint8), vp, vic_ocr)
        self.assertEqual(len(v_stars), 3)
        self.assertEqual([s.achieved for s in v_stars], [True, True, False])

        # 2. Live dark-charcoal right hero panel (`rgb=(65, 58, 60)`): undeployed card MUST NOT false-positive!
        team_img = Image.new("RGB", (1136, 640), (65, 58, 60))
        t_draw = ImageDraw.Draw(team_img)
        # Row 1 (`y~160`): deployed - thick gold frame round the portrait + gold `✔` in the middle.
        t_draw.rectangle([795, 131, 859, 191], fill=(90, 70, 70))
        t_draw.rectangle([795, 131, 859, 191], outline=(245, 205, 60), width=6)
        t_draw.rectangle([814, 150, 840, 172], fill=(245, 205, 60))
        # Row 2 (`y~238`): undeployed golden-brown monster portrait (live 巨杉树魔: gold in the
        # middle of a dark picture, no gold frame) - the old rule took it for deployed.
        t_draw.rectangle([795, 208, 859, 268], fill=(70, 52, 40))
        t_draw.rectangle([812, 222, 842, 254], fill=(215, 172, 60))
        team_ocr = (
            OcrBox("战斗开始", 0.99, Rect(950, 560, 1080, 605), 0.89, 0.91, (0.83, 0.87, 0.95, 0.95)),
            OcrBox("亚瑟+2", 0.98, Rect(865, 138, 940, 160), 0.79, 0.23, (0.76, 0.21, 0.83, 0.25)),
            OcrBox("37980", 0.98, Rect(1025, 162, 1085, 180), 0.93, 0.27, (0.90, 0.25, 0.96, 0.28)),
            OcrBox("蓝胡子+1", 0.98, Rect(865, 216, 955, 238), 0.80, 0.35, (0.76, 0.33, 0.84, 0.37)),
            OcrBox("21500", 0.98, Rect(1025, 240, 1085, 258), 0.93, 0.39, (0.90, 0.37, 0.96, 0.40)),
        )
        cards = extract_hero_cards(np.asarray(team_img, dtype=np.uint8), vp, team_ocr)
        self.assertEqual(len(cards), 2)
        self.assertTrue(cards[0].is_deployed)
        self.assertFalse(cards[1].is_deployed)

        # 3. Coral-red active chapter tab `extract_selected_chapter_norm_y` on `< 讨伐`
        map_img = Image.new("RGB", (1136, 640), (210, 200, 190))
        m_draw = ImageDraw.Draw(map_img)
        m_draw.rectangle([45, 300, 72, 328], fill=(235, 95, 82))
        map_ocr = (
            OcrBox("每日限量", 0.99, Rect(965, 110, 1055, 138), 0.89, 0.19, (0.85, 0.17, 0.93, 0.22)),
        )
        sel_ny = extract_selected_chapter_norm_y(np.asarray(map_img, dtype=np.uint8), map_ocr)
        self.assertIsNotNone(sel_ny)
        assert sel_ny is not None
        self.assertAlmostEqual(sel_ny, 314.0 / 640.0, delta=0.015)


if __name__ == "__main__":
    unittest.main()


class CrusadeMapStarReadingTest(unittest.TestCase):
    """Colours measured on the live 5-1 map (2026-12-12): bar fill (255,243,148) on grey (128,127,123);
    earned book stars gold, missing ones dark brown, rows anchored on the 「x50」 reward label."""

    @staticmethod
    def _ob(txt: str, nx: float, ny: float) -> OcrBox:
        from cherrytale_auto.domain.models import Rect
        cx, cy = int(nx * 1136), int(ny * 640)
        return OcrBox(txt, 0.98, Rect(cx - 15, cy - 8, cx + 15, cy + 8), nx, ny,
                      (nx - 0.013, ny - 0.0125, nx + 0.013, ny + 0.0125))

    def _frame(self):
        import numpy as np
        from cherrytale_auto.vision.frame_utils import extract_area_star_fill, extract_book_stage_stars
        img = Image.new("RGB", (1136, 640), (236, 222, 200))
        d = ImageDraw.Draw(img)
        x0, x1 = int(0.250 * 1136), int(0.398 * 1136)
        split = x0 + int((x1 - x0) * 13 / 18)
        d.rectangle((x0, int(0.869 * 640), split, int(0.881 * 640)), fill=(255, 243, 148))
        d.rectangle((split + 1, int(0.869 * 640), x1, int(0.881 * 640)), fill=(128, 127, 123))
        boxes = [self._ob("每日限量", 0.889, 0.197), self._ob("通关奖励", 0.960, 0.197)]
        for ny, earned in ((0.372, 3), (0.484, 2), (0.595, 0)):
            boxes.append(self._ob("x50", 0.956, ny))
            for i, sx in enumerate((0.8135, 0.828, 0.8415)):
                cx, cy = int(sx * 1136), int((ny + 0.003) * 640)
                d.ellipse((cx - 6, cy - 6, cx + 6, cy + 6), fill=(250, 200, 60) if i < earned else (60, 45, 40))
        rgb = np.asarray(img, dtype=np.uint8)
        return extract_area_star_fill, extract_book_stage_stars, rgb, tuple(boxes)

    def test_bar_fill_and_book_rows(self) -> None:
        fill_fn, rows_fn, rgb, boxes = self._frame()
        self.assertAlmostEqual(fill_fn(rgb, boxes), 13 / 18, delta=0.02)
        self.assertEqual([n for _, n in rows_fn(rgb, boxes)], [3, 2, 0])

    def test_nothing_read_when_a_popup_covers_the_map(self) -> None:
        fill_fn, rows_fn, rgb, boxes = self._frame()
        boxes = boxes + (self._ob("战斗准备", 0.85, 0.79),)
        self.assertIsNone(fill_fn(rgb, boxes))
        self.assertEqual(rows_fn(rgb, boxes), ())
