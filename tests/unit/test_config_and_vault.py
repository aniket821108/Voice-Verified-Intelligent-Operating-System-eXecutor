"""Unit tests for configuration validation, credential vault, PIN hashing, and log redaction."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from vyronix.config import VyronixSettings
from vyronix.core.container import SecurityPinManager
from vyronix.core.logging import configure_logging, redact_sensitive_text
from vyronix.core.secret_vault import InMemorySecretVault


@pytest.mark.unit
def test_settings_reject_non_localhost_by_default(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Refusing to bind"):
        VyronixSettings(
            project_root=tmp_path,
            host="0.0.0.0",
            allow_non_local_bind=False,
        )


@pytest.mark.unit
def test_settings_create_directories_and_db_urls(tmp_settings: VyronixSettings) -> None:
    tmp_settings.ensure_directories()
    assert tmp_settings.resolved_data_dir.is_dir()
    assert tmp_settings.resolved_log_dir.is_dir()
    assert tmp_settings.async_database_url.startswith("sqlite+aiosqlite:///")
    assert tmp_settings.sync_database_url.startswith("sqlite:///")


@pytest.mark.unit
def test_secret_vault_token_and_pin_verification() -> None:
    vault = InMemorySecretVault()
    t1 = vault.get_or_create_api_token()
    t2 = vault.get_or_create_api_token()
    assert len(t1) >= 32
    assert t1 == t2

    pin_mgr = SecurityPinManager(vault)
    assert not pin_mgr.is_configured()
    pin_mgr.set_pin("849201")
    assert pin_mgr.is_configured()
    assert pin_mgr.verify_pin("849201") is True
    assert pin_mgr.verify_pin("000000") is False


@pytest.mark.unit
def test_secret_redaction_in_logs(tmp_settings: VyronixSettings) -> None:
    raw = (
        "Authorization: Bearer super_secret_token_123456 "
        "openai=sk-proj-abcdefghijklmnopqrstuvwxyz1234 "
        "github=ghp_1234567890abcdefghijklmnopqrstuvwxyz"
    )
    masked = redact_sensitive_text(raw)
    assert "super_secret_token_123456" not in masked
    assert "sk-proj-abcdefghijklmnopqrstuvwxyz1234" not in masked
    assert "ghp_1234567890abcdefghijklmnopqrstuvwxyz" not in masked
    assert "[REDACTED" in masked

    logger = configure_logging(tmp_settings)
    logger.info("Connecting with token=%s", "my_secret_value_99999")
    for h in logger.handlers:
        h.flush()
    log_text = (tmp_settings.resolved_log_dir / "vyronix.log").read_text(encoding="utf-8")
    assert "my_secret_value_99999" not in log_text
    assert "[REDACTED]" in log_text
    for h in list(logger.handlers):
        logger.removeHandler(h)
        h.close()
    logging.shutdown()
