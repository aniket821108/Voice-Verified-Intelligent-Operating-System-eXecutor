"""Tamper-evident SHA-256 hash-chained audit logging."""

from __future__ import annotations

import hashlib
import json
import threading
import uuid
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from vyronix.core.logging import redact_sensitive_text


def compute_parameters_hash(parameters: dict[str, Any] | None) -> str:
    """Compute canonical SHA-256 digest of parameters without exposing raw secrets."""
    canonical = json.dumps(parameters or {}, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class AuditEntry:
    """Immutable audit trail entry linked to the previous entry hash."""

    entry_id: str
    timestamp: str
    actor: str
    action_name: str
    risk_level: int
    parameters_hash: str
    execution_status: str
    detail: str
    prev_hash: str
    entry_hash: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class AuditLogger:
    """Append-only hash-chained audit logger writing JSONL records."""

    GENESIS_HASH = "GENESIS"

    def __init__(self, audit_log_path: Path) -> None:
        self._path = audit_log_path
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._last_hash = self._load_last_hash()

    @property
    def log_path(self) -> Path:
        return self._path

    def _load_last_hash(self) -> str:
        if not self._path.exists():
            return self.GENESIS_HASH
        last_line = ""
        with self._path.open("r", encoding="utf-8") as handle:
            for line in handle:
                stripped = line.strip()
                if stripped:
                    last_line = stripped
        if not last_line:
            return self.GENESIS_HASH
        try:
            payload = json.loads(last_line)
            return str(payload.get("entry_hash", self.GENESIS_HASH))
        except json.JSONDecodeError:
            return "CORRUPTED_TAIL"

    @staticmethod
    def _compute_entry_hash(body: dict[str, Any]) -> str:
        canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def record(
        self,
        *,
        actor: str,
        action_name: str,
        risk_level: int,
        parameters: dict[str, Any] | None,
        execution_status: str,
        detail: str = "",
    ) -> AuditEntry:
        """Append a cryptographically chained entry to the audit log."""
        with self._lock:
            prev_hash = self._last_hash
            safe_detail = redact_sensitive_text(detail)
            body: dict[str, Any] = {
                "entry_id": str(uuid.uuid4()),
                "timestamp": datetime.now(UTC).isoformat(),
                "actor": actor,
                "action_name": action_name,
                "risk_level": int(risk_level),
                "parameters_hash": compute_parameters_hash(parameters),
                "execution_status": execution_status,
                "detail": safe_detail,
                "prev_hash": prev_hash,
            }
            entry_hash = self._compute_entry_hash(body)
            entry = AuditEntry(**body, entry_hash=entry_hash)
            with self._path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry.to_dict(), ensure_ascii=False) + "\n")
            self._last_hash = entry_hash
            return entry

    def read_entries(self, limit: int = 100) -> list[AuditEntry]:
        """Read the most recent audit entries in reverse chronological order."""
        with self._lock:
            if not self._path.exists():
                return []
            entries: list[AuditEntry] = []
            with self._path.open("r", encoding="utf-8") as handle:
                for line in handle:
                    stripped = line.strip()
                    if not stripped:
                        continue
                    data = json.loads(stripped)
                    entries.append(AuditEntry(**data))
            if limit > 0:
                entries = entries[-limit:]
            entries.reverse()
            return entries

    def verify_chain(self) -> tuple[bool, list[str]]:
        """Validate every link and digest in the audit file."""
        with self._lock:
            if not self._path.exists():
                return True, []
            errors: list[str] = []
            expected_prev = self.GENESIS_HASH
            with self._path.open("r", encoding="utf-8") as handle:
                for line_num, line in enumerate(handle, start=1):
                    stripped = line.strip()
                    if not stripped:
                        continue
                    try:
                        data = json.loads(stripped)
                    except json.JSONDecodeError as exc:
                        errors.append(f"Line {line_num}: invalid JSON ({exc})")
                        break

                    actual_prev = data.get("prev_hash")
                    if actual_prev != expected_prev:
                        errors.append(
                            f"Line {line_num}: prev_hash mismatch "
                            f"(expected {expected_prev}, got {actual_prev})"
                        )

                    actual_hash = data.get("entry_hash")
                    body = {k: v for k, v in data.items() if k != "entry_hash"}
                    recomputed = self._compute_entry_hash(body)
                    if actual_hash != recomputed:
                        errors.append(f"Line {line_num}: entry_hash tampering detected")

                    expected_prev = str(actual_hash)
            return len(errors) == 0, errors
