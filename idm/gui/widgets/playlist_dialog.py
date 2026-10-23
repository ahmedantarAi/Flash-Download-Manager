"""Interactive checklist dialog for selecting subset of YouTube playlist items."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

import customtkinter as ctk

from idm.gui.theme import (
    BORDER_WIDTH,
    CARD_CORNER_RADIUS,
    COLOR_BG_CARD,
    COLOR_BG_WINDOW,
    COLOR_BORDER,
    COLOR_PRIMARY_ACCENT,
    COLOR_PRIMARY_HOVER,
    COLOR_PRIMARY_TEXT,
    COLOR_SECONDARY_BUTTON,
    COLOR_SECONDARY_HOVER,
    COLOR_TEXT_MAIN,
    CORNER_RADIUS,
)


class PlaylistSelectorDialog(ctk.CTkToplevel):
    """Modal dialog displaying indexed playlist videos with checkboxes and Select/Deselect All."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        entries: Sequence[dict[str, Any]],
        preselected: set[int] | None = None,
        on_apply: Callable[[list[int]], None] | None = None,
    ) -> None:
        super().__init__(master, fg_color=COLOR_BG_WINDOW)
        self.title(f"Flash Download Manager — Select Playlist Videos ({len(entries)} items)")
        self.geometry("620x460")
        self.minsize(480, 340)
        self.transient(master.winfo_toplevel())
        self.grab_set()

        self._entries = list(entries)
        self._on_apply = on_apply
        self._vars: dict[int, ctk.BooleanVar] = {}

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        # Row 0: Header & Select All / Deselect All helpers
        top_bar = ctk.CTkFrame(self, fg_color="transparent")
        top_bar.grid(row=0, column=0, sticky="ew", padx=16, pady=(12, 6))
        top_bar.grid_columnconfigure(0, weight=1)

        self._summary_lbl = ctk.CTkLabel(
            top_bar,
            text="",
            font=("Segoe UI", 13, "bold"),
            text_color=COLOR_TEXT_MAIN,
            anchor="w",
        )
        self._summary_lbl.grid(row=0, column=0, sticky="w")

        ctk.CTkButton(
            top_bar,
            text="Select All",
            width=95,
            height=30,
            corner_radius=CORNER_RADIUS,
            fg_color=COLOR_SECONDARY_BUTTON,
            hover_color=COLOR_SECONDARY_HOVER,
            text_color=COLOR_TEXT_MAIN,
            command=self.select_all,
        ).grid(row=0, column=1, padx=(6, 6))

        ctk.CTkButton(
            top_bar,
            text="Deselect All",
            width=100,
            height=30,
            corner_radius=CORNER_RADIUS,
            fg_color=COLOR_SECONDARY_BUTTON,
            hover_color=COLOR_SECONDARY_HOVER,
            text_color=COLOR_TEXT_MAIN,
            command=self.deselect_all,
        ).grid(row=0, column=2)

        # Row 1: Scrollable checklist
        self._scroll = ctk.CTkScrollableFrame(
            self,
            fg_color=COLOR_BG_CARD,
            corner_radius=CARD_CORNER_RADIUS,
            border_width=BORDER_WIDTH,
            border_color=COLOR_BORDER,
        )
        self._scroll.grid(row=1, column=0, sticky="nsew", padx=16, pady=6)
        self._scroll.grid_columnconfigure(0, weight=1)

        for i, entry in enumerate(self._entries):
            idx = int(entry.get("index", i + 1))
            title = str(entry.get("title") or f"Video {idx}")
            checked = True if preselected is None else (idx in preselected)
            var = ctk.BooleanVar(value=checked)
            var.trace_add("write", lambda *_a: self._update_summary())
            self._vars[idx] = var

            cb = ctk.CTkCheckBox(
                self._scroll,
                text=f"{idx:02d}.  {title}",
                variable=var,
                font=("Segoe UI", 12),
                text_color=COLOR_TEXT_MAIN,
                fg_color=COLOR_PRIMARY_ACCENT,
                hover_color=COLOR_PRIMARY_HOVER,
                border_color=COLOR_BORDER,
                corner_radius=4,
            )
            cb.grid(row=i, column=0, sticky="w", padx=8, pady=4)

        # Row 2: Footer buttons
        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.grid(row=2, column=0, sticky="ew", padx=16, pady=(6, 14))
        footer.grid_columnconfigure(0, weight=1)

        ctk.CTkButton(
            footer,
            text="Cancel",
            width=90,
            height=34,
            corner_radius=CORNER_RADIUS,
            fg_color=COLOR_SECONDARY_BUTTON,
            hover_color=COLOR_SECONDARY_HOVER,
            text_color=COLOR_TEXT_MAIN,
            command=self.destroy,
        ).grid(row=0, column=1, padx=(0, 8))

        ctk.CTkButton(
            footer,
            text="Apply Selection",
            width=130,
            height=34,
            corner_radius=CORNER_RADIUS,
            font=("Segoe UI", 12, "bold"),
            fg_color=COLOR_PRIMARY_ACCENT,
            hover_color=COLOR_PRIMARY_HOVER,
            text_color=COLOR_PRIMARY_TEXT,
            command=self._apply,
        ).grid(row=0, column=2)

        self._update_summary()

    def select_all(self) -> None:
        for var in self._vars.values():
            var.set(True)
        self._update_summary()

    def deselect_all(self) -> None:
        for var in self._vars.values():
            var.set(False)
        self._update_summary()

    def get_selected_indices(self) -> list[int]:
        return sorted(idx for idx, var in self._vars.items() if var.get())

    def _update_summary(self) -> None:
        sel = len(self.get_selected_indices())
        total = len(self._vars)
        self._summary_lbl.configure(text=f"Selected {sel} of {total} videos")

    def _apply(self) -> None:
        selected = self.get_selected_indices()
        if self._on_apply:
            self._on_apply(selected)
        self.destroy()
