"""Abstract base class for download engines."""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from idm.core.cancellation import CancelToken
from idm.core.models import (
    DownloadEvent,
    DownloadRequest,
    EventKind,
    MediaInfo,
    PlaylistProgress,
    ProgressSnapshot,
    Stage,
    TaskState,
)
from idm.core.progress import EventThrottler

if TYPE_CHECKING:
    from idm.utils.tool_locator import ToolStatus

EventSink = Callable[[DownloadEvent], None]


class BaseEngine(ABC):
    """Base class for all synchronous download engines.

    Engines are pure and synchronous: run() blocks, reports through protected emit
    methods, and raises DownloadError.
    """

    def __init__(
        self,
        request: DownloadRequest,
        sink: EventSink,
        cancel: CancelToken,
        tools: ToolStatus,
    ) -> None:
        self._request = request
        self._sink = sink
        self._cancel = cancel
        self._tools = tools
        self._throttler = EventThrottler()
        # Playlist context: when set, it is attached to every emitted event so the
        # UI can always render overall playlist progress, even after coalescing.
        self._playlist_ctx: PlaylistProgress | None = None

    @property
    def request(self) -> DownloadRequest:
        return self._request

    @property
    def cancel(self) -> CancelToken:
        return self._cancel

    @property
    def tools(self) -> ToolStatus:
        return self._tools

    @abstractmethod
    def run(self) -> Path:
        """Execute download synchronously.

        Returns final output Path.
        Raises DownloadError (or DownloadCancelledError).
        Must NOT emit terminal STATE events (COMPLETED, FAILED, CANCELLED) — DownloadManager does that.
        """

    def _emit_state(self, state: TaskState, stage: Stage, message: str | None = None) -> None:
        event = DownloadEvent(
            task_id=self._request.task_id,
            kind=EventKind.STATE,
            timestamp=time.monotonic(),
            state=state,
            stage=stage,
            message=message,
            playlist=self._playlist_ctx,
        )
        self._sink(event)

    def _emit_progress(self, snap: ProgressSnapshot, stage: Stage, *, force: bool = False) -> None:
        if self._throttler.should_emit(force=force):
            event = DownloadEvent(
                task_id=self._request.task_id,
                kind=EventKind.PROGRESS,
                timestamp=time.monotonic(),
                stage=stage,
                progress=snap,
                playlist=self._playlist_ctx,
            )
            self._sink(event)

    def _emit_metadata(self, media: MediaInfo) -> None:
        event = DownloadEvent(
            task_id=self._request.task_id,
            kind=EventKind.METADATA,
            timestamp=time.monotonic(),
            media=media,
            playlist=self._playlist_ctx,
        )
        self._sink(event)

    def _emit_warning(self, message: str) -> None:
        event = DownloadEvent(
            task_id=self._request.task_id,
            kind=EventKind.WARNING,
            timestamp=time.monotonic(),
            message=message,
            playlist=self._playlist_ctx,
        )
        self._sink(event)

    def _emit_playlist(self, message: str | None = None) -> None:
        """Emit a PLAYLIST event carrying the current playlist context."""
        if self._playlist_ctx is None:
            return
        event = DownloadEvent(
            task_id=self._request.task_id,
            kind=EventKind.PLAYLIST,
            timestamp=time.monotonic(),
            message=message or self._playlist_ctx.label,
            playlist=self._playlist_ctx,
        )
        self._sink(event)
