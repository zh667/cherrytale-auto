"""Text in the tool's own window fits, or shows more as the window grows.

2026-12-13: fixed-width boxes cut text at every window size (the arena fallback choice, the
window list), card descriptions ran under the expand arrow at 1180 wide, and the 700 px minimum
height did not fit a 1920x1080 screen at 150 % (1280x720, about 680 above the taskbar).
"""

from __future__ import annotations

import unittest

from PySide6.QtCore import QEvent, QPoint, QRect, Qt
from PySide6.QtGui import QTextDocument
from PySide6.QtWidgets import QAbstractButton, QAbstractScrollArea, QApplication, QLabel, QScrollArea, QWidget

from cherrytale_auto.ui.app import MIN_WINDOW_H, MIN_WINDOW_W, TASK_TITLES, CherryTaleAutoApp
from cherrytale_auto.ui.daily_task_panels import ValueBox
from cherrytale_auto.ui.fit import FitComboBox
from cherrytale_auto.ui.task_settings import RowCard, SettingRow, combo, text

PAGES = ("queue", "report", "probe", "areas", "heroes", "settings")


def _plain(t: str) -> str:
    if "<" in t and ">" in t:
        d = QTextDocument()
        d.setHtml(t)
        return d.toPlainText()
    return t


def _shown_part(win: QWidget, wd: QWidget) -> QRect:
    r = QRect(wd.mapTo(win, QPoint(0, 0)), wd.size())
    p = wd.parentWidget()
    while p is not None and p is not win:
        r = r.intersected(QRect(p.mapTo(win, QPoint(0, 0)), p.size()))
        p = p.parentWidget()
    return r.intersected(QRect(0, 0, win.width(), win.height()))


def _in_scroll(wd: QWidget) -> bool:
    p = wd.parentWidget()
    while p is not None:
        if isinstance(p, QAbstractScrollArea):
            return True
        p = p.parentWidget()
    return False


def cut_text(win: QWidget, where: str) -> list[str]:
    """Visible text that does not fit its widget or runs past what the window shows sideways.

    Text shortened with … is fine when its tooltip has the whole text; a label showing only …
    is not."""
    bad: list[str] = []
    for wd in win.findChildren(QWidget):
        if not wd.isVisibleTo(win) or wd.width() <= 0:
            continue
        cut = False
        if isinstance(wd, QLabel):
            t = _plain(wd.text()).strip()
            if not t or (wd.pixmap() is not None and not wd.pixmap().isNull()):
                continue
            cr = wd.contentsRect()
            if t.endswith(("…", "...")):
                cut = len(t.rstrip("….").strip()) < 4 or not wd.toolTip()
            elif wd.wordWrap():
                cut = wd.heightForWidth(cr.width()) > cr.height() + 2
            else:
                cut = max(wd.fontMetrics().horizontalAdvance(line) for line in t.splitlines()) > cr.width() + 1
        elif isinstance(wd, FitComboBox):
            t = wd.currentText().strip()
            cut = bool(t) and wd.text_cut()
        elif isinstance(wd, QAbstractButton):
            t = wd.text().strip()
            cut = bool(t) and wd.sizeHint().width() > wd.width() + 1
        else:
            continue
        full = QRect(wd.mapTo(win, QPoint(0, 0)), wd.size())
        shown = _shown_part(win, wd)
        sideways = not shown.isEmpty() and shown.width() + 2 < full.width() and full.width() > 10
        unreachable = shown.isEmpty() and not _in_scroll(wd)
        if cut or sideways or unreachable:
            bad.append(f"{where}: {type(wd).__name__} {t[:40]!r} width {wd.width()}")
    return bad


