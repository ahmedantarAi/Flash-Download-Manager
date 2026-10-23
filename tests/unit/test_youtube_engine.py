"""Unit and mock tests for YouTubeEngine."""

from pathlib import Path
from typing import Any

import pytest

from idm.core.cancellation import CancelToken
from idm.core.errors import (
    DownloadCancelledError,
    DownloadError,
    DownloadPausedError,
    ErrorCode,
)
from idm.core.models import (
    AudioOptions,
    DownloadEvent,
    DownloadMode,
    DownloadRequest,
    EventKind,
    FrameRate,
    Mp3Bitrate,
    Resolution,
    Stage,
    TaskState,
    VideoOptions,
)
from idm.core.youtube_engine import YouTubeEngine
from idm.utils.settings_store import Settings
from idm.utils.tool_locator import ToolInfo, ToolStatus, locate_tools

DUMMY_INFO = ToolInfo("dummy", None, None, None)
DUMMY_TOOLS = ToolStatus(DUMMY_INFO, DUMMY_INFO, DUMMY_INFO)
FFMPEG_INFO = ToolInfo("ffmpeg", Path("C:/ffmpeg/bin/ffmpeg.exe"), "7.1", None)
ARIA2_INFO = ToolInfo("aria2c", Path("C:/aria2/aria2c.exe"), "1.37.0", None)
FFMPEG_TOOLS = ToolStatus(FFMPEG_INFO, FFMPEG_INFO, DUMMY_INFO)
TURBO_TOOLS = ToolStatus(FFMPEG_INFO, FFMPEG_INFO, DUMMY_INFO, aria2c=ARIA2_INFO)


class FakeYoutubeDL:
    def __init__(
        self,
        opts: dict[str, Any],
        hook_replay: list[tuple[str, dict[str, Any]]] | None = None,
    ) -> None:
        self.opts = opts
        self.hook_replay = hook_replay or []
        self.progress_hooks = opts.get("progress_hooks", [])
        self.postprocessor_hooks = opts.get("postprocessor_hooks", [])
        self.extracted_info: dict[str, Any] = {}

    def __enter__(self) -> "FakeYoutubeDL":
        return self

    def __exit__(self, *args: object) -> None:
        pass

    def extract_info(self, url: str, download: bool = False) -> dict[str, Any]:
        return self.extracted_info

    def process_ie_result(self, info: dict[str, Any], download: bool = True) -> None:
        # Replay registered progress and postprocessor hooks
        for hook_type, d in self.hook_replay:
            if hook_type == "progress":
                for ph in self.progress_hooks:
                    ph(d)
            elif hook_type == "postprocess":
                for pph in self.postprocessor_hooks:
                    pph(d)


def test_youtube_audio_missing_ffmpeg(tmp_path: Path) -> None:
    events: list[DownloadEvent] = []
    req = DownloadRequest(
        url="https://youtube.com/watch?v=123",
        destination=tmp_path,
        mode=DownloadMode.AUDIO,
        audio=AudioOptions(bitrate=Mp3Bitrate.K320),
    )
    cancel = CancelToken()
    # DUMMY_TOOLS does not have ffmpeg
    engine = YouTubeEngine(req, events.append, cancel, DUMMY_TOOLS)

    with pytest.raises(DownloadError) as exc_info:
        engine.run()

    assert exc_info.value.code == ErrorCode.FFMPEG_MISSING


