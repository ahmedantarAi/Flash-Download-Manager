"""Unit and integration tests for Local HTTP Bridge and Chrome Extension Manifest V3."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from idm import __version__
from idm.config import APP_VERSION
from idm.core.bridge import (
    BRIDGE_TOKEN_HEADER,
    BridgePayload,
    HttpBridge,
    load_or_create_bridge_token,
)
from idm.gui.controller import AppController
from idm.gui.view_models import UiState
from idm.utils.settings_store import Settings, SettingsStore
from tests.unit.test_controller import FFMPEG_TOOLS, FakeAppWindow, FakeManager


def test_http_bridge_health_options_and_authenticated_download() -> None:
    received: list[BridgePayload] = []
    bridge = HttpBridge(on_download=received.append, host="127.0.0.1", port=0)
    assert bridge.start() is True
    assert bridge.is_running is True
    assert len(bridge.token) >= 32
    base_url = f"http://127.0.0.1:{bridge.port}"
    chrome_origin = "chrome-extension://abcdefghijklmnopabcdefghijklmnop"
    firefox_origin = "moz-extension://12345678-1234-1234-1234-123456789abc"

    try:
        # 1. GET /health without Origin (non-browser local client) -> no wildcard CORS
        with urllib.request.urlopen(f"{base_url}/health", timeout=3) as resp:
            assert resp.status == 200
            assert resp.headers.get("Access-Control-Allow-Origin") is None
            assert resp.headers.get("Vary") == "Origin"
            body = json.loads(resp.read().decode("utf-8"))
            assert body == {
                "status": "ok",
                "app": "FlashDownloadManager",
                "version": APP_VERSION,
            }
            assert APP_VERSION == __version__ == "3.0.0"

        # 2. GET /ping with allowed Chrome extension Origin -> echoes exact origin (never '*')
        ping_req = urllib.request.Request(
            f"{base_url}/ping",
            headers={"Origin": chrome_origin},
            method="GET",
        )
        with urllib.request.urlopen(ping_req, timeout=3) as resp:
            assert resp.status == 200
            assert resp.headers.get("Access-Control-Allow-Origin") == chrome_origin
            assert resp.headers.get("Access-Control-Allow-Origin") != "*"
            body_ping = json.loads(resp.read().decode("utf-8"))
            assert body_ping["status"] == "ok"

        # 3. OPTIONS /download (CORS preflight) with allowed extension Origin
        opt_req = urllib.request.Request(
            f"{base_url}/download",
            headers={"Origin": firefox_origin},
            method="OPTIONS",
        )
        with urllib.request.urlopen(opt_req, timeout=3) as resp:
            assert resp.status == 204
            assert resp.headers.get("Access-Control-Allow-Origin") == firefox_origin
            assert "POST" in (resp.headers.get("Access-Control-Allow-Methods") or "")
            allow_headers = resp.headers.get("Access-Control-Allow-Headers") or ""
            assert "Content-Type" in allow_headers
            assert BRIDGE_TOKEN_HEADER in allow_headers

        # 4. POST /download valid payload + valid token + Chrome extension origin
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
            headers={
                "Content-Type": "application/json",
                "Origin": chrome_origin,
                BRIDGE_TOKEN_HEADER: bridge.token,
            },
            method="POST",
        )
        with urllib.request.urlopen(post_req, timeout=3) as resp:
            assert resp.status == 200
            assert resp.headers.get("Access-Control-Allow-Origin") == chrome_origin
            resp_json = json.loads(resp.read().decode("utf-8"))
            assert resp_json == {"success": True, "message": "Enqueued in FlashDM"}

        # 5. POST /download valid payload + valid token without Origin (local non-browser client)
        local_req = urllib.request.Request(
            f"{base_url}/download",
            data=json.dumps({"url": "https://example.com/local.tar.gz"}).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                BRIDGE_TOKEN_HEADER: bridge.token,
            },
            method="POST",
        )
        with urllib.request.urlopen(local_req, timeout=3) as resp:
            assert resp.status == 200
            assert resp.headers.get("Access-Control-Allow-Origin") is None

        assert len(received) == 2
        assert received[0].url == "https://example.com/archive.zip"
        assert received[0].referrer == "https://example.com/releases"
        assert received[0].title == "Release Archive"
        assert received[1].url == "https://example.com/local.tar.gz"

        # 6. POST /download invalid URL with valid token rejected with 400
        bad_bytes = json.dumps({"url": "ftp://invalid.example.com/file"}).encode("utf-8")
        bad_req = urllib.request.Request(
            f"{base_url}/download",
            data=bad_bytes,
            headers={
                "Content-Type": "application/json",
                BRIDGE_TOKEN_HEADER: bridge.token,
            },
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(bad_req, timeout=3)
        assert exc_info.value.code == 400
    finally:
        bridge.shutdown()
        assert bridge.is_running is False


def test_http_bridge_rejects_web_origins_and_invalid_tokens() -> None:
    received: list[BridgePayload] = []
    bridge = HttpBridge(on_download=received.append, host="127.0.0.1", port=0)
    assert bridge.start() is True
    base_url = f"http://127.0.0.1:{bridge.port}"
    chrome_origin = "chrome-extension://abcdefghijklmnopabcdefghijklmnop"
    payload_bytes = json.dumps({"url": "https://example.com/payload.exe"}).encode("utf-8")

    try:
        # 1. Reject http:// and https:// web origins on GET, OPTIONS, and POST (even with valid token)
        for bad_origin in (
            "https://evil.example.com",
            "http://evil.example.com",
            "http://127.0.0.1:8080",
            "null",
            "chrome-extension://bad/path",
        ):
            for method, path, data in (
                ("GET", "/health", None),
                ("OPTIONS", "/download", None),
                ("POST", "/download", payload_bytes),
            ):
                req = urllib.request.Request(
                    f"{base_url}{path}",
                    data=data,
                    headers={
                        "Origin": bad_origin,
                        "Content-Type": "application/json",
                        BRIDGE_TOKEN_HEADER: bridge.token,
                    },
                    method=method,
                )
                with pytest.raises(urllib.error.HTTPError) as exc_info:
                    urllib.request.urlopen(req, timeout=3)
                assert exc_info.value.code == 403
                assert exc_info.value.headers.get("Access-Control-Allow-Origin") is None

        # 2. Reject missing token on POST /download with 401
        missing_tok_req = urllib.request.Request(
            f"{base_url}/download",
            data=payload_bytes,
            headers={
                "Content-Type": "application/json",
                "Origin": chrome_origin,
            },
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(missing_tok_req, timeout=3)
        assert exc_info.value.code == 401

        # 3. Reject wrong token on POST /download with 401
        wrong_tok_req = urllib.request.Request(
            f"{base_url}/download",
            data=payload_bytes,
            headers={
                "Content-Type": "application/json",
                "Origin": chrome_origin,
                BRIDGE_TOKEN_HEADER: "wrong-token-value",
            },
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(wrong_tok_req, timeout=3)
        assert exc_info.value.code == 401

        assert received == []
    finally:
        bridge.shutdown()


def test_load_or_create_bridge_token_persists_token(tmp_path: Path) -> None:
    token_file = tmp_path / "bridge_token"
    first = load_or_create_bridge_token(token_file)
    assert len(first) >= 32
    assert token_file.is_file()

    second = load_or_create_bridge_token(token_file)
    assert second == first


def test_http_bridge_rejects_empty_explicit_token() -> None:
    with pytest.raises(ValueError):
        HttpBridge(on_download=lambda _p: None, token="   ")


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
    assert "storage" in manifest["permissions"]
    assert "http://127.0.0.1:6880/*" in manifest["host_permissions"]

    bg_file = ext_dir / manifest["background"]["service_worker"]
    popup_html = ext_dir / manifest["action"]["default_popup"]
    assert bg_file.is_file()
    assert popup_html.is_file()
    assert (ext_dir / "popup.css").is_file()
    assert (ext_dir / "popup.js").is_file()

    assert BRIDGE_TOKEN_HEADER in bg_file.read_text(encoding="utf-8")
    assert "bridge-token-input" in popup_html.read_text(encoding="utf-8")

    for icon_rel in manifest["icons"].values():
        icon_path = ext_dir / icon_rel
        assert icon_path.is_file()
        assert icon_path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
