"""FastAPI routes enforcing local bearer authentication and centralized authorization."""

from __future__ import annotations

import asyncio
import hmac
import json
import uuid
from typing import Annotated, Any, Literal

import psutil
from fastapi import (
    APIRouter,
    Depends,
    Header,
    HTTPException,
    Query,
    Request,
    WebSocket,
    WebSocketDisconnect,
    status,
)

from vyronix import __app_name__, __version__
from vyronix.api.schemas import (
    ActionExecutionRequest,
    ActionExecutionResponse,
    ApprovalResolveRequest,
    AuditEntryOut,
    AuditIntegrityResponse,
    EmergencyStopRequest,
    HealthResponse,
    PendingApprovalOut,
    PinSetupRequest,
    SessionTokenRequest,
    SessionTokenResponse,
    StateStatusResponse,
    SystemTelemetryResponse,
)
from vyronix.browser import TabReport
from vyronix.core.approvals import ApprovalError
from vyronix.core.container import ApplicationContainer
from vyronix.planner import PlanRequest, Proposal, execute_plan, propose
from vyronix.tools.permissions import ExecutionContext

router = APIRouter()


def get_container(request: Request) -> ApplicationContainer:
    container: ApplicationContainer = request.app.state.container
    return container


def verify_local_api_token(
    container: Annotated[ApplicationContainer, Depends(get_container)],
    authorization: Annotated[str | None, Header()] = None,
    x_vyronix_token: Annotated[str | None, Header()] = None,
) -> str:
    """Authenticate local UI/CLI clients using the Vault-stored local bearer token."""
    provided = x_vyronix_token or ""
    if not provided and authorization and authorization.lower().startswith("bearer "):
        provided = authorization[7:].strip()

    if not provided or not hmac.compare_digest(provided, container.local_api_token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing local VYRONIX API token.",
        )
    return provided


@router.get("/api/v1/health", response_model=HealthResponse, tags=["system"])
async def health_check(
    container: Annotated[ApplicationContainer, Depends(get_container)],
) -> HealthResponse:
    """Public localhost readiness endpoint exposing zero sensitive configuration."""
    return HealthResponse(
        status="ok",
        app=__app_name__,
        version=__version__,
        execution_state=container.state_manager.state.value,
        emergency_stopped=container.state_manager.emergency_stopped,
    )


@router.get(
    "/api/v1/state",
    response_model=StateStatusResponse,
    dependencies=[Depends(verify_local_api_token)],
    tags=["system"],
)
async def get_runtime_state(
    container: Annotated[ApplicationContainer, Depends(get_container)],
) -> StateStatusResponse:
    ev = container.state_manager.current_event()
    return StateStatusResponse(**ev.to_dict())


def require_pin(container: ApplicationContainer, pin: str | None) -> None:
    if container.rate_limiter.is_locked("LOCAL_PIN")[0]:
        raise HTTPException(429, "Too many PIN attempts. Try again later.")
    if not pin or not container.pin_manager.verify_pin(pin):
        container.rate_limiter.record_failure("LOCAL_PIN")
        raise HTTPException(403, "Check your PIN or set one in Security first.")
    container.rate_limiter.reset("LOCAL_PIN")


def four_digits(pin: str | None) -> bool:
    return bool(pin and len(pin) == 4 and pin.isascii() and pin.isdigit())


@router.post(
    "/api/v1/auth/pin",
    dependencies=[Depends(verify_local_api_token)],
    tags=["security"],
)
async def configure_security_pin(
    body: PinSetupRequest,
    container: Annotated[ApplicationContainer, Depends(get_container)],
) -> dict[str, str]:
    """Configure or rotate the local fallback/Level-4 security PIN in Credential Vault."""
    if container.pin_manager.is_configured():
        require_pin(container, body.current_pin)
    if not four_digits(body.pin):
        raise HTTPException(400, "Choose exactly four digits.")
    try:
        container.pin_manager.set_pin(body.pin)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    container.audit_logger.record(
        actor="USER_UI",
        action_name="security.configure_pin",
        risk_level=4,
        parameters={"pin_configured": True},
        execution_status="SUCCESS",
        detail="Security PIN updated in credential vault.",
    )
    return {"status": "configured"}


