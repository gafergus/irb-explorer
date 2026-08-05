"""Publishing example sets, freezing them, and injecting them into prompts."""

from __future__ import annotations

import json

import pytest
from sqlalchemy import select

from db.models import (
    AuditEvent,
    CandidateKind,
    CandidateStatus,
    ElementType,
    ExampleSet,
    LLMCall,
)
from db.session import SessionLocal
from learning import candidates as candidates_mod
from learning import sets as sets_mod


def _approved(session, *, check_id: str = "data_monitoring", n: int = 1) -> list[str]:
    """N approved, PHI-cleared candidates. The gate itself is tested elsewhere."""
    ids: list[str] = []
    for i in range(n):
        candidate = candidates_mod.create_candidate(
            session,
            element_type=ElementType.REVIEW_CHECK,
            kind=CandidateKind.FALSE_POSITIVE,
            situation=f"Situation {i}: a study with an attached DSMB charter.",
            correct_behavior=f"Behaviour {i}: pass the monitoring check.",
            check_id=check_id,
        )
        candidate.status = CandidateStatus.APPROVED.value
        candidate.phi_gate_passed = True
        ids.append(candidate.id)
    session.commit()
    return ids


# --- freezing ----------------------------------------------------------------


def test_published_set_freezes_the_rendered_text_and_hashes_it() -> None:
    with SessionLocal() as s:
        ids = _approved(s, n=2)
        published = sets_mod.publish_example_set(
            s, check_id="data_monitoring", candidate_ids=ids
        )
        s.commit()
        assert published.example_count == 2
        assert len(published.content_sha256) == 64
        assert "Situation 0" in published.rendered_block
        assert "Behaviour 1" in published.rendered_block


def test_the_hash_is_over_the_frozen_text() -> None:
    """If it hashed the candidates instead, a renderer change would silently
    invalidate every recorded example_set_hash."""
    import hashlib

    with SessionLocal() as s:
        ids = _approved(s, n=2)
        published = sets_mod.publish_example_set(
            s, check_id="data_monitoring", candidate_ids=ids
        )
        s.commit()
        recomputed = hashlib.sha256(
            published.rendered_block.encode("utf-8")
        ).hexdigest()
        assert recomputed == published.content_sha256


def test_editing_a_candidate_after_publish_does_not_change_the_set() -> None:
    """The whole point of freezing: what was sent stays recoverable."""
    with SessionLocal() as s:
        ids = _approved(s, n=1)
        published = sets_mod.publish_example_set(
            s, check_id="data_monitoring", candidate_ids=ids
        )
        s.commit()
        frozen = published.rendered_block
        original_hash = published.content_sha256

        from db.models import ExampleCandidate

        candidate = s.get(ExampleCandidate, ids[0])
        candidate.situation = "COMPLETELY DIFFERENT"
        s.commit()

        s.refresh(published)
        assert published.rendered_block == frozen
        assert published.content_sha256 == original_hash
        assert "COMPLETELY DIFFERENT" not in published.rendered_block


def test_the_rendered_block_omits_the_guardrail_preamble() -> None:
    """The preamble lives in check_shared._EXAMPLES_FENCE so every consumer
    gets it and it ships to everyone as layer (b). Rendering it here too would
    put it in the prompt twice."""
    with SessionLocal() as s:
        ids = _approved(s, n=1)
        published = sets_mod.publish_example_set(
            s, check_id="data_monitoring", candidate_ids=ids
        )
        s.commit()
        assert "not precedent binding" not in published.rendered_block
        assert "INSTITUTIONAL CALIBRATION" not in published.rendered_block


# --- versioning and activation ----------------------------------------------


def test_versions_increment_and_only_one_set_is_active() -> None:
    with SessionLocal() as s:
        first = sets_mod.publish_example_set(
            s, check_id="data_monitoring", candidate_ids=_approved(s, n=1)
        )
        s.commit()
        second = sets_mod.publish_example_set(
            s, check_id="data_monitoring", candidate_ids=_approved(s, n=1)
        )
        s.commit()
        assert (first.version, second.version) == (1, 2)
        s.refresh(first)
        assert first.active is False
        assert second.active is True

        active = s.scalars(
            select(ExampleSet).where(
                ExampleSet.check_id == "data_monitoring",
                ExampleSet.active.is_(True),
            )
        ).all()
        assert len(active) == 1


def test_versions_are_per_check() -> None:
    with SessionLocal() as s:
        a = sets_mod.publish_example_set(
            s, check_id="data_monitoring", candidate_ids=_approved(s, n=1)
        )
        b = sets_mod.publish_example_set(
            s,
            check_id="informed_consent",
            candidate_ids=_approved(s, check_id="informed_consent", n=1),
        )
        s.commit()
        assert a.version == b.version == 1


