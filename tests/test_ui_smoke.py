from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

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

            for gear_key in ("wakeup", "crusade", "chests", "guard", "post", "awards"):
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

            # Case A: Normal push + push_only -> clear_strategy is push_only, incomplete row auto-hides
            app.var_target_area.set("第一部 3-6")
            app.var_sweep_mode.set("推进当前 / 最新主线")
            app.var_clear_strategy.set("推图优先（过关就行）")
            app.var_incomplete_action.set("本轮跳过继续下一关")
            app.var_team_build_mode.set("玩家自选固定阵容")
            app.select_task_gear("crusade")
            self._qt_app.processEvents()
            cfg_push = app._parse_config(dry_run=True)
            self.assertTrue(cfg_push.dry_run)
            self.assertEqual(cfg_push.target_area_code, "第一部 3-6")
            self.assertFalse(cfg_push.sweep_from_start)
            self.assertEqual(cfg_push.clear_strategy, "push_only")
            self.assertEqual(cfg_push.incomplete_three_star_action, "skip_next")
            self.assertEqual(cfg_push.team_build_mode, "player_custom")

            # Case B: Sweep from start (从头补星) -> forces clear_strategy="three_star" (no push_only conflict!)
            app.var_sweep_mode.set("从头查漏补星（1-1 起）")
            cfg = app._parse_config(dry_run=True)
            self.assertTrue(cfg.sweep_from_start)
            self.assertEqual(cfg.clear_strategy, "three_star")
            self.assertTrue(cfg.claim_star_chests)
            self.assertTrue(cfg.enable_wakeup_nav)
            self.assertTrue(cfg.diamond_guard_enabled)
            self.assertEqual(cfg.stamina_policy, "stop")

            # Universal Stage Selector first_clear push_only also hides row_fc_incomplete
            sel = app.selector_panel
            sel.cb_fc_strategy.setCurrentText("推图优先（过关就行）")
            self.assertTrue(sel.row_fc_incomplete.isHidden())
            sel.cb_fc_strategy.setCurrentText("三星优先（达成全部三星条件）")
            self.assertFalse(sel.row_fc_incomplete.isHidden())

            # Report modal smoke test
            rep = ExecutionReport(headline_status="已完成", stop_reason_zh="全部任务执行完毕", elapsed_sec=65)
            rep.record_task("banquet_idle", status="completed", action="享用免费宴席", reward="120体力")
            dlg = ExecutionReportDialog(rep, tokens=app._tokens, parent=app)
            self.assertIn("120体力", dlg.text_view.toPlainText())
            dlg.close()
        finally:
            app.close()

    def test_user_settings_persistence_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            cfg_file = Path(tmp_dir) / "user_settings.local.json"

            app1 = CherryTaleAutoApp(auto_poll=False, settings_path=cfg_file)
            try:
                app1.apply_theme("light")
                app1.toggle_sidebar()
                app1.var_clear_strategy.set("推图优先（过关就行）")
                app1.var_target_area.set("第一部 4-6")
                app1.var_task_relic.set(True)
                app1.var_task_arena.set(False)
                app1.move_task_by_key("awards", -2)
                app1.daily_ui.var_banquet_diamond_invite.set(True)
                app1.daily_ui.var_mat_count.set(12)
                app1.daily_ui.var_win_toast.set(False)
                app1.daily_ui.var_aw_guild_team.set(False)

                # Add a stage to the Universal Stage Queue
                sel1 = app1.selector_panel
                sel1.var_search.set("火遗迹")
                sel1._on_search_typed()
                sel1.pick_search_hit_index(0)
                sel1.sp_df_count.setValue(8)
                sel1._add_current_to_queue()
            finally:
                app1.close()

            self.assertTrue(cfg_file.is_file())

            # Reopen a fresh app instance pointing to the same settings file
            app2 = CherryTaleAutoApp(auto_poll=False, settings_path=cfg_file)
            try:
                self.assertEqual(app2._tokens.name, "light")
                self.assertFalse(app2._sidebar_open)
                self.assertEqual(app2.var_target_area.get(), "第一部 4-6")
                self.assertTrue(app2.var_task_relic.get())
                self.assertFalse(app2.var_task_arena.get())
                self.assertTrue(app2.daily_ui.var_banquet_diamond_invite.get())
                self.assertEqual(app2.daily_ui.var_mat_count.get(), 12)
                self.assertFalse(app2.daily_ui.var_win_toast.get())
                self.assertFalse(app2.daily_ui.var_aw_guild_team.get())
                awards = app2.daily_ui.build_awards_config()
                self.assertFalse(awards.claim_guild_team_mining)
                self.assertTrue(awards.claim_guild_mining)

                cfg2 = app2._parse_config(dry_run=True)
                self.assertEqual(cfg2.clear_strategy, "push_only")
                self.assertEqual(len(cfg2.daily.universal_queue), 1)
                self.assertEqual(cfg2.daily.universal_queue[0].run_count, 8)
                self.assertIn("火之遗迹", cfg2.daily.universal_queue[0].area_name)
            finally:
                app2.close()


if __name__ == "__main__":
    unittest.main()
