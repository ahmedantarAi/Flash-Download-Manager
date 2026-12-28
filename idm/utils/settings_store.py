"""Persistent settings storage for Flash Download Manager using JSON and platformdirs."""

from __future__ import annotations

import json
import logging
import os
import shutil
from dataclasses import asdict, dataclass, fields
from pathlib import Path

import platformdirs

from idm.config import APP_AUTHOR, APP_NAME, DEFAULT_CHUNK_SIZE, LEGACY_APP_DIRS

logger = logging.getLogger(__name__)

_VALID_MODES: frozenset[str] = frozenset({"video", "audio", "direct"})
_VALID_RESOLUTIONS: frozenset[int] = frozenset({360, 480, 720, 1080, 1440, 2160})
_VALID_FPS: frozenset[int] = frozenset({30, 60})
_VALID_CONTAINERS: frozenset[str] = frozenset({"mp4", "mkv"})
_VALID_BITRATES: frozenset[int] = frozenset({128, 192, 256, 320})


@dataclass(slots=True)
class Settings:
    download_dir: str = str(Path.home() / "Downloads")
    mode: str = "video"
    resolution: int = 1080
    fps: int = 30
    container: str = "mp4"
    mp3_bitrate: int = 320
    ffmpeg_path: str | None = None
    cookies_from_browser: str | None = None
    chunk_size: int = DEFAULT_CHUNK_SIZE
    window_geometry: str | None = None
    speed_limit_bps: int = 0
    download_subtitles: bool = False
    shutdown_when_done: bool = False
    turbo_enabled: bool = True
    aria2c_path: str | None = None


class SettingsStore:
    """Manages loading, migrating, and saving user settings atomically."""

    def __init__(self, path: Path | None = None) -> None:
        if path is not None:
            self._path = path
        else:
            config_dir = Path(platformdirs.user_config_dir(APP_NAME, APP_AUTHOR))
            self._path = config_dir / "settings.json"
            self._migrate_legacy_if_needed()

    @property
    def path(self) -> Path:
        return self._path

    def _migrate_legacy_if_needed(self) -> None:
        """Migrate existing settings.json from legacy application directories if present."""
        if self._path.is_file():
            return
        candidates: list[Path] = []
        for legacy_name, legacy_author in LEGACY_APP_DIRS:
            candidates.append(
                Path(platformdirs.user_config_dir(legacy_name, legacy_author)) / "settings.json"
            )
        candidates.append(Path.home() / ".flashdm" / "settings.json")

        for legacy_file in candidates:
            if legacy_file.is_file():
                try:
                    self._path.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(legacy_file, self._path)
                    logger.info(
                        "Migrated settings to FlashDownloadManager from %s", legacy_file
                    )
                    return
                except OSError:
                    pass

    def load(self) -> Settings:
        """Load settings from JSON.

        If missing or corrupt, returns default Settings.
        Corrupt files are backed up to .bak.
        """
        defaults = Settings()
        if not self._path.is_file():
            return defaults

        try:
            with open(self._path, encoding="utf-8") as f:
                data = json.load(f)
        except Exception as exc:
            logger.warning("Settings file corrupted (%s); resetting to defaults.", exc)
            bak_path = self._path.with_name(self._path.name + ".bak")
            try:
                shutil.copy2(self._path, bak_path)
            except Exception:
                pass
            return defaults

        if not isinstance(data, dict):
            return defaults

        # Validate and sanitize loaded fields
        valid_field_names = {f.name for f in fields(Settings)}
        filtered = {k: v for k, v in data.items() if k in valid_field_names}

        # Validate specific constraints
        if "download_dir" in filtered and (
            not isinstance(filtered["download_dir"], str) or not filtered["download_dir"].strip()
        ):
            filtered["download_dir"] = defaults.download_dir
        if "mode" in filtered and filtered["mode"] not in _VALID_MODES:
            filtered["mode"] = defaults.mode
        if "resolution" in filtered and (
            isinstance(filtered["resolution"], bool)
            or filtered["resolution"] not in _VALID_RESOLUTIONS
        ):
            filtered["resolution"] = defaults.resolution
        if "fps" in filtered and (
            isinstance(filtered["fps"], bool) or filtered["fps"] not in _VALID_FPS
        ):
            filtered["fps"] = defaults.fps
        if "container" in filtered and filtered["container"] not in _VALID_CONTAINERS:
            filtered["container"] = defaults.container
        if "mp3_bitrate" in filtered and (
            isinstance(filtered["mp3_bitrate"], bool)
            or filtered["mp3_bitrate"] not in _VALID_BITRATES
        ):
            filtered["mp3_bitrate"] = defaults.mp3_bitrate
        if "chunk_size" in filtered and (
            not isinstance(filtered["chunk_size"], int)
            or isinstance(filtered["chunk_size"], bool)
            or not (256 * 1024 <= filtered["chunk_size"] <= 16 * 1024 * 1024)
        ):
            filtered["chunk_size"] = defaults.chunk_size
        if "speed_limit_bps" in filtered and (
            not isinstance(filtered["speed_limit_bps"], int)
            or isinstance(filtered["speed_limit_bps"], bool)
            or filtered["speed_limit_bps"] < 0
        ):
            filtered["speed_limit_bps"] = defaults.speed_limit_bps
        if "download_subtitles" in filtered and not isinstance(
            filtered["download_subtitles"], bool
        ):
            filtered["download_subtitles"] = defaults.download_subtitles
        if "shutdown_when_done" in filtered and not isinstance(
            filtered["shutdown_when_done"], bool
        ):
            filtered["shutdown_when_done"] = defaults.shutdown_when_done
        if "turbo_enabled" in filtered and not isinstance(filtered["turbo_enabled"], bool):
            filtered["turbo_enabled"] = defaults.turbo_enabled
        for opt_str_field in (
            "ffmpeg_path",
            "cookies_from_browser",
            "window_geometry",
            "aria2c_path",
        ):
            if opt_str_field in filtered and filtered[opt_str_field] is not None and not isinstance(
                filtered[opt_str_field], str
            ):
                filtered[opt_str_field] = getattr(defaults, opt_str_field)

        try:
            return Settings(**filtered)
        except Exception:
            return defaults

    def save(self, settings: Settings) -> None:
        """Save settings to disk atomically."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self._path.with_name(self._path.name + ".tmp")
        data = asdict(settings)
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
            f.flush()
            os.fsync(f.fileno())

        os.replace(tmp_path, self._path)
