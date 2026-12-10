from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Any

# Authentic MAA v6.x neutral dark charcoal palette + blue active accents
BG_ROOT = "#1B1B1D"
BG_PANEL = "#242427"
BG_ELEVATED = "#2E2E32"
BG_INPUT = "#151517"
BORDER = "#38383D"

FG_MAIN = "#F4F4F5"
FG_SUB = "#D4D4D8"
FG_MUTED = "#9CA3AF"

MAA_BLUE = "#3B82F6"
MAA_BLUE_HOVER = "#2563EB"
MAA_BLUE_SOFT = "#1E3A5F"

# Task queue row background tints (idle / editing / running / completed / error)
ROW_IDLE = "#2A2A2E"
ROW_EDITING = "#253146"
ROW_RUNNING = "#1D3B5E"
ROW_COMPLETED = "#1D3A2B"
ROW_ERROR = "#491F24"

SAFE_GREEN = "#10B981"
SAFE_BG = "#064E3B"
WARN_AMBER = "#F59E0B"
DANGER_RED = "#EF4444"
DANGER_HOVER = "#DC2626"
INFO_CYAN = "#38BDF8"

FONT_FAMILY = "Microsoft YaHei UI"


def configure_maa_styles(root: tk.Misc) -> ttk.Style:
    """Configure ttk widgets to match MAA v6.x dark theme."""
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except Exception:
        pass

    style.configure("TFrame", background=BG_ROOT)
    style.configure("Panel.TFrame", background=BG_PANEL)
    style.configure("TLabel", background=BG_PANEL, foreground=FG_MAIN, font=(FONT_FAMILY, 9))
    style.configure("Root.TLabel", background=BG_ROOT, foreground=FG_MAIN, font=(FONT_FAMILY, 9))
    style.configure("Muted.TLabel", background=BG_PANEL, foreground=FG_MUTED, font=(FONT_FAMILY, 8))

    style.configure(
        "TCombobox",
        fieldbackground=BG_INPUT,
        background=BG_ELEVATED,
        foreground=FG_MAIN,
        arrowcolor=FG_MAIN,
        bordercolor=BORDER,
        lightcolor=BORDER,
        darkcolor=BORDER,
    )
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", BG_INPUT)],
        foreground=[("readonly", FG_MAIN)],
        selectbackground=[("readonly", MAA_BLUE_SOFT)],
        selectforeground=[("readonly", FG_MAIN)],
    )

    style.configure(
        "Dark.TCheckbutton",
        background=BG_PANEL,
        foreground=FG_MAIN,
        indicatorbackground=BG_INPUT,
        indicatorforeground=MAA_BLUE,
        font=(FONT_FAMILY, 9),
    )
    style.map(
        "Dark.TCheckbutton",
        background=[("active", BG_PANEL)],
        foreground=[("disabled", "#6B7280")],
    )

    # Dark Treeview for Crusade catalog & Hero lookup tables
    style.configure(
        "Maa.Treeview",
        background=BG_INPUT,
        fieldbackground=BG_INPUT,
        foreground=FG_MAIN,
        bordercolor=BORDER,
        rowheight=25,
        font=(FONT_FAMILY, 9),
    )
    style.configure(
        "Maa.Treeview.Heading",
        background=BG_ELEVATED,
        foreground=FG_SUB,
        bordercolor=BORDER,
        relief="flat",
        font=(FONT_FAMILY, 9, "bold"),
    )
    style.map(
        "Maa.Treeview",
        background=[("selected", MAA_BLUE_SOFT)],
        foreground=[("selected", FG_MAIN)],
    )
    style.map(
        "Maa.Treeview.Heading",
        background=[("active", "#3A3A40")],
    )
    return style


def make_flat_button(
    parent: tk.Widget,
    text: str,
    command: Any,
    *,
    bg: str = BG_ELEVATED,
    fg: str = FG_MAIN,
    active_bg: str = "#3F3F46",
    font: tuple[Any, ...] = (FONT_FAMILY, 9),
    padx: int = 10,
    pady: int = 5,
) -> tk.Button:
    return tk.Button(
        parent,
        text=text,
        command=command,
        bg=bg,
        fg=fg,
        activebackground=active_bg,
        activeforeground=FG_MAIN,
        disabledforeground="#71717A",
        relief="flat",
        bd=0,
        cursor="hand2",
        font=font,
        padx=padx,
        pady=pady,
    )


def make_card_frame(
    parent: tk.Widget,
    title: str | None = None,
    *,
    border_color: str = BORDER,
    fill: str = "x",
    expand: bool = False,
    pady: tuple[int, int] = (0, 8),
) -> tk.Frame:
    card = tk.Frame(
        parent,
        bg=BG_PANEL,
        highlightthickness=1,
        highlightbackground=border_color,
    )
    card.pack(fill=fill, expand=expand, pady=pady)
    if title:
        tk.Label(
            card,
            text=title,
            bg=BG_PANEL,
            fg=FG_MAIN,
            font=(FONT_FAMILY, 10, "bold"),
            anchor="w",
        ).pack(fill="x", padx=12, pady=(10, 6))
    return card


def make_labeled_combo(
    parent: tk.Widget,
    label: str,
    var: tk.StringVar,
    values: list[str],
    *,
    width: int = 20,
    on_change: Any = None,
) -> ttk.Combobox:
    row = tk.Frame(parent, bg=BG_PANEL)
    row.pack(fill="x", padx=12, pady=4)
    tk.Label(row, text=label, bg=BG_PANEL, fg=FG_SUB, font=(FONT_FAMILY, 9)).pack(side="left")
    cb = ttk.Combobox(row, textvariable=var, values=values, state="readonly", width=width)
    cb.pack(side="right")
    if on_change is not None:
        cb.bind("<<ComboboxSelected>>", on_change)
    return cb


def make_labeled_entry(
    parent: tk.Widget,
    label: str,
    var: tk.StringVar,
    *,
    width: int = 12,
    justify: str = "right",
) -> tk.Entry:
    row = tk.Frame(parent, bg=BG_PANEL)
    row.pack(fill="x", padx=12, pady=4)
    tk.Label(row, text=label, bg=BG_PANEL, fg=FG_SUB, font=(FONT_FAMILY, 9)).pack(side="left")
    entry = tk.Entry(
        row,
        textvariable=var,
        width=width,
        bg=BG_INPUT,
        fg=FG_MAIN,
        insertbackground=FG_MAIN,
        relief="flat",
        highlightthickness=1,
        highlightbackground=BORDER,
        justify=justify,  # type: ignore[arg-type]
        font=(FONT_FAMILY, 9),
    )
    entry.pack(side="right")
    return entry
