"""Progress tracking, speed/ETA calculation, and event throttling."""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable

from idm.config import PROGRESS_EMIT_INTERVAL_S, SPEED_WINDOW_S
from idm.core.models import ProgressSnapshot


class ProgressTracker:
    """Sliding-window speed + ETA calculator.

    Not thread-safe; owned and updated by a single engine run.
    """

    def __init__(
        self,
        window_s: float = SPEED_WINDOW_S,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._window_s = window_s
        self._clock = clock
        self._samples: deque[tuple[float, int]] = deque()
        self.reset(initial_bytes=0)

    def reset(self, initial_bytes: int = 0) -> None:
        """Reset sample history, setting initial downloaded byte count."""
        self._samples.clear()
        self._samples.append((self._clock(), initial_bytes))

    def update(
        self,
        downloaded_bytes: int,
        total_bytes: int | None,
        *,
        total_is_estimate: bool = False,
        stream_index: int = 1,
        stream_count: int = 1,
    ) -> ProgressSnapshot:
        """Record downloaded bytes and compute current progress snapshot."""
        now = self._clock()
        self._samples.append((now, downloaded_bytes))

        # Prune samples older than window_s, keeping at least 2 samples if available
        cutoff = now - self._window_s
        while len(self._samples) > 2 and self._samples[0][0] < cutoff:
            self._samples.popleft()

        # Calculate speed over window
        speed_bps: float | None = None
        if len(self._samples) >= 2:
            dt = self._samples[-1][0] - self._samples[0][0]
            db = self._samples[-1][1] - self._samples[0][1]
            if dt >= 0.25:
                speed_bps = max(0.0, float(db) / dt)

        # Calculate percent and ETA
        percent: float | None = None
        eta_seconds: float | None = None
        if total_bytes is not None:
            if total_bytes > 0:
                percent = min(100.0, max(0.0, (downloaded_bytes / total_bytes) * 100.0))
            else:
                percent = 100.0

            if speed_bps is not None and speed_bps > 0:
                remaining_bytes = max(0, total_bytes - downloaded_bytes)
                eta_seconds = remaining_bytes / speed_bps

        return ProgressSnapshot(
            downloaded_bytes=downloaded_bytes,
            total_bytes=total_bytes,
            total_is_estimate=total_is_estimate,
            percent=percent,
            speed_bps=speed_bps,
            eta_seconds=eta_seconds,
            stream_index=stream_index,
            stream_count=stream_count,
        )

    def update_external(
        self,
        downloaded: int,
        total: int | None,
        speed: float | None,
        eta: float | None,
        *,
        total_is_estimate: bool = False,
        stream_index: int = 1,
        stream_count: int = 1,
    ) -> ProgressSnapshot:
        """Create a snapshot using external speed and ETA (e.g. from yt-dlp)."""
        percent: float | None = None
        if total is not None:
            if total > 0:
                percent = min(100.0, max(0.0, (downloaded / total) * 100.0))
            else:
                percent = 100.0

        return ProgressSnapshot(
            downloaded_bytes=downloaded,
            total_bytes=total,
            total_is_estimate=total_is_estimate,
            percent=percent,
            speed_bps=speed,
            eta_seconds=eta,
            stream_index=stream_index,
            stream_count=stream_count,
        )


class EventThrottler:
    """Throttles event emission to at most once per interval, unless forced."""

    def __init__(
        self,
        interval_s: float = PROGRESS_EMIT_INTERVAL_S,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._interval_s = interval_s
        self._clock = clock
        self._last_emit: float = 0.0

    def should_emit(self, *, force: bool = False) -> bool:
        """Return True if event should be emitted; updates last emit timestamp if True."""
        now = self._clock()
        if force or (now - self._last_emit >= self._interval_s):
            self._last_emit = now
            return True
        return False


class BandwidthLimiter:
    """Adaptive token-bucket / pacing rate limiter for streaming byte transfers."""

    def __init__(
        self,
        rate_limit_bps: int | None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], object] = time.sleep,
    ) -> None:
        self._rate = rate_limit_bps if (rate_limit_bps and rate_limit_bps > 0) else None
        self._clock = clock
        self._sleep = sleep
        self._start_time = self._clock()
        self._bytes_sent = 0

    @property
    def rate_limit_bps(self) -> int | None:
        return self._rate

    def reset(self) -> None:
        self._start_time = self._clock()
        self._bytes_sent = 0

    def throttle(self, chunk_bytes: int) -> float:
        """Record ``chunk_bytes`` and sleep if transfer exceeds ``rate_limit_bps``.

        Returns the delay slept in seconds (0.0 if unlimited or under limit).
        """
        if not self._rate or chunk_bytes <= 0:
            return 0.0
        self._bytes_sent += chunk_bytes
        now = self._clock()
        elapsed = max(0.0, now - self._start_time)
        expected = self._bytes_sent / float(self._rate)
        delay = expected - elapsed
        if delay > 0.002:
            self._sleep(delay)
            return delay
        return 0.0
