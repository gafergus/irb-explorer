"""Who a person is *in a module*, who runs the whole install, and who is
temporarily a vendor.

Role used to be a property of a person (`users.role`). At an institution that
buys two products it is not: an analyst on IRB Review has no business in
Consent unless someone granted it.

Three tiers live here, and only the first is module-scoped:

- **module role** (`user_module_roles`) — admin or analyst, in ONE module.
- **system admin** (`system_admins`) — the whole install, every privilege,
  waterfalling down through every module gate. Granted, never derived:
  holding `irb_review:admin` AND `consent:admin` is still not this. That
  sentence is the product owner's (2026-09-04) and is the property the
  tier exists to make true — `is_install_admin` used to mean "admin of any
  module", which made administering one product a way to administer the
  install, and three privilege escalations arrived through it.
- **vendor super-admin** (`super_admin_grants`) — a SEPARATE axis, not a
  higher rung: time-limited, install setup and diagnostics, never subject
  data. It is not implied by the system tier and does not imply it.
"""

from __future__ import annotations

from enum import StrEnum


class Module(StrEnum):
    """An identifier, not an entitlement.

    Whether a module is installed and switched on is `module_entitlements`'
    question. This enum only says which module a role is scoped to — a role
    may be granted for a module that is not currently enabled, and simply does
    nothing until it is.
    """

    IRB_REVIEW = "irb_review"
    CONSENT = "consent"


class ModuleRole(StrEnum):
    """Two values, on purpose.

    Super-admin is absent because it is not module-scoped: it is install-wide
    and expires. Modelling it here would make permanent vendor access
    representable, and a schema that cannot express "forever" is a stronger
    guarantee than a convention that discourages it.
    """

    ADMIN = "admin"
    ANALYST = "analyst"


from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from attribution import actor_display_name
from audit.log import record_event
from db.models import AuditEvent, SuperAdminGrant, SystemAdmin, UserModuleRole
from db.session import SessionLocal


#: The 409's `detail` text, `.format(module=...)`-ready. Pulled out to a
#: named constant — rather than left inline in the `raise` below — because
#: it is no longer only an exception message: `src/api/admin/users.py`
#: relays it verbatim into the HTTP response body, and
#: `frontend/src/pages/admin/UsersPanel.tsx` shows it verbatim to the admin
#: who tripped the lockout guard. A wording change made only at the `raise`
#: site would drift from what `tests/auth/test_module_role_api.py` pins
#: without this being the one place both agree to change.
LAST_ADMIN_DETAIL = "{module} would be left with no administrator."


#: The 409's `detail` for the system tier's version of the same refusal.
#: Named for `LAST_ADMIN_DETAIL`'s reason: `api/admin/system_admins.py` relays
#: it verbatim into the HTTP body and a screen shows it verbatim to whoever
#: tripped it.
LAST_SYSTEM_ADMIN_DETAIL = (
    "The install would be left with no system administrator."
)


class LastAdminError(Exception):
    """Raised when a change would leave a module with no administrator.

    Enforced HERE — inside `grant_module_role` and `revoke_module_role` —
    rather than only at the API layer, because `grant_module_role` has a
    second caller a route-level guard cannot see at all:
    `api.auth._provision_from_identity` calls it on every federated login
    with whatever `map_groups` says the directory claims mean. A group
    reassignment in the institution's IdP is therefore a second way to
    demote someone, and if the invariant lived only in
    `api/admin/users.py` that second door would walk straight past it — an
    institution could lock itself out of its own install by editing a
    directory group, with nobody at a keyboard to refuse it.

    The safer default, both here and at every call site: refuse the change,
    leave the row as it was, and audit the refusal
    (`auth.module_role_lockout_refused`) so the refusal itself is visible —
    once per standing misconfiguration for the `idp` source, every time for a
    source with a person behind it. See `_refusal_is_news`.
    An interactive caller (the admin API) turns this into a 409; the `idp`
    login path catches it, logs a warning, and carries on with the rest of
    sign-in — a directory edit must not fail someone's login, only fail to
    demote them.
    """


