"""'How it will be integrated' — and that integrating it changes behaviour.

The SME's 2026-09-14 ask has two halves. ``test_intake.py`` covers "what was
done". This file covers "how it will be integrated": the screen shows the
exact text a check will be given, the publish step that makes it live is
surfaced with a count, and — because the example set is part of the prompt —
the determinism cache invalidates by construction once it is published.
"""

from __future__ import annotations

import json
from datetime import datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from llm_stub import _SeqProvider, make_factory, seed_submission
from sqlalchemy import select

from api.admin import irb_router as admin_irb_router
from api.admin import router as admin_router
from auth.dependency import AuthUser, get_current_user
from auth.roles import Module, ModuleRole
from db.models import (
    AuditEvent,
    CandidateKind,
    CandidateStatus,
    DocumentKind,
    ElementType,
    ExampleCandidate,
    LLMCall,
    StageName,
    Submission,
    User,
    UserRole,
)
from db.session import SessionLocal
from learning import candidates as candidates_mod
from learning import sets as sets_mod
from llm.prompts.check_shared import render_examples_slot, render_user_prompt
from review.runner import run_review

_CHECK = "data_monitoring"


@pytest.fixture
def client() -> TestClient:
    with SessionLocal() as s:
        if s.get(User, "admin-1") is None:
            s.add(
                User(
                    id="admin-1",
                    subject_id="local:admin",
                    email="reviewer@example.edu",
                    display_name="Reviewer",
                    role=UserRole.ADMIN,
                )
            )
            s.commit()
    app = FastAPI()
    app.include_router(admin_router)
    app.include_router(admin_irb_router)
    app.dependency_overrides[get_current_user] = lambda: AuthUser(
        id="admin-1",
        subject_id="local:admin",
        email="reviewer@example.edu",
        display_name="Reviewer",
        module_roles={Module.IRB_REVIEW: ModuleRole.ADMIN},
    )
    return TestClient(app)


@pytest.fixture(autouse=True)
def _gate_passes(monkeypatch: pytest.MonkeyPatch) -> None:
    class _V:
        presidio_spans: list = []
        llm_added_spans: list = []
        error_message = None
        needs_human_review = False

        def __init__(self, text: str) -> None:
            self.redacted_text = text

    monkeypatch.setattr("learning.promotion.deidentify_text", lambda t: t)
    monkeypatch.setattr(
        "learning.promotion.verify_with_llm", lambda r, submission_id=None: _V(r)
    )


def _pending(
    *, check_id: str = _CHECK, situation: str = "The model said X.", behavior: str = "Say Y."
) -> str:
    with SessionLocal() as s:
        c = candidates_mod.create_candidate(
            s,
            element_type=ElementType.FINDING,
            kind=CandidateKind.FALSE_POSITIVE,
            situation=situation,
            correct_behavior=behavior,
            check_id=check_id,
            user_id_fk="admin-1",
        )
        s.commit()
        return c.id


def _approved(**kw) -> str:
    cid = _pending(**kw)
    with SessionLocal() as s:
        candidates_mod.approve_candidate(s, candidate_id=cid, user_id_fk="admin-1")
        s.commit()
    return cid


# --- the third panel: how it will be integrated -----------------------------


def test_effect_renders_the_example_and_the_whole_slot(client: TestClient) -> None:
    cid = _pending()
    body = client.get(f"/api/admin/learning/candidates/{cid}/effect").json()
    assert body["check_id"] == _CHECK
    assert body["check_label"] == "Adequate provision for monitoring data to ensure subject safety"
    assert body["prompt_id"] == "check_data_monitoring"
    assert body["example_number"] == 1
    assert body["active_example_count"] == 0
    assert body["active_version"] is None
    # The example alone, exactly as render_examples writes it...
    assert body["rendered_example"] == (
        "Example 1 (false_positive):\n  Situation: The model said X.\n  Correct assessment: Say Y."
    )
    # ...and the slot with its fence and guardrail, as the prompt carries it.
    assert body["prompt_slot"].startswith("\n----- INSTITUTIONAL CALIBRATION EXAMPLES")
    assert "not precedent binding" in body["prompt_slot"]
    assert body["rendered_example"] in body["prompt_slot"]
    assert body["prompt_slot"].rstrip().endswith("END INSTITUTIONAL CALIBRATION EXAMPLES -----")


