"""Tests for core models, error contracts, and CancelToken."""

import threading
import time
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from idm.core.cancellation import CancelToken, PauseToken
from idm.core.errors import (
    DownloadCancelledError,
    DownloadError,
    DownloadPausedError,
    ErrorCode,
)
from idm.core.models import DownloadMode, DownloadRequest, VideoOptions


def test_models_are_frozen() -> None:
    req = DownloadRequest(
        url="https://example.com/video",
        destination=Path("C:/test"),
        mode=DownloadMode.VIDEO,
    )
    with pytest.raises(FrozenInstanceError):
        req.url = "https://other.com"  # type: ignore

    opts = VideoOptions()
    with pytest.raises(FrozenInstanceError):
        opts.fps = 60  # type: ignore


def test_cancel_token_cancellation() -> None:
    token = CancelToken()
    assert not token.is_cancelled
    token.cancel()
    assert token.is_cancelled
    with pytest.raises(DownloadCancelledError):
        token.raise_if_cancelled()


def test_cancel_token_interruptible_wait() -> None:
    token = CancelToken()

    def cancel_after_delay() -> None:
        time.sleep(0.02)
        token.cancel()

    t = threading.Thread(target=cancel_after_delay)
    t.start()

    start = time.monotonic()
    result = token.wait(5.0)
    elapsed = time.monotonic() - start

    t.join()
    assert result is True
    assert elapsed < 0.2  # Should return well within 50-200ms, not 5s!


def test_download_error_to_info() -> None:
    err = DownloadError(
        ErrorCode.NETWORK, "Network dropped", detail="Connection reset by peer", retryable=True
    )
    info = err.to_info()
    assert info.code == ErrorCode.NETWORK
    assert info.user_message == "Network dropped"
    assert info.detail == "Connection reset by peer"
    assert info.retryable is True


def test_pause_and_resume_token() -> None:
    token = PauseToken()
    assert not token.is_paused
    assert not token.is_cancelled

    token.pause()
    assert token.is_paused
    with pytest.raises(DownloadPausedError):
        token.raise_if_paused()
    with pytest.raises(DownloadPausedError):
        token.check()

    token.resume()
    assert not token.is_paused
    token.check()  # Does not raise

    # Cancel supersedes pause
    token.pause()
    token.cancel()
    assert token.is_cancelled
    assert not token.is_paused
    with pytest.raises(DownloadCancelledError):
        token.check()
