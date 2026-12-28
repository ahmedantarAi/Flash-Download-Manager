"""Integration tests for DirectEngine against local HTTP server."""

import hashlib
import tracemalloc
from pathlib import Path

import pytest

from idm.core.cancellation import CancelToken
from idm.core.direct_engine import DirectEngine
from idm.core.errors import (
    DownloadCancelledError,
    DownloadError,
    DownloadPausedError,
    ErrorCode,
)
from idm.core.models import (
    DownloadEvent,
    DownloadMode,
    DownloadRequest,
    EventKind,
    Stage,
    TaskState,
)
from idm.utils.tool_locator import ToolInfo, ToolStatus
from tests.integration.local_http_server import (
    TEST_PAYLOAD,
    LocalHttpServer,
)

DUMMY_INFO = ToolInfo("dummy", None, None, None)
DUMMY_TOOLS = ToolStatus(DUMMY_INFO, DUMMY_INFO, DUMMY_INFO)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def test_direct_download_full_file(local_server: LocalHttpServer, tmp_path: Path) -> None:
    events: list[DownloadEvent] = []
    req = DownloadRequest(
        url=f"{local_server.base_url}/file.bin",
        destination=tmp_path,
        mode=DownloadMode.DIRECT,
    )
    cancel = CancelToken()
    engine = DirectEngine(req, events.append, cancel, DUMMY_TOOLS, chunk_size=1024 * 1024)

    out_file = engine.run()
    assert out_file.is_file()
    assert _sha256(out_file.read_bytes()) == _sha256(TEST_PAYLOAD)

    # Verify event sequence: RESOLVING -> METADATA -> DOWNLOADING -> PROGRESS
    kinds = [e.kind for e in events]
    assert EventKind.METADATA in kinds
    assert EventKind.PROGRESS in kinds

    states = [e.state for e in events if e.kind == EventKind.STATE]
    assert TaskState.RESOLVING in states
    assert TaskState.DOWNLOADING in states


def test_direct_download_no_content_length(local_server: LocalHttpServer, tmp_path: Path) -> None:
    events: list[DownloadEvent] = []
    req = DownloadRequest(
        url=f"{local_server.base_url}/nolength",
        destination=tmp_path,
        mode=DownloadMode.DIRECT,
    )
    cancel = CancelToken()
    engine = DirectEngine(req, events.append, cancel, DUMMY_TOOLS)

    out_file = engine.run()
    assert out_file.is_file()
    assert _sha256(out_file.read_bytes()) == _sha256(TEST_PAYLOAD)

    # Check that all PROGRESS events had percent=None
    prog_events = [e for e in events if e.kind == EventKind.PROGRESS and e.progress]
    assert len(prog_events) > 0
    for p in prog_events:
        assert p.progress is not None
        assert p.progress.percent is None


def test_direct_download_resume_after_drop(local_server: LocalHttpServer, tmp_path: Path) -> None:
    events: list[DownloadEvent] = []
    local_server.server.drop_count = 0  # will drop first request at 3 MiB
    req = DownloadRequest(
        url=f"{local_server.base_url}/drop",
        destination=tmp_path,
        mode=DownloadMode.DIRECT,
    )
    cancel = CancelToken()
    engine = DirectEngine(req, events.append, cancel, DUMMY_TOOLS, chunk_size=512 * 1024)

    out_file = engine.run()
    assert out_file.is_file()
    assert _sha256(out_file.read_bytes()) == _sha256(TEST_PAYLOAD)

    # Check for at least one RETRYING stage
    stages = [e.stage for e in events if e.stage]
    assert Stage.RETRYING in stages


def test_direct_download_content_disposition(local_server: LocalHttpServer, tmp_path: Path) -> None:
    events: list[DownloadEvent] = []
    req = DownloadRequest(
        url=f"{local_server.base_url}/cd",
        destination=tmp_path,
        mode=DownloadMode.DIRECT,
    )
    cancel = CancelToken()
    engine = DirectEngine(req, events.append, cancel, DUMMY_TOOLS)

    out_file = engine.run()
    assert out_file.name == "résumé.pdf"


