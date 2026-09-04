"""Standalone macOS desktop entrypoint.

Boots the FastAPI app (uvicorn) on a private localhost port inside a
background thread, runs DB migrations against a per-user data directory, and
displays the React SPA in a native WKWebView window (pywebview).

This is the process the packaged ``.app`` launches. It runs in **local
single-user mode** (``AUTH_MODE=local`` → username/password sign-in, first
user created is always admin — see src/auth/local.py), serves the frontend
from FastAPI, and keeps all state under
``~/Library/Application Support/IRB Explorer/`` — outside any read-only bundle.

Run with ``--reset-admin`` to clear the local admin account and all sessions
(e.g. a forgotten password) so the first-run setup screen reappears.
"""

from __future__ import annotations

import os
import socket
import sys
import threading
import time
import urllib.request
from pathlib import Path

APP_NAME = "IRB Explorer"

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
    """Per-user, writable data directory (never inside the signed bundle)."""
    override = os.environ.get("IRB_DATA_DIR")
    base = Path(override) if override else (
        Path.home() / "Library" / "Application Support" / APP_NAME
    )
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
    # Docling downloads its layout models to HF_HOME on first parse; the
    # branding wizard downloads its headless browser here on first use.
    os.environ.setdefault("HF_HOME", str(data_dir / "hf-cache"))
    os.environ.setdefault("MLPACKS_DIR", str(data_dir / "ml-packs"))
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
    from alembic import command
    from alembic.config import Config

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
    return server


def _reset_admin(data_dir: Path) -> int:
    """Clear the local admin account + all sessions so /setup reappears.

    Recovery path for a forgotten desktop password: quit the app, run
    ``"IRB Explorer.app/Contents/MacOS/IRB Explorer" --reset-admin``, relaunch.

    Deletes in FK order: ``user_sessions``, then ``super_admin_grants``,
    ``system_admins`` (migration 0029) and ``user_module_roles``
    (migration 0028), then ``users``. Those three are
    load-bearing as of those migrations, not defensive — SQLite runs
    ``PRAGMA foreign_keys=ON`` (db/session.py) and neither FK to ``users.id``
    cascades, so ``delete(User)`` alone now raises ``IntegrityError`` the
    moment either table holds a row. ``user_module_roles`` always does for a
    desktop admin: ``create_local_admin`` grants ``irb_review:admin`` AND the
    system tier in the same transaction that creates the account, so this
    path was broken for every install, not an edge case.

    Explicit deletes here rather than ``ondelete="CASCADE"`` on the schema:
    this is the one call site that wipes every user unconditionally (a
    desktop reset, not a per-user delete), so saying so locally is clearer
    than teaching the two tables to cascade a user delete everywhere else —
    including a Postgres-backed institutional deploy, which never calls
    this function and would very much not want a user delete to silently
    take a role grant or a vendor elevation with it.

    **KNOWN DEFECT — recorded 2026-09-04, deliberately not fixed here.**
    This still raises ``IntegrityError`` on any install where the admin has
    actually used the app. The four deletes above cover what migration 0028
    added; they do not cover what predates it.
    ``Submission.analyst_user_id_fk``, ``Finding.analyst_user_id``,
    ``Determination.decided_by``, ``KBDocument.uploaded_by``,
    ``JurisdictionalCheck.analyst_user_id``,
    ``TriageClassification.analyst_user_id`` and ``AuditEvent.user_id_fk``
    all FK to ``users.id`` and none cascade, so ``delete(User)`` fails the
    moment the admin has dispositioned a finding or signed a determination.
    Reproduced against a copy of a real populated database.

    Not fixed because the fix is not an engineering call: it requires
    deciding what happens to a submission whose analyst is deleted — null
    the attribution, reassign it, or refuse the reset outright — and
    attribution on human-subjects review records is a product decision. Do
    **not** resolve it by adding ``ondelete="CASCADE"`` to those columns: a
    routine per-user delete on a Postgres institutional deploy would then
    silently take review attribution with it, which is far worse than a
    recovery path that refuses. See design.md §16.10.

    **The scope is wider than this function.** That same FK fan-out is why
    there is no per-user delete anywhere in the product — not in
    ``api/admin/users.py``, not in the desktop app, nowhere. This is simply
    the first caller to run into it. So the standing state of the system is:
    **a person can be demoted but never removed.** ``revoke_module_role``
    takes their access away for real (the row IS the access), and the
    ``users`` row survives, carrying their attribution on every submission
    and finding — and, because ``grant_module_role`` never mirrors into it, a
    ``users.role`` that may still read ``admin`` while conferring nothing
    (see ``auth/bootstrap.py``). Defensible for review records; an open
    question for someone who has left the institution, and the same product
    decision rather than a second one.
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
    print(f"IRB Explorer: admin account reset (data dir: {data_dir})")
    return 0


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

    port = _free_port()
    server = _start_server(port)
    if not _wait_for_health(port):
        print("IRB Explorer: server failed to start", file=sys.stderr)
        return 1

    # Headless self-test (CI / packaging smoke): prove the frozen app boots +
    # migrates + serves, without opening the GUI window.
    if os.environ.get("IRB_SELFTEST"):
        print(f"SELFTEST OK: server healthy on :{port}", flush=True)
        server.should_exit = True
        return 0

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
