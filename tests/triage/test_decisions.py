"""Stage 3 analyst triage decisions — decide_triage() end to end against
fabricated classification rows (no LLM involved; the audit/signal path
stays under test)."""

from __future__ import annotations

import pytest
from llm_stub import seed_submission
from sqlalchemy import select

from db.models import (
    AuditEvent,
    StageApplicability,
    StageName,
    Submission,
    SubmissionStage,
    TriageAction,
    TriageClassification,
)
from db.session import SessionLocal
from telemetry.catalog import load_catalog
from triage.decisions import (
    TriageAlreadyConfirmedError,
    TriageDecisionError,
    TriageNotRunError,
    decide_triage,
)
from triage.runner import TRIAGE_SUGGESTION_ID

_PROPOSED = "expedited_drug"


def _seed(*, with_classification: bool = True) -> str:
    """Triage-applicable submission, optionally with a fabricated
    LLM-proposed classification row. Returns submission id."""
    submission_id = seed_submission([], applicable_stage=StageName.TRIAGE)
    if with_classification:
        with SessionLocal() as s:
            s.add(
                TriageClassification(
                    submission_id=submission_id,
                    proposed_review_type=_PROPOSED,
                    subpart_b=False,
                    subpart_c=False,
                    subpart_d=True,
                    evidence_excerpt="Children aged 8-15 will receive the study drug.",
                    reasoning="fabricated for test",
                    confidence="high",
                    prompt_version="v1",
                )
            )
            s.commit()
    return submission_id


def _decide(
    submission_id: str,
    action: TriageAction,
    review_type: str,
    reason_code: str | None = None,
) -> TriageClassification:
    with SessionLocal() as s:
        row = decide_triage(
            s,
            submission_id=submission_id,
            action=action,
            review_type=review_type,
            reason_code=reason_code,
            user_id="analyst-1",
        )
        s.commit()
        s.refresh(row)
        s.expunge(row)
    return row


def _stages(submission_id: str) -> dict[str, SubmissionStage]:
    with SessionLocal() as s:
        rows = s.scalars(
            select(SubmissionStage).where(
                SubmissionStage.submission_id == submission_id
            )
        ).all()
        s.expunge_all()
    return {r.stage_name: r for r in rows}


def _events(event_type: str) -> list[AuditEvent]:
    with SessionLocal() as s:
        rows = s.scalars(
            select(AuditEvent)
            .where(AuditEvent.event_type == event_type)
            .order_by(AuditEvent.timestamp, AuditEvent.id)
        ).all()
        s.expunge_all()
    return rows


def _event_count() -> int:
    with SessionLocal() as s:
        return len(s.scalars(select(AuditEvent)).all())


# ---------------------------------------------------------------------------
# Accept path
# ---------------------------------------------------------------------------


def test_accept_happy_path():
    submission_id = _seed()
    row = _decide(submission_id, TriageAction.ACCEPT, _PROPOSED)

    assert row.analyst_review_type == _PROPOSED
    assert row.analyst_action == "accept"
    assert row.analyst_reason_code is None
    assert row.analyst_decided_at is not None

    with SessionLocal() as s:
        sub = s.get(Submission, submission_id)
        assert sub.triage_classification == _PROPOSED
        assert sub.triage_confirmed_at is not None

    classified = _events("triage.classified")
    assert len(classified) == 1
    payload = classified[0].payload
    assert payload["review_type"] == _PROPOSED
    assert payload["proposed_review_type"] == _PROPOSED
    assert payload["action"] == "accept"
    assert payload["reason_code"] is None
    assert payload["subpart_b"] is False
    assert payload["subpart_c"] is False
    assert payload["subpart_d"] is True
    assert classified[0].user_id == "analyst-1"

    dispositioned = _events("signal.suggestion_dispositioned")
    assert len(dispositioned) == 1
    signal = dispositioned[0].payload
    assert signal["suggestion_id"] == TRIAGE_SUGGESTION_ID
    assert signal["suggestion_version"] == load_catalog().version
    assert signal["action"] == "accept"
    assert signal["reason_code"] == "analyst_judgment"
    assert signal["latency_to_action_ms"] >= 0

    stages = _stages(submission_id)
    triage = stages[StageName.TRIAGE.value]
    assert triage.completed_at is not None
    review = stages[StageName.REVIEW.value]
    assert review.applicability == StageApplicability.APPLICABLE.value
    assert review.entered_at is None  # the Stage 4 runner's job (R5)

    activated = _events("stage.applicability_activated")
    assert len(activated) == 1
    assert activated[0].payload == {
        "stage": "review",
        "activated_by": "triage_confirmed",
    }


