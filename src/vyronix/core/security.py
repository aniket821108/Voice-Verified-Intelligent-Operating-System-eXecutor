"""Core security primitives: auth tokens, anti-replay nonces, rate limits, and boundary guards."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import threading
import time
from base64 import urlsafe_b64decode, urlsafe_b64encode
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_WINDOWS_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}

_SHELL_INJECTION_MARKERS = ("&&", "||", ";", "|", "$(", "`", "\n", "\r", "\x00")


class SecurityValidationError(ValueError):
    """Raised when input violates path, argument, or authentication security invariants."""


@dataclass(frozen=True)
class AuthSessionClaims:
    """Verified short-lived authentication session claims."""

    subject: str
    auth_method: str
    speaker_confidence: float
    pin_verified: bool
    issued_at: float
    expires_at: float


class NonceTracker:
    """Thread-safe anti-replay cache rejecting reused client nonces within TTL."""

    def __init__(self, ttl_seconds: int = 300, max_entries: int = 10000) -> None:
        self._ttl = ttl_seconds
        self._max_entries = max_entries
        self._seen: dict[str, float] = {}
        self._lock = threading.Lock()

    def verify_and_consume(self, nonce: str) -> bool:
        """Return True if nonce is fresh and valid; False if missing or replayed."""
        cleaned = nonce.strip()
        if len(cleaned) < 8 or len(cleaned) > 128:
            return False
        now = time.monotonic()
        with self._lock:
            self._prune(now)
            if cleaned in self._seen:
                return False
            self._seen[cleaned] = now + self._ttl
            return True

    def _prune(self, now: float) -> None:
        expired = [k for k, exp in self._seen.items() if exp <= now]
        for key in expired:
            del self._seen[key]
        if len(self._seen) >= self._max_entries:
            oldest = sorted(self._seen.items(), key=lambda item: item[1])[: self._max_entries // 4]
            for key, _ in oldest:
                del self._seen[key]


class AuthRateLimiter:
    """Tracks failed auth attempts and enforces temporary lockouts."""

    def __init__(self, max_failures: int = 5, lockout_seconds: int = 60) -> None:
        self._max_failures = max_failures
        self._lockout_seconds = lockout_seconds
        self._failures: dict[str, list[float]] = {}
        self._locked_until: dict[str, float] = {}
        self._lock = threading.Lock()

    def is_locked(self, subject: str) -> tuple[bool, float]:
        """Return (is_locked, remaining_seconds)."""
        now = time.monotonic()
        with self._lock:
            until = self._locked_until.get(subject, 0.0)
            if until > now:
                return True, round(until - now, 2)
            if subject in self._locked_until:
                del self._locked_until[subject]
            return False, 0.0

    def record_failure(self, subject: str) -> bool:
        """Record an authentication failure; returns True if subject is now locked out."""
        now = time.monotonic()
        window_start = now - self._lockout_seconds
        with self._lock:
            attempts = [ts for ts in self._failures.get(subject, []) if ts >= window_start]
            attempts.append(now)
            self._failures[subject] = attempts
            if len(attempts) >= self._max_failures:
                self._locked_until[subject] = now + self._lockout_seconds
                self._failures[subject] = []
                return True
            return False

    def reset(self, subject: str) -> None:
        with self._lock:
            self._failures.pop(subject, None)
            self._locked_until.pop(subject, None)


class SessionAuthManager:
    """Issues and verifies HMAC-SHA256 signed ephemeral session tokens."""

    def __init__(self, signing_secret: str, ttl_seconds: int = 900) -> None:
        if not signing_secret or len(signing_secret) < 16:
            raise ValueError("Signing secret must be at least 16 characters.")
        self._secret_bytes = signing_secret.encode("utf-8")
        self._ttl_seconds = ttl_seconds

    def issue_token(
        self,
        *,
        subject: str = "owner",
        auth_method: str = "UI_SESSION",
        speaker_confidence: float = 0.0,
        pin_verified: bool = False,
        ttl_override: int | None = None,
    ) -> str:
        """Create a signed token bound to authentication context."""
        now = time.time()
        ttl = ttl_override if ttl_override is not None else self._ttl_seconds
        payload = {
            "sub": subject,
            "mtd": auth_method,
            "cnf": round(float(speaker_confidence), 4),
            "pin": bool(pin_verified),
            "iat": round(now, 3),
            "exp": round(now + ttl, 3),
            "jti": secrets.token_hex(8),
        }
        payload_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        b64_payload = urlsafe_b64encode(payload_bytes).decode("ascii").rstrip("=")
        sig = hmac.new(self._secret_bytes, b64_payload.encode("ascii"), hashlib.sha256).digest()
        b64_sig = urlsafe_b64encode(sig).decode("ascii").rstrip("=")
        return f"vx1.{b64_payload}.{b64_sig}"

    def verify_token(self, token: str) -> AuthSessionClaims:
        """Verify token signature and expiry, returning claims or raising validation error."""
        if not token or not token.startswith("vx1."):
            raise SecurityValidationError("Malformed or missing authentication token.")
        parts = token.split(".")
        if len(parts) != 3:
            raise SecurityValidationError("Invalid token segment count.")
        _, b64_payload, b64_sig = parts

        expected_sig = hmac.new(
            self._secret_bytes, b64_payload.encode("ascii"), hashlib.sha256
        ).digest()
        expected_b64 = urlsafe_b64encode(expected_sig).decode("ascii").rstrip("=")
        if not hmac.compare_digest(b64_sig, expected_b64):
            raise SecurityValidationError("Token signature verification failed.")

        padded = b64_payload + "=" * ((4 - len(b64_payload) % 4) % 4)
        try:
            payload = json.loads(urlsafe_b64decode(padded).decode("utf-8"))
        except Exception as exc:
            raise SecurityValidationError("Unable to decode token payload.") from exc

        now = time.time()
        expires_at = float(payload.get("exp", 0.0))
        if expires_at <= now:
            raise SecurityValidationError("Authentication token has expired.")

        return AuthSessionClaims(
            subject=str(payload.get("sub", "")),
            auth_method=str(payload.get("mtd", "")),
            speaker_confidence=float(payload.get("cnf", 0.0)),
            pin_verified=bool(payload.get("pin", False)),
            issued_at=float(payload.get("iat", 0.0)),
            expires_at=expires_at,
        )


def validate_safe_path(candidate: str | Path, allowed_roots: list[Path]) -> Path:
    """Resolve and strictly confine a filesystem path within allowlisted root directories."""
    raw = str(candidate)
    if not raw or "\x00" in raw:
        raise SecurityValidationError("Empty or null-byte path rejected.")
    if raw.startswith("\\\\"):
        raise SecurityValidationError("UNC and Windows device paths are not permitted.")

    path_obj = Path(raw)
    if not path_obj.is_absolute() and allowed_roots:
        # Resolve relative paths against the primary workspace root safely
        path_obj = allowed_roots[0] / path_obj

    resolved = path_obj.resolve()
    for part in resolved.parts:
        stem = part.split(".")[0].upper()
        if stem in _WINDOWS_RESERVED_NAMES:
            raise SecurityValidationError(f"Reserved Windows device name '{part}' rejected.")

    if not allowed_roots:
        raise SecurityValidationError("No workspace roots configured for filesystem operations.")

    for root in allowed_roots:
        resolved_root = root.resolve()
        try:
            resolved.relative_to(resolved_root)
            return resolved
        except ValueError:
            continue

    raise SecurityValidationError(
        f"Path traversal blocked: '{resolved}' is outside authorized directories."
    )


def validate_safe_arguments(parameters: dict[str, Any]) -> None:
    """Reject null bytes and shell command injection constructs in tool string parameters."""
    for key, value in parameters.items():
        if isinstance(value, str):
            if "\x00" in value:
                raise SecurityValidationError(f"Null byte detected in parameter '{key}'.")
            if key in {"command", "shell", "cmd", "exec"}:
                raise SecurityValidationError(
                    f"Arbitrary shell parameter '{key}' is forbidden in deterministic tools."
                )
            if any(marker in value for marker in ("\x00",)):
                raise SecurityValidationError(f"Illegal control character in '{key}'.")
            if re.search(
                r"(?:;|\|\||&&|`|\$\()\s*(?:rm|del|powershell|cmd|curl|wget)\b", value, re.I
            ):
                raise SecurityValidationError(
                    f"Potential command injection payload detected in parameter '{key}'."
                )
        elif isinstance(value, dict):
            validate_safe_arguments(value)
