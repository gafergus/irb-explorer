"""Stage 4 review runner — run_review() end to end with stubbed providers
(no SDK ever runs; the audit-log path stays under test)."""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Any, get_args

import pytest
from llm_stub import _GARBAGE, _SeqProvider, make_factory, seed_submission
from sqlalchemy import select

from db.models import (
    AuditEvent,
    DocumentKind,
    Finding,
    FindingStatus,
    LLMCall,
    ReviewCheck,
    ReviewOutcome,
    StageApplicability,
    StageName,
    Submission,
    SubmissionStage,
)
from db.session import SessionLocal
from llm.prompts import check_shared
from review.routing import CHECKS_111, ROUTING
from review.runner import (
    REQUIRED_DOCS_CHECK_ID,
    ReviewRunnerError,
    checks_for,
    run_review,
    run_review_and_finalize,
)
from review.schemas import ReviewCheckPayload
from telemetry.catalog import load_catalog

# --------------------------------------------------------------------------
# Payloads
# --------------------------------------------------------------------------


def _payload(
    outcome: str = "pass",
    *,
    finding_text: str = "",
    confidence: str = "high",
) -> str:
    return json.dumps(
        {
            "outcome": outcome,
            "finding_text": finding_text,
            "evidence_excerpt": "The protocol describes the study procedures.",
            "reasoning": "The criterion at the cited CFR section is satisfied.",
            "confidence": confidence,
        }
    )


_PASS = _payload("pass")
_FAIL_MAJOR = _payload("fail_major", finding_text="The criterion is not met.")
_FENCED_PASS = f"Here is my review:\n```json\n{_PASS}\n```\n"


def _seq(responses: list[str] | None = None) -> _SeqProvider:
    return _SeqProvider(responses, default=_PASS)


# --------------------------------------------------------------------------
# Seeding
# --------------------------------------------------------------------------


def _default_docs() -> list[tuple[DocumentKind, str, str]]:
    return [
        (DocumentKind.COMPLETE_APPLICATION, "app.pdf", "Full IRB application."),
        (DocumentKind.PROTOCOL, "protocol.pdf", "The protocol describes the study procedures."),
        (DocumentKind.CONSENT, "consent.pdf", "You are invited to participate."),
        (DocumentKind.HIPAA_AUTH, "hipaa.pdf", "HIPAA authorization."),
    ]


def _seed(
    review_type: str = "convened_other",
    docs: list[tuple[DocumentKind, str, str]] | None = None,
    *,
    review_applicable: bool = True,
    set_classification: bool = True,
) -> str:
    """Seed a submission with the REVIEW stage applicable + triage confirmed."""
    submission_id = seed_submission(
        docs if docs is not None else _default_docs(),
        applicable_stage=StageName.REVIEW if review_applicable else None,
    )
    if set_classification:
        with SessionLocal() as s:
            sub = s.get(Submission, submission_id)
            sub.triage_classification = review_type
            sub.triage_confirmed_at = datetime.utcnow()
            s.commit()
    return submission_id


def _checks(submission_id: str) -> dict[str, ReviewCheck]:
    with SessionLocal() as s:
        rows = s.scalars(
            select(ReviewCheck).where(ReviewCheck.submission_id == submission_id)
        ).all()
        for r in rows:
            s.expunge(r)
    return {r.check_id: r for r in rows}


def _findings(submission_id: str) -> list[Finding]:
    with SessionLocal() as s:
        rows = s.scalars(
            select(Finding).where(Finding.submission_id == submission_id)
        ).all()
        for r in rows:
            s.expunge(r)
    return list(rows)


def _events(event_type: str, submission_id: str) -> list[AuditEvent]:
    with SessionLocal() as s:
        return s.scalars(
            select(AuditEvent).where(
                AuditEvent.event_type == event_type,
                AuditEvent.submission_id == submission_id,
            )
        ).all()


# --------------------------------------------------------------------------
# Schema pin
# --------------------------------------------------------------------------


def test_payload_outcome_matches_review_outcome_enum():
    literal = get_args(ReviewCheckPayload.model_fields["outcome"].annotation)
    assert set(literal) == {o.value for o in ReviewOutcome}
    assert len(literal) == 4


# --------------------------------------------------------------------------
# Routing
# --------------------------------------------------------------------------


