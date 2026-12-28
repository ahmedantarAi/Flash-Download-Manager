"""Direct HTTP/HTTPS streaming download engine with pause/resume, rate limiting, and retry support."""

from __future__ import annotations

import errno
import logging
import os
import random
import re
import shutil
from pathlib import Path

import requests
from urllib3.exceptions import ProtocolError

from idm.config import (
    BACKOFF_BASE_S,
    BACKOFF_CAP_S,
    DEFAULT_CHUNK_SIZE,
    DIRECT_MAX_RETRIES,
    HTTP_CONNECT_TIMEOUT_S,
    HTTP_READ_TIMEOUT_S,
    USER_AGENT,
)
from idm.core.cancellation import CancelToken
from idm.core.engine_base import BaseEngine, EventSink
from idm.core.errors import (
    DownloadCancelledError,
    DownloadError,
    DownloadPausedError,
    ErrorCode,
)
from idm.core.models import (
    DownloadRequest,
    MediaInfo,
    Stage,
    TaskState,
)
from idm.core.progress import BandwidthLimiter, ProgressTracker
from idm.core.segmented_engine import SegmentedEngine, aria2_control_path
from idm.utils.filenames import (
    allocate_unique_path,
    filename_from_url,
    part_path,
    resolve_direct_filename,
    sanitize_filename,
)
from idm.utils.tool_locator import ToolStatus
from idm.utils.url_tools import is_valid_http_url, normalize_url

logger = logging.getLogger(__name__)


def _parse_content_range_total(header: str) -> tuple[int, int | None] | None:
    """Parse ``Content-Range: bytes <start>-<end>/<total>`` returning ``(start, total)``."""
    m = re.match(r"bytes\s+(\d+)-\d+/(\d+|\*)", header.strip(), re.IGNORECASE)
    if not m:
        return None
    start = int(m.group(1))
    total = int(m.group(2)) if m.group(2) != "*" else None
    return start, total


def _parse_unsatisfiable_content_range(header: str) -> int | None:
    """Parse ``Content-Range: bytes */<total>`` from an HTTP 416 response."""
    m = re.match(r"bytes\s+\*/(\d+)", header.strip(), re.IGNORECASE)
    if not m:
        return None
    return int(m.group(1))


