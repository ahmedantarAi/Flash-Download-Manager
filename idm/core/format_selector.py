"""Pure format selection and fallback planning for yt-dlp."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Final

from idm.core.models import (
    AudioOptions,
    Container,
    FrameRate,
    MediaInfo,
    Resolution,
    VideoOptions,
)

ARIA2C_DEFAULT_ARGS: Final[list[str]] = [
    "-s",
    "16",  # Split file into 16 concurrent pieces
    "-x",
    "16",  # Max connections per server
    "-k",
    "1M",  # 1MB min segment size
    "--file-allocation=none",  # Skip pre-allocation latency
    "--summary-interval=0",  # Clean stdout output
    "--retry-wait=2",
    "--max-tries=5",
]


def aria2_external_downloader_opts() -> dict[str, Any]:
    """Return yt-dlp options dictionary enabling aria2c 16-connection acceleration."""
    return {
        "external_downloader": "aria2c",
        "external_downloader_args": {
            "aria2c": list(ARIA2C_DEFAULT_ARGS),
        },
    }


@dataclass(frozen=True, slots=True)
class YtdlpFormatPlan:
    format: str
    format_sort: list[str]
    merge_output_format: str | None
    postprocessors: list[dict[str, Any]]
    extra_opts: dict[str, Any]


def build_video_plan(
    opts: VideoOptions,
    *,
    ffmpeg_available: bool = True,
    download_subtitles: bool = False,
    use_aria2c: bool = False,
) -> YtdlpFormatPlan:
    """Build yt-dlp format selector and postprocessors for video mode."""
    h = opts.resolution.value
    f = opts.fps.value
    want_subs = opts.download_subtitles or download_subtitles

    extra_opts: dict[str, Any] = {}
    if want_subs:
        extra_opts.update(
            {
                "writesubtitles": True,
                "writeautomaticsub": True,
                "subtitleslangs": ["all", "-live_chat"],
                "subtitlesformat": "srt",
            }
        )
    if use_aria2c:
        extra_opts.update(aria2_external_downloader_opts())

    if not ffmpeg_available:
        # Degraded mode: progressive single stream only
        return YtdlpFormatPlan(
            format=f"b[height<={h}]/b",
            format_sort=[f"res:{h}"],
            merge_output_format=None,
            postprocessors=[],
            extra_opts=extra_opts,
        )

    # Standard mode with ffmpeg: best video stream + best audio stream
    format_str = (
        f"bv*[height<={h}][fps<={f + 5}]+ba/"
        f"bv*[height<={h}]+ba/"
        f"b[height<={h}]/"
        f"bv*+ba/b"
    )

    vcodec_pref = "vcodec:avc1" if h <= 1080 else "vcodec"
    acodec_pref = "acodec:m4a" if opts.container == Container.MP4 else "acodec"
    format_sort = [
        f"res:{h}",
        f"fps:{f}",
        "hdr:SDR",
        vcodec_pref,
        acodec_pref,
        "size",
        "br",
    ]

    postprocessors: list[dict[str, Any]] = [{"key": "FFmpegMetadata", "add_metadata": True}]
    if want_subs:
        postprocessors.append({"key": "FFmpegSubtitlesConvertor", "format": "srt"})

    return YtdlpFormatPlan(
        format=format_str,
        format_sort=format_sort,
        merge_output_format=opts.container.value,
        postprocessors=postprocessors,
        extra_opts=extra_opts,
    )


def build_audio_plan(
    opts: AudioOptions,
    *,
    use_aria2c: bool = False,
) -> YtdlpFormatPlan:
    """Build yt-dlp format selector and postprocessors for audio (MP3) mode."""
    format_str = "bestaudio/best"
    format_sort = ["acodec:opus", "abr"]

    postprocessors: list[dict[str, Any]] = [
        {
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": str(opts.bitrate.value),
        }
    ]

    extra_opts: dict[str, Any] = {}
    if opts.embed_thumbnail:
        postprocessors.append(
            {"key": "FFmpegThumbnailsConvertor", "format": "jpg", "when": "before_dl"}
        )
        postprocessors.append({"key": "EmbedThumbnail", "already_have_thumbnail": False})
        extra_opts["writethumbnail"] = True

    if opts.embed_metadata:
        postprocessors.append({"key": "FFmpegMetadata", "add_metadata": True})

    if use_aria2c:
        extra_opts.update(aria2_external_downloader_opts())

    return YtdlpFormatPlan(
        format=format_str,
        format_sort=format_sort,
        merge_output_format=None,
        postprocessors=postprocessors,
        extra_opts=extra_opts,
    )


def describe_selection(info: dict[str, Any]) -> MediaInfo:
    """Extract format information from resolved yt-dlp info dictionary."""
    title = info.get("title")
    filename = info.get("_filename") or info.get("filename")

    req_formats = info.get("requested_formats")
    if req_formats and isinstance(req_formats, list):
        video_f: dict[str, Any] | None = None
        audio_f: dict[str, Any] | None = None
        for fmt in req_formats:
            if fmt.get("vcodec") != "none" and (fmt.get("height") or fmt.get("vcodec")):
                video_f = fmt
            elif fmt.get("acodec") != "none":
                audio_f = fmt

        # Fallback if both in one
        if not video_f and req_formats:
            video_f = req_formats[0]

        height = video_f.get("height") if video_f else None
        fps = video_f.get("fps") if video_f else None
        vcodec = video_f.get("vcodec") if video_f else None
        acodec = audio_f.get("acodec") if audio_f else None
    else:
        height = info.get("height")
        fps = info.get("fps")
        vcodec = info.get("vcodec")
        acodec = info.get("acodec")

    return MediaInfo(
        title=title,
        filename=filename,
        selected_height=int(height) if height is not None else None,
        selected_fps=float(fps) if fps is not None else None,
        selected_vcodec=vcodec,
        selected_acodec=acodec,
    )


def fallback_warning(requested: VideoOptions, selected: MediaInfo) -> str | None:
    """Generate user-facing warning if target resolution or framerate degraded."""
    h_req = requested.resolution.value
    f_req = requested.fps.value

    h_sel = selected.selected_height
    fps_sel = selected.selected_fps

    if h_sel is not None and h_sel < h_req:
        return f"Requested {h_req}p is not available; downloading {h_sel}p instead."

    if f_req == FrameRate.FPS60.value and fps_sel is not None and fps_sel < 50.0:
        return f"60 fps not available at {h_sel or h_req}p; downloading {fps_sel:.0f} fps."

    if h_sel is not None and h_sel > h_req and requested.resolution != Resolution.P2160:
        return f"Requested {h_req}p not available; downloading closest ({h_sel}p)."

    return None
