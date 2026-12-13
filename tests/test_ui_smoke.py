from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication, QWidget
from qfluentwidgets import CheckBox, ComboBox, DoubleSpinBox, LineEdit, PillPushButton, SpinBox, SwitchButton, isDarkTheme

from cherrytale_auto.domain.daily_models import ExecutionReport
from cherrytale_auto.ui.app import TASK_TITLES, CherryTaleAutoApp
from cherrytale_auto.ui.daily_task_panels import ValueBox
from cherrytale_auto.ui.preferences import DEFAULT_PRESET_TASKS
from cherrytale_auto.ui.report_dialog import ExecutionReportDialog

# Values the window keeps but no control edits (kept as they were before the rebuild).
UNBOUND = {
    "var_guard_locked",  # shown as a locked switch, never changes
    "var_window_choice",  # filled from the live window list
    "var_max_stages",
    "var_skip_story",
    "var_skip_battle_anim",
    "var_yimo_boxes",
    "var_claim_top_pvp_orb",
}


def _boxes(app: CherryTaleAutoApp) -> dict[str, ValueBox]:
    out: dict[str, ValueBox] = {}
    for owner, prefix in ((app, "app."), (app.daily_ui, "daily.")):
        for name, val in vars(owner).items():
            if isinstance(val, ValueBox):
                out[prefix + name] = val
    for name, box in app.daily_ui.material_vars.items():
        out[f"daily.material:{name}"] = box
    for name, box in app.daily_ui.relic_elem_vars.items():
        out[f"daily.relic_elem:{name}"] = box
    for name, box in app.daily_ui.tower_vars.items():
        out[f"daily.tower:{name}"] = box
    return out


def _snapshot(app: CherryTaleAutoApp) -> dict[str, object]:
    return {k: b.get() for k, b in _boxes(app).items()}


def _poke(widget) -> bool:
    """Change a control the way a user would. Returns False when it cannot be changed."""
    if not widget.isEnabled():
        return False
    if isinstance(widget, SwitchButton):
        widget.setChecked(not widget.isChecked())
    elif isinstance(widget, ComboBox):
        if widget.count() < 2:
            return False
        widget.setCurrentIndex((widget.currentIndex() + 1) % widget.count())
    elif isinstance(widget, DoubleSpinBox | SpinBox):
        widget.setValue(widget.value() - widget.singleStep() if widget.value() >= widget.maximum() else widget.value() + widget.singleStep())
    elif isinstance(widget, PillPushButton | CheckBox):
        widget.click()
    elif isinstance(widget, LineEdit):
        widget.setText(widget.text() + "1")
        widget.editingFinished.emit()
    else:
        return False
    return True


def _label(widget) -> str:
    text = getattr(widget, "text", "")
    text = text() if callable(text) else text
    row = widget.parentWidget()
    title = getattr(row, "titleLabel", None)
    return f"{title.text() if title is not None else ''} {text}".strip()


def _dispose(app: CherryTaleAutoApp) -> None:
    """Close and really delete a window. Without an event loop deleteLater() never runs, and the
    leftover widgets make every later theme switch restyle them all."""
    try:
        app.close()
        app.deleteLater()
    except RuntimeError:
        return
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


CONTROL_TYPES = (CheckBox, SwitchButton, ComboBox, SpinBox, DoubleSpinBox, PillPushButton, LineEdit)


