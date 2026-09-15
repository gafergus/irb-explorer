"""A closed study is done. Stage 5 refuses to move it.

Functional test W6 (2026-09-15): ``POST /api/studies/{id}/close`` (200), then
``POST .../determination/finalize {outcome: approved}`` -- 200, the outcome
moved contingent -> approved, and ``determination.finalized`` was written
after ``study.closed``. Closure starts the OHRP retention clock (45 CFR
46.115(b)); a determination that changes after it makes the closed record
say something it did not say when the clock started.

Every Stage 5 write that moves the determination refuses a closed study with
409: finalize, a resubmission, the PI's response, and the model's re-review.
There is no reopen, and the 409 says so -- an analyst who closed the wrong
study should learn from the refusal what their options are, not from a
support ticket. ``close`` itself is untouched.
"""

from __future__ import annotations

import pytest
from llm_stub import _SeqProvider, make_factory
from sqlalchemy import select

from auth.roles import Module, ModuleRole
from db.models import (
    AuditEvent,
    DeidStatus,
    Determination,
    Document,
    DocumentKind,
    ParseStatus,
    Revision,
    Stipulation,
    Submission,
)
from db.session import SessionLocal
from determination.workflow import mark_stipulation_adequacy, record_revision
from tests.api.test_pi_response import _contingent

MEMBER = {Module.IRB_REVIEW: ModuleRole.ANALYST}


def _study_id(sub_id: str) -> str:
    with SessionLocal() as s:
        return s.get(Submission, sub_id).study_id


def _close(client, sub_id: str) -> None:
    r = client.post(f"/api/studies/{_study_id(sub_id)}/close")
    assert r.status_code == 200, r.text


def _ready_to_finalize(sub_id: str) -> None:
    """A revision recorded and every stipulation adequate -- the state in
    which finalize would otherwise succeed."""
    with SessionLocal() as s:
        det = s.query(Determination).filter_by(submission_id=sub_id).one()
        record_revision(s, sub_id, pi_response="Revised as asked.")
        for stip in s.query(Stipulation).filter_by(determination_id=det.id).all():
            mark_stipulation_adequacy(s, sub_id, stipulation_id=stip.id, adequacy="adequate")
        s.commit()


def _assert_closed_refusal(r, sub_id: str) -> None:
    assert r.status_code == 409, r.text
    detail = r.json()["detail"]
    assert _study_id(sub_id) in detail, "the refusal names the study"
    assert "closed" in detail
    assert "reopen" in detail.lower(), "and says there is no reopen"


# --- finalize: the sequence the functional test ran --------------------------


def test_finalize_refuses_a_closed_study(client_factory) -> None:
    c = client_factory(module_roles=MEMBER)
    sub_id = _contingent(letter_confirmed=True)
    _ready_to_finalize(sub_id)
    _close(c, sub_id)

    r = c.post(f"/api/submissions/{sub_id}/determination/finalize", json={"outcome": "approved"})
    _assert_closed_refusal(r, sub_id)

    with SessionLocal() as s:
        det = s.query(Determination).filter_by(submission_id=sub_id).one()
        assert det.outcome == "contingent", "the outcome did not move"
        events = s.scalars(
            select(AuditEvent).where(AuditEvent.event_type == "determination.finalized")
        ).all()
        assert events == []


def test_finalize_still_works_on_an_open_study(client_factory) -> None:
    """The guard is on closure, not on finalize."""
    c = client_factory(module_roles=MEMBER)
    sub_id = _contingent(letter_confirmed=True)
    _ready_to_finalize(sub_id)
    r = c.post(f"/api/submissions/{sub_id}/determination/finalize", json={"outcome": "approved"})
    assert r.status_code == 200, r.text
    assert r.json()["outcome"] == "approved"


# --- the other three writers ------------------------------------------------


def test_a_resubmission_refuses_a_closed_study(client_factory) -> None:
    c = client_factory(module_roles=MEMBER)
    sub_id = _contingent(letter_confirmed=True)
    _close(c, sub_id)
    r = c.post(
        f"/api/submissions/{sub_id}/determination/revision",
        json={"pi_response": "Here is the revision."},
    )
    _assert_closed_refusal(r, sub_id)
    with SessionLocal() as s:
        assert s.scalars(select(Revision)).all() == []


def test_the_pi_response_refuses_a_closed_study(client_factory, monkeypatch) -> None:
    from api import determination as det_api

    queued: list[str] = []
    monkeypatch.setattr(det_api, "parse_and_deidentify", queued.append)

    c = client_factory(module_roles=MEMBER)
    sub_id = _contingent(letter_confirmed=True)
    _close(c, sub_id)
    r = c.post(
        f"/api/submissions/{sub_id}/determination/revision/pi-response",
        files=[("files", ("response.md", b"# Response", "text/markdown"))],
        data={"summary": "PI revised the protocol."},
    )
    _assert_closed_refusal(r, sub_id)
    assert queued == [], "no document was attached or queued"
    with SessionLocal() as s:
        assert s.scalars(select(Revision)).all() == []


def test_the_re_review_refuses_a_closed_study(client_factory, monkeypatch) -> None:
    """A re-review is model calls against a determination that cannot
    change; refused before the claim, so nothing is queued and no LLM call
    is made."""
    from api import determination as det_api

    stub = _SeqProvider(default="{}")
    monkeypatch.setattr("llm.client._default_provider_factory", make_factory(stub))
    queued: list[tuple] = []
    monkeypatch.setattr(
        det_api, "run_revision_review_and_release", lambda *a: queued.append(a)
    )

    c = client_factory(module_roles=MEMBER)
    sub_id = _contingent(letter_confirmed=True)
    with SessionLocal() as s:
        det = record_revision(s, sub_id, pi_response="Revised.", kind="pi_response")
        revision_id = det.revisions[-1].id
        s.add(
            Document(
                submission_id=sub_id,
                revision_id=revision_id,
                kind=DocumentKind.PROTOCOL,
                filename="revised.pdf",
                original_path="unused",
                parse_status=ParseStatus.DONE,
                deid_status=DeidStatus.DONE,
            )
        )
        s.commit()
    _close(c, sub_id)

    r = c.post(f"/api/submissions/{sub_id}/revisions/{revision_id}/review")
    _assert_closed_refusal(r, sub_id)
    assert queued == []
    assert stub.calls == []


# --- the workflow refuses too, not only the routes ---------------------------


def test_the_workflow_functions_refuse_a_closed_study_themselves() -> None:
    """A second caller of `finalize_after_revision` or `record_revision` --
    a future endpoint, a script -- must hit the same wall the route does."""
    from db.models import Study, StudyStatus
    from determination.workflow import StudyClosedError, finalize_after_revision

    sub_id = _contingent(letter_confirmed=True)
    _ready_to_finalize(sub_id)
    with SessionLocal() as s:
        s.get(Study, _study_id(sub_id)).status = StudyStatus.CLOSED
        s.commit()
    with SessionLocal() as s, pytest.raises(StudyClosedError):
        finalize_after_revision(s, sub_id, outcome="approved")
    with SessionLocal() as s, pytest.raises(StudyClosedError):
        record_revision(s, sub_id, pi_response="Again.")
