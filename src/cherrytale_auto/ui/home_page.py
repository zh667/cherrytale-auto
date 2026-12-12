"""Home page: MAA-style three columns (tasks | settings of the selected task | status and log)."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget
from qfluentwidgets import CaptionLabel, SingleDirectionScrollArea, SubtitleLabel

from cherrytale_auto.ui.fit import elide_label
from cherrytale_auto.ui.run_panel import RunPanel
from cherrytale_auto.ui.task_list import TaskListPanel
from cherrytale_auto.ui.task_settings import TASK_SUBTITLES, build_task_settings


class SettingsColumn(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        # wide enough for the longest choice (素材「一键扫荡已三星关卡（极速零损耗）」) in the
        # smallest window: task list 300 + this + run panel 380 fill 1180 less the navigation bar
        self.setMinimumWidth(450)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 0, 18)
        lay.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(10)
        self.lbl_title = SubtitleLabel("", self)
        self.lbl_sub = CaptionLabel("", self)
        self.lbl_sub.setTextColor(QColor(130, 130, 130), QColor(150, 150, 150))
        head.addWidget(self.lbl_title)
        head.addWidget(self.lbl_sub, 1, Qt.AlignmentFlag.AlignBottom)
        lay.addLayout(head)
        self.scroll = SingleDirectionScrollArea(self, orient=Qt.Orientation.Vertical)
        self.scroll.setWidgetResizable(True)
        self.scroll.setStyleSheet("QScrollArea{background:transparent;border:none;}")
        lay.addWidget(self.scroll, 1)
        self.host: QWidget | None = None
        self.key = ""

    def show_task(self, key: str, title: str, app: Any) -> None:
        self.key = key
        self.lbl_title.setText(title)
        elide_label(self.lbl_sub, TASK_SUBTITLES.get(key, ""))
        host = build_task_settings(key, app)
        host.setStyleSheet("background:transparent;")
        old = self.scroll.takeWidget()
        if old is not None:
            old.deleteLater()
        self.scroll.setWidget(host)
        self.host = host


class HomePage(QWidget):
    def __init__(self, *, task_panel: TaskListPanel, run_panel: RunPanel, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("home")
        self.task_panel = task_panel
        self.settings_col = SettingsColumn(self)
        self.run_panel = run_panel
        self.run_panel.setMinimumWidth(380)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        # the task list widens a little with the window, so its summaries show more
        lay.addWidget(task_panel, 60)
        lay.addWidget(self.settings_col, 100)
        lay.addWidget(run_panel, 125)
