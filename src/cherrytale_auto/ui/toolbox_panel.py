from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from pathlib import Path
from tkinter import filedialog, ttk
from typing import Any

from PIL import Image, ImageTk

from cherrytale_auto.application import ProbeReport, ReplayReport, get_captures_dir, replay_image
from cherrytale_auto.ui.theme import (
    BG_INPUT,
    BG_PANEL,
    BG_ROOT,
    FG_MAIN,
    FG_MUTED,
    FG_SUB,
    FONT_FAMILY,
    INFO_CYAN,
    MAA_BLUE,
    MAA_BLUE_HOVER,
    SAFE_GREEN,
    make_card_frame,
    make_flat_button,
)


class ToolboxPanel(tk.Frame):
    """Tab 3: MAA-style Toolbox for live window read-only Probe & offline PNG replay."""

    def __init__(
        self,
        parent: tk.Widget,
        *,
        on_trigger_probe: Callable[[], None],
        on_trigger_capture: Callable[[], None],
        on_open_captures: Callable[[], None],
        on_open_logs: Callable[[], None],
        on_log: Callable[[str, str], None],
    ) -> None:
        super().__init__(parent, bg=BG_ROOT)
        self._on_trigger_probe = on_trigger_probe
        self._on_trigger_capture = on_trigger_capture
        self._on_open_captures = on_open_captures
        self._on_open_logs = on_open_logs
        self._on_log = on_log
        self._photo: ImageTk.PhotoImage | None = None
        self._recent_files: list[Path] = []
        self._var_recent_choice = tk.StringVar(value="")

        self._build_left_controls()
        self._build_right_inspector()
        self.refresh_recent_captures()

    def _build_left_controls(self) -> None:
        left = tk.Frame(self, bg=BG_ROOT, width=330)
        left.pack(side="left", fill="y", padx=(0, 10))
        left.pack_propagate(False)

        live_card = make_card_frame(left, "实时后台窗口诊断（只读绝不点击）")
        tk.Label(
            live_card,
            text=(
                "对当前选中的游戏窗口执行一次后台静默截屏（PrintWindow），"
                "自动定位 1136×640 WebGL 画布、识别文字与三星条件，并预览状态机落点与钻石护栏复核结果。"
            ),
            bg=BG_PANEL,
            fg=FG_MUTED,
            font=(FONT_FAMILY, 8),
            justify="left",
            wraplength=300,
        ).pack(anchor="w", padx=12, pady=(0, 8))

        make_flat_button(
            live_card,
            "立即诊断当前游戏窗口 (Probe)",
            self._on_trigger_probe,
            bg=MAA_BLUE,
            active_bg=MAA_BLUE_HOVER,
            font=(FONT_FAMILY, 9, "bold"),
            pady=8,
        ).pack(fill="x", padx=12, pady=(0, 6))

        make_flat_button(
            live_card,
            "采集校准截图样本到 local_captures/",
            self._on_trigger_capture,
            pady=6,
        ).pack(fill="x", padx=12, pady=(0, 10))

        replay_card = make_card_frame(left, "本地截图离线回放 (Replay)")
        tk.Label(
            replay_card,
            text="无需打开游戏，直接选择 local_captures/ 下的历史截图验证状态机选关、跳三星、编队与安全拦截：",
            bg=BG_PANEL,
            fg=FG_MUTED,
            font=(FONT_FAMILY, 8),
            justify="left",
            wraplength=300,
        ).pack(anchor="w", padx=12, pady=(0, 6))

        tk.Label(
            replay_card,
            text="最近保存的原始截图：",
            bg=BG_PANEL,
            fg=FG_SUB,
            font=(FONT_FAMILY, 8),
        ).pack(anchor="w", padx=12, pady=(0, 2))

        self._recent_combo = ttk.Combobox(
            replay_card,
            textvariable=self._var_recent_choice,
            state="readonly",
            width=36,
        )
        self._recent_combo.pack(fill="x", padx=12, pady=(0, 6))

        btn_row = tk.Frame(replay_card, bg=BG_PANEL)
        btn_row.pack(fill="x", padx=12, pady=(0, 6))
        make_flat_button(
            btn_row,
            "回放下拉选中截图",
            self._replay_selected_recent,
            bg="#0F766E",
            active_bg="#115E59",
            font=(FONT_FAMILY, 9, "bold"),
        ).pack(side="left", fill="x", expand=True, padx=(0, 4))
        make_flat_button(
            btn_row,
            "刷新列表",
            self.refresh_recent_captures,
        ).pack(side="right")

        make_flat_button(
            replay_card,
            "浏览选择任意 PNG / JPG 图片回放...",
            self._browse_and_replay,
            pady=6,
        ).pack(fill="x", padx=12, pady=(0, 10))

        dir_card = make_card_frame(left, "快捷目录")
        d_row = tk.Frame(dir_card, bg=BG_PANEL)
        d_row.pack(fill="x", padx=12, pady=(0, 10))
        make_flat_button(d_row, "打开截图目录", self._on_open_captures).pack(
            side="left", fill="x", expand=True, padx=(0, 4)
        )
        make_flat_button(d_row, "打开日志目录", self._on_open_logs).pack(
            side="left", fill="x", expand=True
        )

    def _build_right_inspector(self) -> None:
        right = tk.Frame(self, bg=BG_ROOT)
        right.pack(side="left", fill="both", expand=True)

        img_card = make_card_frame(right, "识别标注预览（青框=1136×640画布，绿十字=计划落点）")
        self._img_label = tk.Label(
            img_card,
            text="点击左侧「立即诊断当前游戏窗口」或「离线回放」，在此查看带坐标十字准星的标注画面",
            bg=BG_INPUT,
            fg=FG_MUTED,
            font=(FONT_FAMILY, 9),
            height=14,
        )
        self._img_label.pack(fill="x", padx=12, pady=(0, 10))

        rep_card = make_card_frame(right, "状态机与安全护栏详细判定报告", fill="both", expand=True, pady=(0, 0))
        wrap = tk.Frame(rep_card, bg=BG_INPUT)
        wrap.pack(fill="both", expand=True, padx=12, pady=(0, 10))

        self._report_text = tk.Text(
            wrap,
            bg=BG_INPUT,
            fg=FG_MAIN,
            relief="flat",
            font=(FONT_FAMILY, 9),
            wrap="word",
            state="disabled",
        )
        yscroll = ttk.Scrollbar(wrap, orient="vertical", command=self._report_text.yview)
        self._report_text.configure(yscrollcommand=yscroll.set)
        yscroll.pack(side="right", fill="y")
        self._report_text.pack(side="left", fill="both", expand=True)

        self._report_text.tag_configure("HEAD", foreground=INFO_CYAN, font=(FONT_FAMILY, 9, "bold"))
        self._report_text.tag_configure("OK", foreground=SAFE_GREEN)
        self._report_text.tag_configure("BODY", foreground=FG_MAIN)

    def refresh_recent_captures(self) -> None:
        cap_dir = get_captures_dir()
        if not cap_dir.exists():
            self._recent_files = []
            self._recent_combo["values"] = []
            return
        raws = sorted(
            cap_dir.glob("*_raw.png"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )[:20]
        self._recent_files = raws
        names = [p.name for p in raws]
        self._recent_combo["values"] = names
        if names and not self._var_recent_choice.get():
            self._recent_combo.current(0)

    def _replay_selected_recent(self) -> None:
        idx = self._recent_combo.current()
        if 0 <= idx < len(self._recent_files):
            self._run_replay_file(self._recent_files[idx])
        elif self._recent_files:
            self._run_replay_file(self._recent_files[0])

    def _browse_and_replay(self) -> None:
        initial = str(get_captures_dir()) if get_captures_dir().exists() else "."
        picked = filedialog.askopenfilename(
            title="选择要离线回放的游戏截图",
            initialdir=initial,
            filetypes=[("图片文件", "*.png *.jpg *.jpeg"), ("所有文件", "*.*")],
        )
        if picked:
            self._run_replay_file(Path(picked))

    def _run_replay_file(self, image_path: Path) -> None:
        try:
            rep = replay_image(image_path)
            self.display_replay_report(rep)
            self._on_log(
                "DRYRUN",
                f"离线回放 {image_path.name} → 【{rep.plan.state.zh_label}】{rep.plan.reason}",
            )
        except Exception as exc:
            self._on_log("ERROR", f"离线回放失败 ({image_path.name}): {exc}")

    def _set_preview_image(self, img_path: Path | None) -> None:
        if img_path is None or not img_path.exists():
            return
        pil_img = Image.open(img_path).convert("RGB")
        pil_img.thumbnail((620, 290), Image.Resampling.LANCZOS)
        self._photo = ImageTk.PhotoImage(pil_img)
        self._img_label.configure(image=self._photo, text="", height=290)

    def _write_report_lines(self, sections: list[tuple[str, str]]) -> None:
        self._report_text.configure(state="normal")
        self._report_text.delete("1.0", "end")
        for tag, line in sections:
            self._report_text.insert("end", line + "\n", tag)
        self._report_text.configure(state="disabled")

    def display_probe_report(self, rep: ProbeReport) -> None:
        self._set_preview_image(rep.saved_paths.get("annotated") or rep.saved_paths.get("raw"))
        lines: list[tuple[str, str]] = [
            ("HEAD", "=== 实时后台窗口诊断结果 ==="),
            ("BODY", f"目标窗口：{rep.selected.display_label() if rep.selected else '未找到'}"),
            ("BODY", f"画布定位：{rep.viewport_desc or '默认窗口客户区'}"),
            ("BODY", f"有效像素：{rep.non_black_ratio * 100:.1f}% | OCR 文字框：{rep.ocr_count} 处"),
        ]
        self._append_plan_details(lines, rep.plan, rep.guard_verdict, rep.star_conditions, rep.sample_texts)
        self._write_report_lines(lines)
        self.refresh_recent_captures()

    def display_replay_report(self, rep: ReplayReport) -> None:
        self._set_preview_image(rep.saved_paths.get("annotated") or rep.image_path)
        lines: list[tuple[str, str]] = [
            ("HEAD", f"=== 离线截图回放：{rep.image_path.name} ==="),
            ("BODY", f"画布定位：{rep.viewport_desc}"),
            ("BODY", f"OCR 文字框：{rep.ocr_count} 处"),
        ]
        self._append_plan_details(lines, rep.plan, rep.guard_verdict, rep.star_conditions, rep.sample_texts)
        self._write_report_lines(lines)

    @staticmethod
    def _append_plan_details(
        lines: list[tuple[str, str]],
        plan: Any,
        verdict: Any,
        star_conditions: tuple[tuple[str, bool], ...],
        sample_texts: tuple[str, ...],
    ) -> None:
        if plan is not None:
            coord_str = f" → 目标坐标 {plan.target_px}" if plan.target_px else ""
            lines.append(("OK", f"界面与动作：【{plan.state.zh_label}】→ 【{plan.kind.zh_label}】{coord_str}"))
            lines.append(("BODY", f"决策依据：{plan.reason}"))
        if star_conditions:
            cond_fmt = " | ".join(
                f"{'★已达成' if ok else '☆未达成'}: {txt}" for txt, ok in star_conditions
            )
            lines.append(("BODY", f"三星条件：{cond_fmt}"))
        if verdict is not None:
            v_str = "通过（无任何消费风险）" if verdict.allowed else "紧急拦截（命中消费/钻石禁区！）"
            lines.append(("OK" if verdict.allowed else "HEAD", f"安全护栏：{v_str} — {verdict.reason}"))
        if sample_texts:
            lines.append(("BODY", "识别文字样本：" + " / ".join(sample_texts[:18])))
