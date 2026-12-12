from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
import zipfile
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from cherrytale_auto import app_paths
from cherrytale_auto.application import problem_bundle as pb

HOME = r"C:\Users\测试用户"


def _png(size: int) -> bytes:
    return b"\x89PNG\r\n\x1a\n" + os.urandom(size)  # random bytes: zip can't shrink them


class FakeData:
    """A data folder with five runs, their reports, scene screenshots and debug frames."""

    STARTS = ["20261210_090000", "20261211_100000", "20261212_110000", "20261212_120000", "20261212_130000"]

    def __init__(self, root: Path, *, png_size: int = 2000) -> None:
        self.root = root
        logs, reps, caps = root / "logs", root / "logs" / "reports", root / "local_captures"
        for d in (logs, reps, caps, root / "configs"):
            d.mkdir(parents=True, exist_ok=True)
        for i, s in enumerate(self.STARTS):
            (logs / f"run_{s}.log").write_text(f"[{s}] 开始 run {i}\n路径 {HOME}\\Desktop\n", encoding="utf-8")
            (logs / f"run_{s}.jsonl").write_text(json.dumps({"i": i, "p": HOME}, ensure_ascii=False) + "\n", encoding="utf-8")
            end = s[:-4] + "3000"  # 30 minutes later, same run
            (reps / f"report_{end}.md").write_text(f"# 战报 {i}\n", encoding="utf-8")
            for tag in ("stop_stuck_timeout", "tick_0001_lobby"):
                stem = f"{s[:-4]}2000_123_{tag}"
                (caps / f"{stem}_raw.png").write_bytes(_png(png_size))
                (caps / f"{stem}_annotated.png").write_bytes(_png(png_size))
                (caps / f"{stem}_ocr.json").write_text(json.dumps({"tag": tag, "home": HOME}, ensure_ascii=False), encoding="utf-8")
        (caps / "20261212_131500_001_safety_block_raw.png").write_bytes(_png(png_size))
        (caps / "20261212_131500_001_gui_manual_raw.png").write_bytes(_png(png_size))
        (root / "configs" / "user_settings.local.json").write_text('{"shell": {"theme": "dark"}}', encoding="utf-8")


INFO = {"app_version": "test", "packaged": False, "os": "Windows-11", "screens": [{"width": 1920, "height": 1080, "scale_percent": 150}],
        "game_windows": [{"title": "樱境物语", "kind": "chrome", "client_width": 1600, "client_height": 900, "minimized": False}],
        "data_dir": HOME + r"\CherryTaleAuto"}


