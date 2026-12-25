"""Validate an extracted Windows runtime offline, without opening personal data or devices."""

import asyncio
import logging
import os
import tempfile
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
import cv2
import jobspy
import keyring
import sounddevice
import win32crypt
from PySide6.QtWidgets import QApplication

from vyronix.browser import demo_form
from vyronix.config import VyronixSettings
from vyronix.core.container import build_container
from vyronix.core.secret_vault import InMemorySecretVault
from vyronix.ui.client import EmbeddedBackendServer, VyronixApiClient
from vyronix.ui.main_window import VyronixMainWindow
from vyronix.voice.engine import Engine

print(
    "Embedded modules",
    cv2.__version__,
    jobspy.__name__,
    sounddevice.__name__,
    win32crypt.__name__,
    type(keyring.get_keyring()).__name__,
    flush=True,
)
with tempfile.TemporaryDirectory() as folder:
    settings = VyronixSettings(_env_file=None, env="testing", project_root=Path(folder))
    core = build_container(settings, vault=InMemorySecretVault())
    backend = EmbeddedBackendServer(core, port=0)
    backend.start(timeout_seconds=40)
    app = QApplication([])
    client = VyronixApiClient(backend.base_url, core.local_api_token)
    try:
        window = VyronixMainWindow(api_client=client, settings=settings, enable_polling=False)
        window.show()
        app.processEvents()
        print(client.get_health(), len(client.get_tools()), flush=True)
        assert (
            client.plan("run", {"commands": ["open editor", "start service", "open browser"]})[
                "status"
            ]
            == "SUCCESS"
        )
        window.close()
    finally:
        client.close()
        backend.stop()
        logging.shutdown()
print("Browser", asyncio.run(demo_form()), flush=True)
engine = Engine(Path("data/models").resolve())
for name in ["speaker", "whisper", "detector", "synthesizer"]:
    getattr(engine, name)
    print(name, "loaded", flush=True)
print("Offline smoke passed")
