"""Unit tests for AppController state machine and event handling."""

from pathlib import Path
from typing import Any

from idm.core.errors import ErrorCode, ErrorInfo
from idm.core.models import (
    AudioOptions,
    DownloadEvent,
    DownloadMode,
    DownloadRequest,
    EventKind,
    PlaylistProgress,
    ProgressSnapshot,
    Stage,
    TaskState,
    VideoOptions,
)
from idm.gui.controller import AppController
from idm.gui.theme import StatusSeverity
from idm.gui.view_models import UiState
from idm.utils.settings_store import Settings, SettingsStore
from idm.utils.tool_locator import ToolInfo, ToolStatus

DUMMY_INFO = ToolInfo("dummy", None, None, None)
DUMMY_TOOLS = ToolStatus(DUMMY_INFO, DUMMY_INFO, DUMMY_INFO)
FFMPEG_INFO = ToolInfo("ffmpeg", Path("C:/ffmpeg.exe"), "7.1", None)
FFMPEG_TOOLS = ToolStatus(FFMPEG_INFO, FFMPEG_INFO, DUMMY_INFO)


class FakeWidget:
    def __init__(self) -> None:
        self.state_enabled = True

    def set_enabled(self, enabled: bool) -> None:
        self.state_enabled = enabled


class FakeUrlPanel(FakeWidget):
    def __init__(self, url: str = "") -> None:
        super().__init__()
        self.url = url

    def get_url(self) -> str:
        return self.url


class FakeDestPanel(FakeWidget):
    def __init__(self, path: Path) -> None:
        super().__init__()
        self.path = path

    def get_path(self) -> Path:
        return self.path

    def set_path(self, path: Path) -> None:
        self.path = path


class FakeModePanel(FakeWidget):
    def __init__(self, mode: DownloadMode = DownloadMode.VIDEO) -> None:
        super().__init__()
        self.mode = mode

    def get_mode(self) -> DownloadMode:
        return self.mode

    def set_mode(self, mode: DownloadMode) -> None:
        self.mode = mode


class FakeOptionsPanel(FakeWidget):
    def __init__(self) -> None:
        super().__init__()
        self.video_opts = VideoOptions()
        self.audio_opts = AudioOptions()
        self.shown_mode = DownloadMode.VIDEO
        self.speed_limit_bps: int | None = None
        self.shutdown_when_done = False

    def get_video_options(self) -> VideoOptions:
        return self.video_opts

    def set_video_options(self, opts: VideoOptions) -> None:
        self.video_opts = opts

    def get_audio_options(self) -> AudioOptions:
        return self.audio_opts

    def set_audio_options(self, opts: AudioOptions) -> None:
        self.audio_opts = opts

    def show_for_mode(self, mode: DownloadMode) -> None:
        self.shown_mode = mode

    def get_speed_limit_bps(self) -> int | None:
        return self.speed_limit_bps

    def set_speed_limit_bps(self, bps: int | None) -> None:
        self.speed_limit_bps = bps

    def get_shutdown_when_done(self) -> bool:
        return self.shutdown_when_done

    def set_shutdown_when_done(self, enabled: bool) -> None:
        self.shutdown_when_done = enabled


class FakeProgressPanel(FakeWidget):
    def __init__(self) -> None:
        super().__init__()
        self.rendered_vm: Any = None
        self.rendered_playlist_vm: Any = None
        self.reset_called = False

    def render(self, vm: Any) -> None:
        self.rendered_vm = vm

    def render_playlist(self, vm: Any) -> None:
        self.rendered_playlist_vm = vm

    def reset(self) -> None:
        self.reset_called = True
        self.rendered_playlist_vm = None


class FakeStatusBar(FakeWidget):
    def __init__(self) -> None:
        super().__init__()
        self.last_status: str = ""
        self.last_severity: StatusSeverity = StatusSeverity.INFO
        self.open_folder_path: Path | None = None
        self.tools: ToolStatus | None = None

    def set_status(self, text: str, severity: StatusSeverity = StatusSeverity.INFO) -> None:
        self.last_status = text
        self.last_severity = severity

    def show_open_folder(self, path: Path | None) -> None:
        if path is not None:
            self.open_folder_path = path.parent if path.suffix else path
        else:
            self.open_folder_path = None

    def set_tools(self, tools: ToolStatus) -> None:
        self.tools = tools


