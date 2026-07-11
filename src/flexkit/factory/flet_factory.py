"""
create_flet_app — launch a Flet desktop app with a co-located FastAPI backend.

Both the UI and the HTTP API run in the same Python process. The BackendServer
starts Uvicorn in a daemon thread; Flet takes over the main thread. When the
Flet window closes, stop() signals Uvicorn to exit cleanly.

Usage:
    from flexkit.factory.config import FrameworkConfig
    from flexkit.factory.flet_factory import create_flet_app

    config = FrameworkConfig(frontend="flet", ...)

    def main(page):
        ...

    create_flet_app(config, main)
"""
from typing import Callable

import flet as ft

from flexkit.api.server import BackendServer
from flexkit.factory.app_factory import create_app
from flexkit.factory.config import FrameworkConfig


def create_flet_app(config: FrameworkConfig, page_fn: Callable) -> None:
    """Start the HTTP backend then hand control to the Flet event loop.

    Args:
        config:   Framework configuration (must have frontend="flet").
        page_fn:  Flet target function — receives ft.Page, builds the UI.
    """
    app = create_app(config)
    server = BackendServer(app, host=config.host, port=config.port)
    server.start()
    ft.app(target=page_fn)
    server.stop()
