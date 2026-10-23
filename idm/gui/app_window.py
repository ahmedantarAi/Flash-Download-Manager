"""Main Application Window for Flash Download Manager (FlashDM) using CustomTkinter.

Implements a two-column Windows desktop layout:
- Left Sidebar Navigation (#1c1c1f, fixed width 216px)
- Right Fluid Workspace Container (#141416)
"""

from __future__ import annotations

import logging
import queue
import tkinter as tk
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

import customtkinter as ctk

from idm.config import (
    CLIPBOARD_POLL_INTERVAL_MS,
    UI_MAX_EVENTS_PER_TICK,
    UI_POLL_INTERVAL_MS,
)
from idm.core.models import DownloadEvent, EventKind, TaskState
from idm.gui.theme import (
    BORDER_WIDTH,
    CARD_CORNER_RADIUS,
    COLOR_BG_CARD,
    COLOR_BG_WINDOW,
    COLOR_BORDER,
    PAD_X,
    PAD_Y,
)
from idm.gui.view_models import UiMessage, UiState
from idm.gui.widgets.destination_panel import DestinationPanel
from idm.gui.widgets.mode_panel import ModePanel
from idm.gui.widgets.options_panel import OptionsPanel
from idm.gui.widgets.playlist_dialog import PlaylistSelectorDialog
from idm.gui.widgets.progress_panel import ProgressPanel
from idm.gui.widgets.queue_panel import QueuePanel
from idm.gui.widgets.shutdown_dialog import ShutdownCountdownDialog
from idm.gui.widgets.sidebar import NavSection, Sidebar
from idm.gui.widgets.status_bar import StatusBar
from idm.gui.widgets.url_panel import UrlPanel

if TYPE_CHECKING:
    from idm.gui.controller import AppController

logger = logging.getLogger(__name__)


def _is_terminal(msg: UiMessage) -> bool:
    if isinstance(msg, DownloadEvent) and msg.kind is EventKind.STATE:
        return msg.state in (TaskState.COMPLETED, TaskState.FAILED, TaskState.CANCELLED)
    return False


