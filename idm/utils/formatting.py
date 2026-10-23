"""String formatting helpers for sizes, speeds, and durations."""

from __future__ import annotations

import math


def human_bytes(n: int | float | None) -> str:
    """Format bytes into binary human-readable units (KiB, MiB, GiB, etc.).

    Returns '—' if n is None.
    """
    if n is None:
        return "—"
    if n < 0:
        return "0 B"
    if n < 1024:
        return f"{int(n)} B"

    units = ["KiB", "MiB", "GiB", "TiB", "PiB"]
    val = float(n)
    chosen_unit = units[0]
    for unit in units:
        val /= 1024.0
        chosen_unit = unit
        if val < 1024.0 or unit == units[-1]:
            break

    if chosen_unit in ("GiB", "TiB", "PiB") and val < 10.0:
        # e.g. 1.25 GiB
        formatted = f"{val:.2f}"
        if formatted.endswith("0") and not formatted.endswith(".00"):
            formatted = formatted[:-1]
        return f"{formatted} {chosen_unit}"

    return f"{val:.1f} {chosen_unit}"


def human_speed(bps: float | None) -> str:
    """Format speed in bytes/sec into human-readable string (e.g. '3.4 MiB/s').

    Returns '—' if bps is None.
    """
    if bps is None or bps < 0:
        return "—"
    return f"{human_bytes(bps)}/s"


def human_eta(seconds: float | None) -> str:
    """Format seconds into human-readable duration (e.g. '45s', '3m 05s', '1h 02m').

    Returns '—' if seconds is None or negative.
    """
    if seconds is None or seconds < 0 or math.isinf(seconds) or math.isnan(seconds):
        return "—"

    sec = int(round(seconds))
    if sec < 60:
        return f"{sec}s"
    if sec < 3600:
        m, s = divmod(sec, 60)
        return f"{m}m {s:02d}s"

    h, rem = divmod(sec, 3600)
    m, _ = divmod(rem, 60)
    return f"{h}h {m:02d}m"


def human_size_pair(done: int, total: int | None, estimate: bool = False) -> str:
    """Format downloaded vs total bytes (e.g. '120.0 MiB / ~512.0 MiB')."""
    done_str = human_bytes(done)
    if total is None:
        return f"{done_str} downloaded"

    prefix = "~" if estimate else ""
    return f"{done_str} / {prefix}{human_bytes(total)}"