class LastSystemAdminError(LastAdminError):
    """Raised when a change would leave the install with no system administrator.

    A subclass rather than a sibling so that every `except LastAdminError`
    already written — `api/admin/users.py`'s 409 mapping, and the `idp` login
    path that swallows a demotion refusal rather than failing a sign-in —
    keeps working if a system-admin change ever reaches one of them. It is a
    distinct class so a caller that must tell the two apart still can.

    **Recovery when every system admin is gone is deliberately outside the
    product.** This guard means the last one cannot be removed through any
    endpoint, including by themselves. If the rows are lost anyway — a
    restored database, a hand-run DELETE — the way back in is **direct
    database access**, and today it is the only one. There is no self-service
    escalation, on purpose: one would be a standing path from module admin to
    system admin, which is the exact escalation this tier exists to close.

    **The vendor tier is NOT a second way back in, whatever its name
    suggests.** This paragraph used to name it as one. It is not:
    `require_super_admin` (`auth/dependency.py`) gates no route in the
    product, so a live `super_admin_grants` row buys its holder no access to
    anything and could not restore a lost system administrator. Nor is the
    grant reachable in that state — `api/admin/vendor.py` is itself gated on
    `require_system_admin`, so an install with no system administrator cannot
    issue one. Naming a recovery path that cannot execute is worse than
    naming none: it is the sentence an operator reads at the moment they most
    need it to be true.
    """


def _lock_system_admin_rows(session: Session) -> None:
    """Serialize concurrent system-admin-count decisions.

    `_lock_module_admin_rows`, one table over and with no module to scope to;
    see that function for why an unlocked `SELECT count(...)` does not close
    the window where two revocations each see the other's row and both
    succeed.
    """
    dialect = session.get_bind().dialect.name
    if dialect == "sqlite":
        session.execute(
            # No-op write: takes SQLite's whole-database write lock.
            update(SystemAdmin).values(granted_at=SystemAdmin.granted_at)
        )
    else:
        session.execute(select(SystemAdmin.id).with_for_update())


def _other_system_admins(session: Session, *, exclude_user_id: str) -> int:
    """How many system admins the install has, not counting `exclude_user_id`.

    Only as good as the lock taken ahead of it — same rule as
    `_other_admins`: sound unlocked when the answer is used to REFUSE, which
    writes nothing, and locked before it is used to ALLOW.
    """
    return session.scalar(
        select(func.count())
        .select_from(SystemAdmin)
        .where(SystemAdmin.user_id != exclude_user_id)
    )


def _refuse_if_last_system_admin(
    session: Session, *, user_id: str, actor_id: str | None, source: str
) -> None:
    """Raise `LastSystemAdminError`, having audited the refusal, if removing
    `user_id` would leave the install with nobody who can administer it.

    Same shape and same lock ordering as `_refuse_if_last_admin`: refuse on
    an unlocked count (fail-closed — the worst case is refusing a removal
    that a moment later would have been legal, which changes nothing), allow
    only after taking the lock and re-counting behind it.

    No `_refusal_is_news` deduplication here, unlike the module guard. That
    exists because `apply_group_map` re-derives module roles from a directory
    on every request, so one bad map entry writes a refusal per request. The
    system tier has no automatic source: only an existing system admin can
    change it, so every refusal has a person behind it and every one is worth
    a row.
    """
    if _other_system_admins(session, exclude_user_id=user_id) > 0:
        _lock_system_admin_rows(session)
        if _other_system_admins(session, exclude_user_id=user_id) > 0:
            return
    record_event(
        event_type=SYSTEM_ADMIN_LOCKOUT_REFUSED_EVENT,
        user_id=user_id,
        user_id_fk=actor_id,
        payload={"source": source, "attempted": "revoke"},
        session=session,
    )
    raise LastSystemAdminError(LAST_SYSTEM_ADMIN_DETAIL)


