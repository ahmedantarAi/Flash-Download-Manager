"""Cancellation and pause token implementation wrapping threading.Event."""

from __future__ import annotations

import threading

from idm.core.errors import DownloadCancelledError, DownloadPausedError


class CancelToken:
    """Thread-safe cancellation and pause token."""

    def __init__(self) -> None:
        self._cancel_event = threading.Event()
        self._pause_event = threading.Event()
        self._wake_event = threading.Event()

    def cancel(self) -> None:
        """Signal permanent cancellation. Idempotent and thread-safe."""
        self._cancel_event.set()
        self._pause_event.clear()
        self._wake_event.set()

    def pause(self) -> None:
        """Signal pause. Idempotent and thread-safe."""
        if not self._cancel_event.is_set():
            self._pause_event.set()
            self._wake_event.set()

    def resume(self) -> None:
        """Clear pause signal so the task can be resumed."""
        self._pause_event.clear()
        if not self._cancel_event.is_set():
            self._wake_event.clear()

    @property
    def is_cancelled(self) -> bool:
        """Check if cancellation has been requested."""
        return self._cancel_event.is_set()

    @property
    def is_paused(self) -> bool:
        """Check if pause has been requested (and not superseded by cancel)."""
        return self._pause_event.is_set() and not self._cancel_event.is_set()

    def raise_if_cancelled(self) -> None:
        """Raise DownloadCancelledError if cancellation was requested."""
        if self._cancel_event.is_set():
            raise DownloadCancelledError()

    def raise_if_paused(self) -> None:
        """Raise DownloadPausedError if pause was requested."""
        if self.is_paused:
            raise DownloadPausedError()

    def check(self) -> None:
        """Raise DownloadCancelledError or DownloadPausedError if either was signaled."""
        self.raise_if_cancelled()
        self.raise_if_paused()

    def wait(self, timeout: float) -> bool:
        """Interruptible sleep; returns True if cancelled or paused, False if timed out."""
        return self._wake_event.wait(timeout)


PauseToken = CancelToken
