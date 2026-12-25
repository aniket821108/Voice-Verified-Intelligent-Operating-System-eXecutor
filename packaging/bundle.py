"""Assemble dependencies from an isolated build environment, never from user data."""

import hashlib
import json
import sys
import zipfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
build = root / "build"
site = Path(sys.prefix) / "Lib" / "site-packages"
skip = {
    "pip",
    "pytest",
    "_pytest",
    "pytest_asyncio",
    "ruff",
    "PyInstaller",
    "_pyinstaller_hooks_contrib",
    "altgraph",
    "__pycache__",
    "pywin32_system32_unused",
}
with zipfile.ZipFile(
    build / "libraries.zip", "w", zipfile.ZIP_DEFLATED, compresslevel=2
) as archive:
    for path in site.rglob("*"):
        rel = path.relative_to(site)
        if set(rel.parts) & skip or path.is_symlink() or not path.is_file():
            continue
        if rel.name.startswith("__editable__") or path.suffix in {".pyc", ".pth", ".pyo"}:
            continue
        if rel.name == "direct_url.json" or rel.parts[0].startswith("vyronix"):
            continue
        archive.write(path, rel.as_posix())
with (build / "libraries.zip").open("rb") as inp:
    digest = hashlib.file_digest(inp, "sha256").hexdigest()
(build / "libraries.json").write_text(json.dumps({"sha256": digest}), encoding="ascii")
print(digest, flush=True)
