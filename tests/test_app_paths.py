from __future__ import annotations

import ast
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cherrytale_auto import app_paths

REPO = Path(__file__).resolve().parents[1]


class TestAppPaths(unittest.TestCase):
    def setUp(self) -> None:
        self._env = mock.patch.dict(os.environ, {}, clear=False)
        self._env.start()
        os.environ.pop(app_paths.DATA_DIR_ENV, None)
        app_paths.reset_cache()
        self.addCleanup(self._env.stop)
        self.addCleanup(app_paths.reset_cache)
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def _packaged(self, folder: Path):
        folder.mkdir(parents=True, exist_ok=True)
        exe = folder / "樱境物语自动化.exe"
        exe.write_bytes(b"")
        return mock.patch.multiple(sys, frozen=True, executable=str(exe), create=True)

    def test_from_source_nothing_moves(self) -> None:
        self.assertFalse(app_paths.is_packaged())
        self.assertEqual(app_paths.install_dir(), REPO)
        self.assertEqual(app_paths.configs_dir(), REPO / "configs")
        self.assertEqual(app_paths.data_dir(), REPO)
        self.assertFalse(app_paths.data_dir_is_fallback())
        self.assertEqual(app_paths.logs_dir(), REPO / "logs")
        self.assertEqual(app_paths.captures_dir(), REPO / "local_captures")
        self.assertEqual(app_paths.user_settings_path(), REPO / "configs" / "user_settings.local.json")

    def test_packaged_keeps_everything_next_to_the_exe(self) -> None:
        app = self.tmp / "解压 到 这里" / "樱境物语自动化"
        shutil.copytree(REPO / "configs", app / "configs", ignore=shutil.ignore_patterns("*.local.json"))
        with self._packaged(app):
            self.assertTrue(app_paths.is_packaged())
            self.assertEqual(app_paths.install_dir(), app)
            self.assertEqual(app_paths.configs_dir(), app / "configs")
            self.assertEqual(app_paths.data_dir(), app)
            self.assertEqual(app_paths.user_settings_path(), app / "configs" / "user_settings.local.json")
            # the shipped rule files are found through the new location
            from cherrytale_auto.domain import load_crusade_rules
            from cherrytale_auto.domain.config_loader import default_config_path

            self.assertEqual(default_config_path(), app / "configs" / "crusade_zhcn.json")
            self.assertTrue(load_crusade_rules().victory_phrases)
            from cherrytale_auto.domain.catalog import _default_configs_dir as crusade_dir
            from cherrytale_auto.domain.universal_catalog import _default_configs_dir as universal_dir

            self.assertEqual(crusade_dir(), app / "configs")
            self.assertEqual(universal_dir(), app / "configs")

    def test_unwritable_program_folder_falls_back_to_local_appdata(self) -> None:
        app = self.tmp / "Program Files" / "CherryTale"
        local = self.tmp / "LocalAppData"
        os.environ["LOCALAPPDATA"] = str(local)
        real = app_paths.is_writable_dir
        with self._packaged(app), mock.patch.object(app_paths, "is_writable_dir", side_effect=lambda p: p != app and real(p)):
            self.assertEqual(app_paths.data_dir(), local / "CherryTaleAuto")
            self.assertTrue(app_paths.data_dir_is_fallback())
            self.assertEqual(app_paths.logs_dir(), local / "CherryTaleAuto" / "logs")
            self.assertEqual(app_paths.configs_dir(), app / "configs")  # rule files still shipped with the exe

    def test_override_and_storage_use_the_data_folder(self) -> None:
        os.environ[app_paths.DATA_DIR_ENV] = str(self.tmp / "data")
        from cherrytale_auto.adapters.storage import RunStorage

        st = RunStorage()
        self.assertEqual(st.logs_dir, self.tmp / "data" / "logs")
        self.assertTrue(st.captures_dir.is_dir())
        from cherrytale_auto.ui.preferences import default_user_settings_path

        self.assertEqual(default_user_settings_path(), self.tmp / "data" / "configs" / "user_settings.local.json")

    def test_is_writable_dir_really_writes(self) -> None:
        self.assertTrue(app_paths.is_writable_dir(self.tmp / "new"))
        blocker = self.tmp / "file"
        blocker.write_text("x")
        self.assertFalse(app_paths.is_writable_dir(blocker / "sub"))  # parent is a file

    @unittest.skipUnless(os.name == "nt", "Windows folder permissions")
    def test_folder_without_write_permission_is_detected_quickly(self) -> None:
        import subprocess
        import time

        ro = self.tmp / "只读 文件夹"
        ro.mkdir()
        user = os.environ.get("USERNAME", "")
        subprocess.run(["icacls", str(ro), "/deny", f"{user}:(OI)(CI)(WD,AD)"], check=True, capture_output=True)
        try:
            t0 = time.perf_counter()
            self.assertFalse(app_paths.is_writable_dir(ro))
            self.assertLess(time.perf_counter() - t0, 2.0)
        finally:
            subprocess.run(["icacls", str(ro), "/reset", "/T", "/Q"], capture_output=True)
        self.assertEqual(list(ro.iterdir()), [])
        self.assertTrue(app_paths.is_writable_dir(ro))
        self.assertEqual(list(ro.iterdir()), [])  # the probe file is removed again

    def test_module_uses_only_the_standard_library(self) -> None:
        tree = ast.parse(Path(app_paths.__file__).read_text(encoding="utf-8"))
        mods = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        mods |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
        self.assertEqual(sorted(m for m in mods if m not in sys.stdlib_module_names and m != "__future__"), [])


if __name__ == "__main__":
    unittest.main()
