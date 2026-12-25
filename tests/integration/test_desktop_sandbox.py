"""Run the Phase 3 simulator through the normal permission and approval pipeline."""

import asyncio
import secrets

import pytest

from vyronix.tools.desktop import parse_command, plan_downloads
from vyronix.tools.permissions import ExecutionContext


@pytest.fixture
def execute(container):
    token = container.auth_manager.issue_token(
        subject="owner", auth_method="UI_SESSION", speaker_confidence=1.0
    )

    async def run(name, params=None, approval=None):
        return await container.permission_manager.authorize_and_execute(
            tool_name=name,
            raw_parameters=params or {},
            ctx=ExecutionContext(
                actor="USER_UI",
                auth_token=token,
                client_nonce=secrets.token_hex(12),
                approval_request_id=approval,
            ),
        )

    return run


@pytest.mark.integration
async def test_organize_and_undo(container, execute):
    before = (await execute("sandbox.status")).result_data
    name, _ = parse_command("Organize Downloads.")
    plan = (await execute("sandbox.preview")).result_data
    assert plan["Budget.pdf"] == "Documents/Budget (1).pdf"
    assert "Setup.exe" not in plan and "partial.crdownload" not in plan
    params = {"moves": plan}
    request = await execute(name, params)
    assert request.status == "AWAITING_APPROVAL"
    assert (await execute("sandbox.status")).result_data == before
    await container.approval_manager.resolve_request(
        request_id=request.approval_request_id, decision="APPROVED", decided_by="USER_UI"
    )
    changed = await execute(name, {"moves": {"a": "b"}}, request.approval_request_id)
    assert changed.status == "DENIED"
    result = await execute(name, params, request.approval_request_id)
    assert result.status == "SUCCESS"
    assert len(result.result_data["downloads"]) == len(before["downloads"])
    assert (await execute("sandbox.preview")).result_data == {}
    assert (await execute(name, params, request.approval_request_id)).status == "DENIED"
    assert (await execute(*parse_command("Undo organize"))).result_data == before
    assert container.audit_logger.verify_chain() == (True, [])


@pytest.mark.integration
async def test_apps_audio_power_and_telemetry(container, execute):
    result = await execute(*parse_command("Check CPU!"))
    assert 0 <= result.result_data["cpu_percent"] <= 100
    for command in ["Open Paint", "Open Paint", "Set volume to 31 percent", "Mute"]:
        result = await execute(*parse_command(command))
        assert result.status == "SUCCESS"
    assert result.result_data["running_apps"] == ["paint"]
    assert result.result_data["muted"] and result.result_data["volume"] == 31
    assert (await execute(*parse_command("Close Paint"))).result_data["running_apps"] == []
    for level in [101, -1, True, "20"]:
        assert (await execute("sandbox.audio", {"volume": level})).status == "DENIED"
    assert (await execute("sandbox.app", {"action": "open", "app": "cmd"})).status == "DENIED"
    name, params = parse_command("sleep")
    req = await execute(name, params)
    assert req.status == "AWAITING_APPROVAL"
    await container.approval_manager.resolve_request(
        request_id=req.approval_request_id, decision="REJECTED", decided_by="USER_UI"
    )
    assert (await execute(name, params, req.approval_request_id)).status == "DENIED"
    assert (await execute("sandbox.status")).result_data["power"] == "awake"
    container.state_manager.trigger_emergency_stop()
    for command in ["Open Notepad", "Unmute", "Sleep", "Undo organize"]:
        assert (await execute(*parse_command(command))).status == "DENIED"


def test_command_and_file_boundaries():
    for command in [
        "open powershell",
        "open paint && sleep",
        "set volume to 102",
        "organize downloads and delete everything",
        "check cpu; mute",
        "open ../paint",
    ]:
        with pytest.raises(ValueError):
            parse_command(command)
    assert plan_downloads({"../a.txt", "sub/a.txt", "C:note.txt", ".hidden.txt", "readme.TXT"}) == {
        "readme.TXT": "Documents/readme.TXT"
    }


@pytest.mark.integration
async def test_form_approval_one_use(container, execute):
    from vyronix.browser import TabReport
    from vyronix.core.approvals import ApprovalError

    bridge = container.browser
    bridge.pair()
    tab = TabReport(url="https://example.invalid/job", title="Example", fields=["name"])
    bridge.inspect_tab(tab)
    params = {"url": tab.url, "answers": {"name": "Example"}}
    response = await execute("browser.stage", params)
    assert response.status == "AWAITING_APPROVAL"
    assert not bridge.draft
    request_id = response.approval_request_id
    with pytest.raises(ApprovalError):
        await container.approval_manager.resolve_request(
            request_id=request_id, decision="APPROVED", decided_by="unregistered"
        )
    await container.approval_manager.resolve_request(
        request_id=request_id, decision="APPROVED", decided_by="USER_UI"
    )
    results = await asyncio.gather(
        *[execute("browser.stage", params, request_id) for _ in range(2)]
    )
    assert sorted(r.status for r in results) == ["DENIED", "SUCCESS"]
    assert bridge.collect(tab)["answers"] == params["answers"]
    with pytest.raises(ValueError):
        bridge.collect(tab)