def grant_system_admin(
    user_id: str,
    *,
    session: Session,
    granted_by: str | None = None,
    source: str = "admin",
) -> SystemAdmin:
    """Make this person an administrator of the whole install.

    Takes the caller's session for `grant_module_role`'s reason: first-run
    setup calls this mid-transaction, while the `users` row it points at is
    still uncommitted, and a grant that committed while that row rolled back
    would point at nobody.

    **Silent when nothing changed**, again like `grant_module_role`: a
    re-grant returns the existing row and writes no event, so `granted_by`
    and `granted_at` keep naming the change that actually happened rather
    than the last time somebody re-asserted it.

    `granted_by` is None only for the three first-run paths (`setup`,
    `bootstrap`, and the desktop's local admin): system admin #1 has nobody
    above them. Every other grant names its granter, because
    `auth.system_admin_granted` is the answer to "who decided this person
    runs the install".
    """
    existing = session.scalar(
        select(SystemAdmin).where(SystemAdmin.user_id == user_id)
    )
    if existing is not None:
        return existing

    row = SystemAdmin(
        user_id=user_id,
        granted_by=granted_by,
        granted_by_name=actor_display_name(session, granted_by),
    )
    session.add(row)
    session.flush()
    record_event(
        event_type="auth.system_admin_granted",
        user_id=user_id,
        user_id_fk=granted_by,
        payload={"source": source, "granted_by": granted_by},
        session=session,
    )
    return row


def revoke_system_admin(
    user_id: str,
    *,
    session: Session,
    revoked_by: str | None = None,
    source: str = "admin",
) -> None:
    """Take the install-wide tier away. Module roles are untouched.

    Raises `LookupError` if this person is not a system admin, or
    `LastSystemAdminError` — changing nothing — if they are the last one.
    That guard applies to everyone, including the caller removing themselves:
    an install whose last system admin resigns has no in-product way back
    (see `LastSystemAdminError`), so the refusal is the feature.

    The row is deleted rather than flagged, for `revoke_module_role`'s
    reason: the row IS the privilege, and a revocation that leaves it behind
    is not one. `revoked_by` rides both `user_id_fk` (a real FK) and the
    payload, because deleting the row deletes the only other place a
    revocation's actor could have been read from.
    """
    _lock_system_admin_rows(session)
    row = session.scalar(select(SystemAdmin).where(SystemAdmin.user_id == user_id))
    if row is None:
        raise LookupError("Not a system administrator")

    _refuse_if_last_system_admin(
        session, user_id=user_id, actor_id=revoked_by, source=source
    )

    session.delete(row)
    session.flush()
    record_event(
        event_type="auth.system_admin_revoked",
        user_id=user_id,
        user_id_fk=revoked_by,
        payload={"source": source, "revoked_by": revoked_by},
        session=session,
    )


def system_admin_ids(*, session: Session | None = None) -> set[str]:
    """Every `users.id` holding the system tier. Used by the Users screen to
    show who runs the install, and by `bootstrap` to ask whether anyone does."""
    if session is not None:
        return set(session.scalars(select(SystemAdmin.user_id)).all())
    with SessionLocal() as s:
        return set(s.scalars(select(SystemAdmin.user_id)).all())


def is_system_admin(user_id: str, *, session: Session | None = None) -> bool:
    """Whether this person administers the whole install.

    Queried per request (via `to_auth_user`) rather than carried in a token,
    for `active_grant`'s reason: a revocation has to take effect on the next
    request, not at next login.

    **Holding `irb_review:admin` AND `consent:admin` does not make this
    True.** That is the whole point of the table: the tier is granted, never
    derived, so no amount of module administration adds up to it.
    """
    if session is not None:
        return (
            session.scalar(
                select(SystemAdmin.id).where(SystemAdmin.user_id == user_id)
            )
            is not None
        )
    with SessionLocal() as s:
        return (
            s.scalar(select(SystemAdmin.id).where(SystemAdmin.user_id == user_id))
            is not None
        )


