"""Integration tests for FastAPI Core API, authentication, approvals, and WebSocket."""

from __future__ import annotations

import json
import secrets

import httpx
import pytest
import websockets

from vyronix.config import VyronixSettings
from vyronix.core.container import ApplicationContainer, build_container
from vyronix.core.secret_vault import InMemorySecretVault
from vyronix.main import create_app
from vyronix.ui.client import EmbeddedBackendServer


@pytest.mark.integration
async def test_catalog_and_audit_survive_restart(tmp_settings: VyronixSettings) -> None:
    vault = InMemorySecretVault()
    catalogs = []
    for run in range(2):
        core = build_container(tmp_settings, vault=vault)
        await core.startup()
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=create_app(core)),
                base_url="http://127.0.0.1",
                headers={"X-Vyronix-Token": core.local_api_token},
            ) as client:
                tools = (await client.get("/api/v1/tools")).raise_for_status().json()["tools"]
                catalog = {tool["name"]: tool["parameters_schema"] for tool in tools}
                assert len(catalog) == len(tools) >= 6
                for schema in catalog.values():
                    assert schema["type"] == "object"
                    assert schema["additionalProperties"] is False
                catalogs.append(catalog)
                assert len(core.audit_logger.read_entries()) == run
                (await client.post("/api/v1/security/emergency-stop/reset")).raise_for_status()
                assert core.audit_logger.verify_chain() == (True, [])
        finally:
            await core.shutdown()
    assert catalogs[0] == catalogs[1]


@pytest.mark.integration
async def test_api_end_to_end_auth_approval_and_audit_chain(
    container: ApplicationContainer,
) -> None:
    app = create_app(container)
    headers = {"X-Vyronix-Token": container.local_api_token}

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
        # Public health check
        health = await client.get("/api/v1/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"

        # Protected endpoints reject unauthenticated callers
        unauth = await client.get("/api/v1/tools")
        assert unauth.status_code == 401

        # Configure PIN and exchange for session token
        pin_resp = await client.post("/api/v1/auth/pin", json={"pin": "4321"}, headers=headers)
        assert pin_resp.status_code == 200

        bad_session = await client.post(
            "/api/v1/auth/session",
            json={"actor": "USER_UI", "pin": "9999"},
            headers=headers,
        )
        assert bad_session.status_code == 403

        sess_resp = await client.post(
            "/api/v1/auth/session",
            json={"actor": "USER_UI", "pin": "4321"},
            headers=headers,
        )
        assert sess_resp.status_code == 200
        session_token = sess_resp.json()["auth_token"]
        assert sess_resp.json()["pin_verified"] is True

        # Execute Level 2 tool
        exec2 = await client.post(
            "/api/v1/action/execute",
            json={
                "tool_name": "system.create_diagnostic_note",
                "parameters": {"filename": "api_note", "content": "integration"},
                "voice_auth_token": session_token,
                "client_nonce": secrets.token_hex(12),
            },
            headers=headers,
        )
        assert exec2.status_code == 200
        assert exec2.json()["status"] == "SUCCESS"

        # Trigger Level 3 approval flow
        exec3 = await client.post(
            "/api/v1/action/execute",
            json={
                "tool_name": "system.purge_diagnostic_notes",
                "parameters": {"confirm_label": "diagnostics"},
                "voice_auth_token": session_token,
                "client_nonce": secrets.token_hex(12),
            },
            headers=headers,
        )
        assert exec3.status_code == 200
        assert exec3.json()["status"] == "AWAITING_APPROVAL"
        req_id = exec3.json()["approval_request_id"]

        # Verify listed in pending approvals
        pending = await client.get("/api/v1/approvals/pending", headers=headers)
        assert pending.status_code == 200
        assert any(item["request_id"] == req_id for item in pending.json())

        # Attempt AI self-approval via API -> 403 Forbidden
        forbidden = await client.post(
            f"/api/v1/approvals/{req_id}/resolve",
            json={"decision": "APPROVED", "decided_by": "AI_MODEL"},
            headers=headers,
        )
        assert forbidden.status_code == 403

        # Approve as USER_UI
        approved = await client.post(
            f"/api/v1/approvals/{req_id}/resolve",
            json={"decision": "APPROVED", "decided_by": "USER_UI", "reason": "Confirmed"},
            headers=headers,
        )
        assert approved.status_code == 200
        assert approved.json()["status"] == "APPROVED"

        # Complete execution with approval_request_id
        exec3_final = await client.post(
            "/api/v1/action/execute",
            json={
                "tool_name": "system.purge_diagnostic_notes",
                "parameters": {"confirm_label": "diagnostics"},
                "voice_auth_token": session_token,
                "client_nonce": secrets.token_hex(12),
                "approval_request_id": req_id,
            },
            headers=headers,
        )
        assert exec3_final.status_code == 200
        assert exec3_final.json()["status"] == "SUCCESS"
        assert exec3_final.json()["result_data"]["deleted_count"] == 1

        # Verify audit chain integrity via API
        verify = await client.get("/api/v1/audit/verify", headers=headers)
        assert verify.status_code == 200
        assert verify.json()["valid"] is True


@pytest.mark.integration
async def test_websocket_auth_and_live_state_stream(
    unstarted_container: ApplicationContainer,
) -> None:
    backend = EmbeddedBackendServer(unstarted_container, port=0)
    backend.start()
    ws_base = backend.base_url.replace("http://", "ws://")
    try:
        # Unauthorized WebSocket should be rejected
        with pytest.raises((websockets.exceptions.WebSocketException, OSError)):
            async with websockets.connect(f"{ws_base}/ws/v1/events?token=wrong_token"):
                pass

        # Authorized WebSocket receives initial state and live updates
        async with websockets.connect(
            f"{ws_base}/ws/v1/events?token={unstarted_container.local_api_token}"
        ) as ws:
            initial = json.loads(await ws.recv())
            assert initial["state"] == "IDLE"
            assert initial["emergency_stopped"] is False

            async with httpx.AsyncClient(base_url=backend.base_url) as client:
                resp = await client.post(
                    "/api/v1/security/emergency-stop",
                    json={"reason": "WS test"},
                    headers={"X-Vyronix-Token": unstarted_container.local_api_token},
                )
                assert resp.status_code == 200

            update = json.loads(await ws.recv())
            assert update["state"] == "CANCELLED"
            assert update["emergency_stopped"] is True
    finally:
        backend.stop()
