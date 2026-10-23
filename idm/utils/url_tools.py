"""URL validation, normalization, and classification utilities."""

from __future__ import annotations

import posixpath
import re
from collections.abc import Sequence
from urllib.parse import parse_qs, urlsplit

from idm.core.models import DownloadMode

_DIRECT_EXTENSIONS: frozenset[str] = frozenset(
    {
        # Audio
        ".mp3",
        ".m4a",
        ".wav",
        ".flac",
        ".aac",
        ".ogg",
        ".opus",
        # Video
        ".mp4",
        ".mkv",
        ".webm",
        ".avi",
        ".mov",
        ".wmv",
        # Archives & binaries & docs
        ".zip",
        ".rar",
        ".7z",
        ".tar",
        ".gz",
        ".bz2",
        ".xz",
        ".exe",
        ".msi",
        ".iso",
        ".dmg",
        ".pkg",
        ".deb",
        ".rpm",
        ".apk",
        ".bin",
        ".pdf",
    }
)

_YOUTUBE_DOMAINS: frozenset[str] = frozenset(
    {
        "youtube.com",
        "www.youtube.com",
        "m.youtube.com",
        "music.youtube.com",
        "youtu.be",
        "youtube-nocookie.com",
        "www.youtube-nocookie.com",
    }
)


def normalize_url(raw: str) -> str:
    """Clean and normalize a raw URL input."""
    if not raw:
        return ""
    cleaned = raw.strip()
    # Strip quotes and angle brackets
    cleaned = cleaned.strip("\"'<>")
    cleaned = cleaned.strip()

    if not cleaned:
        return ""

    parsed = urlsplit(cleaned)
    if not parsed.scheme:
        # Check if it looks like a domain or URL without scheme
        if re.match(r"^[a-zA-Z0-9][-a-zA-Z0-9]*(\.[a-zA-Z0-9]+)+(/.*)?$", cleaned):
            cleaned = "https://" + cleaned

    return cleaned


def is_valid_http_url(url: str) -> bool:
    """Check if the string is a valid HTTP or HTTPS URL with a network location."""
    if not url:
        return False
    try:
        parsed = urlsplit(url)
        return parsed.scheme.lower() in ("http", "https") and bool(parsed.netloc)
    except Exception:
        return False


def is_youtube_url(url: str) -> bool:
    """Check if the URL points to YouTube or YouTu.be."""
    if not url:
        return False
    try:
        parsed = urlsplit(url)
        host = (parsed.hostname or "").lower()
        if host in _YOUTUBE_DOMAINS:
            return True
        if host.endswith(".youtube.com") or host.endswith(".youtu.be"):
            return True
        return False
    except Exception:
        return False


def is_playlist_only_url(url: str) -> bool:
    """Check if the URL points to a pure YouTube playlist rather than a single video."""
    if not is_youtube_url(url):
        return False
    try:
        parsed = urlsplit(url)
        path = parsed.path.lower().rstrip("/")
        query = parse_qs(parsed.query)

        # youtu.be/<id> has video ID in path
        host = (parsed.hostname or "").lower()
        if host in ("youtu.be", "www.youtu.be") or host.endswith(".youtu.be"):
            if path and path != "/playlist":
                return False

        # If it has a video identifier, it is not playlist-only
        if "v" in query:
            return False
        if path.startswith(("/shorts/", "/live/")):
            return False

        if path == "/playlist" and "list" in query:
            return True
        if "list" in query and not path.startswith("/watch"):
            return True

        return False
    except Exception:
        return False


def youtube_playlist_id(url: str) -> str | None:
    """Return the ``list=`` playlist identifier of a YouTube URL, if present."""
    if not is_youtube_url(url):
        return None
    try:
        values = parse_qs(urlsplit(url).query).get("list")
    except Exception:
        return None
    if not values:
        return None
    playlist_id = values[0].strip()
    return playlist_id or None


def has_playlist_param(url: str) -> bool:
    """Check if a YouTube URL carries a ``list=`` playlist parameter."""
    return youtube_playlist_id(url) is not None


def is_playlist_url(url: str) -> bool:
    """Check if the URL is a YouTube playlist URL (carries a ``list=`` parameter)."""
    return has_playlist_param(url)


