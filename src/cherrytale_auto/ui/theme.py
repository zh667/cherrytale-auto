from __future__ import annotations

import ctypes
import sys
from dataclasses import dataclass

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

FONT_UI = '"Segoe UI Variable Text", "Microsoft YaHei UI", "Segoe UI", sans-serif'
FONT_MONO = '"Cascadia Mono", "JetBrains Mono", "Consolas", "Microsoft YaHei UI", monospace'


@dataclass(frozen=True)
class ThemeTokens:
    name: str
    is_dark: bool
    shell_bg: str          # Outer window chrome & left activity rail
    sidebar_bg: str        # Secondary navigation sidebar
    canvas_bg: str         # Main inset rounded workspace canvas
    surface_bg: str        # Grouped card background
    surface_raised: str    # Recessed / elevated inner control background
    surface_hover: str     # Row / button hover background
    surface_active: str    # Active nav item pill fill
    input_bg: str          # Search / select / input fill
    border: str            # Primary card border
    border_subtle: str     # Internal 1px row divider hairline
    border_strong: str     # Focused / hovered control border
    text_primary: str      # Primary foreground
    text_secondary: str    # Secondary foreground
    text_muted: str        # Muted descriptions & captions
    cta_bg: str            # Codex high-contrast primary pill CTA
    cta_fg: str            # Codex primary pill CTA text
    cta_hover: str         # Codex primary pill CTA hover
    accent: str            # Active switch / focus accent blue
    accent_hover: str      # Accent hover
    accent_soft: str       # Soft accent tint
    switch_off: str        # Unchecked switch track
    success: str           # Subtle emerald status
    success_soft: str      # Soft emerald pill background
    warning: str           # Subtle amber warning
    warning_soft: str      # Soft amber pill background
    danger: str            # Stop / block crimson
    danger_hover: str      # Stop hover
    danger_soft: str       # Soft crimson pill background


DARK_TOKENS = ThemeTokens(
    name="dark",
    is_dark=True,
    shell_bg="#202226",
    sidebar_bg="#17191C",
    canvas_bg="#111215",
    surface_bg="#16181C",
    surface_raised="#1C1F24",
    surface_hover="#202329",
    surface_active="#292D34",
    input_bg="#1A1D22",
    border="#262930",
    border_subtle="#1F2228",
    border_strong="#383D47",
    text_primary="#F2F3F5",
    text_secondary="#C6C9D0",
    text_muted="#858A94",
    cta_bg="#F3F4F6",
    cta_fg="#111215",
    cta_hover="#E2E4E9",
    accent="#2563EB",
    accent_hover="#1D4ED8",
    accent_soft="#17233B",
    switch_off="#31353E",
    success="#22C55E",
    success_soft="#132A1E",
    warning="#F59E0B",
    warning_soft="#2B2111",
    danger="#EF4444",
    danger_hover="#DC2626",
    danger_soft="#2D1619",
)

LIGHT_TOKENS = ThemeTokens(
    name="light",
    is_dark=False,
    shell_bg="#E9ECEF",
    sidebar_bg="#F3F4F6",
    canvas_bg="#FAFAFB",
    surface_bg="#FFFFFF",
    surface_raised="#F4F5F7",
    surface_hover="#EFF1F4",
    surface_active="#E4E7EC",
    input_bg="#F3F4F6",
    border="#E2E5EA",
    border_subtle="#ECEEF2",
    border_strong="#C8CDD6",
    text_primary="#141619",
    text_secondary="#3E434C",
    text_muted="#737984",
    cta_bg="#16181D",
    cta_fg="#FFFFFF",
    cta_hover="#2A2E37",
    accent="#2563EB",
    accent_hover="#1D4ED8",
    accent_soft="#E8F0FE",
    switch_off="#CBD0D8",
    success="#16A34A",
    success_soft="#E7F7ED",
    warning="#D97706",
    warning_soft="#FEF3C7",
    danger="#DC2626",
    danger_hover="#B91C1C",
    danger_soft="#FEE2E2",
)

