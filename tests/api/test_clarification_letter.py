"""Sending the clarification, not just recording it.

The text box gave the analyst somewhere to write the question. It did not
give them a way to ask it — the question sat in a database column and the
submission sat with it.

Two ways to send, analyst's choice, because they are different situations. A
quick question to a PI you already have on the phone wants the text box. A
submission with several open questions wants one numbered document in the
IRB's register that the PI can answer item by item and that the record shows
was issued. Both draw on the same text, so neither is a second place to write
the question down.

The load-bearing tests: the letter must never read as a determination, and it
must be a draft until an analyst confirms it.
"""

from __future__ import annotations

import json
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from llm_stub import _SeqProvider, make_factory, seed_submission
from sqlalchemy import select

from app import create_app
from db.models import (
    AuditEvent,
    ClarificationLetter,
    DocumentKind,
    Finding,
    StageName,
    Submission,
)
from db.session import SessionLocal
from review.routing import checks_for
from review.runner import run_review

REVIEW_TYPE = "convened_other"
BASE = "/api/submissions"


def _payload(outcome: str, text: str = "") -> str:
    return json.dumps({
        "outcome": outcome, "finding_text": text,
        "evidence_excerpt": "Subjects will undergo a blood draw.",
        "reasoning": "The criterion is not satisfied.", "confidence": "high",
    })


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app())


def _seed(finding_count: int = 1) -> tuple[str, list[str]]:
    docs = [
        (DocumentKind.COMPLETE_APPLICATION, "app.pdf", "Application."),
        (DocumentKind.PROTOCOL, "p.pdf", "The protocol describes the procedures."),
        (DocumentKind.CONSENT, "c.pdf", "You are invited."),
        (DocumentKind.HIPAA_AUTH, "h.pdf", "HIPAA."),
    ]
    sub_id = seed_submission(docs, applicable_stage=StageName.REVIEW)
    with SessionLocal() as s:
        sub = s.get(Submission, sub_id)
        sub.triage_classification = REVIEW_TYPE
        sub.triage_confirmed_at = datetime.utcnow()
        s.commit()
    route = checks_for(REVIEW_TYPE)
    responses = [_payload("fail_major", "The criterion is not met.")] * finding_count
    responses += [_payload("pass")] * (len(route) - finding_count)
    run_review(
        sub_id,
        provider_factory=make_factory(
            _SeqProvider(responses, default=_payload("pass"))
        ),
    )
    with SessionLocal() as s:
        ids = [
            f.id
            for f in s.scalars(
                select(Finding).where(Finding.submission_id == sub_id)
            ).all()
        ]
    return sub_id, ids


def _ask(client: TestClient, sub: str, fid: str, question: str) -> None:
    r = client.post(
        f"{BASE}/{sub}/review/findings/{fid}/disposition",
        json={
            "action": "needs_clarification",
            "reason_code": "analyst_judgment",
            "clarification_request": question,
        },
    )
    assert r.status_code == 200, r.text


# --- drafting ----------------------------------------------------------------


def test_a_letter_can_be_drafted_from_the_open_questions(
    client: TestClient,
) -> None:
    sub, fids = _seed()
    _ask(client, sub, fids[0], "Please clarify who will obtain consent.")
    r = client.post(f"{BASE}/{sub}/review/clarification-letter")
    assert r.status_code == 201, r.text
    body = r.json()
    assert "Please clarify who will obtain consent." in body["rendered_markdown"]
    assert body["finding_ids"] == [fids[0]]


def test_drafting_with_nothing_to_ask_is_refused(client: TestClient) -> None:
    """Better than an empty letter: say which step is missing."""
    sub, _fids = _seed()
    r = client.post(f"{BASE}/{sub}/review/clarification-letter")
    assert r.status_code == 409
    assert "nothing to ask" in r.json()["detail"]


def test_the_questions_are_numbered_in_order(client: TestClient) -> None:
    sub, fids = _seed(finding_count=2)
    _ask(client, sub, fids[0], "First question.")
    _ask(client, sub, fids[1], "Second question.")
    md = client.post(f"{BASE}/{sub}/review/clarification-letter").json()[
        "rendered_markdown"
    ]
    assert "1. First question." in md
    assert "2. Second question." in md
    assert md.index("1. First question.") < md.index("2. Second question.")


def test_the_letter_carries_the_question_not_the_finding(
    client: TestClient,
) -> None:
    """The finding is the internal statement of a possible deficiency, written
    for the Board. A submission under review has not been found deficient, and
    the investigator must not be told otherwise."""
    sub, fids = _seed()
    _ask(client, sub, fids[0], "Please confirm the storage location.")
    md = client.post(f"{BASE}/{sub}/review/clarification-letter").json()[
        "rendered_markdown"
    ]
    assert "Please confirm the storage location." in md
    assert "The criterion is not met." not in md


