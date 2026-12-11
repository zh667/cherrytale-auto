from __future__ import annotations

from collections.abc import Callable

from PIL import Image
from PySide6.QtCore import Property, QEasingCurve, QPropertyAnimation, QSize, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from cherrytale_auto.ui.theme import DARK_TOKENS, ThemeTokens, codex_icon, codex_pixmap


def pil_to_qpixmap(pil_img: Image.Image, max_w: int, max_h: int) -> QPixmap:
    rgb = pil_img.convert("RGB")
    qimg = QImage(rgb.tobytes("raw", "RGB"), rgb.width, rgb.height, rgb.width * 3, QImage.Format.Format_RGB888).copy()
    return QPixmap.fromImage(qimg).scaled(
        max_w, max_h, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
    )


class CodexSwitch(QWidget):
    """iOS / Codex / BAAS-Tauri 40x22 animated pill toggle switch."""

    toggled = Signal(bool)

    def __init__(
        self,
        checked: bool = False,
        *,
        locked: bool = False,
        tokens: ThemeTokens = DARK_TOKENS,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._checked = bool(checked)
        self._locked = locked
        self._tokens = tokens
        self._offset = 20.0 if self._checked else 2.0
        self.setFixedSize(40, 22)
        self.setCursor(
            Qt.CursorShape.ForbiddenCursor if locked else Qt.CursorShape.PointingHandCursor
        )

        self._anim = QPropertyAnimation(self, b"thumbOffset", self)
        self._anim.setDuration(150)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def _get_offset(self) -> float:
        return self._offset

    def _set_offset(self, val: float) -> None:
        self._offset = val
        self.update()

    thumbOffset = Property(float, _get_offset, _set_offset)

    def isChecked(self) -> bool:
        return self._checked

    def setChecked(self, value: bool, *, emit: bool = False) -> None:
        val = True if self._locked else bool(value)
        if self._checked == val:
            self._offset = 20.0 if val else 2.0
            self.update()
            return
        self._checked = val
        self._anim.stop()
        self._anim.setStartValue(self._offset)
        self._anim.setEndValue(20.0 if val else 2.0)
        self._anim.start()
        if emit:
            self.toggled.emit(self._checked)

    def set_tokens(self, tokens: ThemeTokens) -> None:
        self._tokens = tokens
        self.update()

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        if not self._locked and event.button() == Qt.MouseButton.LeftButton:
            self.setChecked(not self._checked, emit=True)
        super().mousePressEvent(event)

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)

        if self._locked:
            track = QColor(self._tokens.success)
            track.setAlpha(185)
        elif self._checked:
            track = QColor(self._tokens.accent)
        else:
            track = QColor(self._tokens.switch_off)

        p.setBrush(track)
        p.drawRoundedRect(0, 0, self.width(), self.height(), 11, 11)

        thumb = QColor("#FFFFFF")
        if self._locked:
            thumb.setAlpha(235)
        p.setBrush(thumb)
        p.drawEllipse(int(round(self._offset)), 2, 18, 18)
        p.end()


