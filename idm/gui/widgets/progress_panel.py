"""Active Task Card displaying file title, slim progress bar, telemetry row,
16-segment Turbo stream visualizer, playlist batch bar, and task action controls.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Final

import customtkinter as ctk

from idm.gui.theme import (
    BORDER_WIDTH,
    CARD_CORNER_RADIUS,
    COLOR_BG_CARD,
    COLOR_BG_INPUT,
    COLOR_BORDER,
    COLOR_CANCEL_BUTTON_HOVER,
    COLOR_PRIMARY_ACCENT,
    COLOR_STATUS_DANGER,
    COLOR_STATUS_SUCCESS,
    COLOR_STATUS_WARNING,
    COLOR_SURFACE_BUTTON,
    COLOR_SURFACE_BUTTON_HOVER,
    COLOR_TEXT_MAIN,
    COLOR_TEXT_MUTED,
    CORNER_RADIUS,
)
from idm.gui.view_models import PlaylistViewModel, ProgressViewModel

_SEGMENT_COUNT: Final[int] = 16


class ProgressPanel(ctk.CTkFrame):
    """Active Task Card with file title, slim 6px progress bar, 16-segment Turbo visualizer, and controls."""

    def __init__(self, master: ctk.CTkBaseClass, **kwargs: object) -> None:
        super().__init__(
            master,
            fg_color=COLOR_BG_CARD,
            corner_radius=CARD_CORNER_RADIUS,
            border_width=BORDER_WIDTH,
            border_color=COLOR_BORDER,
            **kwargs,
        )

        self._current_mode: str = "determinate"
        self._playlist_visible = False
        self._turbo_active = True
        self._target_folder: Path | None = None
        self._on_open_folder_cb: Callable[[], None] | None = None

        self.grid_columnconfigure(0, weight=1)

        # Row 0: Playlist batch overview (hidden unless playlist telemetry is active)
        self._playlist_frame = ctk.CTkFrame(self, fg_color="transparent")
        self._playlist_frame.grid(row=0, column=0, sticky="ew", padx=16, pady=(12, 4))
        self._playlist_frame.grid_columnconfigure(0, weight=1)

        pl_header = ctk.CTkFrame(self._playlist_frame, fg_color="transparent")
        pl_header.grid(row=0, column=0, sticky="ew")
        pl_header.grid_columnconfigure(0, weight=1)

        self._pl_title_lbl = ctk.CTkLabel(
            pl_header,
            text="",
            font=("Segoe UI", 12, "bold"),
            text_color=COLOR_TEXT_MAIN,
            anchor="w",
        )
        self._pl_title_lbl.grid(row=0, column=0, sticky="w")

        self._pl_overall_lbl = ctk.CTkLabel(
            pl_header,
            text="",
            font=("Consolas", 11),
            text_color=COLOR_TEXT_MUTED,
            anchor="e",
        )
        self._pl_overall_lbl.grid(row=0, column=1, sticky="e")

        self._pl_bar = ctk.CTkProgressBar(
            self._playlist_frame,
            height=6,
            corner_radius=3,
            fg_color=COLOR_BG_INPUT,
            progress_color=COLOR_STATUS_SUCCESS,
        )
        self._pl_bar.grid(row=1, column=0, sticky="ew", pady=(4, 4))
        self._pl_bar.set(0.0)

        self._pl_item_lbl = ctk.CTkLabel(
            self._playlist_frame,
            text="",
            font=("Segoe UI", 11),
            text_color=COLOR_TEXT_MUTED,
            anchor="w",
        )
        self._pl_item_lbl.grid(row=2, column=0, sticky="w")

        self._playlist_frame.grid_remove()

        # Row 1: Active Task Title & Stage header
        header_row = ctk.CTkFrame(self, fg_color="transparent")
        header_row.grid(row=1, column=0, sticky="ew", padx=16, pady=(14, 6))
        header_row.grid_columnconfigure(0, weight=1)

        self._title_lbl = ctk.CTkLabel(
            header_row,
            text="No active transfer",
            font=("Segoe UI", 14, "bold"),
            text_color=COLOR_TEXT_MAIN,
            anchor="w",
        )
        self._title_lbl.grid(row=0, column=0, sticky="w")

        self._stage_lbl = ctk.CTkLabel(
            header_row,
            text="Ready",
            font=("Segoe UI", 12),
            text_color=COLOR_TEXT_MUTED,
            anchor="e",
        )
        self._stage_lbl.grid(row=0, column=1, sticky="e", padx=(10, 0))

        # Row 2: Slim 6px Progress Bar
        self._bar = ctk.CTkProgressBar(
            self,
            height=6,
            corner_radius=3,
            fg_color=COLOR_BG_INPUT,
            progress_color=COLOR_PRIMARY_ACCENT,
        )
        self._bar.grid(row=2, column=0, sticky="ew", padx=16, pady=(2, 8))
        self._bar.set(0.0)

        # Row 3: Real-time Telemetry Row (Percentage | Size | Speed | ETA)
        stats_row = ctk.CTkFrame(self, fg_color="transparent")
        stats_row.grid(row=3, column=0, sticky="ew", padx=16, pady=(0, 10))
        stats_row.grid_columnconfigure(1, weight=1)

        self._percent_lbl = ctk.CTkLabel(
            stats_row,
            text="0.0%",
            font=("Consolas", 13, "bold"),
            text_color=COLOR_TEXT_MAIN,
            anchor="w",
        )
        self._percent_lbl.grid(row=0, column=0, sticky="w", padx=(0, 14))

        self._size_lbl = ctk.CTkLabel(
            stats_row,
            text="",
            font=("Consolas", 12),
            text_color=COLOR_TEXT_MUTED,
            anchor="w",
        )
        self._size_lbl.grid(row=0, column=1, sticky="w")

        right_telemetry = ctk.CTkFrame(stats_row, fg_color="transparent")
        right_telemetry.grid(row=0, column=2, sticky="e")

        self._speed_lbl = ctk.CTkLabel(
            right_telemetry,
            text="—",
            font=("Consolas", 12, "bold"),
            text_color=COLOR_STATUS_SUCCESS,
        )
        self._speed_lbl.pack(side="left", padx=(0, 14))

        self._eta_lbl = ctk.CTkLabel(
            right_telemetry,
            text="ETA: —",
            font=("Consolas", 12),
            text_color=COLOR_TEXT_MUTED,
        )
        self._eta_lbl.pack(side="left")

        # Row 4: Subtle 1px Separator Line
        sep = ctk.CTkFrame(self, height=1, fg_color=COLOR_BORDER, corner_radius=0)
        sep.grid(row=4, column=0, sticky="ew", padx=16, pady=(2, 8))

        # Row 5: 16-Segment Turbo Stream Visualizer
        seg_container = ctk.CTkFrame(self, fg_color="transparent")
        seg_container.grid(row=5, column=0, sticky="ew", padx=16, pady=(0, 10))
        seg_container.grid_columnconfigure(0, weight=1)

        seg_header = ctk.CTkFrame(seg_container, fg_color="transparent")
        seg_header.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        seg_header.grid_columnconfigure(0, weight=1)

        self._seg_caption_lbl = ctk.CTkLabel(
            seg_header,
            text="16-CONNECTION TURBO STREAM CHANNELS",
            font=("Segoe UI", 10, "bold"),
            text_color=COLOR_TEXT_MUTED,
            anchor="w",
        )
        self._seg_caption_lbl.grid(row=0, column=0, sticky="w")

        self._seg_state_lbl = ctk.CTkLabel(
            seg_header,
            text="16x Split Ready",
            font=("Consolas", 10),
            text_color=COLOR_TEXT_MUTED,
            anchor="e",
        )
        self._seg_state_lbl.grid(row=0, column=1, sticky="e")

        blocks_row = ctk.CTkFrame(seg_container, fg_color="transparent")
        blocks_row.grid(row=1, column=0, sticky="ew")
        for i in range(_SEGMENT_COUNT):
            blocks_row.grid_columnconfigure(i, weight=1)

        self._segment_blocks: list[ctk.CTkFrame] = []
        for i in range(_SEGMENT_COUNT):
            blk = ctk.CTkFrame(
                blocks_row,
                height=8,
                corner_radius=2,
                fg_color=COLOR_BG_INPUT,
                border_width=1,
                border_color=COLOR_BORDER,
            )
            blk.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 2, 0))
            self._segment_blocks.append(blk)

        # Row 6: Action Controls (Pause/Resume, Cancel, Open Folder)
        controls_row = ctk.CTkFrame(self, fg_color="transparent")
        controls_row.grid(row=6, column=0, sticky="ew", padx=16, pady=(4, 14))
        controls_row.grid_columnconfigure(2, weight=1)

        self._pause_btn = ctk.CTkButton(
            controls_row,
            text="Pause",
            width=110,
            height=32,
            corner_radius=CORNER_RADIUS,
            font=("Segoe UI", 12, "bold"),
            fg_color=COLOR_SURFACE_BUTTON,
            hover_color=COLOR_SURFACE_BUTTON_HOVER,
            border_width=BORDER_WIDTH,
            border_color=COLOR_BORDER,
            text_color=COLOR_TEXT_MAIN,
            state="disabled",
        )
        self._pause_btn.grid(row=0, column=0, padx=(0, 8), sticky="w")

        self._cancel_btn = ctk.CTkButton(
            controls_row,
            text="Cancel",
            width=100,
            height=32,
            corner_radius=CORNER_RADIUS,
            font=("Segoe UI", 12, "bold"),
            fg_color=COLOR_SURFACE_BUTTON,
            hover_color=COLOR_CANCEL_BUTTON_HOVER,
            border_width=BORDER_WIDTH,
            border_color=COLOR_BORDER,
            text_color=COLOR_STATUS_DANGER,
            state="disabled",
        )
        self._cancel_btn.grid(row=0, column=1, padx=(0, 8), sticky="w")

        self._open_folder_btn = ctk.CTkButton(
            controls_row,
            text="Open Folder",
            width=118,
            height=32,
            corner_radius=CORNER_RADIUS,
            font=("Segoe UI", 12),
            fg_color=COLOR_SURFACE_BUTTON,
            hover_color=COLOR_SURFACE_BUTTON_HOVER,
            border_width=BORDER_WIDTH,
            border_color=COLOR_BORDER,
            text_color=COLOR_TEXT_MAIN,
            command=self._on_open_folder_clicked,
        )
        self._open_folder_btn.grid(row=0, column=3, sticky="e")

    @property
    def pause_btn(self) -> ctk.CTkButton:
        return self._pause_btn

    @property
    def cancel_btn(self) -> ctk.CTkButton:
        return self._cancel_btn

    @property
    def open_folder_btn(self) -> ctk.CTkButton:
        return self._open_folder_btn

    @property
    def segment_blocks(self) -> list[ctk.CTkFrame]:
        return list(self._segment_blocks)

    def set_title(self, title: str) -> None:
        """Update the high-contrast file title displayed on the Active Task Card."""
        display = title.strip() if title and title.strip() else "No active transfer"
        if len(display) > 76:
            display = display[:73] + "…"
        self._title_lbl.configure(text=display)

    def set_target_folder(self, path: Path | None) -> None:
        """Set the folder path opened by the 'Open Folder' button."""
        if path is not None:
            self._target_folder = path.parent if path.is_file() else path
        else:
            self._target_folder = None

    def set_turbo_active(self, active: bool) -> None:
        """Configure whether 16-connection Turbo visualization is active."""
        self._turbo_active = bool(active)
        if self._turbo_active:
            self._seg_state_lbl.configure(
                text="16x Split Active", text_color=COLOR_STATUS_SUCCESS
            )
        else:
            self._seg_state_lbl.configure(
                text="Single-Stream Mode", text_color=COLOR_TEXT_MUTED
            )

    def _update_segment_visualizer(self, vm: ProgressViewModel) -> None:
        """Update the 16 segment blocks to reflect active multi-connection progress."""
        is_paused = vm.stage_text.lower() == "paused" or vm.percent_text.lower() == "paused"
        is_ready = vm.stage_text == "Ready" and vm.bar_value == 0.0 and not vm.size_text

        if is_ready:
            for blk in self._segment_blocks:
                blk.configure(fg_color=COLOR_BG_INPUT)
            return

        if is_paused:
            filled = int(round(vm.bar_value * _SEGMENT_COUNT))
            for idx, blk in enumerate(self._segment_blocks):
                blk.configure(
                    fg_color=COLOR_STATUS_WARNING if idx < max(1, filled) else COLOR_BG_INPUT
                )
            return

        if vm.bar_mode == "indeterminate":
            for idx, blk in enumerate(self._segment_blocks):
                color = (
                    COLOR_PRIMARY_ACCENT
                    if (self._turbo_active or idx == 0)
                    else COLOR_BG_INPUT
                )
                blk.configure(fg_color=color)
            return

        if vm.bar_value >= 1.0:
            for blk in self._segment_blocks:
                blk.configure(fg_color=COLOR_STATUS_SUCCESS)
            return

        completed_blocks = int(vm.bar_value * _SEGMENT_COUNT)
        for idx, blk in enumerate(self._segment_blocks):
            if idx < completed_blocks:
                blk.configure(fg_color=COLOR_STATUS_SUCCESS)
            elif self._turbo_active and vm.bar_value > 0.0:
                # Active concurrent segment channels in flight
                blk.configure(fg_color=COLOR_PRIMARY_ACCENT)
            elif idx == completed_blocks and vm.bar_value > 0.0:
                blk.configure(fg_color=COLOR_PRIMARY_ACCENT)
            else:
                blk.configure(fg_color=COLOR_BG_INPUT)

    def render(self, vm: ProgressViewModel) -> None:
        """Update progress bar, telemetry labels, and 16-segment visualizer."""
        if vm.bar_mode != self._current_mode:
            self._current_mode = vm.bar_mode
            if vm.bar_mode == "indeterminate":
                self._bar.configure(mode="indeterminate")
                self._bar.start()
            else:
                self._bar.stop()
                self._bar.configure(mode="determinate")

        if self._current_mode == "determinate":
            self._bar.set(vm.bar_value)

        self._percent_lbl.configure(text=vm.percent_text or "0.0%")
        self._stage_lbl.configure(text=vm.stage_text)
        self._size_lbl.configure(text=vm.size_text)
        self._speed_lbl.configure(text=vm.speed_text)
        self._eta_lbl.configure(
            text=f"ETA: {vm.eta_text}" if vm.eta_text != "—" else "ETA: —"
        )
        self._update_segment_visualizer(vm)

    def render_playlist(self, vm: PlaylistViewModel | None) -> None:
        """Show overall playlist progress above the item bar, or hide when None."""
        if vm is None:
            if self._playlist_visible:
                self._playlist_frame.grid_remove()
                self._playlist_visible = False
            return

        if not self._playlist_visible:
            self._playlist_frame.grid()
            self._playlist_visible = True

        self._pl_title_lbl.configure(text=vm.title_text)
        self._pl_overall_lbl.configure(text=vm.overall_text)
        self._pl_item_lbl.configure(text=vm.item_text)
        self._pl_bar.set(vm.overall_value)

    def reset(self) -> None:
        """Reset progress panel to initial empty state."""
        self.set_title("No active transfer")
        self.render(ProgressViewModel.empty())
        self.render_playlist(None)

    def on_open_folder(self, callback: Callable[[], None]) -> None:
        self._on_open_folder_cb = callback

    def _on_open_folder_clicked(self) -> None:
        if self._on_open_folder_cb:
            self._on_open_folder_cb()
            return
        folder = self._target_folder
        if not folder or not folder.exists():
            return
        try:
            if os.name == "nt":
                os.startfile(str(folder))
            elif os.uname().sysname == "Darwin":
                subprocess.Popen(["open", str(folder)])
            else:
                subprocess.Popen(["xdg-open", str(folder)])
        except Exception:
            pass
