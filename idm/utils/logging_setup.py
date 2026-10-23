"""Logging configuration for Flash Download Manager with rotating file handler and console output."""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

import platformdirs

from idm.config import APP_AUTHOR, APP_DISPLAY_NAME, APP_NAME, APP_SHORT_NAME

_LOG_FORMAT = (
    f"%(asctime)s %(levelname)s [{APP_SHORT_NAME}:%(threadName)s] %(name)s: %(message)s"
)


def configure_logging(debug: bool = False) -> Path:
    """Configure root logger with a rotating file handler and console handler."""
    log_dir = Path(platformdirs.user_log_dir(APP_NAME, APP_AUTHOR))
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "flashdm.log"

    root_logger = logging.getLogger()
    level = logging.DEBUG if debug else logging.INFO
    root_logger.setLevel(level)

    # Avoid duplicate handlers if called multiple times
    root_logger.handlers.clear()

    formatter = logging.Formatter(_LOG_FORMAT)

    # Rotating file handler: 1 MiB x 3 backups
    file_handler = RotatingFileHandler(
        log_file,
        maxBytes=1 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setLevel(logging.DEBUG if debug else logging.INFO)
    file_handler.setFormatter(formatter)
    root_logger.addHandler(file_handler)

    # Console handler
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.DEBUG if debug else logging.INFO)
    console_handler.setFormatter(formatter)
    root_logger.addHandler(console_handler)

    root_logger.info("%s (%s) logging initialized at %s", APP_DISPLAY_NAME, APP_SHORT_NAME, log_file)
    return log_file
