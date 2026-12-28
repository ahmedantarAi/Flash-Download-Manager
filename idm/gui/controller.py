"""Application controller coordinating UI state, queue, pause/resume, clipboard sniffer, and shutdown."""

from __future__ import annotations

import logging
import os
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path
from tkinter import messagebox

from idm.config import SHUTDOWN_COUNTDOWN_S
from idm.core.bridge import BridgePayload, HttpBridge
from idm.core.manager import DownloadManager
from idm.core.models import (
    AudioOptions,
    Container,
    DownloadEvent,
    DownloadMode,
    DownloadRequest,
    EventKind,
    FrameRate,
    Mp3Bitrate,
    Resolution,
    Stage,
    TaskState,
    VideoOptions,
)
from idm.core.youtube_engine import YouTubeEngine
from idm.gui.app_window import AppWindow
from idm.gui.theme import StatusSeverity
from idm.gui.view_models import (
    BridgeDownloadRequested,
    PlaylistPreviewLoaded,
    PlaylistViewModel,
    ProgressViewModel,
    ToolsUpdated,
    UiMessage,
    UiState,
)
from idm.utils.settings_store import Settings, SettingsStore
from idm.utils.tool_locator import ToolStatus, locate_tools
from idm.utils.url_tools import (
    format_playlist_selection,
    is_playlist_url,
    is_supported_url,
    is_valid_http_url,
    normalize_url,
    parse_playlist_selection,
    suggest_mode,
)

logger = logging.getLogger(__name__)