@router.post(
    "/api/v1/auth/session",
    response_model=SessionTokenResponse,
    dependencies=[Depends(verify_local_api_token)],
    tags=["security"],
)
async def issue_ui_session_token(
    body: SessionTokenRequest,
    container: Annotated[ApplicationContainer, Depends(get_container)],
) -> SessionTokenResponse:
    """Issue a short-lived signed session token for authorized UI operations."""
    pin_ok = False
    if body.pin is not None:
        try:
            require_pin(container, body.pin)
        except HTTPException:
            container.rate_limiter.record_failure(body.actor)
            container.audit_logger.record(
                actor=body.actor,
                action_name="security.verify_pin",
                risk_level=4,
                parameters={},
                execution_status="DENIED",
                detail="Invalid security PIN presented.",
            )
            raise
        pin_ok = True

    token = container.auth_manager.issue_token(
        subject=body.actor,
        auth_method="UI_SESSION",
        speaker_confidence=1.0,
        pin_verified=pin_ok,
    )
    return SessionTokenResponse(
        auth_token=token,
        expires_in_seconds=container.settings.auth_token_ttl_seconds,
        pin_verified=pin_ok,
    )


@router.get(
    "/api/v1/system/telemetry",
    response_model=SystemTelemetryResponse,
    dependencies=[Depends(verify_local_api_token)],
    tags=["system"],
)
async def system_telemetry(
    container: Annotated[ApplicationContainer, Depends(get_container)],
) -> SystemTelemetryResponse:
    vm = psutil.virtual_memory()
    disk = psutil.disk_usage(str(container.settings.project_root))
    battery = psutil.sensors_battery()
    return SystemTelemetryResponse(
        cpu_percent=psutil.cpu_percent(interval=0.05),
        cpu_cores_logical=psutil.cpu_count(logical=True),
        memory_percent=vm.percent,
        memory_used_gb=round(vm.used / (1024**3), 2),
        memory_total_gb=round(vm.total / (1024**3), 2),
        disk_percent=disk.percent,
        disk_free_gb=round(disk.free / (1024**3), 2),
        battery_percent=battery.percent if battery else None,
        power_plugged=battery.power_plugged if battery else None,
    )


@router.get(
    "/api/v1/tools",
    dependencies=[Depends(verify_local_api_token)],
    tags=["tools"],
)
async def list_tools(
    container: Annotated[ApplicationContainer, Depends(get_container)],
    category: str | None = None,
) -> dict[str, object]:
    tools = [spec.to_public_dict() for spec in container.registry.list_tools(category=category)]
    return {"count": len(tools), "tools": tools}


@router.post(
    "/api/v1/action/execute",
    response_model=ActionExecutionResponse,
    dependencies=[Depends(verify_local_api_token)],
    tags=["tools"],
)
async def execute_tool_action(
    body: ActionExecutionRequest,
    container: Annotated[ApplicationContainer, Depends(get_container)],
) -> ActionExecutionResponse:
    """Dispatch a deterministic tool through PermissionManager & ApprovalManager."""
    ctx = ExecutionContext(
        actor=body.actor,
        auth_token=body.voice_auth_token,
        client_nonce=body.client_nonce,
        approval_request_id=body.approval_request_id,
    )
    outcome = await container.permission_manager.authorize_and_execute(
        tool_name=body.tool_name,
        raw_parameters=body.parameters,
        ctx=ctx,
    )
    return ActionExecutionResponse(
        execution_id=str(uuid.uuid4()),
        status=outcome.status,  # type: ignore[arg-type]
        risk_level=outcome.risk_level,
        result_data=outcome.result_data,
        error_message=(
            None if outcome.status in {"SUCCESS", "AWAITING_APPROVAL"} else outcome.reason
        ),
        approval_request_id=outcome.approval_request_id,
        audit_hash=outcome.audit_hash,
    )


