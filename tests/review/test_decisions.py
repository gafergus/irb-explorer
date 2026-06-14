"""Stage 4 analyst finding dispositions — decide_finding() + completion logic
against fabricated ReviewCheck + Finding rows (no LLM; the audit/signal path
stays under test)."""

from __future__ import annotations

import pytest
from llm_stub import seed_submission
from sqlalchemy import select

from db.models import (
    AuditEvent,
    Finding,
    FindingAction,
    FindingStatus,
    ReviewCheck,
    ReviewOutcome,
    Severity,
    StageApplicability,
    StageName,
    SubmissionStage,
)
from db.session import SessionLocal
from review.decisions import (
    FindingAlreadyDecidedError,
    FindingDecisionError,
    FindingNotFoundError,
    complete_review_if_resolved,
    decide_finding,
    review_completion_state,
)
from telemetry.catalog import load_catalog

# ---------------------------------------------------------------------------
# Seeding
# ---------------------------------------------------------------------------


def _seed() -> str:
    """Review-applicable submission (no docs needed). Returns submission id."""
    return seed_submission([], applicable_stage=StageName.REVIEW)


def _add_check(
    submission_id: str,
    check_id: str,
    outcome: str,
) -> str:
    """Fabricate a ReviewCheck row; returns its id."""
    with SessionLocal() as s:
        check = ReviewCheck(
            submission_id=submission_id,
            check_id=check_id,
            outcome=outcome,
            evidence_excerpt="excerpt",
            reasoning="reasoning",
            confidence="high",
        )
        s.add(check)
        s.commit()
        return check.id


def _add_finding(
    submission_id: str,
    check_id: str,
    review_check_id: str,
    *,
    severity: str = Severity.MAJOR.value,
    status: str = FindingStatus.PENDING.value,
    finding_text: str = "The criterion at the cited CFR section is not met.",
) -> str:
    """Fabricate a Finding row; returns its id."""
    with SessionLocal() as s:
        finding = Finding(
            submission_id=submission_id,
            check_id=check_id,
            review_check_id=review_check_id,
            severity=severity,
            status=status,
            finding_text=finding_text,
        )
        s.add(finding)
        s.commit()
        return finding.id


def _seed_one_fail(
    *, outcome: str = ReviewOutcome.FAIL_MAJOR.value
) -> tuple[str, str]:
    """Submission with a single failing check + pending finding.

    Returns ``(submission_id, finding_id)``.
    """
    submission_id = _seed()
    severity = (
        Severity.MAJOR.value
        if outcome == ReviewOutcome.FAIL_MAJOR.value
        else Severity.MINOR.value
    )
    check_id = "risks_minimized"
    review_check_id = _add_check(submission_id, check_id, outcome)
    finding_id = _add_finding(
        submission_id, check_id, review_check_id, severity=severity
    )
    return submission_id, finding_id


def _decide(
    submission_id: str,
    finding_id: str,
    action: FindingAction,
    *,
    reason_code: str | None = None,
    modified_text: str | None = None,
    modified_severity: str | None = None,
) -> Finding:
    with SessionLocal() as s:
        finding = decide_finding(
            s,
            submission_id=submission_id,
            finding_id=finding_id,
            action=action,
            reason_code=reason_code,
            modified_text=modified_text,
            modified_severity=modified_severity,
            user_id="analyst-1",
        )
        s.commit()
        s.refresh(finding)
        s.expunge(finding)
    return finding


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
    return list(rows)


def _event_count() -> int:
    with SessionLocal() as s:
        return len(s.scalars(select(AuditEvent)).all())


# ---------------------------------------------------------------------------
# Accept
# ---------------------------------------------------------------------------


def test_accept_sets_status_and_signal():
    submission_id, finding_id = _seed_one_fail()
    finding = _decide(submission_id, finding_id, FindingAction.ACCEPT)

    assert finding.status == FindingStatus.ACCEPTED.value
    assert finding.analyst_reason_code is None
    assert finding.analyst_decided_at is not None
    assert finding.modified_text is None

    dispositioned = _events("signal.suggestion_dispositioned")
    assert len(dispositioned) == 1
    signal = dispositioned[0].payload
    assert signal["suggestion_id"] == "review.check.risks_minimized"
    assert signal["suggestion_version"] == load_catalog().version
    assert signal["action"] == "accept"
    assert signal["reason_code"] == "analyst_judgment"
    assert signal["latency_to_action_ms"] >= 0


def test_finding_dispositioned_audit_is_content_free():
    submission_id, finding_id = _seed_one_fail()
    _decide(submission_id, finding_id, FindingAction.ACCEPT)

    events = _events("review.finding_dispositioned")
    assert len(events) == 1
    payload = events[0].payload
    assert payload == {
        "check_id": "risks_minimized",
        "action": "accept",
        "reason_code": None,
        "severity": "major",
        "status": "accepted",
    }
    # no product content (finding prose) leaks into the audit payload
    assert "finding_text" not in payload
    assert "modified_text" not in payload
    assert events[0].user_id == "analyst-1"


