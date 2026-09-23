"""Standalone macOS desktop entrypoint.

Boots the FastAPI app (uvicorn) on a private localhost port inside a
background thread, runs DB migrations against a per-user data directory, and
displays the React SPA in a native WKWebView window (pywebview).

This is the process the packaged ``.app`` launches. It runs in **local
single-user mode** (``AUTH_MODE=local`` → username/password sign-in, first
user created is always admin — see src/auth/local.py), serves the frontend
from FastAPI, and keeps all state under
``~/Library/Application Support/VIA/`` — outside any read-only
bundle. See ``DATA_DIR_NAME``.

Run with ``--reset-admin`` to clear the local admin account and all sessions
(e.g. a forgotten password) so the first-run setup screen reappears.
"""

from __future__ import annotations

import logging
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request

log = logging.getLogger(__name__)
from pathlib import Path

from data_dir import CURRENT_DATA_DIR_NAME, resolve_data_dir

#: What the user reads: window title, and the name in every message we print.
APP_NAME = "VIA — Virtual IRB Assistant"

#: What the data directory is called on disk, which is NOT the product name and
#: must not follow it. The product was renamed to VIA in 2026-09; every install
#: that predates the rename keeps its database, Fernet key, Anthropic key, ML
#: packs and module packs under ``~/Library/Application Support/VIA/``.
#: Renaming this constant would point a familiar-looking app at an empty
#: directory and silently strand all of it, so the old name stays as a storage
#: identifier. `mlpacks/paths.py` and `modules/registry.py` spell the same
#: literal for the same reason.
#: Kept as a name other modules import. The directory actually used is
#: resolved at runtime -- see `data_dir.resolve_data_dir`.
DATA_DIR_NAME = CURRENT_DATA_DIR_NAME

# Injected into the WKWebView to provide Back/Forward the native window lacks.
# Height of the injected navigation strip, in CSS pixels. The app's own
# header is offset by exactly this much so the two never overlap.
_NAV_BAR_H = 38

_NAV_JS = r"""
(function(){
  if (window.__irbNav) return; window.__irbNav = true;
  var H = %(H)d;

  // A real strip, not floating buttons.
  //
  // The buttons used to be `position:fixed; top:8px` at the maximum z-index,
  // which put them ON TOP of the app's own `sticky top-0` header — covering
  // the logo and the first nav link. Giving them a reserved strip and pushing
  // everything else down by the same amount means nothing can collide,
  // whatever the page underneath does.
  var css = document.createElement('style');
  css.textContent =
    'body{padding-top:' + H + 'px !important;}' +
    // The app header is `sticky top-0`; re-anchor it below the strip so it
    // does not slide under on scroll.
    'header.sticky{top:' + H + 'px !important;}' +
    // Sidebars use `sticky top-14` against the header height.
    '.sticky.top-14{top:calc(3.5rem + ' + H + 'px) !important;}' +
    '#irb-navbar{position:fixed;top:0;left:0;right:0;height:' + H + 'px;' +
      'z-index:2147483647;display:flex;align-items:center;gap:8px;' +
      'padding:0 10px;box-sizing:border-box;' +
      'background:rgba(24,24,27,.96);border-bottom:1px solid rgba(255,255,255,.10);' +
      '-webkit-user-select:none;user-select:none;}' +
    '#irb-navbar button{background:rgba(255,255,255,.10);color:#fff;border:0;' +
      'border-radius:7px;padding:5px 12px;' +
      // 14px, not the old 13px: at the window sizes analysts actually use this
      // was reported as too small to read comfortably.
      'font:500 14px/1.2 -apple-system,BlinkMacSystemFont,system-ui,sans-serif;' +
      'cursor:pointer;transition:background .12s;}' +
    '#irb-navbar button:hover:not(:disabled){background:rgba(255,255,255,.20);}' +
    '#irb-navbar button:disabled{opacity:.35;cursor:default;}';
  document.head.appendChild(css);

  var bar = document.createElement('div');
  bar.id = 'irb-navbar';

  function mk(txt, title){
    var b = document.createElement('button');
    b.textContent = txt;
    b.title = title;
    return b;
  }
  var back = mk('‹ Back', 'Back');
  var fwd  = mk('Forward ›', 'Forward');

  // Disabled rather than hidden: a control that vanishes moves everything
  // beside it, and the strip is the one piece of chrome that should stay put.
  function upd(){ back.disabled = (history.length <= 1); }
  back.onclick = function(){ history.back(); setTimeout(upd, 120); };
  fwd.onclick  = function(){ history.forward(); setTimeout(upd, 120); };

  bar.appendChild(back); bar.appendChild(fwd);
  document.body.appendChild(bar);
  window.addEventListener('popstate', upd); upd();
})();
""" % {"H": _NAV_BAR_H}


