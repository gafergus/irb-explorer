"""The model re-reviews a PI response inside Stage 5 (SME round two, item 3).

    "if an analyst wants VIA to review the response from the PI, he/she
    should be able to do that."

Stubbed providers throughout. What is pinned here:

- exactly the checks whose findings produced the open stipulations are
  re-run, and no others;
- the re-run bypasses the gateway cache — new material is a deliberate
  re-ask, never a replay;
- the results land as a second set linked to the revision and leave the
  Stage 4 set, its completion and the suggested outcome untouched;
- adequacy is PROPOSED per stipulation, never marked, and
  `finalize_after_revision` still refuses until the analyst confirms.
"""

from __future__ import annotations

import json
import uuid

import pytest
from llm_stub import _SeqProvider, make_factory, seed_submission
from sqlalchemy import select

from db.models import (
    AuditEvent,
    DeidStatus,
    Determination,
    Document,
    DocumentKind,
    Finding,
    FindingStatus,
    ReviewCheck,
    ReviewOutcome,
    Revision,
    RevisionKind,
    Severity,
    StageName,
    Stipulation,
    Submission,
)
from db.session import SessionLocal
from determination.workflow import (
    RevisionError,
    finalize_after_revision,
    latest_revision,
    record_decision,
    record_revision,
    run_determination,
)
from ingest.storage import write_deidentified
from review.decisions import review_completion_state
from review.revision_runner import (
    PROGRESS_STAGE,
    RevisionReviewError,
    run_revision_review,
)
from review.routing import checks_for

REVIEW_TYPE = "convened_other"


def _payload(outcome: str, finding_text: str = "") -> str:
    return json.dumps(
        {
            "outcome": outcome,
            "finding_text": finding_text,
            "evidence_excerpt": "The protocol describes the study procedures.",
            "reasoning": "Re-read against the response.",
            "confidence": "high",
        }
    )


_PASS = _payload("pass")
_FAIL = _payload("fail_major", "Still not met.")


def _docs():
    return [
        (DocumentKind.COMPLETE_APPLICATION, "app.pdf", "Full IRB application."),
        (DocumentKind.PROTOCOL, "protocol.pdf", "The protocol describes the study procedures."),
        (DocumentKind.CONSENT, "consent.pdf", "You are invited to participate."),
    ]


def _contingent_submission(*, failing: tuple[str, ...]) -> tuple[str, list[str]]:
    """A complete Stage 4 review with `failing` checks accepted as major
    findings, decided contingent, with one stipulation per finding plus one
    the analyst typed from nothing. Returns (submission_id, stipulation ids)."""
    sub_id = seed_submission(_docs(), applicable_stage=StageName.REVIEW)
    with SessionLocal() as s:
        s.get(Submission, sub_id).triage_classification = REVIEW_TYPE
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
                    citation_section_id="45_CFR_46.111(a)(1)",
                )
            )
        s.add(ReviewCheck(submission_id=sub_id, check_id="required_docs", outcome="complete"))
        s.flush()
        for cid in failing:
            check = s.query(ReviewCheck).filter_by(submission_id=sub_id, check_id=cid).one()
            s.add(
                Finding(
                    submission_id=sub_id,
                    check_id=cid,
                    review_check_id=check.id,
                    severity=Severity.MAJOR.value,
                    status=FindingStatus.ACCEPTED.value,
                    finding_text=f"{cid} deficient",
                    citation_section_id="45_CFR_46.111(a)(1)",
                )
            )
        s.flush()
        run_determination(s, sub_id)
        det = s.query(Determination).filter_by(submission_id=sub_id).one()
        stip_ids: list[str] = []
        for i, cid in enumerate(failing, start=1):
            finding = s.query(Finding).filter_by(submission_id=sub_id, check_id=cid).one()
            stip = Stipulation(
                determination_id=det.id,
                seq=i,
                text=f"Address {cid}.",
                citation_section_id="45_CFR_46.111(a)(1)",
                source_check_id=cid,
                source_finding_id=finding.id,
            )
            s.add(stip)
            s.flush()
            stip_ids.append(stip.id)
        typed = Stipulation(
            determination_id=det.id,
            seq=len(failing) + 1,
            text="Please also update the study title on the application.",
        )
        s.add(typed)
        s.flush()
        stip_ids.append(typed.id)
        record_decision(s, sub_id, outcome="contingent", rationale="deficient")
        s.commit()
    return sub_id, stip_ids


