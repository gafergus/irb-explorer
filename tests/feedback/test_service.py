"""Feedback capture and steer-and-rerun.

The load-bearing tests here are the safety ones: the round cap, the terminal-
disposition lock, and the guarantee that revision 0 survives. Those are what
keep steer-rerun from becoming a way to author a finding and have the audit
trail credit it to the model.
"""

from __future__ import annotations

import json

import pytest
from sqlalchemy import select

from db.models import (
    AuditEvent,
    DocumentKind,
    ElementFeedback,
    ElementRevision,
    ElementType,
    Finding,
    FindingStatus,
    InputMode,
    LLMCall,
    ReviewCheck,
    StageName,
)
from db.session import SessionLocal
from feedback import service
from llm_stub import _SeqProvider, make_factory, seed_submission
from review.routing import checks_for
from review.runner import run_review


def _payload(outcome: str = "pass", *, finding_text: str = "") -> str:
    return json.dumps(
        {
            "outcome": outcome,
            "finding_text": finding_text,
            "evidence_excerpt": "The protocol describes the study procedures.",
            "reasoning": "The criterion at the cited CFR section is satisfied.",
            "confidence": "high",
        }
    )


PASS = _payload("pass")
FAIL_MAJOR = _payload("fail_major", finding_text="The criterion is not met.")

_DOCS = [
    (DocumentKind.COMPLETE_APPLICATION, "app.pdf", "Full IRB application."),
    (DocumentKind.PROTOCOL, "protocol.pdf", "The protocol describes the study procedures."),
    (DocumentKind.CONSENT, "consent.pdf", "You are invited to participate."),
    (DocumentKind.HIPAA_AUTH, "hipaa.pdf", "HIPAA authorization."),
]


def _responses_failing(check_id: str) -> list[str]:
    """Responses positioned so exactly ``check_id`` fails and the rest pass.

    Since 2026-08-15 an exempt submission walks the eight § 46.111 checks as
    well as its two pathway checks (SME ask 1.1), so "the first response"
    is no longer "the exempt check's response". Index into the route instead
    of relying on ordering.
    """
    route = checks_for("exempt")
    return [FAIL_MAJOR if c == check_id else PASS for c in route]


def _seed_with_finding() -> tuple[str, str]:
    """A submission with one failing exempt check → one pending finding."""
    from datetime import datetime

    from db.models import Submission as _Sub

    sub_id = seed_submission(_DOCS, applicable_stage=StageName.REVIEW)
    with SessionLocal() as s:
        sub = s.get(_Sub, sub_id)
        sub.triage_classification = "exempt"
        sub.triage_confirmed_at = datetime.utcnow()
        s.commit()
    run_review(
        sub_id,
        provider_factory=make_factory(
            _SeqProvider(_responses_failing("exempt_eligibility"), default=PASS)
        ),
    )
    with SessionLocal() as s:
        check = s.scalars(
            select(ReviewCheck).where(
                ReviewCheck.submission_id == sub_id,
                ReviewCheck.check_id == "exempt_eligibility",
            )
        ).one()
        return sub_id, check.id


# --- capture ----------------------------------------------------------------


def test_record_feedback_stores_prose_and_codes() -> None:
    sub_id, check_id = _seed_with_finding()
    with SessionLocal() as s:
        fb = service.record_feedback(
            s,
            element_type=ElementType.REVIEW_CHECK,
            element_id=check_id,
            reason_codes=["false_positive"],
            feedback_text="The DSMB charter is attached; this is not a gap.",
            user_id="a@b.edu",
        )
        s.commit()
        assert fb.round == 0
        assert fb.reason_codes == ["false_positive"]
        assert fb.feedback_text_sha256 and len(fb.feedback_text_sha256) == 64
        assert fb.input_mode == InputMode.TYPED.value
        assert fb.submission_id == sub_id


