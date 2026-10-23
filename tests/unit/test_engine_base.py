"""Unit tests for BaseEngine event emitting and throttling."""

from pathlib import Path

from idm.core.cancellation import CancelToken
from idm.core.engine_base import BaseEngine
from idm.core.models import (
    DownloadEvent,
    DownloadMode,
    DownloadRequest,
    EventKind,
    ProgressSnapshot,
    Stage,
)
from idm.utils.tool_locator import ToolInfo, ToolStatus


class DummyEngine(BaseEngine):
    def run(self) -> Path:
        return Path("dummy.bin")


def test_base_engine_throttling_and_forced_emit() -> None:
    events: list[DownloadEvent] = []
    req = DownloadRequest(
        url="https://example.com/test", destination=Path("C:/tmp"), mode=DownloadMode.DIRECT
    )
    cancel = CancelToken()
    dummy_info = ToolInfo("dummy", None, None, None)
    tools = ToolStatus(dummy_info, dummy_info, dummy_info)

    engine = DummyEngine(req, events.append, cancel, tools)

    snap = ProgressSnapshot(
        downloaded_bytes=100,
        total_bytes=1000,
        total_is_estimate=False,
        percent=10.0,
        speed_bps=500.0,
        eta_seconds=2.0,
    )

    # Rapidly emit 1000 progress events without advancing time
    for _ in range(1000):
        engine._emit_progress(snap, Stage.DOWNLOADING, force=False)

    # Only 1 throttled progress event should have been emitted
    progress_events = [e for e in events if e.kind == EventKind.PROGRESS]
    assert len(progress_events) == 1

    # Forced progress events always emit
    engine._emit_progress(snap, Stage.DOWNLOADING, force=True)
    engine._emit_progress(snap, Stage.DOWNLOADING, force=True)

    progress_events_after = [e for e in events if e.kind == EventKind.PROGRESS]
    assert len(progress_events_after) == 3
