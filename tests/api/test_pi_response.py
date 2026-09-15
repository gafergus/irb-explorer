"""After the letter: record the PI's response, and have the model review it.

SME round two, item 3 (2026-09-14). The two post-letter actions are the
analyst's — close the study, or push through the PI's response — and the
second opens the door to the model's re-review. Both are refused before a
letter is confirmed: nothing has been issued for a PI to respond to.
"""

from __future__ import annotations

import functools
import json
from pathlib import Path

import pytest
from llm_stub import _SeqProvider, make_factory, seed_submission
from sqlalchemy import select

from auth.roles import Module, ModuleRole
from db.models import (
    DeidStatus,
    Determination,
    Document,
    DocumentKind,
    Finding,
    FindingStatus,
    ParseStatus,
    ReviewCheck,
    ReviewOutcome,
    Revision,
    Severity,
    StageName,
    Stipulation,
    Submission,
)
from db.session import SessionLocal
from determination.workflow import record_decision, run_determination
from letters.generator import confirm_letter, generate_letter
from review.routing import checks_for
from submission_text import assemble_submission_text

REVIEW_TYPE = "convened_other"
MEMBER = {Module.IRB_REVIEW: ModuleRole.ANALYST}
SYNTHETIC = Path(__file__).resolve().parents[1] / "fixtures" / "synthetic_phi" / "clinical_excerpt.md"


def _docs():
    return [
        (DocumentKind.COMPLETE_APPLICATION, "app.pdf", "Full IRB application."),
        (DocumentKind.PROTOCOL, "protocol.pdf", "The protocol describes the study procedures."),
        (DocumentKind.CONSENT, "consent.pdf", "You are invited to participate."),
    ]


def _contingent(*, letter_confirmed: bool) -> str:
    """Complete review, one accepted major finding, contingent, one sourced
    stipulation, letter drafted (and confirmed if asked)."""
    sub_id = seed_submission(_docs(), applicable_stage=StageName.REVIEW)
    failing = checks_for(REVIEW_TYPE)[0]
    with SessionLocal() as s:
        s.get(Submission, sub_id).triage_classification = REVIEW_TYPE
        for cid in checks_for(REVIEW_TYPE):
            s.add(
                ReviewCheck(
                    submission_id=sub_id,
                    check_id=cid,
                    outcome=ReviewOutcome.FAIL_MAJOR.value if cid == failing else "pass",
                    citation_section_id="45_CFR_46.111(a)(1)",
                )
            )
        s.add(ReviewCheck(submission_id=sub_id, check_id="required_docs", outcome="complete"))
        s.flush()
        check = s.query(ReviewCheck).filter_by(submission_id=sub_id, check_id=failing).one()
        finding = Finding(
            submission_id=sub_id,
            check_id=failing,
            review_check_id=check.id,
            severity=Severity.MAJOR.value,
            status=FindingStatus.ACCEPTED.value,
            finding_text="deficient",
            citation_section_id="45_CFR_46.111(a)(1)",
        )
        s.add(finding)
        s.flush()
        run_determination(s, sub_id)
        det = s.query(Determination).filter_by(submission_id=sub_id).one()
        s.add(
            Stipulation(
                determination_id=det.id,
                seq=1,
                text="Address it.",
                citation_section_id="45_CFR_46.111(a)(1)",
                source_check_id=failing,
                source_finding_id=finding.id,
            )
        )
        record_decision(s, sub_id, outcome="contingent", rationale="deficient")
        s.flush()
        generate_letter(s, det)
        if letter_confirmed:
            confirm_letter(s, det.letters[0])
        s.commit()
    return sub_id


