"""Unit tests for settings store."""

from pathlib import Path

import pytest

from idm.config import APP_AUTHOR, APP_DISPLAY_NAME, APP_NAME, APP_SHORT_NAME
from idm.utils.settings_store import Settings, SettingsStore


def test_settings_round_trip(tmp_path: Path) -> None:
    settings_file = tmp_path / "settings.json"
    store = SettingsStore(settings_file)

    settings = Settings(
        download_dir=str(tmp_path / "downloads"),
        mode="audio",
        resolution=1440,
        fps=60,
        container="mkv",
        mp3_bitrate=256,
    )
    store.save(settings)
    assert settings_file.is_file()

    loaded = store.load()
    assert loaded.mode == "audio"
    assert loaded.resolution == 1440
    assert loaded.fps == 60
    assert loaded.container == "mkv"
    assert loaded.mp3_bitrate == 256
    assert loaded.download_dir == str(tmp_path / "downloads")


def test_corrupt_settings_file_recovers_and_backs_up(tmp_path: Path) -> None:
    settings_file = tmp_path / "settings.json"
    settings_file.write_text("{ corrupt json ... not valid", encoding="utf-8")

    store = SettingsStore(settings_file)
    loaded = store.load()
    assert loaded.mode == "video"  # default
    assert loaded.resolution == 1080  # default

    # Verify backup exists
    bak_file = tmp_path / "settings.json.bak"
    assert bak_file.is_file()


def test_out_of_range_resolution_defaults(tmp_path: Path) -> None:
    settings_file = tmp_path / "settings.json"
    settings_file.write_text('{"resolution": 999, "mode": "invalid_mode"}', encoding="utf-8")

    store = SettingsStore(settings_file)
    loaded = store.load()
    assert loaded.resolution == 1080
    assert loaded.mode == "video"


@pytest.mark.parametrize(
    "payload",
    [
        '{"chunk_size": null, "download_dir": null}',
        '{"chunk_size": "1048576", "download_dir": 12345}',
        '{"chunk_size": true, "download_dir": ""}',
        '{"chunk_size": false, "download_dir": "   "}',
        '{"chunk_size": 1024, "speed_limit_bps": true}',
    ],
)
def test_malformed_field_types_fallback_to_defaults(tmp_path: Path, payload: str) -> None:
    settings_file = tmp_path / "settings.json"
    settings_file.write_text(payload, encoding="utf-8")

    defaults = Settings()
    loaded = SettingsStore(settings_file).load()
    assert loaded.chunk_size == defaults.chunk_size
    assert loaded.download_dir == defaults.download_dir
    assert loaded.speed_limit_bps == defaults.speed_limit_bps


def test_app_branding_constants_and_legacy_migration(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    assert APP_NAME == "FlashDownloadManager"
    assert APP_DISPLAY_NAME == "Flash Download Manager"
    assert APP_SHORT_NAME == "FlashDM"
    assert APP_AUTHOR == "FlashDM"

    # Simulate a legacy settings file and verify automatic migration to FlashDownloadManager
    legacy_dir = tmp_path / "IDMForMe"
    legacy_dir.mkdir(parents=True)
    legacy_settings = legacy_dir / "settings.json"
    legacy_settings.write_text('{"resolution": 2160, "fps": 60}', encoding="utf-8")

    new_dir = tmp_path / "FlashDownloadManager"

    def fake_user_config_dir(app_name: str, _app_author: str) -> str:
        if app_name == "FlashDownloadManager":
            return str(new_dir)
        return str(legacy_dir)

    monkeypatch.setattr("platformdirs.user_config_dir", fake_user_config_dir)

    store = SettingsStore()
    assert store.path == new_dir / "settings.json"
    assert store.path.is_file()
    loaded = store.load()
    assert loaded.resolution == 2160
    assert loaded.fps == 60
