from __future__ import annotations

import ctypes
import random
import subprocess
import time
from dataclasses import dataclass
from typing import Literal

from PIL import Image

from cherrytale_auto.domain.models import Rect

_DPI_INITIALIZED = False


def enable_dpi_awareness() -> None:
    """Enable per-monitor DPI awareness on Windows so Win32 coordinates match pixels."""
    global _DPI_INITIALIZED
    if _DPI_INITIALIZED:
        return
    try:
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass
    _DPI_INITIALIZED = True


def session_locked() -> bool:
    """The Windows session is locked (or another secure desktop, e.g. a UAC prompt, has input).

    Seen live 2026-12-13: after the PC locked itself the Chrome canvas stopped changing (not even
    the lobby's particles) and clicks did nothing visible, so a run only ever ended "stuck"."""
    user32 = ctypes.windll.user32
    desk = user32.OpenInputDesktop(0, False, 0x0100)  # DESKTOP_SWITCHDESKTOP
    if not desk:
        return True
    user32.CloseDesktop(desk)
    return False


def screen_metrics() -> list[dict[str, int]]:
    """Every monitor's pixel size and Windows scaling (read-only)."""
    enable_dpi_awareness()
    import win32api

    out: list[dict[str, int]] = []
    for hmon, _hdc, (left, top, right, bottom) in win32api.EnumDisplayMonitors(None, None):
        scale = ctypes.c_int(0)
        try:
            ctypes.windll.shcore.GetScaleFactorForMonitor(ctypes.c_void_p(int(hmon)), ctypes.byref(scale))
        except Exception:
            pass
        out.append(
            {"width": right - left, "height": bottom - top, "left": left, "top": top, "scale_percent": int(scale.value) or 100}
        )
    return out


@dataclass(frozen=True)
class WindowCandidate:
    """Discovered top-level Windows candidate for Chrome WebGL or PC client."""

    hwnd: int
    pid: int
    process_name: str
    class_name: str
    title: str
    rect: Rect
    client_width: int
    client_height: int
    is_minimized: bool
    kind: Literal["chrome", "pc_client", "other"]
    is_dedicated_game_chrome: bool = False
    priority_score: int = 0

    def display_label(self) -> str:
        tag = (
            "[专用Chrome]"
            if self.is_dedicated_game_chrome
            else ("[PC客户端]" if self.kind == "pc_client" else f"[{self.process_name}]")
        )
        state = " (已最小化!)" if self.is_minimized else ""
        short_title = self.title[:48] + ("..." if len(self.title) > 48 else "")
        return (
            f"{tag} {short_title} | {self.client_width}x{self.client_height}"
            f" | HWND={self.hwnd}{state}"
        )


