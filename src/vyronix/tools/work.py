"""User-initiated job discovery, reminders, local diagnostics and read-only MCP calls."""

import asyncio
import hashlib
import re
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx
import psutil
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert

from vyronix.config import VyronixSettings
from vyronix.core.secret_vault import SecretVault
from vyronix.db.models import JobListing, Reminder
from vyronix.db.session import DatabaseManager
from vyronix.tools.registry import RiskTier, ToolRegistry

Service = Literal["gmail", "github", "calendar"]


def normalize_job(row: dict[str, Any]) -> dict[str, str] | None:
    title, company, location, url, portal, description = (
        " ".join(str(row.get(key) or "").split())
        for key in ("title", "company", "location", "job_url", "site", "description")
    )
    parsed = urlsplit(url)
    if not title or not company or parsed.scheme != "https" or not parsed.hostname:
        return None
    key = "|".join(
        re.sub(r"[^\w+#]+", " ", v.casefold()).strip() for v in (company, title, location)
    )
    return {
        "deduplication_hash": hashlib.sha256(key.encode()).hexdigest(),
        "title": title[:300],
        "company": company[:250],
        "location": location[:250],
        "source_url": url[:1500],
        "portal_name": portal[:100],
        "description": description[:15000],
    }


def discover(query: str, location: str, country: str, limit: int) -> list[dict[str, Any]]:
    from jobspy import scrape_jobs

    table = scrape_jobs(
        site_name=["linkedin", "indeed"],
        search_term=query,
        location=location,
        results_wanted=limit,
        country_indeed=country,
        verbose=0,
    )
    return table.fillna("").to_dict(orient="records")


async def save_jobs(
    db: DatabaseManager, rows: list[dict[str, Any]], keyword: str = ""
) -> list[dict[str, Any]]:
    unique = {}
    for row in rows:
        job = normalize_job(row)
        if job and keyword.casefold() in (job["title"] + " " + job["description"]).casefold():
            unique.setdefault(job["deduplication_hash"], job)
    async with db.session() as session:
        for item in unique.values():
            stmt = insert(JobListing).values(**item)
            await session.execute(
                stmt.on_conflict_do_update(
                    index_elements=["deduplication_hash"],
                    set_={
                        "last_verified_at": datetime.now(UTC),
                        "description": item["description"],
                        "source_url": item["source_url"],
                        "portal_name": item["portal_name"],
                    },
                )
            )
        await session.commit()
        jobs = (
            await session.scalars(
                select(JobListing)
                .where(JobListing.deduplication_hash.in_(unique.keys()))
                .order_by(JobListing.id)
            )
        ).all()
        return [job_card(job) for job in jobs]


def job_card(job: JobListing) -> dict[str, Any]:
    return {
        "id": job.id,
        "title": job.title,
        "company": job.company,
        "location": job.location,
        "source": job.portal_name,
        "url": job.source_url,
        "summary": job.description[:350],
    }


async def read_mcp(
    settings: VyronixSettings, vault: SecretVault, service: Service
) -> dict[str, Any]:
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    url = settings.mcp_servers.get(service, "")
    address = urlsplit(url)
    if (
        not address.hostname
        or address.username
        or address.password
        or address.query
        or (
            address.scheme != "https"
            and not (
                address.scheme == "http" and address.hostname in {"localhost", "127.0.0.1", "::1"}
            )
        )
    ):
        raise ValueError(f"Configure a trusted MCP URL for {service} in VYRONIX_MCP_SERVERS.")
    now = datetime.now(UTC)
    calls = {
        "gmail": ("search_messages", {"query": "is:unread {recruiter interview hiring}"}),
        "github": ("search_issues", {"query": "is:open involves:@me"}),
        "calendar": (
            "list_events",
            {"timeMin": now.isoformat(), "timeMax": (now + timedelta(days=7)).isoformat()},
        ),
    }
    default, args = calls[service]
    name = settings.mcp_tools.get(service, default)
    if not re.fullmatch(r"(?:list|search|get)_[a-z0-9_]+", name):
        raise ValueError("Only configured read tools are supported.")
    secret = vault.get_secret("mcp_" + service)
    headers = {"Authorization": "Bearer " + secret} if secret else {}
    async with (
        asyncio.timeout(25),
        httpx.AsyncClient(headers=headers, follow_redirects=False, trust_env=False) as client,
    ):
        async with (
            streamable_http_client(url, http_client=client) as (reader, writer, _),
            ClientSession(reader, writer) as session,
        ):
            await session.initialize()
            tools = (await session.list_tools()).tools
            tool = next((entry for entry in tools if entry.name == name), None)
            if tool is None or (tool.annotations and tool.annotations.destructiveHint is True):
                raise ValueError("Configured read tool unavailable.")
            result = await session.call_tool(name, args)
            if result.isError:
                raise ValueError("The MCP service rejected the query.")
            return {
                "service": service,
                "tool": name,
                "text": "\n".join(c.text for c in result.content if c.type == "text")[:10000],
            }


