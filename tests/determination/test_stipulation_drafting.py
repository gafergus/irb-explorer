"""Draft stipulations from confirmed Stage 4 findings.

Closes the second half of the SME's regression report (final answer packet,
ask 1.1): "It also did not generate any draft stipulations."

The invariant these tests exist to protect: drafting makes the FIRST version
cheaper, and changes nothing about who decides. A draft is not a row, a row is
not a letter, and a letter is not issued until the analyst confirms it.
"""

from __future__ import annotations

from llm_stub import seed_submission

from db.models import (
    Determination,
    Finding,
    FindingStatus,
    ReviewCheck,
    ReviewOutcome,
    Severity,
    StageName,
    Stipulation,
    Submission,
)
from db.session import SessionLocal
from determination.stipulation_drafting import draft_stipulations
from determination.workflow import run_determination
from letters.stipulation_conventions import E2_DEFINED, SME_EXEMPLARS
from review.routing import CHECKS_111, checks_for

REVIEW_TYPE = "convened_other"


def _seed(
    *,
    findings: list[tuple[str, str, str]],
    required_docs_outcome: str = "complete",
    required_docs_reasoning: str | None = None,
) -> str:
    """A completed review with the given (check_id, severity, status) findings."""
    sub_id = seed_submission([], applicable_stage=StageName.REVIEW)
    failing = {check_id for check_id, _, _ in findings}
    with SessionLocal() as s:
        sub = s.get(Submission, sub_id)
        sub.triage_classification = REVIEW_TYPE
        for cid in checks_for(REVIEW_TYPE):
            s.add(
                ReviewCheck(
                    submission_id=sub_id,
                    check_id=cid,
                    outcome=(
                        ReviewOutcome.FAIL_MAJOR.value
                        if cid in failing
                        else ReviewOutcome.PASS.value
                    ),
                    evidence_excerpt="Subjects will undergo a blood draw.",
                    reasoning="y",
                    confidence="high",
                    citation_section_id="45_CFR_46.111(a)(1)",
                )
            )
        s.add(
            ReviewCheck(
                submission_id=sub_id,
                check_id="required_docs",
                outcome=required_docs_outcome,
                reasoning=required_docs_reasoning,
            )
        )
        s.flush()
        for check_id, severity, status in findings:
            check = (
                s.query(ReviewCheck)
                .filter_by(submission_id=sub_id, check_id=check_id)
                .one()
            )
            s.add(
                Finding(
                    submission_id=sub_id,
                    check_id=check_id,
                    review_check_id=check.id,
                    severity=severity,
                    status=status,
                    finding_text=(
                        "The consent form does not describe the risks "
                        "associated with the blood draw"
                    ),
                    evidence_excerpt="Subjects will undergo a blood draw.",
                    citation_section_id="45_CFR_46.116",
                )
            )
        s.commit()
    return sub_id


def test_e2_conventions_are_defined_from_the_sme_exemplars() -> None:
    assert E2_DEFINED is True
    assert len(SME_EXEMPLARS) == 4
    # The exemplars are verbatim SME prose, not engineering paraphrase.
    assert SME_EXEMPLARS[0].startswith("The consent form is missing the risks")
    assert SME_EXEMPLARS[3].startswith("The IFU for the device")


def test_a_kept_finding_produces_a_draft() -> None:
    sub_id = _seed(
        findings=[("informed_consent", Severity.MAJOR.value, FindingStatus.ACCEPTED.value)]
    )
    with SessionLocal() as s:
        drafts = draft_stipulations(s, sub_id)
    assert len(drafts) == 1
    draft = drafts[0]
    assert draft.seq == 1
    assert draft.source_check_id == "informed_consent"
    assert draft.severity == "major"
    # The human citation, never the internal lookup key.
    assert draft.citation == "45 CFR 46.116"
    assert "45_CFR" not in draft.citation


def test_a_rejected_finding_produces_nothing() -> None:
    """The analyst said it was not a deficiency. It cannot become a demand on
    the investigator."""
    sub_id = _seed(
        findings=[("informed_consent", Severity.MAJOR.value, FindingStatus.REJECTED.value)]
    )
    with SessionLocal() as s:
        assert draft_stipulations(s, sub_id) == []


def test_a_pending_finding_produces_nothing() -> None:
    """Nothing is drafted from a finding no analyst has looked at yet."""
    sub_id = _seed(
        findings=[("informed_consent", Severity.MAJOR.value, FindingStatus.PENDING.value)]
    )
    with SessionLocal() as s:
        assert draft_stipulations(s, sub_id) == []


def test_the_analysts_edit_wins_over_the_models_text() -> None:
    sub_id = _seed(
        findings=[("informed_consent", Severity.MAJOR.value, FindingStatus.MODIFIED.value)]
    )
    with SessionLocal() as s:
        finding = s.query(Finding).filter_by(submission_id=sub_id).one()
        finding.modified_text = "The consent form omits the blood draw risks"
        s.commit()
        drafts = draft_stipulations(s, sub_id)
    assert "omits the blood draw risks" in drafts[0].text


