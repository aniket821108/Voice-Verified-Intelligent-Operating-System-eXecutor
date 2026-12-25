"""Run the extension's actual page function against an offline Chromium page."""

from pathlib import Path

import pytest
from playwright.async_api import Error, async_playwright


@pytest.mark.integration
async def test_form_safety():
    js = Path("extension/popup.js").read_text(encoding="utf8")
    js = js[js.index("function form(") : js.index("async function run(")]
    async with async_playwright() as api:
        try:
            browser = await api.chromium.launch()
        except Error as exc:
            if "Executable doesn't exist" in str(exc):
                try:
                    browser = await api.chromium.launch(channel="chrome")
                except Error:
                    pytest.skip("Requires Chrome or Playwright Chromium")
            else:
                raise
        try:
            page = await browser.new_page()
            url = "https://jobs.example.invalid/form"
            await page.route(
                "**/*",
                lambda r: r.fulfill(
                    content_type="text/html",
                    body="""
                <form onsubmit="document.title='submitted';return false">
                <input name="name"><input type="email" value="occupied">
                <input name="phone" hidden><input name="city"><input name="city">
                <input type="password" name="github"><button>Submit</button></form>""",
                ),
            )
            await page.goto(url)
            apply = "args=>(" + js + ")(...args)"
            result = await page.evaluate(
                apply,
                [url, dict(name="Example", email="Replace", phone="123", city="X", github="url")],
            )
            assert result["filled"] == ["name"]
            assert await page.locator("input").evaluate_all("els=>els.map(el=>el.value)") == [
                "Example",
                "occupied",
                "",
                "",
                "",
                "",
            ]
            assert not await page.title()
            with pytest.raises(Error, match="Tab changed"):
                await page.evaluate(apply, [url + "/other", {}])
        finally:
            await browser.close()
