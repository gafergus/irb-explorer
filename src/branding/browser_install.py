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

#: Expanding ~195 MB from a local archive. Seconds on any machine; the timeout
#: is here so a wedged `ditto` cannot hang the wizard forever.
_EXPAND_TIMEOUT_S = 180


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


def bundled_archive() -> Path | None:
    """The staged browser archive inside the app, if it is the right build.

    Returns None — meaning "there is nothing bundled for this Playwright, fall
    back to downloading" — when no archive is staged, or when the staged one
    is not the build this Playwright wants. That second case is the one worth
    stating: a Playwright upgrade moves the pinned revision, and a bundle
    staged against the old one holds a browser this package cannot launch.

    The browser ships as an ARCHIVE rather than a directory because `codesign`
    will not seal a loose directory of Mach-O binaries inside a bundle —
    nested code has to be a framework, an app or a dylib, and Chrome's
    headless shell is a directory of one executable, four dylibs and a dozen
    data files. See `scripts/stage_browser.sh`.
    """
    from resources import resource_root

    root = resource_root() / BUNDLED_BROWSERS_SUBDIR
    expected = _expected_browser_dirs()
    if not root.is_dir() or not expected:
        return None
    for name in expected:
        archive = root / f"{name}.zip"
        if archive.is_file():
            return archive
    return None


def ensure_browser_from_bundle() -> InstallResult | None:
    """Expand the staged archive into the browsers directory, once.

    Returns None when there is nothing staged for this Playwright — the caller
    then falls through to the network. Idempotent: a browsers directory that
    already holds the right build is left alone, so this is safe to call on
    every launch.

    Expanded rather than launched in place because the destination has to be
    WRITABLE. Playwright writes its own validation markers beside the binary,
    and the bundle is read-only and signed.

    `ditto -x -k` rather than `zipfile`, because the executable bit has to
    survive: Python's `ZipFile.extractall` drops permissions, and a shell
    without `+x` fails in a way that reads as a missing browser.
    """
    if browser_is_installed():
        return InstallResult(True, "The headless browser is already installed.")
    archive = bundled_archive()
    if archive is None:
        return None

    target = browsers_dir()
    target.mkdir(parents=True, exist_ok=True)
    log.info("expanding the bundled branding browser into %s", target)
    try:
        proc = subprocess.run(
            ["/usr/bin/ditto", "-x", "-k", str(archive), str(target)],
            capture_output=True,
            text=True,
            timeout=_EXPAND_TIMEOUT_S,
        )
    except Exception as exc:  # noqa: BLE001 - ditto missing or killed
        return InstallResult(False, f"The bundled browser could not be expanded: {exc}")
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip() or f"exit {proc.returncode}"
        return InstallResult(False, f"The bundled browser could not be expanded: {detail}")
    if not browser_is_installed():
        # Staged the wrong build, or expanded somewhere unexpected. Saying so
        # is better than falling through to a download that would succeed and
        # hide that the bundle is wrong.
        return InstallResult(
            False,
            f"The bundled browser expanded but no usable build is present in {target}.",
        )
    return InstallResult(True, "The headless browser is ready.")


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

    # The bundled archive first. Same button, same one-time setup, except it
    # takes seconds and needs no network — and an institution whose analysts
    # cannot reach cdn.playwright.dev now has a branding wizard that works.
    # Only a bundle staged for a DIFFERENT Playwright build falls through.
    from_bundle = ensure_browser_from_bundle()
    if from_bundle is not None:
        return from_bundle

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
        if bundled_archive() is not None:
            return (
                "Branding extraction needs a headless browser, which has not "
                "been set up yet. Use “Download browser” in the branding "
                "wizard — it ships inside the app, so this takes a few seconds "
                "and needs no network."
            )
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
    "bundled_archive",
    "ensure_browser_from_bundle",
    "browser_is_installed",
    "browsers_dir",
    "install_browser",
    "install_hint",
]