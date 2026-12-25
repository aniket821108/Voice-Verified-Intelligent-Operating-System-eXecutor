"""Narrow, expiring capability for a user-selected HTTPS job form."""

import hmac
import secrets
import time
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field

from vyronix.tools.registry import RiskTier, ToolRegistry

FieldName = Literal["name", "email", "phone", "linkedin", "github", "city", "website"]


class TabReport(BaseModel):
    url: str = Field(max_length=1500)
    title: str = Field(max_length=250)
    fields: list[FieldName] = Field(max_length=7)


class BrowserBridge:
    def __init__(self) -> None:
        self.token = ""
        self.expiry = 0.0
        self.tab: dict[str, Any] = {}
        self.draft: dict[str, str] = {}

    def revoke(self) -> None:
        self.token = ""
        self.expiry = 0
        self.tab.clear()
        self.draft.clear()

    def pair(self) -> dict[str, str]:
        self.token = secrets.token_urlsafe(24)
        self.expiry = time.monotonic() + 900
        self.tab = {}
        self.draft = {}
        return {"extension_token": self.token, "expires": "15 minutes or backend restart"}

    def authorized(self, token: str) -> bool:
        return bool(
            self.token
            and time.monotonic() < self.expiry
            and token.isascii()
            and hmac.compare_digest(token, self.token)
        )

    def inspect_tab(self, report: TabReport) -> dict[str, Any]:
        url = urlsplit(report.url)
        if url.scheme != "https" or not url.hostname or url.username or url.password:
            raise ValueError("Only HTTPS tabs are supported.")
        self.tab = {"url": report.url, "title": report.title, "fields": sorted(set(report.fields))}
        self.draft = {}
        return {"status": "connected", "fields": self.tab["fields"]}

    def stage(self, url: str, answers: dict[FieldName, str]) -> dict[str, Any]:
        if not self.authorized(self.token) or self.tab.get("url") != url:
            raise ValueError("Inspect the target tab again before filling.")
        if (
            not answers
            or not answers.keys() <= set(self.tab["fields"])
            or any(len(v) > 350 or not v.strip() for v in answers.values())
        ):
            raise ValueError("Only nonempty answers for recognized fields are allowed.")
        self.draft = answers.copy()
        return {
            "ready": sorted(answers),
            "next": "Review and fill in the extension. Submit manually.",
        }

    def collect(self, report: TabReport) -> dict[str, Any]:
        if (
            not self.authorized(self.token)
            or report.url != self.tab.get("url")
            or not self.draft
            or not self.draft.keys() <= set(report.fields)
        ):
            raise ValueError("Page changed or no reviewed answers are ready.")
        data, self.draft = self.draft, {}
        return {"answers": data}

    def status(self) -> dict[str, Any]:
        return self.tab.copy() if self.authorized(self.token) else {}

    def register(self, registry: ToolRegistry) -> None:
        for name, handler, risk, desc in [
            ("pair", self.pair, RiskTier.LEVEL_2, "Create a short-lived Chrome extension token."),
            ("tab", self.status, RiskTier.LEVEL_1, "Inspect the tab shared by the user."),
            (
                "stage",
                self.stage,
                RiskTier.LEVEL_3,
                "Release only reviewed answers to the paired form.",
            ),
            ("demo", demo_form, RiskTier.LEVEL_1, "Exercise a local form with sample data."),
        ]:
            registry.register(
                handler,
                name="browser." + name,
                risk_level=risk,
                category="browser",
                description=desc,
            )


async def demo_form() -> dict[str, Any]:
    """Run a real Chromium form exercise offline. The submit button remains untouched."""
    from playwright.async_api import async_playwright

    async with async_playwright() as driver:
        try:
            browser = await driver.chromium.launch(headless=True)
        except Exception:
            browser = await driver.chromium.launch(channel="chrome", headless=True)
        try:
            page = await browser.new_page()
            await page.set_content("""<form onsubmit="document.title='sent';return false">
              <label>Name<input autocomplete="name"></label>
              <label>Email<input type="email"></label><button>Submit</button></form>""")
            await page.get_by_label("Name").fill("Example Applicant")
            await page.get_by_label("Email").fill("applicant@example.invalid")
            return {
                "fields": await page.locator("input").evaluate_all("els=>els.map(e=>e.value)"),
                "submitted": await page.title() == "sent",
                "state": "Awaiting user review",
            }
        finally:
            await browser.close()