def test_rounds_increment_per_element() -> None:
    _sub, check_id = _seed_with_finding()
    with SessionLocal() as s:
        for expected in (0, 1, 2):
            fb = service.record_feedback(
                s,
                element_type=ElementType.REVIEW_CHECK,
                element_id=check_id,
                reason_codes=["analyst_judgment"],
                feedback_text=f"round {expected}",
            )
            assert fb.round == expected
        s.commit()


def test_unknown_reason_code_is_refused() -> None:
    """The coded vocabulary is the SME-owned catalog list and nothing else."""
    _sub, check_id = _seed_with_finding()
    with SessionLocal() as s:
        with pytest.raises(service.FeedbackError, match="unknown reason code"):
            service.record_feedback(
                s,
                element_type=ElementType.REVIEW_CHECK,
                element_id=check_id,
                reason_codes=["not_a_real_code"],
                feedback_text="x",
            )


def test_empty_feedback_is_refused() -> None:
    _sub, check_id = _seed_with_finding()
    with SessionLocal() as s:
        with pytest.raises(service.FeedbackError):
            service.record_feedback(
                s, element_type=ElementType.REVIEW_CHECK, element_id=check_id
            )


# --- the content-free boundary ----------------------------------------------


def test_prose_never_reaches_an_audit_payload() -> None:
    """The single most important property in this feature.

    The analyst's words live in element_feedback.feedback_text. If they showed
    up in an audit payload they would also reach the full export, and the
    content-free posture would be a claim rather than a structure.
    """
    secret = "Dr Hartley told me the Fitzgerald cohort was unblinded early."
    _sub, check_id = _seed_with_finding()
    with SessionLocal() as s:
        service.record_feedback(
            s,
            element_type=ElementType.REVIEW_CHECK,
            element_id=check_id,
            reason_codes=["evidence_insufficient"],
            feedback_text=secret,
        )
        s.commit()

    with SessionLocal() as s:
        blobs = [
            json.dumps(e.payload or {})
            for e in s.scalars(select(AuditEvent)).all()
        ]
    joined = "\n".join(blobs)
    assert secret not in joined
    assert "Hartley" not in joined
    assert "Fitzgerald" not in joined


def test_signal_event_is_emitted_for_a_catalogued_element() -> None:
    _sub, check_id = _seed_with_finding()
    with SessionLocal() as s:
        service.record_feedback(
            s,
            element_type=ElementType.REVIEW_CHECK,
            element_id=check_id,
            reason_codes=["false_positive"],
            feedback_text="not a gap",
        )
        s.commit()
    with SessionLocal() as s:
        events = s.scalars(
            select(AuditEvent).where(
                AuditEvent.event_type == "signal.element_feedback_recorded"
            )
        ).all()
    assert len(events) == 1
    payload = events[0].payload
    assert payload["suggestion_id"] == "review.check.exempt_eligibility"
    assert payload["reason_codes"] == ["false_positive"]
    assert payload["steer_given"] is False
    assert "feedback_text" not in payload


def test_no_signal_event_for_an_uncatalogued_element() -> None:
    """Stage 5 has no SME-ratified catalog entry; emitting would invent an id."""
    from db.models import Determination

    sub_id, _check = _seed_with_finding()
    with SessionLocal() as s:
        det = Determination(submission_id=sub_id, outcome="approved")
        s.add(det)
        s.flush()
        service.record_feedback(
            s,
            element_type=ElementType.DETERMINATION,
            element_id=det.id,
            reason_codes=["analyst_judgment"],
            feedback_text="the suggested outcome was right",
        )
        s.commit()
    with SessionLocal() as s:
        signals = s.scalars(
            select(AuditEvent).where(
                AuditEvent.event_type == "signal.element_feedback_recorded"
            )
        ).all()
        recorded = s.scalars(
            select(AuditEvent).where(AuditEvent.event_type == "feedback.recorded")
        ).all()
    assert signals == []
    assert len(recorded) == 1, "feedback is still captured locally"


# --- steer and rerun --------------------------------------------------------