def _pi_response(sub_id: str, text: str = "Revised: risks are now minimised.") -> str:
    """Open a pi_response revision carrying one readable document."""
    with SessionLocal() as s:
        det = record_revision(
            s, sub_id, pi_response="see attached", kind=RevisionKind.PI_RESPONSE.value
        )
        s.commit()
        rev_id = latest_revision(det).id
    doc_id = str(uuid.uuid4())
    locator = write_deidentified(
        sub_id,
        doc_id,
        json.dumps(
            {
                "redacted_text": text,
                "presidio_spans": [],
                "llm_added_spans": [],
                "needs_human_review": False,
                "llm_call_ids": [],
                "error_message": None,
            }
        ),
    )
    with SessionLocal() as s:
        s.add(
            Document(
                id=doc_id,
                submission_id=sub_id,
                kind=DocumentKind.PROTOCOL.value,
                filename="response.pdf",
                original_path="unused",
                deidentified_path=locator,
                deid_status=DeidStatus.DONE.value,
                revision_id=rev_id,
            )
        )
        s.commit()
    return rev_id


def _events(sub_id: str, event_type: str) -> list[AuditEvent]:
    with SessionLocal() as s:
        return s.scalars(
            select(AuditEvent).where(
                AuditEvent.submission_id == sub_id, AuditEvent.event_type == event_type
            )
        ).all()


def _stips(stip_ids: list[str]) -> list[Stipulation]:
    with SessionLocal() as s:
        rows = [s.get(Stipulation, i) for i in stip_ids]
        for r in rows:
            s.expunge(r)
        return rows


# --------------------------------------------------------------------------


def test_reruns_exactly_the_originating_checks_and_no_others() -> None:
    a, b = checks_for(REVIEW_TYPE)[:2]
    sub_id, _ = _contingent_submission(failing=(a, b))
    rev_id = _pi_response(sub_id)
    stub = _SeqProvider([_PASS, _FAIL], default=_PASS)

    run_revision_review(sub_id, rev_id, provider_factory=make_factory(stub))

    # Two calls, one per originating check — not the eight of the route.
    assert len(stub.calls) == 2
    with SessionLocal() as s:
        rerun = s.scalars(
            select(ReviewCheck).where(ReviewCheck.revision_id == rev_id)
        ).all()
    assert {r.check_id for r in rerun} == {a, b}
    # And the model was told what it was reading.
    prompt = stub.calls[0]["messages"][0]["content"]
    assert "PI response, cycle 1" in prompt
    assert "Revised: risks are now minimised." in prompt


def test_results_land_beside_the_stage_4_set_not_in_place_of_it() -> None:
    a, b = checks_for(REVIEW_TYPE)[:2]
    sub_id, _ = _contingent_submission(failing=(a, b))
    rev_id = _pi_response(sub_id)
    stub = _SeqProvider([_PASS, _FAIL], default=_PASS)

    run_revision_review(sub_id, rev_id, provider_factory=make_factory(stub))

    with SessionLocal() as s:
        original_a = s.query(ReviewCheck).filter_by(
            submission_id=sub_id, check_id=a, revision_id=None
        ).one()
        assert original_a.outcome == ReviewOutcome.FAIL_MAJOR.value  # untouched
        original_findings = s.scalars(
            select(Finding).where(Finding.submission_id == sub_id, Finding.revision_id.is_(None))
        ).all()
        assert {f.status for f in original_findings} == {FindingStatus.ACCEPTED.value}
        new_findings = s.scalars(
            select(Finding).where(Finding.revision_id == rev_id)
        ).all()
        assert [f.check_id for f in new_findings] == [b]
        assert new_findings[0].status == FindingStatus.PENDING.value
        # Stage 4 still reads as complete; the re-review is not its business.
        assert review_completion_state(s, sub_id).complete
        assert review_completion_state(s, sub_id).findings_pending == 0


def test_adequacy_is_proposed_not_marked() -> None:
    a, b = checks_for(REVIEW_TYPE)[:2]
    sub_id, stip_ids = _contingent_submission(failing=(a, b))
    rev_id = _pi_response(sub_id)
    stub = _SeqProvider([_PASS, _FAIL], default=_PASS)

    run_revision_review(sub_id, rev_id, provider_factory=make_factory(stub))

    stip_a, stip_b, typed = _stips(stip_ids)
    assert stip_a.proposed_adequacy == "adequate"
    assert stip_a.proposed_from_check_id == a
    assert stip_a.proposed_check_outcome == "pass"
    assert stip_b.proposed_adequacy == "inadequate"
    assert stip_b.proposed_check_outcome == "fail_major"
    # The analyst-typed one traces to no check: nothing is proposed for it.
    assert typed.proposed_adequacy is None
    # And NOTHING is marked. Only the analyst writes `adequacy`.
    assert [s.adequacy for s in (stip_a, stip_b, typed)] == [None, None, None]

    proposed = _events(sub_id, "review.adequacy_proposed")
    assert {(e.payload["stipulation_seq"], e.payload["proposed_adequacy"]) for e in proposed} == {
        (1, "adequate"),
        (2, "inadequate"),
    }
    reviewed = _events(sub_id, "review.revision_reviewed")
    assert len(reviewed) == 1
    assert reviewed[0].payload["revision_id"] == rev_id
    assert set(reviewed[0].payload["checks_rerun"]) == {a, b}
    assert reviewed[0].payload["findings_produced"] == 1


