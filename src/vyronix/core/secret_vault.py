"""OS-backed secret storage bridge (Windows Credential Locker)."""

from __future__ import annotations

import logging
import secrets
import sys
from abc import ABC, abstractmethod
from pathlib import Path

import keyring
from keyring.errors import KeyringError

logger = logging.getLogger("vyronix.security.vault")

_installed = Path(sys.executable).with_name("python313._pth").exists()
SERVICE_NAME = "VYRONIX.InstalledVault" if _installed else "VYRONIX.LocalVault"
LOCAL_API_TOKEN_KEY = "local_api_bearer_token"  # noqa: S105


class SecretVault(ABC):
    """Abstract secret vault interface so tests can isolate from OS credential store."""

    @abstractmethod
    def set_secret(self, key: str, value: str) -> None:
        """Store a secret value under the given key."""

    @abstractmethod
    def get_secret(self, key: str) -> str | None:
        """Retrieve a secret value by key, or None if missing."""

    @abstractmethod
    def delete_secret(self, key: str) -> bool:
        """Delete a secret by key. Returns True if removed or absent."""

    def get_or_create_api_token(self) -> str:
        """Retrieve or generate a cryptographically random local API bearer token."""
        existing = self.get_secret(LOCAL_API_TOKEN_KEY)
        if existing:
            return existing
        token = secrets.token_urlsafe(32)
        self.set_secret(LOCAL_API_TOKEN_KEY, token)
        return token


class WindowsCredentialVault(SecretVault):
    """Stores credentials securely using the OS keyring (Windows Credential Manager)."""

    def __init__(self, service_name: str = SERVICE_NAME) -> None:
        self._service_name = service_name
        self._ephemeral_fallback: dict[str, str] = {}
        self._using_fallback = False

    @property
    def is_os_backed(self) -> bool:
        """Return True when secrets are backed by the OS credential store."""
        return not self._using_fallback

    def set_secret(self, key: str, value: str) -> None:
        if not key or not value:
            raise ValueError("Secret key and value must be non-empty.")
        try:
            keyring.set_password(self._service_name, key, value)
        except KeyringError as exc:
            self._using_fallback = True
            self._ephemeral_fallback[key] = value
            logger.warning(
                "OS Credential Locker unavailable (%s); storing '%s' in ephemeral memory only.",
                type(exc).__name__,
                key,
            )

    def get_secret(self, key: str) -> str | None:
        if not key:
            return None
        try:
            val = keyring.get_password(self._service_name, key)
            if val is not None:
                return val
        except KeyringError as exc:
            self._using_fallback = True
            logger.warning(
                "OS Credential Locker read failed (%s); falling back to ephemeral vault.",
                type(exc).__name__,
            )
        return self._ephemeral_fallback.get(key)

    def delete_secret(self, key: str) -> bool:
        self._ephemeral_fallback.pop(key, None)
        try:
            if keyring.get_password(self._service_name, key) is not None:
                keyring.delete_password(self._service_name, key)
            return True
        except KeyringError:
            return False


class InMemorySecretVault(SecretVault):
    """Isolated in-memory secret vault for automated tests and sandboxes."""

    def __init__(self) -> None:
        self._store: dict[str, str] = {}

    def set_secret(self, key: str, value: str) -> None:
        if not key or not value:
            raise ValueError("Secret key and value must be non-empty.")
        self._store[key] = value

    def get_secret(self, key: str) -> str | None:
        return self._store.get(key)

    def delete_secret(self, key: str) -> bool:
        return self._store.pop(key, None) is not None