class DirectEngine(BaseEngine):
    """Downloads arbitrary direct links using chunked streaming, range resumption, and retries."""

    def __init__(
        self,
        request: DownloadRequest,
        sink: EventSink,
        cancel: CancelToken,
        tools: ToolStatus,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        connect_timeout_s: float = HTTP_CONNECT_TIMEOUT_S,
        read_timeout_s: float = HTTP_READ_TIMEOUT_S,
        max_retries: int = DIRECT_MAX_RETRIES,
        speed_limit_bps: int | None = None,
        turbo: bool | None = None,
    ) -> None:
        super().__init__(request, sink, cancel, tools)
        self._chunk_size = chunk_size
        self._connect_timeout_s = connect_timeout_s
        self._read_timeout_s = read_timeout_s
        self._max_retries = max_retries
        self._turbo = (
            turbo
            if turbo is not None
            else (request.turbo if request.turbo is not None else True)
        )

        effective_limit = (
            speed_limit_bps if speed_limit_bps is not None else request.speed_limit_bps
        )
        self._effective_limit = effective_limit
        self._limiter = BandwidthLimiter(
            effective_limit,
            sleep=self._interruptible_sleep,
        )

        self._tracker = ProgressTracker()
        self._downloaded = 0
        self._total: int | None = None
        self._part_file: Path | None = None
        self._final_file: Path | None = None

    @property
    def part_file(self) -> Path | None:
        """Path to the active or paused .part file, if allocated."""
        return self._part_file

    def _interruptible_sleep(self, delay: float) -> None:
        if self.cancel.wait(delay):
            self.cancel.check()

    def _should_use_turbo(self, accept_ranges: bool) -> bool:
        """Return True when aria2c Turbo acceleration is enabled, available, and supported."""
        return bool(self._turbo and self.tools.can_turbo and accept_ranges)

    def _find_resumable_target(self, dest: Path, url: str) -> tuple[Path, Path, int] | None:
        """Check if a paused single-stream .part file already exists on disk for this request."""
        if self._part_file and self._final_file and self._part_file.is_file():
            if not aria2_control_path(self._part_file).is_file():
                size = self._part_file.stat().st_size
                if size > 0:
                    return self._final_file, self._part_file, size

        url_name = filename_from_url(url)
        if url_name:
            cand_final = dest / sanitize_filename(url_name)
            cand_part = part_path(cand_final)
            if cand_part.is_file() and not aria2_control_path(cand_part).is_file():
                size = cand_part.stat().st_size
                if size > 0:
                    return cand_final, cand_part, size
        return None

    def run(self) -> Path:
        raw_url = self.request.url
        url = normalize_url(raw_url)
        if not is_valid_http_url(url):
            raise DownloadError(ErrorCode.INVALID_URL, "This URL is not a valid HTTP/HTTPS link.")

        self.cancel.check()
        self._emit_state(TaskState.RESOLVING, Stage.RESOLVING)

        session = requests.Session()
        session.headers.update(
            {
                "User-Agent": USER_AGENT,
                "Accept": "*/*",
                "Accept-Encoding": "identity",
            }
        )

        resp: requests.Response | None = None
        part: Path | None = None
        final_path: Path | None = None
        final_url: str = url
        accept_ranges = False
        validator: str | None = None
        resuming = False

        try:
            dest = self.request.destination
            dest.mkdir(parents=True, exist_ok=True)

            # Check if we are resuming an existing .part file from a previous pause
            resumable = self._find_resumable_target(dest, url)
            initial_existing_bytes = 0
            if resumable is not None:
                final_path, part, initial_existing_bytes = resumable
                self._final_file = final_path
                self._part_file = part

            for attempt in range(self._max_retries + 1):
                try:
                    if resp is None:
                        req_headers: dict[str, str] = {}
                        if part is not None and part.is_file():
                            initial_existing_bytes = part.stat().st_size
                            if initial_existing_bytes > 0:
                                req_headers["Range"] = f"bytes={initial_existing_bytes}-"

                        try:
                            resp = session.get(
                                final_url,
                                stream=True,
                                headers=req_headers or None,
                                timeout=(self._connect_timeout_s, self._read_timeout_s),
                                allow_redirects=True,
                            )
                        except (requests.exceptions.Timeout, TimeoutError) as exc:
                            raise DownloadError(
                                ErrorCode.TIMEOUT,
                                "Connection timed out during initial request.",
                                retryable=True,
                                cause=exc,
                            ) from exc
                        except requests.exceptions.RequestException as exc:
                            is_timeout = (
                                "timeout" in str(exc).lower() or "timed out" in str(exc).lower()
                            )
                            code = ErrorCode.TIMEOUT if is_timeout else ErrorCode.NETWORK
                            raise DownloadError(
                                code, "Network connection error.", retryable=True, cause=exc
                            ) from exc

                    if self._total is None and (
                        final_path is None or part is None or attempt == 0
                    ):
                        # Handle 416 Range Not Satisfiable when resuming from a .part file
                        if resp.status_code == 416 and part is not None and final_path is not None:
                            unsat_total = _parse_unsatisfiable_content_range(
                                resp.headers.get("Content-Range", "")
                            )
                            resp.close()
                            resp = None
                            if unsat_total is not None and initial_existing_bytes == unsat_total:
                                self._total = unsat_total
                                self._downloaded = initial_existing_bytes
                                self._tracker.reset(initial_existing_bytes)
                                self._emit_metadata(
                                    MediaInfo(title=final_path.name, filename=final_path.name)
                                )
                                self._emit_state(TaskState.DOWNLOADING, Stage.DOWNLOADING)
                                final_snap = self._tracker.update(self._downloaded, self._total)
                                self._emit_progress(final_snap, Stage.DOWNLOADING, force=True)
                                break

                            # Stale or oversized .part file; truncate and restart from byte 0
                            try:
                                part.write_bytes(b"")
                            except OSError:
                                pass
                            initial_existing_bytes = 0
                            self._downloaded = 0
                            self._total = None
                            resuming = False
                            resp = session.get(
                                final_url,
                                stream=True,
                                timeout=(self._connect_timeout_s, self._read_timeout_s),
                                allow_redirects=True,
                            )

                        # Handle 206 Partial Content when resuming from a .part file
                        if resp.status_code == 206 and part is not None and final_path is not None:
                            cr_info = _parse_content_range_total(
                                resp.headers.get("Content-Range", "")
                            )
                            if cr_info and cr_info[0] == initial_existing_bytes:
                                self._total = cr_info[1]
                                self._downloaded = initial_existing_bytes
                                self._tracker.reset(initial_existing_bytes)
                                accept_ranges = True
                                validator = resp.headers.get("ETag") or resp.headers.get(
                                    "Last-Modified"
                                )
                                resuming = True
                                self._emit_metadata(
                                    MediaInfo(title=final_path.name, filename=final_path.name)
                                )
                                self._emit_state(TaskState.DOWNLOADING, Stage.DOWNLOADING)
                            else:
                                # Mismatched range; restart cleanly
                                resp.close()
                                resp = session.get(
                                    final_url,
                                    stream=True,
                                    timeout=(self._connect_timeout_s, self._read_timeout_s),
                                    allow_redirects=True,
                                )

                        if not resuming:
                            self._check_http_status(resp)
                            final_url = resp.url
                            filename = resolve_direct_filename(final_url, resp.headers)

                            # Check if resolved filename has an existing .part file to resume
                            cand_final = dest / filename
                            cand_part = part_path(cand_final)
                            cl_header = resp.headers.get("Content-Length")
                            c_encoding = resp.headers.get("Content-Encoding", "").lower()
                            if (
                                cl_header
                                and cl_header.isdigit()
                                and c_encoding in ("", "identity")
                            ):
                                self._total = int(cl_header)
                            else:
                                self._total = None

                            accept_ranges = (
                                resp.headers.get("Accept-Ranges", "").lower() == "bytes"
                            )
                            validator = resp.headers.get("ETag") or resp.headers.get(
                                "Last-Modified"
                            )

                            if self._total is not None:
                                try:
                                    free_space = shutil.disk_usage(dest).free
                                    if free_space < self._total + (50 * 1024 * 1024):
                                        raise DownloadError(
                                            ErrorCode.DISK_FULL,
                                            "Not enough disk space to complete this download.",
                                            retryable=False,
                                        )
                                except OSError:
                                    pass

                            content_type = resp.headers.get("Content-Type", "").lower()
                            if content_type.startswith("text/html"):
                                msg = (
                                    "Server returned a web page instead of a file — "
                                    "the link may have expired."
                                )
                                self._emit_warning(msg)

                            # Delegate to SegmentedEngine when Turbo is active and ranges supported
                            if self._should_use_turbo(accept_ranges):
                                resp.close()
                                resp = None
                                seg_engine = SegmentedEngine(
                                    self.request,
                                    self._sink,
                                    self.cancel,
                                    self.tools,
                                    speed_limit_bps=self._effective_limit,
                                    resolved_url=final_url,
                                    resolved_filename=filename,
                                    known_total_bytes=self._total,
                                )
                                try:
                                    result_path = seg_engine.run()
                                    self._part_file = seg_engine.part_file
                                    self._final_file = result_path
                                    return result_path
                                except (DownloadCancelledError, DownloadPausedError):
                                    self._part_file = seg_engine.part_file
                                    raise
                                except DownloadError as seg_err:
                                    logger.warning(
                                        "aria2c turbo engine failed (%s); "
                                        "falling back to Python DirectEngine.",
                                        seg_err,
                                    )
                                    self._emit_warning(
                                        "Turbo acceleration failed; falling back to standard downloader."
                                    )
                                    resp = session.get(
                                        final_url,
                                        stream=True,
                                        timeout=(self._connect_timeout_s, self._read_timeout_s),
                                        allow_redirects=True,
                                    )
                                    self._check_http_status(resp)

                            # If a stale .aria2 control file exists but we are running single-stream, clean it
                            if aria2_control_path(cand_part).is_file():
                                for stale in (cand_part, aria2_control_path(cand_part)):
                                    try:
                                        stale.unlink()
                                    except OSError:
                                        pass

                            if (
                                cand_part.is_file()
                                and cand_part.stat().st_size > 0
                                and accept_ranges
                            ):
                                final_path = cand_final
                                part = cand_part
                                self._final_file = final_path
                                self._part_file = part
                                resp.close()
                                resp, resuming = self._reconnect(
                                    session, final_url, part, accept_ranges, validator
                                )
                            else:
                                if final_path is None or part is None:
                                    final_path = allocate_unique_path(dest, filename)
                                    part = part_path(final_path)
                                    self._final_file = final_path
                                    self._part_file = part
                                self._downloaded = 0
                                self._tracker.reset(0)

                            self._emit_metadata(
                                MediaInfo(title=filename, filename=final_path.name)
                            )

                            self._emit_state(TaskState.DOWNLOADING, Stage.DOWNLOADING)

                    assert part is not None
                    if resp is None:
                        final_snap = self._tracker.update(self._downloaded, self._total)
                        self._emit_progress(final_snap, Stage.DOWNLOADING, force=True)
                        break

                    self._stream_to_part(resp, part, mode="ab" if resuming else "wb")

                    # Check integrity if Content-Length was known
                    if self._total is not None and part.stat().st_size != self._total:
                        raise DownloadError(
                            ErrorCode.INCOMPLETE_DOWNLOAD,
                            f"Downloaded file size ({part.stat().st_size}) mismatch with {self._total}.",
                            retryable=True,
                        )
                    break

                except (DownloadCancelledError, DownloadPausedError):
                    raise
                except DownloadError as err:
                    if not err.retryable or attempt >= self._max_retries:
                        raise
                    self._handle_retry_wait(attempt)
                    if resp:
                        resp.close()
                    resp, resuming = self._reconnect(
                        session, final_url, part, accept_ranges, validator
                    )
                    if resp is None:
                        final_snap = self._tracker.update(self._downloaded, self._total)
                        self._emit_progress(final_snap, Stage.DOWNLOADING, force=True)
                        break
                except (
                    requests.exceptions.RequestException,
                    ProtocolError,
                    OSError,
                ) as exc:
                    if isinstance(exc, OSError):
                        if exc.errno == errno.ENOSPC or getattr(exc, "winerror", None) == 112:
                            raise DownloadError(
                                ErrorCode.DISK_FULL,
                                "Not enough disk space.",
                                retryable=False,
                                cause=exc,
                            ) from exc
                        if isinstance(exc, PermissionError):
                            raise DownloadError(
                                ErrorCode.PERMISSION_DENIED,
                                "Cannot write to destination folder.",
                                retryable=False,
                                cause=exc,
                            ) from exc

                    is_timeout = (
                        isinstance(exc, (requests.exceptions.Timeout, TimeoutError))
                        or "timeout" in str(exc).lower()
                        or "timed out" in str(exc).lower()
                    )
                    if attempt >= self._max_retries:
                        code = ErrorCode.TIMEOUT if is_timeout else ErrorCode.NETWORK
                        raise DownloadError(
                            code,
                            f"Network error after {self._max_retries} retries: {exc}",
                            retryable=False,
                            cause=exc,
                        ) from exc

                    self._handle_retry_wait(attempt)
                    if resp:
                        resp.close()
                    resp, resuming = self._reconnect(
                        session, final_url, part, accept_ranges, validator
                    )
                    if resp is None:
                        final_snap = self._tracker.update(self._downloaded, self._total)
                        self._emit_progress(final_snap, Stage.DOWNLOADING, force=True)
                        break

            assert part is not None
            assert final_path is not None
            if final_path.exists():
                final_path = allocate_unique_path(dest, final_path.name)
            os.replace(part, final_path)
            return final_path

        except DownloadPausedError:
            # Retain .part file on disk so resume can continue from existing bytes
            self._emit_state(TaskState.PAUSED, Stage.PAUSED, "Download paused.")
            raise
        except (DownloadCancelledError, DownloadError):
            if part and part.exists():
                try:
                    part.unlink()
                except Exception:
                    pass
            raise
        except Exception as exc:
            if part and part.exists():
                try:
                    part.unlink()
                except Exception:
                    pass
            raise DownloadError(
                ErrorCode.UNKNOWN, f"Unexpected error during download: {exc}", cause=exc
            ) from exc
        finally:
            if resp:
                resp.close()
            session.close()

    def _check_http_status(self, resp: requests.Response) -> None:
        status = resp.status_code
        if 200 <= status < 300:
            return
        if status in (408, 429) or 500 <= status < 600:
            raise DownloadError(
                ErrorCode.HTTP_SERVER_ERROR,
                f"Server error (HTTP {status}): {resp.reason}",
                retryable=True,
            )
        if 400 <= status < 500:
            raise DownloadError(
                ErrorCode.HTTP_CLIENT_ERROR,
                f"HTTP Error {status}: {resp.reason}",
                retryable=False,
            )
        raise DownloadError(
            ErrorCode.UNKNOWN,
            f"Unexpected HTTP status {status}: {resp.reason}",
            retryable=False,
        )

    def _stream_to_part(self, resp: requests.Response, part: Path, mode: str) -> None:
        read_size = self._chunk_size
        if self._limiter.rate_limit_bps:
            read_size = min(read_size, max(16 * 1024, self._limiter.rate_limit_bps // 4))
        self._limiter.reset()

        with open(part, mode) as fh:
            for chunk in resp.iter_content(chunk_size=read_size):
                self.cancel.check()
                if not chunk:
                    continue
                fh.write(chunk)
                self._downloaded += len(chunk)
                self._limiter.throttle(len(chunk))
                snap = self._tracker.update(self._downloaded, self._total)
                self._emit_progress(snap, Stage.DOWNLOADING)
                self.cancel.check()

            fh.flush()
            # Final forced emit at 100%
            final_snap = self._tracker.update(self._downloaded, self._total)
            self._emit_progress(final_snap, Stage.DOWNLOADING, force=True)

    def _handle_retry_wait(self, attempt: int) -> None:
        self._emit_state(
            TaskState.DOWNLOADING,
            Stage.RETRYING,
            f"Connection lost — retrying ({attempt + 1}/{self._max_retries})…",
        )
        backoff = min(BACKOFF_CAP_S, BACKOFF_BASE_S * (2**attempt)) + random.uniform(0, 0.5)
        if self.cancel.wait(backoff):
            self.cancel.check()

    def _reconnect(
        self,
        session: requests.Session,
        url: str,
        part: Path | None,
        accept_ranges: bool,
        validator: str | None,
    ) -> tuple[requests.Response | None, bool]:
        have = part.stat().st_size if (part and part.exists()) else 0
        if accept_ranges and have > 0 and self._total is not None:
            headers = {"Range": f"bytes={have}-"}
            if validator:
                headers["If-Range"] = validator
            resp = session.get(
                url,
                stream=True,
                headers=headers,
                timeout=(self._connect_timeout_s, self._read_timeout_s),
            )
            if resp.status_code == 206:
                cr = resp.headers.get("Content-Range", "")
                m = re.match(r"bytes\s+(\d+)-", cr)
                if m and int(m.group(1)) == have:
                    self._downloaded = have
                    self._tracker.reset(have)
                    return resp, True

            if resp.status_code == 416:
                unsat_total = _parse_unsatisfiable_content_range(
                    resp.headers.get("Content-Range", "")
                )
                resp.close()
                expected_total = unsat_total if unsat_total is not None else self._total
                if expected_total is not None and have == expected_total:
                    self._total = expected_total
                    self._downloaded = have
                    self._tracker.reset(have)
                    return None, True

                # Oversized/stale .part file or changed remote size; restart from byte 0
                if part and part.exists():
                    try:
                        part.write_bytes(b"")
                    except OSError:
                        pass
                resp = session.get(
                    url,
                    stream=True,
                    timeout=(self._connect_timeout_s, self._read_timeout_s),
                )
                self._check_http_status(resp)
                self._downloaded = 0
                self._tracker.reset(0)
                return resp, False

            # If server ignored range (200) or mismatch, restart from beginning
            self._check_http_status(resp)
            self._downloaded = 0
            self._tracker.reset(0)
            return resp, False

        # Restart from scratch
        resp = session.get(
            url,
            stream=True,
            timeout=(self._connect_timeout_s, self._read_timeout_s),
        )
        self._check_http_status(resp)
        self._downloaded = 0
        self._tracker.reset(0)
        return resp, False