# ---------------------------------------------------------------------------
# Modify path
# ---------------------------------------------------------------------------


def test_modify_happy_path_records_reason_code():
    submission_id = _seed()
    row = _decide(
        submission_id, TriageAction.MODIFY, "convened_drug", "local_policy"
    )

    assert row.analyst_review_type == "convened_drug"
    assert row.analyst_action == "modify"
    assert row.analyst_reason_code == "local_policy"
    assert row.proposed_review_type == _PROPOSED  # LLM proposal untouched

    with SessionLocal() as s:
        sub = s.get(Submission, submission_id)
        assert sub.triage_classification == "convened_drug"
        assert sub.triage_confirmed_at is not None

    classified = _events("triage.classified")
    assert len(classified) == 1
    assert classified[0].payload["review_type"] == "convened_drug"
    assert classified[0].payload["proposed_review_type"] == _PROPOSED
    assert classified[0].payload["reason_code"] == "local_policy"

    dispositioned = _events("signal.suggestion_dispositioned")
    assert len(dispositioned) == 1
    assert dispositioned[0].payload["action"] == "modify"
    assert dispositioned[0].payload["reason_code"] == "local_policy"


def test_modify_without_reason_code_raises():
    submission_id = _seed()
    with pytest.raises(TriageDecisionError, match="reason_code is required"):
        _decide(submission_id, TriageAction.MODIFY, "convened_drug")


def test_non_catalog_reason_code_raises():
    submission_id = _seed()
    with pytest.raises(TriageDecisionError, match="not in the suggestion catalog"):
        _decide(
            submission_id,
            TriageAction.MODIFY,
            "convened_drug",
            "because_i_said_so",
        )


# ---------------------------------------------------------------------------
# Coherence + vocabulary validation
# ---------------------------------------------------------------------------


def test_accept_with_mismatched_review_type_raises():
    submission_id = _seed()
    with pytest.raises(TriageDecisionError, match="accept requires"):
        _decide(submission_id, TriageAction.ACCEPT, "exempt")


def test_modify_with_same_review_type_raises():
    submission_id = _seed()
    with pytest.raises(TriageDecisionError, match="modify requires"):
        _decide(submission_id, TriageAction.MODIFY, _PROPOSED, "local_policy")


def test_unknown_review_type_raises():
    submission_id = _seed()
    with pytest.raises(TriageDecisionError, match="not a valid review type"):
        _decide(submission_id, TriageAction.MODIFY, "full_board", "local_policy")


# ---------------------------------------------------------------------------
# Not run / already confirmed
# ---------------------------------------------------------------------------


def test_not_run_raises_triage_not_run_error():
    submission_id = _seed(with_classification=False)
    with pytest.raises(TriageNotRunError, match="has not been run"):
        _decide(submission_id, TriageAction.ACCEPT, _PROPOSED)


def test_already_confirmed_raises_and_writes_no_events():
    submission_id = _seed()
    _decide(submission_id, TriageAction.ACCEPT, _PROPOSED)
    before = _event_count()

    with pytest.raises(TriageAlreadyConfirmedError, match="immutable"):
        _decide(submission_id, TriageAction.MODIFY, "convened_drug", "local_policy")

    assert _event_count() == before  # no events written by the refusal

    # The original decision survives untouched.
    with SessionLocal() as s:
        row = s.scalars(
            select(TriageClassification).where(
                TriageClassification.submission_id == submission_id
            )
        ).one()
        assert row.analyst_review_type == _PROPOSED
        assert row.analyst_action == "accept"
        sub = s.get(Submission, submission_id)
        assert sub.triage_classification == _PROPOSED


def test_confirmed_at_marks_immutability_even_after_modify():
    submission_id = _seed()
    _decide(submission_id, TriageAction.MODIFY, "exempt", "evidence_insufficient")

    with pytest.raises(TriageAlreadyConfirmedError):
        _decide(submission_id, TriageAction.ACCEPT, _PROPOSED)


def test_accept_with_explicit_reason_code_stored_and_emitted():
    """Accept MAY carry a catalog reason code; it lands on the row and in
    the signal (instead of the analyst_judgment default)."""
    submission_id = _seed()
    row = _decide(
        submission_id, TriageAction.ACCEPT, _PROPOSED, reason_code="local_policy"
    )

    assert row.analyst_reason_code == "local_policy"
    dispositioned = _events("signal.suggestion_dispositioned")
    assert len(dispositioned) == 1
    assert dispositioned[0].payload["reason_code"] == "local_policy"