def _query_process_cmdlines() -> dict[int, tuple[str, str]]:
    """Best-effort query of PID -> (name, cmdline) to detect GameChrome profiles cleanly."""
    mapping: dict[int, tuple[str, str]] = {}
    try:
        cmd = [
            "powershell",
            "-NoProfile",
            "-Command",
            (
                "Get-CimInstance Win32_Process | "
                "Where-Object { $_.Name -in @('chrome.exe','msedge.exe','CherryTale.exe') } | "
                "ForEach-Object { \"$($_.ProcessId)`t$($_.Name)`t$($_.CommandLine)\" }"
            ),
        ]
        out = subprocess.check_output(
            cmd,
            text=True,
            encoding="utf-8",
            errors="ignore",
            timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        for line in out.splitlines():
            parts = line.split("\t", 2)
            if len(parts) >= 2 and parts[0].isdigit():
                mapping[int(parts[0])] = (parts[1], parts[2] if len(parts) == 3 else "")
    except Exception:
        pass
    return mapping


def discover_game_windows(
    *,
    window_target: Literal["auto", "chrome", "pc_client"] = "auto",
    title_contains: str = "",
) -> list[WindowCandidate]:
    """Enumerate visible top-level Chrome / CherryTale windows sorted by relevance."""
    enable_dpi_awareness()
    import win32gui
    import win32process

    proc_info = _query_process_cmdlines()
    needle = title_contains.strip().lower()
    candidates: list[WindowCandidate] = []

    def _callback(hwnd: int, _: object) -> bool:
        if not win32gui.IsWindowVisible(hwnd):
            return True
        title = win32gui.GetWindowText(hwnd) or ""
        if not title:
            return True
        cls = win32gui.GetClassName(hwnd) or ""
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        proc_name, cmdline = proc_info.get(pid, ("", ""))
        proc_low = proc_name.lower()
        title_low = title.lower()
        cmd_low = cmdline.lower()

        is_pc = proc_low == "cherrytale.exe" or (
            cls == "UnityWndClass" and ("cherry" in title_low or "樱境" in title or "櫻境" in title)
        )
        is_chrome = cls.startswith("Chrome_WidgetWin") or proc_low in ("chrome.exe", "msedge.exe")

        if not (is_pc or is_chrome or (needle and needle in title_low)):
            return True
        if window_target == "chrome" and not is_chrome:
            return True
        if window_target == "pc_client" and not is_pc:
            return True
        if needle and needle not in title_low:
            return True

        left, top, right, bottom = win32gui.GetWindowRect(hwnd)
        _, _, cw, ch = win32gui.GetClientRect(hwnd)
        minimized = bool(win32gui.IsIconic(hwnd))
        if not minimized and (cw < 200 or ch < 200):
            return True

        dedicated = is_chrome and (
            "gamechrome" in cmd_low or "disable-backgrounding-occluded-windows" in cmd_low
        )
        # The platform name alone is not this game: EROLABS hosts others (live 2026-12-12 a 黑色基因
        # tab in another dedicated Chrome tied on score and a test run clicked in it).
        has_game_title = any(k in title_low or k in title for k in ("cherry", "樱境", "櫻境"))
        on_platform = any(k in title_low for k in ("ero-labs", "erolabs"))

        score = 0
        if dedicated:
            score += 50
        if has_game_title:
            score += 40
        elif on_platform:
            score += 10
        if is_pc:
            score += 35 if window_target == "pc_client" else 20
        if is_chrome:
            score += 15 if window_target in ("auto", "chrome") else 5
        if minimized:
            score -= 60

        kind: Literal["chrome", "pc_client", "other"] = (
            "pc_client" if is_pc else ("chrome" if is_chrome else "other")
        )
        candidates.append(
            WindowCandidate(
                hwnd=hwnd,
                pid=pid,
                process_name=proc_name or cls,
                class_name=cls,
                title=title,
                rect=Rect(left, top, right, bottom),
                client_width=cw,
                client_height=ch,
                is_minimized=minimized,
                kind=kind,
                is_dedicated_game_chrome=dedicated,
                priority_score=score,
            )
        )
        return True

    win32gui.EnumWindows(_callback, None)
    candidates.sort(key=lambda c: c.priority_score, reverse=True)
    return candidates


class Win32WindowAdapter:
    """Win32 window capture (`PrintWindow`) and click dispatch (`PostMessage` / foreground)."""

    def __init__(self, hwnd: int, *, kind: Literal["chrome", "pc_client", "other"] = "chrome") -> None:
        enable_dpi_awareness()
        self.hwnd = hwnd
        self.kind = kind

    def is_valid(self) -> bool:
        import win32gui

        return bool(win32gui.IsWindow(self.hwnd) and win32gui.IsWindowVisible(self.hwnd))

    def is_minimized(self) -> bool:
        import win32gui

        return bool(win32gui.IsIconic(self.hwnd))

    def is_session_locked(self) -> bool:
        return session_locked()

    def get_client_size(self) -> tuple[int, int]:
        import win32gui

        _, _, cw, ch = win32gui.GetClientRect(self.hwnd)
        return cw, ch

    def _print_window_image(self, flags: int, width: int, height: int) -> Image.Image:
        import win32gui
        import win32ui

        hwnd_dc = win32gui.GetWindowDC(self.hwnd)
        mfc_dc = win32ui.CreateDCFromHandle(hwnd_dc)
        save_dc = mfc_dc.CreateCompatibleDC()
        bmp = win32ui.CreateBitmap()
        try:
            bmp.CreateCompatibleBitmap(mfc_dc, width, height)
            save_dc.SelectObject(bmp)
            ctypes.windll.user32.PrintWindow(self.hwnd, save_dc.GetSafeHdc(), flags)
            bmpinfo = bmp.GetInfo()
            bmpstr = bmp.GetBitmapBits(True)
            return Image.frombuffer(
                "RGB",
                (bmpinfo["bmWidth"], bmpinfo["bmHeight"]),
                bmpstr,
                "raw",
                "BGRX",
                0,
                1,
            ).copy()
        finally:
            win32gui.DeleteObject(bmp.GetHandle())
            save_dc.DeleteDC()
            mfc_dc.DeleteDC()
            win32gui.ReleaseDC(self.hwnd, hwnd_dc)

    def capture(self) -> Image.Image:
        """Capture window client area via PrintWindow (works even when covered by other windows)."""
        import win32gui

        if not self.is_valid():
            raise RuntimeError(f"目标窗口无效或已关闭 (HWND={self.hwnd})")
        if self.is_minimized():
            raise RuntimeError("目标窗口处于最小化状态，请恢复窗口（可被其他窗口盖住但不要最小化）")

        cw, ch = self.get_client_size()
        if cw <= 0 or ch <= 0:
            raise RuntimeError(f"目标窗口客户区尺寸异常: {cw}x{ch}")

        # Flag 3 = PW_CLIENTONLY (1) | PW_RENDERFULLCONTENT (2)
        img = self._print_window_image(3, cw, ch)
        extrema = img.convert("L").getextrema()
        if extrema and extrema[1] > 12:
            return img

        # Fallback: full window PrintWindow (flag 2) cropped to client rect.
        left, top, right, bottom = win32gui.GetWindowRect(self.hwnd)
        full_w, full_h = right - left, bottom - top
        full_img = self._print_window_image(2, full_w, full_h)
        cx_screen, cy_screen = win32gui.ClientToScreen(self.hwnd, (0, 0))
        dx = max(cx_screen - left, 0)
        dy = max(cy_screen - top, 0)
        return full_img.crop((dx, dy, min(dx + cw, full_w), min(dy + ch, full_h)))

    def _resolve_chrome_render_child(self) -> int | None:
        import win32gui

        found: list[int] = []

        def _child_cb(child_hwnd: int, _: object) -> bool:
            cls = win32gui.GetClassName(child_hwnd) or ""
            if cls == "Chrome_RenderWidgetHostHWND":
                found.append(child_hwnd)
                return False
            return True

        try:
            win32gui.EnumChildWindows(self.hwnd, _child_cb, None)
        except Exception:
            pass
        return found[0] if found else None

    def drag(self, x0: int, y0: int, x1: int, y1: int, *, steps: int = 15) -> None:
        """Press at (x0, y0), move to (x1, y1) in steps, release (background messages).

        Scrolls the WebGL card lists; wheel messages do nothing there (live 2026-12-11).
        """
        import win32api
        import win32con
        import win32gui

        target_hwnd = self.hwnd
        a, b = (x0, y0), (x1, y1)
        if self.kind == "chrome":
            child = self._resolve_chrome_render_child()
            if child is not None:
                target_hwnd = child
                a = win32gui.ScreenToClient(child, win32gui.ClientToScreen(self.hwnd, (x0, y0)))
                b = win32gui.ScreenToClient(child, win32gui.ClientToScreen(self.hwnd, (x1, y1)))
        win32gui.PostMessage(target_hwnd, win32con.WM_MOUSEMOVE, 0, win32api.MAKELONG(*a))
        time.sleep(0.05)
        win32gui.PostMessage(target_hwnd, win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, win32api.MAKELONG(*a))
        time.sleep(0.08)
        for i in range(1, steps + 1):
            p = (int(a[0] + (b[0] - a[0]) * i / steps), int(a[1] + (b[1] - a[1]) * i / steps))
            win32gui.PostMessage(target_hwnd, win32con.WM_MOUSEMOVE, win32con.MK_LBUTTON, win32api.MAKELONG(*p))
            time.sleep(0.03)
        time.sleep(0.15)
        win32gui.PostMessage(target_hwnd, win32con.WM_LBUTTONUP, 0, win32api.MAKELONG(*b))

    def click(
        self,
        client_x: int,
        client_y: int,
        *,
        mode: Literal["background", "foreground"] = "background",
        jitter_px: int = 4,
    ) -> tuple[int, int]:
        """Dispatch left click at client coordinates with small bounded jitter."""
        import win32api
        import win32con
        import win32gui

        cw, ch = self.get_client_size()
        jx = random.randint(-jitter_px, jitter_px) if jitter_px > 0 else 0
        jy = random.randint(-jitter_px, jitter_px) if jitter_px > 0 else 0
        tx = min(max(client_x + jx, 1), max(cw - 2, 1))
        ty = min(max(client_y + jy, 1), max(ch - 2, 1))

        if mode == "background":
            target_hwnd = self.hwnd
            msg_x, msg_y = tx, ty
            if self.kind == "chrome":
                child = self._resolve_chrome_render_child()
                if child is not None:
                    sx, sy = win32gui.ClientToScreen(self.hwnd, (tx, ty))
                    cx, cy = win32gui.ScreenToClient(child, (sx, sy))
                    if cx >= 0 and cy >= 0:
                        target_hwnd = child
                        msg_x, msg_y = cx, cy

            lparam = win32api.MAKELONG(msg_x, msg_y)
            win32gui.PostMessage(target_hwnd, win32con.WM_MOUSEMOVE, 0, lparam)
            time.sleep(0.02)
            win32gui.PostMessage(
                target_hwnd, win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, lparam
            )
            time.sleep(random.uniform(0.04, 0.07))
            win32gui.PostMessage(target_hwnd, win32con.WM_LBUTTONUP, 0, lparam)
            return tx, ty

        # Explicit foreground fallback mode
        prev_pos = win32api.GetCursorPos()
        sx, sy = win32gui.ClientToScreen(self.hwnd, (tx, ty))
        try:
            win32gui.SetForegroundWindow(self.hwnd)
        except Exception:
            pass
        time.sleep(0.06)
        win32api.SetCursorPos((sx, sy))
        time.sleep(0.03)
        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
        time.sleep(random.uniform(0.04, 0.07))
        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
        time.sleep(0.03)
        win32api.SetCursorPos(prev_pos)
        return tx, ty
