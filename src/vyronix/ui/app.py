"""Desktop UI entrypoint launching embedded FastAPI core + PySide6 window."""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from vyronix.config import VyronixSettings, get_settings
from vyronix.core.container import build_container
from vyronix.ui.client import EmbeddedBackendServer, VyronixApiClient
from vyronix.ui.main_window import VyronixMainWindow


def run_desktop_app(settings: VyronixSettings | None = None) -> int:
    """Boot the embedded FastAPI backend and launch the PySide6 desktop console."""
    cfg = settings or get_settings()
    container = build_container(cfg)
    backend = EmbeddedBackendServer(container)
    backend.start()

    qt_app = QApplication.instance() or QApplication(sys.argv)
    client = VyronixApiClient(
        base_url=backend.base_url,
        local_api_token=container.local_api_token,
    )
    window = VyronixMainWindow(api_client=client, settings=cfg)
    window.show()

    try:
        return int(qt_app.exec())
    finally:
        client.close()
        backend.stop()
