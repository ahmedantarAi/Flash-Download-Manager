"""Local HTTP Bridge for Flash Download Manager browser extension integration.

Provides a lightweight, authenticated HTTP server bound strictly to 127.0.0.1
using Python's built-in ``ThreadingHTTPServer``.
"""

from __future__ import annotations

import hmac
import json
import logging
import os
import re
import secrets
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Final

import platformdirs

from idm.config import (
    APP_AUTHOR,
    APP_NAME,
    APP_VERSION,
    DEFAULT_BRIDGE_HOST,
    DEFAULT_BRIDGE_PORT,
)
from idm.utils.url_tools import is_valid_http_url, normalize_url

logger = logging.getLogger(__name__)

_MAX_BODY_BYTES: Final[int] = 64 * 1024
BRIDGE_TOKEN_HEADER: Final[str] = "X-FlashDM-Token"
BRIDGE_TOKEN_FILENAME: Final[str] = "bridge_token"

_EXTENSION_ORIGIN_RE: Final[re.Pattern[str]] = re.compile(
    r"^(?:chrome-extension|moz-extension|safari-web-extension)://[A-Za-z0-9-]+$"
)


def generate_bridge_token() -> str:
    """Return a fresh cryptographically random URL-safe bearer token."""
    return secrets.token_urlsafe(32)


def default_bridge_token_path() -> Path:
    """Return the default per-user file path storing the local HTTP bridge token."""
    return Path(platformdirs.user_config_dir(APP_NAME, APP_AUTHOR)) / BRIDGE_TOKEN_FILENAME


def load_or_create_bridge_token(token_path: Path | None = None) -> str:
    """Load the persisted bridge token or generate and save a new random token.

    On POSIX systems, the token file is restricted to owner read/write (0o600).
    """
    path = token_path or default_bridge_token_path()
    if path.is_file():
        try:
            existing = path.read_text(encoding="utf-8").strip()
            if len(existing) >= 16:
                return existing
        except OSError as exc:
            logger.warning("Could not read bridge token file %s (%s); regenerating.", path, exc)

    token = generate_bridge_token()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = path.with_name(path.name + ".tmp")
        if os.name != "nt":
            fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(token + "\n")
                fh.flush()
                os.fsync(fh.fileno())
        else:
            with open(tmp_path, "w", encoding="utf-8") as fh:
                fh.write(token + "\n")
                fh.flush()
                os.fsync(fh.fileno())
        os.replace(tmp_path, path)
        if os.name != "nt":
            os.chmod(path, 0o600)
    except OSError as exc:
        logger.warning("Could not persist bridge token to %s (%s); using ephemeral token.", path, exc)
    return token