def test_every_review_type_walks_the_eight_111_checks():
    """SME ask 1.1 (2026-08-15): "the tool should be evaluating every single
    submission against the IRB criteria for approval at 45 CFR 46.111."

    The prior routing ran § 46.111 for convened submissions only, which is the
    defect the SME reported. This test is the regression guard.
    """
    for review_type in ROUTING:
        assert set(CHECKS_111) <= set(checks_for(review_type)), review_type


def test_routing_exempt_runs_111_plus_eligibility_and_limited_review():
    submission_id = _seed("exempt", docs=_default_docs())
    run_review(submission_id, provider_factory=make_factory(_seq()))
    checks = _checks(submission_id)
    assert set(checks) == set(CHECKS_111) | {
        "exempt_eligibility",
        "limited_irb_review",
        REQUIRED_DOCS_CHECK_ID,
    }


def test_routing_expedited_runs_111_plus_eligibility():
    submission_id = _seed("expedited_drug", docs=_default_docs())
    run_review(submission_id, provider_factory=make_factory(_seq()))
    checks = _checks(submission_id)
    assert set(checks) == set(CHECKS_111) | {
        "expedited_eligibility",
        REQUIRED_DOCS_CHECK_ID,
    }


def test_routing_convened_runs_eight_111_checks_plus_required_docs():
    submission_id = _seed("convened_other", docs=_default_docs())
    run_review(submission_id, provider_factory=make_factory(_seq()))
    checks = _checks(submission_id)
    assert set(checks) == set(checks_for("convened_other")) | {REQUIRED_DOCS_CHECK_ID}
    assert len(checks_for("convened_other")) == 8


def test_limited_irb_review_routes_for_exempt_and_only_exempt():
    """SME ask 1.1 Q3: "If the study is non-exempt, it should never be
    considered." """
    assert "limited_irb_review" in checks_for("exempt")
    for review_type in ROUTING:
        if review_type == "exempt":
            continue
        assert "limited_irb_review" not in checks_for(review_type), review_type


def test_checks_for_unknown_review_type_raises():
    with pytest.raises(ReviewRunnerError, match="no Stage 4 review route"):
        checks_for("bogus")


# --------------------------------------------------------------------------
# Happy convened path
# --------------------------------------------------------------------------


def test_happy_convened_writes_checks_findings_signals_and_audits():
    submission_id = _seed("convened_other", docs=_default_docs())
    route = checks_for("convened_other")
    # First check fails major, the rest pass.
    responses = [_FAIL_MAJOR] + [_PASS] * (len(route) - 1)
    run_review(submission_id, provider_factory=make_factory(_seq(responses)))

    checks = _checks(submission_id)
    assert len(checks) == len(route) + 1  # 8 + required_docs

    failing_check_id = route[0]
    fc = checks[failing_check_id]
    assert fc.outcome == "fail_major"
    assert fc.llm_call_id is not None
    # Assert the row records the check's OWN prompt version rather than a
    # literal — per-check versions diverge as prompts are revised.
    assert fc.prompt_version == check_shared.get_prompt(failing_check_id).PROMPT_VERSION
    assert fc.citation_section_id is not None

    # one Finding for the failing check; passing checks produce none.
    findings = _findings(submission_id)
    assert len(findings) == 1
    f = findings[0]
    assert f.check_id == failing_check_id
    assert f.severity == "major"
    assert f.status == FindingStatus.PENDING.value
    assert f.finding_text == "The criterion is not met."
    assert f.review_check_id == fc.id

    # required_docs row: required vocabulary, no llm/finding.
    rd = checks[REQUIRED_DOCS_CHECK_ID]
    assert rd.outcome in {"complete", "missing_required", "missing_conditional"}
    assert rd.llm_call_id is None
    assert rd.evidence_excerpt is None
    assert all(x.check_id != REQUIRED_DOCS_CHECK_ID for x in findings)

    # audit events: one check_ran per LLM check + one required_docs_checked.
    ran = _events("review.check_ran", submission_id)
    assert len(ran) == len(route)
    assert {e.payload["check_id"] for e in ran} == set(route)
    rdc = _events("review.required_docs_checked", submission_id)
    assert len(rdc) == 1

    # surfaced signals: one per LLM check (right id + outcome_code) + required_docs.
    with SessionLocal() as s:
        surfaced = s.scalars(
            select(AuditEvent).where(
                AuditEvent.event_type == "signal.suggestion_surfaced",
                AuditEvent.submission_id == submission_id,
            )
        ).all()
    by_id = {e.payload["suggestion_id"]: e.payload for e in surfaced}
    assert f"review.check.{failing_check_id}" in by_id
    assert by_id[f"review.check.{failing_check_id}"]["outcome_code"] == "fail_major"
    assert "review.required_docs" in by_id
    assert by_id["review.required_docs"]["outcome_code"] == rd.outcome
    assert all(
        p["suggestion_version"] == load_catalog().version for p in by_id.values()
    )


