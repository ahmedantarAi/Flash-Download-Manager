"""Local HTTP Bridge for Flash Download Manager browser extension integration.

Provides a lightweight, zero-dependency HTTP server bound strictly to 127.0.0.1
using Python's built-in ``ThreadingHTTPServer``.
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Final

from idm.config import (
    APP_NAME,
    APP_VERSION,
    DEFAULT_BRIDGE_HOST,
    DEFAULT_BRIDGE_PORT,
)
from idm.utils.url_tools import is_valid_http_url, normalize_url

logger = logging.getLogger(__name__)

_MAX_BODY_BYTES: Final[int] = 64 * 1024


@dataclass(frozen=True, slots=True)
class BridgePayload:
    """Validated download payload received from the browser extension."""

    url: str
    referrer: str | None = None
    title: str | None = None


class _BridgeHTTPServer(ThreadingHTTPServer):
    """ThreadingHTTPServer carrying a reference to the parent HttpBridge instance."""

    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        request_handler_class: type[BaseHTTPRequestHandler],
        bridge: HttpBridge,
    ) -> None:
        self.bridge = bridge
        super().__init__(server_address, request_handler_class)


class _BridgeRequestHandler(BaseHTTPRequestHandler):
    """HTTP request handler for /health, /ping, /download, and CORS preflight."""

    server: _BridgeHTTPServer  # type: ignore[assignment]

    def log_message(self, format: str, *args: Any) -> None:
        logger.debug("HttpBridge %s - %s", self.address_string(), format % args)

    def _send_cors_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def _send_json(self, status: int, data: dict[str, Any]) -> None:
        raw = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self._send_cors_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_OPTIONS(self) -> None:
        self.send_response(HTTPStatus.NO_CONTENT)
        self._send_cors_headers()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0].rstrip("/") or "/"
        if path in ("/health", "/ping"):
            self._send_json(
                HTTPStatus.OK,
                {
                    "status": "ok",
                    "app": APP_NAME,
                    "version": APP_VERSION,
                },
            )
            return

        self._send_json(
            HTTPStatus.NOT_FOUND,
            {"success": False, "error": f"Unknown endpoint: {path}"},
        )

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0].rstrip("/") or "/"
        if path != "/download":
            self._send_json(
                HTTPStatus.NOT_FOUND,
                {"success": False, "error": f"Unknown endpoint: {path}"},
            )
            return

        content_length_str = self.headers.get("Content-Length", "0")
        try:
            content_length = int(content_length_str)
        except ValueError:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"success": False, "error": "Invalid Content-Length header."},
            )
            return

        if content_length <= 0 or content_length > _MAX_BODY_BYTES:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"success": False, "error": "Request body must be non-empty JSON."},
            )
            return

        raw_body = self.rfile.read(content_length)
        try:
            payload_dict = json.loads(raw_body.decode("utf-8"))
        except Exception:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"success": False, "error": "Malformed JSON payload."},
            )
            return

        if not isinstance(payload_dict, dict):
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"success": False, "error": "JSON payload must be an object."},
            )
            return

        raw_url = payload_dict.get("url")
        if not isinstance(raw_url, str) or not raw_url.strip():
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"success": False, "error": "Missing or empty 'url' field."},
            )
            return

        cleaned_url = normalize_url(raw_url)
        if not is_valid_http_url(cleaned_url):
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"success": False, "error": "URL must use http:// or https:// scheme."},
            )
            return

        raw_referrer = payload_dict.get("referrer")
        referrer = (
            raw_referrer.strip()
            if isinstance(raw_referrer, str) and raw_referrer.strip()
            else None
        )

        raw_title = payload_dict.get("title")
        title = (
            raw_title.strip()
            if isinstance(raw_title, str) and raw_title.strip()
            else None
        )

        payload = BridgePayload(url=cleaned_url, referrer=referrer, title=title)
        try:
            self.server.bridge.dispatch_download(payload)
        except Exception as exc:
            logger.error("HttpBridge callback error: %s", exc, exc_info=True)
            self._send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {"success": False, "error": "Failed to dispatch download request."},
            )
            return

        self._send_json(
            HTTPStatus.OK,
            {"success": True, "message": "Enqueued in FlashDM"},
        )


class HttpBridge:
    """Background HTTP server listening on 127.0.0.1 for browser extension requests."""

    def __init__(
        self,
        on_download: Callable[[BridgePayload], None],
        host: str = DEFAULT_BRIDGE_HOST,
        port: int = DEFAULT_BRIDGE_PORT,
    ) -> None:
        self._on_download = on_download
        self._host = host
        self._port = port
        self._server: _BridgeHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    @property
    def host(self) -> str:
        return self._host

    @property
    def port(self) -> int:
        if self._server is not None:
            return int(self._server.server_port)
        return self._port

    @property
    def is_running(self) -> bool:
        return self._server is not None and self._thread is not None and self._thread.is_alive()

    def dispatch_download(self, payload: BridgePayload) -> None:
        """Invoke the injected download handoff callback."""
        self._on_download(payload)

    def start(self) -> bool:
        """Start the HTTP server in a daemon thread. Returns False if port is unavailable."""
        with self._lock:
            if self.is_running:
                return True
            try:
                server = _BridgeHTTPServer(
                    (self._host, self._port),
                    _BridgeRequestHandler,
                    self,
                )
            except OSError as exc:
                logger.warning(
                    "Local HTTP Bridge could not bind to %s:%d (%s) — continuing without bridge.",
                    self._host,
                    self._port,
                    exc,
                )
                self._server = None
                return False

            self._server = server
            self._thread = threading.Thread(
                target=server.serve_forever,
                name="flashdm-http-bridge",
                daemon=True,
            )
            self._thread.start()
            logger.info(
                "Local HTTP Bridge listening on http://%s:%d",
                self._host,
                self.port,
            )
            return True

    def shutdown(self, timeout: float = 2.0) -> None:
        """Stop the HTTP server and release the listening socket."""
        with self._lock:
            server = self._server
            thread = self._thread
            self._server = None
            self._thread = None

        if server is not None:
            try:
                server.shutdown()
                server.server_close()
            except Exception as exc:
                logger.debug("HttpBridge shutdown error: %s", exc)

        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)