def _lock_module_admin_rows(session: Session, module: Module) -> None:
    """Serialize concurrent admin-count decisions for one module.

    Mirrors `audit.chain.lock_head`, for the same reason: two callers can
    each run the "how many OTHER admins does this module have" count before
    either of them WRITEs, both see the same (stale) answer, and both
    proceed — which is exactly how two admins of one module revoking each
    other at the same moment can both succeed and leave zero. `SELECT
    count(...)` with no lock behind it does not close that window; taking
    the lock has to happen before the count is read, not after.

    SQLite has no row-level locking, so the fix is `lock_head`'s trick: issue
    a write FIRST so the transaction takes SQLite's single whole-database
    write lock before the count below runs. `db/session.py` runs WAL +
    `busy_timeout`, so a concurrent racer blocks on that write until this
    transaction commits (or rolls back) rather than reading a torn state.
    Postgres uses `SELECT ... FOR UPDATE` on the module's admin rows — the
    direct row-level equivalent, without serializing the whole database.
    """
    dialect = session.get_bind().dialect.name
    if dialect == "sqlite":
        session.execute(
            update(UserModuleRole)
            .where(UserModuleRole.module == module.value)
            .values(module=module.value)  # no-op write: takes the write lock
        )
    else:
        session.execute(
            select(UserModuleRole.id)
            .where(UserModuleRole.module == module.value)
            .where(UserModuleRole.role == ModuleRole.ADMIN.value)
            .with_for_update()
        )


def _other_admins(session: Session, *, module: Module, exclude_user_id: str) -> int:
    """How many admins `module` has, not counting `exclude_user_id`.

    This count is only as good as the lock taken ahead of it, so any caller
    about to WRITE on the strength of it must call `_lock_module_admin_rows`
    first and re-read. Reading it unlocked is sound in exactly one direction —
    deciding to REFUSE, which writes nothing and cannot lock anyone out — and
    `_refuse_if_last_admin` uses it that way to keep the write lock off a
    per-request path.
    """
    return session.scalar(
        select(func.count())
        .select_from(UserModuleRole)
        .where(UserModuleRole.module == module.value)
        .where(UserModuleRole.role == ModuleRole.ADMIN.value)
        .where(UserModuleRole.user_id != exclude_user_id)
    )


#: The refusal event's type. Named because three things now agree on it: the
#: writer below, the "is this news" reader above it, and `audit/redact.py`'s
#: note on `revoked_by`.
LOCKOUT_REFUSED_EVENT = "auth.module_role_lockout_refused"

#: The system tier's equivalent. Separate event type, not a `scope` field on
#: the module one: a reviewer filtering the trail for "who tried to remove the
#: last administrator of this install" should not have to know that a null
#: module means the install.
SYSTEM_ADMIN_LOCKOUT_REFUSED_EVENT = "auth.system_admin_lockout_refused"

#: Sources with nobody at a keyboard behind them, whose refusals therefore
#: repeat by themselves. Only `idp`: `apply_group_map` is re-evaluated on
#: every bearer request (not once per callback login, as it was before
#: 2026-09-04), so a directory that says "analyst" about a module's last
#: administrator produces a refusal on every single request that person
#: makes. `admin`, `setup` and `bootstrap` all have a person behind them and
#: are never deduplicated — an admin who tries twice was refused twice, and a
#: security reviewer wants to see both attempts.
_AUTOMATIC_SOURCES = frozenset({"idp"})

#: How many of a person's recent `auth.module_role_*` events to look back
#: through for the latest one concerning ONE module. A single call to
#: `apply_group_map` can emit one event per module in the map, so a
#: fixed-module scan has to see past the other modules' events in the same
#: request; `Module` has two members, so 8 is several requests' worth of
#: headroom rather than a guess.
_ROLE_EVENT_LOOKBACK = 8


