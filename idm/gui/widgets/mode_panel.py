"""Download mode selector panel using CTkSegmentedButton."""

from __future__ import annotations

from collections.abc import Callable

import customtkinter as ctk

from idm.core.models import DownloadMode
from idm.gui.theme import (
    COLOR_BG_INPUT,
    COLOR_PRIMARY_ACCENT,
    COLOR_PRIMARY_HOVER,
    COLOR_SECONDARY_BUTTON,
    COLOR_SECONDARY_HOVER,
    COLOR_TEXT_MAIN,
    CORNER_RADIUS,
)
from idm.gui.view_models import LABEL_TO_MODE, MODE_LABELS


class ModePanel(ctk.CTkFrame):
    """Panel with segmented button to toggle Video, Audio (MP3), and Direct Link modes."""

    def __init__(self, master: ctk.CTkBaseClass, **kwargs: object) -> None:
        super().__init__(master, fg_color="transparent", **kwargs)

        self._on_change_cb: Callable[[DownloadMode], None] | None = None
        self.grid_columnconfigure(0, weight=1)

        values = list(LABEL_TO_MODE.keys())
        self._seg_btn = ctk.CTkSegmentedButton(
            self,
            values=values,
            command=self._on_segment_selected,
            height=34,
            corner_radius=CORNER_RADIUS,
            fg_color=COLOR_BG_INPUT,
            selected_color=COLOR_PRIMARY_ACCENT,
            selected_hover_color=COLOR_PRIMARY_HOVER,
            unselected_color=COLOR_SECONDARY_BUTTON,
            unselected_hover_color=COLOR_SECONDARY_HOVER,
            text_color=COLOR_TEXT_MAIN,
            font=("Segoe UI", 12, "bold"),
        )
        self._seg_btn.grid(row=0, column=0, sticky="ew")
        self._seg_btn.set(MODE_LABELS[DownloadMode.VIDEO])

    def get_mode(self) -> DownloadMode:
        label = self._seg_btn.get()
        return LABEL_TO_MODE.get(label, DownloadMode.VIDEO)

    def set_mode(self, mode: DownloadMode) -> None:
        label = MODE_LABELS.get(mode, "Video")
        self._seg_btn.set(label)

    def set_enabled(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        self._seg_btn.configure(state=state)

    def on_change(self, callback: Callable[[DownloadMode], None]) -> None:
        self._on_change_cb = callback

    def _on_segment_selected(self, label: str) -> None:
        mode = LABEL_TO_MODE.get(label, DownloadMode.VIDEO)
        if self._on_change_cb:
            self._on_change_cb(mode)
