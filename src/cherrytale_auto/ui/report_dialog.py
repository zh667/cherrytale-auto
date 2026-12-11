from __future__ import annotations

import os
import tkinter as tk
from collections.abc import Callable

from cherrytale_auto.domain.daily_models import ExecutionReport
from cherrytale_auto.ui.theme import (
    BG_ELEVATED,
    BG_INPUT,
    BG_PANEL,
    BG_ROOT,
    BORDER,
    DANGER_RED,
    FG_MAIN,
    FG_MUTED,
    FG_SUB,
    FONT_FAMILY,
    INFO_CYAN,
    MAA_BLUE,
    MAA_BLUE_HOVER,
    SAFE_BG,
    SAFE_GREEN,
    WARN_AMBER,
    make_flat_button,
)


def show_execution_report_dialog(
    parent: tk.Misc,
    report: ExecutionReport,
    *,
    on_test_toast: Callable[[], None] | None = None,
) -> tk.Toplevel:
    """Open an MAA-style structured post-run summary dialog (Done / Rewards / Skipped & Reasons)."""
    dlg = tk.Toplevel(parent)
    dlg.title(f"本次任务执行战报 — {report.headline_status}")
    dlg.geometry("760x580")
    dlg.minsize(640, 460)
    dlg.configure(bg=BG_ROOT)

    # Header banner
    banner_bg = "#450A0A" if report.is_alert else SAFE_BG
    banner_fg = "#FCA5A5" if report.is_alert else SAFE_GREEN
    hdr = tk.Frame(dlg, bg=banner_bg, highlightthickness=1, highlightbackground=BORDER)
    hdr.pack(fill="x", padx=14, pady=(12, 8))

    icon = "⚠️" if report.is_alert else "✅"
    mode_tag = " [只读演练]" if report.dry_run else ""
    tk.Label(
        hdr,
        text=f"{icon} {report.headline_status}{mode_tag}  |  总耗时：{report.format_duration_zh()}",
        bg=banner_bg,
        fg=banner_fg,
        font=(FONT_FAMILY, 11, "bold"),
        anchor="w",
    ).pack(fill="x", padx=14, pady=(10, 2))
    tk.Label(
        hdr,
        text=f"结束原因：{report.stop_reason_zh}",
        bg=banner_bg,
        fg=FG_MAIN,
        font=(FONT_FAMILY, 9),
        anchor="w",
    ).pack(fill="x", padx=14, pady=(0, 10))

    # Rich categorized report text view
    card = tk.Frame(dlg, bg=BG_PANEL, highlightthickness=1, highlightbackground=BORDER)
    card.pack(fill="both", expand=True, padx=14, pady=(0, 8))

    txt = tk.Text(
        card,
        bg=BG_INPUT,
        fg=FG_MAIN,
        font=(FONT_FAMILY, 9),
        relief="flat",
        bd=0,
        padx=12,
        pady=10,
        wrap="word",
    )
    sb = tk.Scrollbar(card, orient="vertical", command=txt.yview)
    txt.configure(yscrollcommand=sb.set)
    sb.pack(side="right", fill="y")
    txt.pack(side="left", fill="both", expand=True)

    txt.tag_configure("SEC_DONE", foreground=SAFE_GREEN, font=(FONT_FAMILY, 10, "bold"))
    txt.tag_configure("SEC_REWARD", foreground=INFO_CYAN, font=(FONT_FAMILY, 10, "bold"))
    txt.tag_configure("SEC_SKIP", foreground=WARN_AMBER, font=(FONT_FAMILY, 10, "bold"))
    txt.tag_configure("SEC_OVERVIEW", foreground=FG_MAIN, font=(FONT_FAMILY, 10, "bold"))
    txt.tag_configure("BODY", foreground=FG_MAIN, font=(FONT_FAMILY, 9))
    txt.tag_configure("MUTED", foreground=FG_MUTED, font=(FONT_FAMILY, 9))
    txt.tag_configure("ISSUE", foreground="#FCD34D", font=(FONT_FAMILY, 9))
    txt.tag_configure("ERR", foreground=DANGER_RED, font=(FONT_FAMILY, 9, "bold"))

    txt.insert("end", "一、✅ 已完成事项清单\n", "SEC_DONE")
    actions = report.all_actions_done
    if actions:
        for i, item in enumerate(actions, start=1):
            txt.insert("end", f"  {i}. {item}\n", "BODY")
    else:
        txt.insert("end", "  · 本次未记录到具体完成动作\n", "MUTED")

    txt.insert("end", "\n二、🎁 获得与领取的奖励汇总\n", "SEC_REWARD")
    rewards = report.all_rewards_gained
    if rewards:
        for i, item in enumerate(rewards, start=1):
            txt.insert("end", f"  {i}. {item}\n", "BODY")
    else:
        txt.insert("end", "  · 本次未记录到新增奖励入账\n", "MUTED")

    txt.insert("end", "\n三、⏭️ 未做 / 跳过 / 失败项及具体原因\n", "SEC_SKIP")
    issues = report.all_skipped_or_failed
    if issues:
        for i, item in enumerate(issues, start=1):
            tag = "ERR" if ("拦截" in item or "崩溃" in item or "战败" in item) else "ISSUE"
            txt.insert("end", f"  {i}. {item}\n", tag)
    else:
        txt.insert("end", "  · 无（所有已勾选任务均顺利完成，无跳过或失败项）\n", "MUTED")

    txt.insert("end", "\n四、📋 各任务模块执行总览\n", "SEC_OVERVIEW")
    for t in report.task_summaries:
        txt.insert(
            "end",
            f"  {t.status_badge_zh} {t.task_title} — 完成 {len(t.actions_done)} 项 | "
            f"奖励 {len(t.rewards_gained)} 项 | 跳过/异常 {len(t.skipped_or_failed_reasons)} 项\n",
            "BODY",
        )
    if report.report_path:
        txt.insert("end", f"\n战报归档文件：{report.report_path}\n", "MUTED")

    txt.configure(state="disabled")

    # Footer actions
    bar = tk.Frame(dlg, bg=BG_ROOT)
    bar.pack(fill="x", padx=14, pady=(0, 12))

    def _copy_md() -> None:
        dlg.clipboard_clear()
        dlg.clipboard_append(report.to_detailed_markdown())
        btn_copy.configure(text="✓ 已复制到剪贴板")

    btn_copy = make_flat_button(bar, "📋 复制完整战报", _copy_md, bg=BG_ELEVATED, padx=12, pady=6)
    btn_copy.pack(side="left", padx=(0, 8))

    if report.log_path:
        make_flat_button(
            bar,
            "📂 打开日志文件",
            lambda: os.startfile(report.log_path) if os.path.exists(report.log_path) else None,  # type: ignore[attr-defined]
            bg=BG_ELEVATED,
            padx=12,
            pady=6,
        ).pack(side="left", padx=(0, 8))

    if on_test_toast is not None:
        make_flat_button(
            bar,
            "🔔 测试 Windows 通知",
            on_test_toast,
            bg=BG_ELEVATED,
            padx=12,
            pady=6,
        ).pack(side="left")

    make_flat_button(
        bar,
        "确定关闭",
        dlg.destroy,
        bg=MAA_BLUE,
        active_bg=MAA_BLUE_HOVER,
        font=(FONT_FAMILY, 9, "bold"),
        padx=18,
        pady=6,
    ).pack(side="right")
    return dlg