def register_work(
    registry: ToolRegistry, db: DatabaseManager, settings: VyronixSettings, vault: SecretVault
) -> None:
    async def search(
        query: str,
        location: str = "India",
        country: str = "India",
        limit: int = 5,
        keyword: str = "",
    ) -> dict[str, Any]:
        if not 1 <= limit <= 25 or not query.strip() or len(query) > 120:
            raise ValueError("Enter a job query and a limit of 1 to 25 per portal.")
        rows = await asyncio.wait_for(
            asyncio.to_thread(discover, query, location, country, limit), 60
        )
        jobs = await save_jobs(db, rows, keyword)
        return {"received": len(rows), "unique": len(jobs), "jobs": jobs}

    async def saved(keyword: str = "") -> dict[str, Any]:
        async with db.session() as session:
            rows = (
                await session.scalars(
                    select(JobListing)
                    .where(JobListing.title.icontains(keyword, autoescape=True))
                    .order_by(JobListing.discovered_at.desc())
                    .limit(50)
                )
            ).all()
            return {"jobs": [job_card(j) for j in rows]}

    async def remind(title: str, minutes: int) -> dict[str, Any]:
        if not title.strip() or len(title) > 300 or not 1 <= minutes <= 525600:
            raise ValueError("Enter a title and delay between one minute and one year.")
        due = datetime.now(UTC) + timedelta(minutes=minutes)
        async with db.session() as session:
            reminder = Reminder(user_id=1, title=title, due_at=due)
            session.add(reminder)
            await session.commit()
            return {"id": reminder.id, "due": due.astimezone().isoformat()}

    async def agenda(complete_id: int = 0) -> dict[str, Any]:
        async with db.session() as session:
            if complete_id:
                entry = await session.get(Reminder, complete_id)
                if not entry or entry.user_id != 1:
                    raise ValueError("Unknown reminder.")
                entry.is_completed = True
                await session.commit()
            rows = (
                await session.scalars(
                    select(Reminder)
                    .where(Reminder.user_id == 1, Reminder.is_completed.is_(False))
                    .order_by(Reminder.due_at)
                )
            ).all()
            return {
                "agenda": [
                    {
                        "id": r.id,
                        "title": r.title,
                        "due": r.due_at.replace(tzinfo=UTC).astimezone().isoformat(),
                    }
                    for r in rows
                ]
            }

    def network() -> dict[str, Any]:
        counters = psutil.net_io_counters()
        return {
            "active_interfaces": [n for n, v in psutil.net_if_stats().items() if v.isup],
            "bytes_sent": counters.bytes_sent,
            "bytes_received": counters.bytes_recv,
            "errors": counters.errin + counters.errout,
        }

    async def connected(service: Service) -> dict[str, Any]:
        return await read_mcp(settings, vault, service)

    for name, handler, risk, desc in [
        ("jobs.search", search, 2, "Query LinkedIn and Indeed and save unique results locally."),
        ("jobs.saved", saved, 1, "Filter saved opportunities by title."),
        ("tasks.remind", remind, 2, "Save a reminder in the local agenda."),
        ("tasks.agenda", agenda, 2, "List reminders or mark an item complete."),
        ("network.summary", network, 1, "Read local network counters and active interfaces."),
        ("mcp.read", connected, 1, "Read a configured Gmail, GitHub or Calendar tool."),
    ]:
        registry.register(
            handler,
            name=name,
            category=name.split(".")[0],
            risk_level=RiskTier(risk),
            description=desc,
        )
