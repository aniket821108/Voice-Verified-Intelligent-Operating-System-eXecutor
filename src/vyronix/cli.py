"""Command-line interface for VYRONIX (desktop UI, headless backend, diagnostics)."""

from __future__ import annotations

import argparse
import asyncio
import sys

import uvicorn

from vyronix.config import get_settings
from vyronix.core.container import build_container
from vyronix.main import create_app


async def _run_diagnostics() -> int:
    settings = get_settings()
    container = build_container(settings)
    await container.startup()
    valid, errors = container.audit_logger.verify_chain()
    tool_count = len(container.registry.list_tools())
    await container.shutdown()
    print(f"VYRONIX diagnostics: tools={tool_count}, audit_valid={valid}, errors={len(errors)}")
    return 0 if valid else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="vyronix", description="VYRONIX Core Controller")
    parser.add_argument(
        "mode",
        nargs="?",
        default="ui",
        choices=["ui", "server", "check", "connect"],
        help="Execution mode: ui (Desktop + Backend), server (Headless API), check (Diagnostics)",
    )
    parser.add_argument("--service", choices=["gmail", "github", "calendar"])
    args = parser.parse_args(argv)
    if args.mode == "connect":
        from getpass import getpass

        from vyronix.core.secret_vault import WindowsCredentialVault

        if not args.service or not sys.stdin.isatty():
            parser.error("Run connect --service from an interactive terminal.")
        vault = WindowsCredentialVault()
        if not vault.is_os_backed:
            parser.error("Windows Credential Manager is required.")
        token = getpass("Read-only MCP access token (blank to cancel) ").strip()
        if token:
            vault.set_secret("mcp_" + args.service, token)
            if not vault.is_os_backed:
                parser.error("Windows Credential Manager could not save the token.")
            print("Saved in Windows Credential Manager.")
        return 0

    if args.mode == "check":
        return asyncio.run(_run_diagnostics())

    if args.mode == "server":
        settings = get_settings()
        container = build_container(settings)
        app = create_app(container)
        uvicorn.run(app, host=settings.host, port=settings.port, log_level="info")
        return 0

    from vyronix.ui.app import run_desktop_app

    return run_desktop_app()


if __name__ == "__main__":
    sys.exit(main())
