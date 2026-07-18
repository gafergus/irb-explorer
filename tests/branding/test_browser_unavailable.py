"""Branding extraction degrades gracefully when the browser can't start.

In the frozen desktop app the bundled Playwright driver OOMs on launch, which
used to hang the wizard for minutes and then 500. `render_page` now converts a
driver/launch failure into a typed `BrandingBrowserUnavailable`, and the extract
route turns that into a clear 503.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import branding.extractor as ext
from app import create_app


def test_render_page_wraps_driver_start_failure(monkeypatch):
    class _BadManager:
        def __enter__(self):
            # Mirrors the frozen-app symptom: the driver process fails to start.
            raise AttributeError(
                "'PlaywrightContextManager' object has no attribute '_playwright'"
            )

        def __exit__(self, *a):
            return False

    monkeypatch.setattr("playwright.sync_api.sync_playwright", lambda: _BadManager())
    with pytest.raises(ext.BrandingBrowserUnavailable):
        ext.render_page("https://example.org")


def test_render_page_wraps_launch_failure(monkeypatch):
    class _Browser:
        def launch(self):
            raise RuntimeError("Executable doesn't exist / could not launch chromium")

    class _PW:
        chromium = _Browser()

    class _Manager:
        def __enter__(self):
            return _PW()

        def __exit__(self, *a):
            return False

    monkeypatch.setattr("playwright.sync_api.sync_playwright", lambda: _Manager())
    with pytest.raises(ext.BrandingBrowserUnavailable):
        ext.render_page("https://example.org")


def test_extract_endpoint_returns_503_when_browser_unavailable(monkeypatch):
    monkeypatch.setenv("BRAND_ADMIN_ENABLED", "true")
    monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", "admin@dev.local")

    import web.brand_routes as routes

    def _boom(url, *, guidelines_url=None):
        raise ext.BrandingBrowserUnavailable("The headless browser could not be started.")

    monkeypatch.setattr(routes, "extract_and_score", _boom)

    client = TestClient(create_app())
    r = client.post("/api/admin/brand/extract", json={"url": "https://beacon.example.org"})
    assert r.status_code == 503
    assert "browser" in r.json()["detail"].lower()
