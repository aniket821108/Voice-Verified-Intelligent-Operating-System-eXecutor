"""Exercise the actual permission gate, local models, and isolated integrations."""

import shutil
from pathlib import Path

import httpx
import pytest

from vyronix.browser import TabReport
from vyronix.knowledge import Knowledge
from vyronix.planner import PlanRequest, compile_steps, execute_plan, propose
from vyronix.tools.work import read_mcp, save_jobs

pytestmark = pytest.mark.integration


async def test_routines(container):
    token = container.auth_manager.issue_token(
        subject="owner", auth_method="UI_SESSION", speaker_confidence=1.0
    )
    plan = await propose(container, PlanRequest(prompt="Prepare development environment"))
    assert [step["after"] for step in plan["steps"]] == [[], [1], [2], [3]]
    commands = [step["command"] for step in plan["steps"]]
    result = await execute_plan(container, commands, token, "USER_UI")
    assert result["status"] == "SUCCESS"
    assert result["steps"][-1]["data"]["running_apps"] == ["browser", "editor", "service"]
    for commands in [["open editor", "delete files"], ["organize downloads"], ["time"] * 9]:
        with pytest.raises(ValueError):
            compile_steps(container, commands)
    result = await execute_plan(
        container, ["minimize editor", "restore editor", "play media"], token, "USER_UI"
    )
    assert result["steps"][0]["data"]["minimized"] == ["editor"]
    assert result["steps"][-1]["data"]["playback"] == "playing"
    result = await execute_plan(container, ["restore paint", "open calculator"], token, "USER_UI")
    assert result["status"] == "FAILED" and len(result["retry"]) == 2
    container.state_manager.trigger_emergency_stop("test")
    assert (await execute_plan(container, ["time"], token, "USER_UI"))["status"] == "CANCELLED"


async def test_model_output_requires_validation(container, monkeypatch):
    async def post(self, url, json):
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={"message": {"content": '{"commands":["open notebook"]}'}},
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    plan = await propose(container, PlanRequest(prompt="write something down", use_ollama=True))
    assert plan["steps"][0]["parameters"]["app"] == "notepad"


async def test_duplicates(container):
    row = dict(
        title="Python Developer",
        location="India",
        company="Example",
        site="indeed",
        job_url="https://example.invalid/job",
    )
    jobs = await save_jobs(
        container.db,
        [row, dict(row, site="linkedin", company="EXAMPLE "), dict(row, job_url="file:///data")],
        "python",
    )
    assert len(jobs) == 1
    assert jobs == await save_jobs(container.db, [row])
    assert not await save_jobs(container.db, [row], "missing")


async def test_document_evidence(container, tmp_settings):
    source = Path("data/models/minilm")
    if not source.is_dir():
        pytest.skip("Requires downloaded MiniLM")
    shutil.copytree(source, tmp_settings.resolved_data_dir / "models" / "minilm")
    kb = Knowledge(container.db, tmp_settings)
    file = tmp_settings.project_root / "resume.txt"
    file.write_text("Developed REST APIs using Python.\nBuilt dashboards using SQL.")
    doc = await kb.ingest(str(file))
    assert (await kb.ingest(str(file)))["duplicate"]
    assert (await kb.search("Do I know COBOL?"))["answer"] == "UNKNOWN"
    assert (await kb.search("Python"))["matches"][0]["source"] == file.name
    draft = await kb.tailor(doc["id"], "Python COBOL")
    assert draft["unverified_terms"] == ["cobol"]
    assert draft["relevant_experience"] == "Developed REST APIs using Python."


async def test_file_inspection(container, tmp_settings):
    from pypdf import PdfWriter

    kb = Knowledge(container.db, tmp_settings)
    f = tmp_settings.project_root / "sample.py"
    f.write_text("raise RuntimeError()\ndef demo(): pass")
    assert kb.outline(str(f))["symbols"][0]["name"] == "demo"
    pdf = PdfWriter()
    pdf.add_blank_page(width=100, height=100)
    pdf.write(str(f.with_suffix(".pdf")))
    assert kb.pdf_page(str(f.with_suffix(".pdf")))["pages"] == 1


async def test_mcp_local(container, tmp_settings, monkeypatch):
    from mcp.server.fastmcp import FastMCP

    server = FastMCP("local", stateless_http=True, json_response=True)

    @server.tool()
    def search_messages(query: str) -> str:
        return query

    app = server.streamable_http_app()
    tmp_settings.mcp_servers = {"gmail": "http://127.0.0.1:8000/mcp"}
    original = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **opts: original(transport=httpx.ASGITransport(app=app), **opts),
    )
    async with server.session_manager.run():
        result = await read_mcp(tmp_settings, container.vault, "gmail")
    assert "is:unread" in result["text"]


async def test_extension(container):
    b = container.browser
    token = b.pair()["extension_token"]
    tab = TabReport(url="https://example.invalid/jobs", title="Jobs", fields=["name"])
    b.inspect_tab(tab)
    with pytest.raises(ValueError):
        b.stage(tab.url, {"email": "bad"})
    b.stage(tab.url, {"name": "Example"})
    with pytest.raises(ValueError):
        b.collect(tab.model_copy(update={"url": "https://other.invalid"}))
    assert b.collect(tab)["answers"] == {"name": "Example"}
    with pytest.raises(ValueError):
        b.collect(tab)
    b.revoke()
    assert not b.authorized(token)
