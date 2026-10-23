"""Filename parsing, resolution, sanitization, and path allocation utilities."""

from __future__ import annotations

import mimetypes
import os
import posixpath
import re
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote, urlsplit

from idm.config import MAX_FILENAME_LEN

_GENERIC_NAMES: frozenset[str] = frozenset(
    {"download", "index.php", "get", "file", "download.php", "view"}
)

_WINDOWS_RESERVED_STEMS: frozenset[str] = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        "COM1",
        "COM2",
        "COM3",
        "COM4",
        "COM5",
        "COM6",
        "COM7",
        "COM8",
        "COM9",
        "LPT1",
        "LPT2",
        "LPT3",
        "LPT4",
        "LPT5",
        "LPT6",
        "LPT7",
        "LPT8",
        "LPT9",
    }
)

_MIME_OVERRIDES: dict[str, str] = {
    "audio/mpeg": ".mp3",
    "video/mp4": ".mp4",
    "application/zip": ".zip",
    "application/octet-stream": ".bin",
    "application/x-msdownload": ".exe",
}


def parse_content_disposition(header: str | None) -> str | None:
    """Parse filename from Content-Disposition header supporting RFC 6266 and RFC 5987."""
    if not header:
        return None

    # Priority 1: RFC 5987 filename*=charset'lang'encoded_value
    match_ext = re.search(r"filename\*\s*=\s*([^;]+)", header, re.IGNORECASE)
    if match_ext:
        raw_val = match_ext.group(1).strip().strip("\"'")
        if "'" in raw_val:
            parts = raw_val.split("'", 2)
            if len(parts) == 3:
                charset, _lang, encoded = parts
                return unquote(encoded, encoding=charset or "utf-8", errors="replace")
            if len(parts) == 2:
                charset, encoded = parts
                return unquote(encoded, encoding=charset or "utf-8", errors="replace")
        return unquote(raw_val, encoding="utf-8", errors="replace")

    # Priority 2: Standard filename="value" or filename=value
    match_std = re.search(r'filename\s*=\s*(?:"([^"]+)"|([^;\s]+))', header, re.IGNORECASE)
    if match_std:
        val = match_std.group(1) if match_std.group(1) is not None else match_std.group(2)
        val = val.strip().strip("\"'")
        # Attempt to recover ISO-8859-1 mojibake if UTF-8 was intended
        try:
            val = val.encode("iso-8859-1").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
        return val

    return None


def filename_from_url(url: str) -> str | None:
    """Extract and unquote the last non-empty path segment from a URL."""
    if not url:
        return None
    try:
        parsed = urlsplit(url)
        path = parsed.path.rstrip("/")
        if not path:
            return None
        segment = posixpath.basename(path)
        decoded = unquote(segment).strip()
        if not decoded:
            return None

        stem, _ = posixpath.splitext(decoded.lower())
        if decoded.lower() in _GENERIC_NAMES or stem in _GENERIC_NAMES:
            return None

        return decoded
    except Exception:
        return None


def extension_for_content_type(content_type: str | None) -> str:
    """Determine file extension from Content-Type MIME string with fallback to '.bin'."""
    if not content_type:
        return ".bin"

    mime = content_type.split(";")[0].strip().lower()
    if mime in _MIME_OVERRIDES:
        return _MIME_OVERRIDES[mime]

    guessed = mimetypes.guess_extension(mime)
    if guessed:
        # Common normalization
        if guessed == ".jpe":
            return ".jpg"
        return guessed

    return ".bin"


def sanitize_filename(name: str, max_len: int = MAX_FILENAME_LEN) -> str:
    """Sanitize filename by stripping illegal characters and Windows reserved stems."""
    if not name:
        return "download"

    # Replace invalid filesystem characters and control characters
    sanitized = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name)
    # Collapse whitespace
    sanitized = re.sub(r"\s+", " ", sanitized).strip()
    # Strip trailing periods and spaces
    sanitized = sanitized.rstrip(". ")

    if not sanitized:
        return "download"

    stem, ext = os.path.splitext(sanitized)

    # Prefix Windows reserved stems
    if stem.upper() in _WINDOWS_RESERVED_STEMS:
        stem = f"_{stem}"

    # Truncate stem to preserve extension and respect max_len
    max_stem_len = max(1, max_len - len(ext))
    stem = stem[:max_stem_len].rstrip(". ")

    result = f"{stem}{ext}"
    return result if result else "download"


def resolve_direct_filename(
    final_url: str,
    headers: Mapping[str, str],
    now: datetime | None = None,
) -> str:
    """Resolve destination filename using headers, URL path, or timestamp fallback."""
    # Find Content-Disposition in case-insensitive headers
    cd_header: str | None = None
    ct_header: str | None = None
    for k, v in headers.items():
        k_lower = k.lower()
        if k_lower == "content-disposition":
            cd_header = v
        elif k_lower == "content-type":
            ct_header = v

    name = parse_content_disposition(cd_header)
    if not name:
        name = filename_from_url(final_url)

    if not name:
        ts = now or datetime.now()
        name = f"download_{ts.strftime('%Y%m%d_%H%M%S')}"

    # If no extension, add from Content-Type
    stem, ext = os.path.splitext(name)
    if not ext:
        name = stem + extension_for_content_type(ct_header)

    return sanitize_filename(name)


def part_path(final_path: Path) -> Path:
    """Return the temporary .part path corresponding to final_path."""
    return final_path.with_name(final_path.name + ".part")


def allocate_unique_path(directory: Path, filename: str) -> Path:
    """Find a non-colliding path in directory, checking for existing files and .part files."""
    candidate = directory / filename
    if not candidate.exists() and not part_path(candidate).exists():
        return candidate

    stem, ext = os.path.splitext(filename)
    for i in range(1, 10000):
        candidate = directory / f"{stem} ({i}){ext}"
        if not candidate.exists() and not part_path(candidate).exists():
            return candidate

    raise RuntimeError(f"Could not allocate unique filename for {filename} in {directory}")
