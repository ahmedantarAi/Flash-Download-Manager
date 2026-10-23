"""Pytest configuration and global fixtures."""

from collections.abc import Generator
from pathlib import Path

import pytest

from tests.integration.local_http_server import LocalHttpServer


@pytest.fixture
def tmp_dir(tmp_path: Path) -> Path:
    return tmp_path


@pytest.fixture
def local_server() -> Generator[LocalHttpServer, None, None]:
    server = LocalHttpServer()
    server.start()
    try:
        yield server
    finally:
        server.stop()
