"""Controls that give their text room when the window has room.

Fixed widths cut text that a bigger window could have shown (2026-12-13: the arena fallback
choice was cut at every window size, the window list combo showed a third of the title). These
size to their text, shrink when the space is not there, and show the whole text as a tooltip.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QSize, Qt
from PySide6.QtWidgets import QLabel, QSizePolicy, QWidget
from qfluentwidgets import ComboBox, LineEdit

# Room the combo box needs besides its text: padding left and the arrow on the right.
COMBO_CHROME = 48


class FitComboBox(ComboBox):
    """As wide as its longest item (up to ``max_w``); can shrink to ``min_w`` in a narrow row."""

    def __init__(self, parent: QWidget | None = None, *, min_w: int = 160, max_w: int = 560) -> None:
        super().__init__(parent)
        self._min_w = min_w
        self._max_w = max_w
        self.setMinimumWidth(min_w)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self._refit()

    def preferred_width(self) -> int:
        fm = self.fontMetrics()
        texts = [self.itemText(i) for i in range(self.count())] or [self.currentText()]
        longest = max((fm.horizontalAdvance(t) for t in texts), default=0)
        return max(self._min_w, min(self._max_w, longest + COMBO_CHROME))

    def _refit(self) -> None:
        self.setMaximumWidth(self.preferred_width())
        self.updateGeometry()

    def text_cut(self) -> bool:
        """The current text does not fit at the current width (the box then clips it)."""
        return self.fontMetrics().horizontalAdvance(self.currentText()) + COMBO_CHROME > self.width()

    def event(self, e) -> bool:  # type: ignore[override]
        # decided when the pointer rests on it: width and font are final then
        if e.type() == QEvent.Type.ToolTip:
            self.setToolTip(self.currentText() if self.text_cut() else "")
        return super().event(e)

    def addItem(self, *args, **kwargs) -> None:  # type: ignore[override]
        super().addItem(*args, **kwargs)
        self._refit()

    def addItems(self, texts) -> None:  # type: ignore[override]
        super().addItems(texts)
        self._refit()

    def clear(self) -> None:  # type: ignore[override]
        super().clear()
        self._refit()

    def sizeHint(self) -> QSize:  # type: ignore[override]
        return QSize(self.preferred_width(), super().sizeHint().height())

    def minimumSizeHint(self) -> QSize:  # type: ignore[override]
        return QSize(self._min_w, super().minimumSizeHint().height())


def fit_line_edit(ed: LineEdit, *, pref: int = 320, min_w: int = 180, max_w: int = 720) -> LineEdit:
    """A text box that starts at ``pref`` and grows with the row (paths and web addresses)."""
    ed.setMinimumWidth(min_w)
    ed.setMaximumWidth(max_w)
    ed.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    ed.setProperty("fit_pref_width", pref)
    return ed


class _Elider(QObject):
    def __init__(self, label: QLabel, text: str) -> None:
        super().__init__(label)
        self.label = label
        self.text = text

    def apply(self) -> None:
        lab = self.label
        shown = lab.fontMetrics().elidedText(self.text, Qt.TextElideMode.ElideRight, max(lab.width(), 0))
        lab.blockSignals(True)
        QLabel.setText(lab, shown)
        lab.blockSignals(False)
        lab.setToolTip("" if shown == self.text else self.text)

    def eventFilter(self, obj, ev) -> bool:  # type: ignore[override]
        if obj is self.label and ev.type() == QEvent.Type.Resize:
            self.apply()
        return False


def elide_label(label: QLabel, text: str) -> None:
    """Show as much of ``text`` as fits (``…`` and a tooltip when cut); more as the label widens."""
    el = getattr(label, "_elider", None)
    if el is None:
        label.setWordWrap(False)
        label.setMinimumWidth(1)
        label.setSizePolicy(QSizePolicy.Policy.Ignored, label.sizePolicy().verticalPolicy())
        el = _Elider(label, text)
        label._elider = el  # type: ignore[attr-defined]
        label.installEventFilter(el)
    el.text = text
    el.apply()


def full_text(label: QLabel) -> str:
    """The whole text of a label, elided or not."""
    el = getattr(label, "_elider", None)
    return el.text if el is not None else label.text()
