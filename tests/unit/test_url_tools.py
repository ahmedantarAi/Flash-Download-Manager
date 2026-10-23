"""Unit tests for URL utilities."""

import pytest

from idm.core.models import DownloadMode
from idm.utils.url_tools import (
    format_playlist_selection,
    has_playlist_param,
    is_playlist_only_url,
    is_playlist_request,
    is_playlist_url,
    is_supported_url,
    is_valid_http_url,
    is_video_in_playlist_url,
    is_youtube_url,
    looks_like_direct_file,
    normalize_url,
    parse_playlist_selection,
    suggest_mode,
    youtube_playlist_id,
)


def test_normalize_url() -> None:
    assert normalize_url("  'https://a.com/f.zip'  ") == "https://a.com/f.zip"
    assert normalize_url('<"https://example.com">') == "https://example.com"
    assert normalize_url("youtube.com/watch?v=123") == "https://youtube.com/watch?v=123"
    assert normalize_url("") == ""


def test_is_valid_http_url() -> None:
    assert is_valid_http_url("https://example.com/file") is True
    assert is_valid_http_url("http://example.com") is True
    assert is_valid_http_url("ftp://example.com/file") is False
    assert is_valid_http_url("not a url") is False
    assert is_valid_http_url("") is False


def test_is_youtube_url() -> None:
    assert is_youtube_url("https://youtu.be/dQw4w9WgXcQ") is True
    assert is_youtube_url("https://m.youtube.com/watch?v=dQw4w9WgXcQ") is True
    assert is_youtube_url("https://music.youtube.com/watch?v=dQw4w9WgXcQ") is True
    assert is_youtube_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ") is True
    assert is_youtube_url("https://vimeo.com/123456") is False


def test_is_playlist_only_url() -> None:
    assert is_playlist_only_url("https://www.youtube.com/playlist?list=PL123456789") is True
    assert is_playlist_only_url("https://youtube.com/playlist?list=PLxyz") is True
    assert is_playlist_only_url("https://www.youtube.com/watch?v=a&list=b") is False
    assert is_playlist_only_url("https://youtu.be/a?list=b") is False
    assert is_playlist_only_url("https://example.com/playlist?list=PL123") is False


def test_playlist_url_detection_and_requests() -> None:
    pl_only = "https://www.youtube.com/playlist?list=PL123456789"
    vid_in_pl = "https://www.youtube.com/watch?v=abc&list=PL123456789"
    single_vid = "https://www.youtube.com/watch?v=abc"
    non_yt = "https://example.com/playlist?list=PL123456789"

    assert youtube_playlist_id(pl_only) == "PL123456789"
    assert youtube_playlist_id(vid_in_pl) == "PL123456789"
    assert youtube_playlist_id(single_vid) is None
    assert youtube_playlist_id(non_yt) is None

    assert has_playlist_param(pl_only) is True
    assert has_playlist_param(vid_in_pl) is True
    assert is_playlist_url(pl_only) is True
    assert is_playlist_url(vid_in_pl) is True
    assert is_playlist_url(single_vid) is False
    assert is_playlist_url(non_yt) is False

    assert is_video_in_playlist_url(vid_in_pl) is True
    assert is_video_in_playlist_url(pl_only) is False
    assert is_video_in_playlist_url(single_vid) is False

    assert is_playlist_request(pl_only) is True
    assert is_playlist_request(pl_only, include_playlist=False) is True
    assert is_playlist_request(vid_in_pl) is True
    assert is_playlist_request(vid_in_pl, include_playlist=False) is False
    assert is_playlist_request(single_vid) is False


def test_looks_like_direct_file() -> None:
    assert looks_like_direct_file("https://example.com/archive.zip") is True
    assert looks_like_direct_file("https://example.com/song.mp3") is True
    assert looks_like_direct_file("https://example.com/video.mp4") is True
    assert looks_like_direct_file("https://example.com/page.html") is False
    assert looks_like_direct_file("https://example.com/download.php") is False


def test_suggest_mode() -> None:
    assert suggest_mode("https://youtu.be/abc") == DownloadMode.VIDEO
    assert suggest_mode("https://example.com/song.mp3") == DownloadMode.DIRECT
    assert suggest_mode("https://example.com/somepage") is None


def test_is_supported_url_for_clipboard() -> None:
    assert is_supported_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ") is True
    assert is_supported_url("https://www.youtube.com/playlist?list=PL123") is True
    assert is_supported_url("https://cdn.example.com/files/archive.zip") is True
    assert is_supported_url("just some random clipboard text") is False
    assert is_supported_url("youtube.com/watch?v=123") is False  # Missing scheme in clipboard
    assert is_supported_url("https://example.com/index.html") is False


def test_parse_and_format_playlist_selection() -> None:
    assert parse_playlist_selection(None) is None
    assert parse_playlist_selection("") is None
    assert parse_playlist_selection("all") is None

    parsed = parse_playlist_selection("1-3, 5, 8-10")
    assert parsed == [1, 2, 3, 5, 8, 9, 10]
    assert format_playlist_selection(parsed) == "1-3, 5, 8-10"

    # Clamping to total_items
    clamped = parse_playlist_selection("1-10, 15, 20-80", total_items=16)
    assert clamped == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 15]

    with pytest.raises(ValueError):
        parse_playlist_selection("1-abc")
    with pytest.raises(ValueError):
        parse_playlist_selection("0")
