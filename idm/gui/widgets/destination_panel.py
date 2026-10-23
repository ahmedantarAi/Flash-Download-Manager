"""Destination folder selector panel with folder picker dialog."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from tkinter import filedialog

import customtkinter as ctk

from idm.gui.theme import (
    BORDER_WIDTH,
    COLOR_BG_INPUT,
    COLOR_BORDER,
    COLOR_SECONDARY_BUTTON,
    COLOR_SECONDARY_HOVER,
    COLOR_TEXT_MAIN,
    COLOR_TEXT_MUTED,
    CORNER_RADIUS,
)


class DestinationPanel(ctk.CTkFrame):
    """Panel for displaying and selecting the download target directory."""

    def __init__(self, master: ctk.CTkBaseClass, **kwargs: object) -> None:
        super().__init__(master, fg_color="transparent", **kwargs)

        self._on_browse_cb: Callable[[Path], None] | None = None
        self._path = Path.home() / "Downloads"

        self.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            self,
            text="SAVE TO",
            font=("Segoe UI", 11, "bold"),
            text_color=COLOR_TEXT_MUTED,
            anchor="w",
        ).grid(row=0, column=0, padx=(0, 10), sticky="w")

        self._path_var = ctk.StringVar(value=str(self._path))

        self._entry = ctk.CTkEntry(
            self,
            textvariable=self._path_var,
            state="readonly",
            height=34,
            corner_radius=CORNER_RADIUS,
            fg_color=COLOR_BG_INPUT,
            border_width=BORDER_WIDTH,
            border_color=COLOR_BORDER,
            text_color=COLOR_TEXT_MAIN,
            font=("Consolas", 12),
        )
        self._entry.grid(row=0, column=1, sticky="ew", padx=(0, 8))

        self._browse_btn = ctk.CTkButton(
            self,
            text="Browse…",
            width=92,
            height=34,
            corner_radius=CORNER_RADIUS,
            font=("Segoe UI", 12, "bold"),
            fg_color=COLOR_SECONDARY_BUTTON,
            hover_color=COLOR_SECONDARY_HOVER,
            text_color=COLOR_TEXT_MAIN,
            command=self._on_browse_clicked,
        )
        self._browse_btn.grid(row=0, column=2)

    def get_path(self) -> Path:
        return self._path

    def set_path(self, path: Path) -> None:
        self._path = path
        self._path_var.set(str(path))

    def set_enabled(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        self._browse_btn.configure(state=state)

    def on_browse(self, callback: Callable[[Path], None]) -> None:
        self._on_browse_cb = callback

    def _on_browse_clicked(self) -> None:
        chosen = filedialog.askdirectory(
            parent=self.winfo_toplevel(),
            initialdir=str(self._path),
            mustexist=True,
            title="Select Download Folder",
        )
        if chosen:
            p = Path(chosen)
            self.set_path(p)
            if self._on_browse_cb:
                self._on_browse_cb(p)