def configure_webview(webview) -> None:  # noqa: ANN001 — the pywebview module
    """Let the WKWebView actually write downloaded files to disk.

    pywebview ships ``ALLOW_DOWNLOADS = False``, and with it off WKWebView
    does not merely refuse a download — it **silently cancels** the
    navigation (``WKNavigationResponsePolicyCancel``) for any response it
    cannot display itself. No file, no error, no callback: the audit JSONL
    export just appears to do nothing. Formats WKWebView *can* render are
    worse in a different way — a CSV or PDF export navigates the whole
    window away from the SPA and displays the file in-window, with the
    injected Back control the only way home.

    Either way no file reaches the operator's disk, while the server has
    already written an ``audit.exported`` event asserting an egress with a
    row count and chain head. That makes the audit trail claim a copy was
    taken when none was — precisely the witness property design.md §22.5
    sells to an auditor. Hence: on, before ``webview.start()``.

    None of this reproduces in ``make dev`` (a real browser downloads
    normally), so it is only observable in the packaged ``.app``.
    """
    webview.settings["ALLOW_DOWNLOADS"] = True


def app_support_dir() -> Path:
    """Per-user, writable data directory (never inside the signed bundle).

    Resolved by `data_dir.resolve_data_dir`, which is what finds an install
    made before the 2026-09 rename. See that module for why the name cannot
    simply be asserted.
    """
    base = resolve_data_dir()
    base.mkdir(parents=True, exist_ok=True)
    return base


def _ensure_fernet_key(data_dir: Path) -> str:
    """Generate + persist the Fernet key that encrypts app_settings, once."""
    key_file = data_dir / "settings.key"
    if key_file.exists():
        return key_file.read_text().strip()
    from cryptography.fernet import Fernet

    from desktop.config_store import write_secret_file

    key = Fernet.generate_key().decode()
    write_secret_file(key_file, key)  # created 0600 atomically
    return key


def configure_environment() -> Path:
    """Point the app at the per-user data dir and desktop run-mode defaults.

    Uses ``setdefault`` for anything a developer might override from the shell
    so a local run can still be pointed elsewhere.
    """
    data_dir = app_support_dir()
    storage = data_dir / "data"
    storage.mkdir(parents=True, exist_ok=True)
    db_path = data_dir / "irb_explorer.db"

    # Make the data dir discoverable by the setup API (config_store.data_dir()).
    os.environ["IRB_DATA_DIR"] = str(data_dir)
    os.environ.setdefault("DATABASE_URL", f"sqlite:///{db_path}")
    os.environ["STORAGE_DIR"] = str(storage)
    os.environ["SETTINGS_ENCRYPTION_KEY"] = _ensure_fernet_key(data_dir)
    # Local single-user mode: username/password sign-in, no OIDC. The first
    # account created via /setup is always the admin (src/auth/local.py).
    os.environ.setdefault("AUTH_MODE", "local")
    os.environ["SERVE_FRONTEND"] = "true"
    os.environ.setdefault("BRAND_ADMIN_ENABLED", "true")
    # Writable caches under the per-user data dir (never inside the bundle):
    # Docling downloads its layout models to HF_HOME on first parse.
    os.environ.setdefault("HF_HOME", str(data_dir / "hf-cache"))
    os.environ.setdefault("MLPACKS_DIR", str(data_dir / "ml-packs"))
    # The branding browser ships inside the bundle as of 2026-09-22, but it
    # still LIVES here: it is staged as an archive (codesign will not seal a
    # loose directory of Mach-O binaries) and expanded into this writable
    # directory on first run, because Playwright writes validation markers
    # beside the binary and the bundle is read-only and signed.
    os.environ.setdefault(
        "PLAYWRIGHT_BROWSERS_PATH", str(data_dir / "playwright-browsers")
    )

    # Apply the SME's stored choice: a saved Anthropic key enables the LLM
    # stages; otherwise de-id runs Presidio-only until they set one up.
    from desktop import config_store

    config_store.apply_to_env()

    # Activate any admin-installed ML packs (adds them to sys.path) before the
    # app imports docling/spaCy lazily.
    try:
        from mlpacks.activate import activate_installed_packs

        activate_installed_packs()
    except Exception:  # noqa: BLE001 — never block launch on pack activation
        pass
    return data_dir


