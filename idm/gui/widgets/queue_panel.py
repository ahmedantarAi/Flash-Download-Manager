"""Sequential download queue and completed transfers panel."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Literal

import customtkinter as ctk

from idm.core.models import QueueItem, TaskState
from idm.gui.theme import (
    BORDER_WIDTH,
    CARD_CORNER_RADIUS,
    COLOR_BG_CARD,
    COLOR_BG_INPUT,
    COLOR_BORDER,
    COLOR_CANCEL_BUTTON_HOVER,
    COLOR_PRIMARY_ACCENT,
    COLOR_SECONDARY_BUTTON,
    COLOR_SECONDARY_HOVER,
    COLOR_STATUS_DANGER,
    COLOR_STATUS_SUCCESS,
    COLOR_STATUS_WARNING,
    COLOR_SURFACE_BUTTON,
    COLOR_SURFACE_BUTTON_HOVER,
    COLOR_TEXT_MAIN,
    COLOR_TEXT_MUTED,
    CORNER_RADIUS,
)

_STATE_COLORS: dict[TaskState, str] = {
    TaskState.QUEUED: COLOR_TEXT_MUTED,
    TaskState.RESOLVING: COLOR_PRIMARY_ACCENT,
    TaskState.DOWNLOADING: COLOR_STATUS_SUCCESS,
    TaskState.PAUSED: COLOR_STATUS_WARNING,
    TaskState.POSTPROCESSING: COLOR_PRIMARY_ACCENT,
    TaskState.COMPLETED: COLOR_STATUS_SUCCESS,
    TaskState.FAILED: COLOR_STATUS_DANGER,
    TaskState.CANCELLED: COLOR_TEXT_MUTED,
}


class QueuePanel(ctk.CTkFrame):
    """Panel displaying queued, active, paused, and finished download items."""

    def __init__(self, master: ctk.CTkBaseClass, **kwargs: object) -> None:
        super().__init__(
            master,
            fg_color=COLOR_BG_CARD,
            corner_radius=CARD_CORNER_RADIUS,
            border_width=BORDER_WIDTH,
            border_color=COLOR_BORDER,
            **kwargs,
        )

        self._expanded = True
        self._filter_mode: Literal["all", "completed"] = "all"
        self._items: list[QueueItem] = []
        self._on_pause_cb: Callable[[str], None] | None = None
        self._on_resume_cb: Callable[[str], None] | None = None
        self._on_cancel_cb: Callable[[str], None] | None = None
        self._on_remove_cb: Callable[[str], None] | None = None
        self._on_clear_cb: Callable[[], None] | None = None

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        # Header row
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=14, pady=(10, 6))
        header.grid_columnconfigure(0, weight=1)

        self._toggle_btn = ctk.CTkButton(
            header,
            text="▼ Download Queue (0)",
            anchor="w",
            height=28,
            fg_color="transparent",
            hover_color=COLOR_SECONDARY_HOVER,
            text_color=COLOR_TEXT_MAIN,
            font=("Segoe UI", 13, "bold"),
            command=self.toggle_expanded,
        )
        self._toggle_btn.grid(row=0, column=0, sticky="ew")

        self._clear_btn = ctk.CTkButton(
            header,
            text="Clear Finished",
            width=110,
            height=28,
            corner_radius=CORNER_RADIUS,
            font=("Segoe UI", 11, "bold"),
            fg_color=COLOR_SECONDARY_BUTTON,
            hover_color=COLOR_SECONDARY_HOVER,
            text_color=COLOR_TEXT_MAIN,
            command=self._on_clear_clicked,
        )
        self._clear_btn.grid(row=0, column=1, padx=(8, 0))

        # Scrollable queue body
        self._list_frame = ctk.CTkScrollableFrame(
            self,
            height=220,
            fg_color=COLOR_BG_INPUT,
            corner_radius=CORNER_RADIUS,
            border_width=BORDER_WIDTH,
            border_color=COLOR_BORDER,
        )
        self._list_frame.grid(row=1, column=0, sticky="nsew", padx=14, pady=(0, 12))
        self._list_frame.grid_columnconfigure(0, weight=1)

    @property
    def is_expanded(self) -> bool:
        return self._expanded

    def set_filter_mode(self, mode: Literal["all", "completed"]) -> None:
        """Filter displayed items between all queue items and completed items only."""
        self._filter_mode = mode
        self.set_expanded(True)
        self.render_queue(self._items)

    def toggle_expanded(self) -> None:
        self.set_expanded(not self._expanded)

    def set_expanded(self, expanded: bool) -> None:
        self._expanded = expanded
        if self._expanded:
            self._list_frame.grid()
        else:
            self._list_frame.grid_remove()
        self._update_header()

    def render_queue(self, items: Sequence[QueueItem]) -> None:
        """Render the sequential queue items according to current filter mode."""
        self._items = list(items)
        self._update_header()

        for child in self._list_frame.winfo_children():
            child.destroy()

        visible_items = (
            [i for i in self._items if i.state == TaskState.COMPLETED]
            if self._filter_mode == "completed"
            else self._items
        )

        if not visible_items:
            empty_msg = (
                "No completed downloads yet."
                if self._filter_mode == "completed"
                else "Download queue is empty."
            )
            ctk.CTkLabel(
                self._list_frame,
                text=empty_msg,
                font=("Segoe UI", 12),
                text_color=COLOR_TEXT_MUTED,
            ).grid(row=0, column=0, sticky="w", padx=10, pady=10)
            return

        for idx, item in enumerate(visible_items):
            row = ctk.CTkFrame(
                self._list_frame,
                fg_color=COLOR_BG_CARD,
                corner_radius=CORNER_RADIUS,
                border_width=BORDER_WIDTH,
                border_color=COLOR_BORDER,
            )
            row.grid(row=idx, column=0, sticky="ew", padx=4, pady=3)
            row.grid_columnconfigure(1, weight=1)

            is_active = item.state in (
                TaskState.RESOLVING,
                TaskState.DOWNLOADING,
                TaskState.POSTPROCESSING,
            )
            indicator = "●" if is_active else ("⏸" if item.state == TaskState.PAUSED else "•")
            color = _STATE_COLORS.get(item.state, COLOR_TEXT_MUTED)

            ctk.CTkLabel(
                row,
                text=f"{indicator} {item.state.value.upper()}",
                font=("Consolas", 11, "bold"),
                text_color=color,
                width=118,
                anchor="w",
            ).grid(row=0, column=0, padx=(10, 6), pady=6, sticky="w")

            display_title = item.title if len(item.title) <= 56 else item.title[:53] + "…"
            ctk.CTkLabel(
                row,
                text=f"[{item.mode.value}] {display_title}",
                font=("Segoe UI", 12),
                text_color=COLOR_TEXT_MAIN,
                anchor="w",
            ).grid(row=0, column=1, padx=4, pady=6, sticky="ew")

            if is_active:
                ctk.CTkButton(
                    row,
                    text="Pause",
                    width=62,
                    height=26,
                    corner_radius=CORNER_RADIUS,
                    font=("Segoe UI", 11, "bold"),
                    fg_color=COLOR_SURFACE_BUTTON,
                    hover_color=COLOR_SURFACE_BUTTON_HOVER,
                    border_width=BORDER_WIDTH,
                    border_color=COLOR_BORDER,
                    text_color=COLOR_STATUS_WARNING,
                    command=lambda tid=item.task_id: self._trigger_pause(tid),
                ).grid(row=0, column=2, padx=3, pady=4)
            elif item.state == TaskState.PAUSED:
                ctk.CTkButton(
                    row,
                    text="Resume",
                    width=66,
                    height=26,
                    corner_radius=CORNER_RADIUS,
                    font=("Segoe UI", 11, "bold"),
                    fg_color=COLOR_SURFACE_BUTTON,
                    hover_color=COLOR_SURFACE_BUTTON_HOVER,
                    border_width=BORDER_WIDTH,
                    border_color=COLOR_BORDER,
                    text_color=COLOR_STATUS_SUCCESS,
                    command=lambda tid=item.task_id: self._trigger_resume(tid),
                ).grid(row=0, column=2, padx=3, pady=4)
            elif item.state == TaskState.COMPLETED:
                target = item.output_path or item.destination
                ctk.CTkButton(
                    row,
                    text="Open Folder",
                    width=92,
                    height=26,
                    corner_radius=CORNER_RADIUS,
                    font=("Segoe UI", 11),
                    fg_color=COLOR_SURFACE_BUTTON,
                    hover_color=COLOR_SURFACE_BUTTON_HOVER,
                    border_width=BORDER_WIDTH,
                    border_color=COLOR_BORDER,
                    text_color=COLOR_TEXT_MAIN,
                    command=lambda p=target: self._open_item_folder(p),
                ).grid(row=0, column=2, padx=3, pady=4)

            if item.state in (
                TaskState.QUEUED,
                TaskState.RESOLVING,
                TaskState.DOWNLOADING,
                TaskState.PAUSED,
                TaskState.POSTPROCESSING,
            ):
                ctk.CTkButton(
                    row,
                    text="Cancel",
                    width=60,
                    height=26,
                    corner_radius=CORNER_RADIUS,
                    font=("Segoe UI", 11, "bold"),
                    fg_color=COLOR_SURFACE_BUTTON,
                    hover_color=COLOR_CANCEL_BUTTON_HOVER,
                    border_width=BORDER_WIDTH,
                    border_color=COLOR_BORDER,
                    text_color=COLOR_STATUS_DANGER,
                    command=lambda tid=item.task_id: self._trigger_cancel(tid),
                ).grid(row=0, column=3, padx=(2, 8), pady=4)
            else:
                ctk.CTkButton(
                    row,
                    text="✕",
                    width=32,
                    height=26,
                    corner_radius=CORNER_RADIUS,
                    font=("Segoe UI", 11),
                    fg_color=COLOR_SECONDARY_BUTTON,
                    hover_color=COLOR_SECONDARY_HOVER,
                    text_color=COLOR_TEXT_MUTED,
                    command=lambda tid=item.task_id: self._trigger_remove(tid),
                ).grid(row=0, column=3, padx=(2, 8), pady=4)

    def on_pause_item(self, callback: Callable[[str], None]) -> None:
        self._on_pause_cb = callback

    def on_resume_item(self, callback: Callable[[str], None]) -> None:
        self._on_resume_cb = callback

    def on_cancel_item(self, callback: Callable[[str], None]) -> None:
        self._on_cancel_cb = callback

    def on_remove_item(self, callback: Callable[[str], None]) -> None:
        self._on_remove_cb = callback

    def on_clear_finished(self, callback: Callable[[], None]) -> None:
        self._on_clear_cb = callback

    def _update_header(self) -> None:
        arrow = "▼" if self._expanded else "▶"
        if self._filter_mode == "completed":
            done_cnt = sum(1 for i in self._items if i.state == TaskState.COMPLETED)
            self._toggle_btn.configure(text=f"{arrow} Completed Downloads ({done_cnt})")
            return

        active_cnt = sum(
            1
            for i in self._items
            if i.state
            in (
                TaskState.QUEUED,
                TaskState.RESOLVING,
                TaskState.DOWNLOADING,
                TaskState.PAUSED,
                TaskState.POSTPROCESSING,
            )
        )
        self._toggle_btn.configure(
            text=f"{arrow} Download Queue ({len(self._items)} total, {active_cnt} active/pending)"
        )

    @staticmethod
    def _open_item_folder(path: Path | None) -> None:
        if path is None:
            return
        folder = path.parent if path.is_file() else path
        if not folder.exists():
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

    def _trigger_pause(self, task_id: str) -> None:
        if self._on_pause_cb:
            self._on_pause_cb(task_id)

    def _trigger_resume(self, task_id: str) -> None:
        if self._on_resume_cb:
            self._on_resume_cb(task_id)

    def _trigger_cancel(self, task_id: str) -> None:
        if self._on_cancel_cb:
            self._on_cancel_cb(task_id)

    def _trigger_remove(self, task_id: str) -> None:
        if self._on_remove_cb:
            self._on_remove_cb(task_id)

    def _on_clear_clicked(self) -> None:
        if self._on_clear_cb:
            self._on_clear_cb()