def test_direct_download_404(local_server: LocalHttpServer, tmp_path: Path) -> None:
    events: list[DownloadEvent] = []
    req = DownloadRequest(
        url=f"{local_server.base_url}/404",
        destination=tmp_path,
        mode=DownloadMode.DIRECT,
    )
    cancel = CancelToken()
    engine = DirectEngine(req, events.append, cancel, DUMMY_TOOLS, max_retries=1)

    with pytest.raises(DownloadError) as exc_info:
        engine.run()

    assert exc_info.value.code == ErrorCode.HTTP_CLIENT_ERROR
    # No .part files left
    parts = list(tmp_path.glob("*.part"))
    assert len(parts) == 0


def test_direct_download_500_then_ok(local_server: LocalHttpServer, tmp_path: Path) -> None:
    events: list[DownloadEvent] = []
    local_server.server.fail_500_count = 0
    req = DownloadRequest(
        url=f"{local_server.base_url}/500-then-ok",
        destination=tmp_path,
        mode=DownloadMode.DIRECT,
    )
    cancel = CancelToken()
    engine = DirectEngine(req, events.append, cancel, DUMMY_TOOLS, max_retries=2)

    out_file = engine.run()
    assert out_file.is_file()
    assert _sha256(out_file.read_bytes()) == _sha256(TEST_PAYLOAD)


def test_direct_download_timeout(local_server: LocalHttpServer, tmp_path: Path) -> None:
    events: list[DownloadEvent] = []
    req = DownloadRequest(
        url=f"{local_server.base_url}/slow",
        destination=tmp_path,
        mode=DownloadMode.DIRECT,
    )
    cancel = CancelToken()
    engine = DirectEngine(
        req,
        events.append,
        cancel,
        DUMMY_TOOLS,
        read_timeout_s=0.5,
        max_retries=1,
    )

    with pytest.raises(DownloadError) as exc_info:
        engine.run()

    assert exc_info.value.code == ErrorCode.TIMEOUT


def test_direct_download_cancellation(local_server: LocalHttpServer, tmp_path: Path) -> None:
    events: list[DownloadEvent] = []
    req = DownloadRequest(
        url=f"{local_server.base_url}/file.bin",
        destination=tmp_path,
        mode=DownloadMode.DIRECT,
    )
    cancel = CancelToken()

    def cancel_on_progress(evt: DownloadEvent) -> None:
        events.append(evt)
        if evt.kind is EventKind.PROGRESS:
            cancel.cancel()

    engine = DirectEngine(req, cancel_on_progress, cancel, DUMMY_TOOLS, chunk_size=256 * 1024)

    with pytest.raises(DownloadCancelledError):
        engine.run()

    # Verify no .part file remains
    parts = list(tmp_path.glob("*.part"))
    assert len(parts) == 0


def test_direct_download_memory_overhead(local_server: LocalHttpServer, tmp_path: Path) -> None:
    tracemalloc.start()
    events: list[DownloadEvent] = []
    req = DownloadRequest(
        url=f"{local_server.base_url}/file.bin",
        destination=tmp_path,
        mode=DownloadMode.DIRECT,
    )
    cancel = CancelToken()
    chunk_size = 1024 * 1024
    engine = DirectEngine(req, events.append, cancel, DUMMY_TOOLS, chunk_size=chunk_size)

    engine.run()
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    # Peak memory growth during 8 MiB streaming download should stay < 20 MiB
    assert peak < (20 * 1024 * 1024)


