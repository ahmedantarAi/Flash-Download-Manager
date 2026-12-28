"""Data contracts, models, and enums for Flash Download Manager (FlashDM)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum, StrEnum
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import uuid4

if TYPE_CHECKING:
    from idm.core.errors import ErrorCode


class DownloadMode(StrEnum):
    VIDEO = "video"
    AUDIO = "audio"
    DIRECT = "direct"


class Resolution(IntEnum):
    P360 = 360
    P480 = 480
    P720 = 720
    P1080 = 1080
    P1440 = 1440
    P2160 = 2160


class FrameRate(IntEnum):
    FPS30 = 30
    FPS60 = 60


class Container(StrEnum):
    MP4 = "mp4"
    MKV = "mkv"


class Mp3Bitrate(IntEnum):
    K128 = 128
    K192 = 192
    K256 = 256
    K320 = 320


class TaskState(StrEnum):
    QUEUED = "queued"
    RESOLVING = "resolving"
    DOWNLOADING = "downloading"
    PAUSED = "paused"
    POSTPROCESSING = "postprocessing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class Stage(StrEnum):
    RESOLVING = "Resolving…"
    RESOLVING_PLAYLIST = "Reading playlist…"
    DOWNLOADING = "Downloading"
    DOWNLOADING_VIDEO = "Downloading video stream"
    DOWNLOADING_AUDIO = "Downloading audio stream"
    PAUSED = "Paused"
    MERGING = "Merging streams (ffmpeg)"
    CONVERTING = "Converting to MP3 (ffmpeg)"
    EMBEDDING = "Embedding metadata"
    FINALIZING = "Finalizing"
    RETRYING = "Retrying"


class EventKind(StrEnum):
    STATE = "state"
    PROGRESS = "progress"
    METADATA = "metadata"
    WARNING = "warning"
    LOG = "log"
    PLAYLIST = "playlist"
    QUEUE = "queue"


@dataclass(frozen=True, slots=True)
class VideoOptions:
    resolution: Resolution = Resolution.P1080
    fps: FrameRate = FrameRate.FPS30
    container: Container = Container.MP4
    download_subtitles: bool = False


@dataclass(frozen=True, slots=True)
class AudioOptions:
    bitrate: Mp3Bitrate = Mp3Bitrate.K320
    embed_metadata: bool = True
    embed_thumbnail: bool = True


@dataclass(frozen=True, slots=True)
class DownloadRequest:
    url: str
    destination: Path
    mode: DownloadMode
    video: VideoOptions = VideoOptions()
    audio: AudioOptions = AudioOptions()
    task_id: str = field(default_factory=lambda: uuid4().hex[:12])
    # When the URL contains a playlist parameter (list=...), expand and download the
    # playlist by default unless explicitly disabled (playlist=False).
    playlist: bool = True
    # Optional subset of 1-based playlist item indices or range syntax (e.g. "1-10, 15")
    playlist_items: tuple[int, ...] | None = None
    playlist_range: str | None = None
    # Optional bandwidth cap in bytes/sec (None or 0 = unlimited)
    speed_limit_bps: int | None = None
    # Optional subtitle / CC extraction toggle
    download_subtitles: bool = False
    # Optional Turbo Acceleration override (None = use settings.turbo_enabled)
    turbo: bool | None = None


@dataclass(frozen=True, slots=True)
class ProgressSnapshot:
    downloaded_bytes: int
    total_bytes: int | None
    total_is_estimate: bool
    percent: float | None
    speed_bps: float | None
    eta_seconds: float | None
    stream_index: int = 1
    stream_count: int = 1


@dataclass(frozen=True, slots=True)
class PlaylistProgress:
    """Playlist-level telemetry attached to every event emitted during a playlist job."""

    index: int  # 1-based index of the item currently being processed (within selected items)
    count: int  # total number of selected items to process
    item_title: str | None = None
    playlist_title: str | None = None
    completed: int = 0  # items downloaded successfully so far
    failed: int = 0  # items skipped because of an error so far
    total_playlist_items: int | None = None  # original playlist size if filtered
    source_index: int | None = None  # original 1-based index in the playlist

    @property
    def processed(self) -> int:
        return self.completed + self.failed

    @property
    def is_filtered(self) -> bool:
        return self.total_playlist_items is not None and self.total_playlist_items != self.count

    @property
    def label(self) -> str:
        """Human-readable label, e.g. ``Item 4/20: Video Title``."""
        base = f"Item {self.index}/{self.count}"
        return f"{base}: {self.item_title}" if self.item_title else base

    @property
    def selection_label(self) -> str:
        """Human-readable label when a playlist subset is active."""
        base = f"Processing {self.index} of {self.count} selected items"
        return f"{base}: {self.item_title}" if self.item_title else base


@dataclass(frozen=True, slots=True)
class MediaInfo:
    title: str | None = None
    filename: str | None = None
    selected_height: int | None = None
    selected_fps: float | None = None
    selected_vcodec: str | None = None
    selected_acodec: str | None = None


@dataclass(frozen=True, slots=True)
class ErrorInfo:
    code: ErrorCode
    user_message: str
    detail: str | None = None
    retryable: bool = False


@dataclass(frozen=True, slots=True)
class QueueItem:
    """Snapshot of a single download job in the sequential download queue."""

    task_id: str
    url: str
    title: str
    mode: DownloadMode
    state: TaskState
    destination: Path
    output_path: Path | None = None
    error: ErrorInfo | None = None


@dataclass(frozen=True, slots=True)
class DownloadEvent:
    task_id: str
    kind: EventKind
    timestamp: float
    state: TaskState | None = None
    stage: Stage | None = None
    progress: ProgressSnapshot | None = None
    media: MediaInfo | None = None
    message: str | None = None
    error: ErrorInfo | None = None
    output_path: Path | None = None
    playlist: PlaylistProgress | None = None
    queue: tuple[QueueItem, ...] | None = None