@router.get(
    "/api/v1/approvals/pending",
    response_model=list[PendingApprovalOut],
    dependencies=[Depends(verify_local_api_token)],
    tags=["approvals"],
)
async def get_pending_approvals(
    container: Annotated[ApplicationContainer, Depends(get_container)],
) -> list[PendingApprovalOut]:
    rows = await container.approval_manager.list_pending()
    return [
        PendingApprovalOut(
            request_id=row.request_id,
            tool_name=row.tool_name,
            risk_level=row.risk_level,
            parameters=json.loads(row.parameters_json),
            affected_resources=json.loads(row.affected_resources_json),
            summary=row.summary,
            status=row.status,
            requested_by=row.requested_by,
            expires_at=row.expires_at,
            created_at=row.created_at,
        )
        for row in rows
    ]


@router.post(
    "/api/v1/approvals/{request_id}/resolve",
    response_model=PendingApprovalOut,
    dependencies=[Depends(verify_local_api_token)],
    tags=["approvals"],
)
async def resolve_approval(
    request_id: str,
    body: ApprovalResolveRequest,
    container: Annotated[ApplicationContainer, Depends(get_container)],
) -> PendingApprovalOut:
    try:
        row = await container.approval_manager.resolve_request(
            request_id=request_id,
            decision=body.decision,
            decided_by=body.decided_by,
            reason=body.reason,
        )
    except ApprovalError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    return PendingApprovalOut(
        request_id=row.request_id,
        tool_name=row.tool_name,
        risk_level=row.risk_level,
        parameters=json.loads(row.parameters_json),
        affected_resources=json.loads(row.affected_resources_json),
        summary=row.summary,
        status=row.status,
        requested_by=row.requested_by,
        expires_at=row.expires_at,
        created_at=row.created_at,
    )


@router.get(
    "/api/v1/audit/logs",
    response_model=list[AuditEntryOut],
    dependencies=[Depends(verify_local_api_token)],
    tags=["security"],
)
async def get_audit_logs(
    container: Annotated[ApplicationContainer, Depends(get_container)],
    limit: int = Query(default=50, ge=1, le=500),
) -> list[AuditEntryOut]:
    entries = container.audit_logger.read_entries(limit=limit)
    return [AuditEntryOut(**entry.to_dict()) for entry in entries]


@router.get(
    "/api/v1/audit/verify",
    response_model=AuditIntegrityResponse,
    dependencies=[Depends(verify_local_api_token)],
    tags=["security"],
)
async def verify_audit_chain(
    container: Annotated[ApplicationContainer, Depends(get_container)],
) -> AuditIntegrityResponse:
    valid, errors = container.audit_logger.verify_chain()
    return AuditIntegrityResponse(valid=valid, error_count=len(errors), errors=errors)


@router.post(
    "/api/v1/security/emergency-stop",
    response_model=StateStatusResponse,
    dependencies=[Depends(verify_local_api_token)],
    tags=["security"],
)
async def activate_emergency_stop(
    request: Request,
    body: EmergencyStopRequest,
    container: Annotated[ApplicationContainer, Depends(get_container)],
) -> StateStatusResponse:
    request.app.state.voice.cancel()
    container.browser.revoke()
    ev = container.state_manager.trigger_emergency_stop(body.reason)
    container.audit_logger.record(
        actor="USER_UI",
        action_name="security.emergency_stop",
        risk_level=3,
        parameters={"reason": body.reason},
        execution_status="SUCCESS",
        detail=body.reason,
    )
    return StateStatusResponse(**ev.to_dict())


@router.post(
    "/api/v1/security/emergency-stop/reset",
    response_model=StateStatusResponse,
    dependencies=[Depends(verify_local_api_token)],
    tags=["security"],
)
async def reset_emergency_stop(
    container: Annotated[ApplicationContainer, Depends(get_container)],
) -> StateStatusResponse:
    ev = container.state_manager.reset_emergency_stop()
    container.audit_logger.record(
        actor="USER_UI",
        action_name="security.emergency_stop_reset",
        risk_level=3,
        parameters={},
        execution_status="SUCCESS",
        detail="Emergency stop reset by user.",
    )
    return StateStatusResponse(**ev.to_dict())


@router.get("/api/v1/voice/status", dependencies=[Depends(verify_local_api_token)])
async def voice_status(request: Request) -> dict[str, Any]:
    voice = request.app.state.voice
    if not voice.trials and voice.path.is_file():
        await voice.refresh_trials()
    return voice.status()


