"""Unit tests for hash-chained audit logging, ORM defaults, and Alembic migrations."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select

from vyronix.config import VyronixSettings
from vyronix.core.audit import AuditLogger
from vyronix.db.models import UserProfile
from vyronix.db.session import DatabaseManager


@pytest.mark.unit
def test_audit_logger_chain_and_tamper_detection(tmp_path: Path) -> None:
    audit_path = tmp_path / "audit.jsonl"
    audit = AuditLogger(audit_path)

    e1 = audit.record(
        actor="USER_UI",
        action_name="system.get_time",
        risk_level=0,
        parameters={},
        execution_status="SUCCESS",
        detail="Checked time.",
    )
    e2 = audit.record(
        actor="USER_UI",
        action_name="system.get_health",
        risk_level=1,
        parameters={"sample": True},
        execution_status="SUCCESS",
        detail="Checked telemetry.",
    )

    assert e1.prev_hash == AuditLogger.GENESIS_HASH
    assert e2.prev_hash == e1.entry_hash
    valid, errors = audit.verify_chain()
    assert valid is True
    assert errors == []

    # Simulate external tampering on line 1
    lines = audit_path.read_text(encoding="utf-8").splitlines()
    tampered = json.loads(lines[0])
    tampered["execution_status"] = "DENIED"
    lines[0] = json.dumps(tampered)
    audit_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    valid_after, errors_after = audit.verify_chain()
    assert valid_after is False
    assert any("tampering detected" in err for err in errors_after)


@pytest.mark.unit
async def test_default_profile_contains_no_personal_pii(tmp_settings: VyronixSettings) -> None:
    db = DatabaseManager.from_settings(tmp_settings)
    await db.create_schema()
    try:
        async with db.session() as session:
            profile = (await session.execute(select(UserProfile))).scalar_one()
            assert profile.full_name == "Authorized User"
            assert profile.email == ""
            assert profile.phone == ""
    finally:
        await db.dispose()


@pytest.mark.unit
def test_alembic_upgrade_head_creates_all_core_tables(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    alembic_ini = repo_root / "alembic.ini"
    target_db = tmp_path / "alembic_test.db"

    cfg = Config(str(alembic_ini))
    cfg.set_main_option("script_location", str(repo_root / "src" / "vyronix" / "db" / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{target_db.as_posix()}")

    command.upgrade(cfg, "head")

    conn = sqlite3.connect(target_db)
    try:
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
    finally:
        conn.close()

    expected = {
        "user_profiles",
        "voice_profiles",
        "voice_authentication_logs",
        "personal_documents",
        "knowledge_chunks",
        "resumes",
        "candidate_skills",
        "candidate_projects",
        "candidate_education",
        "candidate_experience",
        "answer_bank",
        "job_listings",
        "job_matches",
        "job_applications",
        "application_answers",
        "application_history",
        "interviews",
        "reminders",
        "automation_tasks",
        "automation_executions",
        "permission_requests",
        "approval_records",
        "mcp_servers",
        "integration_accounts",
        "audit_logs",
    }
    assert expected.issubset(tables)
