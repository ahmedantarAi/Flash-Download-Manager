"""Theme definitions, color palettes, fonts, and dimensions for the CustomTkinter GUI.

Implements a clean, distraction-free Windows desktop design system inspired by
professional engineering tools (VS Code / native Windows dark utilities).
"""

from __future__ import annotations

from enum import StrEnum
from typing import Final


class StatusSeverity(StrEnum):
    INFO = "info"
    SUCCESS = "success"
    WARNING = "warning"
    ERROR = "error"


# Core Surface & Background Tokens
COLOR_BG_WINDOW: Final[str] = "#141416"
COLOR_BG_SIDEBAR: Final[str] = "#1c1c1f"
COLOR_BG_CARD: Final[str] = "#232326"
COLOR_BG_INPUT: Final[str] = "#18181b"
COLOR_BORDER: Final[str] = "#303034"

# Typography Tokens
COLOR_TEXT_MAIN: Final[str] = "#f4f4f6"
COLOR_TEXT_MUTED: Final[str] = "#8e8e93"

# Accent & Button Tokens
COLOR_PRIMARY_ACCENT: Final[str] = "#0a84ff"
COLOR_PRIMARY_HOVER: Final[str] = "#0071e3"
COLOR_PRIMARY_TEXT: Final[str] = "#ffffff"

COLOR_SECONDARY_BUTTON: Final[str] = "#303034"
COLOR_SECONDARY_HOVER: Final[str] = "#3d3d42"

COLOR_SURFACE_BUTTON: Final[str] = "#18181b"
COLOR_SURFACE_BUTTON_HOVER: Final[str] = "#26262b"

# Semantic Status Tokens
COLOR_STATUS_SUCCESS: Final[str] = "#30d158"
COLOR_STATUS_WARNING: Final[str] = "#ff9f0a"
COLOR_STATUS_DANGER: Final[str] = "#ff453a"

SEVERITY_COLORS: Final[dict[StatusSeverity, str]] = {
    StatusSeverity.INFO: COLOR_TEXT_MUTED,
    StatusSeverity.SUCCESS: COLOR_STATUS_SUCCESS,
    StatusSeverity.WARNING: COLOR_STATUS_WARNING,
    StatusSeverity.ERROR: COLOR_STATUS_DANGER,
}

# Backwards-compatible aliases used across widgets and dialogs
COLOR_PRIMARY_BUTTON: Final[str] = COLOR_PRIMARY_ACCENT
COLOR_PRIMARY_BUTTON_HOVER: Final[str] = COLOR_PRIMARY_HOVER
COLOR_CANCEL_BUTTON: Final[str] = COLOR_SURFACE_BUTTON
COLOR_CANCEL_BUTTON_HOVER: Final[str] = "#2c1a1a"

COLOR_BADGE_OK: Final[str] = COLOR_STATUS_SUCCESS
COLOR_BADGE_LIMITED: Final[str] = COLOR_STATUS_WARNING
COLOR_BADGE_MISSING: Final[str] = COLOR_STATUS_DANGER

# Layout & Geometry Tokens
SIDEBAR_WIDTH: Final[int] = 216
PAD_X: Final[int] = 16
PAD_Y: Final[int] = 8
CORNER_RADIUS: Final[int] = 6
CARD_CORNER_RADIUS: Final[int] = 8
BORDER_WIDTH: Final[int] = 1