def test_youtube_is_live_not_supported(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    events: list[DownloadEvent] = []
    req = DownloadRequest(
        url="https://youtube.com/watch?v=123",
        destination=tmp_path,
        mode=DownloadMode.VIDEO,
    )
    cancel = CancelToken()
    engine = YouTubeEngine(req, events.append, cancel, FFMPEG_TOOLS)

    fake_ydl = FakeYoutubeDL({})
    fake_ydl.extracted_info = {"id": "123", "title": "Live Stream", "is_live": True}

    monkeypatch.setattr(
        "idm.core.youtube_engine.YoutubeDL",
        lambda opts: fake_ydl,
    )

    with pytest.raises(DownloadError) as exc_info:
        engine.run()

    assert exc_info.value.code == ErrorCode.LIVE_NOT_SUPPORTED


def test_youtube_stream_aggregation_and_postprocessing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    events: list[DownloadEvent] = []
    req = DownloadRequest(
        url="https://youtube.com/watch?v=testvid",
        destination=tmp_path,
        mode=DownloadMode.VIDEO,
        video=VideoOptions(),
    )
    cancel = CancelToken()
    engine = YouTubeEngine(req, events.append, cancel, FFMPEG_TOOLS)

    out_file = tmp_path / "testvid.mp4"
    out_file.write_text("merged video")

    replays: list[tuple[str, dict[str, Any]]] = [
        # Stream 1 (Video): 50%
        (
            "progress",
            {
                "status": "downloading",
                "info_dict": {"format_id": "137", "vcodec": "avc1"},
                "downloaded_bytes": 500,
                "total_bytes": 1000,
                "speed": 1000.0,
                "eta": 1.0,
            },
        ),
        # Stream 1 Finished
        (
            "progress",
            {
                "status": "finished",
                "info_dict": {"format_id": "137", "vcodec": "avc1"},
                "total_bytes": 1000,
            },
        ),
        # Stream 2 (Audio): 50%
        (
            "progress",
            {
                "status": "downloading",
                "info_dict": {"format_id": "140", "vcodec": "none", "acodec": "mp4a"},
                "downloaded_bytes": 500,
                "total_bytes": 1000,
                "speed": 1000.0,
                "eta": 1.0,
            },
        ),
        # Stream 2 Finished
        (
            "progress",
            {
                "status": "finished",
                "info_dict": {"format_id": "140", "vcodec": "none", "acodec": "mp4a"},
                "total_bytes": 1000,
            },
        ),
        # Postprocessor: Merger started
        ("postprocess", {"status": "started", "postprocessor": "Merger"}),
        # Postprocessor: MoveFiles finished
        (
            "postprocess",
            {
                "status": "finished",
                "postprocessor": "MoveFiles",
                "info_dict": {"filepath": str(out_file)},
            },
        ),
    ]

    fake_ydl = FakeYoutubeDL({}, hook_replay=replays)
    fake_ydl.extracted_info = {
        "id": "testvid",
        "title": "Test Video Title",
        "requested_formats": [
            {"format_id": "137", "vcodec": "avc1", "height": 1080, "fps": 30, "filesize": 1000},
            {"format_id": "140", "vcodec": "none", "acodec": "mp4a", "filesize": 1000},
        ],
    }

    monkeypatch.setattr(
        "idm.core.youtube_engine.YoutubeDL",
        lambda opts: FakeYoutubeDL(opts, hook_replay=replays),
    )
    # Ensure extract_info returns the requested_formats
    def fake_ydl_factory(opts: dict[str, Any]) -> FakeYoutubeDL:
        instance = FakeYoutubeDL(opts, hook_replay=replays)
        instance.extracted_info = fake_ydl.extracted_info
        return instance

    monkeypatch.setattr("idm.core.youtube_engine.YoutubeDL", fake_ydl_factory)

    result_path = engine.run()
    assert result_path == out_file

    # Verify stage progression includes MERGING
    stages = [e.stage for e in events if e.stage]
    assert Stage.MERGING in stages
    assert TaskState.POSTPROCESSING in [e.state for e in events if e.state]

    # Verify progress aggregation
    progs = [e.progress for e in events if e.kind == EventKind.PROGRESS and e.progress]
    assert len(progs) > 0


def test_youtube_cancellation_during_hook(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    events: list[DownloadEvent] = []
    req = DownloadRequest(
        url="https://youtube.com/watch?v=123",
        destination=tmp_path,
        mode=DownloadMode.VIDEO,
    )
    cancel = CancelToken()
    engine = YouTubeEngine(req, events.append, cancel, FFMPEG_TOOLS)

    def hook_with_cancel(opts: dict[str, Any]) -> FakeYoutubeDL:
        fake = FakeYoutubeDL(opts)
        fake.extracted_info = {"id": "123", "title": "Test Video"}
        # Cancel right before process_ie_result calls hooks
        def process_ie_cancel(info: dict[str, Any], download: bool = True) -> None:
            cancel.cancel()
            for ph in fake.progress_hooks:
                ph({"status": "downloading", "downloaded_bytes": 10})
        fake.process_ie_result = process_ie_cancel  # type: ignore
        return fake

    monkeypatch.setattr("idm.core.youtube_engine.YoutubeDL", hook_with_cancel)

    with pytest.raises(DownloadCancelledError):
        engine.run()


def test_youtube_playlist_extract_flat_and_item_iteration(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    events: list[DownloadEvent] = []
    req = DownloadRequest(
        url="https://www.youtube.com/playlist?list=PL_TEST_123",
        destination=tmp_path,
        mode=DownloadMode.VIDEO,
        video=VideoOptions(resolution=Resolution.P720, fps=FrameRate.FPS60),
    )
    cancel = CancelToken()
    engine = YouTubeEngine(req, events.append, cancel, FFMPEG_TOOLS)

    captured_opts: list[dict[str, Any]] = []
    processed_urls: list[str] = []

    def fake_ydl_factory(opts: dict[str, Any]) -> FakeYoutubeDL:
        captured_opts.append(opts)
        fake = FakeYoutubeDL(opts)

        def extract_info(url: str, download: bool = False) -> dict[str, Any]:
            if opts.get("extract_flat") is True:
                return {
                    "_type": "playlist",
                    "id": "PL_TEST_123",
                    "title": "Sample Playlist",
                    "entries": [
                        {"id": "v1", "title": "First Video", "url": "https://www.youtube.com/watch?v=v1"},
                        {"id": "v2", "title": "Second Video", "url": "https://www.youtube.com/watch?v=v2"},
                        {"id": "v3", "title": "Third Video", "url": "https://www.youtube.com/watch?v=v3"},
                    ],
                }
            vid_id = url.split("v=")[-1]
            processed_urls.append(url)
            return {
                "id": vid_id,
                "title": f"Title {vid_id}",
                "requested_formats": [
                    {"format_id": "136", "vcodec": "avc1", "height": 720, "fps": 60, "filesize": 500}
                ],
            }

        def process_ie_result(info: dict[str, Any], download: bool = True) -> None:
            vid_id = info["id"]
            out_file = tmp_path / f"{vid_id}.mp4"
            out_file.write_text("video data")
            for ph in fake.progress_hooks:
                ph(
                    {
                        "status": "downloading",
                        "info_dict": {"format_id": "136", "vcodec": "avc1"},
                        "downloaded_bytes": 500,
                        "total_bytes": 500,
                        "speed": 1000.0,
                        "eta": 0.0,
                    }
                )
            for pph in fake.postprocessor_hooks:
                pph(
                    {
                        "status": "finished",
                        "postprocessor": "MoveFiles",
                        "info_dict": {"filepath": str(out_file)},
                    }
                )

        fake.extract_info = extract_info  # type: ignore
        fake.process_ie_result = process_ie_result  # type: ignore
        return fake

    monkeypatch.setattr("idm.core.youtube_engine.YoutubeDL", fake_ydl_factory)

    out_folder = engine.run()
    assert out_folder.is_dir()

    # 1st call is flat playlist extraction; next 3 calls are per-item downloads
    assert len(captured_opts) == 4
    assert captured_opts[0].get("extract_flat") is True
    for item_opts in captured_opts[1:]:
        assert "height<=720" in item_opts["format"]
        assert "fps:60" in item_opts["format_sort"]

    assert len(processed_urls) == 3

    playlist_events = [e for e in events if e.kind == EventKind.PLAYLIST]
    labels = [e.message for e in playlist_events]
    assert "Item 1/3: First Video" in labels
    assert "Item 2/3: Second Video" in labels
    assert "Item 3/3: Third Video" in labels
    assert any("Playlist finished: 3/3 downloaded" in (m or "") for m in labels)

    # Progress events also carry playlist context
    prog_events = [e for e in events if e.kind == EventKind.PROGRESS and e.playlist is not None]
    assert len(prog_events) >= 3
    assert prog_events[0].playlist.count == 3  # type: ignore


def test_youtube_playlist_cancellation_between_items(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    req = DownloadRequest(
        url="https://www.youtube.com/playlist?list=PL_CANCEL",
        destination=tmp_path,
        mode=DownloadMode.VIDEO,
    )
    cancel = CancelToken()
    downloaded_items: list[str] = []

    def on_event(evt: DownloadEvent) -> None:
        # Cancel right after item 1 completes and item 2 is announced
        if evt.kind == EventKind.PLAYLIST and evt.playlist and evt.playlist.index == 2:
            cancel.cancel()

    engine = YouTubeEngine(req, on_event, cancel, FFMPEG_TOOLS)

    def fake_ydl_factory(opts: dict[str, Any]) -> FakeYoutubeDL:
        fake = FakeYoutubeDL(opts)

        def extract_info(url: str, download: bool = False) -> dict[str, Any]:
            if opts.get("extract_flat") is True:
                return {
                    "_type": "playlist",
                    "id": "PL_CANCEL",
                    "title": "Cancelable Playlist",
                    "entries": [
                        {"id": "v1", "title": "Video 1"},
                        {"id": "v2", "title": "Video 2"},
                    ],
                }
            vid_id = url.split("v=")[-1]
            return {"id": vid_id, "title": f"Title {vid_id}"}

        def process_ie_result(info: dict[str, Any], download: bool = True) -> None:
            vid_id = info["id"]
            downloaded_items.append(vid_id)
            out_file = tmp_path / f"{vid_id}.mp4"
            out_file.write_text("data")
            for pph in fake.postprocessor_hooks:
                pph(
                    {
                        "status": "finished",
                        "postprocessor": "MoveFiles",
                        "info_dict": {"filepath": str(out_file)},
                    }
                )

        fake.extract_info = extract_info  # type: ignore
        fake.process_ie_result = process_ie_result  # type: ignore
        return fake

    monkeypatch.setattr("idm.core.youtube_engine.YoutubeDL", fake_ydl_factory)

    with pytest.raises(DownloadCancelledError):
        engine.run()

    # Item 1 finished, Item 2 was aborted before downloading
    assert downloaded_items == ["v1"]


def test_youtube_playlist_empty_raises(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    events: list[DownloadEvent] = []
    req = DownloadRequest(
        url="https://www.youtube.com/playlist?list=PL_EMPTY",
        destination=tmp_path,
        mode=DownloadMode.VIDEO,
    )
    cancel = CancelToken()
    engine = YouTubeEngine(req, events.append, cancel, FFMPEG_TOOLS)

    def fake_ydl_factory(opts: dict[str, Any]) -> FakeYoutubeDL:
        fake = FakeYoutubeDL(opts)
        fake.extracted_info = {"_type": "playlist", "id": "PL_EMPTY", "entries": []}
        return fake

    monkeypatch.setattr("idm.core.youtube_engine.YoutubeDL", fake_ydl_factory)

    with pytest.raises(DownloadError) as exc_info:
        engine.run()

    assert exc_info.value.code == ErrorCode.PLAYLIST_EMPTY


def test_youtube_selective_playlist_downloading(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    events: list[DownloadEvent] = []
    req = DownloadRequest(
        url="https://www.youtube.com/playlist?list=PL_SELECTIVE",
        destination=tmp_path,
        mode=DownloadMode.VIDEO,
        playlist_range="1, 3-4",
        speed_limit_bps=500 * 1024,
        download_subtitles=True,
    )
    cancel = CancelToken()
    engine = YouTubeEngine(req, events.append, cancel, FFMPEG_TOOLS)

    downloaded_ids: list[str] = []
    captured_item_opts: list[dict[str, Any]] = []

    def fake_ydl_factory(opts: dict[str, Any]) -> FakeYoutubeDL:
        fake = FakeYoutubeDL(opts)

        def extract_info(url: str, download: bool = False) -> dict[str, Any]:
            if opts.get("extract_flat") is True:
                return {
                    "_type": "playlist",
                    "id": "PL_SELECTIVE",
                    "title": "Selective Playlist",
                    "entries": [
                        {"id": "v1", "title": "Track 1"},
                        {"id": "v2", "title": "Track 2"},
                        {"id": "v3", "title": "Track 3"},
                        {"id": "v4", "title": "Track 4"},
                        {"id": "v5", "title": "Track 5"},
                    ],
                }
            captured_item_opts.append(opts)
            vid_id = url.split("v=")[-1]
            return {"id": vid_id, "title": f"Track {vid_id}"}

        def process_ie_result(info: dict[str, Any], download: bool = True) -> None:
            vid_id = info["id"]
            downloaded_ids.append(vid_id)
            out_file = tmp_path / f"{vid_id}.mp4"
            out_file.write_text("video")
            for pph in fake.postprocessor_hooks:
                pph(
                    {
                        "status": "finished",
                        "postprocessor": "MoveFiles",
                        "info_dict": {"filepath": str(out_file)},
                    }
                )

        fake.extract_info = extract_info  # type: ignore
        fake.process_ie_result = process_ie_result  # type: ignore
        return fake

    monkeypatch.setattr("idm.core.youtube_engine.YoutubeDL", fake_ydl_factory)

    engine.run()

    # Only items 1, 3, and 4 were downloaded
    assert downloaded_ids == ["v1", "v3", "v4"]

    # Check ratelimit and subtitle options were passed to yt-dlp
    assert all(o.get("ratelimit") == 500 * 1024 for o in captured_item_opts)
    assert all(o.get("writesubtitles") is True for o in captured_item_opts)
    assert all(o.get("subtitleslangs") == ["all", "-live_chat"] for o in captured_item_opts)

    # Check selective playlist telemetry messages
    pl_messages = [e.message or "" for e in events if e.kind == EventKind.PLAYLIST]
    assert any("Processing 1 of 3 selected items: Track 1" in m for m in pl_messages)
    assert any("Processing 2 of 3 selected items: Track 3" in m for m in pl_messages)
    assert any("Processing 3 of 3 selected items: Track 4" in m for m in pl_messages)


def test_youtube_pause_retains_part_files(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    events: list[DownloadEvent] = []
    req = DownloadRequest(
        url="https://youtube.com/watch?v=pausevid",
        destination=tmp_path,
        mode=DownloadMode.VIDEO,
    )
    cancel = CancelToken()
    engine = YouTubeEngine(req, events.append, cancel, FFMPEG_TOOLS)

    part_file = tmp_path / "pausevid [pausevid].mp4.part"
    part_file.write_bytes(b"partial_bytes")

    def hook_with_pause(opts: dict[str, Any]) -> FakeYoutubeDL:
        fake = FakeYoutubeDL(opts)
        fake.extracted_info = {"id": "pausevid", "title": "Paused Video"}

        def process_ie_pause(info: dict[str, Any], download: bool = True) -> None:
            cancel.pause()
            for ph in fake.progress_hooks:
                ph({"status": "downloading", "downloaded_bytes": 13})

        fake.process_ie_result = process_ie_pause  # type: ignore
        return fake

    monkeypatch.setattr("idm.core.youtube_engine.YoutubeDL", hook_with_pause)

    with pytest.raises(DownloadPausedError):
        engine.run()

    # .part file must be retained on disk when paused!
    assert part_file.exists()
    assert any(e.state == TaskState.PAUSED for e in events if e.kind == EventKind.STATE)


def test_youtube_turbo_injects_aria2c_when_active_and_omits_when_inactive(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    out_file = tmp_path / "turbovid [turbovid].mp4"
    out_file.write_text("video")

    captured_opts: list[dict[str, Any]] = []

    def fake_ydl_factory(opts: dict[str, Any]) -> FakeYoutubeDL:
        captured_opts.append(opts)
        fake = FakeYoutubeDL(
            opts,
            hook_replay=[
                (
                    "postprocess",
                    {
                        "status": "finished",
                        "postprocessor": "MoveFiles",
                        "info_dict": {"filepath": str(out_file)},
                    },
                )
            ],
        )
        fake.extracted_info = {"id": "turbovid", "title": "Turbo Video"}
        return fake

    monkeypatch.setattr("idm.core.youtube_engine.YoutubeDL", fake_ydl_factory)

    # 1. Turbo active (TURBO_TOOLS + turbo=True)
    req_on = DownloadRequest(
        url="https://youtube.com/watch?v=turbovid",
        destination=tmp_path,
        mode=DownloadMode.VIDEO,
        turbo=True,
    )
    engine_on = YouTubeEngine(req_on, lambda _e: None, CancelToken(), TURBO_TOOLS)
    engine_on.run()

    assert captured_opts[-1].get("external_downloader") == "aria2c"
    aria2_args = captured_opts[-1].get("external_downloader_args", {}).get("aria2c", [])
    assert "-s" in aria2_args and "16" in aria2_args
    assert "-x" in aria2_args
    assert "--file-allocation=none" in aria2_args

    # 2. Turbo explicitly disabled via request.turbo=False
    req_off = DownloadRequest(
        url="https://youtube.com/watch?v=turbovid",
        destination=tmp_path,
        mode=DownloadMode.VIDEO,
        turbo=False,
    )
    engine_off = YouTubeEngine(req_off, lambda _e: None, CancelToken(), TURBO_TOOLS)
    engine_off.run()

    assert "external_downloader" not in captured_opts[-1]
    assert "external_downloader_args" not in captured_opts[-1]

    # 3. Turbo enabled in request, but aria2c missing from ToolStatus
    engine_missing = YouTubeEngine(req_on, lambda _e: None, CancelToken(), FFMPEG_TOOLS)
    engine_missing.run()

    assert "external_downloader" not in captured_opts[-1]

    # 4. Turbo disabled in Settings when request.turbo is None
    req_default = DownloadRequest(
        url="https://youtube.com/watch?v=turbovid",
        destination=tmp_path,
        mode=DownloadMode.AUDIO,
    )
    engine_settings_off = YouTubeEngine(
        req_default,
        lambda _e: None,
        CancelToken(),
        TURBO_TOOLS,
        settings=Settings(turbo_enabled=False),
    )
    engine_settings_off.run()
    assert "external_downloader" not in captured_opts[-1]


def test_youtube_turbo_automatic_native_fallback_on_aria2_rejection(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    events: list[DownloadEvent] = []
    out_file = tmp_path / "fallbackvid [fallbackvid].mp4"
    out_file.write_text("video")

    process_calls: list[str | None] = []

    def fake_ydl_factory(opts: dict[str, Any]) -> FakeYoutubeDL:
        fake = FakeYoutubeDL(opts)
        fake.extracted_info = {"id": "fallbackvid", "title": "Fallback Video"}

        def process_ie_result(info: dict[str, Any], download: bool = True) -> None:
            ext_dl = opts.get("external_downloader")
            process_calls.append(ext_dl)
            if ext_dl == "aria2c":
                raise RuntimeError("ERROR: aria2c exited with code 1")
            for pph in fake.postprocessor_hooks:
                pph(
                    {
                        "status": "finished",
                        "postprocessor": "MoveFiles",
                        "info_dict": {"filepath": str(out_file)},
                    }
                )

        fake.process_ie_result = process_ie_result  # type: ignore
        return fake

    monkeypatch.setattr("idm.core.youtube_engine.YoutubeDL", fake_ydl_factory)

    req = DownloadRequest(
        url="https://youtube.com/watch?v=fallbackvid",
        destination=tmp_path,
        mode=DownloadMode.VIDEO,
        turbo=True,
    )
    engine = YouTubeEngine(req, events.append, CancelToken(), TURBO_TOOLS)
    result = engine.run()

    assert result == out_file
    # First attempt used aria2c, second attempt fell back to native (None)
    assert process_calls == ["aria2c", None]
    warnings = [e.message or "" for e in events if e.kind == EventKind.WARNING]
    assert any("falling back to native downloader" in w.lower() for w in warnings)


@pytest.mark.network
def test_youtube_network_real_download(tmp_path: Path) -> None:
    """Network test: downloads 'Me at the zoo' (short Creative-Commons public video)."""
    events: list[DownloadEvent] = []
    real_tools = locate_tools(app_root=Path("."))
    # 19-second video, max resolution 240p
    req = DownloadRequest(
        url="https://www.youtube.com/watch?v=jNQXAC9IVRw",
        destination=tmp_path,
        mode=DownloadMode.VIDEO,
        video=VideoOptions(resolution=Resolution.P1080),
    )
    cancel = CancelToken()
    engine = YouTubeEngine(req, events.append, cancel, real_tools)

    out_file = engine.run()
    assert out_file.is_file()
    assert out_file.stat().st_size > 50000

    # Verify fallback warning was emitted because requested 1080p > available 240p
    warnings = [e.message for e in events if e.kind == EventKind.WARNING]
    assert any("Requested 1080p is not available" in str(w) for w in warnings)