def test_effect_is_what_the_runner_would_inject(client: TestClient) -> None:
    """The load-bearing equality: the slot on screen is a substring of the
    prompt the check would actually be given after approve + publish."""
    cid = _pending()
    shown = client.get(f"/api/admin/learning/candidates/{cid}/effect").json()["prompt_slot"]

    with SessionLocal() as s:
        candidates_mod.approve_candidate(s, candidate_id=cid, user_id_fk="admin-1")
        sets_mod.publish_approved(s, check_id=_CHECK, user_id_fk="admin-1")
        s.commit()
        block, _version, _hash = sets_mod.active_example_block(s, _CHECK)

    prompt = render_user_prompt(
        submission_text="SUB",
        regulation_text="REG",
        corpus_version="0.7.0",
        institution_examples=block,
    )
    assert shown in prompt
    assert render_examples_slot(block) == shown


def test_effect_places_a_new_example_after_the_live_ones(client: TestClient) -> None:
    """With two examples live, a pending third renders as Example 3 and the
    slot shows all three — approving adds, it does not replace."""
    _approved(situation="Live one.")
    _approved(situation="Live two.")
    with SessionLocal() as s:
        sets_mod.publish_approved(s, check_id=_CHECK, user_id_fk="admin-1")
        s.commit()
    cid = _pending(situation="Third.")
    body = client.get(f"/api/admin/learning/candidates/{cid}/effect").json()
    assert body["example_number"] == 3
    assert body["active_example_count"] == 2
    assert body["active_version"] == "1"
    assert body["rendered_example"].startswith("Example 1 ")  # alone, it is Example 1
    assert "Example 3 (false_positive):\n  Situation: Third." in body["prompt_slot"]
    assert "Live one." in body["prompt_slot"] and "Live two." in body["prompt_slot"]


def test_effect_says_whether_the_text_is_final(client: TestClient) -> None:
    """A hand-written candidate is de-identified at approval, which can
    change it; one cleared at intake is already what would be published."""
    cid = _pending()
    assert client.get(f"/api/admin/learning/candidates/{cid}/effect").json()["de_identified"] is False
    with SessionLocal() as s:
        s.get(ExampleCandidate, cid).phi_gate_passed = True
        s.commit()
    assert client.get(f"/api/admin/learning/candidates/{cid}/effect").json()["de_identified"] is True


def test_effect_404s_on_an_unknown_candidate(client: TestClient) -> None:
    assert client.get("/api/admin/learning/candidates/nope/effect").status_code == 404


# --- publishing is a separate step, surfaced with a count -------------------


def test_publishable_counts_approvals_that_are_not_live(client: TestClient) -> None:
    assert client.get("/api/admin/learning/publishable").json() == []
    _approved()
    _approved(situation="Another.")
    _pending(situation="Still pending.")
    _approved(check_id="informed_consent", situation="Consent one.")
    body = client.get("/api/admin/learning/publishable").json()
    assert [(r["check_id"], r["unpublished_approved"]) for r in body] == [
        (_CHECK, 2),
        ("informed_consent", 1),
    ]
    assert body[0]["active_version"] is None
    assert body[0]["check_label"].startswith("Adequate provision")


def test_publish_approved_keeps_the_live_set_and_adds_the_new(client: TestClient) -> None:
    first = _approved(situation="First.")
    r1 = client.post(f"/api/admin/learning/sets/{_CHECK}/publish-approved")
    assert r1.status_code == 201, r1.text
    assert r1.json()["version"] == 1 and r1.json()["example_count"] == 1

    second = _approved(situation="Second.")
    r2 = client.post(f"/api/admin/learning/sets/{_CHECK}/publish-approved")
    assert r2.status_code == 201
    assert r2.json()["version"] == 2 and r2.json()["example_count"] == 2
    assert "First." in r2.json()["rendered_block"]
    assert "Second." in r2.json()["rendered_block"]

    assert client.get("/api/admin/learning/publishable").json() == []
    with SessionLocal() as s:
        for cid in (first, second):
            c = s.get(ExampleCandidate, cid)
            assert c.promoted_to == "example_set"
            assert c.promoted_ref_id == r2.json()["id"]


def test_publish_approved_with_nothing_waiting_is_422(client: TestClient) -> None:
    resp = client.post(f"/api/admin/learning/sets/{_CHECK}/publish-approved")
    assert resp.status_code == 422
    assert "nothing approved and unpublished" in resp.json()["detail"]


# --- rejection records the reason and the actor snapshot --------------------