class TestProblemBundle(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        env = mock.patch.dict(os.environ, {app_paths.DATA_DIR_ENV: str(self.tmp / "data")})
        env.start()
        self.addCleanup(env.stop)
        app_paths.reset_cache()
        self.addCleanup(app_paths.reset_cache)
        self.data = FakeData(self.tmp / "data")

    def _write(self, **kw):
        plan = kw.pop("plan", None) or pb.collect()
        out = self.tmp / "out" / "b.zip"
        res = pb.write_bundle(plan, out, system_info=INFO, home=HOME, now=datetime(2026, 12, 13, 1, 2, 3), **kw)
        return res, zipfile.ZipFile(out)

    def test_collect_takes_the_newest_runs_and_only_their_scene_screenshots(self) -> None:
        plan = pb.collect()
        self.assertEqual([r.label for r in plan.runs], ["20261212_130000", "20261212_120000", "20261212_110000"])
        newest = plan.runs[0]
        self.assertIsNone(newest.ended)
        self.assertEqual([p.name for p in newest.reports], ["report_20261212_133000.md"])
        names = [p.name for p in newest.images]
        self.assertIn("20261212_131500_001_safety_block_raw.png", names)
        self.assertTrue(all("tick_" not in n and "gui_manual" not in n for n in names), names)
        self.assertEqual(len(names), 4)  # stop scene raw/annotated/json + safety block
        self.assertEqual(plan.runs[1].ended, datetime(2026, 12, 12, 13, 0, 0))
        for run in plan.runs[1:]:  # an older run owns only what happened before the next run began
            self.assertEqual([p.name for p in run.reports], [f"report_{run.label[:-4]}3000.md"])
            self.assertEqual({p.name[:15] for p in run.images}, {run.label[:-4] + "2000"})
        self.assertEqual(plan.scene_count(), 4)
        self.assertEqual(len(pb.collect(runs=10).runs), 5)

    def test_zip_has_logs_reports_screens_settings_and_a_readme_without_the_home_path(self) -> None:
        res, zf = self._write(note="在讨伐地图卡住了")
        names = set(zf.namelist())
        for n in ("说明.txt", "system_info.json", "settings/user_settings.local.json",
                  "runs/20261212_130000/run_20261212_130000.log", "runs/20261212_130000/run_20261212_130000.jsonl",
                  "runs/20261212_130000/report_20261212_133000.md",
                  "runs/20261212_130000/screens/20261212_131500_001_safety_block_raw.png",
                  "runs/20261212_110000/screens/20261212_112000_123_stop_stuck_timeout_ocr.json"):
            self.assertIn(n, names)
        self.assertFalse(any("tick_" in n for n in names))
        self.assertFalse(any("20261211" in n for n in names))  # only 3 runs
        self.assertEqual(res.runs, 3)
        self.assertEqual(res.images_dropped, 0)
        for n in names:
            if n.endswith((".log", ".jsonl", ".md", ".json", ".txt")):
                text = zf.read(n).decode("utf-8")
                self.assertNotIn("测试用户", text, n)
        readme = zf.read("说明.txt").decode("utf-8")
        self.assertIn("在讨伐地图卡住了", readme)
        self.assertIn("1920×1080，缩放 150%", readme)
        self.assertIn("樱境物语", readme)
        self.assertIn("%USERPROFILE%", zf.read("runs/20261212_130000/run_20261212_130000.log").decode("utf-8"))

    def test_unchecking_screenshots_leaves_every_image_out(self) -> None:
        res, zf = self._write(include_images=False)
        self.assertFalse(any(n.endswith(".png") or "/screens/" in n for n in zf.namelist()))
        self.assertEqual(res.images_in, 0)
        self.assertIn("不带截图", zf.read("说明.txt").decode("utf-8"))

    def test_size_cap_drops_the_oldest_screenshots_first(self) -> None:
        shutil.rmtree(self.tmp / "data")
        self.data = FakeData(self.tmp / "data", png_size=400_000)
        res, zf = self._write(cap_bytes=2_600_000)
        self.assertLessEqual(res.size, 2_600_000)
        shots = [n for n in zf.namelist() if n.endswith(".png")]
        self.assertTrue(any("20261212_130000" in n for n in shots), shots)  # newest kept
        self.assertFalse(any("20261212_110000" in n for n in shots), shots)  # oldest dropped
        self.assertGreater(res.images_dropped, 0)
        # a scene is kept or dropped whole
        for stem in {n.rsplit("_", 1)[0] for n in shots}:
            self.assertEqual(sum(1 for n in shots if n.startswith(stem)), 1 if "safety" in stem else 2)
        self.assertIn("最旧的", zf.read("说明.txt").decode("utf-8"))

    def test_no_runs_yet_still_gives_settings_and_facts(self) -> None:
        shutil.rmtree(self.tmp / "data" / "logs")
        res, zf = self._write()
        self.assertEqual(res.runs, 0)
        self.assertEqual(sorted(zf.namelist()), ["settings/user_settings.local.json", "system_info.json", "说明.txt"])
        self.assertIn("还没有运行记录", zf.read("说明.txt").decode("utf-8"))

    def test_huge_log_keeps_its_tail(self) -> None:
        big = self.tmp / "data" / "logs" / "run_20261212_130000.jsonl"
        big.write_bytes(b"x" * (pb.MAX_TEXT_BYTES + 1000) + b"\nLAST LINE\n")
        _, zf = self._write()
        data = zf.read("runs/20261212_130000/run_20261212_130000.jsonl")
        self.assertLess(len(data), pb.MAX_TEXT_BYTES + 200)
        self.assertTrue(data.endswith(b"LAST LINE\n"))

    def test_system_info_survives_failing_probes(self) -> None:
        win = SimpleNamespace(title="樱境物语", kind="chrome", process_name="chrome.exe", client_width=1600, client_height=900,
                              rect=SimpleNamespace(width=1616, height=1000), is_minimized=True, is_dedicated_game_chrome=True)

        def boom() -> list[dict[str, int]]:
            raise OSError("no monitor api")

        private = SimpleNamespace(**{**vars(win), "title": "我的网银 - Google Chrome", "is_dedicated_game_chrome": False})
        info = pb.gather_system_info(list_windows=lambda: [private, win], screens=boom)
        self.assertEqual(len(info["game_windows"]), 1)
        self.assertNotIn("网银", json.dumps(info, ensure_ascii=False))
        self.assertEqual(info["other_windows_not_recorded"], 1)
        self.assertEqual(info["game_windows"][0]["client_width"], 1600)
        self.assertTrue(info["game_windows"][0]["minimized"])
        self.assertIn("screens_error", info)
        self.assertEqual(info["data_dir"], str(self.tmp / "data"))

    def test_real_export_writes_into_the_data_folder(self) -> None:
        res = pb.export_problem_bundle(note="自检")
        self.assertEqual(res.path.parent, self.tmp / "data" / "问题包")
        with zipfile.ZipFile(res.path) as zf:
            info = json.loads(zf.read("system_info.json"))
        self.assertIn("screens", info)  # real monitor query ran (read-only)
        self.assertTrue(info["screens"] and info["screens"][0]["width"] > 0, info)
        self.assertIn("game_windows", info)
        self.assertFalse(res.path.with_suffix(".part").exists())


if __name__ == "__main__":
    unittest.main()
