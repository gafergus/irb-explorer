"""Playwright-driven page render. Returns (html, screenshot_png).

Imported lazily so tests that don't exercise Playwright don't pay the
import cost. Real use is from src/branding/pipeline.py.
"""
# OPEN-B2: brand-guidelines PDF parsing currently falls through to the
# existing PDF parsing infra. A dedicated SOP-style prompt would lift
# extraction quality.
# OPEN-B3: non-Latin / RTL institutional sites may need self-hosted
# typography this extractor does not yet vet.
from __future__ import annotations

from dataclasses import dataclass

_BROWSER_MSG = (
    "The headless browser required for branding extraction could not be started. "
    "Branding extraction is unavailable in this build — install a working browser "
    "(e.g. `playwright install chromium`) or run the wizard from the server build."
)


class BrandingBrowserUnavailable(RuntimeError):
    """The Playwright browser/driver could not launch.

    Distinct from a page-navigation error (a bad URL): this means the extraction
    tool itself is unavailable — e.g. the PyInstaller-bundled Playwright driver
    fails to start in the frozen desktop app. Callers surface it as a clear
    "branding unavailable" message instead of hanging or 500-ing.
    """


@dataclass(slots=True, frozen=True)
class RenderResult:
    html: str
    screenshot_png: bytes
    final_url: str


def render_page(url: str, *, timeout_ms: int = 20_000) -> RenderResult:
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:  # noqa: BLE001 - import may fail in a slim build
        raise BrandingBrowserUnavailable(_BROWSER_MSG) from exc

    # Start the driver explicitly so a driver-launch crash (the frozen-app OOM)
    # becomes a clean BrandingBrowserUnavailable rather than an opaque error.
    try:
        pw_mgr = sync_playwright()
        pw = pw_mgr.__enter__()
    except Exception as exc:  # noqa: BLE001 - driver process failed to start
        raise BrandingBrowserUnavailable(_BROWSER_MSG) from exc

    try:
        try:
            browser = pw.chromium.launch()
        except Exception as exc:  # noqa: BLE001 - no browser binary / launch failed
            raise BrandingBrowserUnavailable(_BROWSER_MSG) from exc
        try:
            context = browser.new_context(viewport={"width": 1280, "height": 800})
            page = context.new_page()
            page.goto(url, wait_until="networkidle", timeout=timeout_ms)
            html = page.content()
            png = page.screenshot(full_page=False, type="png")
            final_url = page.url
        finally:
            browser.close()
    finally:
        pw_mgr.__exit__(None, None, None)

    return RenderResult(html=html, screenshot_png=png, final_url=final_url)
