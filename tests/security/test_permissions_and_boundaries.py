"""Security boundary, authorization matrix, and anti-bypass tests."""

from __future__ import annotations

import secrets
from pathlib import Path

import pytest

from vyronix.core.approvals import ApprovalError
from vyronix.core.container import ApplicationContainer
from vyronix.core.security import (
    SecurityValidationError,
    validate_safe_arguments,
    validate_safe_path,
)
from vyronix.tools.permissions import ExecutionContext
from vyronix.tools.registry import RiskTier


@pytest.mark.security
def test_path_traversal_and_reserved_names_blocked(tmp_path: Path) -> None:
    allowed = [tmp_path]
    safe = validate_safe_path(tmp_path / "notes" / "ok.txt", allowed)
    assert str(safe).startswith(str(tmp_path.resolve()))

    with pytest.raises(SecurityValidationError, match="outside authorized"):
        validate_safe_path(tmp_path / ".." / "escape.txt", allowed)

    with pytest.raises(SecurityValidationError, match="UNC"):
        validate_safe_path(r"\\evil-server\share\payload.exe", allowed)

    with pytest.raises(SecurityValidationError, match="Reserved Windows"):
        validate_safe_path(tmp_path / "CON", allowed)


@pytest.mark.security
def test_shell_injection_arguments_rejected() -> None:
    with pytest.raises(SecurityValidationError, match="forbidden"):
        validate_safe_arguments({"command": "whoami"})

    with pytest.raises(SecurityValidationError, match="command injection"):
        validate_safe_arguments({"filename": "note.txt; rm -rf /"})


@pytest.mark.security
async def test_risk_tiers_and_replay_and_rate_limiting(
    container: ApplicationContainer,
) -> None:
    # Level 0 succeeds without auth token
    res0 = await container.permission_manager.authorize_and_execute(
        tool_name="system.get_time",
        raw_parameters={},
        ctx=ExecutionContext(actor="GUEST"),
    )
    assert res0.status == "SUCCESS"
    assert "utc_iso" in res0.result_data

    # Level 1 blocked without auth token
    res1_no_auth = await container.permission_manager.authorize_and_execute(
        tool_name="system.get_health",
        raw_parameters={},
        ctx=ExecutionContext(actor="USER_UI"),
    )
    assert res1_no_auth.status == "DENIED"

    # Voice biometric below threshold denied
    low_voice_token = container.auth_manager.issue_token(
        subject="owner",
        auth_method="VOICE_BIOMETRIC",
        speaker_confidence=0.45,
        pin_verified=False,
    )
    res_low_voice = await container.permission_manager.authorize_and_execute(
        tool_name="system.get_health",
        raw_parameters={},
        ctx=ExecutionContext(
            actor="USER_VOICE",
            auth_token=low_voice_token,
            client_nonce=secrets.token_hex(12),
        ),
    )
    assert res_low_voice.status == "DENIED"
    assert "confidence" in res_low_voice.reason.lower()

    # Valid auth token + nonce succeeds, reused nonce is rejected (anti-replay)
    good_token = container.auth_manager.issue_token(
        subject="owner",
        auth_method="VOICE_BIOMETRIC",
        speaker_confidence=0.92,
    )
    reused_nonce = secrets.token_hex(12)
    res1_ok = await container.permission_manager.authorize_and_execute(
        tool_name="system.get_health",
        raw_parameters={},
        ctx=ExecutionContext(actor="USER_VOICE", auth_token=good_token, client_nonce=reused_nonce),
    )
    assert res1_ok.status == "SUCCESS"

    res1_replay = await container.permission_manager.authorize_and_execute(
        tool_name="system.get_health",
        raw_parameters={},
        ctx=ExecutionContext(actor="USER_VOICE", auth_token=good_token, client_nonce=reused_nonce),
    )
    assert res1_replay.status == "DENIED"
    assert "replayed" in res1_replay.reason.lower()

    # Trigger lockout on repeated invalid tokens
    for _ in range(container.settings.max_auth_failures):
        await container.permission_manager.authorize_and_execute(
            tool_name="system.get_health",
            raw_parameters={},
            ctx=ExecutionContext(
                actor="ATTACKER",
                auth_token="vx1.bad.token",
                client_nonce=secrets.token_hex(12),
            ),
        )
    res_locked = await container.permission_manager.authorize_and_execute(
        tool_name="system.get_health",
        raw_parameters={},
        ctx=ExecutionContext(
            actor="ATTACKER",
            auth_token=good_token,
            client_nonce=secrets.token_hex(12),
        ),
    )
    assert res_locked.status == "DENIED"
    assert "locked out" in res_locked.reason.lower()


