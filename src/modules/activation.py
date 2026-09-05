"""Switching a module on and off. The order is the design.

**Code present → migrations applied → entitlement flipped.** Nothing that can
fail happens after the flip, so "enabled" always means "ready" and a failure
always means "off". That ordering is the whole answer to the objection that two
alembic chains can leave one database half-migrated: they can, and
`modules/migrate.py` says exactly how much is guaranteed when they do — but the
half-migrated state is never a state the application *runs* in, because the
switch that makes the app read those tables is thrown last.

**Nothing here drops a table.** Deactivating unmounts routers; uninstalling
removes code. Neither touches schema, which is the same rule documents live
under: data a determination relied on keeps its evidence. Retention governs how
long anything is kept — deactivation is not retention, and
`tests/modules/test_structural_rails.py` asserts this file contains no drop at
all rather than trusting the reading.

**The audit events live here, not in `entitlement.py`.** `set_enabled` writes
the row and says nothing, deliberately: an event written there would claim a
module went live at the moment a boolean changed, which is only true once the
schema behind it exists. Here it is true.
"""

from __future__ import annotations

import shutil

from audit.log import record_event
from auth.roles import Module
from modules.entitlement import current_version, entitlement_recorded, set_enabled
from modules.migrate import upgrade_module
from modules.registry import discover, installed_root

#: The one module a brand-new install is switched on with.
#:
#: Not "every module in the enum": Consent is the module nobody has bought
#: until somebody does, and seeding it would make the entitlement table
#: describe a sale that never happened. IRB Review is the product the install
#: exists to run — see :func:`ensure_first_run_entitlement`.
BASELINE_MODULE = Module.IRB_REVIEW


def activate(module: Module, *, actor_id: str, version: str | None = None) -> None:
    """Bring ``module``'s schema up to date, then switch it on.

    Raises `ValueError` if no code is installed for the module, or if
    ``version`` is older than what is already recorded. Re-raises whatever the
    migration raised, after recording it — a caller that cannot activate needs
    to know, and the trail needs to say why the module is still off.
    """
    descriptor = discover().get(module)
    if descriptor is None:
        raise ValueError(f"{module.value}: no code is installed for this module")

    installed = current_version(module)
    if version and installed and _is_older(version, installed):
        raise ValueError(
            f"{module.value}: refusing to install {version} over {installed} — "
            "downgrading a module's schema is how data disappears"
        )

    try:
        upgrade_module(descriptor)
    except Exception as exc:  # noqa: BLE001 — recorded, then re-raised
        record_event(
            event_type="module.migration_failed",
            user_id=actor_id,
            user_id_fk=actor_id,
            # `error`, not `detail`: this is raw exception text, and `detail`
            # is classified in redact.py as a FIXED message. `error` is
            # classified as unvouchable prose and dropped from redacted
            # exports, which is what an alembic traceback is.
            payload={"module": module.value, "error": str(exc)[:500]},
        )
        raise

    set_enabled(module, enabled=True, actor_id=actor_id, version=version)
    record_event(
        event_type="module.enabled",
        user_id=actor_id,
        user_id_fk=actor_id,
        payload={"module": module.value, "version": version},
    )


def deactivate(module: Module, *, actor_id: str) -> None:
    """Switch ``module`` off. Unmounts routers; touches no schema, ever."""
    set_enabled(module, enabled=False, actor_id=actor_id)
    record_event(
        event_type="module.disabled",
        user_id=actor_id,
        user_id_fk=actor_id,
        payload={"module": module.value},
    )


def uninstall(module: Module, *, actor_id: str) -> None:
    """Switch ``module`` off and remove its installed pack.

    The tables and the version row stay, so a reinstall **resumes rather than
    restarts** — and so the data a determination relied on is still there to
    explain it.

    A *bundled* module has no pack to remove: its code ships inside the release
    and is still present, and still discoverable, afterwards. This is therefore
    a deactivate plus a no-op removal for IRB Review and Consent both. Said
    plainly rather than papered over, because "uninstalled" reading as "the code
    is gone" is the misreading that matters, and
    `test_uninstalling_a_bundled_module_cannot_remove_its_code` pins it.
    """
    deactivate(module, actor_id=actor_id)
    shutil.rmtree(installed_root() / module.value, ignore_errors=True)
    record_event(
        event_type="module.uninstalled",
        user_id=actor_id,
        user_id_fk=actor_id,
        payload={"module": module.value},
    )


def _is_older(candidate: str, installed: str) -> bool:
    """Whether ``candidate`` names an earlier release than ``installed``.

    Numeric segments only, compared as a tuple. A version with no numeric
    segments at all compares as `()` and is therefore older than anything —
    fail-closed, which is the direction a refusal should lean.
    """

    def parts(v: str) -> tuple[int, ...]:
        return tuple(int(p) for p in v.split(".") if p.isdigit())

    return parts(candidate) < parts(installed)


def ensure_first_run_entitlement(actor_id: str) -> bool:
    """Switch IRB Review on for an install that has never decided about it.

    **Why this exists at all.** Migration 0032 created `module_entitlements`
    and seeds nothing, so absence means OFF — which is right for Consent (a
    customer who did not buy it has the code and no row) and would be a dead
    application for IRB Review. `app.py` mounts what `registry.active()`
    returns, so without this a fresh install has an administrator and no
    product. The mount loop and this function are one change for that reason.

    **Called from the three paths that mint the first administrator**, none of
    which touched entitlement before: `auth.local.create_local_admin`,
    `api.auth._claim_first_admin`, and `auth.bootstrap.
    maybe_grant_bootstrap_admin` — the last through both of its own doors, the
    OIDC callback (`api.auth._provision_from_identity`) and the bearer token
    (`auth.dependency._get_or_create_user`). A fix applied to one door is not
    a fix; `tests/modules/test_first_run_entitlement.py` asserts all four.

    **Through :func:`activate`, never `entitlement.set_enabled`.**
    `set_enabled` writes no audit event by design (see `entitlement.py`), so
    calling it here would flip the commercial control with nothing in the trail
    saying an install switched a product on, or who was responsible.

    **Guarded on "has anybody ever decided", not on "is it off".** The
    bootstrap promotion can fire on an install that has run for years, and
    `is_enabled` cannot tell a fresh install from one whose administrator
    deliberately disabled the module. See `entitlement.entitlement_recorded`.

    **Called AFTER the caller's transaction commits, on purpose.** `activate`
    opens its own session, and the audit row it writes carries a real FK to
    `users.id` — an actor who has not committed yet is an actor that FK cannot
    see. Committing the administrator first also gets the ordering right if
    this fails: a person who can administer the install, and a module that is
    off, is recoverable from the Modules screen (the install-wide admin router
    belongs to no module and stays mounted with everything disabled). The
    reverse would not be.

    Returns whether it switched anything on.
    """
    if entitlement_recorded(BASELINE_MODULE):
        return False
    activate(BASELINE_MODULE, actor_id=actor_id)
    return True
