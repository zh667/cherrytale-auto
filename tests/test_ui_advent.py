"""降临 · 期间活动 in the window: the task card, its settings, and the 活动 page (user design 2026-12-16)."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication
from qfluentwidgets import ComboBox, PushButton, SwitchButton

from cherrytale_auto.ui.app import CherryTaleAutoApp
from cherrytale_auto.ui.pages import _event_time_left

from test_ui_smoke import _dispose

SEEN = [
    {"title": "四周年纪念塔（初级）", "done": 9, "total": 9, "time_left": "27d21:54", "stars_event": False,
     "status": "已全部通关", "seen_at": "2026-12-16 11:20"},
    {"title": "四周年纪念塔（地狱级）", "done": 0, "total": 9, "lock_level": 50, "status": "需要 Lv.50 才能打",
     "seen_at": "2026-12-16 11:21"},
    {"title": "神之焰", "done": 1, "total": 9, "stars_event": True, "seen_at": "2026-12-16 11:22"},
]


class AdventUiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._qt = QApplication.instance() or QApplication([])

    def _new(self, path: Path | None = None) -> CherryTaleAutoApp:
        app = CherryTaleAutoApp(auto_poll=False, settings_path=path, persist_settings=path is not None)
        self.addCleanup(_dispose, app)
        return app

    def _page(self, app: CherryTaleAutoApp):
        page = app.events_page
        page._load_seen = lambda: [dict(e) for e in SEEN]
        page.refresh()
        return page

    def test_task_is_listed_and_on_by_default(self) -> None:
        app = self._new()
        order = app._task_order
        self.assertEqual(order.index("advent_events"), order.index("relic") + 1)
        self.assertTrue(app.task_panel.cards["advent_events"].check.isChecked())
        self.assertIn("advent_events", app._build_daily_config().enabled_tasks)

    def test_settings_card_reaches_the_run_config(self) -> None:
        app = self._new()
        app.select_task("advent_events")
        host = app.home_page.settings_col.host
        strat = next(c for c in host.findChildren(ComboBox) if c.currentText().startswith("跟主线"))
        self.assertEqual(app._parse_config(dry_run=True).daily.advent.strategy, "follow_crusade")
        strat.setCurrentIndex(2)
        self.assertEqual(app._parse_config(dry_run=True).daily.advent.strategy, "three_star")
        new_on = host.findChildren(SwitchButton)[-1]
        new_on.setChecked(False)
        self.assertFalse(app._parse_config(dry_run=True).daily.advent.new_events_enabled)
        btn = next(b for b in host.findChildren(PushButton) if "活动页" in b.text())
        btn.click()
        self.assertIs(app.stackedWidget.currentWidget(), app.events_page)

    def test_summary_follows_the_crusade_strategy(self) -> None:
        app = self._new()
        app.var_clear_strategy.set("推图优先（过关就行）")
        self.assertIn("跟主线：推图优先", app.daily_ui.summary_for("advent_events", app)[0])
        app.var_clear_strategy.set("三星优先（达成全部条件）")
        self.assertIn("跟主线：三星优先", app.daily_ui.summary_for("advent_events", app)[0])

    def test_events_page_lists_the_runs_events_with_their_own_choices(self) -> None:
        app = self._new()
        page = self._page(app)
        self.assertEqual(page.table.rowCount(), 3)
        self.assertEqual(page.table.item(0, 0).text(), "四周年纪念塔（初级）")
        self.assertEqual(page.table.item(1, 3).text(), "需要 Lv.50 才能打")
        self.assertIn("有星级", page.table.item(2, 1).text())
        self.assertIn("2026-12-16 11:22", page.info.text())
        # Switch 神之焰 off and set 初级 to 三星: the next run gets both.
        page.table.cellWidget(2, 4).findChild(SwitchButton).setChecked(False)
        page.table.cellWidget(0, 5).findChild(ComboBox).setCurrentIndex(2)
        adv = app._parse_config(dry_run=True).daily.advent
        self.assertFalse(adv.pref_for("神之焰").enabled)
        self.assertEqual(adv.pref_for("四周年纪念塔(初级)").strategy, "three_star")  # OCR's other brackets
        self.assertTrue(adv.pref_for("四周年纪念塔（高级）").enabled)  # not listed yet: new events play
        page.refresh()
        self.assertFalse(page.table.cellWidget(2, 4).findChild(SwitchButton).isChecked())

    def test_events_page_before_any_scan(self) -> None:
        app = self._new()
        page = app.events_page
        page._load_seen = list
        page.refresh()
        self.assertTrue(page.table.isHidden())
        self.assertFalse(page.empty.isHidden())
        app.switch_tab("events")
        self.assertIs(app.stackedWidget.currentWidget(), page)

    def test_choices_survive_a_restart(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "user_settings.local.json"
            app1 = CherryTaleAutoApp(auto_poll=False, settings_path=path)
            try:
                app1.daily_ui.set_advent_pref("神之焰", enabled=False)
                app1.daily_ui.set_advent_pref("四周年纪念塔（初级）", strategy="push_only")
                app1.daily_ui.var_adv_max_defeats.set(4)
                app1.daily_ui.var_adv_strategy.set("三星优先（有星级的关补满三星）")
            finally:
                _dispose(app1)
            app2 = self._new(path)
            adv = app2._parse_config(dry_run=True).daily.advent
            self.assertFalse(adv.pref_for("神之焰").enabled)
            self.assertEqual(adv.pref_for("四周年纪念塔（初级）").strategy, "push_only")
            self.assertEqual((adv.max_defeats, adv.strategy), (4, "three_star"))

    def test_settings_saved_before_this_task_existed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "user_settings.local.json"
            order = ["wakeup", "banquet_idle", "material", "relic", "arena", "crusade", "universal_stages", "awards", "chests"]
            path.write_text(json.dumps({"scheduler": {"task_order": order}}), encoding="utf-8")
            app = self._new(path)
            self.assertEqual(app._task_order[3:6], ["relic", "advent_events", "arena"])  # before 奖励领取
            self.assertTrue(app.var_task_advent.get())

    def test_time_left_counts_on_from_when_it_was_read(self) -> None:
        ev = {"time_left": "27d21:54", "seen_at": "2026-12-16 11:20"}
        self.assertEqual(_event_time_left(ev, now=datetime(2026, 12, 17, 11, 20)), "26 天 21 小时（01-13 09:14）")
        self.assertEqual(_event_time_left(ev, now=datetime(2027, 1, 14)), "已结束")
        self.assertEqual(_event_time_left({"seen_at": "2026-12-16 11:20"}), "—")


if __name__ == "__main__":
    unittest.main()


class ArenaTeamUiTest(unittest.TestCase):
    """竞技场 · 天命对决 出战阵容 (2026-12-17): a combo in the 竞技 card, saved with the other settings."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._qt = QApplication.instance() or QApplication([])

    def test_combo_reaches_the_run_config_and_is_saved(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "s.json"
            app = CherryTaleAutoApp(auto_poll=False, settings_path=path, persist_settings=True)
            self.addCleanup(_dispose, app)
            app.select_task("arena")
            self.assertEqual(app._parse_config(dry_run=True).daily.arena.pvp_team_mode, "auto_power")
            host = app.home_page.settings_col.host
            combos = [c for c in host.findChildren(ComboBox) if c.currentText().startswith("一键组队")]
            self.assertEqual(len(combos), 2)  # 炼成阵 and 竞技场 · 天命对决
            combos[1].setCurrentIndex(1)
            self.assertEqual(app._parse_config(dry_run=True).daily.arena.pvp_team_mode, "player_custom")
            self.assertEqual(app._parse_config(dry_run=True).daily.arena.yimo_team_mode, "auto_power")
            app.save_preferences_now()
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertIn("自选", json.dumps(saved, ensure_ascii=False).split('"pvp_team"')[1][:40])