# ---------------------------------------------------------------------------
# Modify
# ---------------------------------------------------------------------------


def test_modify_requires_modified_text():
    submission_id, finding_id = _seed_one_fail()
    with pytest.raises(FindingDecisionError, match="modified_text is required"):
        _decide(
            submission_id,
            finding_id,
            FindingAction.MODIFY,
            reason_code="local_policy",
        )


def test_modify_sets_text_and_status_and_reason():
    submission_id, finding_id = _seed_one_fail()
    finding = _decide(
        submission_id,
        finding_id,
        FindingAction.MODIFY,
        reason_code="local_policy",
        modified_text="Replace consent form section 3.",
    )
    assert finding.status == FindingStatus.MODIFIED.value
    assert finding.modified_text == "Replace consent form section 3."
    assert finding.analyst_reason_code == "local_policy"
    assert finding.severity == Severity.MAJOR.value  # unchanged

    dispositioned = _events("signal.suggestion_dispositioned")
    assert dispositioned[0].payload["action"] == "modify"
    assert dispositioned[0].payload["reason_code"] == "local_policy"


def test_modify_severity_changes_finding_severity():
    submission_id, finding_id = _seed_one_fail()
    finding = _decide(
        submission_id,
        finding_id,
        FindingAction.MODIFY,
        reason_code="analyst_judgment",
        modified_text="Downgraded to a minor note.",
        modified_severity="minor",
    )
    assert finding.severity == Severity.MINOR.value
    assert _events("review.finding_dispositioned")[0].payload["severity"] == "minor"


def test_modify_without_reason_raises():
    submission_id, finding_id = _seed_one_fail()
    with pytest.raises(FindingDecisionError, match="reason_code is required"):
        _decide(
            submission_id,
            finding_id,
            FindingAction.MODIFY,
            modified_text="text",
        )


def test_modify_bad_severity_raises():
    submission_id, finding_id = _seed_one_fail()
    with pytest.raises(FindingDecisionError, match="modified_severity"):
        _decide(
            submission_id,
            finding_id,
            FindingAction.MODIFY,
            reason_code="local_policy",
            modified_text="text",
            modified_severity="critical",
        )


# ---------------------------------------------------------------------------
# Reject
# ---------------------------------------------------------------------------


def test_reject_requires_reason_and_sets_status():
    submission_id, finding_id = _seed_one_fail()
    with pytest.raises(FindingDecisionError, match="reason_code is required"):
        _decide(submission_id, finding_id, FindingAction.REJECT)

    finding = _decide(
        submission_id,
        finding_id,
        FindingAction.REJECT,
        reason_code="false_positive",
    )
    assert finding.status == FindingStatus.REJECTED.value
    assert finding.analyst_reason_code == "false_positive"


# ---------------------------------------------------------------------------
# needs_clarification + re-disposition carve-out
# ---------------------------------------------------------------------------


def test_needs_clarification_is_non_terminal_then_redecidable():
    submission_id, finding_id = _seed_one_fail()
    finding = _decide(
        submission_id,
        finding_id,
        FindingAction.NEEDS_CLARIFICATION,
        reason_code="evidence_insufficient",
    )
    assert finding.status == FindingStatus.NEEDS_PI_CLARIFICATION.value

    # PI answered → analyst now accepts; re-disposition is allowed.
    finding = _decide(submission_id, finding_id, FindingAction.ACCEPT)
    assert finding.status == FindingStatus.ACCEPTED.value


def test_terminal_finding_cannot_be_redecided_and_writes_nothing():
    submission_id, finding_id = _seed_one_fail()
    _decide(
        submission_id,
        finding_id,
        FindingAction.REJECT,
        reason_code="false_positive",
    )
    before = _event_count()
    with pytest.raises(FindingAlreadyDecidedError):
        _decide(submission_id, finding_id, FindingAction.ACCEPT)
    assert _event_count() == before  # error path wrote nothing


# ---------------------------------------------------------------------------
# Validation failures write nothing
# ---------------------------------------------------------------------------


def test_bad_reason_code_raises_and_writes_nothing():
    submission_id, finding_id = _seed_one_fail()
    before = _event_count()
    with pytest.raises(FindingDecisionError, match="not in the suggestion catalog"):
        _decide(
            submission_id,
            finding_id,
            FindingAction.REJECT,
            reason_code="because_i_said_so",
        )
    assert _event_count() == before


def test_finding_not_found_raises():
    submission_id = _seed()
    with pytest.raises(FindingNotFoundError):
        _decide(submission_id, "does-not-exist", FindingAction.ACCEPT)


# ---------------------------------------------------------------------------
# Completion
# ---------------------------------------------------------------------------


