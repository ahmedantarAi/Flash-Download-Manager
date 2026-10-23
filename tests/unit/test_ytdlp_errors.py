"""Unit tests for yt-dlp error classification."""

import pytest
import yt_dlp.utils

from idm.core.errors import ErrorCode
from idm.core.ytdlp_errors import classify_ytdlp_exception


def _make_ydl_error(msg: str, inner_exc: BaseException | None = None) -> yt_dlp.utils.DownloadError:
    if inner_exc is not None:
        return yt_dlp.utils.DownloadError(msg, exc_info=(type(inner_exc), inner_exc, None))
    return yt_dlp.utils.DownloadError(msg)


@pytest.mark.parametrize(
    ("msg", "inner_exc", "expected_code", "expected_retryable"),
    [
        ("Download cancelled by user", yt_dlp.utils.DownloadCancelled(), ErrorCode.CANCELLED, False),
        (
            "Unsupported URL: https://invalid.com",
            yt_dlp.utils.UnsupportedError("url"),
            ErrorCode.UNSUPPORTED_URL,
            False,
        ),
        (
            "This video is not available in your country",
            yt_dlp.utils.GeoRestrictedError("geo"),
            ErrorCode.GEO_BLOCKED,
            False,
        ),
        ("Private video. Sign in if you've been granted access", None, ErrorCode.PRIVATE_VIDEO, False),
        ("Sign in to confirm your age", None, ErrorCode.AGE_RESTRICTED, False),
        ("Join this channel to get access to members-only content", None, ErrorCode.MEMBERS_ONLY, False),
        ("Sign in to confirm you're not a bot", None, ErrorCode.BOT_CHECK, False),
        ("Video unavailable. This video has been removed", None, ErrorCode.VIDEO_UNAVAILABLE, False),
        ("Requested format is not available", None, ErrorCode.NO_FORMATS, False),
        ("ffmpeg is not installed", None, ErrorCode.FFMPEG_MISSING, False),
        (
            "Postprocessing: Conversion failed",
            yt_dlp.utils.PostProcessingError("failed"),
            ErrorCode.FFMPEG_FAILED,
            False,
        ),
        ("HTTP Error 403: Forbidden", None, ErrorCode.HTTP_CLIENT_ERROR, True),
        ("HTTP Error 503: Service Unavailable", None, ErrorCode.HTTP_SERVER_ERROR, True),
        ("HTTP Error 429: Too Many Requests", None, ErrorCode.HTTP_SERVER_ERROR, True),
        ("The read operation timed out", TimeoutError(), ErrorCode.TIMEOUT, True),
        ("urllib3.exceptions.ProtocolError: Connection reset by peer", None, ErrorCode.NETWORK, True),
    ],
)
def test_classify_ytdlp_exception_table(
    msg: str,
    inner_exc: BaseException | None,
    expected_code: ErrorCode,
    expected_retryable: bool,
) -> None:
    err = _make_ydl_error(msg, inner_exc)
    classified = classify_ytdlp_exception(err)
    assert classified.code == expected_code
    assert classified.retryable == expected_retryable


def test_classify_ytdlp_ansi_stripping() -> None:
    msg_with_ansi = "\x1b[0;31mERROR:\x1b[0m Video unavailable"
    err = yt_dlp.utils.DownloadError(msg_with_ansi)
    classified = classify_ytdlp_exception(err)
    assert "\x1b[" not in (classified.detail or "")
    assert classified.code == ErrorCode.VIDEO_UNAVAILABLE