class TestFluentWindow(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._qt = QApplication.instance() or QApplication([])

    def _new(self, path: Path | None = None) -> CherryTaleAutoApp:
        app = CherryTaleAutoApp(auto_poll=False, settings_path=path, persist_settings=path is not None)
        self.addCleanup(_dispose, app)
        return app

    def test_routes_and_task_pages_build(self) -> None:
        app = self._new()
        for key, page in (
            ("home", app.home_page),
            ("scheduler", app.home_page),
            ("selector", app.queue_page),
            ("queue", app.queue_page),
            ("report", app.report_page),
            ("inspector", app.tools_page),
            ("catalog", app.tools_page),
            ("heroes", app.tools_page),
            ("settings", app.settings_page),
        ):
            app.switch_tab(key)
            self.assertIs(app.stackedWidget.currentWidget(), page, key)
        app.switch_tab("catalog")
        self.assertEqual(app.tools_page.pivot.currentRouteKey(), "areas")
        for key in TASK_TITLES:
            app.select_task_gear(key)
            self._qt.processEvents()
            self.assertEqual(app.home_page.settings_col.key, key)
            self.assertEqual(app.home_page.settings_col.lbl_title.text(), TASK_TITLES[key])
        app.select_task_gear("post")  # old route name: must not crash
        app.apply_theme("dark")
        self.assertTrue(isDarkTheme())
        self.assertEqual(app._tokens.name, "dark")
        app.apply_theme("light")
        self.assertFalse(isDarkTheme())
        self.assertEqual(app.settings_page.cb_theme.currentText(), "白色")

    def _poke_every_control(self, app: CherryTaleAutoApp) -> tuple[set[str], list[str]]:
        """Change every settings control once, like a user. Returns (settings changed, dead controls)."""
        covered: set[str] = set()
        dead: list[str] = []
        pages = [(key, lambda k=key: (app.select_task(k), app.home_page.settings_col.host)[1]) for key in TASK_TITLES]
        pages.append(("settings", lambda: app.settings_page))
        pages.append(("tasks", lambda: app.task_panel))
        # Two passes: some controls are greyed out until another one changes (e.g. the crusade
        # strategy is fixed to 三星 while sweeping from 1-1).
        for key, get_host in pages + pages:
            host = get_host()
            self._qt.processEvents()
            for w in [c for c in host.findChildren(QWidget) if isinstance(c, CONTROL_TYPES)]:
                if key == "settings" and w in (app.settings_page.cb_window, app.settings_page.cb_theme):
                    continue  # window list comes from live windows; theme has its own test
                before = _snapshot(app)
                if not _poke(w):
                    continue
                self._qt.processEvents()
                changed = {k for k, v in _snapshot(app).items() if before.get(k) != v}
                if not changed:
                    dead.append(f"{key}: {type(w).__name__} {_label(w)}")
                covered |= changed
        return covered, dead

    def test_every_control_is_bound_to_a_setting(self) -> None:
        app = self._new()
        covered, dead = self._poke_every_control(app)
        self.assertEqual(dead, [], "controls that change no setting")
        everything = {k for k in _boxes(app)}
        missing = sorted(k for k in everything - covered if k.split(".", 1)[1] not in UNBOUND)
        self.assertEqual(missing, [], "settings no control edits")

    def test_every_setting_survives_a_restart(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "user_settings.local.json"
            app1 = CherryTaleAutoApp(auto_poll=False, settings_path=path)
            try:
                covered, _ = self._poke_every_control(app1)
                before = _snapshot(app1)
            finally:
                _dispose(app1)
            app2 = CherryTaleAutoApp(auto_poll=False, settings_path=path)
            try:
                after = _snapshot(app2)
            finally:
                _dispose(app2)
        lost = sorted(f"{k}: {before[k]!r} -> {after.get(k)!r}" for k in covered if before[k] != after.get(k))
        self.assertEqual(lost, [], "settings that come back different after closing and reopening")

    def test_controls_reach_the_run_config(self) -> None:
        app = self._new()
        app.select_task("crusade")
        host = app.home_page.settings_col.host
        combos = {c.currentText(): c for c in host.findChildren(ComboBox)}
        start = combos["推进当前 / 最新主线"]
        start.setCurrentText("从头查漏补星（1-1 起）")
        self.assertTrue(app._parse_config(dry_run=True).sweep_from_start)
        self.assertEqual(app._parse_config(dry_run=True).clear_strategy, "three_star")
        # The strategy combo is locked to 三星 while sweeping from the start.
        strat = combos["三星优先（达成全部条件）"]
        self.assertFalse(strat.isEnabled())
        start.setCurrentText("推进当前 / 最新主线")
        self.assertTrue(strat.isEnabled())
        strat.setCurrentText("推图优先（过关就行）")
        cfg = app._parse_config(dry_run=True)
        self.assertEqual(cfg.clear_strategy, "push_only")
        self.assertFalse(cfg.sweep_from_start)
        edit = host.findChildren(LineEdit)[0]
        edit.setText("第一部 3-6")
        edit.editingFinished.emit()
        self.assertEqual(app._parse_config(dry_run=True).target_area_code, "第一部 3-6")
        spins = host.findChildren(SpinBox)
        defeats = next(s for s in spins if s.value() == 2)
        defeats.setValue(4)
        self.assertEqual(app._parse_config(dry_run=True).max_consecutive_defeats, 4)

        app.select_task("material")
        pills = {p.text(): p for p in app.home_page.settings_col.host.findChildren(PillPushButton)}
        was = list(app._parse_config(dry_run=True).daily.material.selected_areas)
        pills["镇守"].click()
        self.assertNotEqual(app._parse_config(dry_run=True).daily.material.selected_areas, was)

        app.settings_page.cb_input.setCurrentIndex(1 - app.settings_page.cb_input.currentIndex())
        self.assertEqual(app._parse_config(dry_run=True).input_mode, app.var_input_mode.get())

    def test_task_cards_checks_order_and_presets(self) -> None:
        app = self._new()
        card = app.task_panel.cards["relic"]
        card.set_checked(not card.check.isChecked())
        card.check.click()
        self.assertEqual(app.var_task_relic.get(), card.check.isChecked())

        app.apply_preset("crusade_only")
        self.assertEqual(app.titleBar.tabBar.currentTab().routeKey(), "crusade_only")
        self.assertEqual(app._enabled_now(), [k for k in app._task_order if k in DEFAULT_PRESET_TASKS["crusade_only"]])
        app.var_task_awards.set(True)
        app.apply_preset("daily_all")
        self.assertEqual(set(app._enabled_now()), set(DEFAULT_PRESET_TASKS["daily_all"]))
        app.apply_preset("crusade_only")
        self.assertIn("awards", app._enabled_now())  # edits stay with the preset

        key = app.create_preset("周末")
        self.assertEqual(app._active_preset, key)
        self.assertEqual(app.titleBar.tabBar.count(), 4)
        self.assertEqual(app.titleBar.tabBar.currentTab().text(), "周末")
        self.assertFalse(app.delete_preset("daily_all"))
        self.assertTrue(app.delete_preset(key))
        self.assertEqual(app.titleBar.tabBar.count(), 3)

        movable = [k for k in app._task_order if k != "guard"]
        app.move_task_to("awards", 0)
        self.assertEqual(app._task_order[0], "awards")
        self.assertEqual(app._task_order[-1], "guard")
        self.assertEqual(sorted(app._task_order[:-1]), sorted(movable))
        self.assertEqual(list(app.task_panel.cards), app._task_order)
        app.set_all_tasks(False)
        self.assertEqual(app._enabled_now(), [])
        self.assertEqual(app.task_panel.lbl_count.text(), f"0 / {len(app._task_order) - 1}")

    def test_settings_are_locked_while_running(self) -> None:
        app = self._new()
        app._is_running = True
        app._set_running_ui(True)
        app.select_task("arena")  # a page opened during the run is locked too
        self.assertFalse(app.home_page.settings_col.host.isEnabled())
        self.assertFalse(app.task_panel.cards["arena"].check.isEnabled())
        self.assertFalse(app.titleBar.tabBar.isEnabled())
        self.assertTrue(all(not c.isEnabled() for c in app.settings_page.lockable))
        self.assertEqual(app.task_panel.btn_start.text(), "停止")
        self.assertTrue(app.task_panel.btn_start.isEnabled())
        self.assertIn("#C42B1C", app.task_panel.btn_start.styleSheet())
        app.apply_theme("dark")  # switching theme mid-run keeps the red stop button
        self.assertIn("#C42B1C", app.task_panel.btn_start.styleSheet())
        app.apply_theme("light")
        app.move_task_to("arena", 0)
        self.assertNotEqual(app._task_order[0], "arena")
        app._is_running = False
        app._set_running_ui(False)
        self.assertTrue(app.home_page.settings_col.host.isEnabled())
        self.assertTrue(app.titleBar.tabBar.isEnabled())
        self.assertEqual(app.task_panel.btn_start.text(), "开始")
        qss = app.task_panel.btn_start.styleSheet()
        self.assertNotIn("#C42B1C", qss)
        self.assertIn("PrimaryPushButton", qss)  # the library's own style is still there

    def test_start_without_a_usable_game_window_warns_and_stays_idle(self) -> None:
        from types import SimpleNamespace
        from unittest import mock

        from cherrytale_auto.ui import run_control

        app = self._new()
        shown: list[str] = []
        warn = mock.patch.object(run_control.QMessageBox, "warning", side_effect=lambda *a: shown.append(a[1]))
        app.set_all_tasks(False)
        app.var_task_crusade.set(True)
        with warn, mock.patch.object(run_control, "list_candidate_windows", return_value=[]):
            app._candidates = []
            app.task_panel.btn_start.click()
        self.assertEqual(shown, ["未发现窗口"])
        self.assertFalse(app._is_running)
        self.assertEqual(app.task_panel.btn_start.text(), "开始")

        minimized = SimpleNamespace(display_label=lambda: "[专用Chrome] 樱境物语", is_minimized=True, kind="chrome", hwnd=1)
        app._candidates = [minimized]
        app.var_window_choice.set("[专用Chrome] 樱境物语")
        with warn:
            app.task_panel.btn_start.click()
        self.assertEqual(shown, ["未发现窗口", "窗口已最小化"])
        self.assertFalse(app._is_running)
        self.assertIn("已最小化", app.run_panel.banner._pills[0])

    def test_problem_bundle_button_asks_then_exports_what_was_chosen(self) -> None:
        from unittest import mock

        from qfluentwidgets import InfoBar

        from cherrytale_auto.application import BundleResult
        from cherrytale_auto.ui import bundle_dialog

        app = self._new()
        self.assertTrue(app.run_panel.btn_bundle.isEnabled())
        calls: list[dict] = []
        out = Path(tempfile.gettempdir()) / "樱境物语自动化_问题包_test.zip"

        def fake_export(**kw):
            calls.append(kw)
            return BundleResult(path=out, size=3 * 1024 * 1024, runs=3, images_in=4, images_dropped=2)

        def user_unticks_and_writes(dlg) -> int:
            self.assertTrue(dlg.cb_images.isEnabled() == (dlg.plan.scene_count() > 0))
            dlg.cb_images.setChecked(False)
            dlg.note.setPlainText("卡在讨伐地图")
            return 1

        with mock.patch.object(bundle_dialog.BundleDialog, "exec", user_unticks_and_writes), \
                mock.patch.object(bundle_dialog, "export_problem_bundle", fake_export):
            app.run_panel.btn_bundle.click()
        self.assertEqual(calls, [{"note": "卡在讨伐地图", "include_images": False}])
        bars = app.findChildren(InfoBar)
        self.assertTrue(any("问题包已导出" in b.title and "2 个截图" in b.content for b in bars), [(b.title, b.content) for b in bars])

        with mock.patch.object(bundle_dialog.BundleDialog, "exec", lambda d: 0), \
                mock.patch.object(bundle_dialog, "export_problem_bundle", fake_export):
            app.run_panel.btn_bundle.click()
        self.assertEqual(len(calls), 1)  # cancelled: nothing exported

        def disk_full(**kw):
            raise OSError("磁盘满了")

        with mock.patch.object(bundle_dialog.BundleDialog, "exec", lambda d: 1), \
                mock.patch.object(bundle_dialog, "export_problem_bundle", disk_full):
            self.assertIsNone(bundle_dialog.run_bundle_export(app))
        self.assertTrue(any("没导出来" in b.title for b in app.findChildren(InfoBar)))

    def test_crusade_alone_still_walks_in_from_the_lobby(self) -> None:
        app = self._new()
        app.set_all_tasks(False)
        app.var_task_crusade.set(True)
        self.assertFalse(app.var_enable_wakeup.get())
        self.assertTrue(app._parse_config(dry_run=True).enable_wakeup_nav)
        app.var_task_crusade.set(False)
        self.assertFalse(app._parse_config(dry_run=True).enable_wakeup_nav)

    def test_open_game_window_button_passes_the_settings(self) -> None:
        from unittest import mock

        from qfluentwidgets import InfoBar

        from cherrytale_auto.application import OpenResult
        from cherrytale_auto.ui import run_control

        app = self._new()
        app.switch_tab("settings")
        sp = app.settings_page
        eds = {e.placeholderText(): e for e in sp.findChildren(LineEdit)}
        eds["自动查找"].setText(r"C:\Chrome\chrome.exe")
        calls: list[dict] = []
        fake = lambda **kw: calls.append(kw) or OpenResult("launched", "已打开专用游戏窗口。")  # noqa: E731
        with mock.patch.object(run_control, "open_game_window", fake), mock.patch.object(run_control.QTimer, "singleShot") as later:
            sp.btn_open_game.click()
        self.assertEqual(calls, [{"chrome_path": r"C:\Chrome\chrome.exe", "profile_dir": "", "url": ""}])
        self.assertEqual(later.call_count, 2)  # re-scan windows after the page loads
        self.assertTrue(any(b.title == "已打开" for b in app.findChildren(InfoBar)))
        with mock.patch.object(run_control, "open_game_window", lambda **kw: OpenResult("no_chrome", "没找到")):
            sp.btn_open_game.click()
        self.assertTrue(any(b.title == "没找到 Chrome" for b in app.findChildren(InfoBar)))

    def test_chapter_index_sets_the_crusade_end_point(self) -> None:
        app = self._new()
        app.select_task("crusade")
        app.switch_tab("catalog")
        page = app.inspector_page
        page.refresh_areas()
        page.area_table.setCurrentCell(3, 0)
        page._apply_selected_as_target()
        target = app.var_target_area.get()
        self.assertRegex(target, r"^第[一二]部 \d+-\d+$")
        self.assertEqual(app._parse_config(dry_run=True).target_area_code, target)
        # the crusade page, rebuilt after the pick, shows the new end point
        edit = app.home_page.settings_col.host.findChildren(LineEdit)[0]
        self.assertEqual(edit.text(), target)
        page._clear_target()
        self.assertEqual(app._parse_config(dry_run=True).target_area_code, "")

    def test_setting_rows_put_the_control_below_when_narrow(self) -> None:
        from cherrytale_auto.ui.task_settings import SettingRow, combo

        row = SettingRow("讨伐部数", "说明", combo(ValueBox("甲"), ["甲", "乙"]))
        self.addCleanup(row.deleteLater)
        row.fit(320)  # 1180-wide window: title would get ~40 px next to the combo
        self.assertGreaterEqual(row.bottom.indexOf(row.widget), 0)
        row.fit(600)
        self.assertGreaterEqual(row.top.indexOf(row.widget), 0)
        self.assertEqual(row.bottom.indexOf(row.widget), -1)

    def test_run_panel_log_levels_and_report_dialog(self) -> None:
        app = self._new()
        app._append_log("ACTION", "【主线讨伐】进入关卡 → 已执行后台静默点击 (100, 200)")
        app._append_log("SCAN", "识别：地图页")
        self.assertIn("进入关卡", app.run_panel.text.toPlainText())
        self.assertNotIn("已执行后台静默点击", app.run_panel.text.toPlainText())
        self.assertNotIn("识别：地图页", app.run_panel.text.toPlainText())
        app.run_panel.set_detailed(True)
        self.assertIn("识别：地图页", app.run_panel.text.toPlainText())
        app.run_panel.set_counts(3, 120, 1, 0)
        tiles = (app.run_panel.t_cleared, app.run_panel.t_skipped, app.run_panel.t_defeats, app.run_panel.t_blocks)
        self.assertEqual([t.val.text() for t in tiles], ["3", "120", "1", "0"])

        rep = ExecutionReport(headline_status="已完成", stop_reason_zh="全部任务执行完毕", elapsed_sec=65)
        rep.record_task("banquet_idle", status="completed", action="享用免费宴席", reward="120体力")
        dlg = ExecutionReportDialog(rep, tokens=app._tokens, parent=app)
        self.assertIn("120体力", dlg.text_view.toPlainText())
        dlg.close()

    def test_preferences_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "user_settings.local.json"
            app1 = CherryTaleAutoApp(auto_poll=False, settings_path=path)
            try:
                app1.apply_theme("dark")
                app1.resize(1500, 900)
                app1.run_panel.banner.set_expanded(True)
                app1.run_panel.set_detailed(True)
                app1.var_clear_strategy.set("推图优先（过关就行）")
                app1.var_target_area.set("第一部 4-6")
                app1.var_task_relic.set(True)
                app1.var_task_arena.set(False)
                app1.move_task_to("awards", 1)
                app1.daily_ui.var_mat_count.set(12)
                app1.daily_ui.var_aw_guild_team.set(False)
                key = app1.create_preset("周末")
                sel = app1.selector_panel
                sel.var_search.set("火遗迹")
                sel._on_search_typed()
                sel.pick_search_hit_index(0)
                sel.sp_df_count.setValue(8)
                sel._add_current_to_queue()
                order = list(app1._task_order)
            finally:
                _dispose(app1)
            self.assertTrue(path.is_file())

            app2 = CherryTaleAutoApp(auto_poll=False, settings_path=path)
            try:
                self.assertEqual(app2._theme_mode, "dark")
                self.assertTrue(isDarkTheme())
                self.assertEqual((app2.width(), app2.height()), (1500, 900))
                self.assertTrue(app2.run_panel.banner.expanded)
                self.assertTrue(app2.run_panel.detailed)
                self.assertEqual(app2._task_order, order)
                self.assertEqual(app2._active_preset, key)
                self.assertEqual(app2.titleBar.tabBar.currentTab().text(), "周末")
                self.assertTrue(app2.var_task_relic.get())
                self.assertFalse(app2.var_task_arena.get())
                self.assertFalse(app2.task_panel.cards["arena"].check.isChecked())
                self.assertEqual(app2.daily_ui.var_mat_count.get(), 12)
                cfg = app2._parse_config(dry_run=True)
                self.assertEqual(cfg.clear_strategy, "push_only")
                self.assertEqual(cfg.target_area_code, "第一部 4-6")
                self.assertFalse(cfg.daily.awards.claim_guild_team_mining)
                self.assertEqual(len(cfg.daily.universal_queue), 1)
                self.assertEqual(cfg.daily.universal_queue[0].run_count, 8)
            finally:
                app2.apply_theme("light")
                _dispose(app2)

    def test_old_settings_file_and_first_start(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "none.json"
            app0 = self._new(missing)
            self.assertEqual(app0._theme_mode, "auto")
            self.assertEqual(app0._active_preset, "daily_all")
            self.assertEqual(app0.titleBar.tabBar.count(), 3)
            _dispose(app0)

            old = Path(tmp) / "old.json"
            old.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "shell": {
                            "theme": "light",
                            "sidebar_open": False,
                            "is_topmost": True,
                            "width": 900,
                            "height": 500,
                            "verbose_scan_logs": True,
                            "preview_open": True,
                        },
                        "scheduler": {
                            "active_preset": "crusade_only",
                            "preset_tasks": {"crusade_only": ["wakeup", "crusade"]},
                            "task_order": ["crusade", "wakeup", "banquet_idle"],
                            "task_switches": {"crusade": True, "wakeup": True, "arena": False},
                            "post_action": "完成后：停留在当前界面",
                        },
                        "crusade": {"clear_strategy": "推图优先（过关就行）", "max_defeats": "3"},
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            app = self._new(old)
            self.assertEqual(app._theme_mode, "light")
            self.assertGreaterEqual(app.width(), app.minimumWidth())  # old small sizes are raised to the minimum
            self.assertGreaterEqual(app.height(), app.minimumHeight())
            self.assertTrue(app.run_panel.detailed)
            self.assertEqual(app._active_preset, "crusade_only")
            self.assertEqual(app._task_order[:2], ["crusade", "wakeup"])
            self.assertEqual(app._task_order[-1], "guard")
            self.assertEqual(sorted(app._task_order), sorted(TASK_TITLES))
            cfg = app._parse_config(dry_run=True)
            self.assertEqual(cfg.clear_strategy, "push_only")
            self.assertEqual(cfg.max_consecutive_defeats, 3)


if __name__ == "__main__":
    unittest.main()
