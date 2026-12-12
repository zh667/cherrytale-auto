from __future__ import annotations

import argparse
import sys
from pathlib import Path

from cherrytale_auto.adapters.storage import RunStorage
from cherrytale_auto.adapters.win32_window import Win32WindowAdapter, discover_game_windows
from cherrytale_auto.application.diagnostics import (
    capture_window_snapshot,
    probe_windows,
    replay_image,
)
from cherrytale_auto.application.runner import CrusadeRunner
from cherrytale_auto.domain.config_loader import load_crusade_rules
from cherrytale_auto.domain.models import RunConfig
from cherrytale_auto.vision.ocr import OcrEngine


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cherrytale-auto",
        description="Cherry Tale 主线讨伐本地视觉自动化助手（内置钻石防误花护栏）",
    )
    sub = parser.add_subparsers(dest="command")

    # gui
    sub.add_parser("gui", help="启动 Codex / BAAS 风格桌面图形界面")

    # selftest
    p_self = sub.add_parser("selftest", help="只读自检：路径、规则、识字模型、窗口、界面（绝不点击），结果写进 JSON 文件")
    p_self.add_argument("--out", default="selftest_result.json", help="结果文件（默认当前目录 selftest_result.json）")

    # probe
    p_probe = sub.add_parser("probe", help="只读诊断：扫描窗口、测试后台截图与 OCR（绝不点击）")
    p_probe.add_argument("--target", choices=["auto", "chrome", "pc_client"], default="auto")
    p_probe.add_argument("--title", default="", help="按窗口标题子串过滤")
    p_probe.add_argument("--hwnd", type=int, default=None, help="指定窗口句柄")

    # capture
    p_cap = sub.add_parser("capture", help="采集当前游戏界面截图与 OCR 结果到 local_captures/")
    p_cap.add_argument("--label", default="manual", help="截图标签，如 stage_select / victory")
    p_cap.add_argument("--target", choices=["auto", "chrome", "pc_client"], default="auto")
    p_cap.add_argument("--title", default="")
    p_cap.add_argument("--hwnd", type=int, default=None)

    # replay
    p_rep = sub.add_parser("replay", help="离线回放本地截图，检查状态机与钻石护栏决策")
    p_rep.add_argument("image", type=Path, help="本地 PNG/JPG 截图路径")
    p_rep.add_argument("--config", type=Path, default=None, help="自定义规则 JSON 路径")

    # run
    p_run = sub.add_parser("run", help="命令行启动主线讨伐推进")
    p_run.add_argument("--target", choices=["auto", "chrome", "pc_client"], default="auto")
    p_run.add_argument("--title", default="")
    p_run.add_argument("--hwnd", type=int, default=None)
    p_run.add_argument("--mode", choices=["background", "foreground"], default="background")
    p_run.add_argument(
        "--part",
        choices=["auto", "part1", "part2"],
        default="auto",
        help="讨伐部数选择：auto=按未满100%%顺序推(优先第一部)，part1=第一部，part2=第二部",
    )
    p_run.add_argument("--dry-run", action="store_true", help="只识别与记录计划，不发送鼠标点击")
    p_run.add_argument("--max-stages", type=int, default=0, help="最多通关数（0=不限直到停止条件）")
    p_run.add_argument("--max-ticks", type=int, default=0, help="最多轮询帧数（0=不限）")
    p_run.add_argument("--max-defeats", type=int, default=2, help="连续战败停止阈值")
    p_run.add_argument("--stuck-timeout", type=float, default=45.0, help="界面卡死超时秒数")
    p_run.add_argument("--no-skip-story", action="store_true", help="禁用自动跳过剧情")
    p_run.add_argument("--allow-replay-3star", action="store_true", help="允许重复攻打已满三星关卡")
    p_run.add_argument(
        "--sweep-from-start",
        action="store_true",
        help="从头(1-1)逐章检查是否有未满三星的关卡并补星",
    )
    p_run.add_argument(
        "--strategy",
        choices=["three_star", "push_only"],
        default="three_star",
        help="过关策略：three_star=三星优先，push_only=推图优先(过关就行)",
    )
    p_run.add_argument(
        "--on-incomplete-3star",
        choices=["pause", "skip_next"],
        default="pause",
        help="三星优先/从头补星模式下若本关结算未满三星：pause=直接暂停(默认推荐)，skip_next=本轮不重打找下一关",
    )
    p_run.add_argument(
        "--team-mode",
        choices=["auto_power", "player_custom"],
        default="auto_power",
        help="推图阵容基准：auto_power=一键组队(战力优先，默认)，player_custom=玩家自选阵容(保留当前队)",
    )
    p_run.add_argument("--no-auto-team", action="store_true", help="禁用按三星条件自动检查/调整队伍")
    p_run.add_argument(
        "--target-area",
        default="",
        help="推进到指定小章节通关后停机（如 2-6 或 '第一部 3-6'；留空为持续推进）",
    )
    p_run.add_argument("--no-star-chests", action="store_true", help="禁用自动领取章节右下角星数宝箱")
    p_run.add_argument("--no-wakeup", action="store_true", help="禁用开始唤醒（不从登录/主页自动点进讨伐）")
    p_run.add_argument(
        "--post-action",
        choices=["none", "return_home", "beep"],
        default="none",
        help="任务完成后的收尾动作（none=无，return_home=安全返回主页，beep=提示音）",
    )
    p_run.add_argument("--save-debug-frames", action="store_true", help="保存每帧调试截图")
    p_run.add_argument("--config", type=Path, default=None, help="自定义规则 JSON 路径")
    return parser


