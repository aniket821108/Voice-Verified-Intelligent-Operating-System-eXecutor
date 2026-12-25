"""Run once during setup, before the database or credentials are accessed."""

import hashlib
import json
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

source = Path(sys.argv[1])
target = Path(sys.executable).parent / "Lib" / "site-packages"
with source.open("rb") as f:
    if (
        hashlib.file_digest(f, "sha256").hexdigest()
        != json.loads(source.with_suffix(".json").read_text())["sha256"]
    ):
        raise SystemExit("Invalid runtime package")
with zipfile.ZipFile(source) as archive:
    names = archive.namelist()
    for name in names:
        if ".." in Path(name).parts or Path(name).is_absolute():
            raise ValueError("Invalid runtime entry")
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda name: archive.extract(name, target), names))