def test_surfaced_signals_are_content_free():
    """Surfaced payloads carry NO finding_text / evidence_excerpt."""
    submission_id = _seed("exempt", docs=_default_docs())
    run_review(
        submission_id,
        provider_factory=make_factory(_seq([_FAIL_MAJOR])),
    )
    with SessionLocal() as s:
        surfaced = s.scalars(
            select(AuditEvent).where(
                AuditEvent.event_type == "signal.suggestion_surfaced",
                AuditEvent.submission_id == submission_id,
            )
        ).all()
    allowed = {
        "suggestion_id",
        "suggestion_version",
        "outcome_code",
        "llm_call_id",
        "model",
    }
    for e in surfaced:
        assert set(e.payload) <= allowed
        assert "finding_text" not in e.payload
        assert "evidence_excerpt" not in e.payload


def test_pass_check_creates_no_finding():
    submission_id = _seed("exempt", docs=_default_docs())
    run_review(submission_id, provider_factory=make_factory(_seq([_PASS])))
    assert _findings(submission_id) == []


def test_fenced_json_parses_without_retry():
    submission_id = _seed("exempt", docs=_default_docs())
    stub = _seq([_FENCED_PASS])
    run_review(submission_id, provider_factory=make_factory(stub))
    # One call per routed check and no retries: the fenced payload parsed
    # first time.
    assert len(stub.calls) == len(checks_for("exempt"))
    assert _checks(submission_id)["exempt_eligibility"].outcome == "pass"


# --------------------------------------------------------------------------
# required_docs outcome
# --------------------------------------------------------------------------


def test_required_docs_missing_required():
    # convened_other requires complete_application + protocol + consent +
    # hipaa_auth (all Y). Attach only protocol + consent → missing_required.
    docs = [
        (DocumentKind.PROTOCOL, "protocol.pdf", "The protocol describes the study procedures."),
        (DocumentKind.CONSENT, "consent.pdf", "Consent."),
    ]
    submission_id = _seed("convened_other", docs=docs)
    route = checks_for("convened_other")
    run_review(
        submission_id, provider_factory=make_factory(_seq([_PASS] * len(route)))
    )
    rd = _checks(submission_id)[REQUIRED_DOCS_CHECK_ID]
    assert rd.outcome == "missing_required"
    rdc = _events("review.required_docs_checked", submission_id)[0]
    assert "complete_application" in rdc.payload["missing_required"]
    assert "hipaa_auth" in rdc.payload["missing_required"]


# --------------------------------------------------------------------------
# Strict retry + per-check failure isolation
# --------------------------------------------------------------------------


def test_strict_retry_success():
    submission_id = _seed("exempt", docs=_default_docs())
    stub = _seq([_GARBAGE, _PASS])
    run_review(submission_id, provider_factory=make_factory(stub))
    # The first check needed one retry; every later check parsed first time.
    expected_calls = len(checks_for("exempt")) + 1
    assert len(stub.calls) == expected_calls
    assert "CRITICAL: your previous reply" in stub.calls[1]["messages"][0]["content"]
    assert _checks(submission_id)["exempt_eligibility"].outcome == "pass"
    with SessionLocal() as s:
        calls = s.scalars(
            select(LLMCall).where(LLMCall.submission_id == submission_id)
        ).all()
    assert len(calls) == expected_calls  # every attempt audit-logged


