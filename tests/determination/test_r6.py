"""R6 Stage 5 — determination workflow + letter generator tests.

Fabricates a complete Stage 4 review (no LLM) then exercises the suggested
outcome, the HITL decision + stage transitions, and the draft-then-confirm
letter path.
"""

from __future__ import annotations

import pytest
from llm_stub import seed_submission
from sqlalchemy import select

from db.models import (
    AuditEvent,
    Determination,
    DeterminationLetter,
    Finding,
    FindingStatus,
    ReviewCheck,
    ReviewOutcome,
    Severity,
    StageApplicability,
    StageName,
    Submission,
    SubmissionStage,
)
from db.session import SessionLocal
from determination.workflow import (
    DeterminationAlreadyDecidedError,
    ReviewNotCompleteError,
    record_decision,
    run_determination,
    suggest_outcome,
)
from letters.generator import LetterError, confirm_letter, generate_letter
from review.routing import checks_for

REVIEW_TYPE = "convened_other"


def _complete_review(*, with_major_finding: bool, finding_status: str | None = None) -> str:
    """Submission with review applicable, confirmed triage, all expected checks
    present (pass), optionally one fail_major check + a terminal finding."""
    sub_id = seed_submission([], applicable_stage=StageName.REVIEW)
    with SessionLocal() as s:
        sub = s.get(Submission, sub_id)
        sub.triage_classification = REVIEW_TYPE
        expected = list(checks_for(REVIEW_TYPE))
        fail_check = expected[0] if with_major_finding else None
        for cid in expected:
            outcome = (
                ReviewOutcome.FAIL_MAJOR.value
                if cid == fail_check
                else ReviewOutcome.PASS.value
            )
            s.add(
                ReviewCheck(
                    submission_id=sub_id,
                    check_id=cid,
                    outcome=outcome,
                    evidence_excerpt="x",
                    reasoning="y",
                    confidence="high",
                    citation_section_id="45_CFR_46.111(a)(1)",
                )
            )
        s.add(
            ReviewCheck(
                submission_id=sub_id, check_id="required_docs", outcome="complete"
            )
        )
        s.flush()
        if with_major_finding:
            check = (
                s.query(ReviewCheck)
                .filter_by(submission_id=sub_id, check_id=fail_check)
                .one()
            )
            s.add(
                Finding(
                    submission_id=sub_id,
                    check_id=fail_check,
                    review_check_id=check.id,
                    severity=Severity.MAJOR.value,
                    status=finding_status or FindingStatus.ACCEPTED.value,
                    finding_text="deficiency",
                    citation_section_id="45_CFR_46.111(a)(1)",
                )
            )
        s.commit()
    return sub_id


def test_suggest_approved_when_no_kept_findings() -> None:
    sub_id = _complete_review(with_major_finding=False)
    with SessionLocal() as s:
        assert suggest_outcome(s, sub_id) == "approved"


def test_suggest_contingent_with_kept_major_finding() -> None:
    sub_id = _complete_review(with_major_finding=True)
    with SessionLocal() as s:
        assert suggest_outcome(s, sub_id) == "contingent"


def test_rejected_major_finding_does_not_force_contingent() -> None:
    sub_id = _complete_review(
        with_major_finding=True, finding_status=FindingStatus.REJECTED.value
    )
    with SessionLocal() as s:
        assert suggest_outcome(s, sub_id) == "approved"


def test_run_requires_review_complete() -> None:
    # Review applicable but no checks → not complete → run refused.
    sub_id = seed_submission([], applicable_stage=StageName.REVIEW)
    with SessionLocal() as s:
        s.get(Submission, sub_id).triage_classification = REVIEW_TYPE
        s.commit()
    with SessionLocal() as s, pytest.raises(ReviewNotCompleteError):
        run_determination(s, sub_id)


