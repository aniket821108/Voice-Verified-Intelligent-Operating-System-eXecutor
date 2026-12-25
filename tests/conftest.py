"""Shared pytest fixtures for isolated VYRONIX Phase 1 test suites."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from vyronix.config import VyronixSettings
from vyronix.core.container import ApplicationContainer, build_container
from vyronix.core.secret_vault import InMemorySecretVault


@pytest.fixture
def tmp_settings(tmp_path: Path) -> VyronixSettings:
    """Create isolated VyronixSettings confined strictly to pytest tmp_path."""
    workspace = tmp_path / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)
    return VyronixSettings(
        _env_file=None,
        env="testing",
        host="127.0.0.1",
        port=28491,
        project_root=workspace,
        data_dir=workspace / "data",
        log_dir=workspace / "logs",
        db_path=workspace / "data" / "vyronix_test.db",
        audit_log_path=workspace / "logs" / "audit.jsonl",
        allowed_workspace_roots=[workspace],
        max_auth_failures=3,
        auth_lockout_seconds=30,
        approval_ttl_seconds=120,
    )


@pytest.fixture
async def container(tmp_settings: VyronixSettings) -> AsyncIterator[ApplicationContainer]:
    """Provide an initialized ApplicationContainer with isolated InMemorySecretVault."""
    vault = InMemorySecretVault()
    app_container = build_container(tmp_settings, vault=vault)
    await app_container.startup()
    try:
        yield app_container
    finally:
        await app_container.shutdown()


@pytest.fixture
def unstarted_container(tmp_settings: VyronixSettings) -> ApplicationContainer:
    """Provide an unstarted ApplicationContainer for threaded EmbeddedBackendServer tests."""
    return build_container(tmp_settings, vault=InMemorySecretVault())