@router.post("/api/v1/voice/{mode}", dependencies=[Depends(verify_local_api_token)])
async def voice_control(
    request: Request,
    mode: Literal[
        "enroll",
        "test",
        "vyronix",
        "jarvis",
        "face_enroll",
        "combined",
        "voice",
        "confirm_mode",
        "stop",
        "handsfree",
        "command",
        "owner_trial",
        "other_trial",
    ],
    container: Annotated[ApplicationContainer, Depends(get_container)],
    body: PinSetupRequest | None = None,
) -> dict[str, Any]:
    voice = request.app.state.voice
    if mode == "stop":
        voice.cancel()
        return voice.status()
    if voice.busy or container.state_manager.emergency_stopped:
        raise HTTPException(409, "Voice busy or emergency stop active.")
    if mode != "enroll" and not voice.path.is_file():
        raise HTTPException(409, "Enroll your voice first.")
    if mode == "confirm_mode":
        if not voice.pending_mode or asyncio.get_running_loop().time() >= voice.expires:
            raise HTTPException(409, "No active mode change. Repeat your request.")
        mode = voice.pending_mode
    if mode == "combined" and not voice.face.path.is_file():
        raise HTTPException(409, "Enroll your face first.")
    if mode in {"enroll", "face_enroll", "combined", "voice"}:
        if not body or not four_digits(body.pin):
            raise HTTPException(400, "Enter your four-digit PIN.")
        require_pin(container, body.pin)
        voice.audit("PIN_VERIFIED")
    voice.start(mode)
    return voice.status()


@router.post("/api/v1/plans/preview", dependencies=[Depends(verify_local_api_token)])
async def preview_plan(
    body: PlanRequest, container: Annotated[ApplicationContainer, Depends(get_container)]
) -> dict[str, Any]:
    import httpx

    try:
        return await propose(container, body)
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Local Ollama unavailable. Check the server and model.") from exc
    except (ValueError, KeyError) as exc:
        raise HTTPException(
            422, "Unsupported plan. Use individual sandbox commands joined by then."
        ) from exc


@router.post("/api/v1/plans/run", dependencies=[Depends(verify_local_api_token)])
async def run_plan(
    body: Proposal,
    container: Annotated[ApplicationContainer, Depends(get_container)],
    x_session: Annotated[str, Header()],
) -> dict[str, Any]:
    try:
        return await execute_plan(container, body.commands, x_session, "USER_UI")
    except ValueError as exc:
        raise HTTPException(422, "Invalid plan. Preview it again.") from exc


@router.post("/api/v1/extension/{action}")
async def extension(
    action: Literal["inspect", "collect"],
    body: TabReport,
    x_extension_key: Annotated[str, Header()],
    container: Annotated[ApplicationContainer, Depends(get_container)],
) -> dict[str, Any]:
    if container.state_manager.emergency_stopped or not container.browser.authorized(
        x_extension_key
    ):
        raise HTTPException(403, "Pair the extension in VYRONIX first.")
    try:
        return (
            container.browser.inspect_tab(body)
            if action == "inspect"
            else container.browser.collect(body)
        )
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.websocket("/ws/v1/events")
async def websocket_state_events(websocket: WebSocket, token: str | None = None) -> None:
    """Real-time state and approval status telemetry stream for Desktop UI."""
    container: ApplicationContainer = websocket.app.state.container
    header_token = websocket.headers.get("x-vyronix-token")
    provided = token or header_token or ""
    if not provided or not hmac.compare_digest(provided, container.local_api_token):
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    await websocket.accept()
    queue = container.state_manager.subscribe_queue()

    async def send_events() -> None:
        await websocket.send_json(container.state_manager.current_event().to_dict())
        while True:
            event = await queue.get()
            await websocket.send_json(event.to_dict())

    async def watch_disconnect() -> None:
        while (await websocket.receive())["type"] != "websocket.disconnect":
            continue

    # An idle queue cannot wake the sender when the desktop closes.
    tasks = {asyncio.create_task(send_events()), asyncio.create_task(watch_disconnect())}
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    except WebSocketDisconnect:
        pass
    finally:
        container.state_manager.unsubscribe_queue(queue)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
