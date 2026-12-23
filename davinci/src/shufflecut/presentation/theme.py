"""Visual tokens shared with the Premiere panel (premiere/public/styles.css)."""

from __future__ import annotations

import ctypes
import sys
import tkinter as tk
from contextlib import suppress
from tkinter import ttk

BACKGROUND = "#1f1f1f"
SURFACE = "#282828"
CONTROL = "#383838"
CONTROL_HOVER = "#444444"
LINE = "#3a3a3a"
TEXT = "#ededed"
MUTED = "#a6a6a6"
DISABLED = "#757575"
ACCENT = "#2478e5"
ACCENT_HOVER = "#3a8af2"
SUCCESS = "#4dbd74"
WARNING = "#e9bd5b"
ERROR = "#ff7b7b"

FONT = "Segoe UI"
FONT_STRONG = "Segoe UI Semibold"


def apply_theme(root: tk.Tk) -> None:
    root.configure(bg=BACKGROUND)
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(
        "Dark.TCombobox",
        fieldbackground=CONTROL,
        background=CONTROL,
        foreground=TEXT,
        arrowcolor=TEXT,
        bordercolor=LINE,
        lightcolor=CONTROL,
        darkcolor=CONTROL,
        insertcolor=TEXT,
        padding=(8, 4),
    )
    style.map(
        "Dark.TCombobox",
        fieldbackground=[("disabled", SURFACE), ("readonly", CONTROL)],
        background=[("disabled", SURFACE), ("active", CONTROL_HOVER)],
        foreground=[("disabled", DISABLED), ("readonly", TEXT)],
        arrowcolor=[("disabled", DISABLED)],
        bordercolor=[("focus", ACCENT)],
        selectbackground=[("readonly", CONTROL)],
        selectforeground=[("readonly", TEXT)],
    )
    for option, value in {
        "background": CONTROL,
        "foreground": TEXT,
        "selectBackground": ACCENT,
        "selectForeground": "#ffffff",
        "borderWidth": 0,
    }.items():
        root.option_add("*TCombobox*Listbox.%s" % option, value)


def use_dark_title_bar(root: tk.Tk) -> None:
    if not sys.platform.startswith("win"):
        return
    with suppress(Exception):
        root.update_idletasks()
        window = ctypes.windll.user32.GetParent(root.winfo_id())
        enabled = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            window, 20, ctypes.byref(enabled), ctypes.sizeof(enabled)
        )


def app_icon(root: tk.Tk) -> tk.PhotoImage:
    """Two shifted bars on the accent color: a cut clip whose parts changed places."""
    icon = tk.PhotoImage(master=root, width=32, height=32)
    icon.put(ACCENT, to=(0, 0, 32, 32))
    icon.put("#ffffff", to=(6, 8, 20, 14))
    icon.put("#ffffff", to=(12, 18, 26, 24))
    return icon