def test_run_activates_determination_stage_and_suggests() -> None:
    sub_id = _complete_review(with_major_finding=True)
    with SessionLocal() as s:
        det = run_determination(s, sub_id, user_id="a@b")
        s.commit()
        assert det.suggested_outcome == "contingent"
        assert det.outcome is None
        stage = s.scalar(
            select(SubmissionStage).where(
                SubmissionStage.submission_id == sub_id,
                SubmissionStage.stage_name == StageName.DETERMINATION.value,
            )
        )
        assert stage.applicability == StageApplicability.APPLICABLE.value


def test_contingent_decision_keeps_determination_open() -> None:
    sub_id = _complete_review(with_major_finding=True)
    with SessionLocal() as s:
        run_determination(s, sub_id)
        record_decision(s, sub_id, outcome="contingent", rationale="r")
        s.commit()
        det_stage = s.scalar(
            select(SubmissionStage).where(
                SubmissionStage.submission_id == sub_id,
                SubmissionStage.stage_name == StageName.DETERMINATION.value,
            )
        )
        assert det_stage.completed_at is None  # stays open for the revision loop


def test_approved_decision_completes_the_last_stage() -> None:
    """Stage 5 is the last stage (decision D2, 2026-09-14): approval
    completes it and activates nothing downstream."""
    sub_id = _complete_review(with_major_finding=False)
    with SessionLocal() as s:
        run_determination(s, sub_id)
        record_decision(s, sub_id, outcome="approved", rationale=None)
        s.commit()
        stages = s.scalars(
            select(SubmissionStage).where(SubmissionStage.submission_id == sub_id)
        ).all()
        by_name = {st.stage_name: st for st in stages}
        assert by_name[StageName.DETERMINATION.value].completed_at is not None
        assert set(by_name) == {st.value for st in StageName}
        activated = [
            e
            for e in s.scalars(select(AuditEvent)).all()
            if e.event_type == "stage.applicability_activated"
        ]
        assert {e.payload["stage"] for e in activated} == {"determination"}


def test_outcome_is_immutable() -> None:
    sub_id = _complete_review(with_major_finding=False)
    with SessionLocal() as s:
        run_determination(s, sub_id)
        record_decision(s, sub_id, outcome="approved", rationale=None)
        s.commit()
    with SessionLocal() as s, pytest.raises(DeterminationAlreadyDecidedError):
        record_decision(s, sub_id, outcome="deferred", rationale=None)


def test_letter_is_draft_until_confirmed() -> None:
    sub_id = _complete_review(with_major_finding=False)
    with SessionLocal() as s:
        run_determination(s, sub_id)
        record_decision(s, sub_id, outcome="approved", rationale="ok")
        det = s.query(Determination).filter_by(submission_id=sub_id).one()
        letter = generate_letter(s, det)
        s.commit()
        assert letter.confirmed_at is None  # draft
        assert "IRB Determination" in letter.rendered_markdown
        # confirm
        confirm_letter(s, letter)
        s.commit()
        assert letter.confirmed_at is not None
        assert letter.blob_ref and letter.blob_ref.startswith("letters/")


def test_contingent_letter_renders_stipulations() -> None:
    sub_id = _complete_review(with_major_finding=True)
    with SessionLocal() as s:
        from db.models import Stipulation

        run_determination(s, sub_id)
        det = s.query(Determination).filter_by(submission_id=sub_id).one()
        s.add(
            Stipulation(
                determination_id=det.id,
                seq=1,
                text="Revise the consent form to add all required elements",
                citation_section_id="45_CFR_46.116",
            )
        )
        record_decision(s, sub_id, outcome="contingent", rationale="deficient")
        s.flush()
        letter = generate_letter(s, det)
        s.commit()
        assert "Revise the consent form" in letter.rendered_markdown
        # The PI reads the human citation. The underscore form is a corpus
        # lookup key and must never reach a letter — this assertion used to
        # require the opposite, pinning the defect in place.
        assert "45 CFR 46.116" in letter.rendered_markdown
        assert "45_CFR_46.116" not in letter.rendered_markdown
        assert "1 stipulations" in letter.rendered_markdown  # count token, not char len


