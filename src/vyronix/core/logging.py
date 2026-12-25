"""Structured logging with automatic secret redaction."""

from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from vyronix.config import VyronixSettings

_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bsk-(?:live-|proj-|ant-)?[A-Za-z0-9_-]{16,}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"\bAIza[0-9A-Za-z\-_]{35}\b"), "[REDACTED_GOOGLE_KEY]"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{30,}\b"), "[REDACTED_GITHUB_TOKEN]"),
    (re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), "[REDACTED_AWS_KEY]"),
    (re.compile(r"(?i)(Bearer\s+)[A-Za-z0-9_\-\.=]{12,}"), r"\1[REDACTED_TOKEN]"),
    (
        re.compile(r"(?i)((?:password|passwd|secret|api_key|token)\s*[:=]\s*['\"]?)[^\s,'\"\}]+"),
        r"\1[REDACTED]",
    ),
)


def redact_sensitive_text(text: str) -> str:
    """Mask common credential and secret patterns before writing logs."""
    result = text
    for pattern, replacement in _SECRET_PATTERNS:
        result = pattern.sub(replacement, result)
    return result


class SecretRedactionFilter(logging.Filter):
    """Log filter ensuring credentials never reach log files or stdout."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
        except Exception:
            rendered = str(record.msg)
        record.msg = redact_sensitive_text(rendered)
        record.args = None
        if record.exc_text:
            record.exc_text = redact_sensitive_text(record.exc_text)
        return True


class RedactingConsoleFormatter(logging.Formatter):
    """Console formatter that also redacts exception tracebacks."""

    def formatException(self, ei: object) -> str:  # noqa: N802
        return redact_sensitive_text(super().formatException(ei))  # type: ignore[arg-type]


class JsonLineFormatter(logging.Formatter):
    """Emit structured JSON log lines suitable for auditing and diagnostics."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "module": record.module,
            "line": record.lineno,
            "message": redact_sensitive_text(record.getMessage()),
        }
        if record.exc_info:
            payload["exception"] = redact_sensitive_text(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(settings: VyronixSettings) -> logging.Logger:
    """Configure application-wide VYRONIX logging with rotation and redaction."""
    settings.ensure_directories()
    root_logger = logging.getLogger("vyronix")
    root_logger.disabled = False
    root_logger.setLevel(getattr(logging, settings.log_level))
    root_logger.propagate = False

    # Clear existing handlers when reconfiguring cleanly
    for handler in list(root_logger.handlers):
        root_logger.removeHandler(handler)
        handler.close()

    redaction_filter = SecretRedactionFilter()

    log_file = settings.resolved_log_dir / "vyronix.log"
    file_handler = RotatingFileHandler(
        log_file,
        maxBytes=settings.log_max_bytes,
        backupCount=settings.log_backup_count,
        encoding="utf-8",
    )
    file_handler.setFormatter(JsonLineFormatter())
    file_handler.addFilter(redaction_filter)
    root_logger.addHandler(file_handler)

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(
        RedactingConsoleFormatter("%(asctime)s | %(levelname)-8s | %(name)s | %(message)s")
    )
    console_handler.addFilter(redaction_filter)
    root_logger.addHandler(console_handler)

    return root_logger
