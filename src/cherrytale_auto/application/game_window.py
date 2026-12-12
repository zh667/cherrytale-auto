"""「打开专用游戏窗口」: open the game in a dedicated Chrome unless it is already open."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from cherrytale_auto import app_paths
from cherrytale_auto.adapters.chrome_launcher import DEFAULT_GAME_URL as DEFAULT_GAME_URL
from cherrytale_auto.adapters.chrome_launcher import build_command, find_chrome, launch
from cherrytale_auto.adapters.win32_window import discover_game_windows

GAME_TITLE_KEYS = ("樱境", "櫻境", "cherry")


def is_game_title(title: str) -> bool:
    low = title.lower()
    return any(k in low for k in GAME_TITLE_KEYS)


@dataclass(frozen=True)
class OpenResult:
    status: Literal["already_open", "launched", "no_chrome", "failed"]
    message: str
    command: tuple[str, ...] = ()
    pid: int = 0


def default_profile_dir() -> Path:
    return app_paths.data_dir() / "GameChrome"


def _is_game(w: Any) -> bool:
    return is_game_title(str(getattr(w, "title", "")))


def open_game_window(
    *,
    chrome_path: str = "",
    profile_dir: str = "",
    url: str = "",
    list_windows: Callable[[], Sequence[Any]] | None = None,
    find: Callable[[str], Path | None] = find_chrome,
    start: Callable[[list[str]], int] = launch,
) -> OpenResult:
    windows = list((list_windows or (lambda: discover_game_windows(window_target="auto")))())
    open_game = [w for w in windows if _is_game(w) and getattr(w, "is_dedicated_game_chrome", False)]
    if open_game:
        w = open_game[0]
        hint = "，但它最小化了，请把它还原" if getattr(w, "is_minimized", False) else ""
        return OpenResult("already_open", f"专用游戏窗口已经开着{hint}。")

    chrome = find(chrome_path)
    if chrome is None:
        if chrome_path.strip():
            return OpenResult("no_chrome", f"找不到你指定的 Chrome：{chrome_path}。请检查路径。")
        return OpenResult("no_chrome", "这台电脑上没找到 Chrome。请安装 Chrome，或在下面「Chrome 程序」里填 chrome.exe 的位置。")

    profile = Path(profile_dir.strip().strip('"')) if profile_dir.strip() else default_profile_dir()
    cmd = build_command(chrome, profile, url.strip() or DEFAULT_GAME_URL)
    try:
        pid = start(cmd)
    except OSError as exc:
        return OpenResult("failed", f"Chrome 没能启动：{exc}", tuple(cmd))
    return OpenResult(
        "launched",
        "已打开专用游戏窗口。第一次用要在里面登录并进入游戏；进到游戏画面后，回到这里点「刷新」或直接开始。",
        tuple(cmd),
        pid,
    )
