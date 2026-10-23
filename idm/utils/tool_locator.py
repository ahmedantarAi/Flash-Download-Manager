"""Tool discovery and probing for ffmpeg, ffprobe, JS runtime (Deno/Node), and aria2c."""

from __future__ import annotations

import glob
import logging
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from idm.config import TOOL_PROBE_TIMEOUT_S

logger = logging.getLogger(__name__)


class ToolSource(StrEnum):
    SETTINGS = "settings"
    BUNDLED = "bundled"
    VENV = "venv"
    PATH = "path"
    COMMON_DIR = "common_dir"
    IMAGEIO = "imageio-ffmpeg"


@dataclass(frozen=True, slots=True)
class ToolInfo:
    name: str  # "ffmpeg" | "ffprobe" | "deno" | "node" | "aria2c"
    path: Path | None
    version: str | None
    source: ToolSource | None

    @property
    def available(self) -> bool:
        return self.path is not None


@dataclass(frozen=True, slots=True)
class ToolStatus:
    ffmpeg: ToolInfo
    ffprobe: ToolInfo
    js_runtime: ToolInfo  # Deno preferred, Node fallback
    aria2c: ToolInfo = field(
        default_factory=lambda: ToolInfo("aria2c", None, None, None)
    )

    @property
    def ffmpeg_location(self) -> str | None:
        """Directory containing both ffmpeg and ffprobe, or path to ffmpeg executable."""
        if not self.ffmpeg.available or self.ffmpeg.path is None:
            return None
        if self.ffprobe.available and self.ffprobe.path is not None:
            if self.ffmpeg.path.parent == self.ffprobe.path.parent:
                return str(self.ffmpeg.path.parent)
        return str(self.ffmpeg.path)

    @property
    def aria2c_location(self) -> str | None:
        """Full path to the aria2c executable if available."""
        if self.aria2c.available and self.aria2c.path is not None:
            return str(self.aria2c.path)
        return None

    @property
    def can_merge(self) -> bool:
        return self.ffmpeg.available

    @property
    def can_extract_audio(self) -> bool:
        return self.ffmpeg.available

    @property
    def can_turbo(self) -> bool:
        return self.aria2c.available

    def warnings(self) -> list[str]:
        """User-facing warning messages."""
        lines: list[str] = []
        if not self.ffmpeg.available:
            lines.append(
                "ffmpeg not found — limited to pre-merged formats (often 360p). Install ffmpeg for HD."
            )
        elif not self.ffprobe.available:
            lines.append("ffmpeg found but ffprobe is missing; metadata probing may be limited.")

        if not self.js_runtime.available:
            lines.append(
                "JavaScript runtime (Deno/Node) not found — install Deno (winget install DenoLand.Deno) "
                "to ensure YouTube signature challenge solving."
            )
        return lines


def _exe_name(base: str) -> str:
    return f"{base}.exe" if os.name == "nt" else base


def probe_executable(path: Path, version_args: Sequence[str] = ("-version",)) -> str | None:
    """Run candidate executable and parse its version string.

    Returns parsed version or None. Never raises.
    """
    if not path.is_file():
        return None

    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        proc = subprocess.run(
            [str(path), *version_args],
            capture_output=True,
            text=True,
            timeout=TOOL_PROBE_TIMEOUT_S,
            check=False,
            creationflags=creationflags,
        )
        if proc.returncode != 0:
            return None

        out = proc.stdout
        # ffmpeg / ffprobe pattern: "ffmpeg version 7.1 ..." or "ffprobe version 7.1 ..."
        m_ff = re.search(r"^(ffmpeg|ffprobe) version (\S+)", out, re.MULTILINE | re.IGNORECASE)
        if m_ff:
            return m_ff.group(2)

        # aria2c pattern: "aria2 version 1.37.0"
        m_aria = re.search(r"^aria2 version (\S+)", out, re.MULTILINE | re.IGNORECASE)
        if m_aria:
            return m_aria.group(1)

        # deno pattern: "deno 2.0.4 ..."
        m_deno = re.search(r"^deno (\S+)", out, re.MULTILINE)
        if m_deno:
            return m_deno.group(1)

        # node pattern: "v20.18.0 ..."
        m_node = re.search(r"^v(\S+)", out, re.MULTILINE)
        if m_node:
            return m_node.group(1)

        # Fallback if first line has something
        first_line = out.strip().splitlines()
        return first_line[0][:40] if first_line else "unknown"

    except (OSError, subprocess.TimeoutExpired, PermissionError):
        return None
    except Exception as exc:
        logger.debug("Unexpected error probing executable %s: %s", path, exc)
        return None


def _get_venv_dirs(app_root: Path) -> list[Path]:
    """Get virtual environment binary directories (active sys.prefix and <app_root>/.venv)."""
    sub = "Scripts" if os.name == "nt" else "bin"
    candidates = [
        Path(sys.prefix) / sub,
        app_root / ".venv" / sub,
        app_root / "venv" / sub,
    ]
    seen: list[Path] = []
    for d in candidates:
        if d.is_dir() and d not in seen:
            seen.append(d)
    return seen


