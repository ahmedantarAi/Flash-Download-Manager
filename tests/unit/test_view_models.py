"""Unit tests for GUI ViewModels and data representations."""

from idm.core.models import (
    DownloadEvent,
    EventKind,
    PlaylistProgress,
    ProgressSnapshot,
    Stage,
    TaskState,
)
from idm.gui.theme import (
    COLOR_BG_CARD,
    COLOR_BG_INPUT,
    COLOR_BG_SIDEBAR,
    COLOR_BG_WINDOW,
    COLOR_BORDER,
    COLOR_PRIMARY_ACCENT,
    COLOR_STATUS_DANGER,
    COLOR_STATUS_SUCCESS,
    COLOR_STATUS_WARNING,
    COLOR_TEXT_MAIN,
    COLOR_TEXT_MUTED,
)
from idm.gui.view_models import (
    LABEL_TO_MODE,
    MODE_LABELS,
    PlaylistViewModel,
    ProgressViewModel,
)
from idm.gui.widgets.sidebar import NavSection


def test_progress_view_model_determinate() -> None:
    snap = ProgressSnapshot(
        downloaded_bytes=423 * 1024,
        total_bytes=1000 * 1024,
        total_is_estimate=False,
        percent=42.3,
        speed_bps=1024 * 1024 * 2.5,
        eta_seconds=45.0,
        stream_index=1,
        stream_count=1,
    )
    evt = DownloadEvent(
        task_id="t1",
        kind=EventKind.PROGRESS,
        timestamp=100.0,
        stage=Stage.DOWNLOADING,
        progress=snap,
    )
    vm = ProgressViewModel.from_event(evt)

    assert vm.bar_mode == "determinate"
    assert abs(vm.bar_value - 0.423) < 0.001
    assert vm.percent_text == "42.3%"
    assert "2.5 MiB/s" in vm.speed_text
    assert "45s" in vm.eta_text
    assert vm.stage_text == "Downloading"


def test_progress_view_model_indeterminate_unknown_total() -> None:
    snap = ProgressSnapshot(
        downloaded_bytes=120 * 1024 * 1024,
        total_bytes=None,
        total_is_estimate=False,
        percent=None,
        speed_bps=1024 * 1024 * 3.0,
        eta_seconds=None,
        stream_index=1,
        stream_count=1,
    )
    evt = DownloadEvent(
        task_id="t1",
        kind=EventKind.PROGRESS,
        timestamp=100.0,
        stage=Stage.DOWNLOADING,
        progress=snap,
    )
    vm = ProgressViewModel.from_event(evt)

    assert vm.bar_mode == "indeterminate"
    assert vm.percent_text == ""
    assert "120.0 MiB downloaded" in vm.size_text


def test_progress_view_model_postprocessing_state() -> None:
    evt = DownloadEvent(
        task_id="t1",
        kind=EventKind.STATE,
        timestamp=100.0,
        state=TaskState.POSTPROCESSING,
        stage=Stage.MERGING,
    )
    vm = ProgressViewModel.from_event(evt)

    assert vm.bar_mode == "indeterminate"
    assert "Merging streams (ffmpeg)" in vm.stage_text


def test_progress_view_model_multi_stream_text() -> None:
    snap = ProgressSnapshot(
        downloaded_bytes=500,
        total_bytes=1000,
        total_is_estimate=False,
        percent=50.0,
        speed_bps=100.0,
        eta_seconds=5.0,
        stream_index=1,
        stream_count=2,
    )
    evt = DownloadEvent(
        task_id="t1",
        kind=EventKind.PROGRESS,
        timestamp=100.0,
        stage=Stage.DOWNLOADING_VIDEO,
        progress=snap,
    )
    vm = ProgressViewModel.from_event(evt)

    assert "(1/2)" in vm.stage_text


def test_mode_labels_bidirectional() -> None:
    for mode, label in MODE_LABELS.items():
        assert LABEL_TO_MODE[label] == mode


def test_playlist_view_model_active_item() -> None:
    pl = PlaylistProgress(
        index=4,
        count=20,
        item_title="Video Title",
        playlist_title="Favorites",
        completed=3,
        failed=0,
    )
    assert pl.label == "Item 4/20: Video Title"
    vm = PlaylistViewModel.from_progress(pl, item_fraction=0.5)

    assert vm.title_text == "Playlist: Favorites"
    assert vm.item_text == "Item 4/20: Video Title"
    assert abs(vm.overall_value - (3.5 / 20.0)) < 0.001
    assert "3 done" in vm.overall_text


def test_playlist_view_model_finished_with_skipped() -> None:
    pl = PlaylistProgress(
        index=5,
        count=5,
        item_title=None,
        playlist_title="Study Mix",
        completed=4,
        failed=1,
    )
    vm = PlaylistViewModel.from_progress(pl, item_fraction=0.0)

    assert vm.overall_value == 1.0
    assert vm.item_text == "Finished 5/5 items"
    assert "4 done" in vm.overall_text
    assert "1 skipped" in vm.overall_text


def test_design_system_color_tokens_and_nav_sections() -> None:
    assert COLOR_BG_WINDOW == "#141416"
    assert COLOR_BG_SIDEBAR == "#1c1c1f"
    assert COLOR_BG_CARD == "#232326"
    assert COLOR_BG_INPUT == "#18181b"
    assert COLOR_BORDER == "#303034"
    assert COLOR_PRIMARY_ACCENT == "#0a84ff"
    assert COLOR_TEXT_MAIN == "#f4f4f6"
    assert COLOR_TEXT_MUTED == "#8e8e93"
    assert COLOR_STATUS_SUCCESS == "#30d158"
    assert COLOR_STATUS_WARNING == "#ff9f0a"
    assert COLOR_STATUS_DANGER == "#ff453a"

    assert [s.value for s in NavSection] == ["active", "queue", "completed", "settings"]
