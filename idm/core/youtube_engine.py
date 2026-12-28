"""YouTube media download engine using yt-dlp and ffmpeg.

Handles single videos and full or selective playlists, pause/resume with continuedl=True,
bandwidth throttling via ratelimit, and subtitle/CC extraction to .srt.
"""

from __future__ import annotations

import glob
import logging
import os
import random
import threading
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any, Final, TypeVar

from yt_dlp import YoutubeDL

from idm.config import (
    BACKOFF_BASE_S,
    BACKOFF_CAP_S,
    YTDLP_ENGINE_MAX_ATTEMPTS,
)
from idm.core.cancellation import CancelToken
from idm.core.engine_base import BaseEngine, EventSink
from idm.core.errors import (
    DownloadCancelledError,
    DownloadError,
    DownloadPausedError,
    ErrorCode,
)
from idm.core.format_selector import (
    build_audio_plan,
    build_video_plan,
    describe_selection,
    fallback_warning,
)
from idm.core.models import (
    DownloadMode,
    DownloadRequest,
    PlaylistProgress,
    ProgressSnapshot,
    Stage,
    TaskState,
)
from idm.core.progress import EventThrottler, ProgressTracker
from idm.core.ytdlp_errors import classify_ytdlp_exception
from idm.utils.filenames import sanitize_filename
from idm.utils.settings_store import Settings
from idm.utils.tool_locator import ToolStatus
from idm.utils.url_tools import (
    is_playlist_request,
    is_valid_http_url,
    normalize_url,
    parse_playlist_selection,
)

logger = logging.getLogger(__name__)

_PATH_LOCK: Final[threading.Lock] = threading.Lock()
_T = TypeVar("_T")

DEFAULT_OUTTMPL: Final[str] = "%(title).150B [%(id)s].%(ext)s"

_PLAYLIST_TYPES: Final[frozenset[str]] = frozenset({"playlist", "multi_video"})

_FATAL_PLAYLIST_CODES: Final[frozenset[ErrorCode]] = frozenset(
    {
        ErrorCode.FFMPEG_MISSING,
        ErrorCode.JS_RUNTIME_MISSING,
        ErrorCode.BOT_CHECK,
        ErrorCode.DISK_FULL,
        ErrorCode.PERMISSION_DENIED,
        ErrorCode.DESTINATION_INVALID,
    }
)


class _YtdlpLogBridge:
    """Bridge for yt-dlp logger interface into IDM logging and UI warning events."""

    def __init__(self, engine: YouTubeEngine) -> None:
        self._engine = engine
        self._warned_messages: set[str] = set()

    def debug(self, msg: str) -> None:
        if msg.startswith("[debug] "):
            logger.debug(msg)

    def info(self, msg: str) -> None:
        logger.info(msg)

    def warning(self, msg: str) -> None:
        logger.warning(msg)
        if msg not in self._warned_messages:
            self._warned_messages.add(msg)
            if not any(
                skip in msg.lower() for skip in ("ignoring subtitle", "downloading webpage")
            ):
                self._engine._emit_warning(msg)

    def error(self, msg: str) -> None:
        logger.error(msg)


