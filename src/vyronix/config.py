"""Centralized configuration management for VYRONIX."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_project_root() -> Path:
    """Resolve repository root cleanly from package location or working directory."""
    package_dir = Path(__file__).resolve().parent
    candidate_root = package_dir.parent.parent
    if (candidate_root / "pyproject.toml").exists():
        return candidate_root
    return Path.cwd()


class VyronixSettings(BaseSettings):
    """Typed, environment-aware configuration for VYRONIX.

    Never stores plaintext API keys or credentials in default values.
    """

    model_config = SettingsConfigDict(
        env_prefix="VYRONIX_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "VYRONIX"
    env: Literal["development", "testing", "production"] = "development"

    # Network configuration — strictly localhost-bound by default
    host: str = "127.0.0.1"
    port: int = Field(default=28491, ge=1024, le=65535)
    allow_non_local_bind: bool = False
    ollama_model: str = "qwen2.5:1.5b"
    mcp_servers: dict[str, str] = Field(default_factory=dict)
    mcp_tools: dict[str, str] = Field(default_factory=dict)

    # Directory & file paths
    project_root: Path = Field(default_factory=_default_project_root)
    data_dir: Path = Path("data")
    log_dir: Path = Path("logs")
    db_path: Path = Path("data/vyronix.db")
    audit_log_path: Path = Path("logs/audit.jsonl")

    # Logging
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    log_max_bytes: int = Field(default=5 * 1024 * 1024, ge=10240)
    log_backup_count: int = Field(default=5, ge=1, le=20)

    # Security & authorization policies
    auth_token_ttl_seconds: int = Field(default=900, ge=30, le=86400)
    max_auth_failures: int = Field(default=5, ge=1, le=20)
    auth_lockout_seconds: int = Field(default=60, ge=5, le=3600)
    approval_ttl_seconds: int = Field(default=300, ge=30, le=3600)
    tool_execution_timeout_seconds: int = Field(default=60, ge=1, le=600)
    min_speaker_confidence: float = Field(default=0.78, ge=0.5, le=0.99)
    uncertain_speaker_confidence: float = Field(default=0.65, ge=0.3, le=0.95)

    # Allowed roots for path-bounded tools (override in tests or user settings)
    allowed_workspace_roots: list[Path] = Field(default_factory=list)

    @field_validator("host")
    @classmethod
    def _validate_localhost_binding(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Host cannot be empty.")
        return cleaned

    def model_post_init(self, __context: object) -> None:
        if not self.allow_non_local_bind and self.host not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError(
                f"Refusing to bind to non-localhost address '{self.host}' without "
                "allow_non_local_bind=True."
            )
        if not self.allowed_workspace_roots:
            self.allowed_workspace_roots = [
                self.project_root.resolve(),
                (Path.home() / "Downloads").resolve(),
                (Path.home() / "Documents").resolve(),
            ]

    def _resolve_path(self, target: Path) -> Path:
        if target.is_absolute():
            return target
        return (self.project_root / target).resolve()

    @property
    def resolved_data_dir(self) -> Path:
        return self._resolve_path(self.data_dir)

    @property
    def resolved_log_dir(self) -> Path:
        return self._resolve_path(self.log_dir)

    @property
    def resolved_db_path(self) -> Path:
        return self._resolve_path(self.db_path)

    @property
    def resolved_audit_log_path(self) -> Path:
        return self._resolve_path(self.audit_log_path)

    @property
    def async_database_url(self) -> str:
        return f"sqlite+aiosqlite:///{self.resolved_db_path.as_posix()}"

    @property
    def sync_database_url(self) -> str:
        return f"sqlite:///{self.resolved_db_path.as_posix()}"

    def ensure_directories(self) -> None:
        """Create required runtime directories safely."""
        self.resolved_data_dir.mkdir(parents=True, exist_ok=True)
        self.resolved_log_dir.mkdir(parents=True, exist_ok=True)
        self.resolved_db_path.parent.mkdir(parents=True, exist_ok=True)
        self.resolved_audit_log_path.parent.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> VyronixSettings:
    """Return cached application settings instance."""
    settings = VyronixSettings()
    settings.ensure_directories()
    return settings
