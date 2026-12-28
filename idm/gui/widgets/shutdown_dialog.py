"""60-second warning countdown modal for automatic PC shutdown on queue completion."""

from __future__ import annotations

from collections.abc import Callable

import customtkinter as ctk

from idm.config import SHUTDOWN_COUNTDOWN_S
from idm.gui.theme import (
    BORDER_WIDTH,
    COLOR_BG_WINDOW,
    COLOR_BORDER,
    COLOR_CANCEL_BUTTON_HOVER,
    COLOR_STATUS_DANGER,
    COLOR_STATUS_WARNING,
    COLOR_SURFACE_BUTTON,
    COLOR_TEXT_MAIN,
    CORNER_RADIUS,
)


class ShutdownCountdownDialog(ctk.CTkToplevel):
    """Modal countdown dialog offering an immediate 'Abort Shutdown' button."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        seconds: int = SHUTDOWN_COUNTDOWN_S,
        on_confirm: Callable[[], None] | None = None,
        on_abort: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(master, fg_color=COLOR_BG_WINDOW)
        self.title("Flash Download Manager — Automatic Shutdown")
        self.geometry("420x200")
        self.resizable(False, False)
        self.transient(master.winfo_toplevel())
        self.grab_set()

        self._remaining = max(1, seconds)
        self._on_confirm = on_confirm
        self._on_abort = on_abort
        self._aborted = False

        self.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            self,
            text="All downloads have completed!",
            font=("Segoe UI", 15, "bold"),
            text_color=COLOR_TEXT_MAIN,
        ).grid(row=0, column=0, padx=20, pady=(20, 6))

        self._countdown_lbl = ctk.CTkLabel(
            self,
            text=f"Shutting down PC in {self._remaining} seconds…",
            font=("Segoe UI", 13),
            text_color=COLOR_STATUS_WARNING,
        )
        self._countdown_lbl.grid(row=1, column=0, padx=20, pady=6)

        self._abort_btn = ctk.CTkButton(
            self,
            text="Abort Shutdown",
            height=38,
            width=180,
            corner_radius=CORNER_RADIUS,
            font=("Segoe UI", 13, "bold"),
            fg_color=COLOR_SURFACE_BUTTON,
            hover_color=COLOR_CANCEL_BUTTON_HOVER,
            border_width=BORDER_WIDTH,
            border_color=COLOR_BORDER,
            text_color=COLOR_STATUS_DANGER,
            command=self.abort,
        )
        self._abort_btn.grid(row=2, column=0, padx=20, pady=(16, 20))

        self.protocol("WM_DELETE_WINDOW", self.abort)
        self.after(1000, self._tick)

    def _tick(self) -> None:
        if self._aborted or not self.winfo_exists():
            return
        self._remaining -= 1
        if self._remaining <= 0:
            self._aborted = True
            if self._on_confirm:
                self._on_confirm()
            if self.winfo_exists():
                self.destroy()
            return
        self._countdown_lbl.configure(
            text=f"Shutting down PC in {self._remaining} seconds…"
        )
        self.after(1000, self._tick)

    def abort(self) -> None:
        if self._aborted:
            return
        self._aborted = True
        if self._on_abort:
            self._on_abort()
        if self.winfo_exists():
            self.destroy()
