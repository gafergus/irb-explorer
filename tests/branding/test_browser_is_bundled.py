"""The branding browser ships inside the .app, and the build proves it did.

The wizard used to download ~90 MB of Chromium on first use. Defensible for a
setup-time feature; wrong on a machine somebody is being shown the product on,
where a fresh install answers "needs a headless browser" instead of extracting
anything — and wrong again when a build bumps Playwright, because the pinned
revision moves and even a machine that had a working browser no longer does.
Reported both ways; bundled since 2026-09-22.

Three files have to agree and none of them imports the others: the code that
decides which build matters, the shell script that copies it in, and the
release script that runs that step. These tests are the joint.
"""

from __future__ import annotations

from pathlib import Path

from branding import browser_install

ROOT = Path(__file__).resolve().parents[2]
STAGE = ROOT / "scripts" / "stage_browser.sh"
RELEASE = ROOT / "scripts" / "build_release_dmgs.sh"


def test_the_build_stages_the_browser_the_code_launches() -> None:
    """`_LAUNCHED_BROWSER` and what the script downloads are one decision.

    Staging full Chromium while the code requires the headless shell ships a
    356 MB binary nothing opens and still reports the browser missing; the
    other way round ships nothing usable. Both fail only in the packaged app.
    """
    script = STAGE.read_text()
    assert f"playwright install {browser_install._LAUNCHED_BROWSER}" in script, (
        f"stage_browser.sh must install {browser_install._LAUNCHED_BROWSER}, "
        "which is what pw.chromium.launch() opens"
    )


def test_the_staged_directory_is_where_the_app_looks() -> None:
    """`resource_root()/ms-playwright`, said in both places."""
    assert (
        f'ms-playwright"' in STAGE.read_text()
    ), "stage_browser.sh must stage into the directory bundled_browsers_dir reads"
    assert browser_install.BUNDLED_BROWSERS_SUBDIR == "ms-playwright"


def test_the_release_script_runs_the_staging_step() -> None:
    """A staging script nothing calls is a browser nothing ships."""
    release = RELEASE.read_text()
    assert "scripts/stage_browser.sh" in release
    # Before the smoke test, so the self-test launches what was just staged,
    # and before signing, so the shell is sealed with the bundle.
    assert release.index("scripts/stage_browser.sh") < release.index(
        "2/6 smoke-test"
    ), "staging must precede the smoke test that launches the staged browser"
    assert release.index("scripts/stage_browser.sh") < release.index(
        "3/6 codesign"
    ), "staging must precede signing, or the browser is unsigned inside a signed app"


def test_each_architecture_stages_from_its_own_venv() -> None:
    """The two builds resolve different Playwright versions — 1.63 on arm64
    wanting build 1243, 1.62 on Intel wanting 1234 — and the binaries differ by
    architecture even when the revision does not. One shared cache or one
    pinned revision puts an arm64 shell in the Intel app, which launches on
    this machine and on no customer's.
    """
    script = STAGE.read_text()
    assert "chrome-headless-shell-mac-arm64" in script
    assert "chrome-headless-shell-mac-x64" in script
    assert "build/playwright-browsers-${ARCH}" in script
    assert ".venv-x86" in RELEASE.read_text()


def test_the_revision_is_read_from_the_venv_not_pinned_in_the_script() -> None:
    """Same rule as `_expected_browser_dirs`: a constant in our source drifts
    silently on the next Playwright upgrade, and the symptom is a browser that
    is present and cannot be launched."""
    script = STAGE.read_text()
    assert "browsers.json" in script
    for stale in ("1243", "1234"):
        assert f"chromium_headless_shell-{stale}" not in script, (
            f"revision {stale} is pinned in stage_browser.sh; read it from the "
            "building venv's browsers.json instead"
        )


def test_the_download_path_survives_bundling() -> None:
    """The wizard's download must keep working.

    A Playwright upgrade moves the pinned build, and a bundle staged against
    the old one holds a browser this package cannot launch. `bundled_
    browsers_dir` returns None there, so the app falls back to the writable
    per-user directory and the wizard can still fetch one. Removing that
    fallback would make every Playwright bump a broken release.
    """
    fallback = Path("/tmp/via-writable-browsers")
    assert browser_install.resolve_browsers_path(fallback) in {
        fallback,
        browser_install.bundled_browsers_dir(),
    }
    # Unfrozen, there is no bundle, so it must be the fallback.
    assert browser_install.bundled_browsers_dir() is None
    assert browser_install.resolve_browsers_path(fallback) == fallback
