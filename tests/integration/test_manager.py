"""Integration tests for DownloadManager."""

import queue
import time
from pathlib import Path

from idm.core.cancellation import CancelToken
from idm.core.engine_base import BaseEngine, EventSink
from idm.core.errors import DownloadError, ErrorCode
from idm.core.manager import DownloadManager
from idm.core.models import (
    DownloadEvent,
    DownloadMode,
    DownloadRequest,
    EventKind,
    TaskState,
)
from idm.utils.settings_store import Settings
from idm.utils.tool_locator import ToolInfo, ToolStatus
from tests.integration.local_http_server import LocalHttpServer

DUMMY_INFO = ToolInfo("dummy", None, None, None)
DUMMY_TOOLS = ToolStatus(DUMMY_INFO, DUMMY_INFO, DUMMY_INFO)


def _drain_events(q: queue.Queue[DownloadEvent], timeout: float = 3.0) -> list[DownloadEvent]:
    events: list[DownloadEvent] = []
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            evt = q.get(timeout=0.05)
            events.append(evt)
            if evt.kind is EventKind.STATE and evt.state in (
                TaskState.COMPLETED,
                TaskState.FAILED,
                TaskState.CANCELLED,
            ):
                break
        except queue.Empty:
            continue
    return events


def test_manager_success_flow(tmp_path: Path) -> None:
    class SuccessEngine(BaseEngine):
        def run(self) -> Path:
            p = tmp_path / "out.bin"
            p.write_text("data")
            return p

    mgr = DownloadManager(
        DUMMY_TOOLS,
        Settings(),
        engine_factory=lambda req, sink, cancel, tools: SuccessEngine(req, sink, cancel, tools),
    )
    req = DownloadRequest(url="https://example.com", destination=tmp_path, mode=DownloadMode.DIRECT)
    task_id = mgr.submit(req)

    events = _drain_events(mgr.events)
    mgr.shutdown()

    terminal_events = [
        e for e in events if e.kind is EventKind.STATE and e.state == TaskState.COMPLETED
    ]
    assert len(terminal_events) == 1
    assert terminal_events[0].task_id == task_id
    assert terminal_events[0].output_path == tmp_path / "out.bin"


def test_manager_download_error_handling(tmp_path: Path) -> None:
    class FailingEngine(BaseEngine):
        def run(self) -> Path:
            raise DownloadError(ErrorCode.NETWORK, "Connection dropped", retryable=False)

    mgr = DownloadManager(
        DUMMY_TOOLS,
        Settings(),
        engine_factory=lambda req, sink, cancel, tools: FailingEngine(req, sink, cancel, tools),
    )
    req = DownloadRequest(url="https://example.com", destination=tmp_path, mode=DownloadMode.DIRECT)
    task_id = mgr.submit(req)

    events = _drain_events(mgr.events)
    mgr.shutdown()

    failed_events = [
        e for e in events if e.kind is EventKind.STATE and e.state == TaskState.FAILED
    ]
    assert len(failed_events) == 1
    assert failed_events[0].task_id == task_id
    assert failed_events[0].error is not None
    assert failed_events[0].error.code == ErrorCode.NETWORK


def test_manager_unhandled_exception_and_worker_survival(tmp_path: Path) -> None:
    call_count = 0

    class BuggyThenOkEngine(BaseEngine):
        def run(self) -> Path:
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise RuntimeError("Unexpected bug in engine!")
            p = tmp_path / "second.bin"
            p.write_text("ok")
            return p

    mgr = DownloadManager(
        DUMMY_TOOLS,
        Settings(),
        engine_factory=lambda req, sink, cancel, tools: BuggyThenOkEngine(req, sink, cancel, tools),
    )

    req1 = DownloadRequest(url="https://example.com/1", destination=tmp_path, mode=DownloadMode.DIRECT)
    mgr.submit(req1)
    events1 = _drain_events(mgr.events)
    assert any(
        e.state == TaskState.FAILED and e.error and e.error.code == ErrorCode.UNKNOWN
        for e in events1
    )

    # Worker should still be alive and process job 2
    req2 = DownloadRequest(url="https://example.com/2", destination=tmp_path, mode=DownloadMode.DIRECT)
    mgr.submit(req2)
    events2 = _drain_events(mgr.events)
    assert any(e.state == TaskState.COMPLETED for e in events2)

    mgr.shutdown()