def test_the_letter_says_it_is_not_a_determination(client: TestClient) -> None:
    """The one thing this letter must never do is imply a conclusion."""
    sub, fids = _seed()
    _ask(client, sub, fids[0], "A question.")
    md = client.post(f"{BASE}/{sub}/review/clarification-letter").json()[
        "rendered_markdown"
    ]
    assert "not a determination" in md.lower()


def test_redrafting_replaces_the_draft_rather_than_accumulating(
    client: TestClient,
) -> None:
    """A draft is a snapshot of the open questions at a moment. Once another
    question is added, the old draft describes a set that no longer exists."""
    sub, fids = _seed(finding_count=2)
    _ask(client, sub, fids[0], "First question.")
    client.post(f"{BASE}/{sub}/review/clarification-letter")
    _ask(client, sub, fids[1], "Second question.")
    client.post(f"{BASE}/{sub}/review/clarification-letter")

    with SessionLocal() as s:
        drafts = s.scalars(
            select(ClarificationLetter).where(
                ClarificationLetter.submission_id == sub,
                ClarificationLetter.confirmed_at.is_(None),
            )
        ).all()
        assert len(drafts) == 1
        assert "Second question." in drafts[0].rendered_markdown


# --- draft, then confirm -----------------------------------------------------


def test_a_new_letter_is_a_draft(client: TestClient) -> None:
    """CLAUDE.md: letters are drafts until an analyst confirms."""
    sub, fids = _seed()
    _ask(client, sub, fids[0], "A question.")
    body = client.post(f"{BASE}/{sub}/review/clarification-letter").json()
    assert body["confirmed_at"] is None


def test_confirming_issues_it(client: TestClient) -> None:
    sub, fids = _seed()
    _ask(client, sub, fids[0], "A question.")
    client.post(f"{BASE}/{sub}/review/clarification-letter")
    r = client.post(f"{BASE}/{sub}/review/clarification-letter/confirm")
    assert r.status_code == 200, r.text
    assert r.json()["confirmed_at"] is not None
    with SessionLocal() as s:
        letter = s.scalars(select(ClarificationLetter)).one()
        assert letter.blob_ref, "a confirmed letter is written to storage"


def test_confirming_without_a_draft_is_refused(client: TestClient) -> None:
    sub, _fids = _seed()
    assert (
        client.post(f"{BASE}/{sub}/review/clarification-letter/confirm").status_code
        == 404
    )


def test_a_letter_is_issued_once(client: TestClient) -> None:
    """A second stamp would move the date on a document the PI already has."""
    sub, fids = _seed()
    _ask(client, sub, fids[0], "A question.")
    client.post(f"{BASE}/{sub}/review/clarification-letter")
    client.post(f"{BASE}/{sub}/review/clarification-letter/confirm")
    assert (
        client.post(f"{BASE}/{sub}/review/clarification-letter/confirm").status_code
        == 404
    )


def test_confirming_never_touches_an_issued_letter(client: TestClient) -> None:
    """Re-drafting deletes drafts. It must not delete what was sent."""
    sub, fids = _seed(finding_count=2)
    _ask(client, sub, fids[0], "First question.")
    client.post(f"{BASE}/{sub}/review/clarification-letter")
    client.post(f"{BASE}/{sub}/review/clarification-letter/confirm")

    _ask(client, sub, fids[1], "Second question.")
    client.post(f"{BASE}/{sub}/review/clarification-letter")

    with SessionLocal() as s:
        letters = s.scalars(select(ClarificationLetter)).all()
        assert len(letters) == 2
        assert sum(1 for x in letters if x.confirmed_at is not None) == 1


# --- the trail ---------------------------------------------------------------


def test_draft_and_issue_are_two_separate_events(client: TestClient) -> None:
    """Who drafted it and who sent it are different facts."""
    sub, fids = _seed()
    _ask(client, sub, fids[0], "A question.")
    client.post(f"{BASE}/{sub}/review/clarification-letter")
    client.post(f"{BASE}/{sub}/review/clarification-letter/confirm")
    with SessionLocal() as s:
        types = [
            e.event_type
            for e in s.scalars(
                select(AuditEvent).where(AuditEvent.submission_id == sub)
            ).all()
        ]
    assert "review.clarification_letter_drafted" in types
    assert "review.clarification_letter_confirmed" in types


# --- state -------------------------------------------------------------------


def test_state_reports_how_many_questions_are_open(client: TestClient) -> None:
    sub, fids = _seed(finding_count=2)
    body = client.get(f"{BASE}/{sub}/review/clarification-letter").json()
    assert body["open_question_count"] == 0
    assert body["letter"] is None

    _ask(client, sub, fids[0], "A question.")
    body = client.get(f"{BASE}/{sub}/review/clarification-letter").json()
    assert body["open_question_count"] == 1