def _latest_role_event(
    session: Session, *, user_id: str, module: Module
) -> tuple[str, dict] | None:
    """`(event_type, payload)` of the most recent `auth.module_role_*` event
    about `user_id` in `module`, or None.

    Ordered by `seq` — the hash chain's total order — rather than by
    `timestamp`, which can tie between two events written in the same
    request.
    """
    rows = session.scalars(
        select(AuditEvent)
        .where(AuditEvent.event_type.like("auth.module_role_%"))
        .where(AuditEvent.user_id == user_id)
        .order_by(AuditEvent.seq.desc())
        .limit(_ROLE_EVENT_LOOKBACK)
    ).all()
    for row in rows:
        payload = row.payload or {}
        if payload.get("module") == module.value:
            return row.event_type, payload
    return None


def _refusal_is_news(
    session: Session,
    *,
    user_id: str,
    module: Module,
    current_role: str,
    attempted: str,
    source: str,
) -> bool:
    """Whether this refusal is worth an `audit_events` row.

    Always, for a source with a person behind it — see `_AUTOMATIC_SOURCES`.

    For `idp`, only when the identical refusal is not already the standing
    state: if the most recent role event about this person and module IS this
    same refusal, nothing has changed since it was recorded and a second row
    says nothing a reader did not already know. Without this, one wrong
    `group_map` entry writes a row on every request that user makes, forever
    — unbounded audit growth, and every one of those rows contends on the
    single `audit_chain_head` row that gives the chain its total order.

    Deliberately *not* perfect: a map that is fixed and later broken the same
    way again is suppressed, because repairing it produces no event of its own
    (`grant_module_role` is silent when the role already matches). The trade
    is a knowingly-lost duplicate against a per-request write, and the
    condition that matters is discoverable anyway — the role row and the group
    map disagree, and both are readable. Any real change in between (a grant,
    a change, a revoke, or a refusal of a different shape) makes the next
    refusal news again, which is why this scans all `auth.module_role_*`
    events and not only prior refusals.
    """
    if source not in _AUTOMATIC_SOURCES:
        return True
    latest = _latest_role_event(session, user_id=user_id, module=module)
    if latest is None:
        return True
    event_type, payload = latest
    return not (
        event_type == LOCKOUT_REFUSED_EVENT
        and payload.get("source") == source
        and payload.get("attempted") == attempted
        and payload.get("role") == current_role
    )


def _refuse_if_last_admin(
    session: Session,
    *,
    user_id: str,
    module: Module,
    current_role: str,
    attempted: str,
    actor_id: str | None,
    source: str,
) -> None:
    """Raise `LastAdminError` (having audited the refusal, if it is news) if
    taking `current_role` away from `user_id` would leave `module` with no
    administrator. A no-op unless `current_role` is ADMIN.

    **The lock is taken only on the path that WRITES.** An unlocked count runs
    first, and the lock is acquired only if that count says a demotion would
    be legal — the branch that then proceeds to change a row. Refusing on a
    possibly-stale count is fail-closed: the worst it can do is refuse a
    demotion that a moment later would have been allowed, which changes
    nothing and locks nobody out. *Allowing* on a stale count is the unsafe
    direction, and allowing still happens only after `_lock_module_admin_rows`
    and a re-count behind it — so `tests/auth/test_lockout_concurrency.py`'s
    two races are decided exactly as before.

    That ordering matters because this function is now on a per-request path:
    on SQLite `_lock_module_admin_rows` takes the single whole-database write
    lock, and taking it on every request a misconfigured user makes would
    serialize the whole install behind one bad `group_map` entry.
    """
    if current_role != ModuleRole.ADMIN.value:
        return
    if _other_admins(session, module=module, exclude_user_id=user_id) > 0:
        _lock_module_admin_rows(session, module)
        if _other_admins(session, module=module, exclude_user_id=user_id) > 0:
            return
    if _refusal_is_news(
        session,
        user_id=user_id,
        module=module,
        current_role=current_role,
        attempted=attempted,
        source=source,
    ):
        record_event(
            event_type=LOCKOUT_REFUSED_EVENT,
            user_id=user_id,
            user_id_fk=actor_id,
            payload={
                "module": module.value,
                "role": current_role,
                "source": source,
                "attempted": attempted,
            },
            session=session,
        )
    raise LastAdminError(LAST_ADMIN_DETAIL.format(module=module.value))