# Clean 24x24 1.65px-stroke Lucide vector icon paths (zero emoji clutter)
_ICON_BODIES: dict[str, str] = {
    "home": '<path d="M3 10.5 12 3l9 7.5"/><path d="M5 9.5V20a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V9.5"/>',
    "calendar": '<rect x="3" y="4" width="18" height="17" rx="2.5"/><path d="M16 2v4M8 2v4M3 9.5h18"/><path d="m9 14.5 2 2 4-4"/>',
    "layers": '<path d="m12 3 9 4.5-9 4.5-9-4.5L12 3Z"/><path d="m3 12 9 4.5 9-4.5"/><path d="m3 16.5 9 4.5 9-4.5"/>',
    "compass": '<circle cx="12" cy="12" r="9"/><polygon points="15.8 8.2 13.7 13.7 8.2 15.8 10.3 10.3 15.8 8.2"/>',
    "settings": (
        '<circle cx="12" cy="12" r="3"/>'
        '<path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06'
        'a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09'
        'A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06'
        'a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09'
        'A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06'
        'a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09'
        'a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06'
        'a1.65 1.65 0 0 0-.33 1.82V9c.26.6.85 1 1.51 1H21a2 2 0 1 1 0 4h-.09'
        'a1.65 1.65 0 0 0-1.51 1Z"/>'
    ),
    "play": '<polygon points="7 5 19 12 7 19 7 5" fill="currentColor" stroke="currentColor"/>',
    "stop": '<rect x="6.5" y="6.5" width="11" height="11" rx="1.8" fill="currentColor" stroke="currentColor"/>',
    "search": '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.8-3.8"/>',
    "eye": '<path d="M2 12s3.6-6.5 10-6.5S22 12 22 12s-3.6 6.5-10 6.5S2 12 2 12Z"/><circle cx="12" cy="12" r="2.8"/>',
    "panel_left": '<rect x="3" y="4" width="18" height="16" rx="2.5"/><path d="M9 4v16"/>',
    "arrow_left": '<path d="M19 12H5"/><path d="m11 18-6-6 6-6"/>',
    "arrow_right": '<path d="M5 12h14"/><path d="m13 6 6 6-6 6"/>',
    "chevron_up": '<path d="m18 15-6-6-6 6"/>',
    "chevron_down": '<path d="m6 9 6 6 6-6"/>',
    "chevron_right": '<path d="m9 18 6-6-6-6"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "trash": '<path d="M4 7h16"/><path d="M10 11v6M14 11v6"/><path d="M6 7l1 12a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-12"/><path d="M9 7V4.5A1.5 1.5 0 0 1 10.5 3h3A1.5 1.5 0 0 1 15 4.5V7"/>',
    "refresh": '<path d="M20 11A8.1 8.1 0 0 0 4.5 9M4 5v4h4"/><path d="M4 13a8.1 8.1 0 0 0 15.5 2m.5 4v-4h-4"/>',
    "folder": '<path d="M3 7.5A2.5 2.5 0 0 1 5.5 5H9l2 2.5h7.5A2.5 2.5 0 0 1 21 10v8.5a2.5 2.5 0 0 1-2.5 2.5h-13A2.5 2.5 0 0 1 3 18.5v-11Z"/>',
    "file_text": '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8Z"/><path d="M14 3v5h5M9 13h6M9 17h4"/>',
    "bell": '<path d="M6 8a6 6 0 1 1 12 0c0 7 3 8.5 3 8.5H3S6 15 6 8Z"/><path d="M10.3 20a1.9 1.9 0 0 0 3.4 0"/>',
    "shield": '<path d="M12 3 5 6v5.5c0 4.6 3 8.8 7 9.8 4-1 7-5.2 7-9.8V6l-7-3Z"/><path d="m9.2 12 2 2 3.8-4"/>',
    "pin": '<path d="M12 17v5"/><path d="M8 3h8l-1.5 6 3 3v1.5h-11V12l3-3L8 3Z"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2v2.2M12 19.8V22M4.9 4.9l1.6 1.6M17.5 17.5l1.6 1.6M2 12h2.2M19.8 12H22M4.9 19.1l1.6-1.6M17.5 6.5l1.6-1.6"/>',
    "moon": '<path d="M20.5 14.5A8.5 8.5 0 0 1 9.5 3.5a8.5 8.5 0 1 0 11 11Z"/>',
    "terminal": '<rect x="3" y="4" width="18" height="16" rx="2.5"/><path d="m7.5 9.5 3 2.5-3 2.5M12.5 15h4"/>',
    "book": '<path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H19v17H6.5A2.5 2.5 0 0 1 4 17.5v-12Z"/><path d="M4 17.5A2.5 2.5 0 0 1 6.5 15H19"/>',
    "users": '<circle cx="9.5" cy="8.5" r="3.2"/><path d="M3.5 19.5a6 6 0 0 1 12 0"/><circle cx="17" cy="9" r="2.4"/><path d="M16.5 14.2a4.8 4.8 0 0 1 4 5.3"/>',
    "image": '<rect x="3" y="4" width="18" height="16" rx="2.5"/><circle cx="8.5" cy="9.5" r="1.5"/><path d="m21 15-4.5-4.5L7 20"/>',
    "list": '<path d="M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01"/>',
    "sliders": '<path d="M4 6h16M4 12h16M4 18h16"/><circle cx="9" cy="6" r="2"/><circle cx="15" cy="12" r="2"/><circle cx="10" cy="18" r="2"/>',
    "check": '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
}


