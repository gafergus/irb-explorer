"""Find the headless browser the branding wizard needs, and fetch it if absent.

**The browser ships inside the .app as of 2026-09-22, and this is the fallback
for when the bundled one is not the right build.** It did not always: Chromium
is ~90 MB compressed and bundling it for a feature most installations use once
during setup looked like the wrong trade. It was the wrong trade in the other
direction. A fresh install answered "needs a headless browser" instead of
extracting anything, and a Playwright bump moved the pinned revision so that
even a machine which had downloaded a browser no longer had the right one —
reported both ways, the second time on a demonstration machine.

So `scripts/stage_browser.sh` stages `chrome-headless-shell` into the bundle at
build time and `resolve_browsers_path` points Playwright at it. The download
below stays, because a future Playwright upgrade will move the pin again and a
bundle staged against the old build is a browser this package cannot launch;
`bundled_browsers_dir` returns None there and the wizard can still fetch one
into a writable directory. ``desktop/main.py`` had always pointed
``PLAYWRIGHT_BROWSERS_PATH`` at that directory with the comment "the branding
wizard downloads its headless browser here on first use". Nothing did. This is
that, and now it is rarely needed.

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

#: What to ASK the driver to install. `chromium` fetches full Chromium and the
#: headless shell together, which is the safe thing to request over a network
#: we do not control.
_BROWSER = "chromium"

#: What `pw.chromium.launch()` actually opens, and therefore the only build
#: whose absence stops branding working. Since Playwright 1.49 a headless
#: launch runs the separate headless shell, not full Chromium; `render_page`
#: never launches headed, so full Chromium is never opened. Verified by
#: launching against a browsers directory holding only this build.
#:
#: This is what the bundled copy contains and what `browser_is_installed`
#: requires. **If anything ever launches headed** — `channel="chromium"`, a
#: screenshot needing the full renderer — full Chromium becomes load-bearing
#: again and both this constant and what the build stages have to change
#: together, or the feature fails only in the packaged app.
_LAUNCHED_BROWSER = "chromium-headless-shell"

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
        if entry.get("installByDefault") and entry.get("name") == _LAUNCHED_BROWSER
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


#: Where the build stages the headless shell inside the .app, relative to the
#: resource root. Read-only: it is inside a signed bundle.
BUNDLED_BROWSERS_SUBDIR = "ms-playwright"


def bundled_browsers_dir() -> Path | None:
    """The browser directory shipped inside the app, if it holds the right build.

    Returns None — meaning "fall back to the writable per-user directory and
    let the wizard download" — when there is no bundled copy, or when the
    bundled build is not the one this Playwright wants. That second case is
    the one worth stating: a Playwright upgrade moves the pinned revision, and
    a bundle staged against the old one is not a browser this package can
    launch. Pointing at it anyway would produce a launch failure the wizard
    could not fix, because the bundle is read-only and the download would have
    nowhere to go.
    """
    from resources import resource_root

    root = resource_root() / BUNDLED_BROWSERS_SUBDIR
    if not root.is_dir():
        return None
    expected = _expected_browser_dirs()
    if not expected:
        return None
    present = {child.name for child in root.iterdir() if child.is_dir()}
    return root if expected <= present else None


def resolve_browsers_path(writable_fallback: Path) -> Path:
    """Where to point ``PLAYWRIGHT_BROWSERS_PATH``.

    The bundled copy when it is usable, the writable per-user directory
    otherwise. One function, because the two halves have to agree: whichever
    directory Playwright is told to search is the one
    ``browser_is_installed()`` reports on and the one ``install_browser()``
    would write into, and a build that searched one and downloaded into
    another would offer a download that changed nothing.

    Until 2026-09-22 nothing was bundled and this was always the fallback. The
    branding wizard then needed a ~90 MB download before it worked once, which
    on a demonstration machine is a feature that looks broken — the reported
    symptom was "needs a headless browser" on a freshly installed build.
    """
    bundled = bundled_browsers_dir()
    if bundled is not None:
        log.info("using the bundled branding browser at %s", bundled)
        return bundled
    return writable_fallback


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
    "bundled_browsers_dir",
    "resolve_browsers_path",
    "browser_is_installed",
    "browsers_dir",
    "install_browser",
    "install_hint",
]