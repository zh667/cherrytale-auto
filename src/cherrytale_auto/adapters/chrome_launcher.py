"""Find Chrome and open the game in a dedicated Chrome window.

"Dedicated" means its own profile folder (so the game login and the occlusion setting never touch
the user's everyday browser) and ``--disable-backgrounding-occluded-windows`` (so Chrome keeps
drawing the game while other windows cover it; the window finder also uses this flag to recognise
the dedicated window).
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable, Iterable
from pathlib import Path

DEFAULT_GAME_URL = "https://game.ero-labs.guru/cn/game.html?id=27"
BACKGROUND_FLAG = "--disable-backgrounding-occluded-windows"
_APP_PATHS_KEY = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe"


def _registry_chrome() -> list[Path]:
    found: list[Path] = []
    try:
        import winreg
    except ImportError:  # not Windows
        return found
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, _APP_PATHS_KEY) as key:
                value, _ = winreg.QueryValueEx(key, "")
                if value:
                    found.append(Path(str(value).strip('"')))
        except OSError:
            continue
    return found


def chrome_candidates(env: dict[str, str] | None = None, registry: Callable[[], list[Path]] = _registry_chrome) -> list[Path]:
    """Places chrome.exe is usually installed, most likely first (duplicates removed)."""
    env = dict(os.environ) if env is None else env
    paths = list(registry())
    for var in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        base = env.get(var)
        if base:
            paths.append(Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe")
    out: list[Path] = []
    for p in paths:
        if p not in out:
            out.append(p)
    return out


def find_chrome(explicit: str = "", candidates: Iterable[Path] | None = None) -> Path | None:
    """The user's chosen chrome.exe if it exists, else the first installed one, else None."""
    if explicit.strip():
        p = Path(explicit.strip().strip('"'))
        return p if p.is_file() else None
    for p in chrome_candidates() if candidates is None else candidates:
        if p.is_file():
            return p
    return None


def build_command(chrome: Path, profile_dir: Path, url: str) -> list[str]:
    return [str(chrome), f"--user-data-dir={profile_dir}", BACKGROUND_FLAG, "--new-window", url]


def launch(cmd: list[str]) -> int:
    """Start Chrome detached from this program; returns the PID."""
    profile = next((a.split("=", 1)[1] for a in cmd if a.startswith("--user-data-dir=")), "")
    if profile:
        Path(profile).mkdir(parents=True, exist_ok=True)
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    proc = subprocess.Popen(cmd, close_fds=True, creationflags=flags)  # noqa: S603 - fixed program + our args
    return proc.pid
