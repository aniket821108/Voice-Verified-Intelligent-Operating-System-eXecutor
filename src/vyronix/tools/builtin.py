"""Built-in Phase 1 deterministic foundation & diagnostic tools."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psutil

from vyronix.config import VyronixSettings
from vyronix.core.audit import AuditLogger
from vyronix.core.security import validate_safe_path
from vyronix.tools.registry import RiskTier, ToolRegistry


def register_builtin_tools(
    registry: ToolRegistry,
    settings: VyronixSettings,
    audit_logger: AuditLogger,
) -> None:
    """Register Phase 1 core informational, telemetry, and security diagnostic tools."""

    def get_system_time() -> dict[str, str]:
        """Return current UTC and local system time."""
        now_utc = datetime.now(UTC)
        now_local = datetime.now().astimezone()
        return {
            "utc_iso": now_utc.isoformat(),
            "local_iso": now_local.isoformat(),
            "timezone": str(now_local.tzinfo or "LOCAL"),
        }

    registry.register(
        get_system_time,
        name="system.get_time",
        description="Return current UTC and local system timestamps.",
        risk_level=RiskTier.LEVEL_0,
        category="system",
    )

    def list_registered_tools(category: str | None = None) -> dict[str, Any]:
        """List registered deterministic tools and their permission schemas."""
        tools = [spec.to_public_dict() for spec in registry.list_tools(category=category)]
        return {"count": len(tools), "tools": tools}

    registry.register(
        list_registered_tools,
        name="tools.list_registered",
        description="List available deterministic tools, schemas, and risk classifications.",
        risk_level=RiskTier.LEVEL_0,
        category="system",
    )

    def get_system_health() -> dict[str, Any]:
        """Collect read-only local CPU, memory, and disk utilization metrics."""
        vm = psutil.virtual_memory()
        disk = psutil.disk_usage(str(settings.project_root))
        battery = psutil.sensors_battery()
        return {
            "cpu_percent": psutil.cpu_percent(interval=0.05),
            "cpu_cores_logical": psutil.cpu_count(logical=True),
            "memory_percent": vm.percent,
            "memory_used_gb": round(vm.used / (1024**3), 2),
            "memory_total_gb": round(vm.total / (1024**3), 2),
            "disk_percent": disk.percent,
            "disk_free_gb": round(disk.free / (1024**3), 2),
            "battery_percent": battery.percent if battery else None,
            "power_plugged": battery.power_plugged if battery else None,
        }

    registry.register(
        get_system_health,
        name="system.get_health",
        description="Read CPU, RAM, disk, and battery telemetry.",
        risk_level=RiskTier.LEVEL_1,
        category="monitoring",
    )

    def verify_audit_integrity() -> dict[str, Any]:
        """Verify cryptographic hash chain integrity of the security audit log."""
        is_valid, errors = audit_logger.verify_chain()
        return {
            "valid": is_valid,
            "error_count": len(errors),
            "errors": errors,
        }

    registry.register(
        verify_audit_integrity,
        name="security.verify_audit_integrity",
        description="Verify SHA-256 hash chain integrity of audit logs.",
        risk_level=RiskTier.LEVEL_1,
        category="security",
    )

    def create_diagnostic_note(filename: str, content: str) -> dict[str, Any]:
        """Write a safe diagnostic note strictly inside the data/diagnostics directory."""
        safe_name = Path(filename).name
        if not safe_name.endswith(".txt"):
            safe_name = f"{safe_name}.txt"
        diagnostics_dir = (settings.resolved_data_dir / "diagnostics").resolve()
        diagnostics_dir.mkdir(parents=True, exist_ok=True)
        target = validate_safe_path(diagnostics_dir / safe_name, [diagnostics_dir])
        target.write_text(content, encoding="utf-8")
        return {"written_path": str(target), "bytes": target.stat().st_size}

    registry.register(
        create_diagnostic_note,
        name="system.create_diagnostic_note",
        description="Create a reversible diagnostic text note inside VYRONIX diagnostics storage.",
        risk_level=RiskTier.LEVEL_2,
        category="diagnostics",
    )

    def purge_diagnostic_notes(confirm_label: str = "diagnostics") -> dict[str, Any]:
        """Delete all files in data/diagnostics (Level 3 sensitive action requiring approval)."""
        diagnostics_dir = (settings.resolved_data_dir / "diagnostics").resolve()
        if not diagnostics_dir.exists():
            return {"deleted_count": 0, "scope": confirm_label}
        deleted = 0
        for item in diagnostics_dir.iterdir():
            if item.is_file():
                item.unlink()
                deleted += 1
        return {"deleted_count": deleted, "scope": confirm_label}

    registry.register(
        purge_diagnostic_notes,
        name="system.purge_diagnostic_notes",
        description="Permanently delete saved diagnostic notes (requires explicit approval).",
        risk_level=RiskTier.LEVEL_3,
        category="diagnostics",
        requires_explicit_approval=True,
        reversible=False,
    )