_REVISED = json.dumps(
    {
        "outcome": "pass",
        "finding_text": "",
        "evidence_excerpt": "The protocol describes the study procedures.",
        "reasoning": "On re-reading, the DSMB charter satisfies the criterion.",
        "confidence": "medium",
    }
)


def _steer(check_id: str, text: str = "The DSMB charter is attached.") -> str:
    with SessionLocal() as s:
        fb = service.record_feedback(
            s,
            element_type=ElementType.REVIEW_CHECK,
            element_id=check_id,
            reason_codes=["false_positive"],
            feedback_text=text,
        )
        s.commit()
        return fb.id


def test_rerun_preserves_revision_zero() -> None:
    """The original must survive an in-place update of the live row."""
    _sub, check_id = _seed_with_finding()
    fb_id = _steer(check_id)
    with SessionLocal() as s:
        service.rerun_with_steer(
            feedback_id=fb_id,
            provider_factory=make_factory(_SeqProvider([_REVISED], default=_REVISED)),
        )
        s.commit()

    with SessionLocal() as s:
        revs = s.scalars(
            select(ElementRevision)
            .where(ElementRevision.element_id == check_id)
            .order_by(ElementRevision.revision)
        ).all()
        assert [r.revision for r in revs] == [0, 1]
        assert revs[0].payload["outcome"] == "fail_major"
        assert revs[1].payload["outcome"] == "pass"
        assert revs[0].is_current is False
        assert revs[1].is_current is True


def test_rerun_updates_the_live_row_in_place() -> None:
    """Downstream consumers assume one row per (submission, check)."""
    sub_id, check_id = _seed_with_finding()
    fb_id = _steer(check_id)
    with SessionLocal() as s:
        service.rerun_with_steer(
            feedback_id=fb_id,
            provider_factory=make_factory(_SeqProvider([_REVISED], default=_REVISED)),
        )
        s.commit()
    with SessionLocal() as s:
        rows = s.scalars(
            select(ReviewCheck).where(
                ReviewCheck.submission_id == sub_id,
                ReviewCheck.check_id == "exempt_eligibility",
            )
        ).all()
        assert len(rows) == 1, "the stage table must stay single-row"
        assert rows[0].outcome == "pass"


def test_rerun_records_steer_provenance_on_the_llm_call() -> None:
    """revision > 0 must be queryable, not buried in a blob."""
    sub_id, check_id = _seed_with_finding()
    fb_id = _steer(check_id)
    with SessionLocal() as s:
        rev = service.rerun_with_steer(
            feedback_id=fb_id,
            provider_factory=make_factory(_SeqProvider([_REVISED], default=_REVISED)),
        )
        s.commit()
        call_id = rev.llm_call_id
    with SessionLocal() as s:
        call = s.get(LLMCall, call_id)
        assert call.steer_round == 1
        assert call.steer_hash and len(call.steer_hash) == 64
        assert call.house_style_version is not None


def test_steer_resolving_the_deficiency_removes_the_pending_finding() -> None:
    sub_id, check_id = _seed_with_finding()
    fb_id = _steer(check_id)
    with SessionLocal() as s:
        service.rerun_with_steer(
            feedback_id=fb_id,
            provider_factory=make_factory(_SeqProvider([_REVISED], default=_REVISED)),
        )
        s.commit()
    with SessionLocal() as s:
        findings = s.scalars(
            select(Finding).where(Finding.submission_id == sub_id)
        ).all()
        assert findings == []


# --- the safety properties --------------------------------------------------


def test_round_cap_is_enforced() -> None:
    """Beyond the cap the analyst is negotiating, not correcting."""
    _sub, check_id = _seed_with_finding()
    factory = make_factory(_SeqProvider([FAIL_MAJOR] * 6, default=FAIL_MAJOR))
    for _ in range(service.max_steer_rounds()):
        fb_id = _steer(check_id)
        with SessionLocal() as s:
            service.rerun_with_steer(feedback_id=fb_id, provider_factory=factory)
            s.commit()

    fb_id = _steer(check_id)
    with SessionLocal() as s:
        with pytest.raises(service.SteerRoundsExhaustedError):
            service.rerun_with_steer(feedback_id=fb_id, provider_factory=factory)


