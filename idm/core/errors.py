"""Error codes and exception hierarchy for Flash Download Manager (FlashDM)."""

from __future__ import annotations

from enum import StrEnum
from typing import Final

from idm.core.models import ErrorInfo


class ErrorCode(StrEnum):
    INVALID_URL = "invalid_url"
    UNSUPPORTED_URL = "unsupported_url"
    PLAYLIST_NOT_SUPPORTED = "playlist_not_supported"
    PLAYLIST_EMPTY = "playlist_empty"
    PLAYLIST_ALL_FAILED = "playlist_all_failed"
    LIVE_NOT_SUPPORTED = "live_not_supported"
    VIDEO_UNAVAILABLE = "video_unavailable"
    PRIVATE_VIDEO = "private_video"
    AGE_RESTRICTED = "age_restricted"
    MEMBERS_ONLY = "members_only"
    GEO_BLOCKED = "geo_blocked"
    BOT_CHECK = "bot_check"
    NO_FORMATS = "no_formats"
    NETWORK = "network"
    TIMEOUT = "timeout"
    HTTP_CLIENT_ERROR = "http_client_error"
    HTTP_SERVER_ERROR = "http_server_error"
    INCOMPLETE_DOWNLOAD = "incomplete_download"
    DISK_FULL = "disk_full"
    PERMISSION_DENIED = "permission_denied"
    DESTINATION_INVALID = "destination_invalid"
    FFMPEG_MISSING = "ffmpeg_missing"
    FFMPEG_FAILED = "ffmpeg_failed"
    JS_RUNTIME_MISSING = "js_runtime_missing"
    PAUSED = "paused"
    CANCELLED = "cancelled"
    UNKNOWN = "unknown"


RETRYABLE_CODES: Final[set[ErrorCode]] = {
    ErrorCode.NETWORK,
    ErrorCode.TIMEOUT,
    ErrorCode.HTTP_SERVER_ERROR,
    ErrorCode.INCOMPLETE_DOWNLOAD,
}


class DownloadError(Exception):
    def __init__(
        self,
        code: ErrorCode,
        user_message: str,
        *,
        detail: str | None = None,
        retryable: bool = False,
        cause: BaseException | None = None,
    ) -> None:
        super().__init__(user_message)
        self.code = code
        self.user_message = user_message
        self.detail = detail
        self.retryable = retryable
        if cause is not None:
            self.__cause__ = cause

    def to_info(self) -> ErrorInfo:
        return ErrorInfo(
            code=self.code,
            user_message=self.user_message,
            detail=self.detail,
            retryable=self.retryable,
        )


class DownloadCancelledError(DownloadError):
    def __init__(self, user_message: str = "Download cancelled.") -> None:
        super().__init__(ErrorCode.CANCELLED, user_message, retryable=False)


class DownloadPausedError(DownloadError):
    def __init__(self, user_message: str = "Download paused.") -> None:
        super().__init__(ErrorCode.PAUSED, user_message, retryable=False)
