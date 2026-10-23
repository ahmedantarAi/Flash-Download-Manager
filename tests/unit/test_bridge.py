"""Unit and integration tests for Local HTTP Bridge and Chrome Extension Manifest V3."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from idm.core.bridge import BridgePayload, HttpBridge
from idm.gui.controller import AppController
from idm.gui.view_models import UiState
from idm.utils.settings_store import Settings, SettingsStore
from tests.unit.test_controller import FFMPEG_TOOLS, FakeAppWindow, FakeManager


def test_http_bridge_health_options_and_download() -> None:
    received: list[BridgePayload] = []
    bridge = HttpBridge(on_download=received.append, host="127.0.0.1", port=0)
    assert bridge.start() is True
    assert bridge.is_running is True
    base_url = f"http://127.0.0.1:{bridge.port}"

    try:
        # 1. GET /health
        with urllib.request.urlopen(f"{base_url}/health", timeout=3) as resp:
            assert resp.status == 200
            assert resp.headers.get("Access-Control-Allow-Origin") == "*"
            body = json.loads(resp.read().decode("utf-8"))
            assert body == {
                "status": "ok",
                "app": "FlashDownloadManager",
                "version": "3.0",
            }

        # 2. GET /ping
        with urllib.request.urlopen(f"{base_url}/ping", timeout=3) as resp:
            assert resp.status == 200
            body_ping = json.loads(resp.read().decode("utf-8"))
            assert body_ping["status"] == "ok"

        # 3. OPTIONS /download (CORS preflight)
        opt_req = urllib.request.Request(f"{base_url}/download", method="OPTIONS")
        with urllib.request.urlopen(opt_req, timeout=3) as resp:
            assert resp.status == 204
            assert resp.headers.get("Access-Control-Allow-Origin") == "*"
            assert "POST" in (resp.headers.get("Access-Control-Allow-Methods") or "")
            assert "Content-Type" in (resp.headers.get("Access-Control-Allow-Headers") or "")

        # 4. POST /download valid payload
        payload_bytes = json.dumps(
            {
                "url": "https://example.com/archive.zip",
                "referrer": "https://example.com/releases",
                "title": "Release Archive",
            }
        ).encode("utf-8")
        post_req = urllib.request.Request(
            f"{base_url}/download",
            data=payload_bytes,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(post_req, timeout=3) as resp:
            assert resp.status == 200
            resp_json = json.loads(resp.read().decode("utf-8"))
            assert resp_json == {"success": True, "message": "Enqueued in FlashDM"}

        assert len(received) == 1
        assert received[0].url == "https://example.com/archive.zip"
        assert received[0].referrer == "https://example.com/releases"
        assert received[0].title == "Release Archive"

        # 5. POST /download invalid URL rejected with 400
        bad_bytes = json.dumps({"url": "ftp://invalid.example.com/file"}).encode("utf-8")
        bad_req = urllib.request.Request(
            f"{base_url}/download",
            data=bad_bytes,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(bad_req, timeout=3)
        assert exc_info.value.code == 400
    finally:
        bridge.shutdown()
        assert bridge.is_running is False


def test_http_bridge_handles_port_in_use_gracefully(monkeypatch: pytest.MonkeyPatch) -> None:
    def raise_os_error(*_args: object, **_kwargs: object) -> None:
        raise OSError("Address already in use")

    monkeypatch.setattr("idm.core.bridge._BridgeHTTPServer", raise_os_error)
    bridge = HttpBridge(on_download=lambda _p: None)
    assert bridge.start() is False
    assert bridge.is_running is False


def test_controller_bridge_handoff_and_shutdown(tmp_path: Path) -> None:
    win = FakeAppWindow(tmp_path)
    mgr = FakeManager()
    store = SettingsStore(tmp_path / "settings.json")
    settings = Settings(download_dir=str(tmp_path))

    bridge = HttpBridge(on_download=lambda _p: None, host="127.0.0.1", port=0)
    bridge.start()

    ctrl = AppController(win, mgr, store, settings, FFMPEG_TOOLS, bridge=bridge)  # type: ignore
    ctrl.enqueue_from_bridge(
        BridgePayload(
            url="https://example.com/installer.exe",
            referrer="https://example.com",
            title="Flash Installer",
        )
    )

    assert mgr.submitted_req is not None
    assert mgr.submitted_req.url == "https://example.com/installer.exe"
    assert win.current_ui_state == UiState.BUSY
    assert "Enqueued from browser extension" in win.status_bar.last_status

    # Simulate idle close and verify bridge shuts down cleanly
    mgr.all_done = True
    ctrl.on_close_requested()
    assert bridge.is_running is False


def test_chrome_extension_manifest_v3_and_assets_exist() -> None:
    ext_dir = Path(__file__).resolve().parent.parent.parent / "extension"
    manifest_file = ext_dir / "manifest.json"
    assert manifest_file.is_file()

    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    assert manifest["manifest_version"] == 3
    assert manifest["short_name"] == "FlashDM"
    assert "contextMenus" in manifest["permissions"]
    assert "activeTab" in manifest["permissions"]
    assert "notifications" in manifest["permissions"]
    assert "http://127.0.0.1:6880/*" in manifest["host_permissions"]

    assert (ext_dir / manifest["background"]["service_worker"]).is_file()
    assert (ext_dir / manifest["action"]["default_popup"]).is_file()
    assert (ext_dir / "popup.css").is_file()
    assert (ext_dir / "popup.js").is_file()

    for icon_rel in manifest["icons"].values():
        icon_path = ext_dir / icon_rel
        assert icon_path.is_file()
        assert icon_path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
