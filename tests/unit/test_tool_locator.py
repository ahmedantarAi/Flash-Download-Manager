"""Unit tests for tool locator and prerequisites detection."""

import os
from pathlib import Path
from unittest.mock import MagicMock, patch

from idm.utils.tool_locator import (
    ToolInfo,
    ToolSource,
    ToolStatus,
    _exe_name,
    locate_tools,
    probe_executable,
)


def test_probe_executable_success() -> None:
    fake_path = Path("fake") / _exe_name("ffmpeg")
    with patch("pathlib.Path.is_file", return_value=True):
        mock_proc = MagicMock()
        mock_proc.returncode = 0
        mock_proc.stdout = "ffmpeg version 7.1-full_build Copyright (c) 2000-2024"
        with patch("subprocess.run", return_value=mock_proc):
            ver = probe_executable(fake_path)
            assert ver == "7.1-full_build"


def test_probe_executable_timeout() -> None:
    fake_path = Path("fake") / _exe_name("ffmpeg")
    with patch("pathlib.Path.is_file", return_value=True):
        with patch("subprocess.run", side_effect=TimeoutError):
            ver = probe_executable(fake_path)
            assert ver is None


def test_locate_tools_colocated_and_ffmpeg_location(tmp_path: Path) -> None:
    ff_bin = tmp_path / "bin"
    ff_bin.mkdir()
    ffmpeg_exe = ff_bin / _exe_name("ffmpeg")
    ffprobe_exe = ff_bin / _exe_name("ffprobe")
    ffmpeg_exe.write_text("dummy")
    ffprobe_exe.write_text("dummy")

    with patch("idm.utils.tool_locator.probe_executable", side_effect=lambda p, *args: "7.1"):
        status = locate_tools(str(ffmpeg_exe), app_root=tmp_path)
        assert status.ffmpeg.available
        assert status.ffprobe.available
        assert status.ffmpeg.source == ToolSource.SETTINGS
        # Since co-located in ff_bin, ffmpeg_location should be the directory
        assert status.ffmpeg_location == str(ff_bin)


def test_tool_status_warnings_and_location() -> None:
    missing = ToolInfo("ffmpeg", None, None, None)
    status = ToolStatus(ffmpeg=missing, ffprobe=missing, js_runtime=missing)
    assert not status.can_merge
    assert not status.can_extract_audio
    assert not status.can_turbo
    assert status.ffmpeg_location is None
    assert status.aria2c_location is None
    warnings = status.warnings()
    assert any("ffmpeg not found" in w for w in warnings)
    assert any("JavaScript runtime" in w for w in warnings)


def test_probe_aria2c_version_parsing() -> None:
    fake_path = Path("fake") / _exe_name("aria2c")
    with patch("pathlib.Path.is_file", return_value=True):
        mock_proc = MagicMock()
        mock_proc.returncode = 0
        mock_proc.stdout = (
            "aria2 version 1.37.0\n"
            "Copyright (C) 2006, 2019 Tatsuhiro Tsujikawa\n"
        )
        with patch("subprocess.run", return_value=mock_proc):
            ver = probe_executable(fake_path, ("-v",))
            assert ver == "1.37.0"


def test_locate_tools_aria2c_in_project_root_and_venv(tmp_path: Path) -> None:
    # 1. Discover aria2c in project root
    aria2_exe = tmp_path / _exe_name("aria2c")
    aria2_exe.write_text("dummy")

    def fake_probe(p: Path, args: tuple[str, ...] = ("-version",)) -> str | None:
        if "aria2c" in p.name.lower() and args == ("-v",):
            return "1.37.0"
        return None

    with patch("idm.utils.tool_locator.probe_executable", side_effect=fake_probe):
        status = locate_tools(app_root=tmp_path)
        assert status.aria2c.available
        assert status.can_turbo
        assert status.aria2c.version == "1.37.0"
        assert status.aria2c.source == ToolSource.BUNDLED
        assert status.aria2c_location == str(aria2_exe)

    # 2. Discover aria2c in local .venv/Scripts (Windows) or .venv/bin (POSIX) directory
    aria2_exe.unlink()
    venv_subdir = "Scripts" if os.name == "nt" else "bin"
    venv_bin = tmp_path / ".venv" / venv_subdir
    venv_bin.mkdir(parents=True)
    venv_aria2 = venv_bin / _exe_name("aria2c")
    venv_aria2.write_text("dummy")

    with patch("idm.utils.tool_locator.probe_executable", side_effect=fake_probe):
        status_venv = locate_tools(app_root=tmp_path)
        assert status_venv.aria2c.available
        assert status_venv.aria2c.source == ToolSource.VENV
        assert status_venv.aria2c.version == "1.37.0"
