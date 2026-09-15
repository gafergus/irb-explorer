"""Proposing and reviewing calibration-example candidates.

Three ways a candidate is created:

- an admin writes one directly from the Calibration screen;
- an admin derives one from a specific piece of feedback
  (:func:`create_candidate_from_feedback`);
- an analyst's ``modify`` disposition or applied steer is queued by
  ``learning.intake`` (2026-09-14 — the SME asked for corrections to reach
  the admin without the analyst having to propose them). That path clears
  the text through the PHI gate BEFORE it lands here, and it is the only
  automatic one.

The worry that kept the third way out until now — a queue nobody reads is
where a PHI-bearing steer eventually gets approved because it was item 400 —
is answered by the gate running at intake as well as at approval, and by the
screen showing the exact prompt text an approval would produce.

Approval runs the PHI gate. Rejection does not — rejected text stays exactly
where it was written, which is the point.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from attribution import actor_display_name
from audit.log import record_event
from db.models import (
    CandidateKind,
    CandidateStatus,
    ElementFeedback,
    ElementType,
    ExampleCandidate,
)
from learning.policy import assert_learning_enabled
from learning.promotion import PHIGateBlocked, run_phi_gate
from telemetry.catalog import load_catalog

log = logging.getLogger(__name__)


class CandidateError(Exception):
    """A candidate could not be created or reviewed as asked."""


class CandidateAlreadyReviewedError(CandidateError):
    """Terminal review states are immutable (409 at the API)."""


_TERMINAL: frozenset[str] = frozenset(
    {CandidateStatus.APPROVED.value, CandidateStatus.REJECTED.value}
)


def create_candidate(
    session: Session,
    *,
    element_type: ElementType,
    kind: CandidateKind,
    situation: str,
    correct_behavior: str,
    check_id: str | None = None,
    source_feedback_id: str | None = None,
    user_id: str | None = None,
    user_id_fk: str | None = None,
    source: str = "manual",
) -> ExampleCandidate:
    """Propose a calibration example. Flushes; the caller commits.

    The text is stored AS WRITTEN. It is not de-identified here — that happens
    at approval, so a reviewer sees what the analyst actually meant rather than
    a redacted version they cannot evaluate. (``learning.intake`` is the one
    caller that clears the text BEFORE calling this, because its text is
    lifted off a finding rather than typed into an admin form.)

    ``source`` is provenance for the audit row — ``manual`` for the admin
    form, ``disposition`` or ``steer`` from ``learning.intake`` — and never
    the prose.

    Refuses while the learning loop is switched off — see ``learning.policy``.
    """
    assert_learning_enabled()
    situation = (situation or "").strip()
    correct_behavior = (correct_behavior or "").strip()
    if not situation or not correct_behavior:
        raise CandidateError(
            "a candidate needs both a situation and the correct behaviour"
        )

    candidate = ExampleCandidate(
        source_feedback_id=source_feedback_id,
        check_id=check_id,
        element_type=element_type.value,
        kind=kind.value,
        situation=situation,
        correct_behavior=correct_behavior,
        status=CandidateStatus.PENDING.value,
        created_by=user_id_fk,
        created_by_name=actor_display_name(session, user_id_fk),
    )
    session.add(candidate)
    session.flush()

    # Content-free: which check, what kind, who — never the prose.
    record_event(
        event_type="learning.candidate_proposed",
        user_id=user_id,
        user_id_fk=user_id_fk,
        payload={
            "candidate_id": candidate.id,
            "check_id": check_id,
            "element_type": element_type.value,
            "kind": kind.value,
            "from_feedback": source_feedback_id is not None,
            "source": source,
        },
        session=session,
    )
    return candidate


def create_candidate_from_feedback(
    session: Session,
    *,
    feedback_id: str,
    kind: CandidateKind,
    situation: str,
    correct_behavior: str,
    user_id: str | None = None,
    user_id_fk: str | None = None,
) -> ExampleCandidate:
    """Propose a candidate derived from a specific piece of analyst feedback.

    ``situation`` / ``correct_behavior`` are supplied rather than copied from
    the feedback text: a correction addressed to one submission ("you missed
    the DSMB charter on page 4") is not a general teaching example, and turning
    it into one is editorial work a human has to do.
    """
    feedback = session.get(ElementFeedback, feedback_id)
    if feedback is None:
        raise CandidateError(f"no feedback with id {feedback_id!r}")

    check_id = None
    if feedback.element_type in (
        ElementType.REVIEW_CHECK.value,
        ElementType.FINDING.value,
    ):
        from feedback.registry import resolve

        row = resolve(session, ElementType(feedback.element_type), feedback.element_id)
        check_id = getattr(row, "check_id", None)

    return create_candidate(
        session,
        element_type=ElementType(feedback.element_type),
        kind=kind,
        situation=situation,
        correct_behavior=correct_behavior,
        check_id=check_id,
        source_feedback_id=feedback_id,
        user_id=user_id,
        user_id_fk=user_id_fk,
    )


def _assert_reviewable(candidate: ExampleCandidate) -> None:
    if candidate.status in _TERMINAL:
        raise CandidateAlreadyReviewedError(
            f"candidate {candidate.id} is already {candidate.status}; review "
            "decisions are immutable"
        )


def approve_candidate(
    session: Session,
    *,
    candidate_id: str,
    user_id: str | None = None,
    user_id_fk: str | None = None,
) -> ExampleCandidate:
    """Approve a candidate, running the PHI gate. Flushes; caller commits.

    On approval the STORED TEXT IS REPLACED by the de-identified text. What the
    analyst typed is not what gets promoted — see ``learning.promotion``.

    Raises :class:`PHIGateBlocked` if the text cannot be verified. The
    candidate stays pending, so it can be rewritten and re-reviewed.

    Refuses outright while the learning loop is disabled (SME ask 4.2). The
    gate is repeated here rather than trusted from ``create_candidate``:
    candidates that predate the switch must not become approvable.
    """
    assert_learning_enabled()
    candidate = session.get(ExampleCandidate, candidate_id)
    if candidate is None:
        raise CandidateError(f"no candidate with id {candidate_id!r}")
    _assert_reviewable(candidate)

    try:
        cleared = run_phi_gate(
            situation=candidate.situation,
            correct_behavior=candidate.correct_behavior,
        )
    except PHIGateBlocked as exc:
        # Record the refusal: an approval that did not happen because of PHI is
        # exactly the kind of thing an auditor should be able to see.
        record_event(
            event_type="learning.candidate_phi_blocked",
            user_id=user_id,
            user_id_fk=user_id_fk,
            payload={
                "candidate_id": candidate.id,
                "check_id": candidate.check_id,
            },
            session=session,
        )
        candidate.phi_gate_passed = False
        candidate.phi_gate_note = str(exc)[:500]
        session.flush()
        raise

    candidate.situation = cleared.situation
    candidate.correct_behavior = cleared.correct_behavior
    candidate.phi_gate_passed = True
    candidate.phi_gate_note = cleared.note
    candidate.status = CandidateStatus.APPROVED.value
    candidate.reviewed_by = user_id_fk
    candidate.reviewed_by_name = actor_display_name(session, user_id_fk)
    candidate.reviewed_at = datetime.utcnow()
    session.flush()

    record_event(
        event_type="learning.candidate_approved",
        user_id=user_id,
        user_id_fk=user_id_fk,
        payload={
            "candidate_id": candidate.id,
            "check_id": candidate.check_id,
            "kind": candidate.kind,
            "presidio_span_count": cleared.presidio_span_count,
            "llm_added_span_count": cleared.llm_added_span_count,
        },
        session=session,
    )
    return candidate


def reject_candidate(
    session: Session,
    *,
    candidate_id: str,
    reason_code: str,
    user_id: str | None = None,
    user_id_fk: str | None = None,
) -> ExampleCandidate:
    """Reject a candidate. No PHI gate — the text goes nowhere."""
    candidate = session.get(ExampleCandidate, candidate_id)
    if candidate is None:
        raise CandidateError(f"no candidate with id {candidate_id!r}")
    _assert_reviewable(candidate)

    allowed = load_catalog().reason_codes
    if reason_code not in allowed:
        raise CandidateError(
            f"unknown reason code {reason_code!r}; allowed: {sorted(allowed)}"
        )

    candidate.status = CandidateStatus.REJECTED.value
    candidate.review_reason_code = reason_code
    candidate.reviewed_by = user_id_fk
    candidate.reviewed_by_name = actor_display_name(session, user_id_fk)
    candidate.reviewed_at = datetime.utcnow()
    session.flush()

    record_event(
        event_type="learning.candidate_rejected",
        user_id=user_id,
        user_id_fk=user_id_fk,
        payload={
            "candidate_id": candidate.id,
            "check_id": candidate.check_id,
            "reason_code": reason_code,
        },
        session=session,
    )
    return candidate


def pending_candidates(
    session: Session, *, check_id: str | None = None
) -> list[ExampleCandidate]:
    stmt = select(ExampleCandidate).where(
        ExampleCandidate.status == CandidateStatus.PENDING.value
    )
    if check_id:
        stmt = stmt.where(ExampleCandidate.check_id == check_id)
    return list(session.scalars(stmt.order_by(ExampleCandidate.created_at)).all())


def approved_candidates(session: Session, *, check_id: str) -> list[ExampleCandidate]:
    """Approved, PHI-cleared candidates for a check, oldest first."""
    return list(
        session.scalars(
            select(ExampleCandidate)
            .where(
                ExampleCandidate.status == CandidateStatus.APPROVED.value,
                ExampleCandidate.check_id == check_id,
                ExampleCandidate.phi_gate_passed.is_(True),
            )
            .order_by(ExampleCandidate.created_at)
        ).all()
    )


__all__ = [
    "CandidateAlreadyReviewedError",
    "CandidateError",
    "approve_candidate",
    "approved_candidates",
    "create_candidate",
    "create_candidate_from_feedback",
    "pending_candidates",
    "reject_candidate",
]