class SearchPillInput(QFrame):
    """Full-pill search box with inline Lucide vector magnifying glass and clear button."""

    textChanged = Signal(str)

    def __init__(
        self,
        placeholder: str = "搜索...",
        *,
        tokens: ThemeTokens = DARK_TOKENS,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._tokens = tokens
        self.setFixedHeight(36)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(13, 0, 10, 0)
        lay.setSpacing(8)

        self._icon_lbl = QLabel(self)
        self._icon_lbl.setFixedSize(16, 16)
        lay.addWidget(self._icon_lbl)

        self.edit = QLineEdit(self)
        self.edit.setPlaceholderText(placeholder)
        self.edit.setFrame(False)
        self.edit.setClearButtonEnabled(True)
        self.edit.textChanged.connect(self.textChanged.emit)
        lay.addWidget(self.edit, 1)

        self.set_tokens(tokens)

    def text(self) -> str:
        return self.edit.text()

    def setText(self, val: str) -> None:
        self.edit.setText(val)

    def clear(self) -> None:
        self.edit.clear()

    def set_tokens(self, tokens: ThemeTokens) -> None:
        self._tokens = tokens
        self._icon_lbl.setPixmap(codex_pixmap("search", tokens.text_muted, 15))
        self.setStyleSheet(
            f"SearchPillInput {{ background-color: {tokens.input_bg}; "
            f"border: 1px solid {tokens.border}; border-radius: 18px; }}"
            f"SearchPillInput QLineEdit {{ background: transparent; border: none; padding: 0px; "
            f"color: {tokens.text_primary}; }}"
        )


class CodexSegmented(QFrame):
    """Clean pill segmented switcher (e.g., 首次开图 vs 后续日常刷取)."""

    changed = Signal(str)

    def __init__(
        self,
        items: list[tuple[str, str]],
        *,
        tokens: ThemeTokens = DARK_TOKENS,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._tokens = tokens
        self._buttons: dict[str, QPushButton] = {}
        self._current_key = items[0][0] if items else ""
        self.setFixedHeight(36)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(3, 3, 3, 3)
        lay.setSpacing(3)

        for key, label in items:
            btn = QPushButton(label, self)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFixedHeight(28)
            btn.clicked.connect(lambda _=False, k=key: self.set_current(k, emit=True))
            lay.addWidget(btn, 1)
            self._buttons[key] = btn

        self.set_tokens(tokens)

    def current_key(self) -> str:
        return self._current_key

    def set_option_enabled(self, key: str, enabled: bool) -> None:
        if key in self._buttons:
            self._buttons[key].setEnabled(enabled)
            self._refresh_styles()

    def set_current(self, key: str, *, emit: bool = False) -> None:
        if key not in self._buttons or not self._buttons[key].isEnabled():
            return
        changed = self._current_key != key
        self._current_key = key
        self._refresh_styles()
        if changed and emit:
            self.changed.emit(key)

    def set_tokens(self, tokens: ThemeTokens) -> None:
        self._tokens = tokens
        self._refresh_styles()

    def _refresh_styles(self) -> None:
        t = self._tokens
        self.setStyleSheet(
            f"CodexSegmented {{ background-color: {t.input_bg}; "
            f"border: 1px solid {t.border}; border-radius: 10px; }}"
        )
        for key, btn in self._buttons.items():
            active = key == self._current_key
            if not btn.isEnabled():
                btn.setStyleSheet(
                    f"QPushButton {{ background: transparent; color: {t.text_muted}; "
                    "border: none; border-radius: 7px; font-size: 12.5px; }}"
                )
            elif active:
                btn.setStyleSheet(
                    f"QPushButton {{ background-color: {t.surface_active}; color: {t.text_primary}; "
                    f"border: 1px solid {t.border_strong}; border-radius: 7px; "
                    "font-weight: 600; font-size: 12.5px; }}"
                )
            else:
                btn.setStyleSheet(
                    f"QPushButton {{ background: transparent; color: {t.text_secondary}; "
                    "border: none; border-radius: 7px; font-weight: 500; font-size: 12.5px; }}"
                    f"QPushButton:hover {{ color: {t.text_primary}; }}"
                )


class CodexChipGroup(QWidget):
    """Clean multi-select checkable pill chips (replaces ugly grids of raw checkboxes)."""

    changed = Signal()

    def __init__(
        self,
        options: list[tuple[str, str]],
        selected_keys: set[str] | None = None,
        *,
        columns: int = 4,
        tokens: ThemeTokens = DARK_TOKENS,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._tokens = tokens
        self._selected: set[str] = set(selected_keys or set())
        self._buttons: dict[str, QPushButton] = {}

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(6)

        row_lay: QHBoxLayout | None = None
        for idx, (key, label) in enumerate(options):
            if idx % columns == 0:
                if row_lay is not None:
                    row_lay.addStretch(1)
                row_lay = QHBoxLayout()
                row_lay.setContentsMargins(0, 0, 0, 0)
                row_lay.setSpacing(6)
                outer.addLayout(row_lay)
            btn = QPushButton(label, self)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFixedHeight(28)
            btn.clicked.connect(lambda _=False, k=key: self.toggle_key(k))
            assert row_lay is not None
            row_lay.addWidget(btn)
            self._buttons[key] = btn
        if row_lay is not None:
            row_lay.addStretch(1)

        self.set_tokens(tokens)

    def toggle_key(self, key: str) -> None:
        if key in self._selected:
            self._selected.remove(key)
        else:
            self._selected.add(key)
        self._refresh()
        self.changed.emit()

    def selected_keys(self) -> list[str]:
        return [k for k in self._buttons if k in self._selected]

    def set_selected_keys(self, keys: set[str], *, emit: bool = False) -> None:
        self._selected = set(keys)
        self._refresh()
        if emit:
            self.changed.emit()

    def select_all(self) -> None:
        self.set_selected_keys(set(self._buttons.keys()), emit=True)

    def set_tokens(self, tokens: ThemeTokens) -> None:
        self._tokens = tokens
        self._refresh()

    def _refresh(self) -> None:
        t = self._tokens
        for key, btn in self._buttons.items():
            on = key in self._selected
            if on:
                btn.setStyleSheet(
                    f"QPushButton {{ background-color: {t.accent_soft}; color: {t.text_primary}; "
                    f"border: 1px solid {t.accent}; border-radius: 14px; padding: 0 12px; "
                    "font-size: 12px; font-weight: 600; }}"
                )
            else:
                btn.setStyleSheet(
                    f"QPushButton {{ background-color: {t.input_bg}; color: {t.text_muted}; "
                    f"border: 1px solid {t.border}; border-radius: 14px; padding: 0 12px; "
                    "font-size: 12px; font-weight: 500; }}"
                    f"QPushButton:hover {{ color: {t.text_primary}; border-color: {t.border_strong}; }}"
                )


class ScrollContentWidget(QWidget):
    """Scroll-area host widget that disables top-level heightForWidth compression in Qt6."""

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return False


class SettingsGroupCard(QFrame):
    """BAAS settings-general.png grouped rounded card with 1px internal row hairlines."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("CodexCard")
        self._vbox = QVBoxLayout(self)
        self._vbox.setContentsMargins(0, 2, 0, 2)
        self._vbox.setSpacing(0)
        self._entries: list[tuple[QFrame | None, QWidget]] = []

    def add_row(
        self,
        title: str,
        subtitle: str = "",
        control: QWidget | None = None,
        *,
        tokens: ThemeTokens = DARK_TOKENS,
    ) -> QWidget:
        line: QFrame | None = None
        if self._entries:
            line = QFrame(self)
            line.setObjectName("Hairline")
            self._vbox.addWidget(line)

        row = QWidget(self)
        row.setMinimumHeight(54)
        row.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        lay = QHBoxLayout(row)
        lay.setContentsMargins(18, 13, 18, 13)
        lay.setSpacing(16)

        txt_col = QVBoxLayout()
        txt_col.setContentsMargins(0, 0, 0, 0)
        txt_col.setSpacing(2)
        lbl_t = QLabel(title, row)
        lbl_t.setStyleSheet("font-size: 13.5px; font-weight: 600;")
        txt_col.addWidget(lbl_t)
        if subtitle:
            lbl_s = QLabel(subtitle, row)
            lbl_s.setWordWrap(True)
            lbl_s.setStyleSheet(f"font-size: 12px; color: {tokens.text_muted};")
            txt_col.addWidget(lbl_s)

        lay.addLayout(txt_col, 1)
        if control is not None:
            lay.addWidget(control, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        self._vbox.addWidget(row)
        self._entries.append((line, row))
        return row

    def add_block(self, widget: QWidget) -> QWidget:
        line: QFrame | None = None
        if self._entries:
            line = QFrame(self)
            line.setObjectName("Hairline")
            self._vbox.addWidget(line)
        wrap = QWidget(self)
        wrap.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        lay = QVBoxLayout(wrap)
        lay.setContentsMargins(18, 12, 18, 12)
        lay.addWidget(widget)
        wrap.setMinimumHeight(widget.sizeHint().height() + 24)
        self._vbox.addWidget(wrap)
        self._entries.append((line, wrap))
        return wrap

    def set_row_visible(self, target_row: QWidget, visible: bool) -> None:
        """Show or hide a row while keeping 1px internal hairlines clean without double lines."""
        target_row.setVisible(visible)
        seen_visible = False
        for line, row in self._entries:
            row_vis = not row.isHidden()
            if line is not None:
                line.setVisible(row_vis and seen_visible)
            if row_vis:
                seen_visible = True
        self._vbox.activate()
        self.updateGeometry()


class ActivityRailButton(QPushButton):
    """36x36 rounded-9px monochrome vector icon button in the 48px far-left rail."""

    def __init__(
        self,
        icon_name: str,
        tooltip: str,
        *,
        tokens: ThemeTokens = DARK_TOKENS,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._icon_name = icon_name
        self._tokens = tokens
        self._selected = False
        self.setToolTip(tooltip)
        self.setFixedSize(36, 36)
        self.setIconSize(QSize(18, 18))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._refresh()

    def set_selected(self, selected: bool) -> None:
        self._selected = selected
        self._refresh()

    def set_tokens(self, tokens: ThemeTokens) -> None:
        self._tokens = tokens
        self._refresh()

    def _refresh(self) -> None:
        t = self._tokens
        fg = t.text_primary if self._selected else t.text_muted
        self.setIcon(codex_icon(self._icon_name, fg, 18))
        bg = t.surface_active if self._selected else "transparent"
        self.setStyleSheet(
            f"QPushButton {{ background-color: {bg}; border: none; border-radius: 9px; }}"
            f"QPushButton:hover {{ background-color: {t.surface_active if self._selected else t.surface_hover}; }}"
        )


class SidebarNavButton(QPushButton):
    """Rounded-8px item inside the 216px secondary navigation sidebar."""

    def __init__(
        self,
        label: str,
        icon_name: str | None = None,
        *,
        tokens: ThemeTokens = DARK_TOKENS,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(label, parent)
        self._icon_name = icon_name
        self._tokens = tokens
        self._selected = False
        self.setFixedHeight(34)
        self.setIconSize(QSize(15, 15))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._refresh()

    def set_selected(self, selected: bool) -> None:
        self._selected = selected
        self._refresh()

    def set_tokens(self, tokens: ThemeTokens) -> None:
        self._tokens = tokens
        self._refresh()

    def _refresh(self) -> None:
        t = self._tokens
        fg = t.text_primary if self._selected else t.text_secondary
        if self._icon_name:
            self.setIcon(codex_icon(self._icon_name, fg, 15))
        bg = t.surface_active if self._selected else "transparent"
        weight = "600" if self._selected else "500"
        self.setStyleSheet(
            f"QPushButton {{ background-color: {bg}; color: {fg}; border: none; "
            f"border-radius: 8px; text-align: left; padding: 0 11px; "
            f"font-size: 13px; font-weight: {weight}; }}"
            f"QPushButton:hover {{ background-color: {t.surface_active if self._selected else t.surface_hover}; "
            f"color: {t.text_primary}; }}"
        )


class StatusStripCard(QFrame):
    """BAAS details-home.png / scheduler-list.png 'Running Task | Upcoming Tasks' strip."""

    def __init__(
        self,
        *,
        on_open_report: Callable[[], None] | None = None,
        tokens: ThemeTokens = DARK_TOKENS,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("CodexCard")
        self._tokens = tokens
        self.setFixedHeight(46)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 0, 12, 0)
        lay.setSpacing(10)

        self._dot = QLabel(self)
        self._dot.setFixedSize(10, 10)
        lay.addWidget(self._dot)

        self._lbl_run_key = QLabel("当前任务", self)
        lay.addWidget(self._lbl_run_key)

        self.lbl_running = QLabel("待机中", self)
        lay.addWidget(self.lbl_running)

        lay.addSpacing(14)

        self._lbl_up_key = QLabel("队列任务", self)
        lay.addWidget(self._lbl_up_key)

        self.lbl_upcoming = QLabel("暂无排队任务", self)
        self.lbl_upcoming.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        lay.addWidget(self.lbl_upcoming, 1)

        self.lbl_metrics = QLabel("通关 0 · 跳三星 0 · 拦截 0", self)
        lay.addWidget(self.lbl_metrics)

        self.btn_report = QPushButton(self)
        self.btn_report.setObjectName("IconToolBtn")
        self.btn_report.setFixedSize(28, 28)
        self.btn_report.setIconSize(QSize(15, 15))
        self.btn_report.setToolTip("查看详细执行战报")
        self.btn_report.setCursor(Qt.CursorShape.PointingHandCursor)
        if on_open_report is not None:
            self.btn_report.clicked.connect(on_open_report)
        lay.addWidget(self.btn_report)

        self._dot_mode = "idle"
        self.set_tokens(tokens)

    def set_status(self, running_text: str, upcoming_text: str, *, mode: str = "idle") -> None:
        self.lbl_running.setText(running_text)
        self.lbl_upcoming.setText(upcoming_text)
        self._dot_mode = mode
        self._refresh_dot()

    def set_metrics(self, cleared: int, skipped: int, blocks: int) -> None:
        self.lbl_metrics.setText(f"通关 {cleared} · 跳三星 {skipped} · 拦截 {blocks}")

    def set_tokens(self, tokens: ThemeTokens) -> None:
        self._tokens = tokens
        self._lbl_run_key.setStyleSheet(f"font-weight: 600; font-size: 12.5px; color: {tokens.text_secondary};")
        self._lbl_up_key.setStyleSheet(f"font-weight: 600; font-size: 12.5px; color: {tokens.text_secondary};")
        self.lbl_running.setStyleSheet(f"font-size: 12.5px; color: {tokens.text_muted};")
        self.lbl_upcoming.setStyleSheet(f"font-size: 12.5px; color: {tokens.text_muted};")
        self.lbl_metrics.setStyleSheet(
            f"font-size: 11.5px; color: {tokens.text_muted}; "
            f"background-color: {tokens.surface_raised}; border-radius: 10px; padding: 3px 9px;"
        )
        self.btn_report.setIcon(codex_icon("file_text", tokens.text_muted, 15))
        self._refresh_dot()

    def _refresh_dot(self) -> None:
        t = self._tokens
        if self._dot_mode == "running":
            self._dot.setStyleSheet(f"background-color: {t.accent}; border-radius: 5px;")
            self.lbl_running.setStyleSheet(f"font-size: 12.5px; font-weight: 600; color: {t.text_primary};")
        elif self._dot_mode == "alert":
            self._dot.setStyleSheet(f"background-color: {t.warning}; border-radius: 5px;")
            self.lbl_running.setStyleSheet(f"font-size: 12.5px; font-weight: 600; color: {t.warning};")
        else:
            self._dot.setStyleSheet(
                f"background: transparent; border: 1.5px solid {t.text_muted}; border-radius: 5px;"
            )
            self.lbl_running.setStyleSheet(f"font-size: 12.5px; color: {t.text_muted};")
