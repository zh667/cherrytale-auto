from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from cherrytale_auto import app_paths
from cherrytale_auto.adapters import chrome_launcher as cl
from cherrytale_auto.application import game_window as gw


def _win(title: str, *, dedicated: bool = True, minimized: bool = False) -> SimpleNamespace:
    return SimpleNamespace(title=title, is_dedicated_game_chrome=dedicated, is_minimized=minimized)


class TestChromeLauncher(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_candidates_registry_first_then_usual_places_without_duplicates(self) -> None:
        reg = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
        env = {"ProgramFiles": r"C:\Program Files", "ProgramFiles(x86)": r"C:\Program Files (x86)", "LOCALAPPDATA": r"C:\Users\u\AppData\Local"}
        got = cl.chrome_candidates(env, registry=lambda: [reg])
        self.assertEqual(got[0], reg)
        self.assertEqual(len(got), 3)  # registry path == ProgramFiles path, counted once
        self.assertEqual(got[-1], Path(r"C:\Users\u\AppData\Local\Google\Chrome\Application\chrome.exe"))

    def test_find_chrome_explicit_then_first_installed(self) -> None:
        exe = self.tmp / "my chrome" / "chrome.exe"
        exe.parent.mkdir()
        exe.write_bytes(b"")
        self.assertEqual(cl.find_chrome(f'"{exe}"'), exe)
        self.assertIsNone(cl.find_chrome(str(self.tmp / "nope.exe")))  # a wrong explicit path is not silently replaced
        self.assertEqual(cl.find_chrome("", candidates=[self.tmp / "missing.exe", exe]), exe)
        self.assertIsNone(cl.find_chrome("", candidates=[self.tmp / "missing.exe"]))

    def test_command_carries_profile_flag_and_url(self) -> None:
        cmd = cl.build_command(Path("C:/c/chrome.exe"), Path("D:/中文 资料/GameChrome"), "https://x/game.html?id=27")
        self.assertIn(f"--user-data-dir={Path('D:/中文 资料/GameChrome')}", cmd)
        self.assertIn(cl.BACKGROUND_FLAG, cmd)  # the window finder recognises the dedicated window by it
        self.assertEqual(cmd[-1], "https://x/game.html?id=27")


class TestOpenGameWindow(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        env = mock.patch.dict(os.environ, {app_paths.DATA_DIR_ENV: str(self.tmp / "data")})
        env.start()
        self.addCleanup(env.stop)
        app_paths.reset_cache()
        self.addCleanup(app_paths.reset_cache)
        self.started: list[list[str]] = []
        self.chrome = Path("C:/Chrome/chrome.exe")

    def _open(self, windows, **kw):
        kw.setdefault("find", lambda explicit: self.chrome)
        return gw.open_game_window(list_windows=lambda: windows, start=lambda cmd: self.started.append(cmd) or 4321, **kw)

    def test_game_already_open_is_not_opened_twice(self) -> None:
        res = self._open([_win("樱境物语 | EROLABS - Google Chrome")])
        self.assertEqual(res.status, "already_open")
        self.assertEqual(self.started, [])
        res = self._open([_win("樱境物语 - Google Chrome", minimized=True)])
        self.assertIn("最小化", res.message)

    def test_other_game_or_normal_browser_does_not_count(self) -> None:
        res = self._open([_win("黑色基因 | EROLABS - Google Chrome"), _win("樱境物语吧-百度贴吧", dedicated=False)])
        self.assertEqual(res.status, "launched")
        self.assertEqual(len(self.started), 1)

    def test_launch_uses_default_profile_and_page(self) -> None:
        res = self._open([])
        self.assertEqual(res.status, "launched")
        self.assertEqual(res.pid, 4321)
        cmd = self.started[0]
        self.assertEqual(cmd[0], str(self.chrome))
        self.assertIn(f"--user-data-dir={self.tmp / 'data' / 'GameChrome'}", cmd)
        self.assertEqual(cmd[-1], cl.DEFAULT_GAME_URL)

    def test_user_choices_are_used(self) -> None:
        self._open([], profile_dir=r'"D:\GameChrome"', url="https://example.invalid/p")
        self.assertIn(rf"--user-data-dir={Path('D:/GameChrome')}", self.started[0])
        self.assertEqual(self.started[0][-1], "https://example.invalid/p")

    def test_missing_chrome_explains_what_to_do(self) -> None:
        res = self._open([], find=lambda explicit: None)
        self.assertEqual(res.status, "no_chrome")
        self.assertIn("Chrome 程序", res.message)
        res = self._open([], find=lambda explicit: None, chrome_path=r"E:\nope\chrome.exe")
        self.assertIn(r"E:\nope\chrome.exe", res.message)
        self.assertEqual(self.started, [])

    def test_start_failure_is_reported(self) -> None:
        def boom(cmd):
            raise OSError("拒绝访问")

        res = gw.open_game_window(list_windows=lambda: [], find=lambda e: self.chrome, start=boom)
        self.assertEqual(res.status, "failed")
        self.assertIn("拒绝访问", res.message)


if __name__ == "__main__":
    unittest.main()
