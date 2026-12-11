from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from cherrytale_auto.domain.daily_models import ExecutionReport
from cherrytale_auto.ui.app import CherryTaleAutoApp
from cherrytale_auto.ui.report_dialog import ExecutionReportDialog


class TestCodexGuiSmoke(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._qt_app = QApplication.instance() or QApplication([])

    def test_codex_shell_routes_theme_and_task_editors(self) -> None:
        app = CherryTaleAutoApp(auto_poll=False)
        try:
            for route_key in ("home", "scheduler", "selector", "inspector", "settings", "catalog", "toolbox", "queue"):
                app.switch_tab(route_key)
                self._qt_app.processEvents()

            for gear_key in ("wakeup", "crusade", "chests", "guard", "post"):
                app.select_task_gear(gear_key)
                self._qt_app.processEvents()

            # Sidebar collapse & expand + preset switching + theme switching
            app.toggle_sidebar()
            self.assertFalse(app._sidebar_open)
            app.toggle_sidebar()
            self.assertTrue(app._sidebar_open)

            app.apply_preset("crusade_only")
            app.apply_preset("daily_all")
            app.apply_theme("light")
            self.assertEqual(app._tokens.name, "light")
            app.apply_theme("dark")
            self.assertEqual(app._tokens.name, "dark")

            app.var_target_area.set("第一部 3-6")
            app.var_sweep_mode.set("sweep (从头查漏补星 1-1起)")
            app.var_clear_strategy.set("push_only (推图优先：过关就行)")
            app.var_incomplete_action.set("skip_next (本轮跳过找下一关)")
            app.var_team_build_mode.set("player_custom (玩家自选固定阵容)")
            cfg = app._parse_config(dry_run=True)
            self.assertTrue(cfg.dry_run)
            self.assertEqual(cfg.target_area_code, "第一部 3-6")
            self.assertTrue(cfg.sweep_from_start)
            self.assertEqual(cfg.clear_strategy, "push_only")
            self.assertEqual(cfg.incomplete_three_star_action, "skip_next")
            self.assertEqual(cfg.team_build_mode, "player_custom")
            self.assertTrue(cfg.claim_star_chests)
            self.assertTrue(cfg.enable_wakeup_nav)
            self.assertTrue(cfg.diamond_guard_enabled)
            self.assertEqual(cfg.stamina_policy, "stop")

            # Report modal smoke test
            rep = ExecutionReport(headline_status="已完成", stop_reason_zh="全部任务执行完毕", elapsed_sec=65)
            rep.record_task("banquet_idle", status="completed", action="享用免费宴席", reward="120体力")
            dlg = ExecutionReportDialog(rep, tokens=app._tokens, parent=app)
            self.assertIn("120体力", dlg.text_view.toPlainText())
            dlg.close()
        finally:
            app.close()


if __name__ == "__main__":
    unittest.main()