def test_direct_download_pause_and_resume(
    local_server: LocalHttpServer, tmp_path: Path
) -> None:
    events: list[DownloadEvent] = []
    req = DownloadRequest(
        url=f"{local_server.base_url}/file.bin",
        destination=tmp_path,
        mode=DownloadMode.DIRECT,
    )
    token = CancelToken()

    def pause_after_first_chunk(evt: DownloadEvent) -> None:
        events.append(evt)
        if evt.kind is EventKind.PROGRESS:
            token.pause()

    engine1 = DirectEngine(req, pause_after_first_chunk, token, DUMMY_TOOLS, chunk_size=512 * 1024)

    with pytest.raises(DownloadPausedError):
        engine1.run()

    # Verify .part file was retained on disk with partial bytes and PAUSED state was emitted
    parts = list(tmp_path.glob("*.part"))
    assert len(parts) == 1
    partial_size = parts[0].stat().st_size
    assert 0 < partial_size < len(TEST_PAYLOAD)
    assert any(e.state == TaskState.PAUSED for e in events if e.kind == EventKind.STATE)

    # Now resume with a fresh/resumed token; DirectEngine inspects .part and sends Range header
    token.resume()
    resume_events: list[DownloadEvent] = []
    engine2 = DirectEngine(req, resume_events.append, token, DUMMY_TOOLS, chunk_size=1024 * 1024)
    out_file = engine2.run()

    assert out_file.is_file()
    assert not parts[0].exists()
    assert _sha256(out_file.read_bytes()) == _sha256(TEST_PAYLOAD)


def test_direct_download_resume_http_416_already_complete(
    local_server: LocalHttpServer, tmp_path: Path
) -> None:
    """Resuming when .part already has all bytes gets HTTP 416 and finalizes without corruption."""
    part_file = tmp_path / "archive.bin.part"
    part_file.write_bytes(TEST_PAYLOAD)

    events: list[DownloadEvent] = []
    req = DownloadRequest(
        url=f"{local_server.base_url}/archive.bin",
        destination=tmp_path,
        mode=DownloadMode.DIRECT,
    )
    engine = DirectEngine(req, events.append, CancelToken(), DUMMY_TOOLS, chunk_size=1024 * 1024)
    out_file = engine.run()

    assert out_file.is_file()
    assert out_file.name == "archive.bin"
    assert not part_file.exists()
    assert out_file.stat().st_size == len(TEST_PAYLOAD)
    assert _sha256(out_file.read_bytes()) == _sha256(TEST_PAYLOAD)


def test_direct_download_resume_http_416_oversized_part_restarts(
    local_server: LocalHttpServer, tmp_path: Path
) -> None:
    """Resuming an oversized/stale .part (> total) gets HTTP 416, truncates, and restarts from 0."""
    part_file = tmp_path / "archive.bin.part"
    part_file.write_bytes(TEST_PAYLOAD + b"stale-extra-bytes")

    events: list[DownloadEvent] = []
    req = DownloadRequest(
        url=f"{local_server.base_url}/archive.bin",
        destination=tmp_path,
        mode=DownloadMode.DIRECT,
    )
    engine = DirectEngine(req, events.append, CancelToken(), DUMMY_TOOLS, chunk_size=1024 * 1024)
    out_file = engine.run()

    assert out_file.is_file()
    assert out_file.name == "archive.bin"
    assert not part_file.exists()
    assert _sha256(out_file.read_bytes()) == _sha256(TEST_PAYLOAD)


def test_direct_download_reconnect_http_416_complete_does_not_append_error_body(
    local_server: LocalHttpServer, tmp_path: Path
) -> None:
    """_reconnect() receiving HTTP 416 when have == total returns (None, True) without corrupting .part."""
    import requests as req_lib

    part_file = tmp_path / "file.bin.part"
    part_file.write_bytes(TEST_PAYLOAD)

    req = DownloadRequest(
        url=f"{local_server.base_url}/file.bin",
        destination=tmp_path,
        mode=DownloadMode.DIRECT,
    )
    engine = DirectEngine(req, lambda _e: None, CancelToken(), DUMMY_TOOLS)
    engine._total = len(TEST_PAYLOAD)

    with req_lib.Session() as session:
        resp, resuming = engine._reconnect(
            session,
            f"{local_server.base_url}/file.bin",
            part_file,
            accept_ranges=True,
            validator=None,
        )

    assert resp is None
    assert resuming is True
    assert part_file.stat().st_size == len(TEST_PAYLOAD)
