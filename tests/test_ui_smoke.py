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
            cfg = app._parse_config(dry_run=True)
            self.assertTrue(cfg.dry_run)
            self.assertEqual(cfg.target_area_code, "第一部 3-6")
            self.assertTrue(cfg.claim_star_chests)
            self.assertTrue(cfg.enable_wakeup_nav)
            self.assertTrue(cfg.diamond_guard_enabled)
            self.assertEqual(cfg.stamina_policy, "stop")
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