def test_manager_cancel_queued_job(tmp_path: Path) -> None:
    engine_constructed = False

    class ShouldNotRunEngine(BaseEngine):
        def __init__(
            self, req: DownloadRequest, sink: EventSink, cancel: CancelToken, tools: ToolStatus
        ) -> None:
            nonlocal engine_constructed
            engine_constructed = True
            super().__init__(req, sink, cancel, tools)

        def run(self) -> Path:
            return tmp_path / "never.bin"

    mgr = DownloadManager(
        DUMMY_TOOLS,
        Settings(),
        engine_factory=lambda req, sink, cancel, tools: ShouldNotRunEngine(req, sink, cancel, tools),
    )

    req = DownloadRequest(url="https://example.com", destination=tmp_path, mode=DownloadMode.DIRECT)
    # Cancel immediately before worker loop picks it up
    task_id = req.task_id
    # We cancel before submit or right upon submit
    mgr.submit(req)
    mgr.cancel(task_id)

    events = _drain_events(mgr.events)
    mgr.shutdown()

    assert any(e.state == TaskState.CANCELLED for e in events)


def test_manager_worker_thread_name_and_shutdown(tmp_path: Path) -> None:
    mgr = DownloadManager(DUMMY_TOOLS, Settings())
    req = DownloadRequest(url="https://example.com", destination=tmp_path, mode=DownloadMode.DIRECT)
    mgr.submit(req)

    assert mgr._thread is not None
    assert mgr._thread.name == "idm-worker"

    start = time.monotonic()
    mgr.shutdown(timeout=2.0)
    assert time.monotonic() - start < 2.0
    assert not mgr._thread.is_alive()


def test_manager_e2e_with_local_server(local_server: LocalHttpServer, tmp_path: Path) -> None:
    settings = Settings(download_dir=str(tmp_path))
    mgr = DownloadManager(DUMMY_TOOLS, settings)

    req = DownloadRequest(
        url=f"{local_server.base_url}/file.bin",
        destination=tmp_path,
        mode=DownloadMode.DIRECT,
    )
    mgr.submit(req)

    events = _drain_events(mgr.events, timeout=5.0)
    mgr.shutdown()

    completed = [e for e in events if e.state == TaskState.COMPLETED]
    assert len(completed) == 1
    assert completed[0].output_path is not None
    assert completed[0].output_path.is_file()


def test_manager_sequential_fifo_queue(tmp_path: Path) -> None:
    execution_order: list[str] = []

    class OrderedEngine(BaseEngine):
        def run(self) -> Path:
            execution_order.append(self.request.task_id)
            out = tmp_path / f"{self.request.task_id}.bin"
            out.write_text("ok")
            return out

    mgr = DownloadManager(
        DUMMY_TOOLS,
        Settings(),
        engine_factory=lambda req, sink, cancel, tools: OrderedEngine(req, sink, cancel, tools),
    )

    r1 = DownloadRequest(
        url="https://example.com/1", destination=tmp_path, mode=DownloadMode.DIRECT, task_id="job1"
    )
    r2 = DownloadRequest(
        url="https://example.com/2", destination=tmp_path, mode=DownloadMode.DIRECT, task_id="job2"
    )
    r3 = DownloadRequest(
        url="https://example.com/3", destination=tmp_path, mode=DownloadMode.DIRECT, task_id="job3"
    )

    mgr.enqueue(r1)
    mgr.enqueue(r2)
    mgr.enqueue(r3)

    deadline = time.monotonic() + 3.0
    while mgr.is_busy() and time.monotonic() < deadline:
        time.sleep(0.02)

    assert execution_order == ["job1", "job2", "job3"]
    assert mgr.all_completed() is True
    snap = mgr.queue_snapshot()
    assert [item.task_id for item in snap] == ["job1", "job2", "job3"]
    assert all(item.state == TaskState.COMPLETED for item in snap)

    mgr.clear_finished()
    assert mgr.queue_snapshot() == []
    mgr.shutdown()


def test_manager_pause_and_resume_flow(
    local_server: LocalHttpServer, tmp_path: Path
) -> None:
    settings = Settings(download_dir=str(tmp_path), chunk_size=256 * 1024)
    mgr = DownloadManager(DUMMY_TOOLS, settings)

    req = DownloadRequest(
        url=f"{local_server.base_url}/file.bin",
        destination=tmp_path,
        mode=DownloadMode.DIRECT,
    )
    task_id = mgr.submit(req)

    # Wait for first PROGRESS event then pause
    paused_seen = False
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        try:
            evt = mgr.events.get(timeout=0.05)
            if evt.kind is EventKind.PROGRESS:
                mgr.pause(task_id)
            elif evt.kind is EventKind.STATE and evt.state == TaskState.PAUSED:
                paused_seen = True
                break
        except queue.Empty:
            continue

    assert paused_seen is True
    assert mgr.has_paused() is True
    assert mgr.get_task_state(task_id) == TaskState.PAUSED

    # Now resume and wait for COMPLETED
    assert mgr.resume(task_id) is True
    events = _drain_events(mgr.events, timeout=5.0)
    mgr.shutdown()

    assert any(e.state == TaskState.COMPLETED for e in events)
    assert mgr.all_completed() is True
