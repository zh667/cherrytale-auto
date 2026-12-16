"""Application orchestration layer: runner loop and probe/capture/replay diagnostics."""

from cherrytale_auto.adapters.windows_notifier import NotificationSendResult, send_windows_toast

from .diagnostics import (
    ProbeReport,
    ReplayReport,
    capture_window_snapshot,
    create_live_runner,
    get_captures_dir,
    get_logs_dir,
    load_saved_advent_events,
    list_candidate_windows,
    probe_windows,
    replay_image,
)
from .game_window import DEFAULT_GAME_URL, OpenResult, default_profile_dir, open_game_window
from .problem_bundle import BundlePlan, BundleResult, collect, export_problem_bundle
from .runner import CrusadeRunner, OcrProvider, WindowController


def trigger_test_windows_toast(*, play_sound: bool = True) -> NotificationSendResult:
    """Send a sample MAA-style Windows 10/11 system notification from the GUI test button."""
    return send_windows_toast(
        "✅ 樱境物语助手 — 系统通知测试（0 分 12 秒）",
        "✔ 已执行 4 项：宴席补给、素材日常、竞技日常、奖励领取\n"
        "🎁 记录奖励/产出 6 项 | 结束原因：测试通知发送正常\n"
        "⏭ 未做/跳过：【降临·遗迹】背包扫荡券不足（示例原因）",
        play_sound=play_sound,
    )


__all__ = [
    "BundlePlan",
    "BundleResult",
    "collect",
    "export_problem_bundle",
    "DEFAULT_GAME_URL",
    "OpenResult",
    "default_profile_dir",
    "open_game_window",
    "CrusadeRunner",
    "NotificationSendResult",
    "OcrProvider",
    "ProbeReport",
    "ReplayReport",
    "WindowController",
    "capture_window_snapshot",
    "create_live_runner",
    "get_captures_dir",
    "get_logs_dir",
    "load_saved_advent_events",
    "list_candidate_windows",
    "probe_windows",
    "replay_image",
    "trigger_test_windows_toast",
]
