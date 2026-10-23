"""Unit and mock tests for aria2c SegmentedEngine and DirectEngine Turbo fallback."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from idm.core.cancellation import CancelToken
from idm.core.direct_engine import DirectEngine
from idm.core.errors import DownloadCancelledError, DownloadPausedError
from idm.core.models import (
    DownloadEvent,
    DownloadMode,
    DownloadRequest,
    EventKind,
    TaskState,
)
from idm.core.segmented_engine import (
    SegmentedEngine,
    aria2_control_path,
    parse_aria2_eta,
    parse_aria2_progress_line,
    parse_aria2_size,
)
from idm.utils.settings_store import Settings, SettingsStore
from idm.utils.tool_locator import ToolInfo, ToolStatus

DUMMY_INFO = ToolInfo("dummy", None, None, None)
ARIA2_INFO = ToolInfo("aria2c", Path("C:/aria2/aria2c.exe"), "1.37.0", None)
TURBO_TOOLS = ToolStatus(DUMMY_INFO, DUMMY_INFO, DUMMY_INFO, aria2c=ARIA2_INFO)
NO_TURBO_TOOLS = ToolStatus(DUMMY_INFO, DUMMY_INFO, DUMMY_INFO)


def test_parse_aria2_size_and_eta() -> None:
    assert parse_aria2_size("1024B") == 1024
    assert parse_aria2_size("512KiB") == 512 * 1024
    assert parse_aria2_size("4.5MiB") == int(4.5 * 1024 * 1024)
    assert parse_aria2_size("1.0GiB") == 1024**3
    assert parse_aria2_size("invalid") is None

    assert parse_aria2_eta("2s") == 2.0
    assert parse_aria2_eta("1m30s") == 90.0
    assert parse_aria2_eta("1h2m3s") == 3723.0
    assert parse_aria2_eta("none") is None


def test_parse_aria2_progress_line() -> None:
    line = "[#2089b0 4.5MiB/10MiB(45%) CN:16 DL:2.5MiB ETA:2s]"
    snap = parse_aria2_progress_line(line)
    assert snap is not None
    assert snap.downloaded_bytes == int(4.5 * 1024 * 1024)
    assert snap.total_bytes == 10 * 1024 * 1024
    assert snap.percent == 45.0
    assert snap.speed_bps == float(int(2.5 * 1024 * 1024))
    assert snap.eta_seconds == 2.0

    # Line without ETA or known total
    line_no_eta = "[#a1b2c3 512KiB/0B CN:8 DL:128KiB]"
    snap2 = parse_aria2_progress_line(line_no_eta)
    assert snap2 is not None
    assert snap2.downloaded_bytes == 512 * 1024
    assert snap2.total_bytes is None
    assert snap2.percent is None
    assert snap2.speed_bps == float(128 * 1024)
    assert snap2.eta_seconds is None

    assert parse_aria2_progress_line("regular console notice") is None


def test_segmented_engine_build_command(tmp_path: Path) -> None:
    req = DownloadRequest(
        url="https://example.com/archive.zip",
        destination=tmp_path,
        mode=DownloadMode.DIRECT,
        speed_limit_bps=2 * 1024 * 1024,
    )
    engine = SegmentedEngine(req, lambda _e: None, CancelToken(), TURBO_TOOLS)
    cmd = engine.build_command(req.url, tmp_path, "archive.zip.part")

    assert "-x" in cmd and "16" in cmd
    assert "-s" in cmd
    assert "-k" in cmd and "1M" in cmd
    assert "--continue=true" in cmd
    assert f"--dir={tmp_path}" in cmd
    assert "--out=archive.zip.part" in cmd
    assert f"--max-overall-download-limit={2 * 1024 * 1024}" in cmd
    assert cmd[-1] == req.url


def test_segmented_engine_run_success(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    events: list[DownloadEvent] = []
    req = DownloadRequest(
        url="https://example.com/archive.zip",
        destination=tmp_path,
        mode=DownloadMode.DIRECT,
    )
    engine = SegmentedEngine(
        req,
        events.append,
        CancelToken(),
        TURBO_TOOLS,
        resolved_filename="archive.zip",
        known_total_bytes=10 * 1024 * 1024,
    )

    class FakePopen:
        def __init__(self, cmd: list[str], **_kwargs: Any) -> None:
            self.cmd = cmd
            part_file = tmp_path / "archive.zip.part"
            part_file.write_bytes(b"x" * 1024)
            self.stdout = io.StringIO(
                "[#2089b0 4.5MiB/10MiB(45%) CN:16 DL:2.5MiB ETA:2s]\n"
                "[#2089b0 10MiB/10MiB(100%) CN:1 DL:5.0MiB ETA:0s]\n"
            )
            self.returncode = 0

        def poll(self) -> int | None:
            return 0

        def terminate(self) -> None:
            pass

        def wait(self, timeout: float | None = None) -> int:
            return 0

    monkeypatch.setattr("subprocess.Popen", FakePopen)

    out_path = engine.run()
    assert out_path == tmp_path / "archive.zip"
    assert out_path.is_file()
    assert not (tmp_path / "archive.zip.part").exists()

    prog_events = [e.progress for e in events if e.kind == EventKind.PROGRESS and e.progress]
    assert len(prog_events) >= 1
    assert prog_events[-1].percent == 100.0


def test_segmented_engine_pause_preserves_aria2_control_and_cancel_purges(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    events: list[DownloadEvent] = []
    req = DownloadRequest(
        url="https://example.com/big.iso",
        destination=tmp_path,
        mode=DownloadMode.DIRECT,
    )
    cancel_token = CancelToken()
    engine = SegmentedEngine(
        req,
        events.append,
        cancel_token,
        TURBO_TOOLS,
        resolved_filename="big.iso",
    )

    part_file = tmp_path / "big.iso.part"
    ctrl_file = aria2_control_path(part_file)

    class PausingPopen:
        def __init__(self, _cmd: list[str], **_kwargs: Any) -> None:
            part_file.write_bytes(b"partial_segment")
            ctrl_file.write_bytes(b"aria2_control_state")
            self.stdout = io.StringIO("[#2089b0 1.0MiB/10MiB(10%) CN:16 DL:2.5MiB ETA:4s]\n")
            self.returncode = 0
            self._terminated = False
            cancel_token.pause()

        def poll(self) -> int | None:
            return 0 if self._terminated else None

        def terminate(self) -> None:
            self._terminated = True

        def wait(self, timeout: float | None = None) -> int:
            return 0

    monkeypatch.setattr("subprocess.Popen", PausingPopen)

    with pytest.raises(DownloadPausedError):
        engine.run()

    # Both .part and .part.aria2 must be preserved on pause!
    assert part_file.is_file()
    assert ctrl_file.is_file()
    assert any(e.state == TaskState.PAUSED for e in events if e.kind == EventKind.STATE)

    # Now test explicit cancel: both .part and .part.aria2 must be deleted
    cancel_token2 = CancelToken()
    engine_cancel = SegmentedEngine(
        req,
        events.append,
        cancel_token2,
        TURBO_TOOLS,
        resolved_filename="big.iso",
    )

    class CancellingPopen(PausingPopen):
        def __init__(self, cmd: list[str], **kwargs: Any) -> None:
            super().__init__(cmd, **kwargs)
            cancel_token2.cancel()

    monkeypatch.setattr("subprocess.Popen", CancellingPopen)

    with pytest.raises(DownloadCancelledError):
        engine_cancel.run()

    assert not part_file.exists()
    assert not ctrl_file.exists()


def test_direct_engine_turbo_fallback_to_native_on_aria2_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    events: list[DownloadEvent] = []
    req = DownloadRequest(
        url="https://example.com/fallback.bin",
        destination=tmp_path,
        mode=DownloadMode.DIRECT,
        turbo=True,
    )

    # Mock requests.Session to return Accept-Ranges: bytes and payload
    payload = b"hello_fallback_world"
    mock_session = MagicMock()

    def fake_get(*_args: Any, **_kwargs: Any) -> MagicMock:
        resp = MagicMock()
        resp.status_code = 200
        resp.url = req.url
        resp.headers = {
            "Content-Length": str(len(payload)),
            "Accept-Ranges": "bytes",
            "Content-Type": "application/octet-stream",
        }
        resp.iter_content = lambda chunk_size=1024: [payload]
        return resp

    mock_session.get.side_effect = fake_get
    monkeypatch.setattr("requests.Session", lambda: mock_session)

    # Make aria2c subprocess fail with non-zero exit code
    class FailingPopen:
        def __init__(self, _cmd: list[str], **_kwargs: Any) -> None:
            self.stdout = io.StringIO("Exception: aria2c error\n")
            self.returncode = 1

        def poll(self) -> int | None:
            return 1

        def terminate(self) -> None:
            pass

        def wait(self, timeout: float | None = None) -> int:
            return 1

    monkeypatch.setattr("subprocess.Popen", FailingPopen)

    engine = DirectEngine(req, events.append, CancelToken(), TURBO_TOOLS, turbo=True)
    out_file = engine.run()

    assert out_file.is_file()
    assert out_file.read_bytes() == payload
    warnings = [e.message or "" for e in events if e.kind == EventKind.WARNING]
    assert any("falling back to standard downloader" in w.lower() for w in warnings)


def test_settings_store_persists_turbo_enabled(tmp_path: Path) -> None:
    store = SettingsStore(path=tmp_path / "settings.json")
    s = Settings(turbo_enabled=False, aria2c_path="C:/tools/aria2c.exe")
    store.save(s)

    loaded = store.load()
    assert loaded.turbo_enabled is False
    assert loaded.aria2c_path == "C:/tools/aria2c.exe"
