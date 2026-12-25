"""Centralized Permission Manager enforcing Risk Tiers 0-4 before tool execution."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from vyronix.config import VyronixSettings
from vyronix.core.approvals import ApprovalError, ApprovalManager
from vyronix.core.audit import AuditLogger
from vyronix.core.security import (
    AuthRateLimiter,
    AuthSessionClaims,
    NonceTracker,
    SecurityValidationError,
    SessionAuthManager,
    validate_safe_arguments,
    validate_safe_path,
)
from vyronix.core.state import ExecutionState, RuntimeStateManager
from vyronix.tools.registry import RiskTier, ToolRegistry, ToolSpec

_PATH_PARAM_NAMES = {
    "path",
    "target_path",
    "source_path",
    "destination_path",
    "directory",
    "file_path",
    "folder",
}


@dataclass(frozen=True)
class ExecutionContext:
    """Caller security context presented to PermissionManager."""

    actor: str = "USER_UI"
    auth_token: str | None = None
    client_nonce: str | None = None
    approval_request_id: str | None = None


@dataclass(frozen=True)
class AuthorizationOutcome:
    """Result returned by PermissionManager.authorize_and_execute()."""

    status: str  # SUCCESS | AWAITING_APPROVAL | DENIED | FAILED
    risk_level: int
    reason: str
    result_data: Any = None
    approval_request_id: str | None = None
    audit_hash: str = ""


class PermissionManager:
    """Enforces least privilege, session auth, path checks, and approval gates."""

    def __init__(
        self,
        *,
        settings: VyronixSettings,
        registry: ToolRegistry,
        auth_manager: SessionAuthManager,
        nonce_tracker: NonceTracker,
        rate_limiter: AuthRateLimiter,
        approval_manager: ApprovalManager,
        audit_logger: AuditLogger,
        state_manager: RuntimeStateManager,
    ) -> None:
        self._settings = settings
        self._registry = registry
        self._auth = auth_manager
        self._nonces = nonce_tracker
        self._rate_limiter = rate_limiter
        self._approvals = approval_manager
        self._audit = audit_logger
        self._state = state_manager

    def _validate_tool_boundaries(self, parameters: dict[str, Any]) -> None:
        validate_safe_arguments(parameters)
        for key, value in parameters.items():
            if key in _PATH_PARAM_NAMES and isinstance(value, str):
                validate_safe_path(value, self._settings.allowed_workspace_roots)

    def _authenticate(self, spec: ToolSpec, ctx: ExecutionContext) -> AuthSessionClaims | None:
        if spec.risk_level == RiskTier.LEVEL_0 and not spec.requires_voice_auth:
            return None

        locked, remaining = self._rate_limiter.is_locked(ctx.actor)
        if locked:
            raise SecurityValidationError(
                f"Actor '{ctx.actor}' temporarily locked out due to auth failures "
                f"({remaining}s left)."
            )

        if not ctx.auth_token:
            self._rate_limiter.record_failure(ctx.actor)
            raise SecurityValidationError(
                f"Tool '{spec.name}' (Risk {spec.risk_level.name}) requires authentication."
            )

        if not ctx.client_nonce or not self._nonces.verify_and_consume(ctx.client_nonce):
            self._rate_limiter.record_failure(ctx.actor)
            raise SecurityValidationError("Missing or replayed client nonce.")

        try:
            claims = self._auth.verify_token(ctx.auth_token)
        except SecurityValidationError:
            self._rate_limiter.record_failure(ctx.actor)
            raise

        if claims.auth_method == "VOICE_BIOMETRIC":
            if claims.speaker_confidence < self._settings.min_speaker_confidence:
                self._rate_limiter.record_failure(ctx.actor)
                raise SecurityValidationError(
                    "Voice verification confidence below required threshold."
                )

        if spec.risk_level == RiskTier.LEVEL_4 and not claims.pin_verified:
            raise SecurityValidationError(
                f"Tool '{spec.name}' (LEVEL_4) requires secondary PIN/native confirmation."
            )

        self._rate_limiter.reset(ctx.actor)
        return claims

    async def authorize_and_execute(
        self,
        *,
        tool_name: str,
        raw_parameters: dict[str, Any] | None,
        ctx: ExecutionContext,
    ) -> AuthorizationOutcome:
        """Validate schema, enforce security policies, handle approvals, and invoke tool."""
        spec = self._registry.get(tool_name)
        if spec is None:
            entry = self._audit.record(
                actor=ctx.actor,
                action_name=tool_name,
                risk_level=4,
                parameters=raw_parameters,
                execution_status="DENIED",
                detail="Attempted invocation of unregistered tool.",
            )
            return AuthorizationOutcome(
                status="DENIED",
                risk_level=4,
                reason=f"Tool '{tool_name}' is not registered.",
                audit_hash=entry.entry_hash,
            )

        # 1. Global emergency stop enforcement for Level 2+
        if self._state.emergency_stopped and spec.risk_level >= RiskTier.LEVEL_2:
            entry = self._audit.record(
                actor=ctx.actor,
                action_name=tool_name,
                risk_level=int(spec.risk_level),
                parameters=raw_parameters,
                execution_status="DENIED",
                detail="Blocked by active Emergency Stop.",
            )
            return AuthorizationOutcome(
                status="DENIED",
                risk_level=int(spec.risk_level),
                reason="Execution blocked: Emergency Stop is active.",
                audit_hash=entry.entry_hash,
            )

        # 2. Strict Pydantic schema & boundary validation
        try:
            validated_model = self._registry.validate_parameters(tool_name, raw_parameters)
            clean_params = validated_model.model_dump()
            self._validate_tool_boundaries(clean_params)
        except Exception as exc:
            entry = self._audit.record(
                actor=ctx.actor,
                action_name=tool_name,
                risk_level=int(spec.risk_level),
                parameters=raw_parameters,
                execution_status="DENIED",
                detail=f"Validation failed: {exc}",
            )
            return AuthorizationOutcome(
                status="DENIED",
                risk_level=int(spec.risk_level),
                reason=f"Validation failed: {exc}",
                audit_hash=entry.entry_hash,
            )

        # 3. Authentication & Risk-tier check
        try:
            self._authenticate(spec, ctx)
        except SecurityValidationError as exc:
            entry = self._audit.record(
                actor=ctx.actor,
                action_name=tool_name,
                risk_level=int(spec.risk_level),
                parameters=clean_params,
                execution_status="DENIED",
                detail=str(exc),
            )
            return AuthorizationOutcome(
                status="DENIED",
                risk_level=int(spec.risk_level),
                reason=str(exc),
                audit_hash=entry.entry_hash,
            )

        # 4. Mandatory Human Approval Gate for Level 3 & Level 4
        if spec.requires_explicit_approval:
            if not ctx.approval_request_id:
                self._state.transition(
                    ExecutionState.AWAITING_APPROVAL,
                    f"Action '{tool_name}' awaiting user approval.",
                )
                req = await self._approvals.create_request(
                    tool_name=tool_name,
                    risk_level=int(spec.risk_level),
                    parameters=clean_params,
                    summary=f"Execute {tool_name} ({spec.risk_level.name}): {spec.description}",
                    affected_resources=[
                        str(v) for k, v in clean_params.items() if k in _PATH_PARAM_NAMES
                    ],
                    requested_by=ctx.actor,
                )
                return AuthorizationOutcome(
                    status="AWAITING_APPROVAL",
                    risk_level=int(spec.risk_level),
                    reason="Explicit user approval required before execution.",
                    approval_request_id=req.request_id,
                )

            try:
                await self._approvals.consume_approved_request(
                    request_id=ctx.approval_request_id,
                    tool_name=tool_name,
                    parameters=clean_params,
                )
            except ApprovalError as exc:
                entry = self._audit.record(
                    actor=ctx.actor,
                    action_name=tool_name,
                    risk_level=int(spec.risk_level),
                    parameters=clean_params,
                    execution_status="DENIED",
                    detail=f"Approval verification failed: {exc}",
                )
                return AuthorizationOutcome(
                    status="DENIED",
                    risk_level=int(spec.risk_level),
                    reason=str(exc),
                    audit_hash=entry.entry_hash,
                )

        # An emergency stop can arrive while the approval is consumed.
        if self._state.emergency_stopped and int(spec.risk_level) >= 2:
            return AuthorizationOutcome(
                status="DENIED",
                risk_level=int(spec.risk_level),
                reason="Emergency stop is active.",
                audit_hash="",
            )
        # 5. Deterministic execution
        self._state.transition(ExecutionState.EXECUTING, f"Executing {tool_name}...")
        try:
            result = await self._registry.invoke(tool_name, validated_model)
            self._state.transition(ExecutionState.COMPLETED, f"Completed {tool_name}.")
            entry = self._audit.record(
                actor=ctx.actor,
                action_name=tool_name,
                risk_level=int(spec.risk_level),
                parameters=clean_params,
                execution_status="SUCCESS",
                detail=f"Tool '{tool_name}' executed successfully.",
            )
            return AuthorizationOutcome(
                status="SUCCESS",
                risk_level=int(spec.risk_level),
                reason="Executed successfully.",
                result_data=result,
                audit_hash=entry.entry_hash,
            )
        except Exception as exc:
            self._state.transition(ExecutionState.FAILED, f"Failed {tool_name}: {exc}")
            entry = self._audit.record(
                actor=ctx.actor,
                action_name=tool_name,
                risk_level=int(spec.risk_level),
                parameters=clean_params,
                execution_status="FAILED",
                detail=f"Execution error: {exc}",
            )
            return AuthorizationOutcome(
                status="FAILED",
                risk_level=int(spec.risk_level),
                reason=f"Tool execution failed: {exc}",
                audit_hash=entry.entry_hash,
            )
