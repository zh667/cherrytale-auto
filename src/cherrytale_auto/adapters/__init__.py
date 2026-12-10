"""Platform side-effect adapters: Win32 window capture/click and local debug storage."""

from .storage import RunStorage
from .win32_window import (
    Win32WindowAdapter,
    WindowCandidate,
    discover_game_windows,
    enable_dpi_awareness,
)

__all__ = [
    "RunStorage",
    "Win32WindowAdapter",
    "WindowCandidate",
    "discover_game_windows",
    "enable_dpi_awareness",
]
