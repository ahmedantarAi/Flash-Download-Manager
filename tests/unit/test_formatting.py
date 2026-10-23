"""Unit tests for formatting helpers."""

from idm.utils.formatting import human_bytes, human_eta, human_size_pair, human_speed


def test_human_bytes() -> None:
    assert human_bytes(0) == "0 B"
    assert human_bytes(1536) == "1.5 KiB"
    assert human_bytes(512 * 1024) == "512.0 KiB"
    assert human_bytes(None) == "—"
    assert human_bytes(-10) == "0 B"
    # GiB check
    assert human_bytes(int(1.25 * 1024 * 1024 * 1024)) == "1.25 GiB"


def test_human_speed() -> None:
    assert human_speed(None) == "—"
    assert human_speed(-5) == "—"
    assert human_speed(1024 * 1024 * 3.4) == "3.4 MiB/s"


def test_human_eta() -> None:
    assert human_eta(None) == "—"
    assert human_eta(-1) == "—"
    assert human_eta(45) == "45s"
    assert human_eta(185) == "3m 05s"
    assert human_eta(3720) == "1h 02m"


def test_human_size_pair() -> None:
    assert human_size_pair(1024 * 1024, None) == "1.0 MiB downloaded"
    assert (
        human_size_pair(120 * 1024 * 1024, 512 * 1024 * 1024, estimate=True)
        == "120.0 MiB / ~512.0 MiB"
    )
    assert (
        human_size_pair(120 * 1024 * 1024, 512 * 1024 * 1024, estimate=False)
        == "120.0 MiB / 512.0 MiB"
    )
