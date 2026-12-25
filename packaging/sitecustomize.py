"""Load DLL paths for the embedded Windows runtime after installation."""

import importlib.util
import os
from pathlib import Path

browsers = Path(__file__).resolve().parents[1] / "browsers"
if browsers.is_dir():
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(browsers)

if importlib.util.find_spec("pywin32_bootstrap"):
    import pywin32_bootstrap  # noqa: F401