class FakeAppWindow:
    def __init__(self, tmp_path: Path) -> None:
        self.url_panel = FakeUrlPanel()
        self.destination_panel = FakeDestPanel(tmp_path)
        self.mode_panel = FakeModePanel()
        self.options_panel = FakeOptionsPanel()
        self.progress_panel = FakeProgressPanel()
        self.status_bar = FakeStatusBar()
        self.current_ui_state = UiState.IDLE
        self._closing = False
        self._destroyed = False

    def set_ui_state(self, state: UiState) -> None:
        self.current_ui_state = state

    def geometry(self, _geom: str | None = None) -> str:
        return "820x520"

    def destroy(self) -> None:
        self._destroyed = True


class FakeManager:
    def __init__(self) -> None:
        self.submitted_req: DownloadRequest | None = None
        self.cancelled_id: str | None = None
        self.paused_id: str | None = None
        self.resumed_id: str | None = None
        self.shutdown_called = False
        self.all_done = False

    def submit(self, req: DownloadRequest, *, priority: bool = False) -> str:
        self.submitted_req = req
        return req.task_id

    def pause(self, task_id: str | None = None) -> bool:
        self.paused_id = task_id
        return True

    def resume(self, task_id: str | None = None) -> bool:
        self.resumed_id = task_id
        return True

    def cancel(self, task_id: str) -> None:
        self.cancelled_id = task_id

    def is_busy(self) -> bool:
        return self.submitted_req is not None and not self.all_done

    def all_completed(self) -> bool:
        return self.all_done

    def shutdown(self, timeout: float = 5.0) -> None:
        self.shutdown_called = True


def test_controller_empty_url_rejected(tmp_path: Path) -> None:
    win = FakeAppWindow(tmp_path)
    mgr = FakeManager()
    store = SettingsStore(tmp_path / "settings.json")
    settings = Settings(download_dir=str(tmp_path))

    ctrl = AppController(win, mgr, store, settings, FFMPEG_TOOLS)  # type: ignore

    win.url_panel.url = ""
    ctrl.on_start_clicked()

    assert mgr.submitted_req is None
    assert win.status_bar.last_severity == StatusSeverity.ERROR
    assert "Please enter a URL" in win.status_bar.last_status


def test_controller_valid_submit_and_completion(tmp_path: Path) -> None:
    win = FakeAppWindow(tmp_path)
    mgr = FakeManager()
    store = SettingsStore(tmp_path / "settings.json")
    settings = Settings(download_dir=str(tmp_path))

    ctrl = AppController(win, mgr, store, settings, FFMPEG_TOOLS)  # type: ignore

    win.url_panel.url = "https://example.com/video.mp4"
    ctrl.on_start_clicked()

    assert mgr.submitted_req is not None
    assert win.current_ui_state == UiState.BUSY
    task_id = mgr.submitted_req.task_id

    # Simulate completed event
    out_file = tmp_path / "video.mp4"
    comp_evt = DownloadEvent(
        task_id=task_id,
        kind=EventKind.STATE,
        timestamp=100.0,
        state=TaskState.COMPLETED,
        output_path=out_file,
    )
    ctrl.handle_event(comp_evt)

    assert win.current_ui_state == UiState.IDLE
    assert win.status_bar.last_severity == StatusSeverity.SUCCESS
    assert win.status_bar.open_folder_path == tmp_path


def test_controller_failure_event(tmp_path: Path) -> None:
    win = FakeAppWindow(tmp_path)
    mgr = FakeManager()
    store = SettingsStore(tmp_path / "settings.json")
    settings = Settings(download_dir=str(tmp_path))

    ctrl = AppController(win, mgr, store, settings, FFMPEG_TOOLS)  # type: ignore

    win.url_panel.url = "https://example.com/video.mp4"
    ctrl.on_start_clicked()
    task_id = mgr.submitted_req.task_id  # type: ignore

    fail_evt = DownloadEvent(
        task_id=task_id,
        kind=EventKind.STATE,
        timestamp=100.0,
        state=TaskState.FAILED,
        error=ErrorInfo(ErrorCode.NETWORK, "Network connection lost."),
    )
    ctrl.handle_event(fail_evt)

    assert win.current_ui_state == UiState.IDLE
    assert win.status_bar.last_severity == StatusSeverity.ERROR
    assert "Network connection lost" in win.status_bar.last_status