def test_double_parse_failure_skips_row_continues_and_raises():
    submission_id = _seed("convened_other", docs=_default_docs())
    route = checks_for("convened_other")
    # First check: garbage twice → no row. Rest: pass.
    responses = [_GARBAGE, _GARBAGE] + [_PASS] * (len(route) - 1)
    with pytest.raises(ReviewRunnerError, match="check.*failed"):
        run_review(submission_id, provider_factory=make_factory(_seq(responses)))

    checks = _checks(submission_id)
    assert route[0] not in checks  # no row for the failed check
    # other checks still produced rows + required_docs still ran
    assert route[1] in checks
    assert REQUIRED_DOCS_CHECK_ID in checks

    failed = _events("review.check_failed", submission_id)
    assert len(failed) == 1
    assert failed[0].payload["check_id"] == route[0]
    assert "unparseable" in failed[0].payload["reason"]
    assert failed[0].payload["llm_call_id"] is not None


def test_per_check_failure_records_no_run_failed():
    """The per-check-failure path records its own check_failed event and
    relies on the _already_recorded flag to NOT also write a run_failed."""
    submission_id = _seed("convened_other", docs=_default_docs())
    route = checks_for("convened_other")
    # First check: garbage twice → check_failed. Rest pass; run raises at end.
    responses = [_GARBAGE, _GARBAGE] + [_PASS] * (len(route) - 1)
    with pytest.raises(ReviewRunnerError, match="check.*failed"):
        run_review(submission_id, provider_factory=make_factory(_seq(responses)))

    failed = _events("review.check_failed", submission_id)
    assert len(failed) == 1
    assert failed[0].payload["check_id"] == route[0]
    # The end-of-run raise must NOT double-record a run_failed event.
    assert _events("review.run_failed", submission_id) == []


def test_provider_exception_on_one_check_continues_and_raises():
    submission_id = _seed("convened_other", docs=_default_docs())
    route = checks_for("convened_other")
    failing = route[0]

    class _SelectiveBoom:
        def send(self, *, system: str, messages: list[Any], model: str, max_tokens: int) -> Any:
            from llm.providers.base import ProviderResult

            # System prompt for the failing check carries its CHECK_LABEL —
            # but simpler: boom on the first call only.
            nonlocal first
            if first:
                first = False
                raise RuntimeError("network timeout")
            return ProviderResult(text=_PASS, input_tokens=10, output_tokens=5)

    first = True

    def _factory(_name: Any) -> _SelectiveBoom:
        return _SelectiveBoom()

    with pytest.raises(ReviewRunnerError, match="check.*failed"):
        run_review(submission_id, provider_factory=_factory)

    checks = _checks(submission_id)
    assert failing not in checks
    assert route[1] in checks  # subsequent checks succeeded
    assert REQUIRED_DOCS_CHECK_ID in checks
    failed = _events("review.check_failed", submission_id)
    assert len(failed) == 1
    assert "network timeout" in failed[0].payload["reason"]


# --------------------------------------------------------------------------
# Finalize: partial run must NOT complete the review
# --------------------------------------------------------------------------


def _stage(submission_id: str, stage_name: str) -> SubmissionStage:
    with SessionLocal() as s:
        row = s.scalars(
            select(SubmissionStage).where(
                SubmissionStage.submission_id == submission_id,
                SubmissionStage.stage_name == stage_name,
            )
        ).one()
        s.expunge(row)
    return row


def test_finalize_after_partial_run_leaves_review_incomplete():
    """R5-review fix: a convened run where 3 of 8 §46.111 checks fail to
    produce rows (the surviving 5 + required_docs all pass) must NOT complete
    the review or activate the determination stage — finalize is a no-op
    because expected checks are missing."""
    submission_id = _seed("convened_other", docs=_default_docs())
    route = checks_for("convened_other")
    # First 3 checks: garbage twice each → no rows. Remaining 5 pass.
    responses: list[str] = []
    for _ in range(3):
        responses += [_GARBAGE, _GARBAGE]
    responses += [_PASS] * (len(route) - 3)

    with pytest.raises(ReviewRunnerError, match="check.*failed"):
        run_review_and_finalize(
            submission_id, provider_factory=make_factory(_seq(responses))
        )

    checks = _checks(submission_id)
    for missing in route[:3]:
        assert missing not in checks  # the 3 failed checks produced no row
    assert REQUIRED_DOCS_CHECK_ID in checks

    review = _stage(submission_id, StageName.REVIEW.value)
    assert review.completed_at is None
    determination = _stage(submission_id, StageName.DETERMINATION.value)
    assert determination.applicability != StageApplicability.APPLICABLE.value
    assert _events("stage.applicability_activated", submission_id) == []


