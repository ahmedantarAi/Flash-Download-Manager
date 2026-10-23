"""Status bar displaying live status messages, tool health badges, and open folder button."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable
from pathlib import Path

import customtkinter as ctk

from idm.gui.theme import (
    BORDER_WIDTH,
    COLOR_BG_CARD,
    COLOR_BG_INPUT,
    COLOR_BORDER,
    COLOR_SECONDARY_BUTTON,
    COLOR_SECONDARY_HOVER,
    COLOR_STATUS_DANGER,
    COLOR_STATUS_SUCCESS,
    COLOR_STATUS_WARNING,
    COLOR_SURFACE_BUTTON,
    COLOR_SURFACE_BUTTON_HOVER,
    COLOR_TEXT_MAIN,
    CORNER_RADIUS,
    SEVERITY_COLORS,
    StatusSeverity,
)
from idm.utils.tool_locator import ToolStatus


class StatusBar(ctk.CTkFrame):
    """Status bar with status label, tool status badges, and open folder button."""

    def __init__(self, master: ctk.CTkBaseClass, **kwargs: object) -> None:
        super().__init__(
            master,
            fg_color=COLOR_BG_CARD,
            corner_radius=CORNER_RADIUS,
            border_width=BORDER_WIDTH,
            border_color=COLOR_BORDER,
            **kwargs,
        )

        self._on_recheck_cb: Callable[[], None] | None = None
        self._target_folder: Path | None = None

        self.grid_columnconfigure(0, weight=1)

        # Left: Status message
        self._status_lbl = ctk.CTkLabel(
            self,
            text="Ready",
            font=("Segoe UI", 12),
            text_color=SEVERITY_COLORS[StatusSeverity.INFO],
            anchor="w",
            wraplength=460,
        )
        self._status_lbl.grid(row=0, column=0, sticky="w", padx=(12, 10), pady=6)

        # Right container: Open folder + Badges
        right_container = ctk.CTkFrame(self, fg_color="transparent")
        right_container.grid(row=0, column=1, sticky="e", padx=(0, 8), pady=6)

        self._open_btn = ctk.CTkButton(
            right_container,
            text="Open Folder",
            width=96,
            height=24,
            corner_radius=CORNER_RADIUS,
            font=("Segoe UI", 11, "bold"),
            fg_color=COLOR_SURFACE_BUTTON,
            hover_color=COLOR_SURFACE_BUTTON_HOVER,
            border_width=BORDER_WIDTH,
            border_color=COLOR_BORDER,
            text_color=COLOR_TEXT_MAIN,
            command=self._on_open_clicked,
        )
        self._open_btn.pack(side="left", padx=(0, 8))
        self._open_btn.pack_forget()  # Hidden by default

        # ffmpeg badge
        self._ffmpeg_badge = ctk.CTkButton(
            right_container,
            text="ffmpeg ✗",
            width=76,
            height=22,
            corner_radius=4,
            font=("Consolas", 10, "bold"),
            fg_color=COLOR_BG_INPUT,
            hover_color=COLOR_SECONDARY_HOVER,
            border_width=BORDER_WIDTH,
            border_color=COLOR_BORDER,
            text_color=COLOR_STATUS_DANGER,
            command=self._on_badge_clicked,
        )
        self._ffmpeg_badge.pack(side="left", padx=2)

        # JS Runtime badge
        self._js_badge = ctk.CTkButton(
            right_container,
            text="JS ✗",
            width=60,
            height=22,
            corner_radius=4,
            font=("Consolas", 10, "bold"),
            fg_color=COLOR_BG_INPUT,
            hover_color=COLOR_SECONDARY_HOVER,
            border_width=BORDER_WIDTH,
            border_color=COLOR_BORDER,
            text_color=COLOR_STATUS_WARNING,
            command=self._on_badge_clicked,
        )
        self._js_badge.pack(side="left", padx=2)

        # aria2c Turbo badge
        self._aria2_badge = ctk.CTkButton(
            right_container,
            text="aria2c: Missing (Fallback Active)",
            width=165,
            height=22,
            corner_radius=4,
            font=("Consolas", 10, "bold"),
            fg_color=COLOR_BG_INPUT,
            hover_color=COLOR_SECONDARY_HOVER,
            border_width=BORDER_WIDTH,
            border_color=COLOR_BORDER,
            text_color=COLOR_STATUS_WARNING,
            command=self._on_badge_clicked,
        )
        self._aria2_badge.pack(side="left", padx=2)

        # Re-check Tools button
        self._recheck_btn = ctk.CTkButton(
            right_container,
            text="Re-check Tools",
            width=92,
            height=22,
            corner_radius=4,
            font=("Segoe UI", 10, "bold"),
            fg_color=COLOR_SECONDARY_BUTTON,
            hover_color=COLOR_SECONDARY_HOVER,
            text_color=COLOR_TEXT_MAIN,
            command=self._on_badge_clicked,
        )
        self._recheck_btn.pack(side="left", padx=(4, 0))

    def set_status(
        self,
        text: str,
        severity: StatusSeverity = StatusSeverity.INFO,
    ) -> None:
        """Update status message and text color."""
        color = SEVERITY_COLORS.get(severity, SEVERITY_COLORS[StatusSeverity.INFO])
        self._status_lbl.configure(text=text, text_color=color)

    def show_open_folder(self, path: Path | None) -> None:
        """Show or hide the 'Open Folder' button for a completed download path."""
        if path is not None:
            self._target_folder = path.parent if path.is_file() else path
            self._open_btn.pack(side="left", padx=(0, 8))
        else:
            self._target_folder = None
            self._open_btn.pack_forget()

    def set_tools(self, tools: ToolStatus) -> None:
        """Update tool status badges based on detected tool health."""
        # ffmpeg badge
        if tools.ffmpeg.available:
            ver = tools.ffmpeg.version or ""
            short_ver = ver.split("-")[0] if ver else ""
            txt = f"ffmpeg ✓ {short_ver}".strip()
            color = COLOR_STATUS_SUCCESS if tools.ffprobe.available else COLOR_STATUS_WARNING
            self._ffmpeg_badge.configure(text=txt, text_color=color)
        else:
            self._ffmpeg_badge.configure(
                text="ffmpeg ✗",
                text_color=COLOR_STATUS_DANGER,
            )

        # JS Runtime badge
        if tools.js_runtime.available:
            name = tools.js_runtime.name.capitalize()
            self._js_badge.configure(
                text=f"{name} ✓",
                text_color=COLOR_STATUS_SUCCESS,
            )
        else:
            self._js_badge.configure(
                text="JS ✗",
                text_color=COLOR_STATUS_WARNING,
            )

        # aria2c badge
        if tools.aria2c.available:
            ver = tools.aria2c.version or ""
            short_ver = ver.split("-")[0] if ver else ""
            ver_suffix = f" (v{short_ver})" if short_ver else ""
            self._aria2_badge.configure(
                text=f"aria2c: OK{ver_suffix}",
                text_color=COLOR_STATUS_SUCCESS,
            )
        else:
            self._aria2_badge.configure(
                text="aria2c: Missing (Fallback Active)",
                text_color=COLOR_STATUS_WARNING,
            )

    @property
    def aria2_badge_text(self) -> str:
        """Return current text displayed on the aria2c status badge."""
        return str(self._aria2_badge.cget("text"))

    def on_recheck_tools(self, callback: Callable[[], None]) -> None:
        self._on_recheck_cb = callback

    def _on_badge_clicked(self) -> None:
        if self._on_recheck_cb:
            self._on_recheck_cb()

    def _on_open_clicked(self) -> None:
        if not self._target_folder or not self._target_folder.exists():
            return
        try:
            if os.name == "nt":
                os.startfile(str(self._target_folder))
            elif os.uname().sysname == "Darwin":
                subprocess.Popen(["open", str(self._target_folder)])
            else:
                subprocess.Popen(["xdg-open", str(self._target_folder)])
        except Exception:
            pass