class YouTubeEngine(BaseEngine):
    """Downloads YouTube videos/playlists or extracts audio using yt-dlp with ffmpeg merging."""

    def __init__(
        self,
        request: DownloadRequest,
        sink: EventSink,
        cancel: CancelToken,
        tools: ToolStatus,
        settings: Settings | None = None,
        max_attempts: int = YTDLP_ENGINE_MAX_ATTEMPTS,
    ) -> None:
        super().__init__(request, sink, cancel, tools)
        self._settings = settings or Settings()
        self._max_attempts = max_attempts

        self._tracker = ProgressTracker()
        self._final_path: Path | None = None
        self._stream_count = 1
        self._current_format_id: str | None = None
        self._current_stream_idx = 1
        self._completed_stream_bytes: list[int] = []
        self._stream_totals: list[int | None] = []
        self._active_video_id: str | None = None

        # Per-item output target (changed for playlist items)
        self._dest: Path = request.destination
        self._outtmpl: str = DEFAULT_OUTTMPL

    @classmethod
    def fetch_playlist_entries(
        cls,
        url: str,
        settings: Settings | None = None,
    ) -> list[dict[str, Any]]:
        """Fetch playlist entries using ``extract_flat=True`` for UI selection checklists."""
        cleaned = normalize_url(url)
        if not is_valid_http_url(cleaned):
            raise DownloadError(ErrorCode.INVALID_URL, "This URL is not a valid HTTP/HTTPS link.")

        opts: dict[str, Any] = {
            "extract_flat": True,
            "skip_download": True,
            "noplaylist": False,
            "ignoreerrors": True,
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "color": "no_color",
            "socket_timeout": 20,
        }
        if settings and settings.cookies_from_browser:
            opts["cookiesfrombrowser"] = (settings.cookies_from_browser,)

        with YoutubeDL(opts) as ydl:
            try:
                info = ydl.extract_info(cleaned, download=False)
            except BaseException as exc:
                raise classify_ytdlp_exception(exc) from exc

        if not info:
            raise DownloadError(ErrorCode.VIDEO_UNAVAILABLE, "Unable to read this playlist.")

        raw_entries = [e for e in (info.get("entries") or []) if isinstance(e, dict)]
        result: list[dict[str, Any]] = []
        for idx, entry in enumerate(raw_entries, start=1):
            vid_id = entry.get("id") or ""
            title = entry.get("title") or vid_id or f"Video {idx}"
            result.append(
                {
                    "index": idx,
                    "id": str(vid_id),
                    "title": str(title),
                    "url": cls._entry_url(entry) or "",
                    "duration": entry.get("duration"),
                }
            )
        return result

    # ------------------------------------------------------------------ entry

    def run(self) -> Path:
        url = normalize_url(self.request.url)
        if not is_valid_http_url(url):
            raise DownloadError(ErrorCode.INVALID_URL, "This URL is not a valid HTTP/HTTPS link.")

        if self.request.mode == DownloadMode.AUDIO and not self.tools.can_extract_audio:
            raise DownloadError(
                ErrorCode.FFMPEG_MISSING,
                "ffmpeg is required for audio extraction to MP3. Install ffmpeg to download audio.",
            )

        try:
            if is_playlist_request(url, self.request.playlist):
                return self._run_playlist(url)

            result = self._with_retries(partial(self._run_once, url))
            if isinstance(result, Path):
                return result
            return self._download_playlist(result)
        except DownloadPausedError:
            # Retain .part and .ytdl files on disk for continuedl=True resume
            self._emit_state(TaskState.PAUSED, Stage.PAUSED, "Download paused.")
            raise
        except DownloadCancelledError:
            self._purge_incomplete_files()
            raise

    def _purge_incomplete_files(self) -> None:
        """Delete incomplete .part, .ytdl, and .aria2 files in destination on explicit cancel."""
        for directory in dict.fromkeys((self._dest, self.request.destination)):
            if not directory.is_dir():
                continue
            for suffix in ("*.part", "*.part-*", "*.ytdl", "*.aria2"):
                for f in directory.glob(suffix):
                    try:
                        if self._active_video_id is None or f"[{self._active_video_id}]" in f.name:
                            f.unlink()
                    except OSError:
                        pass

    # ---------------------------------------------------------------- retries

    def _with_retries(self, fn: Callable[[], _T]) -> _T:
        """Run ``fn`` retrying transient (retryable) failures with exponential backoff."""
        for attempt in range(self._max_attempts):
            try:
                return fn()
            except (DownloadCancelledError, DownloadPausedError):
                raise
            except DownloadError as err:
                if not err.retryable or attempt >= (self._max_attempts - 1):
                    raise
                self._backoff(attempt)
            except BaseException as exc:
                classified = classify_ytdlp_exception(exc)
                if isinstance(classified, (DownloadCancelledError, DownloadPausedError)):
                    raise classified from exc
                if not classified.retryable or attempt >= (self._max_attempts - 1):
                    raise classified from exc
                self._backoff(attempt)

        raise DownloadError(ErrorCode.UNKNOWN, "Download failed after retries.")

    def _backoff(self, attempt: int) -> None:
        self._emit_state(
            TaskState.DOWNLOADING,
            Stage.RETRYING,
            f"Connection lost — retrying ({attempt + 1}/{self._max_attempts})…",
        )
        backoff = min(BACKOFF_CAP_S, BACKOFF_BASE_S * (2**attempt)) + random.uniform(0, 0.5)
        if self.cancel.wait(backoff):
            self.cancel.check()

    # ------------------------------------------------------------- yt-dlp opts

    def _effective_rate_limit(self) -> int | None:
        if self.request.speed_limit_bps and self.request.speed_limit_bps > 0:
            return self.request.speed_limit_bps
        if self._settings.speed_limit_bps and self._settings.speed_limit_bps > 0:
            return self._settings.speed_limit_bps
        return None

    def _effective_subtitles(self) -> bool:
        return bool(
            self.request.download_subtitles
            or self.request.video.download_subtitles
            or self._settings.download_subtitles
        )

    def _effective_turbo(self) -> bool:
        """Return True when aria2c is available and Turbo mode is enabled."""
        if not self.tools.can_turbo:
            return False
        if self.request.turbo is not None:
            return self.request.turbo
        return bool(self._settings.turbo_enabled)

    def _ensure_aria2_on_path(self) -> None:
        """Ensure the discovered aria2c directory is present on PATH for yt-dlp's external downloader."""
        if not self.tools.aria2c.path:
            return
        aria2_dir = str(self.tools.aria2c.path.parent)
        with _PATH_LOCK:
            current_path = os.environ.get("PATH", "")
            parts = current_path.split(os.pathsep) if current_path else []
            if aria2_dir not in parts:
                os.environ["PATH"] = (
                    f"{aria2_dir}{os.pathsep}{current_path}" if current_path else aria2_dir
                )

    def _base_opts(self) -> dict[str, Any]:
        opts: dict[str, Any] = {
            "quiet": True,
            "no_warnings": False,
            "noprogress": True,
            "color": "no_color",
            "socket_timeout": 20,
            "extractor_retries": 3,
            "logger": _YtdlpLogBridge(self),
        }
        if self._settings.cookies_from_browser:
            opts["cookiesfrombrowser"] = (self._settings.cookies_from_browser,)
        rate = self._effective_rate_limit()
        if rate is not None:
            opts["ratelimit"] = rate
        return opts

    # --------------------------------------------------------------- playlist

    def _run_playlist(self, url: str) -> Path:
        self._emit_state(TaskState.RESOLVING, Stage.RESOLVING_PLAYLIST)
        info = self._with_retries(partial(self._extract_flat, url))

        if info.get("_type") not in _PLAYLIST_TYPES and "entries" not in info:
            result = self._with_retries(partial(self._run_once, url))
            if isinstance(result, Path):
                return result
            return self._download_playlist(result)

        return self._download_playlist(info)

    def _extract_flat(self, url: str) -> dict[str, Any]:
        """Resolve playlist metadata and its item list without touching each video."""
        opts = self._base_opts()
        opts.update(
            {
                "extract_flat": True,
                "skip_download": True,
                "noplaylist": False,
                "ignoreerrors": False,
            }
        )
        with YoutubeDL(opts) as ydl:
            try:
                info = ydl.extract_info(url, download=False)
            except BaseException as exc:
                raise classify_ytdlp_exception(exc) from exc

        self.cancel.check()
        if not info:
            raise DownloadError(ErrorCode.VIDEO_UNAVAILABLE, "Unable to read this playlist.")
        return dict(info)

    @staticmethod
    def _entry_url(entry: dict[str, Any]) -> str | None:
        for key in ("url", "webpage_url", "original_url"):
            value = entry.get(key)
            if isinstance(value, str) and value.startswith(("http://", "https://")):
                return value
        video_id = entry.get("id") or entry.get("url")
        if isinstance(video_id, str) and video_id:
            return f"https://www.youtube.com/watch?v={video_id}"
        return None

    def _create_playlist_folder(self, title: str) -> Path:
        folder = self.request.destination / sanitize_filename(title)
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise DownloadError(
                ErrorCode.DESTINATION_INVALID,
                f"Cannot create the playlist folder '{folder.name}'.",
                detail=repr(exc),
                cause=exc,
            ) from exc
        return folder

    def _resolve_selected_entries(
        self, entries: list[dict[str, Any]]
    ) -> list[tuple[int, dict[str, Any]]]:
        """Filter playlist entries according to ``playlist_items`` or ``playlist_range``."""
        total = len(entries)
        selected_indices: list[int] | None = None

        if self.request.playlist_items is not None:
            selected_indices = sorted(
                {idx for idx in self.request.playlist_items if 1 <= idx <= total}
            )
        elif self.request.playlist_range:
            try:
                selected_indices = parse_playlist_selection(
                    self.request.playlist_range, total_items=total
                )
            except ValueError as exc:
                raise DownloadError(
                    ErrorCode.INVALID_URL,
                    f"Invalid playlist selection range: {exc}",
                    cause=exc,
                ) from exc

        if selected_indices is None:
            return [(idx, entry) for idx, entry in enumerate(entries, start=1)]

        return [(idx, entries[idx - 1]) for idx in selected_indices if 1 <= idx <= total]

    def _download_playlist(self, info: dict[str, Any]) -> Path:
        entries = [e for e in (info.get("entries") or []) if isinstance(e, dict)]
        total_playlist = len(entries)
        if total_playlist == 0:
            raise DownloadError(
                ErrorCode.PLAYLIST_EMPTY, "This playlist has no downloadable videos."
            )

        selected = self._resolve_selected_entries(entries)
        count = len(selected)
        if count == 0:
            raise DownloadError(
                ErrorCode.PLAYLIST_EMPTY,
                "No playlist items matched the selected range.",
            )

        is_subset = (
            self.request.playlist_items is not None
            or bool(self.request.playlist_range and self.request.playlist_range.strip())
        )
        playlist_title = str(info.get("title") or info.get("id") or "Playlist")
        folder = self._create_playlist_folder(playlist_title)
        width = max(2, len(str(total_playlist)))

        completed = 0
        failed = 0
        for pos, (orig_idx, entry) in enumerate(selected, start=1):
            self.cancel.check()

            item_title = entry.get("title") or entry.get("id") or None
            self._playlist_ctx = PlaylistProgress(
                index=pos,
                count=count,
                item_title=str(item_title) if item_title else None,
                playlist_title=playlist_title,
                completed=completed,
                failed=failed,
                total_playlist_items=total_playlist if is_subset else None,
                source_index=orig_idx,
            )
            msg = self._playlist_ctx.selection_label if is_subset else self._playlist_ctx.label
            self._emit_playlist(msg)

            item_url = self._entry_url(entry)
            if item_url is None:
                failed += 1
                self._emit_warning(f"Item {pos}/{count} skipped: missing video link.")
                continue

            self._reset_item_state(folder, f"{orig_idx:0{width}d} - {DEFAULT_OUTTMPL}")
            try:
                result = self._with_retries(partial(self._run_once, item_url))
                if not isinstance(result, Path):
                    raise DownloadError(
                        ErrorCode.UNSUPPORTED_URL, "Nested playlists aren't supported."
                    )
                completed += 1
            except (DownloadCancelledError, DownloadPausedError):
                raise
            except DownloadError as err:
                if err.code in _FATAL_PLAYLIST_CODES:
                    raise
                failed += 1
                logger.warning("Playlist item %d/%d failed: %s", pos, count, err)
                self._emit_warning(f"Item {pos}/{count} skipped: {err.user_message}")

        self._playlist_ctx = PlaylistProgress(
            index=count,
            count=count,
            item_title=None,
            playlist_title=playlist_title,
            completed=completed,
            failed=failed,
            total_playlist_items=total_playlist if is_subset else None,
        )
        summary = f"Playlist finished: {completed}/{count} downloaded"
        if failed:
            summary += f", {failed} skipped"
        self._emit_playlist(summary)

        if completed == 0:
            raise DownloadError(
                ErrorCode.PLAYLIST_ALL_FAILED,
                f"None of the {count} playlist items could be downloaded.",
            )
        return folder

    def _reset_item_state(self, dest: Path, outtmpl: str) -> None:
        self._dest = dest
        self._outtmpl = outtmpl
        self._tracker.reset()
        self._throttler = EventThrottler()
        self._final_path = None
        self._stream_count = 1
        self._current_format_id = None
        self._current_stream_idx = 1
        self._completed_stream_bytes = []
        self._stream_totals = []
        self._active_video_id = None

    # ------------------------------------------------------------ single item

    @staticmethod
    def _stream_rejects_aria2(info: dict[str, Any]) -> bool:
        """Return True if any selected stream uses a segmented/HLS/DASH protocol unsuitable for aria2c."""
        req_formats = info.get("requested_formats") or [info]
        unsupported_protocols = {"m3u8", "m3u8_native", "m3u8_frag", "http_dash_segments", "dash"}
        for fmt in req_formats:
            if not isinstance(fmt, dict):
                continue
            proto = str(fmt.get("protocol") or "").lower()
            if proto in unsupported_protocols or proto.startswith("m3u8"):
                return True
        return False

    def _run_once(self, url: str) -> Path | dict[str, Any]:
        """Download one video. Returns the output path, or the flat playlist info dict
        when the URL resolves to a playlist-like page."""
        self.cancel.check()
        self._emit_state(TaskState.RESOLVING, Stage.RESOLVING)

        use_aria2c = self._effective_turbo()
        if use_aria2c:
            self._ensure_aria2_on_path()

        if self.request.mode == DownloadMode.AUDIO:
            plan = build_audio_plan(self.request.audio, use_aria2c=use_aria2c)
        else:
            plan = build_video_plan(
                self.request.video,
                ffmpeg_available=self.tools.can_merge,
                download_subtitles=self._effective_subtitles(),
                use_aria2c=use_aria2c,
            )

        ydl_opts: dict[str, Any] = {
            **self._base_opts(),
            "format": plan.format,
            "format_sort": plan.format_sort,
            "postprocessors": plan.postprocessors,
            **plan.extra_opts,
            "paths": {"home": str(self._dest)},
            "outtmpl": {"default": self._outtmpl},
            "windowsfilenames": True,
            "noplaylist": True,
            "extract_flat": "in_playlist",
            "overwrites": False,
            "continuedl": True,
            "retries": 10,
            "fragment_retries": 10,
            "file_access_retries": 3,
            "concurrent_fragment_downloads": 4,
            "http_chunk_size": 10 * 1024 * 1024,
            "progress_hooks": [self._on_progress],
            "postprocessor_hooks": [self._on_postprocess],
        }

        if plan.merge_output_format:
            ydl_opts["merge_output_format"] = plan.merge_output_format
        if self.tools.ffmpeg_location:
            ydl_opts["ffmpeg_location"] = self.tools.ffmpeg_location

        info: dict[str, Any] | None = None
        with YoutubeDL(ydl_opts) as ydl:
            try:
                info = ydl.extract_info(url, download=False)
            except BaseException as exc:
                raise classify_ytdlp_exception(exc) from exc

            self.cancel.check()

            if not info:
                raise DownloadError(
                    ErrorCode.VIDEO_UNAVAILABLE, "Unable to extract video information."
                )

            if info.get("_type") in _PLAYLIST_TYPES or "entries" in info:
                return dict(info)

            if info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming"):
                raise DownloadError(
                    ErrorCode.LIVE_NOT_SUPPORTED,
                    "Live streams can't be downloaded until they end.",
                )

            self._active_video_id = str(info.get("id")) if info.get("id") else None

            media = describe_selection(info)
            self._emit_metadata(media)

            if self.request.mode == DownloadMode.VIDEO:
                warning = fallback_warning(self.request.video, media)
                if warning:
                    if self._playlist_ctx is not None:
                        warning = (
                            f"Item {self._playlist_ctx.index}/{self._playlist_ctx.count}: "
                            f"{warning}"
                        )
                    self._emit_warning(warning)

            req_formats = info.get("requested_formats") or [info]
            self._stream_count = len(req_formats)
            self._stream_totals = [
                f.get("filesize") or f.get("filesize_approx") for f in req_formats
            ]
            self._completed_stream_bytes = []
            self._current_format_id = None
            self._current_stream_idx = 1

            first_stage = (
                Stage.DOWNLOADING if self._stream_count == 1 else Stage.DOWNLOADING_VIDEO
            )
            self._emit_state(TaskState.DOWNLOADING, first_stage)

            if use_aria2c and self._stream_rejects_aria2(info):
                self._emit_warning(
                    "Stream protocol does not support external chunked downloading; "
                    "using native downloader."
                )
                self._download_with_native_fallback(ydl_opts, info)
            else:
                try:
                    ydl.process_ie_result(info, download=True)
                except (DownloadCancelledError, DownloadPausedError):
                    raise
                except BaseException as exc:
                    classified = classify_ytdlp_exception(exc)
                    if isinstance(classified, (DownloadCancelledError, DownloadPausedError)):
                        raise classified from exc
                    if use_aria2c:
                        logger.warning(
                            "aria2c external downloader failed (%s); falling back to native yt-dlp.",
                            exc,
                        )
                        self._emit_warning(
                            "Turbo acceleration rejected by stream; falling back to native downloader."
                        )
                        self._download_with_native_fallback(ydl_opts, info)
                    else:
                        raise classified from exc

        output_path = self._resolve_output_path(info, plan.merge_output_format)
        if not output_path or not output_path.exists():
            raise DownloadError(ErrorCode.UNKNOWN, "Download finished but output file not found.")

        return output_path

    def _download_with_native_fallback(
        self, base_ydl_opts: dict[str, Any], info: dict[str, Any]
    ) -> None:
        """Run ``process_ie_result`` using native yt-dlp downloader (stripping aria2c options)."""
        self.cancel.check()
        fallback_opts = {
            k: v
            for k, v in base_ydl_opts.items()
            if k not in ("external_downloader", "external_downloader_args")
        }
        self._completed_stream_bytes = []
        self._current_format_id = None
        self._current_stream_idx = 1
        with YoutubeDL(fallback_opts) as native_ydl:
            try:
                native_ydl.process_ie_result(info, download=True)
            except BaseException as exc:
                raise classify_ytdlp_exception(exc) from exc

    def _resolve_output_path(
        self, info: dict[str, Any], merge_output_format: str | None
    ) -> Path | None:
        if self._final_path and self._final_path.exists():
            return self._final_path

        req_downloads = info.get("requested_downloads")
        if req_downloads and isinstance(req_downloads, list):
            last_dl = req_downloads[-1]
            if "filepath" in last_dl and Path(last_dl["filepath"]).exists():
                return Path(last_dl["filepath"])

        video_id = info.get("id")
        if video_id:
            pattern = f"*{glob.escape(f'[{video_id}]')}.*"
            for search_dir in dict.fromkeys((self._dest, self.request.destination)):
                if not search_dir.is_dir():
                    continue
                candidates = [
                    c
                    for c in search_dir.glob(pattern)
                    if c.is_file()
                    and not c.name.endswith(".part")
                    and not c.name.endswith(".ytdl")
                    and not c.name.endswith(".aria2")
                    and not c.name.endswith(".srt")
                ]
                for cand in candidates:
                    if merge_output_format and cand.suffix == f".{merge_output_format}":
                        return cand
                    if self.request.mode == DownloadMode.AUDIO and cand.suffix == ".mp3":
                        return cand
                if candidates:
                    return candidates[0]

        return None

    # ------------------------------------------------------------------ hooks

    def _on_progress(self, d: dict[str, Any]) -> None:
        self.cancel.check()
        status = d.get("status")

        if status == "downloading":
            info_dict = d.get("info_dict", {})
            fmt_id = info_dict.get("format_id")
            if fmt_id and fmt_id != self._current_format_id:
                if self._current_format_id is not None:
                    self._current_stream_idx += 1
                self._current_format_id = fmt_id

            vcodec = info_dict.get("vcodec", "none")
            stage = (
                Stage.DOWNLOADING
                if self._stream_count == 1
                else (
                    Stage.DOWNLOADING_VIDEO
                    if vcodec != "none"
                    else Stage.DOWNLOADING_AUDIO
                )
            )

            downloaded = d.get("downloaded_bytes") or 0
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            estimate = ("total_bytes" not in d) or (d.get("total_bytes") is None)

            frag_index = d.get("fragment_index")
            frag_count = d.get("fragment_count")
            if total is None and frag_index and frag_count:
                estimate = True

            agg_done = sum(self._completed_stream_bytes) + downloaded
            agg_total: int | None = None
            if all(t is not None for t in self._stream_totals) and self._stream_totals:
                agg_total = sum(t for t in self._stream_totals if t is not None)
            elif total is not None:
                agg_total = total

            snap = self._tracker.update_external(
                agg_done,
                agg_total,
                d.get("speed"),
                d.get("eta"),
                total_is_estimate=estimate,
                stream_index=self._current_stream_idx,
                stream_count=self._stream_count,
            )
            self._emit_progress(snap, stage)

        elif status == "finished":
            done_bytes = d.get("total_bytes") or d.get("downloaded_bytes") or 0
            self._completed_stream_bytes.append(done_bytes)
            snap = ProgressSnapshot(
                downloaded_bytes=sum(self._completed_stream_bytes),
                total_bytes=sum(self._completed_stream_bytes),
                total_is_estimate=False,
                percent=100.0 if self._current_stream_idx == self._stream_count else None,
                speed_bps=d.get("speed"),
                eta_seconds=0.0,
                stream_index=self._current_stream_idx,
                stream_count=self._stream_count,
            )
            stage = (
                Stage.DOWNLOADING
                if self._stream_count == 1
                else (
                    Stage.DOWNLOADING_VIDEO
                    if self._current_stream_idx == 1
                    else Stage.DOWNLOADING_AUDIO
                )
            )
            self._emit_progress(snap, stage, force=True)

    def _on_postprocess(self, d: dict[str, Any]) -> None:
        self.cancel.check()
        status = d.get("status")

        if status == "started":
            pp_name = d.get("postprocessor", "")
            if pp_name == "Merger":
                stage = Stage.MERGING
            elif pp_name == "ExtractAudio":
                stage = Stage.CONVERTING
            elif pp_name in ("EmbedThumbnail", "Metadata", "FFmpegMetadata"):
                stage = Stage.EMBEDDING
            else:
                stage = Stage.FINALIZING

            self._emit_state(TaskState.POSTPROCESSING, stage)

        elif status == "finished":
            info_dict = d.get("info_dict", {})
            if "filepath" in info_dict:
                fp = Path(info_dict["filepath"])
                if fp.suffix.lower() != ".srt":
                    self._final_path = fp