def grant_module_role(
    user_id: str,
    module: Module,
    role: ModuleRole,
    *,
    session: Session,
    granted_by: str | None = None,
    source: str = "admin",
) -> UserModuleRole:
    """Give (or change) this person's role in one module.

    Takes the caller's session rather than opening its own: the callers are
    mid-transaction creating or signing in the user the grant is for, and a
    grant that committed while the user row rolled back would be a row
    pointing at nobody.

    Upserts rather than inserts because `uq_user_module` allows exactly one
    role per person per module — re-granting is how a role is *changed*, and
    that is the whole point of there being no precedence rule.

    Two things this function is careful about, both because a federated login
    now calls it on every sign-in with whatever the claims say:

    **It is silent when nothing changed.** Re-granting the role someone
    already holds writes no audit event and does not touch `granted_by` or
    `granted_at`. Otherwise every login would rewrite the row and bury the
    real change — who granted admin, and when — under a stream of identical
    events. A person's attribution survives their own logins.

    **It says so when something did change.** A new role records
    `auth.module_role_granted`; a changed one records
    `auth.module_role_changed` carrying the role it replaced. `source` is the
    provenance: "idp" means the claims decided it and no person did, which is
    why `granted_by` is null in that case rather than misleadingly blank.

    **Raises `LastAdminError`, changing nothing, if this would leave
    `module` with no administrator** — see the exception's docstring for why
    that has to be enforced here rather than only where a route can catch
    it. A caller re-granting the role someone already holds never reaches
    this check: the early return just below is unconditional, and a no-op
    cannot be a demotion.
    """
    row = session.scalar(
        select(UserModuleRole)
        .where(UserModuleRole.user_id == user_id)
        .where(UserModuleRole.module == module.value)
    )
    if row is not None and row.role == role.value:
        return row
    previous = row.role if row is not None else None

    if previous is not None and role != ModuleRole.ADMIN:
        _refuse_if_last_admin(
            session,
            user_id=user_id,
            module=module,
            current_role=previous,
            attempted="grant",
            actor_id=granted_by,
            source=source,
        )

    if row is None:
        row = UserModuleRole(user_id=user_id, module=module.value, role=role.value)
        session.add(row)
    else:
        row.role = role.value
    row.granted_by = granted_by
    row.granted_by_name = actor_display_name(session, granted_by)
    row.granted_at = datetime.utcnow()
    session.flush()

    record_event(
        event_type=(
            "auth.module_role_granted"
            if previous is None
            else "auth.module_role_changed"
        ),
        user_id=user_id,
        # The TARGET rides `user_id`; the ACTOR rides `user_id_fk`, the same
        # split `revoke_module_role` uses. Null when `source` is "idp": the
        # claims decided it and no person did, which is what `granted_by`
        # already records on the row.
        user_id_fk=granted_by,
        payload={
            "module": module.value,
            "role": role.value,
            "previous_role": previous,
            "source": source,
        },
        session=session,
    )
    return row