def test_drafts_follow_the_regulations_own_order() -> None:
    """A letter that walks the criteria in § 46.111 order is checkable against
    the regulation; one in database order is not."""
    sub_id = _seed(
        findings=[
            ("privacy_confidentiality", Severity.MINOR.value, FindingStatus.ACCEPTED.value),
            ("risks_minimized", Severity.MAJOR.value, FindingStatus.ACCEPTED.value),
            ("informed_consent", Severity.MAJOR.value, FindingStatus.ACCEPTED.value),
        ]
    )
    with SessionLocal() as s:
        drafts = draft_stipulations(s, sub_id)
    ordered = [d.source_check_id for d in drafts]
    assert ordered == sorted(ordered, key=CHECKS_111.index)
    assert [d.seq for d in drafts] == [1, 2, 3]


def test_drafts_read_like_the_sme_exemplars() -> None:
    """Deficiency first, then the request, addressed to the investigator."""
    sub_id = _seed(
        findings=[("informed_consent", Severity.MAJOR.value, FindingStatus.ACCEPTED.value)]
    )
    with SessionLocal() as s:
        text = draft_stipulations(s, sub_id)[0].text
    assert text.startswith("The consent form does not describe")
    assert "Please" in text
    assert text.endswith(".")


def test_a_finding_that_already_asks_is_left_alone() -> None:
    """Exemplar 3 is a question. A draft must not have a demand bolted onto
    prose that already makes one."""
    sub_id = _seed(
        findings=[("informed_consent", Severity.MAJOR.value, FindingStatus.MODIFIED.value)]
    )
    with SessionLocal() as s:
        finding = s.query(Finding).filter_by(submission_id=sub_id).one()
        finding.modified_text = (
            "Will the investigational drug be administered at intervals "
            "consistent with SOC guidelines?"
        )
        s.commit()
        text = draft_stipulations(s, sub_id)[0].text
    assert text.endswith("?")
    assert "Please revise the submission" not in text


def test_missing_required_documents_become_a_stipulation() -> None:
    """The shape of SME exemplar 4 — "The IFU for the device was not included
    in your submission. Please attach it for review." """
    sub_id = _seed(
        findings=[],
        required_docs_outcome="missing_required",
        required_docs_reasoning="Not included: instructions for use.",
    )
    with SessionLocal() as s:
        drafts = draft_stipulations(s, sub_id)
    assert len(drafts) == 1
    assert "instructions for use" in drafts[0].text
    assert "Please attach" in drafts[0].text
    assert drafts[0].source_check_id == "required_docs"
    assert drafts[0].source_finding_id is None


def test_a_complete_submission_drafts_nothing() -> None:
    sub_id = _seed(findings=[])
    with SessionLocal() as s:
        assert draft_stipulations(s, sub_id) == []


def test_drafting_writes_no_rows() -> None:
    """A draft is a proposal. Until the analyst confirms it, the record must
    not contain it — that is the draft-then-confirm rule, and drafting from
    findings does not weaken it."""
    sub_id = _seed(
        findings=[("informed_consent", Severity.MAJOR.value, FindingStatus.ACCEPTED.value)]
    )
    with SessionLocal() as s:
        run_determination(s, sub_id)
        s.commit()
    with SessionLocal() as s:
        drafts = draft_stipulations(s, sub_id)
        assert drafts
        det = s.query(Determination).filter_by(submission_id=sub_id).one()
        assert det.stipulations == []
        assert s.query(Stipulation).count() == 0


def test_drafts_stop_once_the_analyst_has_confirmed_a_set() -> None:
    """Re-proposing over confirmed stipulations would invite an analyst to
    overwrite their own edits."""
    from api.determination import build_state

    sub_id = _seed(
        findings=[("informed_consent", Severity.MAJOR.value, FindingStatus.ACCEPTED.value)]
    )
    with SessionLocal() as s:
        run_determination(s, sub_id)
        s.commit()
    with SessionLocal() as s:
        assert build_state(s, sub_id).draft_stipulations

    with SessionLocal() as s:
        det = s.query(Determination).filter_by(submission_id=sub_id).one()
        s.add(
            Stipulation(
                determination_id=det.id,
                seq=1,
                text="Revise the consent form to add the blood draw risks.",
                citation_section_id="45_CFR_46.116",
            )
        )
        s.commit()
    with SessionLocal() as s:
        state = build_state(s, sub_id)
        assert state.draft_stipulations == []
        assert len(state.stipulations) == 1


def test_no_deadline_is_tracked_per_stipulation() -> None:
    """SME ask 2.1 Q4: "No deadlines are needed for this tool."" """
    columns = {c.name for c in Stipulation.__table__.columns}
    assert not any("due" in c or "deadline" in c for c in columns)
