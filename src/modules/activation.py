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

from audit.log import record_event
from auth.roles import Module
from modules.entitlement import current_version, entitlement_recorded, set_enabled
from modules.migrate import upgrade_module
from modules.pack import remove_pack
from modules.registry import clear_uninstalled, discover, mark_uninstalled

#: The one module a brand-new install is switched on with.
#:
#: Not "every module in the enum": Consent is the module nobody has bought
#: until somebody does, and seeding it would make the entitlement table
#: describe a sale that never happened. IRB Review is the product the install
#: exists to run — see :func:`ensure_first_run_entitlement`.
BASELINE_MODULE = Module.IRB_REVIEW


#: The module this product was built to run, and the one an uninstall cannot
#: actually remove. Not "the bundled ones": Consent ships in the release too
#: and IS removable — see :func:`uninstall` for what the difference costs.
PERMANENT_MODULE = Module.IRB_REVIEW


class ModuleMigrationError(RuntimeError):
    """A module's own alembic chain would not apply.

    **This is a designed outcome, not a crash.** Install → migrate → entitle
    exists so that a pack whose migrations fail leaves the module OFF and the
    application serving; the operator who installed that pack is then the one
    person who can fix it, and what they need is the alembic text saying which
    revision refused. `activate` used to re-raise the migration's own exception,
    which reached the API layer as an untyped `Exception` and became a 500 — the
    one answer that says "the server broke" about the one failure the ordering
    was built to survive, and the one that makes an operator escalate instead of
    rebuilding the pack.

    Typed, so the API can answer 4xx for exactly this and let every genuine bug
    keep its 500. A `RuntimeError` subclass, so a caller that only ever wanted
    "activation did not happen" still catches it, and the message carries the
    original text verbatim rather than replacing it with a summary.
    """


def activate(module: Module, *, actor_id: str, version: str | None = None) -> None:
    """Bring ``module``'s schema up to date, then switch it on.

    Raises `ValueError` if no code is installed for the module, or if
    ``version`` is older than what is already recorded, and
    :class:`ModuleMigrationError` if the module's chain would not apply — all
    three after recording what happened, because a caller that cannot activate
    needs to know and the trail needs to say why the module is still off.

    Clears any uninstall marker FIRST, because switching a module on is the
    statement that the institution has it. For a bundled module that brings the
    code straight back; for a pack it does not, and `discover()` a line later
    reports exactly that.
    """
    clear_uninstalled(module)
    descriptor = discover().get(module)
    if descriptor is None:
        raise ValueError(f"{module.value}: no code is installed for this module")

    refuse_downgrade(module, version)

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
        # Typed, and carrying the original text rather than summarising it.
        # "A migration failed" tells an operator nothing they did not already
        # know from the module still being off; the revision id and the reason
        # are the only part they can act on, and this is the only place they
        # appear outside a server log they cannot read.
        raise ModuleMigrationError(
            f"{module.value}: its migrations would not apply — {exc}"
        ) from exc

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
    """Switch ``module`` off and take its code away. Never touches its tables.

    **Tables and the version row stay**, so a reinstall **resumes rather than
    restarts** — and so the data a determination relied on is still there to
    explain it. Retention governs how long anything is kept; uninstalling is
    not retention.

    **What "take its code away" means depends on where the code came from, and
    the difference is ours rather than the institution's.**

    - An INSTALLED pack: its directory is deleted. The code is gone.
    - A BUNDLED module: the code ships inside the release. We cannot delete it
      (the signed `.app` is read-only, and deleting release files at runtime is
      wrong everywhere else), so the removal is made real in every sense the
      institution can observe — `registry.mark_uninstalled` takes it out of
      discovery, nothing mounts, its endpoints 404, and the screen says "not
      installed".

    :data:`PERMANENT_MODULE` is the one module this is only ever the second
    case for. It is not refused: a 409 telling an administrator that the
    product they are looking at cannot be switched off is an argument, not a
    product. What they asked for — "stop running this" — is exactly what
    happens; the code being still on disk is a fact about our release
    engineering that they have no reason to be told.
    """
    deactivate(module, actor_id=actor_id)
    code_removed = remove_pack(module.value)
    mark_uninstalled(module)
    record_event(
        event_type="module.uninstalled",
        user_id=actor_id,
        user_id_fk=actor_id,
        # `code_removed` says which of the two cases above happened, which is
        # the fact an operator reading the trail later actually needs: whether
        # a reinstall means re-downloading a pack or just switching it on.
        payload={"module": module.value, "code_removed": code_removed},
    )


def refuse_downgrade(module: Module, version: str | None) -> None:
    """Raise `ValueError` if ``version`` is older than what is recorded.

    Public, and called TWICE on the install path, which is the point.
    `activate` calls it because it is the function that flips the switch; the
    install endpoint calls it BEFORE writing the pack, because by the time
    `activate` refused, older code would already be on disk beside a newer
    schema — a refusal that had already done the damage.
    """
    installed = current_version(module)
    if version and installed and _is_older(version, installed):
        raise ValueError(
            f"{module.value}: refusing to install {version} over {installed} — "
            "downgrading a module's schema is how data disappears"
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
    opens its own session, so an administrator who has not committed yet is
    invisible to it: `attribution.actor_display_name` would find no `users`
    row and snapshot no name onto the audit event, leaving the row that says
    an install switched its first product on unable to say who did.

    (This paragraph said "a real FK to `users.id`" until 2026-09-05. Migration
    0031 dropped that constraint from `audit_events.user_id_fk` — the whole
    point being that attribution outlives the account — so the row would now
    be *written*, just anonymously. The reason to commit first survived the
    constraint that used to enforce it, which is exactly why it is worth
    writing down rather than leaving to the database.)

    Committing the administrator first also gets the ordering right if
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