def test_finalize_still_refuses_on_a_proposal_alone() -> None:
    a = checks_for(REVIEW_TYPE)[0]
    sub_id, stip_ids = _contingent_submission(failing=(a,))
    rev_id = _pi_response(sub_id)
    stub = _SeqProvider([_PASS], default=_PASS)
    run_revision_review(sub_id, rev_id, provider_factory=make_factory(stub))

    stip_a, typed = _stips(stip_ids)
    assert stip_a.proposed_adequacy == "adequate"
    with SessionLocal() as s, pytest.raises(RevisionError):
        finalize_after_revision(s, sub_id, outcome="approved")


def test_the_re_review_bypasses_the_cache() -> None:
    a = checks_for(REVIEW_TYPE)[0]
    sub_id, _ = _contingent_submission(failing=(a,))
    rev_id = _pi_response(sub_id)
    stub = _SeqProvider([], default=_PASS)

    run_revision_review(sub_id, rev_id, provider_factory=make_factory(stub))
    run_revision_review(sub_id, rev_id, provider_factory=make_factory(stub))

    # The second run re-asked rather than replaying the recorded answer ...
    assert len(stub.calls) == 2
    # ... and said so.
    assert len(_events(sub_id, "llm.cache_bypassed")) == 1


def test_a_new_cycle_clears_the_last_proposal() -> None:
    a = checks_for(REVIEW_TYPE)[0]
    sub_id, stip_ids = _contingent_submission(failing=(a,))
    rev_id = _pi_response(sub_id)
    run_revision_review(
        sub_id, rev_id, provider_factory=make_factory(_SeqProvider([], default=_PASS))
    )
    assert _stips(stip_ids)[0].proposed_adequacy == "adequate"

    with SessionLocal() as s:
        record_revision(s, sub_id, pi_response="again", kind=RevisionKind.PI_RESPONSE.value)
        s.commit()
    assert _stips(stip_ids)[0].proposed_adequacy is None


def test_refuses_a_revision_with_nothing_readable() -> None:
    a = checks_for(REVIEW_TYPE)[0]
    sub_id, _ = _contingent_submission(failing=(a,))
    with SessionLocal() as s:
        det = record_revision(s, sub_id, pi_response="text only")
        s.commit()
        rev_id = latest_revision(det).id
    with pytest.raises(RevisionReviewError):
        run_revision_review(
            sub_id, rev_id, provider_factory=make_factory(_SeqProvider([], default=_PASS))
        )
    assert _events(sub_id, "review.run_failed")


def test_releases_its_claim_even_when_it_fails() -> None:
    import run_progress as progress

    a = checks_for(REVIEW_TYPE)[0]
    sub_id, _ = _contingent_submission(failing=(a,))
    with SessionLocal() as s:
        det = record_revision(s, sub_id, pi_response="text only")
        s.commit()
        rev_id = latest_revision(det).id
    from review.revision_runner import run_revision_review_and_release

    progress.begin(PROGRESS_STAGE, sub_id)
    with pytest.raises(RevisionReviewError):
        run_revision_review_and_release(
            sub_id, rev_id, provider_factory=make_factory(_SeqProvider([], default=_PASS))
        )
    assert not progress.is_running(PROGRESS_STAGE, sub_id)


def test_a_re_review_finding_is_not_dispositioned() -> None:
    """The analyst's decision on the response is the stipulation's adequacy;
    a re-review finding is the model's reading, shown beside it, and a
    second record of the same decision could only disagree with the first."""
    from review.decisions import FindingDecisionError, decide_finding, reopen_finding

    a, b = checks_for(REVIEW_TYPE)[:2]
    sub_id, _ = _contingent_submission(failing=(a, b))
    rev_id = _pi_response(sub_id)
    run_revision_review(
        sub_id, rev_id, provider_factory=make_factory(_SeqProvider([_PASS, _FAIL], default=_PASS))
    )
    with SessionLocal() as s:
        finding = s.scalars(select(Finding).where(Finding.revision_id == rev_id)).one()
        with pytest.raises(FindingDecisionError, match="re-review"):
            decide_finding(
                s,
                submission_id=sub_id,
                finding_id=finding.id,
                action="accept",
                reason_code=None,
                user_id=None,
            )
        with pytest.raises(FindingDecisionError, match="re-review"):
            reopen_finding(s, submission_id=sub_id, finding_id=finding.id, user_id=None)