def is_allowed_extension_origin(origin: str) -> bool:
    """Return True if *origin* is a valid browser extension origin."""
    return bool(_EXTENSION_ORIGIN_RE.fullmatch(origin.strip()))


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
    """HTTP request handler for /health, /ping, /download, and strict CORS preflight."""

    server: _BridgeHTTPServer  # type: ignore[assignment]

    def log_message(self, format: str, *args: Any) -> None:
        logger.debug("HttpBridge %s - %s", self.address_string(), format % args)

    def _validate_origin(self) -> tuple[bool, str | None]:
        """Validate the request Origin header.

        Returns ``(allowed, echo_origin)``.
        - Absent ``Origin`` is allowed for non-browser local clients (no CORS header emitted).
        - Browser extension origins (or explicitly allowlisted origins) are allowed and echoed.
        - Any web origin (``http://``, ``https://``, ``null``, etc.) is rejected with 403.
        """
        raw_origin = self.headers.get("Origin")
        if raw_origin is None:
            return True, None
        origin = raw_origin.strip()
        if not origin:
            return False, None
        if self.server.bridge.is_origin_allowed(origin):
            return True, origin
        return False, None

    def _send_cors_headers(self, allowed_origin: str | None) -> None:
        self.send_header("Vary", "Origin")
        if allowed_origin is not None:
            self.send_header("Access-Control-Allow-Origin", allowed_origin)
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header(
                "Access-Control-Allow-Headers",
                f"Content-Type, {BRIDGE_TOKEN_HEADER}",
            )

    def _send_json(
        self,
        status: int,
        data: dict[str, Any],
        *,
        allowed_origin: str | None = None,
    ) -> None:
        raw = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self._send_cors_headers(allowed_origin)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_OPTIONS(self) -> None:
        allowed, origin = self._validate_origin()
        if not allowed:
            self._send_json(
                HTTPStatus.FORBIDDEN,
                {"success": False, "error": "Forbidden origin."},
            )
            return

        self.send_response(HTTPStatus.NO_CONTENT)
        self._send_cors_headers(origin)
        if origin is None:
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header(
                "Access-Control-Allow-Headers",
                f"Content-Type, {BRIDGE_TOKEN_HEADER}",
            )
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:
        allowed, origin = self._validate_origin()
        if not allowed:
            self._send_json(
                HTTPStatus.FORBIDDEN,
                {"success": False, "error": "Forbidden origin."},
            )
            return

        path = self.path.split("?", 1)[0].rstrip("/") or "/"
        if path in ("/health", "/ping"):
            self._send_json(
                HTTPStatus.OK,
                {
                    "status": "ok",
                    "app": APP_NAME,
                    "version": APP_VERSION,
                },
                allowed_origin=origin,
            )
            return

        self._send_json(
            HTTPStatus.NOT_FOUND,
            {"success": False, "error": f"Unknown endpoint: {path}"},
            allowed_origin=origin,
        )

    def do_POST(self) -> None:
        allowed, origin = self._validate_origin()
        if not allowed:
            self._send_json(
                HTTPStatus.FORBIDDEN,
                {"success": False, "error": "Forbidden origin."},
            )
            return

        provided_token = self.headers.get(BRIDGE_TOKEN_HEADER)
        if not self.server.bridge.verify_token(provided_token):
            self._send_json(
                HTTPStatus.UNAUTHORIZED,
                {"success": False, "error": "Missing or invalid authentication token."},
                allowed_origin=origin,
            )
            return

        path = self.path.split("?", 1)[0].rstrip("/") or "/"
        if path != "/download":
            self._send_json(
                HTTPStatus.NOT_FOUND,
                {"success": False, "error": f"Unknown endpoint: {path}"},
                allowed_origin=origin,
            )
            return

        content_length_str = self.headers.get("Content-Length", "0")
        try:
            content_length = int(content_length_str)
        except ValueError:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"success": False, "error": "Invalid Content-Length header."},
                allowed_origin=origin,
            )
            return

        if content_length <= 0 or content_length > _MAX_BODY_BYTES:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"success": False, "error": "Request body must be non-empty JSON."},
                allowed_origin=origin,
            )
            return

        raw_body = self.rfile.read(content_length)
        try:
            payload_dict = json.loads(raw_body.decode("utf-8"))
        except Exception:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"success": False, "error": "Malformed JSON payload."},
                allowed_origin=origin,
            )
            return

        if not isinstance(payload_dict, dict):
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"success": False, "error": "JSON payload must be an object."},
                allowed_origin=origin,
            )
            return

        raw_url = payload_dict.get("url")
        if not isinstance(raw_url, str) or not raw_url.strip():
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"success": False, "error": "Missing or empty 'url' field."},
                allowed_origin=origin,
            )
            return

        cleaned_url = normalize_url(raw_url)
        if not is_valid_http_url(cleaned_url):
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"success": False, "error": "URL must use http:// or https:// scheme."},
                allowed_origin=origin,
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
                allowed_origin=origin,
            )
            return

        self._send_json(
            HTTPStatus.OK,
            {"success": True, "message": "Enqueued in FlashDM"},
            allowed_origin=origin,
        )


class HttpBridge:
    """Background HTTP server listening on 127.0.0.1 for authenticated browser extension requests."""

    def __init__(
        self,
        on_download: Callable[[BridgePayload], None],
        host: str = DEFAULT_BRIDGE_HOST,
        port: int = DEFAULT_BRIDGE_PORT,
        *,
        token: str | None = None,
        allowed_origins: Iterable[str] | None = None,
    ) -> None:
        if token is not None and not token.strip():
            raise ValueError("Bridge token must be a non-empty string.")
        self._on_download = on_download
        self._host = host
        self._port = port
        self._token = token.strip() if token is not None else generate_bridge_token()
        self._allowed_origins: frozenset[str] | None = (
            frozenset(o.strip() for o in allowed_origins if o.strip())
            if allowed_origins is not None
            else None
        )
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
    def token(self) -> str:
        return self._token

    @property
    def is_running(self) -> bool:
        return self._server is not None and self._thread is not None and self._thread.is_alive()

    def verify_token(self, candidate: str | None) -> bool:
        """Constant-time verification of the X-FlashDM-Token header value."""
        if not isinstance(candidate, str) or not candidate.strip():
            return False
        return hmac.compare_digest(candidate.strip(), self._token)

    def is_origin_allowed(self, origin: str) -> bool:
        """Return True when *origin* is permitted to access the local HTTP bridge."""
        cleaned = origin.strip()
        if not cleaned:
            return False
        if self._allowed_origins is not None:
            return cleaned in self._allowed_origins
        return is_allowed_extension_origin(cleaned)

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
                "Local HTTP Bridge listening on http://%s:%d (token authentication enabled)",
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