def test_last_finding_terminal_completes_review_and_activates_determination():
    submission_id, finding_id = _seed_one_fail()
    _decide(
        submission_id,
        finding_id,
        FindingAction.ACCEPT,
    )
    stages = _stages(submission_id)
    assert stages[StageName.REVIEW.value].completed_at is not None
    determination = stages[StageName.DETERMINATION.value]
    assert determination.applicability == StageApplicability.APPLICABLE.value

    activated = _events("stage.applicability_activated")
    assert len(activated) == 1
    assert activated[0].payload == {
        "stage": "determination",
        "activated_by": "review_complete",
    }


def test_second_pending_finding_blocks_completion():
    submission_id, finding_id = _seed_one_fail()
    # A second failing check + pending finding.
    rc2 = _add_check(
        submission_id, "informed_consent", ReviewOutcome.FAIL_MINOR.value
    )
    _add_finding(
        submission_id,
        "informed_consent",
        rc2,
        severity=Severity.MINOR.value,
    )
    _decide(submission_id, finding_id, FindingAction.ACCEPT)

    stages = _stages(submission_id)
    assert stages[StageName.REVIEW.value].completed_at is None
    assert (
        stages[StageName.DETERMINATION.value].applicability
        != StageApplicability.APPLICABLE.value
    )
    assert _events("stage.applicability_activated") == []


def test_needs_pi_clarification_blocks_completion():
    submission_id, finding_id = _seed_one_fail()
    _decide(
        submission_id,
        finding_id,
        FindingAction.NEEDS_CLARIFICATION,
        reason_code="evidence_insufficient",
    )
    state = _completion(submission_id)
    assert state.complete is False
    assert _stages(submission_id)[StageName.REVIEW.value].completed_at is None


def test_zero_finding_review_completes_via_helper():
    submission_id = _seed()
    _add_check(submission_id, "risks_minimized", ReviewOutcome.PASS.value)
    _add_check(submission_id, "informed_consent", ReviewOutcome.NOT_APPLICABLE.value)
    # required_docs row (no finding) — always resolved.
    _add_check(submission_id, "required_docs", "complete")

    with SessionLocal() as s:
        state = complete_review_if_resolved(
            s, submission_id=submission_id, user_id="analyst-1"
        )
        s.commit()
    assert state.complete is True

    stages = _stages(submission_id)
    assert stages[StageName.REVIEW.value].completed_at is not None
    assert (
        stages[StageName.DETERMINATION.value].applicability
        == StageApplicability.APPLICABLE.value
    )
    assert len(_events("stage.applicability_activated")) == 1


def test_no_checks_means_not_complete():
    submission_id = _seed()
    assert _completion(submission_id).complete is False


def test_completion_counts():
    submission_id, finding_id = _seed_one_fail()
    rc2 = _add_check(
        submission_id, "informed_consent", ReviewOutcome.FAIL_MINOR.value
    )
    _add_finding(
        submission_id, "informed_consent", rc2, severity=Severity.MINOR.value
    )
    state = _completion(submission_id)
    assert state.total_checks == 2
    assert state.findings_total == 2
    assert state.findings_pending == 2
    assert state.findings_terminal == 0
    assert state.complete is False


def _completion(submission_id: str):
    with SessionLocal() as s:
        return review_completion_state(s, submission_id)


# ---------------------------------------------------------------------------
# required_docs advisory behavior (pinned)
# ---------------------------------------------------------------------------


def test_required_docs_missing_required_does_not_block_completion():
    """The required_docs check is advisory at Stage 4.

    A missing_required (or missing_conditional) outcome surfaces the gap to
    the analyst but does NOT block review completion or determination-stage
    activation.  Document completeness is the analyst's call at the Stage 5
    determination (R6), which is itself a HITL gate (design.md §3.3
    constraint 3).  This test pins that behavior so it cannot become
    incidental again.
    """
    submission_id = _seed()
    # One passing LLM-backed check — contributes to "at least one check exists"
    _add_check(submission_id, "risks_minimized", ReviewOutcome.PASS.value)
    # required_docs check with a non-passing (advisory) outcome and NO finding
    _add_check(submission_id, "required_docs", "missing_required")

    # Completion state should be True even though required_docs is missing_required
    state = _completion(submission_id)
    assert state.complete is True, (
        "required_docs with missing_required must not block review completion"
    )
    assert state.total_checks == 2

    # complete_review_if_resolved must activate determination
    with SessionLocal() as s:
        result = complete_review_if_resolved(
            s, submission_id=submission_id, user_id="analyst-1"
        )
        s.commit()
    assert result.complete is True

    stages = _stages(submission_id)
    assert stages[StageName.REVIEW.value].completed_at is not None, (
        "review stage must be stamped complete"
    )
    assert (
        stages[StageName.DETERMINATION.value].applicability
        == StageApplicability.APPLICABLE.value
    ), "determination stage must be activated"

    activated = _events("stage.applicability_activated")
    assert len(activated) == 1
    assert activated[0].payload["stage"] == "determination"
