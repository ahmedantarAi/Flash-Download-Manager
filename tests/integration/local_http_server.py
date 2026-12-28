"""Local HTTP server fixture for testing direct downloads, chunking, ranges, and retries."""

from __future__ import annotations

import re
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PAYLOAD_SIZE = 8 * 1024 * 1024  # 8 MiB
TEST_PAYLOAD = bytes(range(256)) * (PAYLOAD_SIZE // 256)
TEST_ETAG = '"test-etag-12345"'


class LocalTestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:
        # Suppress noisy HTTP request logging during tests
        pass

    def do_GET(self) -> None:
        path = self.path

        if path == "/404":
            self.send_error(404, "File Not Found")
            return

        if path == "/500-then-ok":
            counter = getattr(self.server, "fail_500_count", 0)
            if counter < 1:
                self.server.fail_500_count = counter + 1
                self.send_error(500, "Internal Server Error")
                return
            self._serve_full(TEST_PAYLOAD, content_type="application/octet-stream")
            return

        if path == "/cd":
            headers = {
                "Content-Disposition": "attachment; filename*=UTF-8''r%C3%A9sum%C3%A9.pdf",
                "Content-Type": "application/pdf",
                "Content-Length": str(len(TEST_PAYLOAD)),
            }
            self._serve_with_headers(200, headers, TEST_PAYLOAD)
            return

        if path == "/nolength":
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(TEST_PAYLOAD)
            return

        if path == "/norange":
            # Server that ignores Range requests and always serves 200 OK
            self._serve_full(TEST_PAYLOAD, content_type="application/octet-stream")
            return

        if path == "/slow":
            self.send_response(200)
            self.send_header("Content-Length", str(len(TEST_PAYLOAD)))
            self.send_header("Content-Type", "application/octet-stream")
            self.end_headers()
            # Send small chunk then sleep to trigger read timeout
            self.wfile.write(b"slow")
            self.wfile.flush()
            time.sleep(2.0)
            self.wfile.write(TEST_PAYLOAD[4:])
            return

        if path == "/drop":
            drop_count = getattr(self.server, "drop_count", 0)
            range_header = self.headers.get("Range")

            if drop_count < 1 and not range_header:
                self.server.drop_count = drop_count + 1
                self.send_response(200)
                self.send_header("Content-Length", str(len(TEST_PAYLOAD)))
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("ETag", TEST_ETAG)
                self.end_headers()
                # Send only 3 MiB then drop socket connection
                cutoff = 3 * 1024 * 1024
                self.wfile.write(TEST_PAYLOAD[:cutoff])
                self.wfile.flush()
                # Abruptly close socket
                try:
                    self.connection.shutdown(socket.SHUT_RDWR)
                    self.connection.close()
                except Exception:
                    pass
                return

            # After first drop or with Range, handle Range normally
            self._handle_range_or_full()
            return

        if path in ("/file.bin", "/archive.bin"):
            self._handle_range_or_full()
            return

        self.send_error(404, "Unknown test path")

    def _handle_range_or_full(self) -> None:
        range_header = self.headers.get("Range")
        if_range = self.headers.get("If-Range")

        if if_range and if_range != TEST_ETAG:
            # Validator mismatch, serve 200 full
            self._serve_full(TEST_PAYLOAD, content_type="application/octet-stream")
            return

        if range_header:
            m = re.match(r"bytes=(\d+)-(\d*)", range_header)
            if m:
                start = int(m.group(1))
                end = int(m.group(2)) if m.group(2) else len(TEST_PAYLOAD) - 1
                if start >= len(TEST_PAYLOAD):
                    err_body = b"416 Range Not Satisfiable"
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{len(TEST_PAYLOAD)}")
                    self.send_header("Content-Type", "text/plain")
                    self.send_header("Content-Length", str(len(err_body)))
                    self.end_headers()
                    self.wfile.write(err_body)
                    return

                data = TEST_PAYLOAD[start : end + 1]
                self.send_response(206)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Range", f"bytes {start}-{end}/{len(TEST_PAYLOAD)}")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("ETag", TEST_ETAG)
                self.end_headers()
                self.wfile.write(data)
                return

        # No range: 200 OK full
        self._serve_full(TEST_PAYLOAD, content_type="application/octet-stream")

    def _serve_full(self, data: bytes, content_type: str) -> None:
        headers = {
            "Content-Type": content_type,
            "Content-Length": str(len(data)),
            "Accept-Ranges": "bytes",
            "ETag": TEST_ETAG,
        }
        self._serve_with_headers(200, headers, data)

    def _serve_with_headers(self, code: int, headers: dict[str, str], data: bytes) -> None:
        self.send_response(code)
        for k, v in headers.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)


class LocalHttpServer:
    def __init__(self) -> None:
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), LocalTestHandler)
        self.server.drop_count = 0
        self.server.fail_500_count = 0
        self.port = self.server.server_address[1]
        self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self._thread.join(timeout=2.0)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"
