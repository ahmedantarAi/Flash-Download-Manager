"""Unit tests for filename parsing, resolution, and sanitization."""

from datetime import datetime
from pathlib import Path

from idm.utils.filenames import (
    allocate_unique_path,
    filename_from_url,
    parse_content_disposition,
    part_path,
    resolve_direct_filename,
    sanitize_filename,
)


def test_parse_content_disposition_rfc5987() -> None:
    header = "attachment; filename*=UTF-8''%E2%82%AC%20rates.pdf"
    assert parse_content_disposition(header) == "€ rates.pdf"


def test_parse_content_disposition_standard() -> None:
    header = 'attachment; filename="a b.zip"'
    assert parse_content_disposition(header) == "a b.zip"


def test_filename_from_url() -> None:
    assert filename_from_url("https://example.com/dl/My%20Song.mp3?x=1") == "My Song.mp3"
    assert filename_from_url("https://example.com/download.php") is None
    assert filename_from_url("https://example.com/") is None


def test_resolve_direct_filename_fallback_and_mime() -> None:
    now = datetime(2026, 10, 23, 15, 30, 0)
    headers = {"Content-Type": "audio/mpeg"}
    res = resolve_direct_filename("https://example.com/download.php", headers, now=now)
    assert res == "download_20261023_153000.mp3"


def test_sanitize_filename_reserved_and_illegal() -> None:
    assert sanitize_filename("CON.txt") == "_CON.txt"
    assert sanitize_filename("a<b>:c?.mp4") == "a_b__c_.mp4"
    assert sanitize_filename("   hello   world.zip   ") == "hello world.zip"
    assert sanitize_filename("") == "download"


def test_sanitize_filename_truncation() -> None:
    long_stem = "a" * 300
    res = sanitize_filename(f"{long_stem}.zip", max_len=180)
    assert len(res) <= 180
    assert res.endswith(".zip")


def test_allocate_unique_path(tmp_path: Path) -> None:
    base = tmp_path / "x.zip"
    base.write_text("dummy")

    # x.zip exists, so candidate should be x (1).zip
    path1 = allocate_unique_path(tmp_path, "x.zip")
    assert path1.name == "x (1).zip"

    # Now create x (1).zip.part
    part_path(path1).write_text("in progress")

    # allocate should now skip x (1).zip because its .part exists and give x (2).zip
    path2 = allocate_unique_path(tmp_path, "x.zip")
    assert path2.name == "x (2).zip"
