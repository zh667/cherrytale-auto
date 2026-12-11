from __future__ import annotations

import tkinter as tk
import unittest

from cherrytale_auto.ui.app import CherryTaleAutoApp


class TestMaaGuiSmoke(unittest.TestCase):
    def test_maa_four_tabs_and_task_gear_switching(self) -> None:
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"Tk display unavailable: {exc}")
            return

        root.withdraw()
        try:
            app = CherryTaleAutoApp(root, auto_poll=False)
            root.update_idletasks()

            for tab_key in ("catalog", "toolbox", "settings", "queue"):
                app.switch_tab(tab_key)
                root.update_idletasks()

            for gear_key in ("wakeup", "crusade", "chests", "guard", "post"):
                app.select_task_gear(gear_key)
                root.update_idletasks()

            app._switch_sub_tab("advanced")
            app._switch_sub_tab("basic")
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
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
