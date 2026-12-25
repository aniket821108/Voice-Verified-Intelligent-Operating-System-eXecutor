"""Compile bounded command sequences. Model output is only a proposal."""

import asyncio
import re
import secrets
from datetime import UTC, datetime
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, Field

from vyronix.core.container import ApplicationContainer
from vyronix.db.models import AutomationExecution
from vyronix.tools.desktop import normalize_command, parse_command
from vyronix.tools.permissions import ExecutionContext

ROUTINES = {
    "prepare development environment": [
        "check cpu",
        "open editor",
        "start service",
        "open browser",
    ],
    "morning briefing": ["time and date", "check system", "list apps"],
    "system report": ["check system", "check disk", "check battery"],
}


class Proposal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    commands: list[str] = Field(min_length=1, max_length=8)


class PlanRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=500)
    use_ollama: bool = False


def split_request(text: str) -> list[str]:
    command = normalize_command(text)
    if command in ROUTINES:
        return ROUTINES[command].copy()
    return re.split(
        r"\s*,?\s*\b(?:and then|"
        r"then)\b\s*,?\s*|\s+and\s+(?=(?:open|check|close|list|mute|show|set|launch)\b)",
        command,
    )


def compile_steps(core: ApplicationContainer, commands: list[str]) -> list[dict[str, Any]]:
    steps = []
    for i, command in enumerate(Proposal(commands=commands).commands):
        name, params = parse_command(command)
        spec = core.registry.get(name)
        if not spec or not (
            name.startswith("sandbox.")
            or name
            in {
                "system.get_health",
                "system.get_time",
                "network.summary",
                "security.verify_audit_integrity",
            }
        ):
            raise ValueError("Tool outside the planning catalog.")
        if spec.requires_explicit_approval:
            raise ValueError("Run approval-required commands individually in Desktop Sandbox.")
        core.registry.validate_parameters(name, params)
        steps.append(
            dict(
                id=i + 1,
                after=[i] if i else [],
                command=command,
                tool=name,
                parameters=params,
                risk=int(spec.risk_level),
            )
        )
    return steps


async def propose(core: ApplicationContainer, req: PlanRequest) -> dict[str, Any]:
    commands = split_request(req.prompt)
    try:
        return {"source": "local rules", "steps": compile_steps(core, commands)}
    except ValueError:
        if not req.use_ollama:
            raise
    async with httpx.AsyncClient(timeout=50, trust_env=False) as client:
        response = await client.post(
            "http://127.0.0.1:11434/api/chat",
            json={
                "model": core.settings.ollama_model,
                "stream": False,
                "options": {"temperature": 0},
                "format": Proposal.model_json_schema(),
                "messages": [
                    {
                        "role": "system",
                        "content": "Return JSON commands, using only "
                        "these exact commands: check cpu, check ram, "
                        "check disk, check battery, time, date, open "
                        "notepad, open calculator, open paint, "
                        "open editor, start service, open browser, list apps, mute, unmute. "
                        "Do not add unrequested steps. For unsupported work return an empty list.",
                    },
                    {"role": "user", "content": req.prompt},
                ],
            },
        )
        proposal = Proposal.model_validate_json(
            response.raise_for_status().json()["message"]["content"]
        )
    return {"source": "Ollama preview", "steps": compile_steps(core, proposal.commands)}


async def execute_plan(
    core: ApplicationContainer, commands: list[str], token: str, actor: str
) -> dict[str, Any]:
    steps = compile_steps(core, commands)
    results = []
    for step in steps:
        if core.state_manager.emergency_stopped:
            results.append({"status": "CANCELLED", "tool": step["tool"]})
            break
        for attempt in range(2):
            outcome = await core.permission_manager.authorize_and_execute(
                tool_name=step["tool"],
                raw_parameters=step["parameters"],
                ctx=ExecutionContext(
                    actor=actor, auth_token=token, client_nonce=secrets.token_hex(16)
                ),
            )
            if outcome.status != "FAILED" or step["risk"] > 1 or attempt:
                break
            await asyncio.sleep(0.15)
        results.append(
            {
                "tool": step["tool"],
                "status": outcome.status,
                "data": outcome.result_data,
                "reason": outcome.reason,
            }
        )
        if outcome.status != "SUCCESS":
            break
        await asyncio.sleep(0)
    status = results[-1]["status"]
    remaining = commands[len(results) :] if status == "SUCCESS" else commands[len(results) - 1 :]
    async with core.db.session() as db:
        db.add(
            AutomationExecution(
                command_text=" > ".join(s["tool"] for s in steps),
                state=status,
                result_summary=f"{len(results)} of {len(steps)} attempted",
                completed_at=datetime.now(UTC),
            )
        )
        await db.commit()
    return {"status": status, "steps": results, "retry": remaining}
