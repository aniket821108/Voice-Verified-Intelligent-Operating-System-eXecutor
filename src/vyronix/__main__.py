"""Module entrypoint allowing `python -m vyronix`."""

from __future__ import annotations

import sys

from vyronix.cli import main

if __name__ == "__main__":
    sys.exit(main())
