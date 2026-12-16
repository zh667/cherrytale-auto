from __future__ import annotations

import queue
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import shiboken6
from PySide6.QtCore import QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication, QWidget
from qfluentwidgets import FluentIcon, MSFluentWindow, NavigationItemPosition, SystemThemeListener
from qfluentwidgets.common.router import qrouter

from cherrytale_auto import __version__
from cherrytale_auto.application import CrusadeRunner, get_logs_dir, load_saved_advent_events
from cherrytale_auto.domain.daily_models import DEFAULT_DAILY_TASK_ORDER, ExecutionReport, StageQueueItem
from cherrytale_auto.ui import fluent_theme as ft
from cherrytale_auto.ui import preferences as prefs
from cherrytale_auto.ui.bundle_dialog import run_bundle_export
from cherrytale_auto.ui.daily_task_panels import (
    CRUSADE_INCOMP_OPTS,
    CRUSADE_PART_OPTS,
    CRUSADE_START_OPTS,
    CRUSADE_STRAT_OPTS,
    CRUSADE_TEAM_OPTS,
    POST_ACTION_LABELS,
    DailyTaskSettingsState,
    ValueBox,
)
from cherrytale_auto.ui.home_page import HomePage
from cherrytale_auto.ui.inspector_page import InspectorPage
from cherrytale_auto.ui.pages import AdventEventsPage, LegacyHost, ReportPage, ToolsPage
from cherrytale_auto.ui.presets import PresetsMixin, PresetTitleBar
from cherrytale_auto.ui.run_control import RunControlMixin
from cherrytale_auto.ui.run_panel import RunPanel
from cherrytale_auto.ui.settings_page import SettingsPage
from cherrytale_auto.ui.stage_selector_panel import UniversalStageSelectorPanel
from cherrytale_auto.ui.task_list import TaskListPanel
from cherrytale_auto.ui.theme import build_app_stylesheet

TASK_TITLES: dict[str, str] = {
    "wakeup": "开始唤醒",
    "banquet_idle": "体力与挂机补给",
    "material": "素材关卡日常",
    "relic": "降临 · 遗迹日常",
    "advent_events": "降临 · 期间活动",
    "arena": "竞技日常",
    "crusade": "主线讨伐",
    "universal_stages": "总关卡刷取清单",
    "awards": "奖励一键领取",
    "chests": "章节星数宝箱",
    "guard": "消费护栏",
}

POST_SHORT = {k: k.replace("完成后：", "") for k in POST_ACTION_LABELS}

# Old route names (tests, buttons inside the old panels) -> (page, tools section)
MIN_WINDOW_W, MIN_WINDOW_H = 1180, 620

_ROUTES: dict[str, tuple[str, str]] = {
    "home": ("home", ""),
    "scheduler": ("home", ""),
    "selector": ("queue", ""),
    "queue": ("queue", ""),
    "report": ("report", ""),
    "events": ("events", ""),
    "advent": ("events", ""),
    "inspector": ("tools", "probe"),
    "toolbox": ("tools", "probe"),
    "probe": ("tools", "probe"),
    "catalog": ("tools", "areas"),
    "areas": ("tools", "areas"),
    "heroes": ("tools", "heroes"),
    "tools": ("tools", ""),
    "settings": ("settings", ""),
}


