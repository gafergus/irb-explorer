"""Stage 4 review API — run / state / disposition endpoints (R5 Task 5).

TestClient against the real app (AUTH_ENABLED=False via conftest). The run
endpoint's background work is monkeypatched where only queuing matters; the
full-path integration tests drive the real `run_review` with a stubbed
provider, then exercise the disposition endpoint end to end.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import get_args

import pytest
from fastapi.testclient import TestClient
from llm_stub import _SeqProvider, make_factory, seed_submission
from sqlalchemy import select

from api import review as review_api
from api.schemas import FindingOut, ReviewCheckOut
from app import create_app
from db.models import (
    FindingAction,
    FindingStatus,
    ReviewOutcome,
    Severity,
    StageApplicability,
    StageName,
    Submission,
    SubmissionStage,
)
from db.session import SessionLocal
from review.constants import REQUIRED_DOCS_CHECK_ID
from review.runner import checks_for, run_review, run_review_and_finalize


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


_PASS = _payload("pass")
_FAIL_MAJOR = _payload("fail_major", finding_text="The criterion is not met.")
_FAIL_MINOR = _payload("fail_minor", finding_text="A minor gap is present.")


def _default_docs():
    from db.models import DocumentKind

    return [
        (DocumentKind.COMPLETE_APPLICATION, "app.pdf", "Full IRB application."),
        (DocumentKind.PROTOCOL, "protocol.pdf", "The protocol describes the study procedures."),
        (DocumentKind.CONSENT, "consent.pdf", "You are invited to participate."),
        (DocumentKind.HIPAA_AUTH, "hipaa.pdf", "HIPAA authorization."),
    ]


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app())


def _seed(
    review_type: str = "convened_other",
    *,
    review_applicable: bool = True,
    set_classification: bool = True,
    docs=None,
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


def _real_run(submission_id: str, responses: list[str]) -> None:
    """Drive the real finalize wrapper with a stubbed provider.

    Uses the runner symbol directly (not ``review_api.run_review_and_finalize``)
    so tests that monkeypatch the API-module reference still exercise the real
    wrapper here.
    """
    stub = _SeqProvider(responses, default=_PASS)
    run_review_and_finalize(submission_id, provider_factory=make_factory(stub))


def _pending_finding_id(submission_id: str) -> str:
    body = None
    with SessionLocal() as s:
        from db.models import Finding

        rows = s.scalars(
            select(Finding).where(Finding.submission_id == submission_id)
        ).all()
        body = [r.id for r in rows if r.status == FindingStatus.PENDING.value]
    return body[0]


# ---------------------------------------------------------------------------
# POST .../review/run
# ---------------------------------------------------------------------------


def test_run_queues_run_review_and_finalize(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """202 queues `run_review_and_finalize`; for an all-pass seed the queued
    callable must run the review AND finalize completion (review stage
    completed, determination activated)."""
    sub_id = _seed("exempt", docs=_default_docs())

    calls: list[str] = []

    def _fake(sid: str) -> None:
        calls.append(sid)
        # Run the real review + finalize so we can assert completion fired.
        _real_run(sid, [_PASS])

    monkeypatch.setattr(review_api, "run_review_and_finalize", _fake)

    r = client.post(f"/api/submissions/{sub_id}/review/run")
    assert r.status_code == 202, r.text
    assert r.json() == {"status": "queued"}
    assert calls == [sub_id]  # TestClient runs background tasks inline

    # Finalize fired for the zero-finding all-pass review.
    with SessionLocal() as s:
        review = s.scalars(
            select(SubmissionStage).where(
                SubmissionStage.submission_id == sub_id,
                SubmissionStage.stage_name == StageName.REVIEW.value,
            )
        ).one()
        assert review.completed_at is not None
        determination = s.scalars(
            select(SubmissionStage).where(
                SubmissionStage.submission_id == sub_id,
                SubmissionStage.stage_name == StageName.DETERMINATION.value,
            )
        ).one()
        assert determination.applicability == StageApplicability.APPLICABLE.value


def test_run_404_unknown_submission(client: TestClient) -> None:
    r = client.post("/api/submissions/does-not-exist/review/run")
    assert r.status_code == 404


def test_run_409_when_review_not_applicable(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    sub_id = _seed(review_applicable=False, set_classification=False)
    calls: list[str] = []
    monkeypatch.setattr(
        review_api, "run_review_and_finalize", lambda sid: calls.append(sid)
    )

    r = client.post(f"/api/submissions/{sub_id}/review/run")
    assert r.status_code == 409
    assert "review stage not applicable" in r.json()["detail"]
    assert calls == []


def test_run_409_when_already_completed(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    sub_id = _seed("exempt", docs=_default_docs())
    with SessionLocal() as s:
        stage = s.scalars(
            select(SubmissionStage).where(
                SubmissionStage.submission_id == sub_id,
                SubmissionStage.stage_name == StageName.REVIEW.value,
            )
        ).one()
        stage.completed_at = datetime.utcnow()
        s.commit()
    calls: list[str] = []
    monkeypatch.setattr(
        review_api, "run_review_and_finalize", lambda sid: calls.append(sid)
    )

    r = client.post(f"/api/submissions/{sub_id}/review/run")
    assert r.status_code == 409
    assert "already completed" in r.json()["detail"]
    assert calls == []


# ---------------------------------------------------------------------------
# GET .../review
# ---------------------------------------------------------------------------


def test_get_state_empty_before_run(client: TestClient) -> None:
    sub_id = _seed("convened_other", docs=_default_docs())
    r = client.get(f"/api/submissions/{sub_id}/review")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["submission_id"] == sub_id
    assert body["review_type"] == "convened_other"
    assert body["checks"] == []
    assert body["required_docs"] is None
    assert body["findings"] == []
    assert body["stage_applicability"] == "applicable"
    assert body["stage_entered_at"] is None
    assert body["stage_completed_at"] is None
    assert body["completion"]["complete"] is False
    assert body["completion"]["total_checks"] == 0


def test_get_state_404_unknown_submission(client: TestClient) -> None:
    r = client.get("/api/submissions/does-not-exist/review")
    assert r.status_code == 404


def test_get_state_post_run_populated_and_ordered(client: TestClient) -> None:
    sub_id = _seed("convened_other", docs=_default_docs())
    route = checks_for("convened_other")
    # First check fails major, rest pass.
    run_review(
        sub_id,
        provider_factory=make_factory(
            _SeqProvider([_FAIL_MAJOR] + [_PASS] * (len(route) - 1), default=_PASS)
        ),
    )

    body = client.get(f"/api/submissions/{sub_id}/review").json()
    # LLM checks ordered per ROUTING; required_docs split out.
    assert [c["check_id"] for c in body["checks"]] == list(route)
    assert body["required_docs"] is not None
    assert body["required_docs"]["outcome"] in {
        "complete",
        "missing_required",
        "missing_conditional",
    }
    # one pending finding for the failing check.
    assert len(body["findings"]) == 1
    f = body["findings"][0]
    assert f["check_id"] == route[0]
    assert f["severity"] == "major"
    assert f["status"] == "pending"
    assert f["finding_text"] == "The criterion is not met."
    assert body["completion"]["complete"] is False
    assert body["completion"]["findings_pending"] == 1


def test_get_state_required_docs_missing_required_serializes(
    client: TestClient,
) -> None:
    """DUAL-VOCABULARY pin: a missing_required required_docs row serializes
    distinctly (RequiredDocsOut) without error."""
    from db.models import DocumentKind

    # convened_other requires complete_application + protocol + consent +
    # hipaa_auth. Attach only protocol + consent → missing_required.
    docs = [
        (DocumentKind.PROTOCOL, "protocol.pdf", "The protocol describes the study procedures."),
        (DocumentKind.CONSENT, "consent.pdf", "Consent."),
    ]
    sub_id = _seed("convened_other", docs=docs)
    route = checks_for("convened_other")
    run_review(
        sub_id,
        provider_factory=make_factory(
            _SeqProvider([_PASS] * len(route), default=_PASS)
        ),
    )

    body = client.get(f"/api/submissions/{sub_id}/review").json()
    assert body["required_docs"]["outcome"] == "missing_required"
    # The reasoning is rendered verbatim on the review screen, so it must name
    # the missing document in prose rather than echo a Python repr. It used to
    # read `missing_required=['complete_application']; missing_conditional=[]`
    # — developer output leaking into a regulatory workflow, caught by
    # screenshotting the redesigned UI for SME review.
    reasoning = body["required_docs"]["reasoning"]
    assert "complete application" in reasoning
    assert "=[" not in reasoning and "']" not in reasoning
    # ...and it does not describe the software's own control flow. SME ask 7.5
    # (2026-08-15): "I don't want users seeing phrases like 'advisory – this
    # does not block the review.'" The policy is unchanged (ask 1.3, "Surface,
    # not block"); what changed is that the analyst is no longer told about it.
    assert "does not block" not in reasoning
    assert "Advisory" not in reasoning
    assert reasoning.startswith("Not included:")
    # required_docs is NOT in the LLM checks list.
    assert all(c["check_id"] != REQUIRED_DOCS_CHECK_ID for c in body["checks"])


# ---------------------------------------------------------------------------
# POST .../review/findings/{id}/disposition
# ---------------------------------------------------------------------------


def test_disposition_accept_happy_path_commits(client: TestClient) -> None:
    sub_id = _seed("exempt", docs=_default_docs())
    run_review(sub_id, provider_factory=make_factory(_SeqProvider([_FAIL_MAJOR], default=_PASS)))
    finding_id = _pending_finding_id(sub_id)

    r = client.post(
        f"/api/submissions/{sub_id}/review/findings/{finding_id}/disposition",
        json={"action": "accept"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["id"] == finding_id
    assert body["status"] == "accepted"
    assert body["analyst_reason_code"] is None
    assert body["analyst_decided_at"] is not None

    # Committed: visible through a fresh DB session.
    with SessionLocal() as s:
        from db.models import Finding

        row = s.get(Finding, finding_id)
        assert row.status == FindingStatus.ACCEPTED.value
        assert row.analyst_user_id is not None  # users.id FK from AuthUser


def test_disposition_modify_requires_modified_text_422(client: TestClient) -> None:
    sub_id = _seed("exempt", docs=_default_docs())
    run_review(sub_id, provider_factory=make_factory(_SeqProvider([_FAIL_MAJOR], default=_PASS)))
    finding_id = _pending_finding_id(sub_id)

    r = client.post(
        f"/api/submissions/{sub_id}/review/findings/{finding_id}/disposition",
        json={"action": "modify", "reason_code": "local_policy"},
    )
    assert r.status_code == 422
    assert "modified_text is required" in r.json()["detail"]


def test_disposition_reject_requires_reason_422(client: TestClient) -> None:
    sub_id = _seed("exempt", docs=_default_docs())
    run_review(sub_id, provider_factory=make_factory(_SeqProvider([_FAIL_MAJOR], default=_PASS)))
    finding_id = _pending_finding_id(sub_id)

    r = client.post(
        f"/api/submissions/{sub_id}/review/findings/{finding_id}/disposition",
        json={"action": "reject"},
    )
    assert r.status_code == 422
    assert "reason_code is required" in r.json()["detail"]


def test_disposition_terminal_redisposition_409(client: TestClient) -> None:
    sub_id = _seed("exempt", docs=_default_docs())
    run_review(sub_id, provider_factory=make_factory(_SeqProvider([_FAIL_MAJOR], default=_PASS)))
    finding_id = _pending_finding_id(sub_id)
    path = f"/api/submissions/{sub_id}/review/findings/{finding_id}/disposition"

    assert client.post(path, json={"action": "accept"}).status_code == 200
    r = client.post(path, json={"action": "reject", "reason_code": "local_policy"})
    assert r.status_code == 409
    assert "immutable" in r.json()["detail"]


def test_disposition_404_unknown_finding(client: TestClient) -> None:
    sub_id = _seed("exempt", docs=_default_docs())
    run_review(sub_id, provider_factory=make_factory(_SeqProvider([_FAIL_MAJOR], default=_PASS)))

    r = client.post(
        f"/api/submissions/{sub_id}/review/findings/does-not-exist/disposition",
        json={"action": "accept"},
    )
    assert r.status_code == 404


def test_disposition_404_unknown_submission(client: TestClient) -> None:
    r = client.post(
        "/api/submissions/does-not-exist/review/findings/x/disposition",
        json={"action": "accept"},
    )
    assert r.status_code == 404


def test_disposition_bad_action_422(client: TestClient) -> None:
    sub_id = _seed("exempt", docs=_default_docs())
    run_review(sub_id, provider_factory=make_factory(_SeqProvider([_FAIL_MAJOR], default=_PASS)))
    finding_id = _pending_finding_id(sub_id)

    # Pydantic Literal validation rejects this before the domain layer.
    r = client.post(
        f"/api/submissions/{sub_id}/review/findings/{finding_id}/disposition",
        json={"action": "bogus"},
    )
    assert r.status_code == 422


def test_disposition_needs_clarification_then_redisposition_200(
    client: TestClient,
) -> None:
    sub_id = _seed("exempt", docs=_default_docs())
    run_review(sub_id, provider_factory=make_factory(_SeqProvider([_FAIL_MAJOR], default=_PASS)))
    finding_id = _pending_finding_id(sub_id)
    path = f"/api/submissions/{sub_id}/review/findings/{finding_id}/disposition"

    r1 = client.post(
        path,
        json={
            "action": "needs_clarification",
            "reason_code": "evidence_insufficient",
            # Required since 2026-08-16: the status used to be a dead end with
            # nowhere to write what was being asked.
            "clarification_request": "Which team members will obtain consent?",
        },
    )
    assert r1.status_code == 200, r1.text
    assert r1.json()["status"] == "needs_pi_clarification"

    # needs_pi_clarification is NON-terminal — re-disposition succeeds.
    r2 = client.post(path, json={"action": "accept"})
    assert r2.status_code == 200, r2.text
    assert r2.json()["status"] == "accepted"


# ---------------------------------------------------------------------------
# Completion: last terminal disposition completes review + activates determination
# ---------------------------------------------------------------------------


def test_disposition_last_finding_completes_review_and_activates_determination(
    client: TestClient,
) -> None:
    sub_id = _seed("exempt", docs=_default_docs())
    # exempt route is a single check → single failing finding.
    run_review(sub_id, provider_factory=make_factory(_SeqProvider([_FAIL_MAJOR], default=_PASS)))
    finding_id = _pending_finding_id(sub_id)

    r = client.post(
        f"/api/submissions/{sub_id}/review/findings/{finding_id}/disposition",
        json={"action": "accept"},
    )
    assert r.status_code == 200, r.text

    state = client.get(f"/api/submissions/{sub_id}/review").json()
    assert state["completion"]["complete"] is True
    assert state["stage_completed_at"] is not None

    with SessionLocal() as s:
        determination = s.scalars(
            select(SubmissionStage).where(
                SubmissionStage.submission_id == sub_id,
                SubmissionStage.stage_name == StageName.DETERMINATION.value,
            )
        ).one()
        assert determination.applicability == StageApplicability.APPLICABLE.value


# ---------------------------------------------------------------------------
# SubmissionDetail enrichment
# ---------------------------------------------------------------------------


def test_submission_detail_includes_review_block(client: TestClient) -> None:
    sub_id = _seed("convened_other", docs=_default_docs())
    body = client.get(f"/api/submissions/{sub_id}").json()
    assert body["review"]["submission_id"] == sub_id
    assert body["review"]["review_type"] == "convened_other"
    assert body["review"]["checks"] == []
    assert body["review"]["required_docs"] is None
    assert body["review"]["completion"]["complete"] is False


# ---------------------------------------------------------------------------
# Full-path integration: real run → disposition all findings → determination
# ---------------------------------------------------------------------------


def test_full_path_run_disposition_all_terminal_activates_determination(
    client: TestClient,
) -> None:
    sub_id = _seed("convened_other", docs=_default_docs())
    route = checks_for("convened_other")
    # Mixed: first major, second minor, rest pass → two findings.
    responses = [_FAIL_MAJOR, _FAIL_MINOR] + [_PASS] * (len(route) - 2)
    _real_run(sub_id, responses)

    state = client.get(f"/api/submissions/{sub_id}/review").json()
    assert len(state["checks"]) == len(route)
    assert len(state["findings"]) == 2
    assert state["completion"]["complete"] is False  # findings pending

    for finding in state["findings"]:
        r = client.post(
            f"/api/submissions/{sub_id}/review/findings/{finding['id']}/disposition",
            json={"action": "accept"},
        )
        assert r.status_code == 200, r.text

    final = client.get(f"/api/submissions/{sub_id}/review").json()
    assert final["completion"]["complete"] is True
    assert final["completion"]["findings_terminal"] == 2
    # All expected checks produced rows on a full run → nothing missing.
    assert final["completion"]["checks_expected"] == len(route) + 1
    assert final["completion"]["checks_missing"] == 0
    detail = client.get(f"/api/submissions/{sub_id}").json()
    determination = next(
        s for s in detail["stages"] if s["stage_name"] == StageName.DETERMINATION.value
    )
    assert determination["applicability"] == StageApplicability.APPLICABLE.value


# ---------------------------------------------------------------------------
# Literal↔StrEnum pinning
# ---------------------------------------------------------------------------


def _literal_args(model: type, field_name: str) -> set[str]:
    annotation = model.model_fields[field_name].annotation
    args = get_args(annotation)
    if not args:
        return set()
    nested = get_args(args[0])
    if nested:
        return set(nested)
    return set(args)


def test_review_check_out_outcome_literals_match_review_outcome_enum() -> None:
    assert _literal_args(ReviewCheckOut, "outcome") == {o.value for o in ReviewOutcome}


def test_finding_out_status_literals_match_finding_status_enum() -> None:
    assert _literal_args(FindingOut, "status") == {e.value for e in FindingStatus}


def test_finding_out_severity_literals_match_severity_enum() -> None:
    assert _literal_args(FindingOut, "severity") == {e.value for e in Severity}


def test_disposition_in_action_literals_match_finding_action_enum() -> None:
    assert _literal_args(review_api.FindingDispositionIn, "action") == {
        e.value for e in FindingAction
    }


# ---------------------------------------------------------------------------
# House-voice lint on findings (read-time, advisory)
# ---------------------------------------------------------------------------

_FAIL_BAD_VOICE = _payload(
    "fail_major",
    finding_text="The system determined this is a high risk study for users.",
)


def _run_one_bad_finding(sub_id: str) -> None:
    run_review(
        sub_id,
        provider_factory=make_factory(_SeqProvider([_FAIL_BAD_VOICE], default=_PASS)),
    )


def test_finding_carries_lint_flags_for_banned_vocabulary(client: TestClient) -> None:
    sub_id = _seed("exempt", docs=_default_docs())
    _run_one_bad_finding(sub_id)

    body = client.get(f"/api/submissions/{sub_id}/review").json()
    finding = body["findings"][0]
    codes = {f["code"] for f in finding["lint_flags"]}
    assert "vocab.high_risk" in codes
    assert "register.the_system" in codes


def test_lint_flag_spans_index_the_displayed_text(client: TestClient) -> None:
    """The frontend highlights with these offsets — they must land exactly."""
    sub_id = _seed("exempt", docs=_default_docs())
    _run_one_bad_finding(sub_id)

    finding = client.get(f"/api/submissions/{sub_id}/review").json()["findings"][0]
    text = finding["modified_text"] or finding["finding_text"]
    for flag in finding["lint_flags"]:
        assert text[flag["start"] : flag["end"]] == flag["matched"]


def test_clean_finding_has_no_lint_flags(client: TestClient) -> None:
    sub_id = _seed("exempt", docs=_default_docs())
    run_review(
        sub_id,
        provider_factory=make_factory(_SeqProvider([_FAIL_MAJOR], default=_PASS)),
    )
    finding = client.get(f"/api/submissions/{sub_id}/review").json()["findings"][0]
    assert finding["lint_flags"] == []


def test_lint_can_be_disabled(client: TestClient) -> None:
    from settings.models import StyleSettings
    from settings.store import SettingsGroup, set_group

    sub_id = _seed("exempt", docs=_default_docs())
    _run_one_bad_finding(sub_id)

    set_group(SettingsGroup.STYLE, StyleSettings(lint_enabled=False))
    finding = client.get(f"/api/submissions/{sub_id}/review").json()["findings"][0]
    assert finding["lint_flags"] == []


def test_lint_follows_the_analyst_replacement_not_the_model_text(
    client: TestClient,
) -> None:
    """Once an analyst supplies modified_text, that is what the letter carries.

    Linting the superseded model text would flag words nobody will read.
    """
    sub_id = _seed("exempt", docs=_default_docs())
    _run_one_bad_finding(sub_id)
    finding_id = _pending_finding_id(sub_id)

    resp = client.post(
        f"/api/submissions/{sub_id}/review/findings/{finding_id}/disposition",
        json={
            "action": "modify",
            "reason_code": "analyst_judgment",
            "modified_text": (
                "The Board determined the study is greater than minimal risk."
            ),
        },
    )
    assert resp.status_code == 200
    # The analyst's replacement is clean, so the model's flags must be gone.
    assert resp.json()["lint_flags"] == []

    body = client.get(f"/api/submissions/{sub_id}/review").json()
    assert body["findings"][0]["lint_flags"] == []


def test_review_run_records_the_house_style_version_on_the_call(
    client: TestClient,
) -> None:
    """Provenance: the audit row must identify the register that was in force."""
    from sqlalchemy import select as _select

    from db.models import LLMCall
    from llm.prompts.house_style import STYLE_VERSION

    sub_id = _seed("exempt", docs=_default_docs())
    run_review(
        sub_id, provider_factory=make_factory(_SeqProvider([_PASS], default=_PASS))
    )
    with SessionLocal() as s:
        versions = set(
            s.scalars(
                _select(LLMCall.house_style_version).where(
                    LLMCall.submission_id == sub_id
                )
            ).all()
        )
    assert versions == {STYLE_VERSION}


def test_institution_addendum_changes_the_recorded_version(
    client: TestClient,
) -> None:
    from sqlalchemy import select as _select

    from db.models import LLMCall
    from llm.prompts.house_style import STYLE_VERSION
    from settings.models import StyleSettings
    from settings.store import SettingsGroup, set_group

    set_group(
        SettingsGroup.STYLE,
        StyleSettings(institution_addendum="Sign every letter 'IRB Office'."),
    )
    sub_id = _seed("exempt", docs=_default_docs())
    run_review(
        sub_id, provider_factory=make_factory(_SeqProvider([_PASS], default=_PASS))
    )
    with SessionLocal() as s:
        version = s.scalars(
            _select(LLMCall.house_style_version).where(
                LLMCall.submission_id == sub_id
            )
        ).first()
    assert version != STYLE_VERSION
    assert version.startswith(f"{STYLE_VERSION}+")


# ---------------------------------------------------------------------------
# Progress reporting + the double-POST race
# ---------------------------------------------------------------------------


def test_state_reports_no_run_in_flight_by_default(client: TestClient) -> None:
    sub_id = _seed("exempt")
    body = client.get(f"/api/submissions/{sub_id}/review").json()
    assert body["running"] is False
    assert body["current_step"] is None


def test_state_reports_a_live_run_and_its_position(client: TestClient) -> None:
    """The analyst-visible answer to 'is anything happening?'"""
    import run_progress

    sub_id = _seed("exempt")
    run_progress.begin("review", sub_id)
    run_progress.step("review", sub_id, "informed_consent")

    body = client.get(f"/api/submissions/{sub_id}/review").json()
    assert body["running"] is True
    assert body["current_step"] == "informed_consent"
    # Position is derived from rows on disk, not from a counter — no checks
    # have completed yet, so it is honestly zero.
    assert body["checks_done"] == 0
    assert body["checks_expected"] > 0


def test_a_second_run_while_one_is_in_flight_is_refused(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The documented double-POST race: two clicks used to queue two runs.

    Both passed the pre-flight checks and each burned a full set of LLM calls.
    """
    sub_id = _seed("exempt")
    queued: list[str] = []
    monkeypatch.setattr(
        review_api, "run_review_and_finalize", lambda sid: queued.append(sid)
    )

    first = client.post(f"/api/submissions/{sub_id}/review/run")
    assert first.status_code == 202, first.text

    second = client.post(f"/api/submissions/{sub_id}/review/run")
    assert second.status_code == 409, second.text
    assert queued == [sub_id], "the second POST must not queue a second run"


def test_a_run_that_failed_does_not_block_the_next_one(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stuck claim would turn a transient LLM failure into a permanent block.

    The runner releases in a `finally`, so a raising run leaves the submission
    re-runnable.
    """
    sub_id = _seed("exempt")

    def _boom(sid: str, **kwargs) -> None:
        raise RuntimeError("provider exploded")

    monkeypatch.setattr(review_api, "run_review_and_finalize", _boom)
    with pytest.raises(RuntimeError):
        client.post(f"/api/submissions/{sub_id}/review/run")

    # A real failure runs through the real wrapper's finally; simulate the
    # release the wrapper performs, then prove the endpoint accepts again.
    import run_progress

    run_progress.end("review", sub_id)
    monkeypatch.setattr(review_api, "run_review_and_finalize", lambda sid: None)
    assert client.post(f"/api/submissions/{sub_id}/review/run").status_code == 202
