"""Local HTTP client and embedded FastAPI server bridge for the Desktop UI."""

from __future__ import annotations

import asyncio
import secrets
import socket
import threading
import time
from typing import Any

import httpx
import uvicorn
from PySide6.QtCore import QUrl
from PySide6.QtNetwork import QNetworkRequest

from vyronix.core.container import ApplicationContainer
from vyronix.main import create_app


def _find_free_port(host: str) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return int(sock.getsockname()[1])


class EmbeddedBackendServer:
    """Runs FastAPI Core API inside a managed background thread for desktop mode."""

    def __init__(self, container: ApplicationContainer, port: int | None = None) -> None:
        self._container = container
        self._host = container.settings.host
        self._port = port if port is not None else container.settings.port
        if self._port == 0:
            self._port = _find_free_port(self._host)
        self._app = create_app(container)
        self._server: uvicorn.Server | None = None
        self._thread: threading.Thread | None = None

    @property
    def base_url(self) -> str:
        return f"http://{self._host}:{self._port}"

    def start(self, timeout_seconds: float = 8.0) -> None:
        """Start Uvicorn server thread and block briefly until /api/v1/health responds."""
        if self._thread and self._thread.is_alive():
            return

        config = uvicorn.Config(
            self._app,
            host=self._host,
            port=self._port,
            log_level="warning",
            access_log=False,
        )
        self._server = uvicorn.Server(config)

        def _run() -> None:
            asyncio.run(self._server.serve())  # type: ignore[union-attr]

        self._thread = threading.Thread(target=_run, name="vyronix-backend", daemon=True)
        self._thread.start()

        deadline = time.monotonic() + timeout_seconds
        with httpx.Client(timeout=1.0,trust_env=False) as client:
            while time.monotonic() < deadline:
                try:
                    resp = client.get(f"{self.base_url}/api/v1/health")
                    if resp.status_code == 200 and self._server and self._server.started:
                        return
                except httpx.RequestError:
                    pass
                time.sleep(0.1)
        raise TimeoutError(f"Embedded backend failed to become ready at {self.base_url}.")

    def stop(self) -> None:
        """Signal Uvicorn server shutdown and join background thread."""
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=5.0)


class VyronixApiClient:
    """Synchronous HTTP API client used by PySide6 desktop views."""

    def __init__(self, base_url: str, local_api_token: str, timeout: float = 5.0) -> None:
        self._base_url = base_url.rstrip("/")
        self._local_api_token = local_api_token
        self._client = httpx.Client(
            base_url=self._base_url,
            headers={"X-Vyronix-Token": local_api_token},
            timeout=timeout,
            trust_env=False,
        )
        self._session_auth_token: str | None = None
        self._expires = 0.0

    def close(self) -> None:
        self._client.close()

    def state_stream_request(self) -> QNetworkRequest:
        url = QUrl(self._base_url + "/ws/v1/events")
        url.setScheme("wss" if url.scheme() == "https" else "ws")
        request = QNetworkRequest(url)
        request.setRawHeader(b"X-Vyronix-Token", self._local_api_token.encode())
        return request

    def ensure_session_token(self, pin: str | None = None) -> str:
        if self._session_auth_token and pin is None:
            if self._expires > time.monotonic() + 10:
                return self._session_auth_token
        payload: dict[str, Any] = {"actor": "USER_UI"}
        if pin is not None:
            payload["pin"] = pin
        resp = self._client.post("/api/v1/auth/session", json=payload)
        resp.raise_for_status()
        token = str(resp.json()["auth_token"])
        if pin is None:
            self._session_auth_token = token
            self._expires = time.monotonic() + resp.json()["expires_in_seconds"]
        return token

    def get_health(self) -> dict[str, Any]:
        resp = self._client.get("/api/v1/health")
        resp.raise_for_status()
        return dict(resp.json())

    def voice(self, mode: str = "status", pin: str = "") -> dict[str, Any]:
        path = f"/api/v1/voice/{mode}"
        if mode == "status":
            response = self._client.get(path)
        else:
            response = self._client.post(path, json={"pin": pin} if pin else None)
        if response.is_error:
            raise ValueError(str(response.json().get("detail", "Voice request failed.")))
        return dict(response.json())

    def get_state(self) -> dict[str, Any]:
        resp = self._client.get("/api/v1/state")
        resp.raise_for_status()
        return dict(resp.json())

    def get_telemetry(self) -> dict[str, Any]:
        resp = self._client.get("/api/v1/system/telemetry")
        resp.raise_for_status()
        return dict(resp.json())

    def get_tools(self) -> list[dict[str, Any]]:
        resp = self._client.get("/api/v1/tools")
        resp.raise_for_status()
        return list(resp.json().get("tools", []))

    def execute_tool(
        self,
        *,
        tool_name: str,
        parameters: dict[str, Any] | None = None,
        approval_request_id: str | None = None,
        pin: str | None = None,
    ) -> dict[str, Any]:
        token = self.ensure_session_token(pin=pin)
        resp = self._client.post(
            "/api/v1/action/execute",
            timeout=90,
            json={
                "tool_name": tool_name,
                "parameters": parameters or {},
                "voice_auth_token": token,
                "client_nonce": secrets.token_hex(12),
                "approval_request_id": approval_request_id,
                "actor": "USER_UI",
            },
        )
        resp.raise_for_status()
        return dict(resp.json())

    def plan(self, route: str, body: dict[str, Any]) -> dict[str, Any]:
        response = self._client.post(
            "/api/v1/plans/" + route,
            json=body,
            timeout=70,
            headers={"X-Session": self.ensure_session_token()},
        )
        if response.is_error:
            raise ValueError(str(response.json().get("detail", "Planning failed.")))
        return dict(response.json())

    def get_pending_approvals(self) -> list[dict[str, Any]]:
        resp = self._client.get("/api/v1/approvals/pending")
        resp.raise_for_status()
        return list(resp.json())

    def resolve_approval(
        self,
        *,
        request_id: str,
        decision: str,
        reason: str = "",
    ) -> dict[str, Any]:
        resp = self._client.post(
            f"/api/v1/approvals/{request_id}/resolve",
            json={
                "decision": decision,
                "decided_by": "USER_UI",
                "reason": reason,
            },
        )
        resp.raise_for_status()
        return dict(resp.json())

    def get_audit_logs(self, limit: int = 50) -> list[dict[str, Any]]:
        resp = self._client.get("/api/v1/audit/logs", params={"limit": limit})
        resp.raise_for_status()
        return list(resp.json())

    def verify_audit_chain(self) -> dict[str, Any]:
        resp = self._client.get("/api/v1/audit/verify")
        resp.raise_for_status()
        return dict(resp.json())

    def trigger_emergency_stop(self, reason: str = "Triggered via Desktop UI.") -> dict[str, Any]:
        resp = self._client.post("/api/v1/security/emergency-stop", json={"reason": reason})
        resp.raise_for_status()
        return dict(resp.json())

    def reset_emergency_stop(self) -> dict[str, Any]:
        resp = self._client.post("/api/v1/security/emergency-stop/reset")
        resp.raise_for_status()
        return dict(resp.json())

    def configure_pin(self, pin: str, current_pin: str = "") -> dict[str, Any]:
        resp = self._client.post("/api/v1/auth/pin", json={"pin": pin, "current_pin": current_pin})
        if resp.status_code == 403:
            raise ValueError("Enter your current PIN before setting a new one.")
        resp.raise_for_status()
        return dict(resp.json())
