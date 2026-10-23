"""UI ViewModels, UI state definitions, and label-to-model translation maps."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Literal

from idm.core.models import (
    Container,
    DownloadEvent,
    DownloadMode,
    FrameRate,
    Mp3Bitrate,
    PlaylistProgress,
    Resolution,
    TaskState,
)
from idm.utils.formatting import human_eta, human_size_pair, human_speed
from idm.utils.tool_locator import ToolStatus


class UiState(StrEnum):
    IDLE = "idle"
    BUSY = "busy"
    PAUSED = "paused"
    CANCELLING = "cancelling"


@dataclass(frozen=True, slots=True)
class ToolsUpdated:
    status: ToolStatus


@dataclass(frozen=True, slots=True)
class PlaylistPreviewLoaded:
    url: str
    entries: list[dict[str, Any]]
    error: str | None = None


@dataclass(frozen=True, slots=True)
class BridgeDownloadRequested:
    url: str
    referrer: str | None = None
    title: str | None = None


UiMessage = DownloadEvent | ToolsUpdated | PlaylistPreviewLoaded | BridgeDownloadRequested


# --- Label Maps ---

RESOLUTION_LABELS: dict[Resolution, str] = {
    Resolution.P2160: "2160p (4K)",
    Resolution.P1440: "1440p",
    Resolution.P1080: "1080p",
    Resolution.P720: "720p",
    Resolution.P480: "480p",
    Resolution.P360: "360p",
}
LABEL_TO_RESOLUTION: dict[str, Resolution] = {v: k for k, v in RESOLUTION_LABELS.items()}

FPS_LABELS: dict[FrameRate, str] = {
    FrameRate.FPS30: "30 fps",
    FrameRate.FPS60: "60 fps",
}
LABEL_TO_FPS: dict[str, FrameRate] = {v: k for k, v in FPS_LABELS.items()}

CONTAINER_LABELS: dict[Container, str] = {
    Container.MP4: "mp4",
    Container.MKV: "mkv",
}
LABEL_TO_CONTAINER: dict[str, Container] = {v: k for k, v in CONTAINER_LABELS.items()}

BITRATE_LABELS: dict[Mp3Bitrate, str] = {
    Mp3Bitrate.K320: "320 kbps",
    Mp3Bitrate.K256: "256 kbps",
    Mp3Bitrate.K192: "192 kbps",
    Mp3Bitrate.K128: "128 kbps",
}
LABEL_TO_BITRATE: dict[str, Mp3Bitrate] = {v: k for k, v in BITRATE_LABELS.items()}

MODE_LABELS: dict[DownloadMode, str] = {
    DownloadMode.VIDEO: "Video",
    DownloadMode.AUDIO: "Audio (MP3)",
    DownloadMode.DIRECT: "Direct Link",
}
LABEL_TO_MODE: dict[str, DownloadMode] = {v: k for k, v in MODE_LABELS.items()}

SPEED_PRESETS: dict[str, int] = {
    "Unlimited": 0,
    "500 KB/s": 500 * 1024,
    "1 MB/s": 1024 * 1024,
    "2 MB/s": 2 * 1024 * 1024,
    "5 MB/s": 5 * 1024 * 1024,
    "Custom": -1,
}
BPS_TO_SPEED_PRESET: dict[int, str] = {
    v: k for k, v in SPEED_PRESETS.items() if v >= 0
}


@dataclass(frozen=True, slots=True)
class ProgressViewModel:
    bar_mode: Literal["determinate", "indeterminate"]
    bar_value: float
    percent_text: str
    size_text: str
    speed_text: str
    eta_text: str
    stage_text: str

    @classmethod
    def empty(cls) -> ProgressViewModel:
        return cls(
            bar_mode="determinate",
            bar_value=0.0,
            percent_text="",
            size_text="",
            speed_text="—",
            eta_text="—",
            stage_text="Ready",
        )

    @classmethod
    def from_event(cls, event: DownloadEvent) -> ProgressViewModel:
        if event.state == TaskState.PAUSED:
            return cls(
                bar_mode="determinate",
                bar_value=0.0,
                percent_text="Paused",
                size_text="",
                speed_text="—",
                eta_text="—",
                stage_text="Paused",
            )

        if event.state == TaskState.POSTPROCESSING:
            stage_name = event.stage.value if event.stage else "Processing streams…"
            return cls(
                bar_mode="indeterminate",
                bar_value=1.0,
                percent_text="",
                size_text="",
                speed_text="—",
                eta_text="—",
                stage_text=stage_name,
            )

        if event.progress is not None:
            p = event.progress
            if p.percent is not None:
                bar_mode: Literal["determinate", "indeterminate"] = "determinate"
                bar_val = max(0.0, min(1.0, p.percent / 100.0))
                pct_str = f"{p.percent:.1f}%"
            else:
                bar_mode = "indeterminate"
                bar_val = 0.0
                pct_str = ""

            size_str = human_size_pair(
                p.downloaded_bytes, p.total_bytes, estimate=p.total_is_estimate
            )
            spd_str = human_speed(p.speed_bps)
            eta_str = human_eta(p.eta_seconds)

            stream_info = f" ({p.stream_index}/{p.stream_count})" if p.stream_count > 1 else ""
            stage_str = event.stage.value if event.stage else "Downloading"
            stage_text = f"{stage_str}{stream_info}"

            return cls(
                bar_mode=bar_mode,
                bar_value=bar_val,
                percent_text=pct_str,
                size_text=size_str,
                speed_text=spd_str,
                eta_text=eta_str,
                stage_text=stage_text,
            )

        # Default fallback
        stage_str = event.stage.value if event.stage else (event.message or "In progress…")
        return cls(
            bar_mode="indeterminate",
            bar_value=0.0,
            percent_text="",
            size_text="",
            speed_text="—",
            eta_text="—",
            stage_text=stage_str,
        )


@dataclass(frozen=True, slots=True)
class PlaylistViewModel:
    """Overall playlist progress shown above the active-item progress bar."""

    title_text: str  # e.g. "Playlist: My Mix"
    item_text: str  # e.g. "Item 4/20: Video Title" or "Processing 4 of 10 selected items"
    overall_value: float  # 0.0 – 1.0
    overall_text: str  # e.g. "Overall 17% · 3 done · 1 skipped"

    @classmethod
    def from_progress(
        cls, pl: PlaylistProgress, item_fraction: float = 0.0
    ) -> PlaylistViewModel:
        """Build from playlist telemetry plus the active item's completion fraction (0–1)."""
        count = max(1, pl.count)
        processed = min(pl.processed, count)
        frac = max(0.0, min(1.0, item_fraction)) if processed < count else 0.0
        overall = max(0.0, min(1.0, (processed + frac) / count))

        finished = processed >= count
        if finished:
            item_text = f"Finished {count}/{count} items"
        elif pl.is_filtered:
            item_text = pl.selection_label
        else:
            item_text = pl.label

        parts = [f"Overall {overall * 100:.0f}%", f"{pl.completed} done"]
        if pl.failed:
            parts.append(f"{pl.failed} skipped")

        return cls(
            title_text=f"Playlist: {pl.playlist_title}" if pl.playlist_title else "Playlist",
            item_text=item_text,
            overall_value=overall,
            overall_text=" · ".join(parts),
        )