def test_controller_ignores_foreign_task_events(tmp_path: Path) -> None:
    win = FakeAppWindow(tmp_path)
    mgr = FakeManager()
    store = SettingsStore(tmp_path / "settings.json")
    settings = Settings(download_dir=str(tmp_path))

    ctrl = AppController(win, mgr, store, settings, FFMPEG_TOOLS)  # type: ignore

    win.url_panel.url = "https://example.com/video.mp4"
    ctrl.on_start_clicked()
    assert win.current_ui_state == UiState.BUSY

    foreign_evt = DownloadEvent(
        task_id="stale_other_task_id",
        kind=EventKind.STATE,
        timestamp=100.0,
        state=TaskState.COMPLETED,
        output_path=tmp_path / "foreign.bin",
    )
    ctrl.handle_event(foreign_evt)

    # Should still be busy since foreign task event is ignored!
    assert win.current_ui_state == UiState.BUSY


def test_controller_playlist_submission_and_progress(tmp_path: Path) -> None:
    win = FakeAppWindow(tmp_path)
    mgr = FakeManager()
    store = SettingsStore(tmp_path / "settings.json")
    settings = Settings(download_dir=str(tmp_path))

    ctrl = AppController(win, mgr, store, settings, FFMPEG_TOOLS)  # type: ignore

    win.url_panel.url = "https://www.youtube.com/playlist?list=PL123456789"
    ctrl.on_start_clicked()

    # Playlist URLs must now be accepted and submitted
    assert mgr.submitted_req is not None
    assert win.current_ui_state == UiState.BUSY
    task_id = mgr.submitted_req.task_id

    pl_info = PlaylistProgress(
        index=2,
        count=5,
        item_title="Second Song",
        playlist_title="Test Playlist",
        completed=1,
        failed=0,
    )
    pl_evt = DownloadEvent(
        task_id=task_id,
        kind=EventKind.PLAYLIST,
        timestamp=101.0,
        message=pl_info.label,
        playlist=pl_info,
    )
    ctrl.handle_event(pl_evt)

    assert win.progress_panel.rendered_playlist_vm is not None
    assert win.progress_panel.rendered_playlist_vm.item_text == "Item 2/5: Second Song"
    assert "Item 2/5: Second Song" in win.status_bar.last_status

    prog_evt = DownloadEvent(
        task_id=task_id,
        kind=EventKind.PROGRESS,
        timestamp=102.0,
        stage=Stage.DOWNLOADING,
        progress=ProgressSnapshot(
            downloaded_bytes=500,
            total_bytes=1000,
            total_is_estimate=False,
            percent=50.0,
            speed_bps=1000.0,
            eta_seconds=0.5,
        ),
        playlist=pl_info,
    )
    ctrl.handle_event(prog_evt)

    assert win.progress_panel.rendered_vm is not None
    assert win.progress_panel.rendered_vm.percent_text == "50.0%"
    assert abs(win.progress_panel.rendered_playlist_vm.overall_value - (1.5 / 5.0)) < 0.001


def test_controller_clipboard_auto_detection(tmp_path: Path) -> None:
    win = FakeAppWindow(tmp_path)
    mgr = FakeManager()
    store = SettingsStore(tmp_path / "settings.json")
    settings = Settings(download_dir=str(tmp_path))

    ctrl = AppController(win, mgr, store, settings, FFMPEG_TOOLS)  # type: ignore

    # Non-URL text ignored
    assert ctrl.check_clipboard_text("hello world") is False

    # Supported YouTube URL captured
    yt_url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    assert ctrl.check_clipboard_text(yt_url) is True
    assert win.url_panel.get_url() == yt_url
    assert "URL captured from clipboard" in win.status_bar.last_status

    # Duplicate clipboard poll ignored
    assert ctrl.check_clipboard_text(yt_url) is False


