"""Admin API for the telemetry (signal) subsystem.

Two endpoints:
- POST /api/admin/signal/consent  — record data-rights consent and enable
  the consent gate. Writes ONE ``signal.consent_recorded`` audit event.
- GET  /api/admin/signal/export   — returns the content-free export bundle
  (409 unless both ``export_enabled`` AND ``data_rights_consent`` are True).

``export_enabled`` is toggled via the generic
``PUT /api/admin/settings/telemetry`` endpoint (covered by the existing
settings machinery — no redundant toggle endpoint is added here).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from audit.log import record_event
from auth.dependency import AuthUser, get_current_user, require_system_admin
from db.session import SessionLocal
from settings.models import TelemetrySettings
from settings.store import SettingsGroup, get_group, set_group
from telemetry import consent_clause
from telemetry.export import ExportBundle, build_export_bundle

router = APIRouter(
    prefix="/signal",
    dependencies=[Depends(require_system_admin())],
)


class ConsentClauseOut(BaseModel):
    """The wording an operator reads before consenting, and its provenance.

    The `requires_counsel_signoff` flag is not decoration: SME ask 8.5 asked
    for this wording and the answer was "I have no idea what these questions
    are asking me". Engineering drafted it so a pilot is not blocked, and an
    operator is entitled to know that before they agree to anything.
    """

    version: str
    text: str
    requires_counsel_signoff: bool
    signoff_note: str


@router.get("/consent/clause", response_model=ConsentClauseOut)
def get_consent_clause() -> ConsentClauseOut:
    """The current clause. The admin screen renders this, never a hardcoded copy."""
    return ConsentClauseOut(**consent_clause.clause())


class ConsentRequest(BaseModel):
    consented_by: str = Field(min_length=1)
    clause_version: str = Field(min_length=1)


class ConsentState(BaseModel):
    """Returned by POST /consent — the updated consent state, no secrets."""

    data_rights_consent: bool
    consent_recorded_by: str | None
    consent_recorded_at: datetime | None
    consent_clause_version: str | None


@router.post("/consent", response_model=ConsentState)
def post_consent(
    body: ConsentRequest,
    current_user: Annotated[AuthUser, Depends(get_current_user)],
) -> ConsentState:
    """Record data-rights consent.

    Sets ``data_rights_consent=True`` and captures who recorded it, when,
    and which clause version was accepted. Writes one ``signal.consent_recorded``
    audit event (the local audit record — identifying info is intentional here).
    """
    cfg = get_group(SettingsGroup.TELEMETRY)
    assert isinstance(cfg, TelemetrySettings)

    now = datetime.now(tz=timezone.utc)

    # Write the audit record FIRST so a storage failure cannot produce a
    # consent-without-audit-record state.
    with SessionLocal() as session:
        record_event(
            event_type="signal.consent_recorded",
            user_id=current_user.id,
            user_id_fk=current_user.id,
            payload={
                "clause_version": body.clause_version,
                "recorded_by": body.consented_by,
            },
            session=session,
        )
        session.commit()

    updated = cfg.model_copy(
        update={
            "data_rights_consent": True,
            "consent_recorded_by": body.consented_by,
            "consent_recorded_at": now,
            "consent_clause_version": body.clause_version,
        }
    )
    set_group(SettingsGroup.TELEMETRY, updated, user_id=current_user.id)

    return ConsentState(
        data_rights_consent=True,
        consent_recorded_by=body.consented_by,
        consent_recorded_at=now,
        consent_clause_version=body.clause_version,
    )


@router.get("/export", response_model=ExportBundle)
def get_export(
) -> ExportBundle:
    """Return the content-free telemetry export bundle.

    Returns 409 unless both ``export_enabled`` AND ``data_rights_consent``
    are True in the TelemetrySettings group.
    """
    cfg = get_group(SettingsGroup.TELEMETRY)
    assert isinstance(cfg, TelemetrySettings)

    if not cfg.export_enabled or not cfg.data_rights_consent:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Telemetry export is not available: both export_enabled and "
                "data_rights_consent must be True. Enable export via "
                "PUT /api/admin/settings/telemetry and record consent via "
                "POST /api/admin/signal/consent."
            ),
        )

    with SessionLocal() as session:
        return build_export_bundle(session)
