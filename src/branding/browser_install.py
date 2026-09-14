"""Fetch the headless browser the branding wizard needs, on first use.

The desktop app bundles Playwright's Python package and its node driver, but
NOT a browser binary — Chromium is ~92 MB compressed and would roughly double
the .dmg for a feature most installations use once, during setup.
``desktop/main.py`` has always pointed ``PLAYWRIGHT_BROWSERS_PATH`` at a
writable per-user directory with the comment "the branding wizard downloads
its headless browser here on first use". Nothing did. This is that.

**Why the wizard could not simply say "run `playwright install chromium`".**
That is the message it used to show, and it was unactionable: the analyst
running a signed .app has no `playwright` on their PATH and no reason to own
a terminal. The driver needed to run the install is already inside the
bundle; the app can just use it.

**Prerequisite, learned the hard way.** The bundled ``node`` must be signed
with the app's entitlements. Signed with ``--options runtime`` and no
entitlements — which is what ``scripts/sign_app.sh`` used to do for nested
executables — V8 cannot allocate executable memory and node dies at startup
with "Fatal process out of memory: Failed to reserve virtual memory for
CodeRange". That surfaced to the analyst as "install a working browser", when
nothing was wrong with the browser and node had never started.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

#: Chromium's headless shell is what `chromium.launch()` uses and is roughly
#: half the size of full Chromium. `render_page` never needs a headed browser.
_BROWSER = "chromium"

#: Generous: this is a ~92 MB download over an unknown connection, and the
#: alternative to waiting is a feature that does not work.
_INSTALL_TIMEOUT_S = 600


@dataclass(frozen=True, slots=True)
class InstallResult:
    ok: bool
    detail: str


def browsers_dir() -> Path:
    """Where Playwright will look for (and where we install) browsers."""
    configured = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if configured:
        return Path(configured)
    return Path.home() / "Library" / "Caches" / "ms-playwright"


def _expected_browser_dirs() -> set[str] | None:
    """The directory names this Playwright expects, or None if unknowable.

    Read from the driver's own ``browsers.json`` rather than pinned here, so
    the answer tracks whichever Playwright version is installed instead of a
    constant we would forget to bump. None means "could not tell", which is
    the signal to fall back to the loose check rather than to claim nothing is
    installed.
    """
    try:
        import playwright

        manifest = (
            Path(playwright.__file__).parent / "driver" / "package" / "browsers.json"
        )
        data = json.loads(manifest.read_text())
    except Exception:  # noqa: BLE001 - any failure means "cannot tell"
        return None
    dirs = {
        f"{entry['name'].replace('-', '_')}-{entry['revision']}"
        for entry in data.get("browsers", [])
        if entry.get("installByDefault") and str(entry.get("name", "")).startswith(_BROWSER)
    }
    return dirs or None


def browser_is_installed() -> bool:
    """True when the chromium build *this Playwright wants* is present.

    Asking whether any ``chromium*`` directory exists was a bug, not a
    simplification. Playwright pins an exact build and upgrading the package
    moves the pin, so a machine holding build 1223 while the package wanted
    1234 reported "installed": the wizard never offered the download,
    ``launch()`` failed anyway, and the analyst was told it was "a packaging
    problem" and asked for logs. Checking the build is what turns that dead
    end back into the one-click download it was supposed to be.

    Still a directory check, not a launch attempt: launching costs seconds and
    spawns a process, and this is called to decide whether to *offer* the
    download.
    """
    root = browsers_dir()
    if not root.is_dir():
        return False
    present = {child.name for child in root.iterdir() if child.is_dir()}
    expected = _expected_browser_dirs()
    if expected is not None:
        return expected <= present
    return any(name.startswith("chromium") for name in present)


def _driver_command() -> list[str] | None:
    """The bundled driver's ``node cli.js`` invocation, or None if absent."""
    try:
        from playwright._impl._driver import compute_driver_executable

        node, cli = compute_driver_executable()
    except Exception:  # noqa: BLE001 - slim build, or a Playwright API change
        return None
    if not Path(node).exists() or not Path(cli).exists():
        return None
    return [str(node), str(cli)]


def install_browser(*, timeout_s: int = _INSTALL_TIMEOUT_S) -> InstallResult:
    """Download the headless browser. Idempotent and safe to call twice.

    Returns a result rather than raising: the caller is an API endpoint whose
    job is to report progress to an analyst, not to crash.
    """
    if browser_is_installed():
        return InstallResult(True, "The headless browser is already installed.")

    command = _driver_command()
    if command is None:
        return InstallResult(
            False,
            "This build does not include the Playwright driver, so the "
            "browser cannot be fetched automatically.",
        )

    target = browsers_dir()
    target.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "PLAYWRIGHT_BROWSERS_PATH": str(target)}

    log.info("downloading the branding browser into %s", target)
    try:
        proc = subprocess.run(
            [*command, "install", _BROWSER],
            capture_output=True,
            text=True,
            timeout=timeout_s,
            env=env,
        )
    except subprocess.TimeoutExpired:
        return InstallResult(
            False,
            f"The browser download did not finish within {timeout_s // 60} "
            "minutes. Check the network connection and try again.",
        )
    except Exception as exc:  # noqa: BLE001 - the driver failed to start
        return InstallResult(False, f"The download could not be started: {exc}")

    if proc.returncode != 0:
        # The driver's own stderr is the useful part — it names DNS failures,
        # proxy rejections and disk-full distinctly.
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()
        detail = tail[-1] if tail else f"exit code {proc.returncode}"
        return InstallResult(False, f"The browser download failed: {detail}")

    if not browser_is_installed():
        return InstallResult(
            False,
            "The download reported success but no browser is present in "
            f"{target}.",
        )
    return InstallResult(True, "The headless browser is installed.")


def install_hint() -> str:
    """What to tell an analyst when branding needs a browser it does not have.

    Frozen app → the app can fetch it, so say so. Anywhere else → the
    developer instruction is the actionable one.
    """
    if getattr(sys, "frozen", False):
        return (
            "Branding extraction needs a headless browser, which is not "
            "installed yet. Use “Download browser” in the branding wizard — "
            "it is a one-time download of about 90 MB."
        )
    return (
        "Branding extraction needs a headless browser, which is not "
        "installed. Install it with `playwright install chromium` (run in "
        "the project's virtualenv), then try again."
    )


__all__ = [
    "InstallResult",
    "browser_is_installed",
    "browsers_dir",
    "install_browser",
    "install_hint",
]