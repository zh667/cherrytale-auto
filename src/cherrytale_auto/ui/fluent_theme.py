"""Black / white Fluent theme for the whole window.

The look only uses black and white: in light mode the accent (primary buttons, checked boxes,
switches) is near-black, in dark mode it is near-white. Result colours in the run log (win /
defeat / skip) and the diamond warning keep green, red and amber.

Pages that still use the older hand-written widgets (stage selector, tools, report dialog) get
`legacy_tokens()`: the old light/dark palette with the blue accent swapped for black/white.
"""

from __future__ import annotations

from dataclasses import replace

from qfluentwidgets import Theme, isDarkTheme, qconfig, setTheme, setThemeColor, themeColor

from cherrytale_auto.ui.theme import DARK_TOKENS, LIGHT_TOKENS, ThemeTokens

THEME_MODES: dict[str, str] = {"auto": "跟随系统", "light": "白色", "dark": "黑色"}
_QF_THEMES = {"auto": Theme.AUTO, "light": Theme.LIGHT, "dark": Theme.DARK}

ACCENT_LIGHT = "#1C1C1C"
ACCENT_DARK = "#F2F2F2"

# Result colours (light, dark) used by the run log and stat numbers.
OK = ("#0F7B0F", "#6CCB5F")
WARN = ("#9D5D00", "#FCE100")
ERR = ("#C42B1C", "#FF99A4")
STOP_RED = "#C42B1C"


def normalize_mode(mode: object) -> str:
    """Map a saved value (old files stored only 'dark' / 'light') to auto / light / dark."""
    m = str(mode or "").strip().lower()
    return m if m in _QF_THEMES else "auto"


def apply_mode(mode: str) -> None:
    """Switch theme and accent. Skips the work when nothing changes: every switch restyles every
    live widget, which is slow. Widgets that are hidden get restyled when they are next shown."""
    target = _QF_THEMES[normalize_mode(mode)]
    if qconfig.get(qconfig.themeMode) != target or target == Theme.AUTO:
        setTheme(target, lazy=True)
    sync_accent()


def sync_accent() -> None:
    want = ACCENT_DARK if isDarkTheme() else ACCENT_LIGHT
    if themeColor().name().lower() != want.lower():
        setThemeColor(want, lazy=True)


def pick(pair: tuple[str, str]) -> str:
    return pair[1] if isDarkTheme() else pair[0]


def legacy_tokens() -> ThemeTokens:
    if isDarkTheme():
        return replace(
            DARK_TOKENS,
            accent=ACCENT_DARK,
            accent_hover="#FFFFFF",
            accent_soft="#333333",
            cta_bg=ACCENT_DARK,
            cta_fg="#111111",
            cta_hover="#FFFFFF",
        )
    return replace(
        LIGHT_TOKENS,
        accent=ACCENT_LIGHT,
        accent_hover="#000000",
        accent_soft="#ECECEC",
    )