def revoke_module_role(
    user_id: str,
    module: Module,
    *,
    session: Session,
    revoked_by: str | None = None,
    source: str = "admin",
) -> None:
    """Take a person's role in one module away, for real.

    The row IS the access, and this is the ONE place that deletes it — the
    same reason `grant_module_role` is the one place that writes it. Raises
    `LookupError` if `user_id` holds no role in `module` (nothing to
    revoke), or `LastAdminError`, changing nothing, if removing it would
    leave the module with no administrator — the same check
    `grant_module_role` runs on a demotion, via the same
    `_refuse_if_last_admin`, so a delete and a demote-by-grant cannot
    disagree about what "last admin" means.

    `revoked_by` rides two places on the successful event: `user_id_fk` (the
    real `users.id` FK `AuditFilter.user` already OR-matches against) and
    the payload's `revoked_by` key (classified PII in `audit/redact.py`,
    same class as `granted_to`/`target_user_id`). Both, because the row
    that used to be the only place a grant's actor survived
    (`UserModuleRole.granted_by`) is gone the instant this deletes it — an
    audit event that named only who LOST access, and not who took it away,
    left "who revoked this administrator" unanswerable from the database.
    """
    _lock_module_admin_rows(session, module)
    row = session.scalar(
        select(UserModuleRole)
        .where(UserModuleRole.user_id == user_id)
        .where(UserModuleRole.module == module.value)
    )
    if row is None:
        raise LookupError(f"No role in {module.value} to revoke")

    # Already inside the lock taken above; _refuse_if_last_admin's own lock
    # call is a harmless re-acquisition of the same SQLite write lock (or a
    # second, equally valid FOR UPDATE on Postgres), not a second decision.
    _refuse_if_last_admin(
        session,
        user_id=user_id,
        module=module,
        current_role=row.role,
        attempted="revoke",
        actor_id=revoked_by,
        source=source,
    )

    revoked_role = row.role
    session.delete(row)
    session.flush()
    record_event(
        event_type="auth.module_role_revoked",
        user_id=user_id,
        user_id_fk=revoked_by,
        payload={
            "module": module.value,
            "role": revoked_role,
            "source": source,
            "revoked_by": revoked_by,
        },
        session=session,
    )


def roles_for(user_id: str) -> dict[Module, ModuleRole]:
    """Every module role this person holds, keyed by module."""
    with SessionLocal() as s:
        rows = s.execute(
            select(UserModuleRole).where(UserModuleRole.user_id == user_id)
        ).scalars()
        return {Module(r.module): ModuleRole(r.role) for r in rows}


def active_grant(
    user_id: str, *, now: datetime | None = None
) -> SuperAdminGrant | None:
    """The live vendor grant for this person, or None.

    Deliberately queried per request rather than cached into the session:
    revocation must take effect on the next request, not at next login. A
    vendor whose access was pulled should lose it while they are still holding
    the page open.

    Returned detached (`s.expunge`) so the caller can read its columns after
    the session that loaded it has closed, without triggering a lazy-load
    against a dead connection.
    """
    moment = now or datetime.utcnow()
    with SessionLocal() as s:
        row = (
            s.execute(
                select(SuperAdminGrant)
                .where(SuperAdminGrant.user_id == user_id)
                .where(SuperAdminGrant.revoked_at.is_(None))
                .where(SuperAdminGrant.expires_at > moment)
                .order_by(SuperAdminGrant.expires_at.desc())
            )
            .scalars()
            .first()
        )
        if row is not None:
            s.expunge(row)
        return row


def is_super_admin(user_id: str, *, now: datetime | None = None) -> bool:
    return active_grant(user_id, now=now) is not None


__all__ = [
    "Module",
    "ModuleRole",
    "LastAdminError",
    "LastSystemAdminError",
    "LAST_ADMIN_DETAIL",
    "LAST_SYSTEM_ADMIN_DETAIL",
    "LOCKOUT_REFUSED_EVENT",
    "SYSTEM_ADMIN_LOCKOUT_REFUSED_EVENT",
    "grant_module_role",
    "revoke_module_role",
    "grant_system_admin",
    "revoke_system_admin",
    "system_admin_ids",
    "is_system_admin",
    "roles_for",
    "active_grant",
    "is_super_admin",
]
