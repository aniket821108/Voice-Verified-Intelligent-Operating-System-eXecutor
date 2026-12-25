"""Pydantic v2 API request and response contracts for VYRONIX."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: Literal["ok"]
    app: str
    version: str
    execution_state: str
    emergency_stopped: bool


class StateStatusResponse(BaseModel):
    state: str
    emergency_stopped: bool
    message: str
    timestamp: str


class SessionTokenRequest(BaseModel):
    actor: str = "USER_UI"
    pin: str | None = None


class SessionTokenResponse(BaseModel):
    auth_token: str
    expires_in_seconds: int
    pin_verified: bool


class PinSetupRequest(BaseModel):
    pin: str = Field(..., min_length=4, max_length=32)
    current_pin: str | None = Field(default=None, max_length=32)


class SystemTelemetryResponse(BaseModel):
    cpu_percent: float
    cpu_cores_logical: int | None
    memory_percent: float
    memory_used_gb: float
    memory_total_gb: float
    disk_percent: float
    disk_free_gb: float
    battery_percent: float | None
    power_plugged: bool | None


class ActionExecutionRequest(BaseModel):
    tool_name: str = Field(..., description="Unique registered tool identifier")
    parameters: dict[str, Any] = Field(default_factory=dict)
    voice_auth_token: str | None = Field(
        default=None, description="Short-lived speaker or UI session auth token"
    )
    client_nonce: str | None = Field(default=None, description="Replay protection nonce")
    approval_request_id: str | None = Field(
        default=None, description="Approved PermissionRequest ID for Level 3/4 tools"
    )
    actor: str = Field(default="USER_UI")


class ActionExecutionResponse(BaseModel):
    execution_id: str
    status: Literal["SUCCESS", "AWAITING_APPROVAL", "DENIED", "FAILED"]
    risk_level: int
    result_data: Any = None
    error_message: str | None = None
    approval_request_id: str | None = None
    audit_hash: str = ""


class PendingApprovalOut(BaseModel):
    request_id: str
    tool_name: str
    risk_level: int
    parameters: dict[str, Any]
    affected_resources: list[str]
    summary: str
    status: str
    requested_by: str
    expires_at: datetime
    created_at: datetime


class ApprovalResolveRequest(BaseModel):
    decision: Literal["APPROVED", "REJECTED"]
    decided_by: str = Field(default="USER_UI")
    reason: str = ""


class AuditEntryOut(BaseModel):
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


class AuditIntegrityResponse(BaseModel):
    valid: bool
    error_count: int
    errors: list[str]


class EmergencyStopRequest(BaseModel):
    reason: str = "Emergency stop activated by user."
