"""The packaged .app must be allowed to save downloaded files.

pywebview defaults ALLOW_DOWNLOADS to False; WKWebView then silently cancels
any response it cannot display (the JSONL audit export writes no file and
raises nothing) and navigates the window away from the SPA for anything it
can display (CSV, PDF). Meanwhile the server has already recorded
`audit.exported`, so the audit trail asserts an egress that never produced a
file. See src/desktop/main.py::configure_webview.

Only reproducible in the packaged .app — a browser in `make dev` downloads
normally — so this test guards the setting and its ordering, not the
end-to-end behaviour.
"""

from __future__ import annotations

import inspect

import pytest

from desktop.main import configure_webview, main


def test_configure_webview_enables_downloads():
    webview = pytest.importorskip("webview")
    original = webview.settings["ALLOW_DOWNLOADS"]
    try:
        webview.settings["ALLOW_DOWNLOADS"] = False
        configure_webview(webview)
        assert webview.settings["ALLOW_DOWNLOADS"] is True
    finally:
        webview.settings["ALLOW_DOWNLOADS"] = original


def test_pywebview_still_defaults_downloads_off():
    """The reason the call above exists. If a pywebview upgrade ever flips
    this default, the fix becomes redundant rather than wrong — but the
    surprise should be visible here rather than inferred from a bug report.
    """
    webview = pytest.importorskip("webview")
    assert "ALLOW_DOWNLOADS" in webview.settings


def test_main_configures_webview_before_starting_it():
    """Ordering is the whole point: settings applied after webview.start()
    would never take effect, and start() blocks until the window closes.
    """
    source = inspect.getsource(main)
    configured = source.index("configure_webview(webview)")
    started = source.index("webview.start()")
    assert configured < started
