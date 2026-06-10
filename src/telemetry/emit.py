"""Single chokepoint for emitting telemetry (signal) events to the audit trail.

Every signal event rides ``audit.log.record_event`` — one mechanism, two
purposes: customer audit trail + content-free signal data.

Event-type namespace: ``signal.*``
  - ``signal.suggestion_surfaced``
  - ``signal.suggestion_dispositioned``

Catalog validation is performed before any DB write. A ``ValueError`` is raised
(with a precise message) if:
  - ``suggestion_id`` is not in the catalog;
  - ``outcome_code`` is not in the entry's ``outcome_codes``;
  - ``reason_code`` is not in the catalog's ``reason_codes``.

The caller is responsible for committing the session after emitting.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from audit.log import record_event
from telemetry.catalog import SuggestionNotFound, get_suggestion, load_catalog
from telemetry.models import SuggestionDispositioned, SuggestionSurfaced


def _validate_surfaced(event: SuggestionSurfaced) -> None:
    """Validate a SuggestionSurfaced event against the catalog.

    Raises ``ValueError`` with a precise message on any mismatch.
    """
    try:
        entry = get_suggestion(event.suggestion_id)
    except SuggestionNotFound:
        raise ValueError(
            f"signal.suggestion_surfaced: unknown suggestion_id {event.suggestion_id!r}"
        ) from None

    if event.outcome_code not in entry.outcome_codes:
        raise ValueError(
            f"signal.suggestion_surfaced: outcome_code {event.outcome_code!r} is not "
            f"valid for suggestion {event.suggestion_id!r}. "
            f"Allowed codes: {sorted(entry.outcome_codes)}"
        )


def _validate_dispositioned(event: SuggestionDispositioned) -> None:
    """Validate a SuggestionDispositioned event against the catalog.

    Raises ``ValueError`` with a precise message on any mismatch.
    """
    try:
        get_suggestion(event.suggestion_id)
    except SuggestionNotFound:
        raise ValueError(
            f"signal.suggestion_dispositioned: unknown suggestion_id {event.suggestion_id!r}"
        ) from None

    catalog = load_catalog()
    if event.reason_code not in catalog.reason_codes:
        raise ValueError(
            f"signal.suggestion_dispositioned: reason_code {event.reason_code!r} is not "
            f"in the catalog reason_codes. "
            f"Allowed codes: {sorted(catalog.reason_codes)}"
        )


def emit_suggestion_surfaced(
    session: Session,
    *,
    submission_id: str | None,
    user_id: str | None,
    event: SuggestionSurfaced,
) -> None:
    """Validate and emit a ``signal.suggestion_surfaced`` audit event.

    Validates ``event`` against the catalog before writing. Raises
    ``ValueError`` on any catalog mismatch — nothing is written in that case.

    The caller owns the session lifecycle and must commit after this call.
    """
    _validate_surfaced(event)
    record_event(
        event_type="signal.suggestion_surfaced",
        submission_id=submission_id,
        user_id=user_id,
        payload=event.model_dump(mode="json"),
        session=session,
    )


def emit_suggestion_dispositioned(
    session: Session,
    *,
    submission_id: str | None,
    user_id: str | None,
    event: SuggestionDispositioned,
) -> None:
    """Validate and emit a ``signal.suggestion_dispositioned`` audit event.

    Validates ``event`` against the catalog before writing. Raises
    ``ValueError`` on any catalog mismatch — nothing is written in that case.

    The caller owns the session lifecycle and must commit after this call.
    """
    _validate_dispositioned(event)
    record_event(
        event_type="signal.suggestion_dispositioned",
        submission_id=submission_id,
        user_id=user_id,
        payload=event.model_dump(mode="json"),
        session=session,
    )
