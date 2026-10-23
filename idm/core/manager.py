"""Download manager for worker thread, sequential FIFO queue, pause/resume, and event routing."""

from __future__ import annotations

import argparse
import logging
import queue
import sys
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from idm.config import SHUTDOWN_JOIN_TIMEOUT_S
from idm.core.cancellation import CancelToken
from idm.core.direct_engine import DirectEngine
from idm.core.engine_base import BaseEngine, EventSink
from idm.core.errors import (
    DownloadCancelledError,
    DownloadError,
    DownloadPausedError,
    ErrorCode,
    ErrorInfo,
)
from idm.core.models import (
    DownloadEvent,
    DownloadMode,
    DownloadRequest,
    EventKind,
    QueueItem,
    Stage,
    TaskState,
)
from idm.core.youtube_engine import YouTubeEngine
from idm.utils.settings_store import Settings
from idm.utils.tool_locator import ToolStatus, locate_tools

logger = logging.getLogger(__name__)


def default_engine_factory(
    request: DownloadRequest,
    sink: EventSink,
    cancel: CancelToken,
    tools: ToolStatus,
    settings: Settings | None = None,
) -> BaseEngine:
    """Instantiate appropriate download engine according to request mode."""
    if request.mode == DownloadMode.DIRECT:
        chunk = settings.chunk_size if settings else 1024 * 1024
        speed_limit = request.speed_limit_bps or (
            settings.speed_limit_bps if settings and settings.speed_limit_bps > 0 else None
        )
        turbo = (
            request.turbo
            if request.turbo is not None
            else (settings.turbo_enabled if settings else True)
        )
        return DirectEngine(
            request,
            sink,
            cancel,
            tools,
            chunk_size=chunk,
            speed_limit_bps=speed_limit,
            turbo=turbo,
        )
    return YouTubeEngine(request, sink, cancel, tools, settings=settings)


@dataclass(slots=True)
class Job:
    id: str
    request: DownloadRequest
    cancel: CancelToken
    state: TaskState = TaskState.QUEUED
    title: str = ""
    output_path: Path | None = None
    error: ErrorInfo | None = None

    def to_queue_item(self) -> QueueItem:
        return QueueItem(
            task_id=self.id,
            url=self.request.url,
            title=self.title or self.request.url,
            mode=self.request.mode,
            state=self.state,
            destination=self.request.destination,
            output_path=self.output_path,
            error=self.error,
        )