def run_migrations() -> None:
    """Apply alembic migrations against the per-user DB.

    ``alembic.ini`` + the ``alembic/`` tree resolve through
    ``resource_root()`` — the repo root in dev, ``sys._MEIPASS`` when frozen.
    """
    from alembic.config import Config

    from alembic import command
    from resources import resource_root

    root = resource_root()
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "alembic"))
    command.upgrade(cfg, "head")


def _free_port() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _wait_for_health(port: int, timeout: float = 40.0) -> bool:
    url = f"http://127.0.0.1:{port}/api/healthz"
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.3)
    return False


def _start_server(port: int):
    """Start uvicorn in a daemon thread. Returns the Server so we can stop it.

    Signal handlers are disabled because uvicorn installs them in ``run()``
    and ``signal.signal`` only works on the main thread (the window owns main).
    """
    import uvicorn

    # Ensure the flat ``src/`` layout is importable when launched as a script.
    src_dir = Path(__file__).resolve().parents[1]
    if str(src_dir) not in sys.path:
        sys.path.insert(0, str(src_dir))

    from app import create_app

    config = uvicorn.Config(
        create_app(), host="127.0.0.1", port=port, log_level="warning"
    )
    server = uvicorn.Server(config)
    server.install_signal_handlers = lambda: None  # not on main thread
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    _expand_branding_browser_in_background()
    return server


def _expand_branding_browser_in_background() -> None:
    """Unpack the staged headless browser while the window is opening.

    The archive has to be expanded into a writable directory before branding
    can launch it, and doing that lazily would put a ten-second pause in front
    of whoever first opens the wizard — which is how the feature came to look
    broken in the first place. Doing it on the main thread would put the same
    pause in front of the window.

    Idempotent and quiet: a browsers directory that already holds the right
    build returns immediately, and a failure is a log line, never a startup
    error. The wizard's own button still calls the same function, so a machine
    where this could not run has a way to try again and a message saying why.
    """

    def run() -> None:
        try:
            from branding.browser_install import ensure_browser_from_bundle

            result = ensure_browser_from_bundle()
            if result is None:
                log.info("no branding browser staged for this Playwright build")
            elif not result.ok:
                log.warning("branding browser not ready: %s", result.detail)
        except Exception:  # noqa: BLE001 - never let this affect startup
            log.warning("could not prepare the branding browser", exc_info=True)

    threading.Thread(target=run, daemon=True, name="branding-browser").start()


def _reset_admin(data_dir: Path) -> int:
    """Clear the local admin account + all sessions so /setup reappears.

    Recovery path for a forgotten desktop password: quit the app, run
    ``"VIA.app/Contents/MacOS/VIA" --reset-admin``, relaunch.

    Deletes in FK order: ``user_sessions``, then ``super_admin_grants``,
    ``system_admins`` (migration 0029) and ``user_module_roles``
    (migration 0028), then ``users``. Those four are load-bearing, not
    defensive — SQLite runs ``PRAGMA foreign_keys=ON`` (db/session.py) and
    none of the four FKs cascade, so ``delete(User)`` alone raises
    ``IntegrityError`` the moment any of them holds a row.
    ``user_module_roles`` always does for a desktop admin:
    ``create_local_admin`` grants ``irb_review:admin`` AND the system tier in
    the same transaction that creates the account.

    Explicit deletes here rather than ``ondelete="CASCADE"`` on the schema:
    this is the one call site that wipes every user unconditionally (a
    desktop reset, not a per-user delete), so saying so locally is clearer
    than teaching those tables to cascade a user delete everywhere else --
    including a Postgres-backed institutional deploy, which never calls this
    function and would very much not want a user delete to silently take a
    role grant or a vendor elevation with it. The four rows are also the
    right thing to delete: each one IS a live access grant, and access must
    not outlive the account.

    **What the analyst's work does, now that migration 0031 has landed.** It
    stays exactly where it is. Every column that named the admin as an actor
    -- ``Submission.analyst_user_id_fk``, ``Finding.analyst_user_id``,
    ``Determination.decided_by``, ``KBDocument.uploaded_by``,
    ``JurisdictionalCheck.analyst_user_id``,
    ``TriageClassification.analyst_user_id``, ``AuditEvent.user_id_fk`` and
    the rest -- carries a display-name snapshot beside the id and no foreign
    key, so this delete neither raises nor blanks anything. A finding still
    says who made it; the letter still names the analyst who signed the
    determination. That was the defect this docstring used to record: the
    reset failed on every install where the admin had actually used the app,
    which is every install where it matters.
    """
    from sqlalchemy import delete

    from db.models import (
        SuperAdminGrant,
        SystemAdmin,
        User,
        UserModuleRole,
        UserSession,
    )
    from db.session import SessionLocal

    with SessionLocal() as session:
        session.execute(delete(UserSession))
        session.execute(delete(SuperAdminGrant))
        session.execute(delete(SystemAdmin))
        session.execute(delete(UserModuleRole))
        session.execute(delete(User))
        session.commit()
    print(f"VIA: admin account reset (data dir: {data_dir})")
    return 0



