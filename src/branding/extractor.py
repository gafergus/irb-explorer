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
from urllib.parse import urlsplit

from outbound_urls import UnsafeOutboundURLError, validate_public_http_url

#: What Playwright says when the pinned browser build was never downloaded.
#: Matched on the exception text because it is the one signal that comes
#: from the process that actually tried to launch, not from a directory scan.
_NO_EXECUTABLE_MARKER = "Executable doesn't exist"


def _browser_msg(exc: BaseException | None = None) -> str:
    """What to tell the analyst, based on what is actually wrong.

    The old message was one fixed string for three different failures, and it
    was wrong in the most common case. It read "install a working browser",
    but in the signed .app the browser was never the problem: the bundled
    `node` driver was signed with the hardened runtime and no entitlements, so
    V8 could not allocate executable memory and node died before it ever
    looked for a browser. An analyst told to install a browser had no way to
    fix that, and no reason to suspect it.

    Now the missing-browser case says so and can be actioned from the wizard;
    anything else is reported as what it is.

    Absence is decided two ways, and either is enough. `browser_is_installed`
    is a directory check, which is what lets the wizard *offer* the download
    without launching anything — but a directory check can say yes while
    Playwright, which knows the exact executable path it wants, says no
    (SME round two, WP-6: Chromium is an install-time download and the
    reported symptom was a failure with no message). When the launch error
    itself says the executable is missing, that wins over the scan.
    """
    from branding.browser_install import browser_is_installed, install_hint

    if _says_executable_missing(exc) or not browser_is_installed():
        return install_hint()
    return (
        "The headless browser is installed but could not be started. This is "
        "usually a packaging problem rather than anything you can fix from "
        "here — please report it with the application logs."
    )


def _says_executable_missing(exc: BaseException | None) -> bool:
    """True when the launch error, or anything it was raised from, names a
    missing executable. Walks the cause chain because Playwright's message
    arrives wrapped at least once by the time it reaches a caller."""
    seen: set[int] = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        if _NO_EXECUTABLE_MARKER in str(exc):
            return True
        exc = exc.__cause__ or exc.__context__
    return False


class BrandingBrowserUnavailable(RuntimeError):  # noqa: N818 - public API name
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


def render_page(
    url: str, *, timeout_ms: int = 20_000, settle_ms: int = 3_000
) -> RenderResult:
    try:
        from playwright.sync_api import TimeoutError as PlaywrightTimeout
        from playwright.sync_api import sync_playwright
    except Exception as exc:  # noqa: BLE001 - import may fail in a slim build
        raise BrandingBrowserUnavailable(_browser_msg(exc)) from exc

    # Start the driver explicitly so a driver-launch crash (the frozen-app OOM)
    # becomes a clean BrandingBrowserUnavailable rather than an opaque error.
    try:
        pw_mgr = sync_playwright()
        pw = pw_mgr.__enter__()
    except Exception as exc:  # noqa: BLE001 - driver process failed to start
        raise BrandingBrowserUnavailable(_browser_msg(exc)) from exc

    try:
        try:
            browser = pw.chromium.launch()
        except Exception as exc:  # noqa: BLE001 - no browser binary / launch failed
            raise BrandingBrowserUnavailable(_browser_msg(exc)) from exc
        try:
            # Validate before the first navigation, then validate every
            # subresource and redirect through the context route below. An
            # administrator-controlled URL must not become a browser-shaped
            # tunnel into localhost, cloud metadata, or private services.
            url = validate_public_http_url(url)
            context = browser.new_context(
                viewport={"width": 1280, "height": 800},
                service_workers="block",
            )

            def _guard_request(route) -> None:
                if urlsplit(route.request.url).scheme in {"blob", "data"}:
                    route.continue_()
                    return
                try:
                    validate_public_http_url(route.request.url)
                except UnsafeOutboundURLError:
                    route.abort("blockedbyclient")
                else:
                    route.continue_()

            context.route("**/*", _guard_request)
            if hasattr(context, "route_web_socket"):
                # The extraction flow has no reason to open WebSockets. They
                # are not covered by HTTP request routing and would otherwise
                # be a second SSRF path into private services.
                context.route_web_socket("**/*", lambda socket: socket.close())
            page = context.new_page()
            page.goto(url, wait_until="load", timeout=timeout_ms)
            # Wait for the network to settle, but never fail on it. A brand
            # site's hero image and webfonts often land after `load`, and the
            # screenshot is what the vision call sees -- so the wait is worth
            # making. It is not worth failing on: an institutional site with
            # analytics or a chat widget never reaches `networkidle` at all.
            # tulane.edu measured 2026-09-03: `load` 0.2s, `networkidle` a
            # 25s timeout. Waiting on idle is why branding extraction had
            # never once succeeded against a real site.
            try:
                page.wait_for_load_state("networkidle", timeout=settle_ms)
            except PlaywrightTimeout:
                pass
            html = page.content()
            png = page.screenshot(full_page=False, type="png")
            final_url = validate_public_http_url(page.url)
        finally:
            browser.close()
    finally:
        pw_mgr.__exit__(None, None, None)

    return RenderResult(html=html, screenshot_png=png, final_url=final_url)