class DownloadManager:
    """Manages worker thread, sequential FIFO job queue, pause/resume, and thread-safe event queue."""

    def __init__(
        self,
        tools: ToolStatus,
        settings: Settings,
        engine_factory: (
            Callable[[DownloadRequest, EventSink, CancelToken, ToolStatus], BaseEngine] | None
        ) = None,
    ) -> None:
        self._tools = tools
        self._settings = settings
        self._engine_factory = engine_factory or (
            lambda req, sink, cancel, tool_stat: default_engine_factory(
                req, sink, cancel, tool_stat, settings=self._settings
            )
        )

        self._events: queue.Queue[DownloadEvent] = queue.Queue()
        self._lock = threading.RLock()
        self._cond = threading.Condition(self._lock)

        self._tasks: dict[str, Job] = {}
        self._active: dict[str, Job] = {}
        self._pending: deque[str] = deque()
        self._running_id: str | None = None

        self._thread: threading.Thread | None = None
        self._closing = False

    @property
    def events(self) -> queue.Queue[DownloadEvent]:
        """Outbound thread-safe event queue drained by the UI thread."""
        return self._events

    def set_tools(self, tools: ToolStatus) -> None:
        """Update detected external tools status at runtime."""
        with self._lock:
            self._tools = tools

    @property
    def active_task_id(self) -> str | None:
        """Return currently running task_id, or first paused/queued task_id if none running."""
        with self._lock:
            if self._running_id is not None:
                return self._running_id
            for tid in self._pending:
                return tid
            for job in self._tasks.values():
                if job.state == TaskState.PAUSED:
                    return job.id
            return None

    def queue_snapshot(self) -> list[QueueItem]:
        """Return an ordered snapshot of all tasks in the queue."""
        with self._lock:
            return [job.to_queue_item() for job in self._tasks.values()]

    def get_task_state(self, task_id: str) -> TaskState | None:
        """Return current TaskState for a given task_id."""
        with self._lock:
            job = self._tasks.get(task_id)
            return job.state if job else None

    def enqueue(self, request: DownloadRequest) -> str:
        """Append a download request to the FIFO queue."""
        return self.submit(request, priority=False)

    def submit(self, request: DownloadRequest, *, priority: bool = False) -> str:
        """Submit a download request to the sequential queue.

        Emits STATE=QUEUED synchronously and starts the worker thread lazily.
        When ``priority=True`` ("Download Now"), inserts at the front of pending tasks.
        Returns task_id.
        """
        task_id = request.task_id
        cancel_token = CancelToken()
        job = Job(
            id=task_id,
            request=request,
            cancel=cancel_token,
            state=TaskState.QUEUED,
            title=request.url,
        )

        with self._cond:
            self._tasks[task_id] = job
            self._active[task_id] = job
            if priority:
                self._pending.appendleft(task_id)
            else:
                self._pending.append(task_id)
            q_snap = tuple(j.to_queue_item() for j in self._tasks.values())

            self._events.put_nowait(
                DownloadEvent(
                    task_id=task_id,
                    kind=EventKind.STATE,
                    timestamp=time.monotonic(),
                    state=TaskState.QUEUED,
                    stage=Stage.RESOLVING,
                    message="Download queued.",
                    queue=q_snap,
                )
            )
            self._ensure_worker()
            self._cond.notify_all()

        return task_id

    def pause(self, task_id: str | None = None) -> bool:
        """Signal pause for the specified (or currently active) task."""
        with self._cond:
            target_id = task_id or self._running_id
            if target_id is None:
                return False
            job = self._tasks.get(target_id)
            if job is None:
                return False

            if job.state == TaskState.QUEUED and target_id != self._running_id:
                try:
                    self._pending.remove(target_id)
                except ValueError:
                    pass
                job.cancel.pause()
                job.state = TaskState.PAUSED
                q_snap = tuple(j.to_queue_item() for j in self._tasks.values())
                self._events.put_nowait(
                    DownloadEvent(
                        task_id=job.id,
                        kind=EventKind.STATE,
                        timestamp=time.monotonic(),
                        state=TaskState.PAUSED,
                        stage=Stage.PAUSED,
                        message="Download paused.",
                        queue=q_snap,
                    )
                )
                return True

            if job.state in (
                TaskState.QUEUED,
                TaskState.RESOLVING,
                TaskState.DOWNLOADING,
                TaskState.POSTPROCESSING,
            ):
                job.cancel.pause()
                return True

            return False

    def resume(self, task_id: str | None = None) -> bool:
        """Resume a paused task and schedule it for execution."""
        with self._cond:
            target_id = task_id
            if target_id is None:
                for j in self._tasks.values():
                    if j.state == TaskState.PAUSED:
                        target_id = j.id
                        break
            if target_id is None:
                return False

            job = self._tasks.get(target_id)
            if job is None or job.state != TaskState.PAUSED:
                return False

            job.cancel.resume()
            job.state = TaskState.QUEUED
            self._active[job.id] = job
            if job.id not in self._pending:
                self._pending.appendleft(job.id)
            q_snap = tuple(j.to_queue_item() for j in self._tasks.values())
            self._events.put_nowait(
                DownloadEvent(
                    task_id=job.id,
                    kind=EventKind.STATE,
                    timestamp=time.monotonic(),
                    state=TaskState.QUEUED,
                    stage=Stage.RESOLVING,
                    message="Download resumed.",
                    queue=q_snap,
                )
            )
            self._ensure_worker()
            self._cond.notify_all()
            return True

    def cancel(self, task_id: str) -> None:
        """Signal cancellation for a specific task and purge incomplete .part files."""
        with self._cond:
            job = self._tasks.get(task_id) or self._active.get(task_id)
            if not job:
                return
            job.cancel.cancel()

            # If paused (not currently running on worker), finalize cancellation immediately
            if job.state == TaskState.PAUSED and self._running_id != task_id:
                try:
                    self._pending.remove(task_id)
                except ValueError:
                    pass
                self._active.pop(task_id, None)
                job.state = TaskState.CANCELLED
                self._purge_part_files(job.request.destination)
                q_snap = tuple(j.to_queue_item() for j in self._tasks.values())
                self._events.put_nowait(
                    DownloadEvent(
                        task_id=job.id,
                        kind=EventKind.STATE,
                        timestamp=time.monotonic(),
                        state=TaskState.CANCELLED,
                        message="Download cancelled.",
                        queue=q_snap,
                    )
                )
            self._cond.notify_all()

    def remove(self, task_id: str) -> None:
        """Cancel (if active) and remove a task from the queue list."""
        with self._cond:
            job = self._tasks.get(task_id)
            if job and job.state in (
                TaskState.QUEUED,
                TaskState.RESOLVING,
                TaskState.DOWNLOADING,
                TaskState.PAUSED,
                TaskState.POSTPROCESSING,
            ):
                self.cancel(task_id)
            self._tasks.pop(task_id, None)
            self._active.pop(task_id, None)
            try:
                self._pending.remove(task_id)
            except ValueError:
                pass
            q_snap = tuple(j.to_queue_item() for j in self._tasks.values())
            self._events.put_nowait(
                DownloadEvent(
                    task_id=task_id,
                    kind=EventKind.QUEUE,
                    timestamp=time.monotonic(),
                    queue=q_snap,
                )
            )

    def clear_finished(self) -> None:
        """Remove completed, failed, and cancelled items from the queue list."""
        with self._cond:
            to_remove = [
                tid
                for tid, j in self._tasks.items()
                if j.state in (TaskState.COMPLETED, TaskState.FAILED, TaskState.CANCELLED)
            ]
            for tid in to_remove:
                self._tasks.pop(tid, None)
            q_snap = tuple(j.to_queue_item() for j in self._tasks.values())
            self._events.put_nowait(
                DownloadEvent(
                    task_id="",
                    kind=EventKind.QUEUE,
                    timestamp=time.monotonic(),
                    queue=q_snap,
                )
            )

    @staticmethod
    def _purge_part_files(destination: Path) -> None:
        if not destination.is_dir():
            return
        for pattern in ("*.part", "*.part-*", "*.ytdl", "*.aria2"):
            for f in destination.glob(pattern):
                try:
                    f.unlink()
                except OSError:
                    pass

    def cancel_all(self) -> None:
        """Signal cancellation for all active and paused tasks."""
        with self._cond:
            for job in list(self._active.values()):
                job.cancel.cancel()
            self._cond.notify_all()

    def is_busy(self) -> bool:
        """Check if any download jobs are queued or actively executing (excludes paused)."""
        with self._lock:
            if self._running_id is not None or len(self._pending) > 0:
                return True
            return any(
                j.state
                in (
                    TaskState.QUEUED,
                    TaskState.RESOLVING,
                    TaskState.DOWNLOADING,
                    TaskState.POSTPROCESSING,
                )
                for j in self._active.values()
            )

    def has_paused(self) -> bool:
        """Check if any task is currently paused."""
        with self._lock:
            return any(j.state == TaskState.PAUSED for j in self._tasks.values())

    def all_completed(self) -> bool:
        """Return True if the queue has drained and every tracked task is COMPLETED."""
        with self._lock:
            if not self._tasks or self.is_busy() or self.has_paused():
                return False
            return all(j.state == TaskState.COMPLETED for j in self._tasks.values())

    def shutdown(self, timeout: float = SHUTDOWN_JOIN_TIMEOUT_S) -> None:
        """Cancel all downloads and stop the worker thread."""
        with self._cond:
            self._closing = True
            self.cancel_all()
            self._cond.notify_all()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)

    def _ensure_worker(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(
                target=self._worker_loop, name="idm-worker", daemon=True
            )
            self._thread.start()

    def _worker_loop(self) -> None:
        while True:
            with self._cond:
                while not self._closing and not self._pending:
                    self._cond.wait()
                if self._closing:
                    break
                task_id = self._pending.popleft()
                job = self._tasks.get(task_id) or self._active.get(task_id)
                if job is None:
                    continue

                if job.cancel.is_cancelled:
                    job.state = TaskState.CANCELLED
                    self._active.pop(job.id, None)
                    q_snap = tuple(j.to_queue_item() for j in self._tasks.values())
                    self._events.put_nowait(
                        DownloadEvent(
                            task_id=job.id,
                            kind=EventKind.STATE,
                            timestamp=time.monotonic(),
                            state=TaskState.CANCELLED,
                            message="Download cancelled before starting.",
                            queue=q_snap,
                        )
                    )
                    continue

                if job.cancel.is_paused:
                    job.state = TaskState.PAUSED
                    q_snap = tuple(j.to_queue_item() for j in self._tasks.values())
                    self._events.put_nowait(
                        DownloadEvent(
                            task_id=job.id,
                            kind=EventKind.STATE,
                            timestamp=time.monotonic(),
                            state=TaskState.PAUSED,
                            stage=Stage.PAUSED,
                            message="Download paused.",
                            queue=q_snap,
                        )
                    )
                    continue

                self._running_id = job.id
                job.state = TaskState.DOWNLOADING

            try:
                self._execute(job)
            finally:
                with self._cond:
                    if self._running_id == job.id:
                        self._running_id = None

    def _make_job_sink(self, job: Job) -> EventSink:
        def _sink(evt: DownloadEvent) -> None:
            with self._lock:
                if evt.kind is EventKind.METADATA and evt.media and evt.media.title:
                    job.title = evt.media.title
                elif evt.kind is EventKind.STATE and evt.state is not None:
                    if evt.state not in (
                        TaskState.COMPLETED,
                        TaskState.FAILED,
                        TaskState.CANCELLED,
                    ):
                        job.state = evt.state
                if evt.kind in (EventKind.STATE, EventKind.METADATA):
                    q_snap = tuple(j.to_queue_item() for j in self._tasks.values())
                    evt = DownloadEvent(
                        task_id=evt.task_id,
                        kind=evt.kind,
                        timestamp=evt.timestamp,
                        state=evt.state,
                        stage=evt.stage,
                        progress=evt.progress,
                        media=evt.media,
                        message=evt.message,
                        error=evt.error,
                        output_path=evt.output_path,
                        playlist=evt.playlist,
                        queue=q_snap,
                    )
            self._events.put_nowait(evt)

        return _sink

    def _execute(self, job: Job) -> None:
        sink = self._make_job_sink(job)
        try:
            engine = self._engine_factory(job.request, sink, job.cancel, self._tools)
            output_path = engine.run()
            with self._lock:
                job.state = TaskState.COMPLETED
                job.output_path = output_path
                self._active.pop(job.id, None)
                q_snap = tuple(j.to_queue_item() for j in self._tasks.values())
            self._events.put_nowait(
                DownloadEvent(
                    task_id=job.id,
                    kind=EventKind.STATE,
                    timestamp=time.monotonic(),
                    state=TaskState.COMPLETED,
                    output_path=output_path,
                    message=f"Saved to {output_path.name}",
                    queue=q_snap,
                )
            )
        except DownloadPausedError:
            with self._lock:
                job.state = TaskState.PAUSED
                q_snap = tuple(j.to_queue_item() for j in self._tasks.values())
            self._events.put_nowait(
                DownloadEvent(
                    task_id=job.id,
                    kind=EventKind.STATE,
                    timestamp=time.monotonic(),
                    state=TaskState.PAUSED,
                    stage=Stage.PAUSED,
                    message="Download paused.",
                    queue=q_snap,
                )
            )
        except DownloadCancelledError:
            with self._lock:
                job.state = TaskState.CANCELLED
                self._active.pop(job.id, None)
                q_snap = tuple(j.to_queue_item() for j in self._tasks.values())
            self._purge_part_files(job.request.destination)
            self._events.put_nowait(
                DownloadEvent(
                    task_id=job.id,
                    kind=EventKind.STATE,
                    timestamp=time.monotonic(),
                    state=TaskState.CANCELLED,
                    message="Download cancelled.",
                    queue=q_snap,
                )
            )
        except DownloadError as err:
            logger.warning("Download failed for task %s: %s", job.id, err)
            err_info = err.to_info()
            with self._lock:
                job.state = TaskState.FAILED
                job.error = err_info
                self._active.pop(job.id, None)
                q_snap = tuple(j.to_queue_item() for j in self._tasks.values())
            self._events.put_nowait(
                DownloadEvent(
                    task_id=job.id,
                    kind=EventKind.STATE,
                    timestamp=time.monotonic(),
                    state=TaskState.FAILED,
                    error=err_info,
                    message=err.user_message,
                    queue=q_snap,
                )
            )
        except Exception as exc:
            logger.exception("Unhandled engine error in task %s: %s", job.id, exc)
            err_info = ErrorInfo(
                code=ErrorCode.UNKNOWN,
                user_message="Unexpected error — see log file.",
                detail=repr(exc),
            )
            with self._lock:
                job.state = TaskState.FAILED
                job.error = err_info
                self._active.pop(job.id, None)
                q_snap = tuple(j.to_queue_item() for j in self._tasks.values())
            self._events.put_nowait(
                DownloadEvent(
                    task_id=job.id,
                    kind=EventKind.STATE,
                    timestamp=time.monotonic(),
                    state=TaskState.FAILED,
                    error=err_info,
                    message="Unexpected error.",
                    queue=q_snap,
                )
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Flash Download Manager (FlashDM) - CLI Smoke Test"
    )
    parser.add_argument("--url", required=True, help="Media or file URL")
    parser.add_argument("--dest", default="./downloads", help="Destination folder")
    parser.add_argument(
        "--mode", choices=["video", "audio", "direct"], default="video", help="Download mode"
    )
    parser.add_argument(
        "--playlist",
        action="store_true",
        help="Download the whole playlist for watch?v=...&list=... URLs",
    )
    args = parser.parse_args()

    dest_path = Path(args.dest)
    dest_path.mkdir(parents=True, exist_ok=True)

    tools_status = locate_tools(app_root=Path(__file__).resolve().parent.parent)
    mgr_settings = Settings(download_dir=str(dest_path))
    manager = DownloadManager(tools_status, mgr_settings)

    download_mode = DownloadMode(args.mode)
    req = DownloadRequest(
        url=args.url, destination=dest_path, mode=download_mode, playlist=args.playlist
    )

    print(f"Submitting {download_mode.value} download for {args.url} ...")
    manager.submit(req)

    while manager.is_busy():
        try:
            evt = manager.events.get(timeout=0.2)
            if evt.kind is EventKind.PROGRESS and evt.progress:
                p = evt.progress
                pct = f"{p.percent:.1f}%" if p.percent is not None else "---%"
                spd = f"{p.speed_bps / (1024 * 1024):.2f} MB/s" if p.speed_bps else "---"
                print(f"\r[{evt.stage}] {pct} | {spd}", end="", flush=True)
            elif evt.kind is EventKind.STATE:
                print(f"\n[STATE] {evt.state}: {evt.message or ''}")
                if evt.state in (TaskState.COMPLETED, TaskState.FAILED, TaskState.CANCELLED):
                    break
            elif evt.kind is EventKind.WARNING:
                print(f"\n[WARNING] {evt.message}")
            elif evt.kind is EventKind.PLAYLIST:
                print(f"\n[PLAYLIST] {evt.message}")
        except queue.Empty:
            continue

    manager.shutdown()
    sys.exit(0)