def test_settings_cannot_raise_the_cap_above_the_ceiling() -> None:
    from settings.models import FeedbackSettings
    from settings.store import SettingsGroup, set_group

    set_group(SettingsGroup.FEEDBACK, FeedbackSettings(max_steer_rounds=5))
    assert service.max_steer_rounds() <= service.MAX_STEER_ROUNDS_CEILING


def test_the_default_cap_is_five() -> None:
    """SME ask 4.1 Q3 (2026-08-15): "I don't see a need to cap it at any
    number." The cap moved 2 → 5 and became liftable; it did not become
    invisible."""
    from settings.models import FeedbackSettings

    assert FeedbackSettings().max_steer_rounds == 5
    assert service.MAX_STEER_ROUNDS_CEILING == 5


def test_zero_means_unlimited_not_disabled() -> None:
    """An institution may run uncapped, per ask 4.1 Q3. Zero is the natural
    'off' value for a LIMIT — there is no reading in which an institution
    enables this feature and permits zero uses of it."""
    from settings.models import FeedbackSettings
    from settings.store import SettingsGroup, set_group

    set_group(SettingsGroup.FEEDBACK, FeedbackSettings(max_steer_rounds=0))
    assert service.steer_rounds_are_unlimited()

    _sub, check_id = _seed_with_finding()
    factory = make_factory(_SeqProvider([FAIL_MAJOR] * 12, default=FAIL_MAJOR))
    # Well past the old ceiling of 3, and past the new one of 5.
    for _ in range(8):
        fb_id = _steer(check_id)
        with SessionLocal() as s:
            service.rerun_with_steer(feedback_id=fb_id, provider_factory=factory)
            s.commit()


def test_every_round_is_retained_even_uncapped() -> None:
    """This is what holds the safety property up once the cap is gone.

    Ask 4.1 Q3 removed the need for a cap; it did not remove the need for the
    record. An uncapped loop is defensible only because every version is kept
    and the round count rides the row, so an auditor can see exactly how many
    times a finding was sent back and read each version.
    """
    from settings.models import FeedbackSettings
    from settings.store import SettingsGroup, set_group

    set_group(SettingsGroup.FEEDBACK, FeedbackSettings(max_steer_rounds=0))
    _sub, check_id = _seed_with_finding()
    factory = make_factory(_SeqProvider([FAIL_MAJOR] * 12, default=FAIL_MAJOR))
    for _ in range(6):
        fb_id = _steer(check_id)
        with SessionLocal() as s:
            service.rerun_with_steer(feedback_id=fb_id, provider_factory=factory)
            s.commit()

    with SessionLocal() as s:
        revisions = s.scalars(
            select(ElementRevision)
            .where(ElementRevision.element_id == check_id)
            .order_by(ElementRevision.revision)
        ).all()
        # Original + six re-runs, none overwritten.
        assert [r.revision for r in revisions] == [0, 1, 2, 3, 4, 5, 6]
        assert sum(1 for r in revisions if r.is_current) == 1


def test_no_revision_marker_reaches_a_letter() -> None:
    """SME ask 4.1 Q2: should the investigator ever see that a finding was
    revised — "No."

    Structural, not behavioural: nothing in src/letters/ may reference the
    revision machinery at all, so there is no path by which it could leak into
    what a PI reads.
    """
    from pathlib import Path

    letters_dir = Path(__file__).resolve().parents[2] / "src" / "letters"
    for path in letters_dir.rglob("*.py"):
        source = path.read_text()
        for marker in ("ElementRevision", "steer_round", "revision"):
            assert marker not in source, f"{path.name} references {marker!r}"
    for path in (letters_dir / "templates").glob("*.md"):
        lowered = path.read_text().lower()
        assert "revised after analyst" not in lowered
        assert "steer" not in lowered