# --------------------------------------------------------------------------
# Pre-flight refusals
# --------------------------------------------------------------------------


def test_triage_not_confirmed_raises_and_records_run_failed():
    submission_id = _seed("convened_other", set_classification=False)
    stub = _seq()
    with pytest.raises(ReviewRunnerError, match="triage must be confirmed"):
        run_review(submission_id, provider_factory=make_factory(stub))
    assert stub.calls == []
    assert len(_events("review.run_failed", submission_id)) == 1


def test_review_stage_not_applicable_raises():
    submission_id = _seed("convened_other", review_applicable=False)
    stub = _seq()
    with pytest.raises(ReviewRunnerError, match="not 'applicable'"):
        run_review(submission_id, provider_factory=make_factory(stub))
    assert stub.calls == []
    assert len(_events("review.run_failed", submission_id)) == 1


def test_unknown_submission_raises_with_no_fk():
    ghost = str(uuid.uuid4())
    with pytest.raises(ReviewRunnerError, match="not found"):
        run_review(ghost, provider_factory=make_factory(_seq()))
    with SessionLocal() as s:
        events = s.scalars(
            select(AuditEvent).where(AuditEvent.event_type == "review.run_failed")
        ).all()
    assert len(events) == 1
    assert events[0].submission_id is None


def test_completed_review_stage_refuses_rerun():
    submission_id = _seed("exempt", docs=_default_docs())
    run_review(submission_id, provider_factory=make_factory(_seq([_PASS])))
    with SessionLocal() as s:
        stage = s.scalars(
            select(SubmissionStage).where(
                SubmissionStage.submission_id == submission_id,
                SubmissionStage.stage_name == StageName.REVIEW.value,
            )
        ).one()
        stage.completed_at = datetime.utcnow()
        s.commit()
    with pytest.raises(ReviewRunnerError, match="already complete"):
        run_review(submission_id, provider_factory=make_factory(_seq([_PASS])))


def test_terminal_finding_refuses_rerun():
    submission_id = _seed("exempt", docs=_default_docs())
    run_review(submission_id, provider_factory=make_factory(_seq([_FAIL_MAJOR])))
    with SessionLocal() as s:
        f = s.scalars(
            select(Finding).where(Finding.submission_id == submission_id)
        ).one()
        f.status = FindingStatus.ACCEPTED.value
        s.commit()
    with pytest.raises(ReviewRunnerError, match="dispositioned finding"):
        run_review(submission_id, provider_factory=make_factory(_seq([_PASS])))


def test_rerun_replaces_undecided_rows_in_place():
    submission_id = _seed("exempt", docs=_default_docs())
    run_review(submission_id, provider_factory=make_factory(_seq([_FAIL_MAJOR])))
    first = _checks(submission_id)["exempt_eligibility"]
    assert _findings(submission_id)[0].severity == "major"

    # Re-run: now passes → row replaced in place, pending finding removed.
    run_review(submission_id, provider_factory=make_factory(_seq([_PASS])))
    checks = _checks(submission_id)
    # The whole exempt route + required_docs, each row once (no duplicates).
    assert len(checks) == len(checks_for("exempt")) + 1
    assert checks["exempt_eligibility"].id == first.id
    assert checks["exempt_eligibility"].outcome == "pass"
    assert _findings(submission_id) == []


# --------------------------------------------------------------------------
# sections_referenced
# --------------------------------------------------------------------------


def test_sections_referenced_recorded_on_llm_calls():
    submission_id = _seed("convened_other", docs=_default_docs())
    route = checks_for("convened_other")
    run_review(
        submission_id, provider_factory=make_factory(_seq([_PASS] * len(route)))
    )
    with SessionLocal() as s:
        calls = s.scalars(
            select(LLMCall).where(LLMCall.submission_id == submission_id)
        ).all()
    assert len(calls) == len(route)
    for call in calls:
        assert call.sections_referenced  # non-empty per check
        assert call.prompt_id.startswith("check_")
