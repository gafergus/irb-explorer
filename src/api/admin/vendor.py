"""Grant and revoke time-limited vendor access.

The durations are a bounded set, not a free-text field, for the same reason
`expires_at` is NOT NULL: an unbounded option is the one that gets chosen
under time pressure and never revisited.

**Who may use this is the whole design.** The gate is institution admin
(:func:`require_system_admin`, declared once on the parent router), and
super-admin is deliberately not an alternative to it — an elevation able to
renew itself has no expiry in practice, whatever the column says. So a vendor
holding live access cannot extend it; only the institution can.

**What the grant buys is deliberately narrow.** Super-admin reaches
install-wide setup and diagnostics, not submissions, findings, determinations
or letters. Vendor access to human-subjects data should be a louder and
separate decision than this one, and it is not this endpoint's to make.

**Where the record of a grant goes, and who can read it.** Every grant and
revocation here writes an `auth.superadmin_granted` / `_revoked` event, which
`audit/scope.py` scopes to `install`. Migration 0030 made that a real column,
so the system administrator who granted vendor access can read the log of
having done so — and a module admin, who could not have made the grant,
cannot. Before 0030 the whole trail was IRB Review's and this was the wrong
way round, which is what `OPEN-AUDIT-SCOPE` recorded. Noted here rather than
only in `api/admin/audit.py`, because this is where somebody first asks.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, field_validator
from sqlalchemy import select

from attribution import actor_display_name
from audit.log import record_event
from auth.dependency import AuthUser, get_current_user, require_system_admin
from db.models import SuperAdminGrant, User
from db.session import SessionLocal

router = APIRouter(
    prefix="/vendor",
    dependencies=[Depends(require_system_admin())],
)

#: The only lengths a grant may have. Not a number of hours the caller
#: supplies: "how long" is then an argument every time, and the argument is
#: always won by whoever is in a hurry.
_DURATIONS: dict[str, timedelta] = {
    "1h": timedelta(hours=1),
    "8h": timedelta(hours=8),
    "7d": timedelta(days=7),
}

Duration = Literal["1h", "8h", "7d"]


class GrantRequest(BaseModel):
    user_id: str
    reason: str
    duration: Duration

    @field_validator("reason")
    @classmethod
    def _reason_must_say_something(cls, value: str) -> str:
        """Non-empty means non-empty after stripping.

        A `min_length=1` alone accepts a single space, and " " in the audit
        trail is indistinguishable from no reason at all — which is the exact
        thing a reviewer is looking for.
        """
        stripped = value.strip()
        if not stripped:
            raise ValueError("a reason is required")
        return stripped


class GrantResponse(BaseModel):
    id: str
    user_id: str
    #: The `users.id` of whoever ran POST /grant. Was on the ORM row
    #: (`SuperAdminGrant.granted_by`, NOT NULL) but missing here — an
    #: oversight the frontend's elevation banner surfaced (design.md §6: "a
    #: banner on every page while elevated, naming who granted it"; a caller
    #: cannot name what this endpoint never sent). The frontend resolves it
    #: to an email against the users list it already fetches
    #: (`GET /api/admin/users`) rather than this endpoint joining one in.
    granted_by: str
    #: The granter's name as it was at the moment of the grant (the
    #: attribution snapshot on the row). The banner should prefer this: the
    #: users-list join answers nothing once that account is deleted, and a
    #: grant's whole purpose is to be answerable for afterwards.
    granted_by_name: str | None = None
    reason: str
    granted_at: datetime
    expires_at: datetime
    revoked_at: datetime | None = None
    active: bool


def _to_response(row: SuperAdminGrant, *, now: datetime) -> GrantResponse:
    return GrantResponse(
        id=row.id,
        user_id=row.user_id,
        granted_by=row.granted_by,
        granted_by_name=row.granted_by_name,
        reason=row.reason,
        granted_at=row.granted_at,
        expires_at=row.expires_at,
        revoked_at=row.revoked_at,
        active=row.revoked_at is None and row.expires_at > now,
    )


@router.post(
    "/grant", status_code=status.HTTP_201_CREATED, response_model=GrantResponse
)
def grant_vendor_access(
    body: GrantRequest,
    current_user: Annotated[AuthUser, Depends(get_current_user)],
) -> GrantResponse:
    """Create the row that IS the privilege. No boolean to drift from it."""
    now = datetime.utcnow()
    with SessionLocal() as session:
        if session.get(User, body.user_id) is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="No such user"
            )
        row = SuperAdminGrant(
            user_id=body.user_id,
            granted_by=current_user.id,
            granted_by_name=actor_display_name(session, current_user.id),
            reason=body.reason,
            granted_at=now,
            expires_at=now + _DURATIONS[body.duration],
        )
        session.add(row)
        session.flush()
        response = _to_response(row, now=now)
        # In the same transaction as the grant: an elevation that committed
        # without its audit event would be exactly the silent one.
        record_event(
            event_type="auth.superadmin_granted",
            user_id=current_user.id,
            user_id_fk=current_user.id,
            payload={
                "grant_id": row.id,
                "granted_to": body.user_id,
                "reason": body.reason,
                "duration": body.duration,
            },
            session=session,
        )
        session.commit()
    return response


@router.post("/revoke/{grant_id}", response_model=GrantResponse)
def revoke_vendor_access(
    grant_id: str,
    current_user: Annotated[AuthUser, Depends(get_current_user)],
) -> GrantResponse:
    """Take it back now, not at the vendor's next login.

    `active_grant` is queried per request rather than cached into the session,
    so this takes effect on the vendor's very next call — including one made
    from a page they already have open.

    Idempotent: revoking an already-revoked grant returns the same 200 and
    the same (unchanged) `revoked_at`, and writes no second audit event. The
    row is the only place `revoked_at` is set, so re-checking it here is
    what keeps a retried or double-clicked revoke from minting a duplicate
    `auth.superadmin_revoked` entry describing one revocation as two.
    """
    now = datetime.utcnow()
    with SessionLocal() as session:
        row = session.get(SuperAdminGrant, grant_id)
        if row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="No such grant"
            )
        # Revoked, never deleted: the audit trail keeps the fact that vendor
        # access once existed, which is the question an auditor will ask.
        already_revoked = row.revoked_at is not None
        if not already_revoked:
            row.revoked_at = now
        response = _to_response(row, now=now)
        if not already_revoked:
            record_event(
                event_type="auth.superadmin_revoked",
                user_id=current_user.id,
                user_id_fk=current_user.id,
                payload={"grant_id": row.id, "granted_to": row.user_id},
                session=session,
            )
        session.commit()
    return response


@router.get("/grants", response_model=list[GrantResponse])
def list_vendor_grants() -> list[GrantResponse]:
    """Every grant ever made, live or not.

    Expired and revoked rows stay in the list on purpose: "who has vendor
    access" and "who has had it" are both questions an institution asks, and
    only the second one survives the grant expiring.
    """
    now = datetime.utcnow()
    with SessionLocal() as session:
        rows = session.scalars(
            select(SuperAdminGrant).order_by(SuperAdminGrant.granted_at.desc())
        ).all()
        return [_to_response(r, now=now) for r in rows]