def codex_pixmap(name: str, color: str, size: int = 16, dpr: float = 2.0) -> QPixmap:
    body = _ICON_BODIES.get(name, _ICON_BODIES["list"]).replace("currentColor", color)
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        f'stroke="{color}" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">'
        f"{body}</svg>"
    )
    px_size = max(int(round(size * dpr)), 1)
    pixmap = QPixmap(px_size, px_size)
    pixmap.fill(QColor(0, 0, 0, 0))
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    renderer.render(painter, QRectF(0, 0, px_size, px_size))
    painter.end()
    pixmap.setDevicePixelRatio(dpr)
    return pixmap


def codex_icon(name: str, color: str, size: int = 16) -> QIcon:
    return QIcon(codex_pixmap(name, color, size=size))


def apply_window_chrome_theme(hwnd: int, tokens: ThemeTokens) -> None:
    """Tint native Windows 11 titlebar to seamlessly match our Codex shell chrome."""
    if sys.platform != "win32" or not hwnd:
        return
    try:
        dwmapi = ctypes.windll.dwmapi
        dark_val = ctypes.c_int(1 if tokens.is_dark else 0)
        dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd), 20, ctypes.byref(dark_val), ctypes.sizeof(dark_val)
        )
        c = QColor(tokens.shell_bg)
        colorref = ctypes.c_uint32(c.red() | (c.green() << 8) | (c.blue() << 16))
        dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd), 35, ctypes.byref(colorref), ctypes.sizeof(colorref)
        )
    except Exception:
        pass