@pytest.mark.security
async def test_level3_approval_gate_blocks_ai_self_approval_and_toctou(
    container: ApplicationContainer,
) -> None:
    token = container.auth_manager.issue_token(
        subject="owner", auth_method="UI_SESSION", speaker_confidence=1.0
    )

    # First create a diagnostic note (Level 2)
    res_note = await container.permission_manager.authorize_and_execute(
        tool_name="system.create_diagnostic_note",
        raw_parameters={"filename": "sample", "content": "hello"},
        ctx=ExecutionContext(
            actor="USER_UI", auth_token=token, client_nonce=secrets.token_hex(12)
        ),
    )
    assert res_note.status == "SUCCESS"
    written_file = Path(res_note.result_data["written_path"])
    assert written_file.exists()

    # Attempt Level 3 purge -> must stage AWAITING_APPROVAL and NOT delete file
    res_stage = await container.permission_manager.authorize_and_execute(
        tool_name="system.purge_diagnostic_notes",
        raw_parameters={"confirm_label": "diagnostics"},
        ctx=ExecutionContext(
            actor="ORCHESTRATOR", auth_token=token, client_nonce=secrets.token_hex(12)
        ),
    )
    assert res_stage.status == "AWAITING_APPROVAL"
    assert res_stage.approval_request_id is not None
    assert written_file.exists()

    # AI model cannot approve its own request
    for forbidden_actor in ("AI", "AI_MODEL", "LLM", "ORCHESTRATOR", "SYSTEM"):
        with pytest.raises(ApprovalError, match="Human confirmation is mandatory"):
            await container.approval_manager.resolve_request(
                request_id=res_stage.approval_request_id,
                decision="APPROVED",
                decided_by=forbidden_actor,
            )

    # Explicit human approval succeeds
    await container.approval_manager.resolve_request(
        request_id=res_stage.approval_request_id,
        decision="APPROVED",
        decided_by="USER_UI",
        reason="Verified cleanup.",
    )

    # TOCTOU: mutating parameters after approval must fail!
    res_tampered = await container.permission_manager.authorize_and_execute(
        tool_name="system.purge_diagnostic_notes",
        raw_parameters={"confirm_label": "different_scope"},
        ctx=ExecutionContext(
            actor="USER_UI",
            auth_token=token,
            client_nonce=secrets.token_hex(12),
            approval_request_id=res_stage.approval_request_id,
        ),
    )
    assert res_tampered.status == "DENIED"
    assert "TOCTOU" in res_tampered.reason

    # Exact matching parameters execute once cleanly
    res_exec = await container.permission_manager.authorize_and_execute(
        tool_name="system.purge_diagnostic_notes",
        raw_parameters={"confirm_label": "diagnostics"},
        ctx=ExecutionContext(
            actor="USER_UI",
            auth_token=token,
            client_nonce=secrets.token_hex(12),
            approval_request_id=res_stage.approval_request_id,
        ),
    )
    assert res_exec.status == "SUCCESS"
    assert res_exec.result_data["deleted_count"] == 1
    assert not written_file.exists()

    # Replaying consumed approval_request_id fails
    res_replay = await container.permission_manager.authorize_and_execute(
        tool_name="system.purge_diagnostic_notes",
        raw_parameters={"confirm_label": "diagnostics"},
        ctx=ExecutionContext(
            actor="USER_UI",
            auth_token=token,
            client_nonce=secrets.token_hex(12),
            approval_request_id=res_stage.approval_request_id,
        ),
    )
    assert res_replay.status == "DENIED"


@pytest.mark.security
async def test_level4_requires_pin_and_emergency_stop_blocks_level2_plus(
    container: ApplicationContainer,
) -> None:
    def critical_admin_action(target: str) -> dict[str, str]:
        return {"updated": target}

    container.registry.register(
        critical_admin_action,
        name="security.critical_admin_action",
        description="Level 4 critical operation test fixture.",
        risk_level=RiskTier.LEVEL_4,
        category="security",
    )

    no_pin_token = container.auth_manager.issue_token(
        subject="owner", auth_method="UI_SESSION", speaker_confidence=1.0, pin_verified=False
    )
    denied = await container.permission_manager.authorize_and_execute(
        tool_name="security.critical_admin_action",
        raw_parameters={"target": "policy"},
        ctx=ExecutionContext(
            actor="USER_UI", auth_token=no_pin_token, client_nonce=secrets.token_hex(12)
        ),
    )
    assert denied.status == "DENIED"
    assert "PIN" in denied.reason

    pin_token = container.auth_manager.issue_token(
        subject="owner", auth_method="UI_SESSION", speaker_confidence=1.0, pin_verified=True
    )
    staged = await container.permission_manager.authorize_and_execute(
        tool_name="security.critical_admin_action",
        raw_parameters={"target": "policy"},
        ctx=ExecutionContext(
            actor="USER_UI", auth_token=pin_token, client_nonce=secrets.token_hex(12)
        ),
    )
    assert staged.status == "AWAITING_APPROVAL"

    # Emergency stop blocks Level 2+ tools
    container.state_manager.trigger_emergency_stop("Test stop")
    blocked_l2 = await container.permission_manager.authorize_and_execute(
        tool_name="system.create_diagnostic_note",
        raw_parameters={"filename": "blocked", "content": "x"},
        ctx=ExecutionContext(
            actor="USER_UI", auth_token=pin_token, client_nonce=secrets.token_hex(12)
        ),
    )
    assert blocked_l2.status == "DENIED"
    assert "Emergency Stop" in blocked_l2.reason