def test_publishing_marks_the_candidates_promoted() -> None:
    with SessionLocal() as s:
        ids = _approved(s, n=1)
        published = sets_mod.publish_example_set(
            s, check_id="data_monitoring", candidate_ids=ids
        )
        s.commit()
        from db.models import ExampleCandidate

        candidate = s.get(ExampleCandidate, ids[0])
        assert candidate.promoted_to == "example_set"
        assert candidate.promoted_ref_id == published.id


def test_publishing_is_audit_logged_without_prose() -> None:
    with SessionLocal() as s:
        sets_mod.publish_example_set(
            s, check_id="data_monitoring", candidate_ids=_approved(s, n=1)
        )
        s.commit()
    with SessionLocal() as s:
        events = s.scalars(
            select(AuditEvent).where(
                AuditEvent.event_type == "learning.example_set_published"
            )
        ).all()
    assert len(events) == 1
    payload = json.dumps(events[0].payload)
    assert "Situation" not in payload
    assert events[0].payload["check_id"] == "data_monitoring"
    assert len(events[0].payload["example_set_hash"]) == 64


def test_empty_publish_is_refused() -> None:
    with SessionLocal() as s:
        with pytest.raises(sets_mod.ExampleSetError):
            sets_mod.publish_example_set(
                s, check_id="data_monitoring", candidate_ids=[]
            )


# --- the injected block ------------------------------------------------------


def test_no_active_set_means_no_block_at_all() -> None:
    """Absent, never degraded — same rule as the KB and house-style slots."""
    with SessionLocal() as s:
        block, version, digest = sets_mod.active_example_block(s, "data_monitoring")
    assert (block, version, digest) == ("", None, None)


def test_active_block_carries_its_provenance() -> None:
    with SessionLocal() as s:
        published = sets_mod.publish_example_set(
            s, check_id="data_monitoring", candidate_ids=_approved(s, n=1)
        )
        s.commit()
        block, version, digest = sets_mod.active_example_block(s, "data_monitoring")
        assert block == published.rendered_block
        assert version == "1"
        assert digest == published.content_sha256


def test_examples_land_in_the_prompt_between_regulation_and_submission() -> None:
    from llm.prompts.check_shared import render_user_prompt

    out = render_user_prompt(
        submission_text="SUB",
        regulation_text="REG",
        corpus_version="0.7.0",
        institution_examples="Example 1 (false_positive):\n  Situation: X",
    )
    assert out.index("END REGULATIONS") < out.index("INSTITUTIONAL CALIBRATION")
    assert out.index("INSTITUTIONAL CALIBRATION") < out.index("SUBMISSION (de-identified)")
    # The guardrail ships with the fence, not with the frozen block.
    assert "not precedent binding on this" in out
    assert "{{" not in out


def test_review_run_records_the_example_set_on_the_call() -> None:
    """Provenance: an audit row must identify which examples the model saw."""
    from datetime import datetime

    from db.models import DocumentKind, StageName, Submission
    from llm_stub import _SeqProvider, make_factory, seed_submission
    from review.runner import run_review

    payload = json.dumps(
        {
            "outcome": "pass",
            "finding_text": "",
            "evidence_excerpt": "The protocol describes the study procedures.",
            "reasoning": "Satisfied.",
            "confidence": "high",
        }
    )
    docs = [
        (DocumentKind.COMPLETE_APPLICATION, "app.pdf", "Full IRB application."),
        (DocumentKind.PROTOCOL, "protocol.pdf", "The protocol describes the study procedures."),
        (DocumentKind.CONSENT, "consent.pdf", "You are invited to participate."),
        (DocumentKind.HIPAA_AUTH, "hipaa.pdf", "HIPAA authorization."),
    ]

    with SessionLocal() as s:
        published = sets_mod.publish_example_set(
            s,
            check_id="exempt_eligibility",
            candidate_ids=_approved(s, check_id="exempt_eligibility", n=1),
        )
        s.commit()
        expected_hash = published.content_sha256

    sub_id = seed_submission(docs, applicable_stage=StageName.REVIEW)
    with SessionLocal() as s:
        sub = s.get(Submission, sub_id)
        sub.triage_classification = "exempt"
        sub.triage_confirmed_at = datetime.utcnow()
        s.commit()

    run_review(sub_id, provider_factory=make_factory(_SeqProvider([payload], default=payload)))

    with SessionLocal() as s:
        call = s.scalars(
            select(LLMCall).where(
                LLMCall.submission_id == sub_id,
                LLMCall.prompt_id == "check_exempt_eligibility",
            )
        ).first()
        assert call.example_set_version == "1"
        assert call.example_set_hash == expected_hash