def test_steer_refused_on_a_terminally_dispositioned_finding() -> None:
    """Re-opening it would silently unwind decide_finding's contract."""
    sub_id, check_id = _seed_with_finding()
    with SessionLocal() as s:
        finding = s.scalars(
            select(Finding).where(Finding.submission_id == sub_id)
        ).one()
        finding.status = FindingStatus.ACCEPTED.value
        s.commit()

    fb_id = _steer(check_id)
    with SessionLocal() as s:
        with pytest.raises(service.ElementLockedError):
            service.rerun_with_steer(
                feedback_id=fb_id,
                provider_factory=make_factory(_SeqProvider([_REVISED], default=_REVISED)),
            )


def test_capture_only_feedback_still_allowed_on_a_locked_element() -> None:
    """A terminal disposition freezes re-runs, not the analyst's voice."""
    sub_id, check_id = _seed_with_finding()
    with SessionLocal() as s:
        finding = s.scalars(
            select(Finding).where(Finding.submission_id == sub_id)
        ).one()
        finding.status = FindingStatus.REJECTED.value
        s.commit()
    with SessionLocal() as s:
        fb = service.record_feedback(
            s,
            element_type=ElementType.REVIEW_CHECK,
            element_id=check_id,
            reason_codes=["false_positive"],
            feedback_text="recording why I rejected this",
        )
        s.commit()
        assert fb.id


def test_steer_requires_text_not_just_codes() -> None:
    """A reason code alone does not tell the model what to reconsider."""
    _sub, check_id = _seed_with_finding()
    with SessionLocal() as s:
        fb = service.record_feedback(
            s,
            element_type=ElementType.REVIEW_CHECK,
            element_id=check_id,
            reason_codes=["duplicate"],
        )
        s.commit()
        fb_id = fb.id
    with SessionLocal() as s:
        with pytest.raises(service.FeedbackError, match="requires feedback text"):
            service.rerun_with_steer(feedback_id=fb_id)


def test_steer_refused_for_a_capture_only_element_type() -> None:
    from db.models import Determination

    sub_id, _check = _seed_with_finding()
    with SessionLocal() as s:
        det = Determination(submission_id=sub_id, outcome="approved")
        s.add(det)
        s.flush()
        fb = service.record_feedback(
            s,
            element_type=ElementType.DETERMINATION,
            element_id=det.id,
            reason_codes=["analyst_judgment"],
            feedback_text="wrong outcome",
        )
        s.commit()
        fb_id = fb.id
    with SessionLocal() as s:
        with pytest.raises(service.SteerNotSupportedError):
            service.rerun_with_steer(feedback_id=fb_id)


def test_steer_block_reaches_the_model_with_its_guardrail() -> None:
    """The 'do not change merely because the analyst disagrees' line is the
    safety mechanism, not decoration — it must actually be in the prompt."""
    from config import get_settings

    _sub, check_id = _seed_with_finding()
    fb_id = _steer(check_id, "You missed the attached DSMB charter.")
    with SessionLocal() as s:
        rev = service.rerun_with_steer(
            feedback_id=fb_id,
            provider_factory=make_factory(_SeqProvider([_REVISED], default=_REVISED)),
        )
        s.commit()
        call = s.get(LLMCall, rev.llm_call_id)
        blob = (
            get_settings().storage_dir / "llm" / f"{call.input_hash}.txt"
        ).read_text()

    # The blob is the serialized request; decode it and flatten the hard
    # wrapping, since the assertion is about what the model was told rather
    # than where the line breaks fall.
    payload = json.loads(blob)
    user_text = "\n".join(m["content"] for m in payload["messages"])
    flat = " ".join(user_text.split())
    assert "ANALYST STEER" in flat
    assert "You missed the attached DSMB charter." in flat
    assert "do not change the outcome merely because the analyst disagrees" in flat
    assert "may not be used as evidence" in flat
    assert "YOUR PRIOR OUTPUT" in flat
    # The prior output must be shown so the model can compare, and it must be
    # the ORIGINAL, not the current row.
    assert "fail_major" in flat
