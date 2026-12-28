"""Immutable configuration constants for Flash Download Manager (FlashDM)."""

from typing import Final

from idm import __version__

APP_NAME: Final[str] = "FlashDownloadManager"
APP_DISPLAY_NAME: Final[str] = "Flash Download Manager"
APP_SHORT_NAME: Final[str] = "FlashDM"
APP_AUTHOR: Final[str] = "FlashDM"
LEGACY_APP_DIRS: Final[tuple[tuple[str, str], ...]] = (
    ("SimpleIDM", "SimpleIDM"),
    ("IDM For Me", "IDMForMe"),
)

DEFAULT_CHUNK_SIZE: Final[int] = 1 * 1024 * 1024        # 1 MiB
MAX_CHUNK_SIZE: Final[int] = 4 * 1024 * 1024            # 4 MiB (upper bound, adaptive)
HTTP_CONNECT_TIMEOUT_S: Final[float] = 10.0
HTTP_READ_TIMEOUT_S: Final[float] = 30.0
DIRECT_MAX_RETRIES: Final[int] = 5
YTDLP_ENGINE_MAX_ATTEMPTS: Final[int] = 3               # outer retry wrapper (network errors only)
BACKOFF_BASE_S: Final[float] = 1.0
BACKOFF_CAP_S: Final[float] = 30.0
PROGRESS_EMIT_INTERVAL_S: Final[float] = 0.1            # max 10 PROGRESS events/s per task
SPEED_WINDOW_S: Final[float] = 3.0                      # sliding window for speed calc
UI_POLL_INTERVAL_MS: Final[int] = 50
UI_MAX_EVENTS_PER_TICK: Final[int] = 200
CLIPBOARD_POLL_INTERVAL_MS: Final[int] = 1000
SHUTDOWN_COUNTDOWN_S: Final[int] = 60
DEFAULT_BRIDGE_HOST: Final[str] = "127.0.0.1"
DEFAULT_BRIDGE_PORT: Final[int] = 6880
APP_VERSION: Final[str] = __version__
TOOL_PROBE_TIMEOUT_S: Final[float] = 5.0
SHUTDOWN_JOIN_TIMEOUT_S: Final[float] = 5.0
MAX_FILENAME_LEN: Final[int] = 180                      # chars, before extension handling
USER_AGENT: Final[str] = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    f"Chrome/130.0 Safari/537.36 FlashDownloadManager/{APP_VERSION}"
)
