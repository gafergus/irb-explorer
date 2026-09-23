"""The browser check must answer "the build Playwright wants", not "a build".

Regression for the dead end that made branding extraction unreachable in the
shipped app: chromium build 1223 was on disk, the Playwright package had moved
its pin to 1234, and `browser_is_installed()` -- which asked only whether some
`chromium*` directory existed -- said yes. The wizard therefore never offered
its one-click download, `launch()` failed on the missing build anyway, and the
analyst was told the failure was "usually a packaging problem" and asked to
send logs. There was no way out of that from the UI.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from branding import browser_install


@pytest.fixture
def browsers_root(tmp_path, monkeypatch):
    root = tmp_path / "playwright-browsers"
    root.mkdir()
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(root))
    return root


def _pin(monkeypatch, revision: str) -> None:
    monkeypatch.setattr(
        browser_install,
        "_expected_browser_dirs",
        lambda: {f"chromium-{revision}", f"chromium_headless_shell-{revision}"},
    )


def _install(root: Path, revision: str) -> None:
    (root / f"chromium-{revision}").mkdir()
    (root / f"chromium_headless_shell-{revision}").mkdir()


def test_a_stale_build_does_not_count_as_installed(browsers_root, monkeypatch):
    _install(browsers_root, "1223")
    _pin(monkeypatch, "1234")
    assert browser_install.browser_is_installed() is False


def test_the_pinned_build_counts_as_installed(browsers_root, monkeypatch):
    _install(browsers_root, "1234")
    _pin(monkeypatch, "1234")
    assert browser_install.browser_is_installed() is True


def test_a_partial_install_does_not_count(browsers_root, monkeypatch):
    """The headless shell is what `chromium.launch()` actually runs."""
    (browsers_root / "chromium-1234").mkdir()
    _pin(monkeypatch, "1234")
    assert browser_install.browser_is_installed() is False


def test_an_unreadable_manifest_falls_back_to_the_loose_check(
    browsers_root, monkeypatch
):
    """"Cannot tell" must not become "nothing is installed".

    Reporting a working install as missing would push every analyst through a
    ~90 MB download they do not need.
    """
    _install(browsers_root, "1223")
    monkeypatch.setattr(browser_install, "_expected_browser_dirs", lambda: None)
    assert browser_install.browser_is_installed() is True


def test_an_empty_directory_is_not_installed(browsers_root, monkeypatch):
    _pin(monkeypatch, "1234")
    assert browser_install.browser_is_installed() is False


def test_the_pin_is_read_from_the_driver_not_hardcoded():
    """Reading the driver's own manifest is what keeps the pin current.

    A constant in our source would drift silently on the next Playwright
    upgrade -- which is the failure this module exists to prevent.
    """
    expected = browser_install._expected_browser_dirs()
    assert expected is not None, "the bundled driver ships browsers.json"
    assert any(name.startswith("chromium_headless_shell-") for name in expected)

    import playwright

    manifest = json.loads(
        (
            Path(playwright.__file__).parent / "driver" / "package" / "browsers.json"
        ).read_text()
    )
    revisions = {
        entry["revision"]
        for entry in manifest["browsers"]
        if entry["name"] == "chromium-headless-shell"
    }
    assert expected == {f"chromium_headless_shell-{rev}" for rev in revisions}


def test_only_the_build_that_is_launched_is_required() -> None:
    """Full Chromium being absent is not a missing browser.

    `pw.chromium.launch()` opens the headless shell — Playwright has shipped
    them as separate downloads since 1.49 and `render_page` never launches
    headed. Requiring full Chromium too would push a demonstration machine
    through a download for a binary nothing opens, and — since 2026-09-22,
    when the shell started shipping inside the .app — would report the
    bundled browser as missing.

    Verified against a real browsers directory holding only the shell: the
    launch succeeds. If that ever stops being true, this test is where the
    answer changes, not `browser_is_installed`.
    """
    expected = browser_install._expected_browser_dirs()
    assert expected is not None
    assert not any(
        name.startswith("chromium-") for name in expected
    ), f"full Chromium is not launched and must not be required: {expected}"
