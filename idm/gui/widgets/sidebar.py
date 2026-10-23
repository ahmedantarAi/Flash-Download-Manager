"""Left sidebar navigation panel with brand header, 16x badge, view switcher, and diagnostics."""

from __future__ import annotations

from collections.abc import Callable
from enum import StrEnum

import customtkinter as ctk

from idm.gui.theme import (
    BORDER_WIDTH,
    COLOR_BG_INPUT,
    COLOR_BG_SIDEBAR,
    COLOR_BORDER,
    COLOR_PRIMARY_ACCENT,
    COLOR_PRIMARY_TEXT,
    COLOR_SECONDARY_BUTTON,
    COLOR_SECONDARY_HOVER,
    COLOR_STATUS_DANGER,
    COLOR_STATUS_SUCCESS,
    COLOR_STATUS_WARNING,
    COLOR_TEXT_MAIN,
    COLOR_TEXT_MUTED,
    CORNER_RADIUS,
    SIDEBAR_WIDTH,
)
from idm.utils.tool_locator import ToolStatus


class NavSection(StrEnum):
    ACTIVE = "active"
    QUEUE = "queue"
    COMPLETED = "completed"
    SETTINGS = "settings"


_NAV_ITEMS: tuple[tuple[NavSection, str], ...] = (
    (NavSection.ACTIVE, "Active Tasks"),
    (NavSection.QUEUE, "Download Queue"),
    (NavSection.COMPLETED, "Completed"),
    (NavSection.SETTINGS, "Settings & Tools"),
)


