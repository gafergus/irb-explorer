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


# --- The browser-absent case names itself and its fix ----------------------
#
# SME round two (WP-6). Playwright's Chromium is an install-time download; on
# a machine that never fetched it, `launch()` fails with "Executable doesn't
# exist at ...". That text is what the analyst must NOT be shown on its own.


def _launch_failing_with(message: str):
    class _Browser:
        def launch(self):
            raise RuntimeError(message)

    class _PW:
        chromium = _Browser()

    class _Manager:
        def __enter__(self):
            return _PW()

        def __exit__(self, *a):
            return False

    return lambda: _Manager()


_NO_EXECUTABLE = (
    "BrowserType.launch: Executable doesn't exist at /Users/x/Library/Caches/"
    "ms-playwright/chromium_headless_shell-1234/chrome-mac/headless_shell"
)


def test_absent_browser_message_names_the_fix(monkeypatch):
    monkeypatch.setattr("playwright.sync_api.sync_playwright", _launch_failing_with(_NO_EXECUTABLE))
    monkeypatch.setattr("branding.browser_install.browser_is_installed", lambda: False)
    monkeypatch.setattr("branding.browser_install.sys.frozen", False, raising=False)

    with pytest.raises(ext.BrandingBrowserUnavailable) as excinfo:
        ext.render_page("https://example.org")

    msg = str(excinfo.value)
    assert "headless browser" in msg
    assert "not installed" in msg
    assert "playwright install chromium" in msg
    # The raw Playwright path is diagnostic noise, not the message.
    assert "Executable doesn't exist" not in msg


def test_absent_browser_is_believed_over_a_stale_directory_check(monkeypatch):
    """`browser_is_installed` is a directory check and can say yes while
    Playwright says no. Playwright launched the process; it wins."""
    monkeypatch.setattr("playwright.sync_api.sync_playwright", _launch_failing_with(_NO_EXECUTABLE))
    monkeypatch.setattr("branding.browser_install.browser_is_installed", lambda: True)
    monkeypatch.setattr("branding.browser_install.sys.frozen", False, raising=False)

    with pytest.raises(ext.BrandingBrowserUnavailable) as excinfo:
        ext.render_page("https://example.org")

    assert "playwright install chromium" in str(excinfo.value)
    assert "packaging problem" not in str(excinfo.value)


def test_installed_browser_that_will_not_start_is_reported_as_such(monkeypatch):
    monkeypatch.setattr(
        "playwright.sync_api.sync_playwright",
        _launch_failing_with("Fatal process out of memory: Failed to reserve virtual memory"),
    )
    monkeypatch.setattr("branding.browser_install.browser_is_installed", lambda: True)

    with pytest.raises(ext.BrandingBrowserUnavailable) as excinfo:
        ext.render_page("https://example.org")

    assert "could not be started" in str(excinfo.value)


def test_extract_endpoint_carries_the_absent_browser_message(monkeypatch):
    """Through the real pipeline: a render failure writes no version — there is
    nothing to build a kit from — and the 503 carries the specific message."""
    monkeypatch.setenv("BRAND_ADMIN_ENABLED", "true")
    monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", "admin@dev.local")
    monkeypatch.setattr("branding.browser_install.browser_is_installed", lambda: False)
    monkeypatch.setattr("branding.browser_install.sys.frozen", False, raising=False)

    import web.brand_routes as routes
    from branding.pipeline import extract_and_score
    from db.models import BrandKitVersion
    from db.session import SessionLocal

    def absent_render(url, **kw):
        raise ext.BrandingBrowserUnavailable(ext._browser_msg(RuntimeError(_NO_EXECUTABLE)))

    monkeypatch.setattr(
        routes,
        "extract_and_score",
        lambda url, *, guidelines_url=None: extract_and_score(
            url, guidelines_url=guidelines_url, render=absent_render
        ),
    )

    client = TestClient(create_app())
    r = client.post("/api/admin/brand/extract", json={"url": "https://beacon.example.org"})
    assert r.status_code == 503
    assert "playwright install chromium" in r.json()["detail"]
    with SessionLocal() as s:
        assert s.query(BrandKitVersion).count() == 0