@pytest.fixture
def no_pipeline(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record which documents the endpoint queued for parse + de-id."""
    from api import determination as det_api

    queued: list[str] = []
    monkeypatch.setattr(det_api, "parse_and_deidentify", queued.append)
    return queued


def _upload(client, sub_id: str, *, kinds: list[str] | None = None, n: int = 1):
    files = [
        ("files", (f"response-{i}.md", b"# Response\n\nWe revised the risks section.", "text/markdown"))
        for i in range(n)
    ]
    data: dict = {"summary": "PI revised the protocol."}
    if kinds is not None:
        data["kinds"] = kinds
    return client.post(
        f"/api/submissions/{sub_id}/determination/revision/pi-response",
        files=files,
        data=data,
    )


# --- the two doors open only after a confirmed letter -------------------------


def test_state_says_when_the_letter_is_confirmed(client_factory) -> None:
    c = client_factory(module_roles=MEMBER)
    before = _contingent(letter_confirmed=False)
    after = _contingent(letter_confirmed=True)
    assert c.get(f"/api/submissions/{before}/determination").json()["letter_confirmed"] is False
    body = c.get(f"/api/submissions/{after}/determination").json()
    assert body["letter_confirmed"] is True
    assert body["study_status"] == "active"
    assert body["study_id"]


def test_pi_response_is_refused_before_the_letter_is_confirmed(
    client_factory, no_pipeline
) -> None:
    c = client_factory(module_roles=MEMBER)
    sub_id = _contingent(letter_confirmed=False)
    r = _upload(c, sub_id)
    assert r.status_code == 409, r.text
    assert "letter" in r.json()["detail"]
    assert no_pipeline == []


def test_pi_response_needs_a_member_of_irb_review(client_factory, no_pipeline) -> None:
    c = client_factory(module_roles={})
    sub_id = _contingent(letter_confirmed=True)
    assert _upload(c, sub_id).status_code == 404


# --- recording the response -------------------------------------------------


def test_pi_response_opens_a_tagged_revision_and_queues_its_documents(
    client_factory, no_pipeline
) -> None:
    c = client_factory(module_roles=MEMBER)
    sub_id = _contingent(letter_confirmed=True)

    r = _upload(c, sub_id, kinds=["protocol", "other"], n=2)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["revision_cycle"] == 1
    (rev,) = body["revisions"]
    assert rev["kind"] == "pi_response"
    assert rev["pi_response"] == "PI revised the protocol."
    assert [d["kind"] for d in rev["documents"]] == ["protocol", "other"]
    assert rev["review"]["documents_processing"] is True
    assert rev["review"]["documents_readable"] == 0

    with SessionLocal() as s:
        docs = s.scalars(select(Document).where(Document.revision_id == rev["id"])).all()
    assert len(docs) == 2
    assert all(d.parse_status == ParseStatus.PENDING.value for d in docs)
    # Every response document goes through parse + de-identification.
    assert sorted(no_pipeline) == sorted(d.id for d in docs)


def test_pi_response_documents_parse_and_deidentify(
    client_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real pipeline, with only the de-id verification call stubbed."""
    from deidentify import llm_verification
    from tests.deidentify.test_audit_logging import _stub_call

    import pipeline

    monkeypatch.setattr(
        pipeline,
        "verify_with_llm",
        functools.partial(llm_verification.verify_with_llm, call_fn=_stub_call),
    )
    c = client_factory(module_roles=MEMBER)
    sub_id = _contingent(letter_confirmed=True)
    r = c.post(
        f"/api/submissions/{sub_id}/determination/revision/pi-response",
        files=[("files", ("response.md", SYNTHETIC.read_bytes(), "text/markdown"))],
        data={"kinds": ["protocol"]},
    )
    assert r.status_code == 200, r.text
    rev_id = r.json()["revisions"][0]["id"]

    with SessionLocal() as s:
        doc = s.scalars(select(Document).where(Document.revision_id == rev_id)).one()
        assert doc.parse_status == ParseStatus.DONE.value
        assert doc.deid_status == DeidStatus.DONE.value
        assert (doc.presidio_span_count or 0) > 0, "the response named people; they are gone"
        text = assemble_submission_text(s, sub_id)
    assert "PI response, cycle 1" in text

    state = c.get(f"/api/submissions/{sub_id}/determination").json()
    review = state["revisions"][0]["review"]
    assert review["documents_processing"] is False
    assert review["documents_readable"] == 1


def test_pi_response_refuses_mismatched_kinds_and_no_files(client_factory, no_pipeline) -> None:
    c = client_factory(module_roles=MEMBER)
    sub_id = _contingent(letter_confirmed=True)
    assert _upload(c, sub_id, kinds=["protocol", "consent"], n=1).status_code == 400
    assert _upload(c, sub_id, kinds=["not-a-kind"], n=1).status_code == 400


# --- the model reviews it ---------------------------------------------------


def _make_readable(rev_id: str, text: str = "Revised: risks are now minimised.") -> None:
    from ingest.storage import write_deidentified

    with SessionLocal() as s:
        for doc in s.scalars(select(Document).where(Document.revision_id == rev_id)).all():
            locator = write_deidentified(
                doc.submission_id,
                doc.id,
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
            doc.parse_status = ParseStatus.DONE.value
            doc.deid_status = DeidStatus.DONE.value
            doc.deidentified_path = locator
        s.commit()


def test_review_is_refused_while_documents_are_processing(client_factory, no_pipeline) -> None:
    c = client_factory(module_roles=MEMBER)
    sub_id = _contingent(letter_confirmed=True)
    rev_id = _upload(c, sub_id).json()["revisions"][0]["id"]
    r = c.post(f"/api/submissions/{sub_id}/revisions/{rev_id}/review")
    assert r.status_code == 409
    assert "still being parsed" in r.json()["detail"]


def test_review_runs_only_the_originating_check_and_proposes(
    client_factory, no_pipeline, monkeypatch: pytest.MonkeyPatch
) -> None:
    from api import determination as det_api

    failing = checks_for(REVIEW_TYPE)[0]
    stub = _SeqProvider([], default=json.dumps(
        {
            "outcome": "pass",
            "finding_text": "",
            "evidence_excerpt": "The protocol describes the study procedures.",
            "reasoning": "Now met.",
            "confidence": "high",
        }
    ))
    monkeypatch.setattr(
        det_api,
        "run_revision_review_and_release",
        functools.partial(
            det_api.run_revision_review_and_release, provider_factory=make_factory(stub)
        ),
    )
    c = client_factory(module_roles=MEMBER)
    sub_id = _contingent(letter_confirmed=True)
    rev_id = _upload(c, sub_id).json()["revisions"][0]["id"]
    _make_readable(rev_id)

    r = c.post(f"/api/submissions/{sub_id}/revisions/{rev_id}/review")
    assert r.status_code == 202, r.text
    assert r.json() == {"status": "queued"}
    assert len(stub.calls) == 1  # TestClient runs the background task inline

    state = c.get(f"/api/submissions/{sub_id}/determination").json()
    (stip,) = state["stipulations"]
    assert stip["proposed_adequacy"] == "adequate"
    assert stip["proposed_from_check_id"] == failing
    assert stip["proposed_check_outcome"] == "pass"
    assert stip["adequacy"] is None  # proposed, not marked
    assert state["all_stipulations_adequate"] is False
    review = state["revisions"][0]["review"]
    assert [chk["check_id"] for chk in review["checks"]] == [failing]
    assert review["findings"] == []
    assert review["reviewed_at"] is not None
    assert review["running"] is False

    # The analyst confirms it through the same route as before ...
    r = c.post(
        f"/api/submissions/{sub_id}/determination/stipulations/{stip['id']}/adequacy",
        json={"adequacy": "adequate"},
    )
    assert r.status_code == 200
    assert r.json()["all_stipulations_adequate"] is True
    # ... and only then can the study be approved.
    r = c.post(f"/api/submissions/{sub_id}/determination/finalize", json={"outcome": "approved"})
    assert r.status_code == 200, r.text
    assert r.json()["outcome"] == "approved"


def test_review_refuses_a_closed_cycle_and_a_double_click(
    client_factory, no_pipeline, monkeypatch: pytest.MonkeyPatch
) -> None:
    import run_progress as progress
    from api import determination as det_api
    from review.revision_runner import PROGRESS_STAGE

    c = client_factory(module_roles=MEMBER)
    sub_id = _contingent(letter_confirmed=True)
    first = _upload(c, sub_id).json()["revisions"][0]["id"]
    _make_readable(first)
    second = _upload(c, sub_id).json()["revisions"][1]["id"]
    _make_readable(second)

    r = c.post(f"/api/submissions/{sub_id}/revisions/{first}/review")
    assert r.status_code == 409 and "closed" in r.json()["detail"]

    monkeypatch.setattr(det_api, "run_revision_review_and_release", lambda *a, **k: None)
    progress.begin(PROGRESS_STAGE, sub_id)
    r = c.post(f"/api/submissions/{sub_id}/revisions/{second}/review")
    assert r.status_code == 409 and "already in progress" in r.json()["detail"]
    state = c.get(f"/api/submissions/{sub_id}/determination").json()
    assert state["revisions"][1]["review"]["running"] is True
    assert state["revisions"][0]["review"]["running"] is False
    progress.end(PROGRESS_STAGE, sub_id)

    r = c.post(f"/api/submissions/{sub_id}/revisions/{second}/review")
    assert r.status_code == 202


def test_review_404s_for_a_revision_of_another_submission(client_factory, no_pipeline) -> None:
    c = client_factory(module_roles=MEMBER)
    a = _contingent(letter_confirmed=True)
    b = _contingent(letter_confirmed=True)
    rev_of_a = _upload(c, a).json()["revisions"][0]["id"]
    assert c.post(f"/api/submissions/{b}/revisions/{rev_of_a}/review").status_code == 404


def test_the_stage_4_view_does_not_show_the_re_review(
    client_factory, no_pipeline, monkeypatch: pytest.MonkeyPatch
) -> None:
    from api import determination as det_api

    stub = _SeqProvider([], default=json.dumps(
        {
            "outcome": "fail_major",
            "finding_text": "Still deficient.",
            "evidence_excerpt": "The protocol describes the study procedures.",
            "reasoning": "Not yet.",
            "confidence": "high",
        }
    ))
    monkeypatch.setattr(
        det_api,
        "run_revision_review_and_release",
        functools.partial(
            det_api.run_revision_review_and_release, provider_factory=make_factory(stub)
        ),
    )
    c = client_factory(module_roles=MEMBER)
    sub_id = _contingent(letter_confirmed=True)
    rev_id = _upload(c, sub_id).json()["revisions"][0]["id"]
    _make_readable(rev_id)
    assert c.post(f"/api/submissions/{sub_id}/revisions/{rev_id}/review").status_code == 202

    stage4 = c.get(f"/api/submissions/{sub_id}/review").json()
    assert stage4["completion"]["complete"] is True
    assert stage4["completion"]["findings_pending"] == 0
    assert len(stage4["findings"]) == 1  # the original accepted one only
    state = c.get(f"/api/submissions/{sub_id}/determination").json()
    review = state["revisions"][0]["review"]
    assert [f["status"] for f in review["findings"]] == ["pending"]
    assert state["stipulations"][0]["proposed_adequacy"] == "inadequate"
