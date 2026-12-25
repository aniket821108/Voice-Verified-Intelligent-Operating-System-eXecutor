"""Human-in-the-loop approval workflow manager for Level 3/4 and job submissions."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import select, update

from vyronix.core.audit import AuditLogger, compute_parameters_hash
from vyronix.core.security import SecurityValidationError
from vyronix.db.models import ApprovalRecord, PermissionRequest
from vyronix.db.session import DatabaseManager


class ApprovalError(SecurityValidationError):
    """Raised when an approval transition or consumption violates security rules."""


class ApprovalManager:
    """Manages persistent human approval gates for sensitive operations."""

    def __init__(
        self,
        db: DatabaseManager,
        audit_logger: AuditLogger,
        ttl_seconds: int = 300,
    ) -> None:
        self._db = db
        self._audit = audit_logger
        self._ttl_seconds = ttl_seconds

    async def create_request(
        self,
        *,
        tool_name: str,
        risk_level: int,
        parameters: dict[str, Any],
        summary: str,
        affected_resources: list[str] | None = None,
        requested_by: str = "ORCHESTRATOR",
    ) -> PermissionRequest:
        """Stage a new pending permission request in the database."""
        request_id = str(uuid.uuid4())
        now = datetime.now(UTC)
        expires_at = now + timedelta(seconds=self._ttl_seconds)

        req = PermissionRequest(
            request_id=request_id,
            tool_name=tool_name,
            risk_level=int(risk_level),
            parameters_json=json.dumps(parameters, sort_keys=True, default=str),
            affected_resources_json=json.dumps(affected_resources or []),
            summary=summary,
            status="PENDING",
            requested_by=requested_by,
            expires_at=expires_at,
            created_at=now,
        )
        async with self._db.session() as session:
            session.add(req)
            await session.commit()
            await session.refresh(req)

        self._audit.record(
            actor=requested_by,
            action_name=tool_name,
            risk_level=risk_level,
            parameters=parameters,
            execution_status="AWAITING_APPROVAL",
            detail=f"Approval request {request_id} staged: {summary}",
        )
        return req

    async def list_pending(self) -> list[PermissionRequest]:
        """List non-expired pending approval requests, expiring stale ones automatically."""
        now = datetime.now(UTC)
        async with self._db.session() as session:
            stmt = select(PermissionRequest).where(PermissionRequest.status == "PENDING")
            result = await session.execute(stmt)
            rows = list(result.scalars().all())
            active: list[PermissionRequest] = []
            dirty = False
            for row in rows:
                exp = row.expires_at
                if exp.tzinfo is None:
                    exp = exp.replace(tzinfo=UTC)
                if exp <= now:
                    row.status = "EXPIRED"
                    dirty = True
                else:
                    active.append(row)
            if dirty:
                await session.commit()
            return active

    async def resolve_request(
        self,
        *,
        request_id: str,
        decision: Literal["APPROVED", "REJECTED"],
        decided_by: str,
        reason: str = "",
    ) -> PermissionRequest:
        """Record an explicit human decision; strictly forbids automated AI self-approval."""
        normalized_actor = decided_by.strip().upper()
        if normalized_actor != "USER_UI":
            self._audit.record(
                actor=decided_by or "UNKNOWN",
                action_name="approval.resolve",
                risk_level=4,
                parameters={"request_id": request_id, "decision": decision},
                execution_status="DENIED",
                detail="Blocked attempted non-human approval resolution.",
            )
            raise ApprovalError(
                f"Actor '{decided_by}' is not authorized to resolve approvals. "
                "Human confirmation is mandatory."
            )

        now = datetime.now(UTC)
        async with self._db.session() as session:
            stmt = select(PermissionRequest).where(PermissionRequest.request_id == request_id)
            req = (await session.execute(stmt)).scalar_one_or_none()
            if req is None:
                raise ApprovalError(f"Approval request '{request_id}' not found.")

            if req.status != "PENDING":
                raise ApprovalError(f"Approval request '{request_id}' is already '{req.status}'.")

            exp = req.expires_at
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=UTC)
            if exp <= now:
                req.status = "EXPIRED"
                await session.commit()
                raise ApprovalError(f"Approval request '{request_id}' has expired.")

            changed = await session.execute(
                update(PermissionRequest)
                .where(PermissionRequest.id == req.id, PermissionRequest.status == "PENDING")
                .values(status=decision)
            )
            if changed.rowcount != 1:
                raise ApprovalError("Approval request already resolved.")
            record = ApprovalRecord(
                permission_request_id=req.id,
                decision=decision,
                decided_by=normalized_actor,
                reason=reason,
                decided_at=now,
            )
            session.add(record)
            await session.commit()
            await session.refresh(req)

        self._audit.record(
            actor=normalized_actor,
            action_name=req.tool_name,
            risk_level=req.risk_level,
            parameters=json.loads(req.parameters_json),
            execution_status=decision,
            detail=f"Approval request {request_id} resolved as {decision}. {reason}".strip(),
        )
        return req

    async def consume_approved_request(
        self,
        *,
        request_id: str,
        tool_name: str,
        parameters: dict[str, Any],
    ) -> PermissionRequest:
        """Verify an approval is valid, unconsumed, unexpired, and matches exact parameters."""
        now = datetime.now(UTC)
        async with self._db.session() as session:
            stmt = select(PermissionRequest).where(PermissionRequest.request_id == request_id)
            req = (await session.execute(stmt)).scalar_one_or_none()
            if req is None:
                raise ApprovalError(f"Approval request '{request_id}' not found.")
            if req.status != "APPROVED":
                raise ApprovalError(
                    f"Approval request '{request_id}' has status '{req.status}', "
                    "expected 'APPROVED'."
                )
            exp = req.expires_at
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=UTC)
            if exp <= now:
                req.status = "EXPIRED"
                await session.commit()
                raise ApprovalError(f"Approval request '{request_id}' has expired.")

            if req.tool_name != tool_name:
                raise ApprovalError(
                    f"Approval tool mismatch: approved for '{req.tool_name}', got '{tool_name}'."
                )

            approved_params = json.loads(req.parameters_json)
            if compute_parameters_hash(approved_params) != compute_parameters_hash(parameters):
                raise ApprovalError(
                    "Parameter mismatch detected against approved request (TOCTOU guard)."
                )

            changed = await session.execute(
                update(PermissionRequest)
                .where(PermissionRequest.id == req.id, PermissionRequest.status == "APPROVED")
                .values(status="EXECUTED")
            )
            if changed.rowcount != 1:
                raise ApprovalError("Approval already consumed.")
            await session.commit()
            await session.refresh(req)
            return req