def _running_translated() -> bool:
    """True when this process is x86_64 running under Rosetta on Apple Silicon.

    `platform.machine()` cannot answer it — it reports the process's
    architecture, which is x86_64 either way. `sysctl.proc_translated` is the
    kernel's own answer and is absent on a real Intel Mac, where the failure to
    read it is itself the answer.
    """
    try:
        out = subprocess.run(
            ["/usr/sbin/sysctl", "-n", "sysctl.proc_translated"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except Exception:  # noqa: BLE001 - absent or unreadable means not translated
        return False
    return out.stdout.strip() == "1"


def _selftest_checks(port: int) -> list[str]:
    """What a built bundle has to prove before anyone ships it.

    Runs inside the app because the app already knows its port, its session
    behaviour and which modules it mounted; a shell script guessing at those
    is how a smoke test becomes its own source of false alarms.

    Each check exists because something shipped without it:

    * **The product is mounted.** A module with no `module_entitlements` row is
      OFF, and every path that switches IRB Review on fires when a user is
      created -- so an install that already had an administrator got none.
      `/api/studies` stopped existing, fell through to the SPA static mount,
      and answered POST with 405. Migration 0036 backfills it; this is what
      would have caught it. An unauthenticated request to a MOUNTED route is
      401/403; to a route that is gone it is 405, so the status distinguishes
      "gated" from "absent".
    * **The database is real.** `healthz` already runs a query, and reaching
      here means every migration applied to a fresh database.

    Never makes a model call: those cost money, need a key, and are not what
    packaging breaks.
    """
    import urllib.error
    import urllib.request

    failures: list[str] = []
    base = f"http://127.0.0.1:{port}"

    def status_of(path: str, method: str) -> int:
        req = urllib.request.Request(f"{base}{path}", method=method)
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status
        except urllib.error.HTTPError as exc:
            return exc.code
        except Exception:  # noqa: BLE001 -- any transport failure is a failure
            return 0

    # De-identification, in the frozen bundle. The 2026-09-16 failure: the
    # build was healthy, the product was mounted, and every document died in
    # presidio because tldextract's suffix list -- a dotfile -- was never
    # collected. A review pipeline that cannot read a document is not a
    # product, and nothing before this asked.
    try:
        from deidentify.presidio_pass import deidentify_text

        result = deidentify_text("Contact jane.doe@example.edu about MRN 4471822.")
        kinds = {span.entity_type for span in result.spans}
        if "EMAIL_ADDRESS" not in kinds:
            failures.append(
                f"de-identification ran but found no EMAIL_ADDRESS in a sentence "
                f"containing one (found {sorted(kinds) or 'nothing'})"
            )
        else:
            print(f"SELFTEST de-identification ok ({len(result.spans)} spans)", flush=True)
    except Exception as exc:  # noqa: BLE001 -- any failure here is the finding
        failures.append(f"de-identification raised {type(exc).__name__}: {exc}")

    # The branding browser, in the frozen bundle, by launching it.
    #
    # A directory check is what `browser_is_installed` does and it is not
    # enough here: `ditto` preserving the executable bit, the signature the
    # next build step applies, and the entitlements that let V8 allocate
    # executable memory are all things that can be wrong while the files are
    # all present. The 2026-09-21 build shipped with no browser at all and the
    # wizard answered "needs a headless browser" on a demonstration machine.
    #
    # Local, free, about a second. Nothing is fetched and no page is loaded.
    if getattr(sys, "frozen", False):
        try:
            from branding.browser_install import (
                bundled_archive,
                ensure_browser_from_bundle,
            )
            from playwright.sync_api import sync_playwright

            archive = bundled_archive()
            if archive is None:
                failures.append(
                    "no branding browser is staged for this Playwright build — "
                    "scripts/stage_browser.sh did not run, or staged the wrong "
                    "revision"
                )
            else:
                expanded = ensure_browser_from_bundle()
                if expanded is None or not expanded.ok:
                    failures.append(
                        "the staged branding browser did not expand: "
                        f"{expanded.detail if expanded else 'nothing staged'}"
                    )
                elif _running_translated():
                    # An Intel bundle under Rosetta on Apple Silicon. Playwright
                    # picks its browser from the CPU MODEL, not the process
                    # architecture — `os.cpus()` reporting "Apple" is the whole
                    # test — so it asks for the arm64 build this bundle
                    # correctly does not carry. On the hardware this .dmg is
                    # for, the same code asks for the x64 build and finds it.
                    #
                    # Everything that can be checked here has been: the archive
                    # is staged, it expands, and `ensure_browser_from_bundle`
                    # only reports ok when the expanded build is the one this
                    # Playwright wants. Launching is the one step that needs
                    # matching hardware, and claiming to have done it would be
                    # a lie in the release log.
                    print(
                        f"SELFTEST branding browser staged and expanded "
                        f"({archive.stem}); launch not attempted — an Intel "
                        "build cannot run its browser on Apple Silicon",
                        flush=True,
                    )
                else:
                    with sync_playwright() as pw:
                        pw.chromium.launch().close()
                    print(
                        f"SELFTEST branding browser ok ({archive.stem})", flush=True
                    )
        except Exception as exc:  # noqa: BLE001 -- any failure here is the finding
            failures.append(
                f"the bundled branding browser did not launch: "
                f"{type(exc).__name__}: {exc}"
            )

    code = status_of("/api/studies", "POST")
    if code == 405:
        failures.append(
            "IRB Review is not mounted: POST /api/studies -> 405, so the route "
            "does not exist and the static mount answered instead"
        )
    elif code not in (401, 403):
        failures.append(f"POST /api/studies -> {code} (expected 401 or 403)")
    else:
        print(f"SELFTEST irb_review mounted (POST /api/studies -> {code})", flush=True)

    return failures


def main() -> int:
    configure_environment()
    run_migrations()

    if "--reset-admin" in sys.argv[1:]:
        from desktop import config_store as _config_store

        return _reset_admin(_config_store.data_dir())

    # Apply any admin-edited environment flags (Admin -> Environment tab)
    # stored in the encrypted app_settings table, now that migrations have
    # created it. Runs after configure_environment()'s desktop defaults so
    # an explicit admin choice wins on every subsequent launch.
    from settings.environment import apply_environment_overrides_to_env

    apply_environment_overrides_to_env()

    if os.environ.get("IRB_SELFTEST"):
        # Entitle the baseline module BEFORE the app is constructed, because
        # `_mount_active_modules` runs at construction and an unentitled module
        # is not mounted at all.
        #
        # A brand-new database legitimately has no entitlement -- absence of a
        # row means OFF, and first run switches IRB Review on when the first
        # administrator is minted. A smoke test starts from an empty data
        # directory, so without this it would assert the product is missing on
        # every build and be right every time.
        #
        # What it is here to check is the other thing: that an ENTITLED module
        # actually mounts in a frozen bundle. That is the failure which shipped
        # on 2026-09-13 and answered POST /api/studies with 405.
        from modules.activation import ensure_first_run_entitlement

        ensure_first_run_entitlement("selftest")

    port = _free_port()
    server = _start_server(port)
    if not _wait_for_health(port):
        print("VIA: server failed to start", file=sys.stderr)
        return 1

    # Headless self-test (CI / packaging smoke): prove the frozen app boots +
    # migrates + serves, without opening the GUI window.
    if os.environ.get("IRB_SELFTEST"):
        failures = _selftest_checks(port)
        for line in failures:
            print(f"SELFTEST FAIL: {line}", flush=True)
        if not failures:
            print(f"SELFTEST OK: server healthy on :{port}", flush=True)
        server.should_exit = True
        return 1 if failures else 0

    import webview

    from desktop import config_store  # noqa: F401 — kept for side-effect parity

    # Must precede the blocking start() call below: downloads are refused —
    # silently — until this is set. See configure_webview's docstring for
    # what breaks without it.
    configure_webview(webview)

    # Always enter through /setup — it is the single auth gate. It routes to the
    # create-admin, sign-in, or connect-LLM step as needed and redirects to the
    # SPA ("/") only once an admin exists, a session is live, and an LLM (or
    # offline) is configured. Landing straight on "/" when the session had lapsed
    # left the user on a 401'd SPA with no way to sign back in.
    window = webview.create_window(
        APP_NAME,
        f"http://127.0.0.1:{port}/setup",
        width=1440,
        height=920,
        min_size=(1024, 720),
    )

    def _inject_nav() -> None:
        # The WKWebView has no browser chrome, so inject a floating Back
        # control that drives the SPA's history. It lives on <body> (outside
        # React's root) so it survives client-side route changes, and hides
        # itself when there's nowhere to go back to.
        try:
            window.evaluate_js(_NAV_JS)
        except Exception:
            pass

    window.events.loaded += _inject_nav
    webview.start()  # blocks on the main thread until the window closes

    server.should_exit = True
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
