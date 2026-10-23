"""Exception classification mapping yt-dlp errors to typed DownloadError."""

from __future__ import annotations

import errno
import re

import yt_dlp.utils

from idm.core.errors import (
    DownloadCancelledError,
    DownloadError,
    DownloadPausedError,
    ErrorCode,
)


def classify_ytdlp_exception(exc: BaseException) -> DownloadError:
    """Classify a yt-dlp exception into a domain DownloadError with ErrorCode and user message."""
    if isinstance(exc, (DownloadCancelledError, DownloadPausedError)):
        return exc

    # Unwrap yt_dlp.utils.DownloadError's inner exception if present
    target_exc: BaseException = exc
    if hasattr(exc, "exc_info") and exc.exc_info and exc.exc_info[1]:
        target_exc = exc.exc_info[1]
    elif exc.__cause__ is not None:
        if isinstance(exc.__cause__, (DownloadCancelledError, DownloadPausedError)):
            return exc.__cause__

    raw_msg = str(target_exc)
    # Strip ANSI escape codes
    detail = re.sub(r"\x1b\[[0-9;]*m", "", raw_msg).strip()
    msg_lower = detail.lower()

    # 1. Cancelled or Paused
    if isinstance(target_exc, DownloadPausedError):
        return target_exc
    if isinstance(target_exc, (DownloadCancelledError, yt_dlp.utils.DownloadCancelled)):
        return DownloadCancelledError()

    # 2. Unsupported URL
    if isinstance(target_exc, yt_dlp.utils.UnsupportedError) or "unsupported url" in msg_lower:
        return DownloadError(
            ErrorCode.UNSUPPORTED_URL, "This URL is not supported.", detail=detail, cause=exc
        )

    # 3. Geo-restricted
    if (
        isinstance(target_exc, yt_dlp.utils.GeoRestrictedError)
        or "not available in your country" in msg_lower
    ):
        return DownloadError(
            ErrorCode.GEO_BLOCKED,
            "This video is not available in your region.",
            detail=detail,
            cause=exc,
        )

    # 4. Private video
    if "private video" in msg_lower or "this video is private" in msg_lower:
        return DownloadError(
            ErrorCode.PRIVATE_VIDEO, "This video is private.", detail=detail, cause=exc
        )

    # 5. Age-restricted
    if any(
        phrase in msg_lower
        for phrase in ("sign in to confirm your age", "age-restricted", "inappropriate for some users")
    ):
        return DownloadError(
            ErrorCode.AGE_RESTRICTED,
            "Age-restricted video. Set 'Cookies from browser' in Settings and "
            "sign in to YouTube in that browser.",
            detail=detail,
            cause=exc,
        )

    # 6. Members-only
    if "members-only" in msg_lower or "join this channel" in msg_lower:
        return DownloadError(
            ErrorCode.MEMBERS_ONLY,
            "Members-only content cannot be downloaded without membership cookies.",
            detail=detail,
            cause=exc,
        )

    # 7. Bot check
    if re.search(r"confirm you.?re not a bot", msg_lower):
        return DownloadError(
            ErrorCode.BOT_CHECK,
            "YouTube requested bot verification. Use 'Cookies from browser' and ensure Deno is installed.",
            detail=detail,
            cause=exc,
        )

    # 8. Video unavailable
    if any(
        phrase in msg_lower
        for phrase in (
            "video unavailable",
            "has been removed",
            "this video is unavailable",
            "account has been terminated",
        )
    ):
        return DownloadError(
            ErrorCode.VIDEO_UNAVAILABLE,
            "This video is unavailable or has been removed.",
            detail=detail,
            cause=exc,
        )

    # 9. No formats
    if "requested format is not available" in msg_lower or "no video formats found" in msg_lower:
        return DownloadError(
            ErrorCode.NO_FORMATS, "No downloadable formats found.", detail=detail, cause=exc
        )

    # 10. ffmpeg missing
    if (
        re.search(r"ffmpeg (is )?not (found|installed)", msg_lower)
        or "ffprobe not found" in msg_lower
        or "ffprobe and ffmpeg not found" in msg_lower
    ):
        return DownloadError(
            ErrorCode.FFMPEG_MISSING,
            "ffmpeg is required for this download.",
            detail=detail,
            cause=exc,
        )

    # 11. ffmpeg failed
    if (
        isinstance(target_exc, yt_dlp.utils.PostProcessingError)
        or "postprocessing:" in msg_lower
        or "conversion failed" in msg_lower
    ):
        return DownloadError(
            ErrorCode.FFMPEG_FAILED,
            "ffmpeg failed while processing the file.",
            detail=detail,
            cause=exc,
        )

    # 12. Disk full
    if (
        (isinstance(target_exc, OSError) and target_exc.errno == errno.ENOSPC)
        or getattr(target_exc, "winerror", None) == 112
        or "no space left" in msg_lower
    ):
        return DownloadError(ErrorCode.DISK_FULL, "Not enough disk space.", detail=detail, cause=exc)

    # 13. Permission denied
    if (
        isinstance(target_exc, PermissionError)
        or getattr(target_exc, "winerror", None) == 5
        or "permission denied" in msg_lower
    ):
        return DownloadError(
            ErrorCode.PERMISSION_DENIED,
            "Cannot write to the destination folder.",
            detail=detail,
            cause=exc,
        )

    # Cookie database lock / read failure
    if any(
        phrase in msg_lower
        for phrase in ("could not copy", "failed to decrypt", "could not extract cookies")
    ):
        return DownloadError(
            ErrorCode.UNKNOWN,
            "Couldn't read cookies from browser. Close the browser and try again.",
            detail=detail,
            cause=exc,
        )

    # 14. HTTP Error 403
    if "http error 403" in msg_lower:
        return DownloadError(
            ErrorCode.HTTP_CLIENT_ERROR,
            "Access denied by server (HTTP 403). Try updating yt-dlp.",
            detail=detail,
            retryable=True,
            cause=exc,
        )

    # 15. HTTP Server error (5xx, 429)
    if re.search(r"http error (5\d\d|429)", msg_lower):
        return DownloadError(
            ErrorCode.HTTP_SERVER_ERROR,
            "Server error — retrying.",
            detail=detail,
            retryable=True,
            cause=exc,
        )

    # 16. Timed out
    if isinstance(target_exc, TimeoutError) or "timed out" in msg_lower:
        return DownloadError(
            ErrorCode.TIMEOUT, "Connection timed out.", detail=detail, retryable=True, cause=exc
        )

    # 17. Network
    if any(
        phrase in msg_lower
        for phrase in (
            "connectionerror",
            "connection reset",
            "remote end closed",
            "getaddrinfo failed",
            "incompleteread",
            "contenttooshort",
            "network is unreachable",
        )
    ):
        return DownloadError(
            ErrorCode.NETWORK, "Network connection lost.", detail=detail, retryable=True, cause=exc
        )

    # 18. Fallback
    first_line = detail.splitlines()[0] if detail else "Unknown error"
    if len(first_line) > 160:
        first_line = first_line[:157] + "…"
    return DownloadError(
        ErrorCode.UNKNOWN, f"Download failed: {first_line}", detail=detail, cause=exc
    )
