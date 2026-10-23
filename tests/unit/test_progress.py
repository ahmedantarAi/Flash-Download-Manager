"""Unit tests for progress tracking and event throttling."""

from idm.core.progress import BandwidthLimiter, EventThrottler, ProgressTracker


class FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.current = start

    def __call__(self) -> float:
        return self.current

    def advance(self, seconds: float) -> None:
        self.current += seconds


def test_progress_tracker_speed_and_eta() -> None:
    clock = FakeClock()
    tracker = ProgressTracker(window_s=3.0, clock=clock)

    # Initially at t=1000, 0 bytes
    total = 20 * 1024 * 1024  # 20 MiB
    snap1 = tracker.update(0, total)
    assert snap1.speed_bps is None  # dt < 0.25 (dt=0)
    assert snap1.percent == 0.0

    # Advance 2 seconds and download 10 MiB
    clock.advance(2.0)
    downloaded = 10 * 1024 * 1024
    snap2 = tracker.update(downloaded, total)

    expected_speed = (10 * 1024 * 1024) / 2.0  # 5 MiB/s
    assert snap2.speed_bps is not None
    assert abs(snap2.speed_bps - expected_speed) < (expected_speed * 0.01)

    expected_eta = (total - downloaded) / snap2.speed_bps
    assert snap2.eta_seconds is not None
    assert abs(snap2.eta_seconds - expected_eta) < 0.05
    assert snap2.percent == 50.0


def test_progress_tracker_total_none() -> None:
    clock = FakeClock()
    tracker = ProgressTracker(window_s=3.0, clock=clock)

    clock.advance(1.0)
    snap = tracker.update(1024 * 1024, None)
    assert snap.total_bytes is None
    assert snap.percent is None
    assert snap.eta_seconds is None
    assert snap.speed_bps is not None


def test_progress_tracker_single_sample_speed_none() -> None:
    clock = FakeClock()
    tracker = ProgressTracker(clock=clock)
    tracker._samples.clear()  # forcibly clear to test fewer than 2 samples
    snap = tracker.update(500, 1000)
    assert len(tracker._samples) == 1
    assert snap.speed_bps is None


def test_event_throttler() -> None:
    clock = FakeClock()
    throttler = EventThrottler(interval_s=0.1, clock=clock)

    # First emit without force should succeed (since last_emit was 0)
    assert throttler.should_emit() is True

    # Immediate next check without time advancement
    assert throttler.should_emit() is False

    # Advance less than interval
    clock.advance(0.05)
    assert throttler.should_emit() is False

    # Force should always emit
    assert throttler.should_emit(force=True) is True

    # Advance past interval
    clock.advance(0.12)
    assert throttler.should_emit() is True


def test_bandwidth_limiter_throttles_when_exceeding_rate() -> None:
    clock = FakeClock()
    slept: list[float] = []

    def fake_sleep(delay: float) -> None:
        slept.append(delay)
        clock.advance(delay)

    # 100 KB/s limit
    limiter = BandwidthLimiter(100 * 1024, clock=clock, sleep=fake_sleep)
    delay = limiter.throttle(50 * 1024)
    assert abs(delay - 0.5) < 0.01
    assert len(slept) == 1

    # Unlimited limiter is a no-op
    unlimited = BandwidthLimiter(None, clock=clock, sleep=fake_sleep)
    assert unlimited.throttle(10 * 1024 * 1024) == 0.0
