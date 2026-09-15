"""A fresh install must serve the product on the first click, not the second launch.

Found 2026-09-15 by launching the built Apple Silicon bundle against an empty
data directory and walking a study through by hand. After the first
administrator was created, `GET /api/modules` advertised IRB Review -- and
`POST /api/studies` answered **405**, `GET /api/studies` 404, the queue 404.
The nav link the server itself returned led to a 404. Relaunching the same
data directory mounted 135 paths and everything worked.

The order of events is the whole bug. `_mount_active_modules` runs once, at
app construction, and mounts `registry.active()` -- present AND entitled.
`ensure_first_run_entitlement` writes the entitlement LATER, when the first
administrator is minted, from inside a request the already-constructed app is
serving. So on the launch that creates the admin, IRB Review is not mounted,
and FastAPI has no supported unmount-and-remount.

Migration 0036 fixed the same symptom for UPGRADED installs (a database with
users and studies but no entitlement row). A NEW install has neither, and hits
it on first click.

The rule: while first run is pending -- no user exists yet -- the baseline
module is treated as active. Nothing is exposed by this: every route on it
requires a session, and there is nobody to hold one. Nothing is written by
this either: the entitlement row still comes from `ensure_first_run_entitlement`
with a real actor on its audit row, exactly as before. The only change is that
the process which mints the first administrator is also the process that can
serve them.
"""

from __future__ import annotations

from db.session import SessionLocal
from modules import registry
from modules.activation import BASELINE_MODULE
from modules.entitlement import is_enabled
from modules.registry import Module


def _no_users() -> bool:
    from sqlalchemy import text

    with SessionLocal() as s:
        return s.execute(text("SELECT COUNT(*) FROM users")).scalar() == 0


def test_a_fresh_install_treats_the_baseline_module_as_active() -> None:
    """No users, no entitlement -- and IRB Review must still mount."""
    assert _no_users()
    assert not is_enabled(BASELINE_MODULE)
    assert BASELINE_MODULE in registry.active(), (
        "a fresh install must mount the product on the launch that creates "
        "its first administrator, not the launch after"
    )


def test_first_run_does_not_write_an_entitlement_by_itself() -> None:
    """Being mounted is not the same as being entitled. The row is written by
    the first-run path with a real actor, as it always was."""
    registry.active()
    assert not is_enabled(BASELINE_MODULE)


def test_a_second_module_is_not_mounted_on_first_run() -> None:
    """Only the baseline. Consent ships in the release and stays off until
    somebody buys it -- first run is not a purchase."""
    assert Module.CONSENT not in registry.active()


def test_once_a_user_exists_entitlement_decides_again(monkeypatch) -> None:
    """The exception is scoped to the window before anyone exists. After that,
    the ordinary rule -- present AND entitled -- is back in force, so an admin
    who switches IRB Review off gets what they asked for."""
    from llm_stub import seed_submission

    seed_submission([])  # creates a study, which requires... check: does it create a user?
    # Make the "has users" state explicit regardless of what seed does.
    from sqlalchemy import text

    with SessionLocal() as s:
        s.execute(
            text(
                "INSERT INTO users (id, subject_id, email, display_name, role,"
                " created_at) VALUES ('u1','local:u1','u1@x.edu','U','user',"
                " CURRENT_TIMESTAMP)"
            )
        )
        s.commit()
    assert not _no_users()
    assert BASELINE_MODULE not in registry.active(), (
        "with a user present and no entitlement, the module must not mount"
    )
