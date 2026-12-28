"""Application entry point for Flash Download Manager (FlashDM)."""

from __future__ import annotations

import ctypes
import logging
import os
import sys
from pathlib import Path

from idm.config import APP_DISPLAY_NAME, APP_SHORT_NAME
from idm.core.bridge import (
    HttpBridge,
    default_bridge_token_path,
    load_or_create_bridge_token,
)
from idm.core.manager import DownloadManager
from idm.gui.app_window import AppWindow
from idm.gui.controller import AppController
from idm.utils.logging_setup import configure_logging
from idm.utils.settings_store import SettingsStore
from idm.utils.tool_locator import locate_tools

logger = logging.getLogger(__name__)


def main() -> int:
    """Bootstrap application logging, settings, tool detection, and GUI."""
    if os.name == "nt":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass

    configure_logging(debug="--debug" in sys.argv)
    logger.info("Starting %s (%s)...", APP_DISPLAY_NAME, APP_SHORT_NAME)

    app_root = Path(__file__).resolve().parent
    store = SettingsStore()
    settings = store.load()

    tools = locate_tools(
        settings.ffmpeg_path,
        app_root=app_root,
        aria2c_override=settings.aria2c_path,
    )

    manager = DownloadManager(tools, settings)

    window = AppWindow()
    controller = AppController(window, manager, store, settings, tools, app_root=app_root)
    token_path = default_bridge_token_path()
    bridge_token = load_or_create_bridge_token(token_path)
    bridge = HttpBridge(on_download=controller.enqueue_from_bridge, token=bridge_token)
    if bridge.start():
        logger.info("Browser extension auth token file: %s", token_path)
    controller.set_bridge(bridge)

    window.bind_controller(controller)
    window.start_event_pump(manager.events, controller.handle_event)

    window.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