class AppController:
    """Orchestrates UI actions, sequential queue, pause/resume, clipboard sniffer, and worker events."""

    def __init__(
        self,
        window: AppWindow,
        manager: DownloadManager,
        settings_store: SettingsStore,
        settings: Settings,
        tools: ToolStatus,
        *,
        confirm_cancel: Callable[[], bool] | None = None,
        confirm_bridge_download: Callable[[BridgeDownloadRequested], bool] | None = None,
        shutdown_executor: Callable[[], None] | None = None,
        shutdown_aborter: Callable[[], None] | None = None,
        bridge: HttpBridge | None = None,
        app_root: Path | None = None,
    ) -> None:
        self._window = window
        self._manager = manager
        self._store = settings_store
        self._settings = settings
        self._tools = tools
        self._bridge = bridge
        self._app_root = (
            app_root if app_root is not None else Path(__file__).resolve().parent.parent.parent
        )

        self._confirm_cancel = confirm_cancel
        self._confirm_bridge_download = confirm_bridge_download
        self._shutdown_executor = shutdown_executor or self._default_shutdown_os
        self._shutdown_aborter = shutdown_aborter or self._default_abort_shutdown_os

        self._state = UiState.IDLE
        self._current_task_id: str | None = None
        self._last_clipboard_url: str = ""
        self._selected_playlist_items: tuple[int, ...] | None = None
        self._shutdown_triggered = False

        self._init_ui_from_settings()

    def _init_ui_from_settings(self) -> None:
        """Apply saved settings to all UI widgets."""
        if self._settings.window_geometry:
            try:
                self._window.geometry(self._settings.window_geometry)
            except Exception:
                pass

        raw_download_dir = self._settings.download_dir
        dest_path = (
            Path(raw_download_dir)
            if isinstance(raw_download_dir, str) and raw_download_dir.strip()
            else Path.home() / "Downloads"
        )
        self._window.destination_panel.set_path(dest_path)

        mode = DownloadMode(self._settings.mode)
        self._window.mode_panel.set_mode(mode)
        self._window.options_panel.show_for_mode(mode)

        v_opts = VideoOptions(
            resolution=Resolution(self._settings.resolution),
            fps=FrameRate(self._settings.fps),
            container=Container(self._settings.container),
            download_subtitles=self._settings.download_subtitles,
        )
        self._window.options_panel.set_video_options(v_opts)

        a_opts = AudioOptions(bitrate=Mp3Bitrate(self._settings.mp3_bitrate))
        self._window.options_panel.set_audio_options(a_opts)

        if hasattr(self._window.options_panel, "set_speed_limit_bps"):
            self._window.options_panel.set_speed_limit_bps(self._settings.speed_limit_bps)
        if hasattr(self._window.options_panel, "set_shutdown_when_done"):
            self._window.options_panel.set_shutdown_when_done(self._settings.shutdown_when_done)
        if hasattr(self._window.options_panel, "set_turbo_enabled"):
            self._window.options_panel.set_turbo_enabled(self._settings.turbo_enabled)
        if hasattr(self._window.options_panel, "set_aria2_available"):
            self._window.options_panel.set_aria2_available(self._tools.can_turbo)

        turbo_active = bool(self._tools.can_turbo and self._settings.turbo_enabled)
        if hasattr(self._window.progress_panel, "set_target_folder"):
            self._window.progress_panel.set_target_folder(dest_path)
        if hasattr(self._window.progress_panel, "set_turbo_active"):
            self._window.progress_panel.set_turbo_active(turbo_active)
        if hasattr(self._window, "sidebar"):
            self._window.sidebar.set_tools(
                self._tools, turbo_enabled=self._settings.turbo_enabled
            )
        if hasattr(self._window, "set_turbo_title"):
            self._window.set_turbo_title(turbo_active)

        self._window.status_bar.set_tools(self._tools)

        warnings = self._tools.warnings()
        if warnings:
            self._window.status_bar.set_status(warnings[0], StatusSeverity.WARNING)
        else:
            self._window.status_bar.set_status("Ready to download.", StatusSeverity.INFO)

    # ------------------------------------------------------- request building

    def _build_validated_request(self) -> DownloadRequest | None:
        raw_url = self._window.url_panel.get_url()
        if not raw_url:
            self._window.status_bar.set_status("Please enter a URL.", StatusSeverity.ERROR)
            return None

        url = normalize_url(raw_url)
        if not is_valid_http_url(url):
            self._window.status_bar.set_status(
                "This doesn't look like a valid HTTP or HTTPS link.", StatusSeverity.ERROR
            )
            return None

        mode = self._window.mode_panel.get_mode()
        if mode == DownloadMode.AUDIO and not self._tools.can_extract_audio:
            self._window.status_bar.set_status(
                "ffmpeg is required for Audio (MP3) extraction. Install ffmpeg to download audio.",
                StatusSeverity.ERROR,
            )
            return None

        dest = self._window.destination_panel.get_path()
        if not dest.is_dir() or not os.access(dest, os.W_OK):
            self._window.status_bar.set_status(
                "Choose a valid destination folder you can write to.", StatusSeverity.ERROR
            )
            return None

        probe_file = dest / f".idm_probe_{time.time()}"
        try:
            probe_file.write_text("probe")
            probe_file.unlink()
        except Exception:
            self._window.status_bar.set_status(
                "Cannot write to the destination folder.", StatusSeverity.ERROR
            )
            return None

        # Playlist range / item subset validation
        playlist_range: str | None = None
        if hasattr(self._window.url_panel, "get_playlist_range"):
            raw_range = self._window.url_panel.get_playlist_range()
            if raw_range:
                try:
                    parsed = parse_playlist_selection(raw_range)
                    playlist_range = raw_range
                    self._selected_playlist_items = tuple(parsed) if parsed else None
                except ValueError as exc:
                    self._window.status_bar.set_status(
                        f"Invalid playlist range: {exc}", StatusSeverity.ERROR
                    )
                    return None

        v_opts = self._window.options_panel.get_video_options()
        a_opts = self._window.options_panel.get_audio_options()
        speed_limit = (
            self._window.options_panel.get_speed_limit_bps()
            if hasattr(self._window.options_panel, "get_speed_limit_bps")
            else None
        )
        dl_subs = (
            self._window.options_panel.get_download_subtitles()
            if hasattr(self._window.options_panel, "get_download_subtitles")
            else v_opts.download_subtitles
        )
        turbo = (
            self._window.options_panel.get_turbo_enabled()
            if hasattr(self._window.options_panel, "get_turbo_enabled")
            else self._settings.turbo_enabled
        )

        return DownloadRequest(
            url=url,
            destination=dest,
            mode=mode,
            video=v_opts,
            audio=a_opts,
            playlist_items=self._selected_playlist_items,
            playlist_range=playlist_range,
            speed_limit_bps=speed_limit,
            download_subtitles=dl_subs,
            turbo=turbo,
        )

    # --------------------------------------------------------- UI Button Hooks

    def on_start_clicked(self) -> None:
        """Validate input fields and start or prioritize a download request."""
        if self._state == UiState.CANCELLING:
            return
        req = self._build_validated_request()
        if req is None:
            return

        was_idle = self._state == UiState.IDLE
        task_id = self._manager.submit(req, priority=True)
        if was_idle or self._current_task_id is None:
            self._current_task_id = task_id
            self._state = UiState.BUSY
            self._window.set_ui_state(UiState.BUSY)
            self._window.progress_panel.reset()
            if hasattr(self._window.progress_panel, "set_title"):
                self._window.progress_panel.set_title(req.url)
            if hasattr(self._window.progress_panel, "set_target_folder"):
                self._window.progress_panel.set_target_folder(req.destination)
            if hasattr(self._window.progress_panel, "set_turbo_active"):
                self._window.progress_panel.set_turbo_active(
                    bool(self._tools.can_turbo and req.turbo)
                )
            self._window.status_bar.show_open_folder(None)
            self._window.status_bar.set_status("Starting download…", StatusSeverity.INFO)
        else:
            self._window.status_bar.set_status("Added to front of download queue.", StatusSeverity.INFO)

        self._refresh_queue_panel()
        self._save_settings()

    def on_add_to_queue_clicked(self) -> None:
        """Append the validated download request to the FIFO queue."""
        req = self._build_validated_request()
        if req is None:
            return

        was_idle = self._state == UiState.IDLE
        task_id = self._manager.submit(req, priority=False)
        if was_idle or self._current_task_id is None:
            self._current_task_id = task_id
            self._state = UiState.BUSY
            self._window.set_ui_state(UiState.BUSY)
            self._window.progress_panel.reset()
            if hasattr(self._window.progress_panel, "set_title"):
                self._window.progress_panel.set_title(req.url)
            if hasattr(self._window.progress_panel, "set_target_folder"):
                self._window.progress_panel.set_target_folder(req.destination)
            if hasattr(self._window.progress_panel, "set_turbo_active"):
                self._window.progress_panel.set_turbo_active(
                    bool(self._tools.can_turbo and req.turbo)
                )
            self._window.status_bar.show_open_folder(None)
            self._window.status_bar.set_status("Starting queued download…", StatusSeverity.INFO)
        else:
            self._window.status_bar.set_status("Added to download queue.", StatusSeverity.INFO)

        if hasattr(self._window, "queue_panel"):
            self._window.queue_panel.set_expanded(True)
        self._refresh_queue_panel()
        self._save_settings()

    def on_pause_resume_clicked(self) -> None:
        """Toggle pause or resume on the active download task."""
        if self._state == UiState.BUSY and self._current_task_id:
            self.on_pause_task(self._current_task_id)
        elif self._state == UiState.PAUSED and self._current_task_id:
            self.on_resume_task(self._current_task_id)

    def on_pause_task(self, task_id: str) -> None:
        """Pause a specific task in the manager."""
        if hasattr(self._manager, "pause") and self._manager.pause(task_id):
            if task_id == self._current_task_id:
                self._state = UiState.PAUSED
                self._window.set_ui_state(UiState.PAUSED)
            self._window.status_bar.set_status("Pausing download…", StatusSeverity.WARNING)
            self._refresh_queue_panel()

    def on_resume_task(self, task_id: str) -> None:
        """Resume a paused task in the manager."""
        if hasattr(self._manager, "resume") and self._manager.resume(task_id):
            self._current_task_id = task_id
            self._state = UiState.BUSY
            self._window.set_ui_state(UiState.BUSY)
            self._window.status_bar.set_status("Resuming download…", StatusSeverity.INFO)
            self._refresh_queue_panel()

    def on_cancel_clicked(self) -> None:
        """Prompt confirmation (when configured) and cancel the active or paused download."""
        if self._state in (UiState.BUSY, UiState.PAUSED) and self._current_task_id:
            if self._confirm_cancel is not None and not self._confirm_cancel():
                return
            self.on_cancel_task(self._current_task_id)

    def on_cancel_task(self, task_id: str) -> None:
        """Cancel a specific task and purge its incomplete .part files."""
        if task_id == self._current_task_id:
            self._state = UiState.CANCELLING
            self._window.set_ui_state(UiState.CANCELLING)
            self._window.status_bar.set_status("Cancelling download…", StatusSeverity.WARNING)
        self._manager.cancel(task_id)
        self._refresh_queue_panel()

    def on_remove_task(self, task_id: str) -> None:
        """Remove a finished or queued task from the queue panel."""
        if hasattr(self._manager, "remove"):
            self._manager.remove(task_id)
        self._refresh_queue_panel()

    def on_clear_finished_tasks(self) -> None:
        """Clear all finished tasks from the queue panel."""
        if hasattr(self._manager, "clear_finished"):
            self._manager.clear_finished()
        self._refresh_queue_panel()

    def on_select_playlist_videos_clicked(self) -> None:
        """Fetch playlist metadata in background via extract_flat=True and open checklist modal."""
        raw_url = self._window.url_panel.get_url()
        url = normalize_url(raw_url)
        if not is_playlist_url(url):
            self._window.status_bar.set_status(
                "Enter a YouTube playlist URL first.", StatusSeverity.WARNING
            )
            return

        self._window.status_bar.set_status("Fetching playlist videos…", StatusSeverity.INFO)

        def _fetch_worker() -> None:
            try:
                entries = YouTubeEngine.fetch_playlist_entries(url, settings=self._settings)
                self._manager.events.put_nowait(
                    PlaylistPreviewLoaded(url=url, entries=entries)
                )
            except Exception as exc:
                self._manager.events.put_nowait(
                    PlaylistPreviewLoaded(url=url, entries=[], error=str(exc))
                )

        threading.Thread(target=_fetch_worker, name="playlist-prober", daemon=True).start()

    def on_mode_changed(self, mode: DownloadMode) -> None:
        """Handle toggle of DownloadMode."""
        self._window.options_panel.show_for_mode(mode)
        self._save_settings()

    def on_options_changed(self) -> None:
        """Handle changes in OptionsPanel (format, speed limit, turbo switch, shutdown)."""
        turbo_pref = (
            self._window.options_panel.get_turbo_enabled()
            if hasattr(self._window.options_panel, "get_turbo_enabled")
            else self._settings.turbo_enabled
        )
        turbo_active = bool(self._tools.can_turbo and turbo_pref)
        if hasattr(self._window, "sidebar"):
            self._window.sidebar.set_turbo_active(turbo_active)
        if hasattr(self._window.progress_panel, "set_turbo_active"):
            self._window.progress_panel.set_turbo_active(turbo_active)
        if hasattr(self._window, "set_turbo_title"):
            self._window.set_turbo_title(turbo_active)
        self._save_settings()

    def on_browse_clicked(self, path: Path) -> None:
        """Handle selection of a new destination folder."""
        if hasattr(self._window.progress_panel, "set_target_folder"):
            self._window.progress_panel.set_target_folder(path)
        self._save_settings()

    def on_url_changed(self, text: str) -> None:
        """Clear cached playlist selection when URL changes."""
        self._selected_playlist_items = None

    # --------------------------------------------------- Clipboard URL Sniffer

    def set_bridge(self, bridge: HttpBridge | None) -> None:
        """Attach or replace the Local HTTP Bridge instance managed by this controller."""
        self._bridge = bridge

    def enqueue_from_bridge(self, payload: BridgePayload) -> None:
        """Thread-safe handoff invoked by HttpBridge worker threads."""
        evt = BridgeDownloadRequested(
            url=payload.url,
            referrer=payload.referrer,
            title=payload.title,
        )
        if hasattr(self._manager, "events"):
            self._manager.events.put_nowait(evt)
        elif hasattr(self._window, "after"):
            self._window.after(0, lambda: self.handle_event(evt))
        else:
            self.handle_event(evt)

    def check_clipboard_text(self, raw_text: str) -> bool:
        """Inspect clipboard text and auto-populate URL bar if a new media link is found."""
        if not is_supported_url(raw_text):
            return False

        normalized = normalize_url(raw_text)
        if normalized == self._last_clipboard_url:
            return False

        self._last_clipboard_url = normalized

        # Auto-populate URL bar if currently empty or different
        if hasattr(self._window.url_panel, "set_clipboard_captured"):
            self._window.url_panel.set_clipboard_captured(normalized)
        elif hasattr(self._window.url_panel, "set_url"):
            self._window.url_panel.set_url(normalized)
        else:
            self._window.url_panel.url = normalized  # type: ignore

        suggested = suggest_mode(normalized)
        if suggested and self._state == UiState.IDLE:
            self._window.mode_panel.set_mode(suggested)
            self._window.options_panel.show_for_mode(suggested)

        self._window.status_bar.set_status("URL captured from clipboard", StatusSeverity.INFO)
        return True

    def on_recheck_tools_clicked(self) -> None:
        """Trigger background re-probe of ffmpeg, JS runtime, and aria2c."""
        self._window.status_bar.set_status("Re-checking system tools…", StatusSeverity.INFO)

        def recheck_worker() -> None:
            updated = locate_tools(
                self._settings.ffmpeg_path,
                app_root=self._app_root,
                aria2c_override=self._settings.aria2c_path,
            )
            self._manager.events.put_nowait(ToolsUpdated(status=updated))

        t = threading.Thread(target=recheck_worker, name="tool-prober", daemon=True)
        t.start()

    # ---------------------------------------------------------- Event Handling

    def handle_event(self, msg: UiMessage) -> None:
        """Handle incoming messages from the worker thread on the UI thread."""
        if isinstance(msg, ToolsUpdated):
            self._tools = msg.status
            if hasattr(self._manager, "set_tools"):
                self._manager.set_tools(msg.status)
            self._window.status_bar.set_tools(msg.status)
            if hasattr(self._window.options_panel, "set_aria2_available"):
                self._window.options_panel.set_aria2_available(msg.status.can_turbo)
            turbo_pref = (
                self._window.options_panel.get_turbo_enabled()
                if hasattr(self._window.options_panel, "get_turbo_enabled")
                else self._settings.turbo_enabled
            )
            if hasattr(self._window, "sidebar"):
                self._window.sidebar.set_tools(msg.status, turbo_enabled=turbo_pref)
            if hasattr(self._window.progress_panel, "set_turbo_active"):
                self._window.progress_panel.set_turbo_active(
                    bool(msg.status.can_turbo and turbo_pref)
                )
            if hasattr(self._window, "set_turbo_title"):
                self._window.set_turbo_title(bool(msg.status.can_turbo and turbo_pref))
            self._window.status_bar.set_status("Tools re-checked successfully.", StatusSeverity.INFO)
            return

        if isinstance(msg, PlaylistPreviewLoaded):
            if msg.error or not msg.entries:
                self._window.status_bar.set_status(
                    msg.error or "No videos found in this playlist.",
                    StatusSeverity.ERROR,
                )
                return
            self._window.status_bar.set_status(
                f"Loaded {len(msg.entries)} playlist videos.", StatusSeverity.INFO
            )
            preselected: set[int] | None = None
            if hasattr(self._window.url_panel, "get_playlist_range"):
                raw_range = self._window.url_panel.get_playlist_range()
                if raw_range:
                    try:
                        parsed = parse_playlist_selection(raw_range, total_items=len(msg.entries))
                        if parsed is not None:
                            preselected = set(parsed)
                    except ValueError:
                        pass

            def _apply_selection(indices: list[int]) -> None:
                self._selected_playlist_items = tuple(indices)
                formatted = format_playlist_selection(indices)
                if hasattr(self._window.url_panel, "set_playlist_range"):
                    self._window.url_panel.set_playlist_range(formatted)
                self._window.status_bar.set_status(
                    f"Selected {len(indices)} of {len(msg.entries)} playlist videos.",
                    StatusSeverity.INFO,
                )

            if hasattr(self._window, "open_playlist_selector"):
                self._window.open_playlist_selector(msg.entries, preselected, _apply_selection)
            return

        if isinstance(msg, BridgeDownloadRequested):
            cleaned_url = normalize_url(msg.url)
            if not is_valid_http_url(cleaned_url):
                self._window.status_bar.set_status(
                    "Ignored invalid download URL from browser extension.",
                    StatusSeverity.WARNING,
                )
                return

            if (
                self._confirm_bridge_download is not None
                and not self._confirm_bridge_download(msg)
            ):
                self._window.status_bar.set_status(
                    "Browser extension download declined.",
                    StatusSeverity.INFO,
                )
                return

            if hasattr(self._window.url_panel, "set_url"):
                self._window.url_panel.set_url(cleaned_url)
            else:
                self._window.url_panel.url = cleaned_url  # type: ignore

            suggested = suggest_mode(cleaned_url)
            if suggested and self._state == UiState.IDLE:
                self._window.mode_panel.set_mode(suggested)
                self._window.options_panel.show_for_mode(suggested)

            self.on_start_clicked()
            if msg.title and hasattr(self._window.progress_panel, "set_title"):
                self._window.progress_panel.set_title(msg.title)
            self._window.status_bar.set_status(
                f"Enqueued from browser extension: {msg.title or cleaned_url}",
                StatusSeverity.INFO,
            )
            return

        if not isinstance(msg, DownloadEvent):
            return

        if msg.queue is not None:
            if hasattr(self._window, "queue_panel"):
                self._window.queue_panel.render_queue(msg.queue)
            if hasattr(self._window, "sidebar"):
                comp_cnt = sum(1 for i in msg.queue if i.state == TaskState.COMPLETED)
                self._window.sidebar.update_counts(
                    queue_count=len(msg.queue), completed_count=comp_cnt
                )

        if msg.kind is EventKind.QUEUE:
            return

        # Automatically switch active task tracking when the sequential queue advances
        if self._current_task_id is None and msg.state in (
            TaskState.RESOLVING,
            TaskState.DOWNLOADING,
            TaskState.POSTPROCESSING,
        ):
            self._current_task_id = msg.task_id
            self._state = UiState.BUSY
            self._window.set_ui_state(UiState.BUSY)

        if msg.task_id != self._current_task_id:
            return

        if msg.playlist is not None:
            if msg.progress is not None and msg.progress.percent is not None:
                item_frac = msg.progress.percent / 100.0
            elif msg.state == TaskState.POSTPROCESSING:
                item_frac = 1.0
            else:
                item_frac = 0.0
            pl_vm = PlaylistViewModel.from_progress(msg.playlist, item_fraction=item_frac)
            self._window.progress_panel.render_playlist(pl_vm)

        if msg.kind is EventKind.PLAYLIST:
            label = msg.message or (msg.playlist.label if msg.playlist else "")
            if label:
                self._window.status_bar.set_status(label, StatusSeverity.INFO)

        elif msg.kind is EventKind.METADATA:
            if msg.media and msg.media.title:
                if hasattr(self._window.progress_panel, "set_title"):
                    self._window.progress_panel.set_title(msg.media.title)
                if msg.playlist is not None:
                    status_text = (
                        f"Item {msg.playlist.index}/{msg.playlist.count}: {msg.media.title}"
                    )
                else:
                    status_text = f"Found: {msg.media.title}"
                self._window.status_bar.set_status(status_text, StatusSeverity.INFO)

        elif msg.kind is EventKind.WARNING:
            self._window.status_bar.set_status(msg.message or "", StatusSeverity.WARNING)

        elif msg.kind is EventKind.PROGRESS:
            vm = ProgressViewModel.from_event(msg)
            self._window.progress_panel.render(vm)

        elif msg.kind is EventKind.STATE:
            vm = ProgressViewModel.from_event(msg)
            self._window.progress_panel.render(vm)

            if msg.state == TaskState.PAUSED:
                self._state = UiState.PAUSED
                self._window.set_ui_state(UiState.PAUSED)
                self._window.status_bar.set_status(
                    msg.message or "Download paused.", StatusSeverity.WARNING
                )

            elif msg.state == TaskState.COMPLETED:
                self._window.status_bar.set_status(
                    msg.message or "Download completed successfully!", StatusSeverity.SUCCESS
                )
                self._window.status_bar.show_open_folder(msg.output_path)
                if hasattr(self._window.progress_panel, "set_target_folder") and msg.output_path:
                    self._window.progress_panel.set_target_folder(msg.output_path)
                self._advance_or_idle()
                self._check_auto_shutdown()

            elif msg.state == TaskState.FAILED:
                user_msg = (
                    msg.error.user_message if msg.error else (msg.message or "Download failed.")
                )
                self._window.status_bar.set_status(user_msg, StatusSeverity.ERROR)
                self._advance_or_idle()

            elif msg.state == TaskState.CANCELLED:
                self._window.status_bar.set_status("Download cancelled.", StatusSeverity.WARNING)
                self._advance_or_idle()

            elif msg.state == TaskState.POSTPROCESSING:
                stage_name = msg.stage.value if msg.stage else "Processing streams…"
                self._window.status_bar.set_status(stage_name, StatusSeverity.INFO)

            elif msg.state == TaskState.RESOLVING and msg.stage == Stage.RESOLVING_PLAYLIST:
                self._window.status_bar.set_status(msg.stage.value, StatusSeverity.INFO)

    def _advance_or_idle(self) -> None:
        next_id = getattr(self._manager, "active_task_id", None)
        if next_id and next_id != self._current_task_id:
            self._current_task_id = next_id
            next_state = (
                self._manager.get_task_state(next_id)
                if hasattr(self._manager, "get_task_state")
                else None
            )
            if next_state == TaskState.PAUSED:
                self._state = UiState.PAUSED
                self._window.set_ui_state(UiState.PAUSED)
            else:
                self._state = UiState.BUSY
                self._window.set_ui_state(UiState.BUSY)
                self._window.progress_panel.reset()
        else:
            self._current_task_id = None
            self._state = UiState.IDLE
            self._window.set_ui_state(UiState.IDLE)

    def _refresh_queue_panel(self) -> None:
        if hasattr(self._manager, "queue_snapshot"):
            snap = self._manager.queue_snapshot()
            if hasattr(self._window, "queue_panel"):
                self._window.queue_panel.render_queue(snap)
            if hasattr(self._window, "sidebar"):
                comp_cnt = sum(1 for i in snap if i.state == TaskState.COMPLETED)
                self._window.sidebar.update_counts(
                    queue_count=len(snap), completed_count=comp_cnt
                )

    # --------------------------------------------------- Auto System Shutdown

    def _check_auto_shutdown(self) -> None:
        shutdown_enabled = (
            self._window.options_panel.get_shutdown_when_done()
            if hasattr(self._window.options_panel, "get_shutdown_when_done")
            else self._settings.shutdown_when_done
        )
        if not shutdown_enabled:
            return
        all_done = (
            self._manager.all_completed()
            if hasattr(self._manager, "all_completed")
            else not self._manager.is_busy()
        )
        if not all_done or self._shutdown_triggered:
            return

        self._shutdown_triggered = True
        self._window.status_bar.set_status(
            f"Queue completed — shutting down PC in {SHUTDOWN_COUNTDOWN_S}s unless aborted.",
            StatusSeverity.WARNING,
        )
        if hasattr(self._window, "open_shutdown_countdown"):
            self._window.open_shutdown_countdown(
                SHUTDOWN_COUNTDOWN_S,
                on_confirm=self.execute_system_shutdown,
                on_abort=self.abort_system_shutdown,
            )
        else:
            self.execute_system_shutdown()

    def execute_system_shutdown(self) -> None:
        """Invoke the configured OS shutdown handler."""
        self._shutdown_executor()

    def abort_system_shutdown(self) -> None:
        """Abort a pending automatic system shutdown."""
        self._shutdown_triggered = False
        self._shutdown_aborter()
        self._window.status_bar.set_status("Automatic shutdown aborted.", StatusSeverity.INFO)

    @staticmethod
    def _default_shutdown_os() -> None:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        try:
            if os.name == "nt":
                subprocess.Popen(["shutdown", "/s", "/t", "0"], creationflags=creationflags)
            else:
                subprocess.Popen(["shutdown", "-h", "now"])
        except OSError as exc:
            logger.error("Failed to execute automatic system shutdown: %s", exc)

    @staticmethod
    def _default_abort_shutdown_os() -> None:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        try:
            if os.name == "nt":
                subprocess.Popen(["shutdown", "/a"], creationflags=creationflags)
            else:
                subprocess.Popen(["shutdown", "-c"])
        except OSError as exc:
            logger.debug("Failed to abort pending OS shutdown: %s", exc)

    # ----------------------------------------------------------------- Closing

    def on_close_requested(self) -> None:
        """Handle window close event with confirmation if download in progress."""
        if self._manager.is_busy():
            confirm = messagebox.askyesno(
                "Flash Download Manager — Download in progress",
                "A download is currently running. Cancel download and exit?",
                parent=self._window,
            )
            if not confirm:
                return

        self._save_settings()
        self._window._closing = True
        if self._bridge is not None:
            self._bridge.shutdown()
        self._manager.shutdown(timeout=5.0)
        self._window.destroy()

    def _save_settings(self) -> None:
        """Persist current UI preferences to settings.json."""
        v_opts = self._window.options_panel.get_video_options()
        a_opts = self._window.options_panel.get_audio_options()
        mode = self._window.mode_panel.get_mode()
        dest = self._window.destination_panel.get_path()

        self._settings.download_dir = str(dest)
        self._settings.mode = mode.value
        self._settings.resolution = v_opts.resolution.value
        self._settings.fps = v_opts.fps.value
        self._settings.container = v_opts.container.value
        self._settings.mp3_bitrate = a_opts.bitrate.value
        self._settings.download_subtitles = v_opts.download_subtitles
        if hasattr(self._window.options_panel, "get_speed_limit_bps"):
            self._settings.speed_limit_bps = self._window.options_panel.get_speed_limit_bps() or 0
        if hasattr(self._window.options_panel, "get_shutdown_when_done"):
            self._settings.shutdown_when_done = self._window.options_panel.get_shutdown_when_done()
        if hasattr(self._window.options_panel, "get_turbo_enabled"):
            self._settings.turbo_enabled = self._window.options_panel.get_turbo_enabled()
        try:
            self._settings.window_geometry = self._window.geometry()
        except Exception:
            pass

        self._store.save(self._settings)