def _cmd_probe(args: argparse.Namespace) -> int:
    report = probe_windows(
        window_target=args.target,
        title_contains=args.title,
        hwnd=args.hwnd,
    )
    print(f"=== 发现候选窗口 ({len(report.candidates)}) ===")
    for idx, c in enumerate(report.candidates, 1):
        print(f"  {idx}. {c.display_label()}")

    if report.error and report.selected is None:
        print(f"[错误] {report.error}")
        return 1

    assert report.selected is not None
    print(f"\n选中窗口：{report.selected.display_label()}")
    print(f"后台截屏检查：{'正常' if report.capture_ok else '异常/黑屏'}（有效像素比例 {report.non_black_ratio * 100:.1f}%）")
    print(f"画面文字识别：共看到 {report.ocr_count} 处文字")
    if report.sample_texts:
        print("识别到的主要文字：", " / ".join(report.sample_texts))
    if report.plan is not None:
        print(
            f"状态机判断：当前在【{report.plan.state.zh_label}】→ 打算执行【{report.plan.kind.zh_label}】"
            + (f"（坐标 {report.plan.target_px}）" if report.plan.target_px else "")
            + f"\n  判断依据：{report.plan.reason}"
        )
    if report.guard_verdict is not None:
        verdict_zh = "通过（安全，无消费风险）" if report.guard_verdict.allowed else "已拦截（有消费/钻石风险！）"
        print(f"钻石护栏复核：{verdict_zh} — {report.guard_verdict.reason}")
    if report.saved_paths:
        print("调试文件已保存：")
        for k, v in report.saved_paths.items():
            print(f"  - {k}: {v}")
    if report.error:
        print(f"[警告] {report.error}")
        return 1
    return 0


def _cmd_capture(args: argparse.Namespace) -> int:
    saved = capture_window_snapshot(
        label=args.label,
        window_target=args.target,
        title_contains=args.title,
        hwnd=args.hwnd,
    )
    print("截图与 OCR 已保存：")
    for k, v in saved.items():
        print(f"  - {k}: {v}")
    return 0


def _cmd_replay(args: argparse.Namespace) -> int:
    rules = load_crusade_rules(args.config)
    rep = replay_image(args.image, rules=rules)
    print(f"回放图片：{rep.image_path}")
    print(f"画面文字识别：共看到 {rep.ocr_count} 处文字")
    print("识别到的文字：", " / ".join(rep.sample_texts) if rep.sample_texts else "（无）")
    print(
        f"状态机判断：当前在【{rep.plan.state.zh_label}】→ 打算执行【{rep.plan.kind.zh_label}】"
        + (f"（坐标 {rep.plan.target_px}）" if rep.plan.target_px else "")
        + f"\n  判断依据：{rep.plan.reason}"
    )
    verdict_zh = "通过（安全）" if rep.guard_verdict.allowed else "已拦截（危险！）"
    print(f"钻石护栏复核：{verdict_zh} — {rep.guard_verdict.reason}")
    for k, v in rep.saved_paths.items():
        print(f"  - {k}: {v}")
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    candidates = discover_game_windows(window_target=args.target, title_contains=args.title)
    selected = None
    if args.hwnd is not None:
        selected = next((c for c in candidates if c.hwnd == args.hwnd), None)
    elif candidates:
        selected = candidates[0]

    if selected is None:
        print("[错误] 未找到目标游戏窗口，请先运行 `python -m cherrytale_auto probe` 检查。")
        return 1

    print(f"绑定目标窗口: {selected.display_label()}")
    rules = load_crusade_rules(args.config)
    config = RunConfig(
        window_target=args.target,
        window_title_contains=args.title,
        input_mode=args.mode,
        crusade_part=args.part,
        sweep_from_start=args.sweep_from_start,
        clear_strategy=args.strategy,
        incomplete_three_star_action=args.on_incomplete_3star,
        team_build_mode=args.team_mode,
        dry_run=args.dry_run,
        max_stages=args.max_stages,
        max_ticks=args.max_ticks,
        max_consecutive_defeats=args.max_defeats,
        stuck_timeout_sec=args.stuck_timeout,
        auto_skip_story=not args.no_skip_story,
        skip_three_star_stages=not args.allow_replay_3star,
        auto_adjust_team=not args.no_auto_team,
        target_area_code=args.target_area,
        enable_wakeup_nav=not args.no_wakeup,
        claim_star_chests=not args.no_star_chests,
        post_action=args.post_action,
        save_debug_frames=args.save_debug_frames,
    )
    adapter = Win32WindowAdapter(selected.hwnd, kind=selected.kind)
    storage = RunStorage()
    runner = CrusadeRunner(
        window=adapter,
        ocr=OcrEngine(),
        rules=rules,
        config=config,
        storage=storage,
        on_log=lambda lvl, msg: print(f"[{lvl}] {msg}", flush=True),
    )
    try:
        runner.run()
    except KeyboardInterrupt:
        runner.request_stop()
        print("\n[INFO] 收到 Ctrl+C，已请求安全停止。")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    cmd = args.command or "gui"

    if cmd == "gui":
        from cherrytale_auto.ui.app import launch_gui

        launch_gui()
        return 0
    if cmd == "selftest":
        from pathlib import Path

        from cherrytale_auto.selftest import run as run_selftest

        return run_selftest(Path(args.out))
    if cmd == "probe":
        return _cmd_probe(args)
    if cmd == "capture":
        return _cmd_capture(args)
    if cmd == "replay":
        return _cmd_replay(args)
    if cmd == "run":
        return _cmd_run(args)
    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
