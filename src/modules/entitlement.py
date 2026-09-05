"""Read and write the one row that says whether a module is switched on.

Two rules, and both are about absence:

- **No row means off.** :func:`is_enabled` never creates anything, so a module
  nobody bought cannot be switched on by the act of asking about it.
- **Nothing else is checked.** There is no licence key, no expiry and no
  phone-home. Enabling a module is a system administrator's action and that is
  the whole of the commercial control — which is why the row records who did
  it, with their name snapshotted beside their id.

Deliberately silent in the audit trail. `module.enabled` / `module.disabled`
belong to `modules/activation.py`, which flips this row *after* running the
module's migrations; an event written here would claim a module went live at
the moment a boolean changed, which is only true once the schema behind it
exists.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select

from attribution import actor_display_name
from auth.roles import Module
from db.models import ModuleEntitlement
from db.session import SessionLocal


def is_enabled(module: Module) -> bool:
    """Whether ``module`` is switched on. No row is a `False`, not a `None`."""
    with SessionLocal() as session:
        row = session.get(ModuleEntitlement, module.value)
    return bool(row and row.enabled)


def entitlement_recorded(module: Module) -> bool:
    """Whether anybody has ever decided about ``module``, either way.

    Not the same question as :func:`is_enabled`, and the difference is the
    whole of first run. "Never decided" (no row) and "decided against" (a row
    saying False) both read as OFF everywhere else in the product, and only the
    first is an install that has not been set up yet.

    The caller that needs the distinction is
    `activation.ensure_first_run_entitlement`. Its trigger — the bootstrap
    promotion — can fire on an install that ran for years (a restored database,
    a hand-run DELETE), so a guard of "is it off" would let the next person to
    sign in undo an administrator's deliberate disable. A disable leaves the
    row behind, which is what makes this answerable at all.
    """
    with SessionLocal() as session:
        return session.get(ModuleEntitlement, module.value) is not None


def enabled_modules() -> set[Module]:
    """Every module switched on right now.

    Rows naming a module this release has never heard of are skipped rather
    than raising: a database written by a newer install is data to read past,
    not a crash on the path that decides what to mount.
    """
    known = {m.value for m in Module}
    with SessionLocal() as session:
        names = session.scalars(
            select(ModuleEntitlement.module).where(ModuleEntitlement.enabled.is_(True))
        ).all()
    return {Module(name) for name in names if name in known}


def current_version(module: Module) -> str | None:
    """The version of the installed pack behind ``module``, if any.

    None for a bundled module (it never installs) and None for one nobody has
    ever enabled. Survives a disable, so a re-enable knows it is resuming.
    """
    with SessionLocal() as session:
        row = session.get(ModuleEntitlement, module.value)
    return row.version if row else None


def set_enabled(
    module: Module,
    *,
    enabled: bool,
    actor_id: str | None,
    version: str | None = None,
) -> None:
    """Switch ``module`` on or off, recording who did it.

    ``version`` is only ever written, never cleared: passing None on a
    re-enable means "unchanged", because forgetting an installed version would
    make the next activation look like a first install and re-run migrations
    that have already run. A bundled module simply never has one.

    ``enabled_by``/``enabled_at`` are stamped on the way ON only. The column
    is named for what it records; letting a disable overwrite it would leave
    the row naming somebody who did the opposite.
    """
    with SessionLocal() as session:
        row = session.get(ModuleEntitlement, module.value)
        if row is None:
            row = ModuleEntitlement(module=module.value)
            session.add(row)
        row.enabled = enabled
        if version is not None:
            row.version = version
        if enabled:
            row.enabled_by = actor_id
            row.enabled_by_name = actor_display_name(session, actor_id)
            row.enabled_at = datetime.utcnow()
        session.commit()
