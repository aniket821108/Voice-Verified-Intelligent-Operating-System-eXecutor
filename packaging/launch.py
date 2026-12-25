"""Start the isolated Python runtime without changing the system Python."""

import ctypes
import os
import subprocess
import sys
from pathlib import Path

base = Path(sys.executable).resolve().parent
os.environ.pop("_MEIPASS2", None)
ctypes.windll.kernel32.SetDllDirectoryW(None)
runtime = base / "runtime" / "pythonw.exe"
if not runtime.is_file():
    raise SystemExit("Reinstall VYRONIX to restore the runtime.")
raise SystemExit(subprocess.call([str(runtime), "-m", "vyronix", "ui"], cwd=base))  # noqa: S603
