"""Multi-connection segmented download engine powered by aria2c (Turbo Mode).

Spawns ``aria2c`` with 16 concurrent connections/splits, parses live stdout progress
readouts at ~10 Hz into ``ProgressSnapshot`` telemetry, and manages pause/resume
(preserving ``.aria2`` control files) and cancellation (purging partial/control files).
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
import threading
from pathlib import Path
from typing import Final

from idm.config import USER_AGENT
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
    ProgressSnapshot,
    Stage,
    TaskState,
)
from idm.utils.filenames import (
    allocate_unique_path,
    filename_from_url,
    part_path,
    sanitize_filename,
)
from idm.utils.tool_locator import ToolStatus
from idm.utils.url_tools import is_valid_http_url, normalize_url

logger = logging.getLogger(__name__)

_ANSI_RE: Final[re.Pattern[str]] = re.compile(r"\x1b\[[0-9;]*[a-zA-Z]")

_SIZE_RE: Final[re.Pattern[str]] = re.compile(
    r"^\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>[KMGTPE]?i?B)\s*$",
    re.IGNORECASE,
)

_ETA_TOKEN_RE: Final[re.Pattern[str]] = re.compile(r"(\d+)([dhms])", re.IGNORECASE)

_ARIA2_LINE_RE: Final[re.Pattern[str]] = re.compile(
    r"\[#[0-9a-fA-F]+\s+"
    r"(?P<done>\d+(?:\.\d+)?\s*[KMGTPE]?i?B)"
    r"/(?P<total>\d+(?:\.\d+)?\s*[KMGTPE]?i?B)"
    r"(?:\((?P<pct>\d+(?:\.\d+)?)%\))?"
    r"(?P<rest>[^\]]*)\]"
)

_ARIA2_DL_RE: Final[re.Pattern[str]] = re.compile(
    r"DL:(?P<speed>\d+(?:\.\d+)?\s*[KMGTPE]?i?B)(?:/s)?",
    re.IGNORECASE,
)

_ARIA2_ETA_RE: Final[re.Pattern[str]] = re.compile(
    r"ETA:(?P<eta>[0-9dhms]+)",
    re.IGNORECASE,
)

_UNIT_MULTIPLIERS: Final[dict[str, int]] = {
    "b": 1,
    "kb": 1000,
    "kib": 1024,
    "mb": 1000**2,
    "mib": 1024**2,
    "gb": 1000**3,
    "gib": 1024**3,
    "tb": 1000**4,
    "tib": 1024**4,
    "pb": 1000**5,
    "pib": 1024**5,
}


def parse_aria2_size(text: str) -> int | None:
    """Convert an aria2 size token (e.g. ``'4.5MiB'``, ``'512KiB'``, ``'1024B'``) to bytes."""
    m = _SIZE_RE.match(text)
    if not m:
        return None
    val = float(m.group("val"))
    unit = m.group("unit").lower()
    mult = _UNIT_MULTIPLIERS.get(unit)
    if mult is None:
        return None
    return int(val * mult)


def parse_aria2_eta(text: str) -> float | None:
    """Convert an aria2 ETA token (e.g. ``'2s'``, ``'1m30s'``, ``'1h2m3s'``) to seconds."""
    tokens = _ETA_TOKEN_RE.findall(text.strip())
    if not tokens:
        return None
    total_seconds = 0.0
    for amount_str, unit in tokens:
        amount = int(amount_str)
        u = unit.lower()
        if u == "d":
            total_seconds += amount * 86400
        elif u == "h":
            total_seconds += amount * 3600
        elif u == "m":
            total_seconds += amount * 60
        elif u == "s":
            total_seconds += amount
    return total_seconds


def parse_aria2_progress_line(line: str) -> ProgressSnapshot | None:
    """Parse an ``aria2c`` console readout line into a ``ProgressSnapshot``.

    Example input:
        ``[#2089b0 4.5MiB/10MiB(45%) CN:16 DL:2.5MiB ETA:2s]``
    """
    cleaned = _ANSI_RE.sub("", line)
    m = _ARIA2_LINE_RE.search(cleaned)
    if not m:
        return None

    done_bytes = parse_aria2_size(m.group("done"))
    if done_bytes is None:
        return None

    raw_total = parse_aria2_size(m.group("total"))
    total_bytes: int | None = raw_total if (raw_total is not None and raw_total > 0) else None

    pct_str = m.group("pct")
    percent: float | None = None
    if pct_str is not None:
        percent = max(0.0, min(100.0, float(pct_str)))
    elif total_bytes and total_bytes > 0:
        percent = max(0.0, min(100.0, (done_bytes / total_bytes) * 100.0))

    rest = m.group("rest") or ""

    speed_bps: float | None = None
    dl_match = _ARIA2_DL_RE.search(rest)
    if dl_match is not None:
        parsed_speed = parse_aria2_size(dl_match.group("speed"))
        if parsed_speed is not None:
            speed_bps = float(parsed_speed)

    eta_seconds: float | None = None
    eta_match = _ARIA2_ETA_RE.search(rest)
    if eta_match is not None:
        eta_seconds = parse_aria2_eta(eta_match.group("eta"))

    return ProgressSnapshot(
        downloaded_bytes=done_bytes,
        total_bytes=total_bytes,
        total_is_estimate=False,
        percent=percent,
        speed_bps=speed_bps,
        eta_seconds=eta_seconds,
        stream_index=1,
        stream_count=1,
    )


def aria2_control_path(target: Path) -> Path:
    """Return the companion ``.aria2`` control file path for ``target``."""
    return target.with_name(f"{target.name}.aria2")


class SegmentedEngine(BaseEngine):
    """Downloads direct links using ``aria2c`` 16-connection segmented acceleration."""

    def __init__(
        self,
        request: DownloadRequest,
        sink: EventSink,
        cancel: CancelToken,
        tools: ToolStatus,
        *,
        connections: int = 16,
        min_split_size: str = "1M",
        speed_limit_bps: int | None = None,
        resolved_url: str | None = None,
        resolved_filename: str | None = None,
        known_total_bytes: int | None = None,
    ) -> None:
        super().__init__(request, sink, cancel, tools)
        self._connections = max(1, min(16, connections))
        self._min_split_size = min_split_size
        self._speed_limit_bps = (
            speed_limit_bps if speed_limit_bps is not None else request.speed_limit_bps
        )
        self._resolved_url = resolved_url
        self._resolved_filename = resolved_filename
        self._known_total_bytes = known_total_bytes
        self._part_file: Path | None = None
        self._final_file: Path | None = None

    @property
    def part_file(self) -> Path | None:
        """Path to the active or paused .part file, if allocated."""
        return self._part_file

    def build_command(self, url: str, dest: Path, out_name: str) -> list[str]:
        """Construct the ``aria2c`` command-line invocation."""
        exe = str(self.tools.aria2c.path) if self.tools.aria2c.path else "aria2c"
        cmd = [
            exe,
            "-x",
            str(self._connections),
            "-s",
            str(self._connections),
            "-k",
            self._min_split_size,
            "--continue=true",
            "--file-allocation=none",
            "--auto-file-renaming=false",
            "--allow-overwrite=true",
            "--summary-interval=1",
            "--console-log-level=warn",
            "--enable-color=false",
            "--human-readable=true",
            "--retry-wait=2",
            "--max-tries=5",
            f"--user-agent={USER_AGENT}",
            f"--dir={dest}",
            f"--out={out_name}",
        ]
        if self._speed_limit_bps and self._speed_limit_bps > 0:
            cmd.append(f"--max-overall-download-limit={self._speed_limit_bps}")
        cmd.append(url)
        return cmd

    def _allocate_targets(self, dest: Path, filename: str) -> tuple[Path, Path]:
        """Return ``(final_path, part_file)`` reusing an existing paused ``.part`` if present."""
        cand_final = dest / sanitize_filename(filename)
        cand_part = part_path(cand_final)
        cand_ctrl = aria2_control_path(cand_part)
        if cand_part.is_file() and (cand_ctrl.is_file() or cand_part.stat().st_size > 0):
            return cand_final, cand_part

        final_path = allocate_unique_path(dest, filename)
        return final_path, part_path(final_path)

    def run(self) -> Path:
        raw_url = self._resolved_url or self.request.url
        url = normalize_url(raw_url)
        if not is_valid_http_url(url):
            raise DownloadError(ErrorCode.INVALID_URL, "This URL is not a valid HTTP/HTTPS link.")

        if not self.tools.can_turbo or not self.tools.aria2c.path:
            raise DownloadError(
                ErrorCode.UNKNOWN,
                "aria2c is not available for segmented downloading.",
                retryable=True,
            )

        self.cancel.check()
        dest = self.request.destination
        dest.mkdir(parents=True, exist_ok=True)

        filename = self._resolved_filename or filename_from_url(url) or "download.bin"
        final_path, part = self._allocate_targets(dest, filename)
        self._final_file = final_path
        self._part_file = part

        self._emit_metadata(MediaInfo(title=filename, filename=final_path.name))
        self._emit_state(TaskState.DOWNLOADING, Stage.DOWNLOADING)

        cmd = self.build_command(url, dest, part.name)
        creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

        proc: subprocess.Popen[str] | None = None
        last_snap: ProgressSnapshot | None = None
        stderr_lines: list[str] = []

        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=creationflags,
            )
        except OSError as exc:
            raise DownloadError(
                ErrorCode.UNKNOWN,
                f"Failed to launch aria2c: {exc}",
                retryable=True,
                cause=exc,
            ) from exc

        def _reader() -> None:
            nonlocal last_snap
            assert proc is not None and proc.stdout is not None
            try:
                for raw_line in proc.stdout:
                    line = raw_line.strip()
                    if not line:
                        continue
                    snap = parse_aria2_progress_line(line)
                    if snap is not None:
                        if snap.total_bytes is None and self._known_total_bytes:
                            pct = min(
                                100.0,
                                (snap.downloaded_bytes / self._known_total_bytes) * 100.0,
                            )
                            snap = ProgressSnapshot(
                                downloaded_bytes=snap.downloaded_bytes,
                                total_bytes=self._known_total_bytes,
                                total_is_estimate=False,
                                percent=pct,
                                speed_bps=snap.speed_bps,
                                eta_seconds=snap.eta_seconds,
                                stream_index=1,
                                stream_count=1,
                            )
                        last_snap = snap
                        self._emit_progress(snap, Stage.DOWNLOADING)
                    elif "error" in line.lower() or "exception" in line.lower():
                        stderr_lines.append(line)
            except Exception as exc:
                logger.debug("aria2c stdout reader ended: %s", exc)

        reader_thread = threading.Thread(
            target=_reader, name="idm-aria2-stdout", daemon=True
        )
        reader_thread.start()

        try:
            while proc.poll() is None:
                if self.cancel.wait(0.1):
                    self._terminate_process(proc)
                    self.cancel.check()

            reader_thread.join(timeout=1.0)
            self.cancel.check()

            rc = proc.returncode
            if rc != 0:
                detail = "; ".join(stderr_lines[-3:]) if stderr_lines else f"exit code {rc}"
                raise DownloadError(
                    ErrorCode.NETWORK,
                    f"aria2c exited with code {rc} ({detail}).",
                    detail=detail,
                    retryable=True,
                )

            if not part.is_file():
                raise DownloadError(
                    ErrorCode.INCOMPLETE_DOWNLOAD,
                    "aria2c finished but output file was not created.",
                    retryable=True,
                )

            final_size = part.stat().st_size
            total_size = self._known_total_bytes or (
                last_snap.total_bytes if last_snap and last_snap.total_bytes else final_size
            )
            done_snap = ProgressSnapshot(
                downloaded_bytes=final_size,
                total_bytes=total_size,
                total_is_estimate=False,
                percent=100.0,
                speed_bps=last_snap.speed_bps if last_snap else None,
                eta_seconds=0.0,
                stream_index=1,
                stream_count=1,
            )
            self._emit_progress(done_snap, Stage.DOWNLOADING, force=True)

            # Remove lingering .aria2 control file if any
            ctrl = aria2_control_path(part)
            if ctrl.exists():
                try:
                    ctrl.unlink()
                except OSError:
                    pass

            if final_path.exists():
                final_path = allocate_unique_path(dest, final_path.name)
            os.replace(part, final_path)
            return final_path

        except DownloadPausedError:
            self._terminate_process(proc)
            # Retain both .part and .part.aria2 on disk for seamless multi-connection resume
            self._emit_state(TaskState.PAUSED, Stage.PAUSED, "Download paused.")
            raise
        except DownloadCancelledError:
            self._terminate_process(proc)
            self._cleanup_files(part)
            raise
        except DownloadError:
            self._terminate_process(proc)
            self._cleanup_files(part)
            raise
        except Exception as exc:
            self._terminate_process(proc)
            self._cleanup_files(part)
            raise DownloadError(
                ErrorCode.UNKNOWN,
                f"Unexpected error in aria2c engine: {exc}",
                retryable=True,
                cause=exc,
            ) from exc

    @staticmethod
    def _terminate_process(proc: subprocess.Popen[str] | None) -> None:
        if proc is None or proc.poll() is not None:
            return
        try:
            proc.terminate()
            try:
                proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=1.0)
        except OSError:
            pass

    @staticmethod
    def _cleanup_files(part: Path | None) -> None:
        if part is None:
            return
        for candidate in (part, aria2_control_path(part)):
            if candidate.exists():
                try:
                    candidate.unlink()
                except OSError:
                    pass


Aria2DirectEngine = SegmentedEngine
