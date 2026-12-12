"""「导出问题包」: ask what to include, write the zip, show where it went."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QWidget
from qfluentwidgets import (
    BodyLabel,
    CaptionLabel,
    CheckBox,
    InfoBar,
    InfoBarPosition,
    MessageBoxBase,
    PlainTextEdit,
    PushButton,
    SubtitleLabel,
)

from cherrytale_auto.application import BundlePlan, BundleResult, collect, export_problem_bundle


def _mb(n: int) -> str:
    return f"{n / 1024 / 1024:.1f} MB" if n >= 1024 * 1024 else f"{max(n, 1) // 1024 or 1} KB"


def describe_plan(plan: BundlePlan) -> str:
    """One paragraph telling the user what the zip will contain."""
    if not plan.runs:
        return "还没有运行记录。问题包里只有系统信息、游戏窗口信息和设置。"
    first, last = plan.runs[-1].started, plan.runs[0].started
    span = f"{first:%m-%d %H:%M}" if first == last else f"{first:%m-%d %H:%M} ～ {last:%m-%d %H:%M}"
    reports = sum(len(r.reports) for r in plan.runs)
    return (
        f"最近 {len(plan.runs)} 次运行（{span}）的日志和 {reports} 份战报，"
        "外加系统信息、游戏窗口大小和当时的设置。日志里你电脑用户文件夹的路径会被换掉。"
    )


class BundleDialog(MessageBoxBase):
    def __init__(self, parent: QWidget, plan: BundlePlan) -> None:
        super().__init__(parent)
        self.plan = plan
        self.viewLayout.addWidget(SubtitleLabel("导出问题包", self))
        intro = BodyLabel(describe_plan(plan), self)
        intro.setWordWrap(True)
        self.viewLayout.addWidget(intro)

        scenes = plan.scene_count()
        self.cb_images = CheckBox(f"带上停机现场截图（{scenes} 处，约 {_mb(plan.image_bytes())}）", self)
        self.cb_images.setChecked(scenes > 0)
        self.cb_images.setEnabled(scenes > 0)
        self.viewLayout.addWidget(self.cb_images)
        hint = CaptionLabel("截图和日志里可能看得到你的游戏昵称（识字时读到的）。问题包最大 30 MB，超了会先去掉最旧的截图。", self)
        hint.setWordWrap(True)
        self.viewLayout.addWidget(hint)

        self.note = PlainTextEdit(self)
        self.note.setPlaceholderText("出了什么问题？比如：在哪个界面卡住、点错了什么（可以不填）")
        self.note.setFixedHeight(96)
        self.viewLayout.addWidget(self.note)

        self.yesButton.setText("导出")
        self.cancelButton.setText("取消")
        self.widget.setMinimumWidth(460)


def show_in_folder(path: Path) -> None:
    """Open Explorer with the file selected."""
    try:
        subprocess.Popen(["explorer", "/select,", str(path)])  # noqa: S603,S607 - fixed program
    except OSError:
        os.startfile(str(path.parent))  # type: ignore[attr-defined]


def run_bundle_export(
    parent: QWidget,
    *,
    ask: Callable[[BundleDialog], bool] = lambda d: bool(d.exec()),
    export: Callable[..., BundleResult] | None = None,
    reveal: Callable[[Path], None] | None = None,
) -> BundleResult | None:
    """Whole flow behind the button. ``ask``/``export``/``reveal`` are swappable for tests."""
    dlg = BundleDialog(parent, collect())
    if not ask(dlg):
        return None
    QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        result = (export or export_problem_bundle)(note=dlg.note.toPlainText(), include_images=dlg.cb_images.isChecked())
    except Exception as exc:  # disk full, permission… say so instead of crashing the window
        QApplication.restoreOverrideCursor()
        InfoBar.error("问题包没导出来", str(exc), parent=parent, position=InfoBarPosition.TOP, duration=6000)
        return None
    QApplication.restoreOverrideCursor()
    extra = f"，最旧的 {result.images_dropped} 个截图文件超出大小没放进去" if result.images_dropped else ""
    bar = InfoBar.success(
        "问题包已导出",
        f"{result.path.name}（{_mb(result.size)}{extra}）。把这个文件发给开发者就行。",
        parent=parent,
        position=InfoBarPosition.TOP,
        duration=8000,
    )
    btn = PushButton("打开所在文件夹", bar)
    btn.clicked.connect(lambda: (reveal or show_in_folder)(result.path))
    bar.addWidget(btn)
    return result