def build_app_stylesheet(t: ThemeTokens) -> str:
    """Build clean Codex / BAAS-Tauri global QSS for all widgets."""
    return f"""
    QMainWindow, QDialog {{
        background-color: {t.shell_bg};
        color: {t.text_primary};
        font-family: {FONT_UI};
        font-size: 13px;
    }}
    QWidget {{
        color: {t.text_primary};
        font-family: {FONT_UI};
        font-size: 13px;
    }}
    QLabel {{
        background: transparent;
    }}
    QFrame#ShellRoot {{
        background-color: {t.shell_bg};
    }}
    QFrame#ActivityRail {{
        background-color: {t.shell_bg};
        border: none;
    }}
    QFrame#SecondarySidebar {{
        background-color: {t.sidebar_bg};
        border-top-left-radius: 12px;
        border-bottom-left-radius: 12px;
        border-top: 1px solid {t.border};
        border-left: 1px solid {t.border};
        border-bottom: 1px solid {t.border};
        border-right: 1px solid {t.border_subtle};
    }}
    QFrame#WorkspaceCanvas {{
        background-color: {t.canvas_bg};
        border-top-right-radius: 12px;
        border-bottom-right-radius: 12px;
        border-top: 1px solid {t.border};
        border-right: 1px solid {t.border};
        border-bottom: 1px solid {t.border};
    }}
    QFrame#WorkspaceCanvasFull {{
        background-color: {t.canvas_bg};
        border-radius: 12px;
        border: 1px solid {t.border};
    }}
    QFrame#CodexCard {{
        background-color: {t.surface_bg};
        border: 1px solid {t.border};
        border-radius: 13px;
    }}
    QFrame#RecessedPanel {{
        background-color: {t.canvas_bg};
        border-top: 1px solid {t.border_subtle};
    }}
    QFrame#Hairline {{
        background-color: {t.border_subtle};
        max-height: 1px;
        min-height: 1px;
        border: none;
    }}
    QScrollArea {{
        background: transparent;
        border: none;
    }}
    QScrollArea > QWidget > QWidget {{
        background: transparent;
    }}
    QScrollBar:vertical {{
        background: transparent;
        width: 8px;
        margin: 4px 2px 4px 0px;
    }}
    QScrollBar::handle:vertical {{
        background: {t.border_strong};
        border-radius: 3px;
        min-height: 28px;
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
        background: none;
        height: 0px;
    }}
    QScrollBar:horizontal {{
        background: transparent;
        height: 8px;
        margin: 0px 4px 2px 4px;
    }}
    QScrollBar::handle:horizontal {{
        background: {t.border_strong};
        border-radius: 3px;
        min-width: 28px;
    }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
        width: 0px;
    }}
    QPushButton#CtaStartBtn {{
        background-color: {t.cta_bg};
        color: {t.cta_fg};
        border: none;
        border-radius: 17px;
        padding: 0px 18px;
        min-height: 34px;
        font-weight: 600;
        font-size: 13px;
    }}
    QPushButton#CtaStartBtn:hover {{
        background-color: {t.cta_hover};
    }}
    QPushButton#CtaStopBtn {{
        background-color: {t.danger};
        color: #FFFFFF;
        border: none;
        border-radius: 17px;
        padding: 0px 18px;
        min-height: 34px;
        font-weight: 600;
        font-size: 13px;
    }}
    QPushButton#CtaStopBtn:hover {{
        background-color: {t.danger_hover};
    }}
    QPushButton#AccentBtn {{
        background-color: {t.accent};
        color: #FFFFFF;
        border: none;
        border-radius: 9px;
        padding: 0px 15px;
        min-height: 32px;
        font-weight: 600;
    }}
    QPushButton#AccentBtn:hover {{
        background-color: {t.accent_hover};
    }}
    QPushButton#GhostBtn {{
        background-color: {t.surface_raised};
        color: {t.text_primary};
        border: 1px solid {t.border};
        border-radius: 9px;
        padding: 0px 13px;
        min-height: 32px;
        font-weight: 500;
    }}
    QPushButton#GhostBtn:hover {{
        background-color: {t.surface_hover};
        border-color: {t.border_strong};
    }}
    QPushButton#GhostBtn:disabled {{
        color: {t.text_muted};
        background-color: {t.surface_bg};
    }}
    QPushButton#SubtleTextBtn {{
        background: transparent;
        color: {t.text_muted};
        border: none;
        border-radius: 6px;
        padding: 4px 8px;
        font-size: 12px;
        font-weight: 500;
    }}
    QPushButton#SubtleTextBtn:hover {{
        background-color: {t.surface_hover};
        color: {t.text_primary};
    }}
    QPushButton#IconToolBtn {{
        background: transparent;
        border: 1px solid transparent;
        border-radius: 8px;
    }}
    QPushButton#IconToolBtn:hover {{
        background-color: {t.surface_hover};
        border-color: {t.border};
    }}
    QPushButton#IconToolBtn[active="true"] {{
        background-color: {t.surface_active};
        border-color: {t.border_strong};
    }}
    QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
        background-color: {t.input_bg};
        color: {t.text_primary};
        border: 1px solid {t.border};
        border-radius: 8px;
        padding: 5px 10px;
        min-height: 22px;
        selection-background-color: {t.accent};
    }}
    QSpinBox, QDoubleSpinBox {{
        padding-right: 22px;
    }}
    QSpinBox::up-button, QDoubleSpinBox::up-button {{
        subcontrol-origin: border;
        subcontrol-position: top right;
        width: 20px;
        border-left: 1px solid {t.border_subtle};
        border-bottom: 1px solid {t.border_subtle};
        border-top-right-radius: 7px;
        background: transparent;
    }}
    QSpinBox::down-button, QDoubleSpinBox::down-button {{
        subcontrol-origin: border;
        subcontrol-position: bottom right;
        width: 20px;
        border-left: 1px solid {t.border_subtle};
        border-bottom-right-radius: 7px;
        background: transparent;
    }}
    QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
    QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {{
        background-color: {t.surface_hover};
    }}
    QLineEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover, QComboBox:hover {{
        border-color: {t.border_strong};
    }}
    QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{
        border-color: {t.accent};
    }}
    QComboBox::drop-down {{
        border: none;
        width: 24px;
    }}
    QComboBox QAbstractItemView {{
        background-color: {t.surface_bg};
        color: {t.text_primary};
        border: 1px solid {t.border_strong};
        padding: 0px;
        outline: 0;
        selection-background-color: {t.surface_active};
        selection-color: {t.text_primary};
    }}
    QComboBox QAbstractItemView::item {{
        min-height: 30px;
        padding: 3px 10px;
    }}
    QListWidget {{
        background-color: {t.surface_bg};
        color: {t.text_primary};
        border: 1px solid {t.border};
        border-radius: 10px;
        padding: 4px;
        outline: 0;
    }}
    QListWidget::item {{
        padding: 7px 10px;
        border-radius: 7px;
    }}
    QListWidget::item:hover {{
        background-color: {t.surface_hover};
    }}
    QListWidget::item:selected {{
        background-color: {t.surface_active};
        color: {t.text_primary};
    }}
    QTableWidget {{
        background-color: transparent;
        color: {t.text_primary};
        border: none;
        gridline-color: {t.border_subtle};
        selection-background-color: {t.surface_active};
        selection-color: {t.text_primary};
        outline: 0;
    }}
    QHeaderView::section {{
        background-color: {t.surface_raised};
        color: {t.text_muted};
        border: none;
        border-bottom: 1px solid {t.border};
        padding: 7px 10px;
        font-size: 12px;
        font-weight: 600;
    }}
    QTextEdit {{
        background-color: transparent;
        color: {t.text_primary};
        border: none;
        font-family: {FONT_MONO};
        font-size: 12.5px;
    }}
    QToolTip {{
        background-color: {t.surface_raised};
        color: {t.text_primary};
        border: 1px solid {t.border_strong};
        border-radius: 6px;
        padding: 5px 8px;
    }}
    """