def is_video_in_playlist_url(url: str) -> bool:
    """Check if the URL is a single video opened from inside a playlist (watch?v=X&list=Y)."""
    return has_playlist_param(url) and not is_playlist_only_url(url)


def is_playlist_request(url: str, include_playlist: bool = True) -> bool:
    """Decide whether a YouTube URL should be expanded into a full playlist download.

    Playlist-only URLs always expand. A video-inside-playlist URL expands when
    ``include_playlist`` is True (the default).
    """
    if is_playlist_only_url(url):
        return True
    return include_playlist and has_playlist_param(url)


def looks_like_direct_file(url: str) -> bool:
    """Check if the URL path ends with a known media or downloadable binary extension."""
    if not url:
        return False
    try:
        parsed = urlsplit(url)
        ext = posixpath.splitext(parsed.path)[1].lower()
        return ext in _DIRECT_EXTENSIONS
    except Exception:
        return False


def suggest_mode(url: str) -> DownloadMode | None:
    """Suggest an appropriate DownloadMode based on the URL structure."""
    if is_youtube_url(url):
        return DownloadMode.VIDEO
    if looks_like_direct_file(url):
        return DownloadMode.DIRECT
    return None


def is_supported_url(raw: str) -> bool:
    """Check if raw text (e.g. from clipboard) is a supported YouTube or direct media URL."""
    if not raw or "\n" in raw.strip() or "\r" in raw.strip():
        return False
    stripped = raw.strip().strip("\"'<>").strip()
    if not stripped.lower().startswith(("http://", "https://")):
        return False
    normalized = normalize_url(stripped)
    if not is_valid_http_url(normalized):
        return False
    return is_youtube_url(normalized) or looks_like_direct_file(normalized)


def parse_playlist_selection(
    spec: str | None,
    total_items: int | None = None,
) -> list[int] | None:
    """Parse 1-based playlist range/index syntax (e.g. ``1-10, 15, 20-80``) into sorted indices.

    Returns ``None`` when ``spec`` is empty/None (meaning all items).
    Raises ``ValueError`` if any token is malformed.
    """
    if spec is None:
        return None
    cleaned = spec.strip()
    if not cleaned or cleaned.lower() == "all":
        return None

    selected: set[int] = set()
    for raw_part in cleaned.split(","):
        part = raw_part.strip()
        if not part:
            continue
        if "-" in part:
            pieces = part.split("-")
            if len(pieces) != 2:
                raise ValueError(f"Invalid playlist range token: '{part}'")
            start_s, end_s = pieces[0].strip(), pieces[1].strip()
            if not start_s.isdigit():
                raise ValueError(f"Invalid range start in '{part}'")
            start = int(start_s)
            if not end_s:
                if total_items is None:
                    raise ValueError(f"Open-ended range '{part}' requires known playlist length")
                end = total_items
            elif end_s.isdigit():
                end = int(end_s)
            else:
                raise ValueError(f"Invalid range end in '{part}'")

            if start < 1 or end < 1:
                raise ValueError(f"Playlist indices must be >= 1 in '{part}'")
            lo, hi = (start, end) if start <= end else (end, start)
            if total_items is not None:
                hi = min(hi, total_items)
            for idx in range(lo, hi + 1):
                if total_items is None or 1 <= idx <= total_items:
                    selected.add(idx)
        else:
            if not part.isdigit():
                raise ValueError(f"Invalid playlist index: '{part}'")
            idx = int(part)
            if idx < 1:
                raise ValueError(f"Playlist index must be >= 1: '{part}'")
            if total_items is None or idx <= total_items:
                selected.add(idx)

    return sorted(selected)


def format_playlist_selection(indices: Sequence[int]) -> str:
    """Compact a sequence of 1-based indices into range syntax (e.g. ``1-3, 5, 8-10``)."""
    unique = sorted({i for i in indices if i >= 1})
    if not unique:
        return ""
    ranges: list[str] = []
    start = prev = unique[0]
    for idx in unique[1:]:
        if idx == prev + 1:
            prev = idx
        else:
            ranges.append(f"{start}-{prev}" if start != prev else f"{start}")
            start = prev = idx
    ranges.append(f"{start}-{prev}" if start != prev else f"{start}")
    return ", ".join(ranges)
