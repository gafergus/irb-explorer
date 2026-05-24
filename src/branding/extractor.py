"""Playwright-driven page render. Returns (html, screenshot_png).

Imported lazily so tests that don't exercise Playwright don't pay the
import cost. Real use is from src/branding/pipeline.py.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True, frozen=True)
class RenderResult:
    html: str
    screenshot_png: bytes
    final_url: str


def render_page(url: str, *, timeout_ms: int = 20_000) -> RenderResult:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            context = browser.new_context(viewport={"width": 1280, "height": 800})
            page = context.new_page()
            page.goto(url, wait_until="networkidle", timeout=timeout_ms)
            html = page.content()
            png = page.screenshot(full_page=False, type="png")
            final_url = page.url
        finally:
            browser.close()
    return RenderResult(html=html, screenshot_png=png, final_url=final_url)
