from __future__ import annotations

import html
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from cherrytale_auto.application import ProbeReport, ReplayReport, get_captures_dir, replay_image
from cherrytale_auto.domain.catalog import CrusadeAreaInfo, CrusadeCatalog, load_crusade_catalog
from cherrytale_auto.ui.daily_task_panels import ValueBox
from cherrytale_auto.ui.theme import DARK_TOKENS, FONT_MONO, ThemeTokens
from cherrytale_auto.ui.widgets import SearchPillInput, pil_to_qpixmap


class InspectorPage(QWidget):
    """Unified Codex Inspector: Window Probe & Offline Replay + 90-Chapter Index + 300-Hero Table."""

    def __init__(
        self,
        *,
        target_area_var: ValueBox,
        on_select_target: Callable[[str], None],
        on_trigger_probe: Callable[[], None],
        on_trigger_capture: Callable[[], None],
        on_open_captures: Callable[[], None],
        on_open_logs: Callable[[], None],
        on_log: Callable[[str, str], None],
        tokens: ThemeTokens = DARK_TOKENS,
        catalog: CrusadeCatalog | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._tokens = tokens
        self._catalog = catalog or load_crusade_catalog()
        self._target_area_var = target_area_var
        self._on_select_target = on_select_target
        self._on_trigger_probe = on_trigger_probe
        self._on_trigger_capture = on_trigger_capture
        self._on_open_captures = on_open_captures
        self._on_open_logs = on_open_logs
        self._on_log = on_log
        self._recent_files: list[Path] = []
        self._displayed_areas: list[CrusadeAreaInfo] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(30, 24, 30, 24)
        root.setSpacing(0)

        self.stack = QStackedWidget(self)
        self.stack.addWidget(self._build_probe_subpage())
        self.stack.addWidget(self._build_areas_subpage())
        self.stack.addWidget(self._build_heroes_subpage())
        root.addWidget(self.stack, 1)

        self.refresh_recent_captures()
        self.refresh_areas()
        self.refresh_heroes()
        self.set_tokens(tokens)

    def set_section(self, key: str) -> None:
        idx = {"probe": 0, "areas": 1, "heroes": 2}.get(key, 0)
        self.stack.setCurrentIndex(idx)
        if key == "probe":
            self.refresh_recent_captures()
        elif key == "areas":
            self.refresh_areas()

    def _build_probe_subpage(self) -> QWidget:
        page = QWidget(self)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)

        hdr = QHBoxLayout()
        self.lbl_p_title = QLabel("窗口诊断与离线回放", page)
        hdr.addWidget(self.lbl_p_title)
        self.lbl_p_sub = QLabel("只读后台截图识别 1136×640 画布、落点准星与消费护栏判定", page)
        hdr.addWidget(self.lbl_p_sub)
        hdr.addStretch(1)

        btn_cap = QPushButton("采集校准截图", page)
        btn_cap.setObjectName("GhostBtn")
        btn_cap.clicked.connect(self._on_trigger_capture)
        hdr.addWidget(btn_cap)

        btn_probe = QPushButton("诊断当前窗口", page)
        btn_probe.setObjectName("AccentBtn")
        btn_probe.clicked.connect(self._on_trigger_probe)
        hdr.addWidget(btn_probe)
        lay.addLayout(hdr)

        # Replay Toolbar Card
        rep_bar = QFrame(page)
        rep_bar.setObjectName("CodexCard")
        rb_lay = QHBoxLayout(rep_bar)
        rb_lay.setContentsMargins(16, 10, 16, 10)
        rb_lay.setSpacing(10)

        self.lbl_rep_hint = QLabel("离线截图回放：", rep_bar)
        rb_lay.addWidget(self.lbl_rep_hint)

        self.cb_recent = QComboBox(rep_bar)
        rb_lay.addWidget(self.cb_recent, 1)

        btn_rep_sel = QPushButton("回放选中截图", rep_bar)
        btn_rep_sel.setObjectName("GhostBtn")
        btn_rep_sel.clicked.connect(self._replay_selected_recent)
        rb_lay.addWidget(btn_rep_sel)

        btn_browse = QPushButton("浏览图片...", rep_bar)
        btn_browse.setObjectName("GhostBtn")
        btn_browse.clicked.connect(self._browse_and_replay)
        rb_lay.addWidget(btn_browse)

        btn_dir = QPushButton("截图目录", rep_bar)
        btn_dir.setObjectName("SubtleTextBtn")
        btn_dir.clicked.connect(self._on_open_captures)
        rb_lay.addWidget(btn_dir)
        lay.addWidget(rep_bar)

        # Split Preview + Structured Verdict
        split = QHBoxLayout()
        split.setSpacing(14)

        pv_card = QFrame(page)
        pv_card.setObjectName("CodexCard")
        pv_lay = QVBoxLayout(pv_card)
        pv_lay.setContentsMargins(14, 12, 14, 14)
        self.lbl_img_hdr = QLabel("标注画面预览", pv_card)
        pv_lay.addWidget(self.lbl_img_hdr)
        self.lbl_probe_img = QLabel("点击右上角「诊断当前窗口」或上方「离线截图回放」查看标注画面", pv_card)
        self.lbl_probe_img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_probe_img.setMinimumHeight(290)
        pv_lay.addWidget(self.lbl_probe_img, 1)
        split.addWidget(pv_card, 3)

        vd_card = QFrame(page)
        vd_card.setObjectName("CodexCard")
        vd_lay = QVBoxLayout(vd_card)
        vd_lay.setContentsMargins(14, 12, 14, 14)
        self.lbl_vd_hdr = QLabel("状态机与护栏判定详情", vd_card)
        vd_lay.addWidget(self.lbl_vd_hdr)
        self.report_text = QTextEdit(vd_card)
        self.report_text.setReadOnly(True)
        vd_lay.addWidget(self.report_text, 1)
        split.addWidget(vd_card, 2)

        lay.addLayout(split, 1)
        return page

    def _build_areas_subpage(self) -> QWidget:
        page = QWidget(self)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)

        total_stages = sum(a.stage_count for a in self._catalog.areas)
        hdr = QHBoxLayout()
        self.lbl_a_title = QLabel("讨伐章节索引", page)
        hdr.addWidget(self.lbl_a_title)
        self.lbl_a_sub = QLabel(
            f"反编译 StageAreaData 核验：{len(self._catalog.areas)} 小章 · {total_stages} 关", page
        )
        hdr.addWidget(self.lbl_a_sub)
        hdr.addStretch(1)

        btn_clear = QPushButton("清除终点限制", page)
        btn_clear.setObjectName("GhostBtn")
        btn_clear.clicked.connect(self._clear_target)
        hdr.addWidget(btn_clear)

        btn_set = QPushButton("设为推图终点", page)
        btn_set.setObjectName("AccentBtn")
        btn_set.clicked.connect(self._apply_selected_as_target)
        hdr.addWidget(btn_set)
        lay.addLayout(hdr)

        bar = QHBoxLayout()
        bar.setSpacing(10)
        self.area_search = SearchPillInput("搜索章节代号、名称、解锁等级或三星元素...", tokens=self._tokens, parent=page)
        self.area_search.textChanged.connect(lambda _: self.refresh_areas())
        bar.addWidget(self.area_search, 1)

        self.cb_part_filter = QComboBox(page)
        self.cb_part_filter.setFixedWidth(130)
        self.cb_part_filter.addItems(["全部部数", "第一部", "第二部"])
        self.cb_part_filter.currentIndexChanged.connect(lambda _: self.refresh_areas())
        bar.addWidget(self.cb_part_filter)
        lay.addLayout(bar)

        self.lbl_target_hint = QLabel("", page)
        lay.addWidget(self.lbl_target_hint)

        card = QFrame(page)
        card.setObjectName("CodexCard")
        c_lay = QVBoxLayout(card)
        c_lay.setContentsMargins(1, 1, 1, 6)

        self.area_table = QTableWidget(0, 7, card)
        self.area_table.setHorizontalHeaderLabels(
            ["部数", "代号", "小章节名称", "解锁等级", "关卡数", "三星元素要求", "星数宝箱"]
        )
        self.area_table.verticalHeader().setVisible(False)
        self.area_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.area_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.area_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.area_table.setShowGrid(False)
        hh = self.area_table.horizontalHeader()
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        self.area_table.cellDoubleClicked.connect(lambda _r, _c: self._apply_selected_as_target())
        c_lay.addWidget(self.area_table, 1)
        lay.addWidget(card, 1)
        return page

    def _build_heroes_subpage(self) -> QWidget:
        page = QWidget(self)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)

        hdr = QHBoxLayout()
        self.lbl_h_title = QLabel("全角色属性表", page)
        hdr.addWidget(self.lbl_h_title)
        self.lbl_h_sub = QLabel(
            f"反编译 RoleInfoData 核验：{len(self._catalog.heroes)} 名角色 · 出战前零点击属性预判依据", page
        )
        hdr.addWidget(self.lbl_h_sub)
        hdr.addStretch(1)
        lay.addLayout(hdr)

        bar = QHBoxLayout()
        bar.setSpacing(10)
        self.hero_search = SearchPillInput("搜索角色简体名称、攻击类型或职业定位...", tokens=self._tokens, parent=page)
        self.hero_search.textChanged.connect(lambda _: self.refresh_heroes())
        bar.addWidget(self.hero_search, 1)

        self.cb_elem_filter = QComboBox(page)
        self.cb_elem_filter.setFixedWidth(130)
        self.cb_elem_filter.addItems(["全部属性", "火", "水", "风", "土", "光", "暗", "无"])
        self.cb_elem_filter.currentIndexChanged.connect(lambda _: self.refresh_heroes())
        bar.addWidget(self.cb_elem_filter)
        lay.addLayout(bar)

        card = QFrame(page)
        card.setObjectName("CodexCard")
        c_lay = QVBoxLayout(card)
        c_lay.setContentsMargins(1, 1, 1, 6)

        self.hero_table = QTableWidget(0, 4, card)
        self.hero_table.setHorizontalHeaderLabels(["角色名称", "元素属性", "攻击类型", "职业定位"])
        self.hero_table.verticalHeader().setVisible(False)
        self.hero_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.hero_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.hero_table.setShowGrid(False)
        self.hero_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        c_lay.addWidget(self.hero_table, 1)
        lay.addWidget(card, 1)
        return page

    def refresh_recent_captures(self) -> None:
        cap_dir = get_captures_dir()
        self.cb_recent.clear()
        if not cap_dir.exists():
            self._recent_files = []
            return
        raws = sorted(cap_dir.glob("*_raw.png"), key=lambda p: p.stat().st_mtime, reverse=True)[:20]
        self._recent_files = raws
        self.cb_recent.addItems([p.name for p in raws])

    def _replay_selected_recent(self) -> None:
        idx = self.cb_recent.currentIndex()
        if 0 <= idx < len(self._recent_files):
            self._run_replay_file(self._recent_files[idx])

    def _browse_and_replay(self) -> None:
        initial = str(get_captures_dir()) if get_captures_dir().exists() else "."
        picked, _ = QFileDialog.getOpenFileName(
            self, "选择离线回放截图", initial, "图片文件 (*.png *.jpg *.jpeg)"
        )
        if picked:
            self._run_replay_file(Path(picked))

    def _run_replay_file(self, image_path: Path) -> None:
        try:
            rep = replay_image(image_path)
            self.display_replay_report(rep)
            self._on_log("DRYRUN", f"离线回放 {image_path.name} → 【{rep.plan.state.zh_label}】{rep.plan.reason}")
        except Exception as exc:
            self._on_log("ERROR", f"离线回放失败 ({image_path.name}): {exc}")

    def _show_image_path(self, img_path: Path | None) -> None:
        if img_path is None or not img_path.exists():
            return
        pix = pil_to_qpixmap(Image.open(img_path), 560, 310)
        self.lbl_probe_img.setText("")
        self.lbl_probe_img.setPixmap(pix)

    def display_probe_report(self, rep: ProbeReport) -> None:
        self._show_image_path(rep.saved_paths.get("annotated") or rep.saved_paths.get("raw"))
        rows = [
            f"<b>目标窗口：</b>{html.escape(rep.selected.display_label() if rep.selected else '未找到')}",
            f"<b>画布定位：</b>{html.escape(rep.viewport_desc or '默认客户区')}",
            f"<b>有效像素：</b>{rep.non_black_ratio * 100:.1f}% · 识别 {rep.ocr_count} 处文字",
        ]
        self._append_verdict_html(rows, rep.plan, rep.guard_verdict, rep.star_conditions, rep.sample_texts)
        self.refresh_recent_captures()

    def display_replay_report(self, rep: ReplayReport) -> None:
        self._show_image_path(rep.saved_paths.get("annotated") or rep.image_path)
        rows = [
            f"<b>回放文件：</b>{html.escape(rep.image_path.name)}",
            f"<b>画布定位：</b>{html.escape(rep.viewport_desc)} · 识别 {rep.ocr_count} 处文字",
        ]
        self._append_verdict_html(rows, rep.plan, rep.guard_verdict, rep.star_conditions, rep.sample_texts)

    def _append_verdict_html(
        self,
        rows: list[str],
        plan: Any,
        verdict: Any,
        star_conditions: tuple[tuple[str, bool], ...],
        sample_texts: tuple[str, ...],
    ) -> None:
        t = self._tokens
        if plan is not None:
            coord = f" → 坐标 {plan.target_px}" if plan.target_px else ""
            rows.append(
                f'<span style="color:{t.success}; font-weight:600;">'
                f"界面判定：{html.escape(plan.state.zh_label)} → {html.escape(plan.kind.zh_label)}{coord}</span>"
            )
            rows.append(f"<b>决策依据：</b>{html.escape(plan.reason)}")
        if star_conditions:
            cond = " / ".join(f"{'已达成' if ok else '未达成'}: {txt}" for txt, ok in star_conditions)
            rows.append(f"<b>三星条件：</b>{html.escape(cond)}")
        if verdict is not None:
            vc = t.success if verdict.allowed else t.danger
            vt = "通过（无消费风险）" if verdict.allowed else "拦截（命中消费禁区）"
            rows.append(f'<span style="color:{vc}; font-weight:600;">安全护栏：{vt}</span> — {html.escape(verdict.reason)}')
        if sample_texts:
            rows.append(f"<b>文字样本：</b>{html.escape(' / '.join(sample_texts[:16]))}")
        self.report_text.setHtml(
            f'<div style="font-family:{html.escape(FONT_MONO)}; line-height:1.55;">'
            + "<br/>".join(rows)
            + "</div>"
        )

    def refresh_areas(self) -> None:
        part_f = self.cb_part_filter.currentText()
        query = self.area_search.text().strip().lower()
        self._displayed_areas.clear()
        self.area_table.setRowCount(0)

        for area in self._catalog.areas:
            part_zh = "第一部" if area.part == "part1" else "第二部"
            if part_f in ("第一部", "第二部") and part_zh != part_f:
                continue
            elem_str = " / ".join(f"{e}系" for e in area.required_elements) if area.required_elements else "无特定要求"
            chests_str = " / ".join(f"{s}★" for s in area.star_chests)
            hay = f"{part_zh} {area.code} {area.title} lv.{area.unlock_lv} {elem_str}".lower()
            if query and query not in hay:
                continue
            row = self.area_table.rowCount()
            self.area_table.insertRow(row)
            self._displayed_areas.append(area)
            for col, val in enumerate(
                (part_zh, area.code, area.title, f"Lv.{area.unlock_lv}", f"{area.stage_count} 关", elem_str, chests_str)
            ):
                it = QTableWidgetItem(val)
                if col not in (2, 5):
                    it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.area_table.setItem(row, col, it)
        self._update_target_hint()

    def _update_target_hint(self) -> None:
        val = str(self._target_area_var.get()).strip()
        if not val:
            self.lbl_target_hint.setText(
                f"当前推图终点：不限（持续推进；第二部 1-1 需 Lv.{self._catalog.part2_min_unlock_lv} 解锁）"
            )
            return
        parsed = self._catalog.parse_area_spec(val)
        if len(parsed) == 1:
            m = parsed[0]
            p_zh = "第一部" if m.part == "part1" else "第二部"
            self.lbl_target_hint.setText(f"当前推图终点：{p_zh} {m.code}「{m.title}」（通关第 {m.stage_count} 关后停机）")
        else:
            self.lbl_target_hint.setText(f"当前推图终点：{val}")

    def _apply_selected_as_target(self) -> None:
        row = self.area_table.currentRow()
        if not (0 <= row < len(self._displayed_areas)):
            return
        area = self._displayed_areas[row]
        part_zh = "第一部" if area.part == "part1" else "第二部"
        txt = f"{part_zh} {area.code}"
        self._target_area_var.set(txt)
        self._update_target_hint()
        self._on_select_target(txt)

    def _clear_target(self) -> None:
        self._target_area_var.set("")
        self._update_target_hint()
        self._on_select_target("")

    def refresh_heroes(self) -> None:
        elem_f = self.cb_elem_filter.currentText()
        query = self.hero_search.text().strip().lower()
        self.hero_table.setRowCount(0)
        for name in sorted(self._catalog.heroes):
            info = self._catalog.heroes[name]
            if elem_f != "全部属性" and info.element != elem_f:
                continue
            hay = f"{info.name} {info.element} {info.attack_type} {info.job}".lower()
            if query and query not in hay:
                continue
            row = self.hero_table.rowCount()
            self.hero_table.insertRow(row)
            for col, val in enumerate((info.name, info.element or "-", info.attack_type or "-", info.job or "-")):
                it = QTableWidgetItem(val)
                if col != 0:
                    it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.hero_table.setItem(row, col, it)

    def set_tokens(self, tokens: ThemeTokens) -> None:
        self._tokens = tokens
        h_css = f"font-size: 21px; font-weight: 700; color: {tokens.text_primary};"
        s_css = f"font-size: 12.5px; color: {tokens.text_muted};"
        for lbl in (self.lbl_p_title, self.lbl_a_title, self.lbl_h_title):
            lbl.setStyleSheet(h_css)
        for lbl in (self.lbl_p_sub, self.lbl_a_sub, self.lbl_h_sub, self.lbl_rep_hint):
            lbl.setStyleSheet(s_css)
        for lbl in (self.lbl_img_hdr, self.lbl_vd_hdr):
            lbl.setStyleSheet(f"font-size: 13px; font-weight: 600; color: {tokens.text_secondary};")
        self.lbl_probe_img.setStyleSheet(
            f"background-color: {tokens.canvas_bg}; color: {tokens.text_muted}; "
            f"border: 1px solid {tokens.border_subtle}; border-radius: 9px; font-size: 12px;"
        )
        self.lbl_target_hint.setStyleSheet(f"font-size: 12px; color: {tokens.text_secondary};")
        self.area_search.set_tokens(tokens)
        self.hero_search.set_tokens(tokens)