def test_controller_pause_resume_and_auto_shutdown(tmp_path: Path) -> None:
    win = FakeAppWindow(tmp_path)
    mgr = FakeManager()
    store = SettingsStore(tmp_path / "settings.json")
    settings = Settings(download_dir=str(tmp_path))

    shutdown_executed = False
    shutdown_aborted = False

    def on_exec() -> None:
        nonlocal shutdown_executed
        shutdown_executed = True

    def on_abort() -> None:
        nonlocal shutdown_aborted
        shutdown_aborted = True

    ctrl = AppController(
        win,  # type: ignore
        mgr,  # type: ignore
        store,
        settings,
        FFMPEG_TOOLS,
        shutdown_executor=on_exec,
        shutdown_aborter=on_abort,
    )

    win.url_panel.url = "https://example.com/archive.zip"
    win.options_panel.set_shutdown_when_done(True)
    ctrl.on_start_clicked()
    assert win.current_ui_state == UiState.BUSY
    task_id = mgr.submitted_req.task_id  # type: ignore

    # Pause
    ctrl.on_pause_resume_clicked()
    assert mgr.paused_id == task_id
    assert win.current_ui_state == UiState.PAUSED

    # Resume
    ctrl.on_pause_resume_clicked()
    assert mgr.resumed_id == task_id
    assert win.current_ui_state == UiState.BUSY

    # Complete with shutdown_when_done enabled
    mgr.all_done = True
    ctrl.handle_event(
        DownloadEvent(
            task_id=task_id,
            kind=EventKind.STATE,
            timestamp=200.0,
            state=TaskState.COMPLETED,
            output_path=tmp_path / "archive.zip",
        )
    )
    assert shutdown_executed is True

    ctrl.abort_system_shutdown()
    assert shutdown_aborted is True


def test_controller_default_shutdown_no_double_delay_and_handles_oserror(
    monkeypatch: Any,
) -> None:
    import os
    import subprocess

    calls: list[tuple[list[str], dict[str, Any]]] = []

    def fake_popen(cmd: list[str], **kwargs: Any) -> object:
        calls.append((cmd, kwargs))
        return object()

    monkeypatch.setattr(subprocess, "Popen", fake_popen)

    AppController._default_shutdown_os()
    assert len(calls) == 1
    cmd, kwargs = calls[0]
    if os.name == "nt":
        assert cmd == ["shutdown", "/s", "/t", "0"]
        assert kwargs.get("creationflags") == subprocess.CREATE_NO_WINDOW
    else:
        assert cmd == ["shutdown", "-h", "now"]

    def failing_popen(_cmd: list[str], **_kwargs: Any) -> object:
        raise OSError("shutdown binary unavailable")

    monkeypatch.setattr(subprocess, "Popen", failing_popen)
    # Must not raise
    AppController._default_shutdown_os()
    AppController._default_abort_shutdown_os()


def test_controller_recheck_tools_uses_app_root(monkeypatch: Any, tmp_path: Path) -> None:
    import queue

    win = FakeAppWindow(tmp_path)
    mgr = FakeManager()
    mgr.events = queue.Queue()  # type: ignore[attr-defined]
    store = SettingsStore(tmp_path / "settings.json")
    settings = Settings(download_dir=str(tmp_path))

    seen_roots: list[Path] = []

    def fake_locate(
        settings_override: str | None = None,
        *,
        app_root: Path,
        aria2c_override: str | None = None,
    ) -> ToolStatus:
        seen_roots.append(app_root)
        return FFMPEG_TOOLS

    monkeypatch.setattr("idm.gui.controller.locate_tools", fake_locate)

    custom_root = tmp_path / "app_bundle"
    ctrl = AppController(
        win,  # type: ignore
        mgr,  # type: ignore
        store,
        settings,
        FFMPEG_TOOLS,
        app_root=custom_root,
    )
    ctrl.on_recheck_tools_clicked()

    msg = mgr.events.get(timeout=3.0)  # type: ignore[attr-defined]
    assert seen_roots == [custom_root]
    ctrl.handle_event(msg)
    assert "Tools re-checked" in win.status_bar.last_status


def test_controller_guards_invalid_download_dir_setting(tmp_path: Path) -> None:
    win = FakeAppWindow(tmp_path)
    mgr = FakeManager()
    store = SettingsStore(tmp_path / "settings.json")
    settings = Settings(download_dir="")
    settings.download_dir = None  # type: ignore[assignment]

    AppController(win, mgr, store, settings, FFMPEG_TOOLS)  # type: ignore
    assert win.destination_panel.get_path() == Path.home() / "Downloads"
