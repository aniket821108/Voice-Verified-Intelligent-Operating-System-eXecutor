"""Dependency injection container wiring VYRONIX Phase 1 core subsystems."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass

from vyronix.browser import BrowserBridge
from vyronix.config import VyronixSettings, get_settings
from vyronix.core.approvals import ApprovalManager
from vyronix.core.audit import AuditLogger
from vyronix.core.logging import configure_logging
from vyronix.core.secret_vault import SecretVault, WindowsCredentialVault
from vyronix.core.security import AuthRateLimiter, NonceTracker, SessionAuthManager
from vyronix.core.state import RuntimeStateManager
from vyronix.db.session import DatabaseManager
from vyronix.knowledge import Knowledge
from vyronix.tools.builtin import register_builtin_tools
from vyronix.tools.desktop import register_desktop_sandbox
from vyronix.tools.permissions import PermissionManager
from vyronix.tools.registry import ToolRegistry
from vyronix.tools.work import register_work

_PIN_VAULT_KEY = "security_pin_digest"


class SecurityPinManager:
    """Manages salted PBKDF2-SHA256 verification of the owner's fallback/Level-4 PIN."""

    def __init__(self, vault: SecretVault) -> None:
        self._vault = vault

    def is_configured(self) -> bool:
        return self._vault.get_secret(_PIN_VAULT_KEY) is not None

    def set_pin(self, pin: str) -> None:
        cleaned = pin.strip()
        if len(cleaned) < 4 or len(cleaned) > 32:
            raise ValueError("PIN must be between 4 and 32 characters.")
        salt = secrets.token_bytes(16)
        digest = hashlib.pbkdf2_hmac("sha256", cleaned.encode("utf-8"), salt, 200_000)
        self._vault.set_secret(_PIN_VAULT_KEY, f"{salt.hex()}:{digest.hex()}")

    def verify_pin(self, pin: str) -> bool:
        stored = self._vault.get_secret(_PIN_VAULT_KEY)
        if not stored or ":" not in stored:
            return False
        salt_hex, digest_hex = stored.split(":", 1)
        try:
            salt = bytes.fromhex(salt_hex)
            expected = bytes.fromhex(digest_hex)
        except ValueError:
            return False
        candidate = hashlib.pbkdf2_hmac("sha256", pin.strip().encode("utf-8"), salt, 200_000)
        return hmac.compare_digest(candidate, expected)


@dataclass
class ApplicationContainer:
    """Holds initialized core services for the FastAPI server, CLI, and Desktop UI."""

    settings: VyronixSettings
    vault: SecretVault
    local_api_token: str
    db: DatabaseManager
    audit_logger: AuditLogger
    state_manager: RuntimeStateManager
    registry: ToolRegistry
    auth_manager: SessionAuthManager
    nonce_tracker: NonceTracker
    rate_limiter: AuthRateLimiter
    approval_manager: ApprovalManager
    permission_manager: PermissionManager
    pin_manager: SecurityPinManager
    browser: BrowserBridge
    _started: bool = False

    async def startup(self) -> None:
        """Initialize logging, DB schema, and builtin deterministic tools."""
        if self._started:
            return
        configure_logging(self.settings)
        await self.db.create_schema()
        if self.registry.get("system.get_time") is None:
            register_builtin_tools(self.registry, self.settings, self.audit_logger)
            register_desktop_sandbox(self.registry)
            self.browser.register(self.registry)
            Knowledge(self.db, self.settings).register(self.registry)
            register_work(self.registry, self.db, self.settings, self.vault)
        self._started = True

    async def shutdown(self) -> None:
        """Dispose database pools cleanly on exit."""
        await self.db.dispose()
        self._started = False


def build_container(
    settings: VyronixSettings | None = None,
    vault: SecretVault | None = None,
) -> ApplicationContainer:
    """Construct and wire an isolated VYRONIX ApplicationContainer."""
    cfg = settings or get_settings()
    cfg.ensure_directories()
    secret_vault = vault or WindowsCredentialVault()
    api_token = secret_vault.get_or_create_api_token()
    signing_secret = secret_vault.get_secret("session_signing_secret")
    if not signing_secret:
        signing_secret = secrets.token_urlsafe(32)
        secret_vault.set_secret("session_signing_secret", signing_secret)

    db = DatabaseManager.from_settings(cfg)
    audit_logger = AuditLogger(cfg.resolved_audit_log_path)
    state_manager = RuntimeStateManager()
    registry = ToolRegistry()
    auth_manager = SessionAuthManager(
        signing_secret=signing_secret,
        ttl_seconds=cfg.auth_token_ttl_seconds,
    )
    nonce_tracker = NonceTracker(ttl_seconds=cfg.auth_token_ttl_seconds)
    rate_limiter = AuthRateLimiter(
        max_failures=cfg.max_auth_failures,
        lockout_seconds=cfg.auth_lockout_seconds,
    )
    approval_manager = ApprovalManager(
        db=db,
        audit_logger=audit_logger,
        ttl_seconds=cfg.approval_ttl_seconds,
    )
    permission_manager = PermissionManager(
        settings=cfg,
        registry=registry,
        auth_manager=auth_manager,
        nonce_tracker=nonce_tracker,
        rate_limiter=rate_limiter,
        approval_manager=approval_manager,
        audit_logger=audit_logger,
        state_manager=state_manager,
    )
    pin_manager = SecurityPinManager(secret_vault)

    return ApplicationContainer(
        settings=cfg,
        vault=secret_vault,
        local_api_token=api_token,
        db=db,
        audit_logger=audit_logger,
        state_manager=state_manager,
        registry=registry,
        auth_manager=auth_manager,
        nonce_tracker=nonce_tracker,
        rate_limiter=rate_limiter,
        approval_manager=approval_manager,
        permission_manager=permission_manager,
        pin_manager=pin_manager,
        browser=BrowserBridge(),
    )