class Sidebar(ctk.CTkFrame):
    """Fixed-width left navigation sidebar with header badge, view buttons, and diagnostic footer."""

    def __init__(self, master: ctk.CTkBaseClass, **kwargs: object) -> None:
        super().__init__(
            master,
            width=SIDEBAR_WIDTH,
            fg_color=COLOR_BG_SIDEBAR,
            corner_radius=0,
            border_width=0,
            **kwargs,
        )
        self.grid_propagate(False)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)  # Spacer row pushes diagnostics to bottom

        self._active_section: NavSection = NavSection.ACTIVE
        self._on_nav_cb: Callable[[NavSection], None] | None = None
        self._on_recheck_cb: Callable[[], None] | None = None
        self._turbo_enabled: bool = True
        self._tools: ToolStatus | None = None

        # Right border line (1px)
        border_line = ctk.CTkFrame(self, width=1, fg_color=COLOR_BORDER, corner_radius=0)
        border_line.place(relx=1.0, rely=0.0, relheight=1.0, anchor="ne")

        # 1. Header: FlashDM + compact 16x green badge
        header_frame = ctk.CTkFrame(self, fg_color="transparent")
        header_frame.grid(row=0, column=0, sticky="ew", padx=16, pady=(20, 16))
        header_frame.grid_columnconfigure(0, weight=1)

        title_row = ctk.CTkFrame(header_frame, fg_color="transparent")
        title_row.grid(row=0, column=0, sticky="ew")

        self._brand_lbl = ctk.CTkLabel(
            title_row,
            text="FlashDM",
            font=("Segoe UI", 18, "bold"),
            text_color=COLOR_TEXT_MAIN,
            anchor="w",
        )
        self._brand_lbl.pack(side="left")

        self._turbo_badge = ctk.CTkLabel(
            title_row,
            text=" 16x ",
            font=("Consolas", 11, "bold"),
            fg_color=COLOR_STATUS_SUCCESS,
            text_color="#0b1f10",
            corner_radius=4,
            height=20,
        )
        self._turbo_badge.pack(side="left", padx=(8, 0))

        self._subtitle_lbl = ctk.CTkLabel(
            header_frame,
            text="Flash Download Manager",
            font=("Segoe UI", 11),
            text_color=COLOR_TEXT_MUTED,
            anchor="w",
        )
        self._subtitle_lbl.grid(row=1, column=0, sticky="w", pady=(2, 0))

        # 2. Navigation Buttons
        nav_frame = ctk.CTkFrame(self, fg_color="transparent")
        nav_frame.grid(row=1, column=0, sticky="ew", padx=12, pady=(4, 8))
        nav_frame.grid_columnconfigure(0, weight=1)

        self._nav_buttons: dict[NavSection, ctk.CTkButton] = {}
        for idx, (section, label) in enumerate(_NAV_ITEMS):
            btn = ctk.CTkButton(
                nav_frame,
                text=label,
                anchor="w",
                height=36,
                corner_radius=CORNER_RADIUS,
                font=("Segoe UI", 13, "bold" if section == NavSection.ACTIVE else "normal"),
                fg_color=COLOR_PRIMARY_ACCENT if section == NavSection.ACTIVE else "transparent",
                hover_color=COLOR_SECONDARY_HOVER,
                text_color=COLOR_PRIMARY_TEXT if section == NavSection.ACTIVE else COLOR_TEXT_MAIN,
                command=lambda s=section: self.select_section(s),
            )
            btn.grid(row=idx, column=0, sticky="ew", pady=3)
            self._nav_buttons[section] = btn

        # 3. Footer Diagnostic Box
        diag_box = ctk.CTkFrame(
            self,
            fg_color=COLOR_BG_INPUT,
            corner_radius=CORNER_RADIUS,
            border_width=BORDER_WIDTH,
            border_color=COLOR_BORDER,
        )
        diag_box.grid(row=3, column=0, sticky="ew", padx=12, pady=(8, 16))
        diag_box.grid_columnconfigure(0, weight=1)

        diag_header = ctk.CTkFrame(diag_box, fg_color="transparent")
        diag_header.grid(row=0, column=0, sticky="ew", padx=10, pady=(8, 4))
        diag_header.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            diag_header,
            text="ENGINE DIAGNOSTICS",
            font=("Segoe UI", 10, "bold"),
            text_color=COLOR_TEXT_MUTED,
            anchor="w",
        ).grid(row=0, column=0, sticky="w")

        self._aria2_diag_lbl = ctk.CTkLabel(
            diag_box,
            text="• aria2c: checking…",
            font=("Consolas", 11),
            text_color=COLOR_TEXT_MUTED,
            anchor="w",
        )
        self._aria2_diag_lbl.grid(row=1, column=0, sticky="w", padx=10, pady=1)

        self._ffmpeg_diag_lbl = ctk.CTkLabel(
            diag_box,
            text="• ffmpeg: checking…",
            font=("Consolas", 11),
            text_color=COLOR_TEXT_MUTED,
            anchor="w",
        )
        self._ffmpeg_diag_lbl.grid(row=2, column=0, sticky="w", padx=10, pady=1)

        self._deno_diag_lbl = ctk.CTkLabel(
            diag_box,
            text="• deno:   checking…",
            font=("Consolas", 11),
            text_color=COLOR_TEXT_MUTED,
            anchor="w",
        )
        self._deno_diag_lbl.grid(row=3, column=0, sticky="w", padx=10, pady=1)

        self._recheck_btn = ctk.CTkButton(
            diag_box,
            text="Re-check",
            height=26,
            corner_radius=CORNER_RADIUS,
            font=("Segoe UI", 11, "bold"),
            fg_color=COLOR_SECONDARY_BUTTON,
            hover_color=COLOR_SECONDARY_HOVER,
            text_color=COLOR_TEXT_MAIN,
            command=self._on_recheck_clicked,
        )
        self._recheck_btn.grid(row=4, column=0, sticky="ew", padx=10, pady=(6, 10))

    @property
    def active_section(self) -> NavSection:
        return self._active_section

    def select_section(self, section: NavSection | str) -> None:
        """Highlight the selected navigation button and notify listener."""
        resolved = NavSection(section) if not isinstance(section, NavSection) else section
        self._active_section = resolved
        for sec, btn in self._nav_buttons.items():
            is_sel = sec == resolved
            btn.configure(
                fg_color=COLOR_PRIMARY_ACCENT if is_sel else "transparent",
                text_color=COLOR_PRIMARY_TEXT if is_sel else COLOR_TEXT_MAIN,
                font=("Segoe UI", 13, "bold" if is_sel else "normal"),
            )
        if self._on_nav_cb:
            self._on_nav_cb(resolved)

    def update_counts(self, queue_count: int = 0, completed_count: int = 0) -> None:
        """Update badge counts on Download Queue and Completed nav buttons."""
        q_label = f"Download Queue ({queue_count})" if queue_count > 0 else "Download Queue"
        c_label = f"Completed ({completed_count})" if completed_count > 0 else "Completed"
        self._nav_buttons[NavSection.QUEUE].configure(text=q_label)
        self._nav_buttons[NavSection.COMPLETED].configure(text=c_label)

    def set_turbo_active(self, active: bool) -> None:
        """Show or dim the 16x green badge in the sidebar header."""
        self._turbo_enabled = bool(active)
        self._refresh_turbo_badge()

    def set_tools(self, tools: ToolStatus, *, turbo_enabled: bool | None = None) -> None:
        """Update the footer diagnostic status indicators for aria2c, ffmpeg, and deno."""
        self._tools = tools
        if turbo_enabled is not None:
            self._turbo_enabled = turbo_enabled
        self._refresh_turbo_badge()

        # aria2c
        if tools.aria2c.available:
            ver = (tools.aria2c.version or "").split("-")[0]
            txt = f"● aria2c: v{ver}" if ver else "● aria2c: OK"
            self._aria2_diag_lbl.configure(text=txt, text_color=COLOR_STATUS_SUCCESS)
        else:
            self._aria2_diag_lbl.configure(
                text="○ aria2c: Fallback", text_color=COLOR_STATUS_WARNING
            )

        # ffmpeg
        if tools.ffmpeg.available:
            ver = (tools.ffmpeg.version or "").split("-")[0]
            txt = f"● ffmpeg: v{ver}" if ver else "● ffmpeg: OK"
            color = COLOR_STATUS_SUCCESS if tools.ffprobe.available else COLOR_STATUS_WARNING
            self._ffmpeg_diag_lbl.configure(text=txt, text_color=color)
        else:
            self._ffmpeg_diag_lbl.configure(
                text="✕ ffmpeg: Missing", text_color=COLOR_STATUS_DANGER
            )

        # deno / js runtime
        if tools.js_runtime.available:
            name = tools.js_runtime.name.lower()
            ver = (tools.js_runtime.version or "").split("-")[0]
            txt = f"● {name}: v{ver}" if ver else f"● {name}: OK"
            self._deno_diag_lbl.configure(text=txt, text_color=COLOR_STATUS_SUCCESS)
        else:
            self._deno_diag_lbl.configure(
                text="○ deno:   Missing", text_color=COLOR_STATUS_WARNING
            )

    def _refresh_turbo_badge(self) -> None:
        can_turbo = bool(self._tools.can_turbo) if self._tools is not None else True
        if can_turbo and self._turbo_enabled:
            self._turbo_badge.configure(
                text=" 16x ",
                fg_color=COLOR_STATUS_SUCCESS,
                text_color="#0b1f10",
            )
        else:
            self._turbo_badge.configure(
                text=" 1x ",
                fg_color=COLOR_SECONDARY_BUTTON,
                text_color=COLOR_TEXT_MUTED,
            )

    def on_select_section(self, callback: Callable[[NavSection], None]) -> None:
        self._on_nav_cb = callback

    def on_recheck_tools(self, callback: Callable[[], None]) -> None:
        self._on_recheck_cb = callback

    def _on_recheck_clicked(self) -> None:
        if self._on_recheck_cb:
            self._on_recheck_cb()