def _get_common_dirs(tool_name: str) -> list[Path]:
    """Get candidate directories for a tool on the current OS."""
    dirs: list[Path] = []
    if os.name == "nt":
        local_app = os.environ.get("LOCALAPPDATA")
        user_prof = os.environ.get("USERPROFILE")
        prog_files = os.environ.get("ProgramFiles")
        prog_data = os.environ.get("ProgramData")

        if local_app:
            dirs.append(Path(local_app) / "Microsoft" / "WinGet" / "Links")
            ff_pattern = os.path.join(
                local_app, "Microsoft", "WinGet", "Packages", "Gyan.FFmpeg*", "ffmpeg-*", "bin"
            )
            for match in glob.glob(ff_pattern):
                dirs.append(Path(match))

            if tool_name == "aria2c":
                aria_pattern = os.path.join(
                    local_app, "Microsoft", "WinGet", "Packages", "*aria2*", "aria2-*"
                )
                for match in glob.glob(aria_pattern):
                    dirs.append(Path(match))

        dirs.append(Path("C:/ffmpeg/bin"))
        dirs.append(Path("C:/aria2"))
        if prog_files:
            dirs.append(Path(prog_files) / "ffmpeg" / "bin")
            dirs.append(Path(prog_files) / "aria2")
        if user_prof:
            dirs.append(Path(user_prof) / "scoop" / "shims")
            dirs.append(Path(user_prof) / ".deno" / "bin")
        if prog_data:
            dirs.append(Path(prog_data) / "chocolatey" / "bin")
    elif os.uname().sysname == "Darwin":
        dirs.extend([Path("/opt/homebrew/bin"), Path("/usr/local/bin"), Path("/opt/local/bin")])
    else:
        dirs.extend([Path("/usr/bin"), Path("/usr/local/bin"), Path("/snap/bin")])

    return [d for d in dirs if d.is_dir()]


def _find_tool(
    name: str,
    override: str | None,
    app_root: Path,
    version_args: Sequence[str] = ("-version",),
    preferred_dir: Path | None = None,
) -> ToolInfo:
    target_exe = _exe_name(name)

    # 1. Preferred dir (e.g. ffprobe in ffmpeg's dir)
    if preferred_dir and preferred_dir.is_dir():
        cand = preferred_dir / target_exe
        ver = probe_executable(cand, version_args)
        if ver:
            return ToolInfo(name, cand, ver, ToolSource.COMMON_DIR)

    # 2. Settings override
    if override:
        ov_path = Path(override)
        if ov_path.is_file() and ov_path.name.lower() == target_exe.lower():
            ver = probe_executable(ov_path, version_args)
            if ver:
                return ToolInfo(name, ov_path, ver, ToolSource.SETTINGS)
        elif ov_path.is_dir():
            cand = ov_path / target_exe
            ver = probe_executable(cand, version_args)
            if ver:
                return ToolInfo(name, cand, ver, ToolSource.SETTINGS)

    # 3. Bundled: <app_root>/bin/ or <app_root>/
    for bundled_dir in (app_root / "bin", app_root):
        bundled = bundled_dir / target_exe
        if bundled.is_file():
            ver = probe_executable(bundled, version_args)
            if ver:
                return ToolInfo(name, bundled, ver, ToolSource.BUNDLED)

    # 4. Local Virtual Environment (.venv/Scripts or .venv/bin)
    for venv_dir in _get_venv_dirs(app_root):
        cand = venv_dir / target_exe
        if cand.is_file():
            ver = probe_executable(cand, version_args)
            if ver:
                return ToolInfo(name, cand, ver, ToolSource.VENV)

    # 5. PATH: shutil.which
    which_path = shutil.which(target_exe) or shutil.which(name)
    if which_path:
        cand = Path(which_path)
        ver = probe_executable(cand, version_args)
        if ver:
            return ToolInfo(name, cand, ver, ToolSource.PATH)

    # 6. Common directories
    for d in _get_common_dirs(name):
        cand = d / target_exe
        if cand.is_file():
            ver = probe_executable(cand, version_args)
            if ver:
                return ToolInfo(name, cand, ver, ToolSource.COMMON_DIR)

    # 7. imageio-ffmpeg fallback (ffmpeg only)
    if name == "ffmpeg":
        try:
            import imageio_ffmpeg

            exe_str = imageio_ffmpeg.get_ffmpeg_exe()
            if exe_str and os.path.isfile(exe_str):
                cand = Path(exe_str)
                ver = probe_executable(cand, version_args)
                if ver:
                    return ToolInfo(name, cand, ver, ToolSource.IMAGEIO)
        except Exception:
            pass

    return ToolInfo(name, None, None, None)


def locate_tools(
    settings_override: str | None = None,
    *,
    app_root: Path,
    aria2c_override: str | None = None,
) -> ToolStatus:
    """Locate ffmpeg, ffprobe, a JS runtime (Deno / Node), and aria2c.

    Never raises exceptions.
    """
    try:
        ffmpeg_info = _find_tool("ffmpeg", settings_override, app_root)

        preferred_dir = (
            ffmpeg_info.path.parent if ffmpeg_info.available and ffmpeg_info.path else None
        )
        ffprobe_info = _find_tool(
            "ffprobe", settings_override, app_root, preferred_dir=preferred_dir
        )

        # JS Runtime: check Deno then Node
        js_info = _find_tool("deno", None, app_root, version_args=("--version",))
        if not js_info.available:
            js_info = _find_tool("node", None, app_root, version_args=("--version",))

        # aria2c multi-connection downloader
        aria2_info = _find_tool("aria2c", aria2c_override, app_root, version_args=("-v",))

        return ToolStatus(
            ffmpeg=ffmpeg_info,
            ffprobe=ffprobe_info,
            js_runtime=js_info,
            aria2c=aria2_info,
        )
    except Exception as exc:
        logger.error("Error during tool location: %s", exc, exc_info=True)
        empty = ToolInfo("unknown", None, None, None)
        return ToolStatus(ffmpeg=empty, ffprobe=empty, js_runtime=empty, aria2c=empty)