class CherryTaleAutoApp(PresetsMixin, RunControlMixin, MSFluentWindow):
    """Fluent (BAAS-style) desktop window for the Cherry Tale automation."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        auto_poll: bool = True,
        theme: str = "auto",
        settings_path: Path | None = None,
        persist_settings: bool | None = None,
    ) -> None:
        super().__init__(parent)
        self.setTitleBar(PresetTitleBar(self))
        self.titleBar.raise_()
        # Plain grey instead of Mica: Mica tints the window with the wallpaper colour.
        self.setMicaEffectEnabled(False)
        self.setCustomBackgroundColor(QColor(243, 243, 243), QColor(32, 32, 32))
        self.setWindowTitle(f"樱境物语自动化 {__version__}")
        self.resize(1400, 880)
        # 620 tall fits a 1920x1080 screen at 150 % (1280x720, about 680 above the taskbar);
        # 700 did not (2026-12-13). Narrower than 1180 squeezes the three home columns.
        self.setMinimumSize(MIN_WINDOW_W, MIN_WINDOW_H)
        self._settings_path = settings_path or prefs.default_user_settings_path()
        self._persist_enabled = bool(auto_poll or settings_path is not None) if persist_settings is None else persist_settings
        self._loading_prefs = True
        self._events: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._candidates: list[Any] = []
        self._runner: CrusadeRunner | None = None
        self._worker: threading.Thread | None = None
        self._last_report: ExecutionReport | None = None
        self._single_stage_override: list[StageQueueItem] | None = None
        self._is_running = False
        self._run_started = 0.0
        self._last_stop_note = ""
        self._theme_mode = ft.normalize_mode(theme)
        self._active_preset = "daily_all"
        self._preset_tasks: dict[str, list[str]] = {k: list(v) for k, v in prefs.DEFAULT_PRESET_TASKS.items()}
        self._preset_titles: dict[str, str] = dict(self.BUILTIN_PRESETS)
        self._task_order: list[str] = list(DEFAULT_DAILY_TASK_ORDER) + ["chests", "guard"]
        self._task_status: dict[str, str] = {k: "idle" for k in self._task_order}
        self._selected_task = "crusade"
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.timeout.connect(self.save_preferences_now)

        saved_prefs = prefs.load_json_atomic(self._settings_path) if self._persist_enabled else {}
        self._init_state_boxes()
        prefs.apply_boxes_from_preferences(self, saved_prefs)
        self._theme_mode = ft.normalize_mode((saved_prefs.get("shell") or {}).get("theme", self._theme_mode))
        ft.apply_mode(self._theme_mode)
        self._build_pages()
        self._build_preset_tabs()
        prefs.apply_widgets_from_preferences(self, saved_prefs)
        self._rebuild_task_cards()
        self.select_task(self._selected_task)
        self.apply_theme(self._theme_mode)
        self._refresh_windows(silent=not auto_poll)
        self.refresh_status_strips()
        self._loading_prefs = False

        self._theme_listener: SystemThemeListener | None = None
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._drain_events)
        self._tick = QTimer(self)
        self._tick.timeout.connect(self._update_running_banner)
        if auto_poll:
            self._timer.start(80)
            self._theme_listener = SystemThemeListener(self)
            self._theme_listener.systemThemeChanged.connect(lambda: self.apply_theme(self._theme_mode))
            self._theme_listener.start()

    # State --------------------------------------------------------------------------------
    def _init_state_boxes(self) -> None:
        self.daily_ui = DailyTaskSettingsState()
        self.daily_ui.changed.connect(self._on_any_setting_changed)
        cb = self._on_any_setting_changed
        self.var_enable_wakeup = ValueBox(True, cb)
        self.var_task_banquet_idle = ValueBox(True, cb)
        self.var_task_material = ValueBox(True, cb)
        self.var_task_relic = ValueBox(False, cb)
        self.var_task_advent = ValueBox(True, cb)  # user 2026-12-16: new events are played by default
        self.var_task_arena = ValueBox(True, cb)
        self.var_task_crusade = ValueBox(True, cb)
        self.var_task_universal = ValueBox(False, cb)
        self.var_task_awards = ValueBox(True, cb)
        self.var_claim_chests = ValueBox(True, cb)
        self.var_guard_locked = ValueBox(True)
        self.var_target_type = ValueBox("auto", cb)
        self.var_window_choice = ValueBox("", self._on_window_choice_changed)
        self.var_input_mode = ValueBox("background", cb)
        self.var_click_jitter = ValueBox("4", cb)
        self.var_chrome_path = ValueBox("", cb)  # empty: find chrome.exe automatically
        self.var_chrome_profile = ValueBox("", cb)  # empty: <data folder>/GameChrome
        self.var_game_url = ValueBox("", cb)  # empty: the default game page

        self.var_crusade_part = ValueBox(CRUSADE_PART_OPTS[0], cb)
        self.var_sweep_mode = ValueBox(CRUSADE_START_OPTS[0], cb)
        self.var_clear_strategy = ValueBox(CRUSADE_STRAT_OPTS[0], cb)
        self.var_incomplete_action = ValueBox(CRUSADE_INCOMP_OPTS[0], cb)
        self.var_team_build_mode = ValueBox(CRUSADE_TEAM_OPTS[0], cb)
        self.var_target_area = ValueBox("", cb)
        self.var_max_stages = ValueBox("0", cb)
        self.var_max_defeats = ValueBox("2", cb)
        self.var_stuck_timeout = ValueBox("45", cb)
        self.var_poll_interval = ValueBox("1.2", cb)

        self.var_skip_three_star = ValueBox(True, cb)
        self.var_auto_adjust_team = ValueBox(True, cb)
        self.var_skip_story = ValueBox(True, cb)
        self.var_skip_battle_anim = ValueBox(True, cb)
        self.var_save_debug = ValueBox(False, cb)
        self.var_post_action = ValueBox("完成后：停留在当前界面", cb)

    def _task_meta(self, key: str) -> tuple[str, ValueBox, bool]:
        mapping: dict[str, ValueBox] = {
            "wakeup": self.var_enable_wakeup,
            "banquet_idle": self.var_task_banquet_idle,
            "material": self.var_task_material,
            "relic": self.var_task_relic,
            "advent_events": self.var_task_advent,
            "arena": self.var_task_arena,
            "crusade": self.var_task_crusade,
            "universal_stages": self.var_task_universal,
            "awards": self.var_task_awards,
            "chests": self.var_claim_chests,
            "guard": self.var_guard_locked,
        }
        return (TASK_TITLES[key], mapping[key], key == "guard")

    # Pages --------------------------------------------------------------------------------
    def _build_pages(self) -> None:
        tokens = ft.legacy_tokens()
        self._tokens = tokens
        self.task_panel = TaskListPanel(
            on_select=self.select_task,
            on_check=self._on_task_checked,
            on_move=self.move_task_to,
            on_all=self.set_all_tasks,
            on_start_or_stop=self._on_primary_start_or_stop,
            on_dry_run=lambda: self._start_run(dry_run=True),
            post_action_options=list(POST_SHORT.values()),
            on_post_action=lambda t: self.var_post_action.set(f"完成后：{t}"),
        )
        self.task_panel.cb_post.setCurrentText(POST_SHORT.get(str(self.var_post_action.get()), "停留在当前界面"))
        self.run_panel = RunPanel(
            on_preview_toggled=lambda _on: self._schedule_save_preferences(),
            on_open_logs=self._open_logs_dir,
            on_open_report=self._show_last_report_dialog,
            on_export_bundle=lambda: run_bundle_export(self),
            on_detail_changed=lambda _on: self._schedule_save_preferences(),
        )
        self.home_page = HomePage(task_panel=self.task_panel, run_panel=self.run_panel)

        self.selector_panel = UniversalStageSelectorPanel(
            on_queue_changed=self._on_universal_queue_updated,
            on_run_single_now=self._on_run_single_stage_now,
            tokens=tokens,
        )
        self.queue_page = LegacyHost(
            "queue", "关卡", "",
            self.selector_panel,
        )
        self.report_page = ReportPage(get_logs_dir() / "reports")
        self.events_page = AdventEventsPage(
            load_seen=load_saved_advent_events,
            get_prefs=lambda: (self.daily_ui.advent_prefs, bool(self.daily_ui.var_adv_new_on.get())),
            on_pref=self.daily_ui.set_advent_pref,
        )
        self.inspector_page = InspectorPage(
            target_area_var=self.var_target_area,
            on_select_target=self._on_catalog_target_picked,
            on_trigger_probe=self._run_probe_async,
            on_trigger_capture=self._run_capture_async,
            on_open_captures=self._open_captures_dir,
            on_open_logs=self._open_logs_dir,
            on_log=self._append_log,
            tokens=tokens,
        )
        self.tools_page = ToolsPage(self.inspector_page)
        self.settings_page = SettingsPage(
            self,
            on_refresh_windows=self._refresh_windows,
            on_theme_mode=self.apply_theme,
            on_test_toast=self._test_windows_toast,
            on_show_report=self._show_last_report_dialog,
            on_open_captures=self._open_captures_dir,
            on_open_logs=self._open_logs_dir,
            on_open_game_window=self._open_game_window,
        )
        self.addSubInterface(self.home_page, FluentIcon.HOME, "主页", FluentIcon.HOME_FILL)
        self.addSubInterface(self.queue_page, FluentIcon.TILES, "关卡")
        self.addSubInterface(self.events_page, FluentIcon.CALENDAR, "活动")
        self.addSubInterface(self.report_page, FluentIcon.DOCUMENT, "战报")
        self.addSubInterface(self.tools_page, FluentIcon.DEVELOPER_TOOLS, "工具")
        self.addSubInterface(self.settings_page, FluentIcon.SETTING, "设置", position=NavigationItemPosition.BOTTOM)
        self.stackedWidget.currentChanged.connect(self._on_page_changed)
        self._pages = {
            "home": self.home_page,
            "queue": self.queue_page,
            "report": self.report_page,
            "events": self.events_page,
            "tools": self.tools_page,
            "settings": self.settings_page,
        }

    def _on_page_changed(self, _idx: int) -> None:
        if self.stackedWidget.currentWidget() is self.report_page:
            self.report_page.refresh()
        elif self.stackedWidget.currentWidget() is self.events_page:
            self.events_page.refresh()

    @property
    def _active_route(self) -> str:
        cur = self.stackedWidget.currentWidget()
        return next((k for k, w in self._pages.items() if w is cur), "home")

    def switch_tab(self, key: str, *, record_history: bool = True) -> None:  # noqa: ARG002
        page, section = _ROUTES.get(key, ("home", ""))
        self.switchTo(self._pages[page])
        if page == "tools" and section:
            self.tools_page.set_section(section)

    def select_task_gear(self, key: str) -> None:
        self.switch_tab("home")
        if key == "post":
            return
        self.select_task(key)

    def select_task(self, key: str) -> None:
        if key not in TASK_TITLES:
            return
        self._selected_task = key
        self.task_panel.select(key)
        self.home_page.settings_col.show_task(key, TASK_TITLES[key], self)
        if self.home_page.settings_col.host is not None:
            self.home_page.settings_col.host.setEnabled(not self._is_running)

    # Tasks --------------------------------------------------------------------------------
    def _rebuild_task_cards(self) -> None:
        self.task_panel.rebuild(
            self._task_order,
            TASK_TITLES,
            {k: bool(self._task_meta(k)[1].get()) for k in self._task_order},
        )
        self.task_panel.select(self._selected_task)
        self._update_task_summaries()
        for k, st in self._task_status.items():
            if k in self.task_panel.cards:
                self.task_panel.cards[k].set_status(st)
        self.task_panel.set_running(self._is_running)

    def _update_task_summaries(self) -> None:
        for k, card in self.task_panel.cards.items():
            card.set_summary(self.daily_ui.summary_for(k, self)[0] if k != "guard" else "钻石禁词 · 顶部充值区 · 体力不足即停 · 礼包只关不买")
            if k != "guard":
                card.set_checked(bool(self._task_meta(k)[1].get()))
        n = sum(1 for k in self._task_order if k != "guard" and self._task_meta(k)[1].get())
        self.task_panel.set_counts(n, len(self._task_order) - 1)

    def _on_task_checked(self, key: str, on: bool) -> None:
        self._task_meta(key)[1].set(on)

    def set_all_tasks(self, enabled: bool) -> None:
        for k in self._task_order:
            if k != "guard":
                self._task_meta(k)[1].set(enabled)
        self._update_task_summaries()
        self.refresh_status_strips()
        self._schedule_save_preferences()

    def reset_task_order(self) -> None:
        self._task_order = list(DEFAULT_DAILY_TASK_ORDER) + ["chests", "guard"]
        self._rebuild_task_cards()
        self._schedule_save_preferences()

    def move_task_to(self, key: str, index: int) -> None:
        if self._is_running or key not in self._task_order or key == "guard":
            return
        movable = [k for k in self._task_order if k != "guard"]
        old = movable.index(key)
        movable.pop(old)
        if index > old:
            index -= 1
        movable.insert(max(0, min(index, len(movable))), key)
        self._task_order = movable + ["guard"]
        self._rebuild_task_cards()
        self.refresh_status_strips()
        self._schedule_save_preferences()

    def move_task_by_key(self, key: str, delta: int) -> None:
        movable = [k for k in self._task_order if k != "guard"]
        if key in movable:
            i = movable.index(key) + delta
            self.move_task_to(key, i + 1 if delta > 0 else i)

    def _on_window_choice_changed(self) -> None:
        self._sync_window_badge()
        self._schedule_save_preferences()

    def _on_any_setting_changed(self) -> None:
        if hasattr(self, "task_panel"):
            self._update_task_summaries()
            self.refresh_status_strips()
        self._schedule_save_preferences()

    def _schedule_save_preferences(self) -> None:
        if getattr(self, "_persist_enabled", False) and not getattr(self, "_loading_prefs", True):
            self._save_timer.start(120)

    def save_preferences_now(self) -> None:
        if getattr(self, "_persist_enabled", False) and hasattr(self, "run_panel"):
            prefs.save_json_atomic(self._settings_path, prefs.export_app_preferences(self))

    # Theme --------------------------------------------------------------------------------
    def apply_theme(self, mode: str) -> None:
        self._theme_mode = ft.normalize_mode(mode)
        ft.apply_mode(self._theme_mode)
        self._tokens = ft.legacy_tokens()
        for host in (self.queue_page, self.tools_page):
            host.apply_tokens(self._tokens)
        self.settings_page.set_theme_mode(self._theme_mode)
        self.run_panel.rerender()
        self._update_task_summaries()
        for card in self.task_panel.cards.values():
            card.update()
        self._schedule_save_preferences()

    # Status banner --------------------------------------------------------------------------
    def refresh_status_strips(self, running_override: str | None = None, mode: str = "idle") -> None:  # noqa: ARG002
        if self._is_running:
            self._update_running_banner(running_override)
            return
        if self._last_stop_note:
            self.run_panel.banner.set_status("正在运行：空闲", self._last_stop_note)
        else:
            names = [TASK_TITLES[k] for k in self._enabled_now()]
            sub = ("接下来：" + " · ".join(names[:5]) + (f" 等 {len(names)} 项" if len(names) > 5 else "")) if names else "还没有勾选任务"
            self.run_panel.banner.set_status("正在运行：空闲", sub)

    def _update_running_banner(self, state_label: str | None = None) -> None:
        if not self._is_running:
            return
        if state_label:
            self._state_label = state_label
        key = getattr(self, "_active_task_key", "")
        title = TASK_TITLES.get(key, "自动化队列")
        secs = int(time.time() - self._run_started)
        elapsed = f"{secs // 60}:{secs % 60:02d}"
        state = getattr(self, "_state_label", "")
        self.run_panel.banner.set_status(
            f"正在运行：{title}", " · ".join(x for x in (state, f"已运行 {elapsed}") if x)
        )

    def _set_running_ui(self, running: bool) -> None:
        self.task_panel.set_running(running)
        if self.home_page.settings_col.host is not None:
            self.home_page.settings_col.host.setEnabled(not running)
        self.titleBar.tabBar.setEnabled(not running)
        for card in self.settings_page.lockable:
            card.setEnabled(not running)

    # Universal queue / catalog ------------------------------------------------------------
    def _get_universal_queue_items(self) -> list[StageQueueItem]:
        return self.selector_panel.get_queue_items() if hasattr(self, "selector_panel") else []

    def _on_universal_queue_updated(self, items: list[StageQueueItem]) -> None:
        if items and not getattr(self, "_loading_prefs", False):
            self.var_task_universal.set(True)
        if hasattr(self, "task_panel"):
            self._update_task_summaries()
            if self._selected_task == "universal_stages":
                self.select_task("universal_stages")
        self.refresh_status_strips()
        self._schedule_save_preferences()

    def _on_run_single_stage_now(self, item: StageQueueItem) -> None:
        self._single_stage_override = [item]
        self.switch_tab("home")
        self._append_log("INFO", f"已从关卡页启动单独任务：{item.summary_line()}")
        self._start_run(dry_run=False)

    def _on_catalog_target_picked(self, target_text: str) -> None:
        msg = f"已设置讨伐终点目标：{target_text}" if target_text else "已清除讨伐终点限制"
        self._append_log("INFO", msg)
        if self._selected_task == "crusade":
            self.select_task("crusade")

    def _append_log(self, level: str, message: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        self.run_panel.append(ts, level, message)

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        if not getattr(self, "_fitted_to_screen", False):
            self._fitted_to_screen = True
            self.fit_to_screen()

    def fit_to_screen(self) -> None:
        """A remembered size from a bigger screen or lower scaling: shrink and move it on screen."""
        screen = self.screen()
        if screen is None:
            return
        avail = screen.availableGeometry()
        frame_extra_h = max(self.frameGeometry().height() - self.height(), 0)
        w = max(min(self.width(), avail.width()), self.minimumWidth())
        h = max(min(self.height(), avail.height() - frame_extra_h), self.minimumHeight())
        if (w, h) != (self.width(), self.height()):
            self.resize(w, h)
        g = self.frameGeometry()
        x = min(max(g.left(), avail.left()), max(avail.right() - g.width() + 1, avail.left()))
        y = min(max(g.top(), avail.top()), max(avail.bottom() - g.height() + 1, avail.top()))
        if (x, y) != (g.left(), g.top()):
            self.move(x, y)

    def closeEvent(self, event) -> None:  # type: ignore[override]
        self._save_timer.stop()
        self.save_preferences_now()
        if self._runner is not None:
            self._runner.request_stop()
        self._timer.stop()
        self._tick.stop()
        if self._theme_listener is not None:
            self._theme_listener.terminate()
            self._theme_listener.deleteLater()
            self._theme_listener = None
        self._forget_router_history()
        super().closeEvent(event)

    def _forget_router_history(self) -> None:
        """qfluentwidgets keeps page history in one global router; drop this window's stack so a
        later window (tests open many) never touches it after it is deleted."""
        mine = {id(s) for s in qrouter.stackHistories if not shiboken6.isValid(s) or s is self.stackedWidget or self.isAncestorOf(s)}
        qrouter.stackHistories = {s: h for s, h in qrouter.stackHistories.items() if id(s) not in mine}
        qrouter.history = [i for i in qrouter.history if id(i.stacked) not in mine]


def launch_gui() -> None:
    app = QApplication.instance() or QApplication(sys.argv)
    win = CherryTaleAutoApp()
    win.show()
    app.exec()


__all__ = ["CherryTaleAutoApp", "launch_gui", "build_app_stylesheet"]