class AppWindow(ctk.CTk):
    """Main window composing left navigation sidebar, right workspace, clipboard monitor, and event pump."""

    def __init__(self) -> None:
        super().__init__(fg_color=COLOR_BG_WINDOW)

        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        # Preserve native Windows OS title bar & window management (Snap Layouts, min/max)
        self.overrideredirect(False)
        self.title("Flash Download Manager — [16x Turbo]")
        self.minsize(860, 540)
        self.geometry("980x640")

        self._closing = False
        self._pump_queue: queue.Queue[UiMessage] | None = None
        self._pump_handler: Callable[[UiMessage], None] | None = None
        self._clipboard_handler: Callable[[str], object] | None = None

        # Master 2-column layout: Column 0 = Sidebar (fixed), Column 1 = Workspace (fluid)
        self.grid_columnconfigure(0, weight=0)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # Left Sidebar Navigation
        self._sidebar = Sidebar(self)
        self._sidebar.grid(row=0, column=0, sticky="nsew")
        self._sidebar.on_select_section(self.switch_view)

        # Right Workspace Container
        self._workspace = ctk.CTkFrame(self, fg_color=COLOR_BG_WINDOW, corner_radius=0)
        self._workspace.grid(row=0, column=1, sticky="nsew")
        self._workspace.grid_columnconfigure(0, weight=1)
        self._workspace.grid_rowconfigure(3, weight=1)

        # Row 0: URL Input Card (contains URL entry + Download + Add to Queue + Playlist range)
        self._url_panel = UrlPanel(self._workspace)
        self._url_panel.grid(row=0, column=0, sticky="ew", padx=PAD_X, pady=(PAD_Y + 6, 6))

        # Row 1: Mode & Destination Card
        self._routing_card = ctk.CTkFrame(
            self._workspace,
            fg_color=COLOR_BG_CARD,
            corner_radius=CARD_CORNER_RADIUS,
            border_width=BORDER_WIDTH,
            border_color=COLOR_BORDER,
        )
        self._routing_card.grid(row=1, column=0, sticky="ew", padx=PAD_X, pady=6)
        self._routing_card.grid_columnconfigure(0, weight=2)
        self._routing_card.grid_columnconfigure(1, weight=3)

        self._mode_panel = ModePanel(self._routing_card)
        self._mode_panel.grid(row=0, column=0, sticky="ew", padx=(12, 8), pady=10)

        self._destination_panel = DestinationPanel(self._routing_card)
        self._destination_panel.grid(row=0, column=1, sticky="ew", padx=(8, 12), pady=10)

        # Row 2: Format & Power-User Options Panel
        self._options_panel = OptionsPanel(self._workspace)
        self._options_panel.grid(row=2, column=0, sticky="ew", padx=PAD_X, pady=6)

        # Row 3: Active Task Card (ProgressPanel with 16-segment visualizer & Pause/Cancel/Open Folder)
        self._progress_panel = ProgressPanel(self._workspace)
        self._progress_panel.grid(row=3, column=0, sticky="new", padx=PAD_X, pady=6)

        # Row 3 (alternate view): Sequential Download Queue / Completed Panel
        self._queue_panel = QueuePanel(self._workspace)
        self._queue_panel.grid(row=3, column=0, sticky="nsew", padx=PAD_X, pady=6)
        self._queue_panel.grid_remove()

        # Row 4: Footer Status Bar
        self._status_bar = StatusBar(self._workspace)
        self._status_bar.grid(row=4, column=0, sticky="ew", padx=PAD_X, pady=(4, PAD_Y + 6))

        self._current_section = NavSection.ACTIVE

    @property
    def sidebar(self) -> Sidebar:
        return self._sidebar

    @property
    def url_panel(self) -> UrlPanel:
        return self._url_panel

    @property
    def destination_panel(self) -> DestinationPanel:
        return self._destination_panel

    @property
    def mode_panel(self) -> ModePanel:
        return self._mode_panel

    @property
    def options_panel(self) -> OptionsPanel:
        return self._options_panel

    @property
    def progress_panel(self) -> ProgressPanel:
        return self._progress_panel

    @property
    def queue_panel(self) -> QueuePanel:
        return self._queue_panel

    @property
    def status_bar(self) -> StatusBar:
        return self._status_bar

    @property
    def download_btn(self) -> ctk.CTkButton:
        return self._url_panel.download_btn

    @property
    def queue_btn(self) -> ctk.CTkButton:
        return self._url_panel.queue_btn

    @property
    def pause_btn(self) -> ctk.CTkButton:
        return self._progress_panel.pause_btn

    @property
    def cancel_btn(self) -> ctk.CTkButton:
        return self._progress_panel.cancel_btn

    def set_turbo_title(self, turbo_active: bool) -> None:
        """Update the window title to reflect whether 16x Turbo acceleration is active."""
        if turbo_active:
            self.title("Flash Download Manager — [16x Turbo]")
        else:
            self.title("Flash Download Manager")

    def switch_view(self, section: NavSection | str) -> None:
        """Switch the right workspace container view according to sidebar selection."""
        resolved = NavSection(section) if not isinstance(section, NavSection) else section
        self._current_section = resolved

        self._url_panel.grid_remove()
        self._routing_card.grid_remove()
        self._options_panel.grid_remove()
        self._progress_panel.grid_remove()
        self._queue_panel.grid_remove()

        if resolved == NavSection.ACTIVE:
            self._url_panel.grid()
            self._routing_card.grid()
            self._options_panel.grid()
            self._progress_panel.grid()
        elif resolved == NavSection.QUEUE:
            self._url_panel.grid()
            self._queue_panel.set_filter_mode("all")
            self._queue_panel.grid()
        elif resolved == NavSection.COMPLETED:
            self._queue_panel.set_filter_mode("completed")
            self._queue_panel.grid()
        elif resolved == NavSection.SETTINGS:
            self._routing_card.grid()
            self._options_panel.grid()

    def bind_controller(self, controller: AppController) -> None:
        """Bind UI events and controls to AppController methods."""
        self.download_btn.configure(command=controller.on_start_clicked)
        self.queue_btn.configure(command=controller.on_add_to_queue_clicked)
        self.pause_btn.configure(command=controller.on_pause_resume_clicked)
        self.cancel_btn.configure(command=controller.on_cancel_clicked)

        self._url_panel.on_change(controller.on_url_changed)
        self._url_panel.on_return(controller.on_start_clicked)
        self._url_panel.on_select_videos(controller.on_select_playlist_videos_clicked)

        self._destination_panel.on_browse(controller.on_browse_clicked)
        self._mode_panel.on_change(controller.on_mode_changed)
        self._options_panel.on_change(controller.on_options_changed)

        self._queue_panel.on_pause_item(controller.on_pause_task)
        self._queue_panel.on_resume_item(controller.on_resume_task)
        self._queue_panel.on_cancel_item(controller.on_cancel_task)
        self._queue_panel.on_remove_item(controller.on_remove_task)
        self._queue_panel.on_clear_finished(controller.on_clear_finished_tasks)

        self._status_bar.on_recheck_tools(controller.on_recheck_tools_clicked)
        self._sidebar.on_recheck_tools(controller.on_recheck_tools_clicked)

        self.protocol("WM_DELETE_WINDOW", controller.on_close_requested)
        self.start_clipboard_monitor(controller.check_clipboard_text)

    def set_ui_state(self, state: UiState) -> None:
        """Transition control enabled states and text according to UiState."""
        if state == UiState.IDLE:
            self.download_btn.configure(state="normal", text="Download")
            self.queue_btn.configure(state="normal")
            self.pause_btn.configure(state="disabled", text="Pause")
            self.cancel_btn.configure(state="disabled", text="Cancel")
            self._url_panel.set_enabled(True)
            self._destination_panel.set_enabled(True)
            self._mode_panel.set_enabled(True)
            self._options_panel.set_enabled(True)
        elif state == UiState.BUSY:
            self.download_btn.configure(state="normal", text="Download")
            self.queue_btn.configure(state="normal")
            self.pause_btn.configure(state="normal", text="Pause")
            self.cancel_btn.configure(state="normal", text="Cancel")
        elif state == UiState.PAUSED:
            self.download_btn.configure(state="normal", text="Download")
            self.queue_btn.configure(state="normal")
            self.pause_btn.configure(state="normal", text="Resume")
            self.cancel_btn.configure(state="normal", text="Cancel")
        elif state == UiState.CANCELLING:
            self.download_btn.configure(state="disabled")
            self.pause_btn.configure(state="disabled")
            self.cancel_btn.configure(state="disabled", text="Cancelling…")

    def open_playlist_selector(
        self,
        entries: list[dict[str, Any]],
        preselected: set[int] | None,
        on_apply: Callable[[list[int]], None],
    ) -> None:
        """Open the modal playlist checklist dialog."""
        PlaylistSelectorDialog(self, entries, preselected=preselected, on_apply=on_apply)

    def open_shutdown_countdown(
        self,
        seconds: int,
        on_confirm: Callable[[], None],
        on_abort: Callable[[], None],
    ) -> None:
        """Open the 60-second automatic shutdown countdown modal."""
        ShutdownCountdownDialog(self, seconds=seconds, on_confirm=on_confirm, on_abort=on_abort)

    def start_clipboard_monitor(self, handler: Callable[[str], object]) -> None:
        """Start periodic background clipboard inspection (every 1000ms)."""
        self._clipboard_handler = handler
        self.after(CLIPBOARD_POLL_INTERVAL_MS, self._poll_clipboard)

    def _poll_clipboard(self) -> None:
        if self._closing or not self._clipboard_handler:
            return
        try:
            raw = self.clipboard_get()
            if isinstance(raw, str) and raw:
                self._clipboard_handler(raw)
        except tk.TclError:
            pass
        except Exception as exc:
            logger.debug("Clipboard poll ignored error: %s", exc)

        if not self._closing:
            self.after(CLIPBOARD_POLL_INTERVAL_MS, self._poll_clipboard)

    def start_event_pump(
        self,
        q: queue.Queue[UiMessage],
        handler: Callable[[UiMessage], None],
    ) -> None:
        """Begin periodic polling of the cross-thread message queue on the main thread."""
        self._pump_queue = q
        self._pump_handler = handler
        self.after(UI_POLL_INTERVAL_MS, self._pump)

    def _pump(self) -> None:
        if self._closing or not self._pump_queue or not self._pump_handler:
            return

        latest_progress: dict[str, DownloadEvent] = {}
        ordered: list[UiMessage] = []

        for _ in range(UI_MAX_EVENTS_PER_TICK):
            try:
                msg = self._pump_queue.get_nowait()
            except queue.Empty:
                break

            if isinstance(msg, DownloadEvent) and msg.kind is EventKind.PROGRESS:
                latest_progress[msg.task_id] = msg  # Coalesce progress events
            else:
                if isinstance(msg, DownloadEvent) and msg.kind in (
                    EventKind.STATE,
                    EventKind.PLAYLIST,
                ):
                    latest_progress.pop(msg.task_id, None)
                ordered.append(msg)

        for msg in ordered:
            if _is_terminal(msg) and isinstance(msg, DownloadEvent):
                latest_progress.pop(msg.task_id, None)

        for msg in ordered:
            try:
                self._pump_handler(msg)
            except Exception as exc:
                logger.error("Error in event pump handler: %s", exc, exc_info=True)

        for p_msg in latest_progress.values():
            try:
                self._pump_handler(p_msg)
            except Exception as exc:
                logger.error("Error in event pump progress handler: %s", exc, exc_info=True)

        if not self._closing:
            self.after(UI_POLL_INTERVAL_MS, self._pump)
