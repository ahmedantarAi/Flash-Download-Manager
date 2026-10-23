"""Unit tests for format selector, options mapping, and fallback warning generation."""

from idm.core.format_selector import (
    build_audio_plan,
    build_video_plan,
    describe_selection,
    fallback_warning,
)
from idm.core.models import (
    AudioOptions,
    Container,
    FrameRate,
    MediaInfo,
    Mp3Bitrate,
    Resolution,
    VideoOptions,
)


def test_build_video_plan_standard() -> None:
    opts = VideoOptions(resolution=Resolution.P1080, fps=FrameRate.FPS60, container=Container.MP4)
    plan = build_video_plan(opts, ffmpeg_available=True)

    assert plan.format.startswith("bv*[height<=1080][fps<=65]+ba/")
    assert plan.format_sort[0] == "res:1080"
    assert "fps:60" in plan.format_sort
    assert plan.merge_output_format == "mp4"
    assert any(p.get("key") == "FFmpegMetadata" for p in plan.postprocessors)


def test_build_video_plan_degraded_no_ffmpeg() -> None:
    opts = VideoOptions(resolution=Resolution.P720, fps=FrameRate.FPS30)
    plan = build_video_plan(opts, ffmpeg_available=False)

    assert "+" not in plan.format
    assert plan.format == "b[height<=720]/b"
    assert plan.merge_output_format is None
    assert plan.postprocessors == []


def test_build_audio_plan() -> None:
    opts = AudioOptions(bitrate=Mp3Bitrate.K320, embed_metadata=True, embed_thumbnail=True)
    plan = build_audio_plan(opts)

    keys = [p["key"] for p in plan.postprocessors]
    assert "FFmpegExtractAudio" in keys
    assert "EmbedThumbnail" in keys
    assert keys.index("FFmpegExtractAudio") < keys.index("EmbedThumbnail")

    extract_pp = next(p for p in plan.postprocessors if p["key"] == "FFmpegExtractAudio")
    assert extract_pp["preferredquality"] == "320"
    assert plan.extra_opts.get("writethumbnail") is True


def test_describe_selection() -> None:
    info = {
        "title": "Test Title",
        "_filename": "test.mp4",
        "requested_formats": [
            {"vcodec": "avc1.640028", "height": 1080, "fps": 60, "acodec": "none"},
            {"vcodec": "none", "acodec": "mp4a.40.2"},
        ],
    }
    media = describe_selection(info)
    assert media.title == "Test Title"
    assert media.selected_height == 1080
    assert media.selected_fps == 60.0
    assert media.selected_vcodec == "avc1.640028"
    assert media.selected_acodec == "mp4a.40.2"


def test_fallback_warning() -> None:
    req = VideoOptions(resolution=Resolution.P1080, fps=FrameRate.FPS60)

    # Resolution degraded: 1080 requested, got 720
    sel_720 = MediaInfo(selected_height=720, selected_fps=60.0)
    w_res = fallback_warning(req, sel_720)
    assert w_res == "Requested 1080p is not available; downloading 720p instead."

    # FPS degraded: 60 requested, got 30 at 1080p
    sel_30 = MediaInfo(selected_height=1080, selected_fps=30.0)
    w_fps = fallback_warning(req, sel_30)
    assert w_fps == "60 fps not available at 1080p; downloading 30 fps."

    # Satisfied: 1080p at 60 fps
    sel_exact = MediaInfo(selected_height=1080, selected_fps=59.94)
    assert fallback_warning(req, sel_exact) is None


def test_build_video_plan_with_subtitles() -> None:
    opts = VideoOptions(resolution=Resolution.P1080, download_subtitles=True)
    plan = build_video_plan(opts, ffmpeg_available=True)

    assert plan.extra_opts["writesubtitles"] is True
    assert plan.extra_opts["writeautomaticsub"] is True
    assert plan.extra_opts["subtitleslangs"] == ["all", "-live_chat"]
    assert plan.extra_opts["subtitlesformat"] == "srt"
    assert any(
        p.get("key") == "FFmpegSubtitlesConvertor" and p.get("format") == "srt"
        for p in plan.postprocessors
    )