class TestTextFits(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._qt = QApplication.instance() or QApplication([])

    def _window(self, w: int, h: int) -> CherryTaleAutoApp:
        app = CherryTaleAutoApp(auto_poll=False, persist_settings=False)
        app.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        app.show()
        app.resize(w, h)

        def close() -> None:
            app.close()
            app.deleteLater()
            QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

        self.addCleanup(close)
        return app

    @staticmethod
    def _settle(app: CherryTaleAutoApp) -> None:
        for _ in range(4):
            QApplication.processEvents()
        for card in app.findChildren(RowCard):
            if card.isVisibleTo(app):
                card.setExpand(True)
        for sa in app.findChildren(QScrollArea):
            sa.verticalScrollBar().setValue(0)
        for _ in range(6):
            QApplication.processEvents()
        app.grab()  # paint once, as the screen would

    def _every_page(self, app: CherryTaleAutoApp) -> list[str]:
        bad: list[str] = []
        app.switch_tab("home")
        for key in TASK_TITLES:
            app.select_task(key)
            self._settle(app)
            bad += cut_text(app, f"home/{key}")
        for page in PAGES:
            app.switch_tab(page)
            self._settle(app)
            bad += cut_text(app, page)
        return bad

    def test_smallest_window_cuts_no_text(self) -> None:
        app = self._window(MIN_WINDOW_W, MIN_WINDOW_H)
        self.assertEqual((app.width(), app.height()), (MIN_WINDOW_W, MIN_WINDOW_H))
        self.assertEqual(self._every_page(app), [])

    def test_window_fits_a_1080p_screen_at_150_percent(self) -> None:
        # 1920x1080 at 150 %: 1280x720 logical, about 680 above the taskbar
        self.assertLessEqual(MIN_WINDOW_H, 680 - 40)  # and its title bar
        self.assertLessEqual(MIN_WINDOW_W, 1280)
        app = self._window(1280, 680)
        self.assertEqual(self._every_page(app), [])

    def test_remembered_size_larger_than_the_screen_is_shrunk_onto_it(self) -> None:
        app = self._window(MIN_WINDOW_W, MIN_WINDOW_H)
        avail = app.screen().availableGeometry()
        app.resize(avail.width() + 400, avail.height() + 400)
        app.move(avail.left() - 300, avail.top() - 300)
        app.fit_to_screen()
        g = app.frameGeometry()
        # as big as the screen allows, never below the minimum (the test screen may be tiny)
        self.assertEqual(app.width(), max(avail.width(), app.minimumWidth()))
        self.assertLessEqual(app.height(), max(avail.height(), app.minimumHeight()))
        self.assertLess(app.height(), avail.height() + 400)
        self.assertGreaterEqual(g.left(), avail.left())
        self.assertGreaterEqual(g.top(), avail.top())

    def test_choices_widen_to_their_longest_item_and_shrink_with_a_tooltip(self) -> None:
        long = "挑全场最低战力打完日常次数（最优收益）"
        cb = combo(ValueBox(long), ["短的", long])
        self.addCleanup(cb.deleteLater)
        need = cb.fontMetrics().horizontalAdvance(long)
        self.assertGreater(cb.sizeHint().width(), need)  # all of it when there is room
        cb.resize(cb.sizeHint().width(), 33)
        self.assertFalse(cb.text_cut())
        cb.resize(need // 2, 33)  # a narrow row
        self.assertTrue(cb.text_cut())
        cb.event(QEvent(QEvent.Type.ToolTip))
        self.assertEqual(cb.toolTip(), long)
        cb.resize(cb.sizeHint().width(), 33)
        cb.event(QEvent(QEvent.Type.ToolTip))
        self.assertEqual(cb.toolTip(), "")

    def test_text_boxes_take_the_row_when_below(self) -> None:
        row = SettingRow("Chrome 程序", "说明", text(ValueBox(""), "自动查找"))
        self.addCleanup(row.deleteLater)
        row.resize(900, 200)
        row.fit(900)
        row.layout().activate()
        self.assertGreaterEqual(row.bottom.indexOf(row.widget), 0)
        self.assertGreater(row.widget.width(), 600)  # not stuck at its old fixed 320

    def test_card_description_shortens_with_a_tooltip_then_shows_all(self) -> None:
        from qfluentwidgets import FluentIcon

        desc = "每日 01:00~23:00 免费挑战 5 次，顺手领取全服讨伐宝箱"
        card = RowCard(FluentIcon.GAME, "失控炼成阵", desc)
        card.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        card.show()
        self.addCleanup(card.deleteLater)
        lbl = card.card.contentLabel
        card.resize(260, 70)
        QApplication.processEvents()
        self.assertTrue(lbl.text().endswith("…"))
        self.assertGreater(len(lbl.text()), 4)  # some of it, not just …
        self.assertEqual(lbl.toolTip(), desc)
        card.resize(900, 70)
        QApplication.processEvents()
        self.assertEqual(lbl.text(), desc)
        self.assertEqual(lbl.toolTip(), "")

    def test_report_dialog_shows_the_whole_stop_reason_and_an_honest_pill(self) -> None:
        from cherrytale_auto.domain.daily_models import ExecutionReport
        from cherrytale_auto.domain.models import StopReason
        from cherrytale_auto.ui.report_dialog import ExecutionReportDialog, pill_style
        from cherrytale_auto.ui.theme import DARK_TOKENS

        rep = ExecutionReport(
            headline_status="任务已暂停/拦截", stop_reason_zh=StopReason.VIEWPORT_INCOMPLETE.zh_label, elapsed_sec=65
        )
        dlg = ExecutionReportDialog(rep)
        dlg.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        dlg.show()
        self.addCleanup(dlg.deleteLater)
        for _ in range(4):
            QApplication.processEvents()
        self.assertEqual(cut_text(dlg, "report"), [])

        def pill(headline: str, alert: bool = False) -> str:
            r = ExecutionReport(headline_status=headline)
            r.is_alert = alert
            return pill_style(r, DARK_TOKENS)[0]

        self.assertEqual(pill("任务已完成"), "执行完成")
        self.assertEqual(pill("体力耗尽安全收尾"), "执行完成")
        self.assertEqual(pill("任务已暂停/拦截"), "已停止")  # stuck, tick limit: not "done"
        self.assertEqual(pill("已手动停止"), "已停止")
        self.assertEqual(pill("任务已暂停/拦截", alert=True), "需要注意")


if __name__ == "__main__":
    unittest.main()