def _contingent_with_stips(n: int = 2) -> str:
    """A submission decided Contingent with n stipulations."""
    from db.models import Stipulation

    sub_id = _complete_review(with_major_finding=True)
    with SessionLocal() as s:
        run_determination(s, sub_id)
        det = s.query(Determination).filter_by(submission_id=sub_id).one()
        for i in range(1, n + 1):
            s.add(
                Stipulation(
                    determination_id=det.id,
                    seq=i,
                    text=f"Fix deficiency {i}",
                    citation_section_id="45_CFR_46.116",
                )
            )
        record_decision(s, sub_id, outcome="contingent", rationale="deficient")
        s.commit()
    return sub_id


def test_revision_requires_contingent() -> None:
    from determination.workflow import RevisionError, record_revision

    sub_id = _complete_review(with_major_finding=False)
    with SessionLocal() as s:
        run_determination(s, sub_id)
        record_decision(s, sub_id, outcome="approved", rationale=None)
        s.commit()
    with SessionLocal() as s, pytest.raises(RevisionError):
        record_revision(s, sub_id, pi_response="here is my response")


def test_revision_bumps_cycle_and_resets_adequacy() -> None:
    from db.models import Stipulation, StipulationAdequacy
    from determination.workflow import mark_stipulation_adequacy, record_revision

    sub_id = _contingent_with_stips()
    with SessionLocal() as s:
        det = s.query(Determination).filter_by(submission_id=sub_id).one()
        record_revision(s, sub_id, pi_response="revised everything")
        s.commit()
        det = s.query(Determination).filter_by(submission_id=sub_id).one()
        assert det.revision_cycle == 1
        stip = s.query(Stipulation).filter_by(determination_id=det.id).first()
        mark_stipulation_adequacy(
            s, sub_id, stipulation_id=stip.id, adequacy="adequate"
        )
        s.commit()
        # a second revision resets adequacy
        record_revision(s, sub_id, pi_response="round two")
        s.commit()
        stip = s.get(Stipulation, stip.id)
        assert det.revision_cycle == 2
        assert stip.adequacy is None


def test_finalize_requires_all_adequate() -> None:
    from determination.workflow import RevisionError, finalize_after_revision, record_revision

    sub_id = _contingent_with_stips(n=2)
    with SessionLocal() as s:
        record_revision(s, sub_id, pi_response="resp")
        s.commit()
    with SessionLocal() as s, pytest.raises(RevisionError):
        finalize_after_revision(s, sub_id, outcome="approved")  # none marked adequate


def test_finalize_approved_completes_the_determination_stage() -> None:
    from db.models import Stipulation
    from determination.workflow import (
        finalize_after_revision,
        mark_stipulation_adequacy,
        record_revision,
    )

    sub_id = _contingent_with_stips(n=2)
    with SessionLocal() as s:
        det = s.query(Determination).filter_by(submission_id=sub_id).one()
        record_revision(s, sub_id, pi_response="resp")
        for stip in s.query(Stipulation).filter_by(determination_id=det.id).all():
            mark_stipulation_adequacy(
                s, sub_id, stipulation_id=stip.id, adequacy="adequate"
            )
        s.commit()
        finalize_after_revision(s, sub_id, outcome="approved")
        s.commit()
        det = s.query(Determination).filter_by(submission_id=sub_id).one()
        assert det.outcome == "approved"
        det_stage = s.scalar(
            select(SubmissionStage).where(
                SubmissionStage.submission_id == sub_id,
                SubmissionStage.stage_name == StageName.DETERMINATION.value,
            )
        )
        assert det_stage.completed_at is not None


def test_generator_rejects_unresolved_citation() -> None:
    sub_id = _complete_review(with_major_finding=True)
    with SessionLocal() as s:
        from db.models import Stipulation

        run_determination(s, sub_id)
        det = s.query(Determination).filter_by(submission_id=sub_id).one()
        s.add(
            Stipulation(
                determination_id=det.id,
                seq=1,
                text="bad citation",
                citation_section_id="45_CFR_99.999(z)",
            )
        )
        record_decision(s, sub_id, outcome="contingent", rationale="x")
        s.flush()
        with pytest.raises(LetterError):
            generate_letter(s, det)
