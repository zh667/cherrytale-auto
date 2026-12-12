"""Presets as title-bar tabs (BAAS style): 日常一条龙 | 仅推主线讨伐 | 自定义关卡刷取 | 自己另存的… | ＋"""

from __future__ import annotations

import time
from typing import Any

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QWidget
from qfluentwidgets import (
    InfoBar,
    InfoBarPosition,
    LineEdit,
    MessageBox,
    MessageBoxBase,
    MSFluentTitleBar,
    SubtitleLabel,
    TabBar,
    TabCloseButtonDisplayMode,
)

from cherrytale_auto.ui import preferences as prefs


class PresetTitleBar(MSFluentTitleBar):
    """Title bar with the presets as tabs (BAAS-style): 日常一条龙 | 仅推主线讨伐 | … | ＋"""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.tabBar = TabBar(self)
        self.tabBar.setMovable(False)
        self.tabBar.setTabMaximumWidth(200)
        self.tabBar.setTabShadowEnabled(False)
        self.tabBar.setScrollable(True)
        self.tabBar.setCloseButtonDisplayMode(TabCloseButtonDisplayMode.ON_HOVER)
        self.tabBar.setTabSelectedBackgroundColor(QColor(255, 255, 255, 200), QColor(255, 255, 255, 36))
        self.hBoxLayout.insertWidget(4, self.tabBar, 1)
        self.hBoxLayout.setStretch(5, 0)

    def canDrag(self, pos) -> bool:  # type: ignore[override]
        if not super().canDrag(pos):
            return False
        pos.setX(pos.x() - self.tabBar.x())
        return not self.tabBar.tabRegion().contains(pos)


class _NameDialog(MessageBoxBase):
    def __init__(self, parent: QWidget, default: str) -> None:
        super().__init__(parent)
        self.viewLayout.addWidget(SubtitleLabel("另存为新预设", self))
        self.edit = LineEdit(self)
        self.edit.setText(default)
        self.edit.setPlaceholderText("预设名字")
        self.viewLayout.addWidget(self.edit)
        self.yesButton.setText("保存")
        self.cancelButton.setText("取消")
        self.widget.setMinimumWidth(320)


class PresetsMixin:
    """Preset methods of the main window (needs _preset_tasks/_preset_titles/_active_preset)."""

    BUILTIN_PRESETS: dict[str, str] = {"daily_all": "日常一条龙", "crusade_only": "仅推主线讨伐", "custom_queue": "自定义关卡刷取"}
    titleBar: Any

    def _build_preset_tabs(self) -> None:
        bar: TabBar = self.titleBar.tabBar
        bar.blockSignals(True)
        while bar.count():
            bar.removeTab(0)
        for key, title in self._preset_titles.items():
            bar.addTab(key, title)
        bar.setCurrentTab(self._active_preset)
        bar.blockSignals(False)
        if not getattr(self, "_tabs_wired", False):
            self._tabs_wired = True
            bar.currentChanged.connect(lambda i: self.apply_preset(bar.tabItem(i).routeKey()))
            bar.tabCloseRequested.connect(lambda i: self._delete_preset(bar.tabItem(i).routeKey()))
            bar.tabAddRequested.connect(self._add_preset)

    def _enabled_now(self) -> list[str]:
        return [k for k in self._task_order if k != "guard" and self._task_meta(k)[1].get()]

    def apply_preset(self, preset_key: str) -> None:
        if preset_key not in self._preset_tasks:
            return
        if self._active_preset in self._preset_tasks:
            self._preset_tasks[self._active_preset] = self._enabled_now()
        self._active_preset = preset_key
        enabled = set(self._preset_tasks.get(preset_key, prefs.DEFAULT_PRESET_TASKS["daily_all"]))
        self._loading_prefs, was = True, self._loading_prefs
        for k in self._task_order:
            if k != "guard":
                self._task_meta(k)[1].set(k in enabled)
        self._loading_prefs = was
        self.titleBar.tabBar.setCurrentTab(preset_key)
        self._rebuild_task_cards()
        self.refresh_status_strips()
        self._schedule_save_preferences()

    def _add_preset(self) -> None:
        if self._is_running:
            return
        n = sum(1 for k in self._preset_titles if k.startswith("user_")) + 1
        dlg = _NameDialog(self, f"我的预设 {n}")
        if not dlg.exec():
            return
        self.create_preset(dlg.edit.text().strip() or f"我的预设 {n}")

    def create_preset(self, name: str) -> str:
        """Save the current checks as a new preset tab and switch to it."""
        key = f"user_{int(time.time() * 1000)}"
        while key in self._preset_tasks:
            key += "_"
        self._preset_tasks[self._active_preset] = self._enabled_now()
        self._preset_tasks[key] = self._enabled_now()
        self._preset_titles[key] = name
        self._active_preset = key
        self._build_preset_tabs()
        self._schedule_save_preferences()
        return key

    def _delete_preset(self, key: str) -> None:
        if key in self.BUILTIN_PRESETS:
            InfoBar.info("内置预设不能删", "只有自己另存的预设可以删除。", parent=self, position=InfoBarPosition.TOP, duration=2500)
            return
        if self._is_running:
            return
        box = MessageBox("删除预设", f"删除「{self._preset_titles.get(key, key)}」？只删这套勾选，不影响任务设置。", self)
        box.yesButton.setText("删除")
        box.cancelButton.setText("取消")
        if box.exec():
            self.delete_preset(key)

    def delete_preset(self, key: str) -> bool:
        if key in self.BUILTIN_PRESETS or key not in self._preset_tasks or self._is_running:
            return False
        self._preset_tasks.pop(key, None)
        self._preset_titles.pop(key, None)
        if self._active_preset == key:
            self._active_preset = "daily_all"
            enabled = set(self._preset_tasks["daily_all"])
            for k in self._task_order:
                if k != "guard":
                    self._task_meta(k)[1].set(k in enabled)
        self._build_preset_tabs()
        self._rebuild_task_cards()
        self._schedule_save_preferences()
        return True

