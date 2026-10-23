"""URL input card with input field, Download & Add to Queue buttons, and playlist range selector."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable

import customtkinter as ctk

from idm.gui.theme import (
    BORDER_WIDTH,
    CARD_CORNER_RADIUS,
    COLOR_BG_CARD,
    COLOR_BG_INPUT,
    COLOR_BORDER,
    COLOR_PRIMARY_ACCENT,
    COLOR_PRIMARY_HOVER,
    COLOR_PRIMARY_TEXT,
    COLOR_SECONDARY_BUTTON,
    COLOR_SECONDARY_HOVER,
    COLOR_STATUS_SUCCESS,
    COLOR_STATUS_WARNING,
    COLOR_SURFACE_BUTTON,
    COLOR_SURFACE_BUTTON_HOVER,
    COLOR_TEXT_MAIN,
    COLOR_TEXT_MUTED,
    CORNER_RADIUS,
)
from idm.utils.url_tools import (
    is_playlist_only_url,
    is_playlist_url,
    is_video_in_playlist_url,
    is_youtube_url,
    looks_like_direct_file,
    normalize_url,
)


class UrlPanel(ctk.CTkFrame):
    """Card encapsulating URL input, Paste/Clear, Download / Add to Queue buttons, and playlist picker."""

    def __init__(self, master: ctk.CTkBaseClass, **kwargs: object) -> None:
        super().__init__(
            master,
            fg_color=COLOR_BG_CARD,
            corner_radius=CARD_CORNER_RADIUS,
            border_width=BORDER_WIDTH,
            border_color=COLOR_BORDER,
            **kwargs,
        )

        self._on_change_cb: Callable[[str], None] | None = None
        self._on_return_cb: Callable[[], None] | None = None
        self._on_select_videos_cb: Callable[[], None] | None = None
        self._playlist_row_visible = False

        self.grid_columnconfigure(0, weight=1)

        # Row 0: Header label + Detection badge + Paste / Clear utility buttons
        top_row = ctk.CTkFrame(self, fg_color="transparent")
        top_row.grid(row=0, column=0, sticky="ew", padx=14, pady=(10, 4))
        top_row.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            top_row,
            text="SOURCE URL",
            font=("Segoe UI", 11, "bold"),
            text_color=COLOR_TEXT_MUTED,
            anchor="w",
        ).grid(row=0, column=0, sticky="w", padx=(0, 10))

        self._badge = ctk.CTkLabel(
            top_row,
            text="",
            font=("Segoe UI", 11),
            text_color=COLOR_TEXT_MUTED,
            anchor="w",
        )
        self._badge.grid(row=0, column=1, sticky="w")

        self._paste_btn = ctk.CTkButton(
            top_row,
            text="Paste",
            width=60,
            height=24,
            corner_radius=CORNER_RADIUS,
            font=("Segoe UI", 11),
            fg_color=COLOR_SURFACE_BUTTON,
            hover_color=COLOR_SURFACE_BUTTON_HOVER,
            border_width=BORDER_WIDTH,
            border_color=COLOR_BORDER,
            text_color=COLOR_TEXT_MAIN,
            command=self._on_paste_clicked,
        )
        self._paste_btn.grid(row=0, column=2, padx=(0, 6))

        self._clear_btn = ctk.CTkButton(
            top_row,
            text="Clear",
            width=54,
            height=24,
            corner_radius=CORNER_RADIUS,
            font=("Segoe UI", 11),
            fg_color=COLOR_SURFACE_BUTTON,
            hover_color=COLOR_SURFACE_BUTTON_HOVER,
            border_width=BORDER_WIDTH,
            border_color=COLOR_BORDER,
            text_color=COLOR_TEXT_MUTED,
            command=self._on_clear_clicked,
        )
        self._clear_btn.grid(row=0, column=3)

        # Row 1: URL Entry + Side-by-side "Download" and "Add to Queue" buttons
        input_row = ctk.CTkFrame(self, fg_color="transparent")
        input_row.grid(row=1, column=0, sticky="ew", padx=14, pady=(2, 12))
        input_row.grid_columnconfigure(0, weight=1)

        self._url_var = ctk.StringVar()
        self._url_var.trace_add("write", self._on_text_changed)

        self._entry = ctk.CTkEntry(
            input_row,
            textvariable=self._url_var,
            placeholder_text="Paste YouTube video, playlist, or direct file link (https://…)",
            height=38,
            corner_radius=CORNER_RADIUS,
            fg_color=COLOR_BG_INPUT,
            border_width=BORDER_WIDTH,
            border_color=COLOR_BORDER,
            text_color=COLOR_TEXT_MAIN,
            placeholder_text_color=COLOR_TEXT_MUTED,
            font=("Segoe UI", 13),
        )
        self._entry.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self._entry.bind("<Return>", lambda _e: self._on_return_pressed())

        self._download_btn = ctk.CTkButton(
            input_row,
            text="Download",
            width=125,
            height=38,
            corner_radius=CORNER_RADIUS,
            font=("Segoe UI", 13, "bold"),
            fg_color=COLOR_PRIMARY_ACCENT,
            hover_color=COLOR_PRIMARY_HOVER,
            text_color=COLOR_PRIMARY_TEXT,
        )
        self._download_btn.grid(row=0, column=1, padx=(0, 6))

        self._queue_btn = ctk.CTkButton(
            input_row,
            text="Add to Queue",
            width=118,
            height=38,
            corner_radius=CORNER_RADIUS,
            font=("Segoe UI", 12, "bold"),
            fg_color=COLOR_SECONDARY_BUTTON,
            hover_color=COLOR_SECONDARY_HOVER,
            text_color=COLOR_TEXT_MAIN,
        )
        self._queue_btn.grid(row=0, column=2)

        # Row 2: Playlist range picker & "Select Videos..." button (revealed automatically for playlists)
        self._playlist_bar = ctk.CTkFrame(self, fg_color="transparent")
        self._playlist_bar.grid(row=2, column=0, sticky="ew", padx=14, pady=(0, 10))
        self._playlist_bar.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            self._playlist_bar,
            text="Playlist Items:",
            font=("Segoe UI", 12, "bold"),
            text_color=COLOR_TEXT_MAIN,
        ).grid(row=0, column=0, padx=(0, 8), sticky="w")

        self._range_var = ctk.StringVar()
        self._range_entry = ctk.CTkEntry(
            self._playlist_bar,
            textvariable=self._range_var,
            placeholder_text="All videos (or e.g. 1-10, 15, 20-80)",
            height=30,
            corner_radius=CORNER_RADIUS,
            fg_color=COLOR_BG_INPUT,
            border_width=BORDER_WIDTH,
            border_color=COLOR_BORDER,
            text_color=COLOR_TEXT_MAIN,
            placeholder_text_color=COLOR_TEXT_MUTED,
            font=("Segoe UI", 12),
        )
        self._range_entry.grid(row=0, column=1, sticky="ew", padx=(0, 8))

        self._select_videos_btn = ctk.CTkButton(
            self._playlist_bar,
            text="Select Videos…",
            width=125,
            height=30,
            corner_radius=CORNER_RADIUS,
            font=("Segoe UI", 12),
            fg_color=COLOR_SECONDARY_BUTTON,
            hover_color=COLOR_SECONDARY_HOVER,
            text_color=COLOR_TEXT_MAIN,
            command=self._on_select_videos_clicked,
        )
        self._select_videos_btn.grid(row=0, column=2, sticky="e")
        self._playlist_bar.grid_remove()

    @property
    def download_btn(self) -> ctk.CTkButton:
        return self._download_btn

    @property
    def queue_btn(self) -> ctk.CTkButton:
        return self._queue_btn

    def get_url(self) -> str:
        return self._url_var.get().strip()

    def set_url(self, url: str) -> None:
        self._url_var.set(url)

    def set_clipboard_captured(self, url: str) -> None:
        """Populate URL bar from clipboard sniffer and show non-intrusive badge."""
        self._url_var.set(url)
        self._badge.configure(
            text="• URL captured from clipboard",
            text_color=COLOR_STATUS_SUCCESS,
        )

    def get_playlist_range(self) -> str:
        return self._range_var.get().strip()

    def set_playlist_range(self, spec: str) -> None:
        self._range_var.set(spec)

    def set_enabled(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        self._entry.configure(state=state)
        self._paste_btn.configure(state=state)
        self._clear_btn.configure(state=state)
        self._range_entry.configure(state=state)
        self._select_videos_btn.configure(state=state)

    def on_change(self, callback: Callable[[str], None]) -> None:
        self._on_change_cb = callback

    def on_return(self, callback: Callable[[], None]) -> None:
        self._on_return_cb = callback

    def on_select_videos(self, callback: Callable[[], None]) -> None:
        self._on_select_videos_cb = callback

    def _on_text_changed(self, *_args: object) -> None:
        url = self.get_url()
        self._update_badge(url)
        if self._on_change_cb:
            self._on_change_cb(url)

    def _update_badge(self, url: str) -> None:
        if not url:
            self._badge.configure(text="")
            self._set_playlist_bar_visible(False)
            return

        normalized = normalize_url(url)
        is_pl = is_playlist_url(normalized)
        self._set_playlist_bar_visible(is_pl)

        if is_playlist_only_url(normalized):
            self._badge.configure(
                text="• YouTube Playlist", text_color=COLOR_PRIMARY_ACCENT
            )
        elif is_video_in_playlist_url(normalized):
            self._badge.configure(
                text="• YouTube Playlist Video", text_color=COLOR_PRIMARY_ACCENT
            )
        elif is_youtube_url(normalized):
            self._badge.configure(
                text="• YouTube Media", text_color=COLOR_PRIMARY_ACCENT
            )
        elif looks_like_direct_file(normalized):
            self._badge.configure(
                text="• Direct File Transfer", text_color=COLOR_STATUS_SUCCESS
            )
        else:
            self._badge.configure(text="• HTTP Resource", text_color=COLOR_STATUS_WARNING)

    def _set_playlist_bar_visible(self, visible: bool) -> None:
        if visible and not self._playlist_row_visible:
            self._playlist_bar.grid()
            self._playlist_row_visible = True
        elif not visible and self._playlist_row_visible:
            self._playlist_bar.grid_remove()
            self._playlist_row_visible = False

    def _on_paste_clicked(self) -> None:
        try:
            raw = self.clipboard_get()
            cleaned = normalize_url(raw)
            self._url_var.set(cleaned)
        except tk.TclError:
            pass

    def _on_clear_clicked(self) -> None:
        self._url_var.set("")
        self._range_var.set("")

    def _on_return_pressed(self) -> None:
        if self._on_return_cb:
            self._on_return_cb()

    def _on_select_videos_clicked(self) -> None:
        if self._on_select_videos_cb:
            self._on_select_videos_cb()