def test_rejection_records_reason_and_actor_snapshot(client: TestClient) -> None:
    cid = _pending()
    resp = client.post(
        f"/api/admin/learning/candidates/{cid}/reject", json={"reason_code": "duplicate"}
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "rejected"
    assert body["review_reason_code"] == "duplicate"
    assert body["reviewed_by_name"] == "Reviewer"
    assert body["reviewed_at"] is not None
    with SessionLocal() as s:
        row = s.get(ExampleCandidate, cid)
        assert row.reviewed_by == "admin-1"
        assert row.reviewed_by_name == "Reviewer"
        (event,) = s.scalars(
            select(AuditEvent).where(AuditEvent.event_type == "learning.candidate_rejected")
        ).all()
        assert event.payload["reason_code"] == "duplicate"
        assert event.user_id_fk == "admin-1"
        assert "The model said" not in json.dumps(event.payload)


def test_approval_records_the_actor_snapshot(client: TestClient) -> None:
    cid = _pending()
    body = client.post(f"/api/admin/learning/candidates/{cid}/approve").json()
    assert body["status"] == "approved"
    assert body["reviewed_by_name"] == "Reviewer"


# --- behaviour actually changes ------------------------------------------------


_DOCS = [
    (DocumentKind.COMPLETE_APPLICATION, "app.pdf", "Full IRB application."),
    (DocumentKind.PROTOCOL, "protocol.pdf", "The protocol describes the study procedures."),
    (DocumentKind.CONSENT, "consent.pdf", "You are invited to participate."),
    (DocumentKind.HIPAA_AUTH, "hipaa.pdf", "HIPAA authorization."),
]
_PASS = json.dumps(
    {
        "outcome": "pass",
        "finding_text": "",
        "evidence_excerpt": "The protocol describes the study procedures.",
        "reasoning": "Satisfied.",
        "confidence": "high",
    }
)


def _run_exempt_review() -> str:
    sub_id = seed_submission(_DOCS, applicable_stage=StageName.REVIEW)
    with SessionLocal() as s:
        sub = s.get(Submission, sub_id)
        sub.triage_classification = "exempt"
        sub.triage_confirmed_at = datetime.utcnow()
        s.commit()
    run_review(sub_id, provider_factory=make_factory(_SeqProvider([], default=_PASS)))
    return sub_id


def _call_for(sub_id: str, check_id: str) -> LLMCall:
    with SessionLocal() as s:
        call = s.scalars(
            select(LLMCall).where(
                LLMCall.submission_id == sub_id,
                LLMCall.prompt_id == f"check_{check_id}",
            )
        ).first()
        assert call is not None
        s.expunge(call)
        return call


def test_approving_and_publishing_changes_the_prompt_hash() -> None:
    """The example set is in the prompt, so the determinism cache invalidates
    by construction: the same submission text, after a candidate is approved
    and published, is a different key — a miss, not a replay."""
    before_sub = _run_exempt_review()
    before = _call_for(before_sub, _CHECK)
    assert before.example_set_hash is None

    # Identical text, nothing changed: the cache serves the recorded answer.
    same_sub = _run_exempt_review()
    same = _call_for(same_sub, _CHECK)
    assert same.input_hash == before.input_hash
    assert same.cache_status == "hit"

    cid = _pending(situation="A study with an attached DSMB charter.", behavior="Pass.")
    with SessionLocal() as s:
        candidates_mod.approve_candidate(s, candidate_id=cid, user_id_fk="admin-1")
        published = sets_mod.publish_approved(s, check_id=_CHECK, user_id_fk="admin-1")
        s.commit()
        published_hash = published.content_sha256

    after_sub = _run_exempt_review()
    after = _call_for(after_sub, _CHECK)
    assert after.input_hash != before.input_hash
    assert after.cache_status != "hit"
    assert after.example_set_hash == published_hash
    assert after.example_set_version == "1"

    # Only the check that was taught moved; the others still replay.
    untouched = _call_for(after_sub, "informed_consent")
    assert untouched.input_hash == _call_for(before_sub, "informed_consent").input_hash
    assert untouched.cache_status == "hit"


def test_approval_alone_changes_nothing_until_published() -> None:
    """Approval is the admin's judgement; publishing is what the model sees.
    The count on the screen exists because these are two steps."""
    before = _call_for(_run_exempt_review(), _CHECK)
    _approved()
    after = _call_for(_run_exempt_review(), _CHECK)
    assert after.input_hash == before.input_hash
    assert after.cache_status == "hit"
