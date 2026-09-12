"""Stage 3 triage classification runner.

`run_triage(submission_id)` is the BackgroundTask entrypoint — it owns its
sessions the same way `jurisdictional.run_gates` does. One LLM call (with
one strict retry on malformed output) proposes a review-type classification
plus Subpart B/C/D flags; the analyst confirms or modifies via the HITL
decision layer (R4 Task 4). The proposal is advisory only — design.md §3.3
hard constraint 3.

Failure asymmetry vs the Stage 2 gates: a gate that cannot parse model
output still writes a `needs_review` check row, because "this gate needs a
human" is itself a meaningful gate result. A triage classification row
without a review type is meaningless — there is no `needs_review` pathway
among the seven outcomes — so on unparseable output (after the strict
retry) NO row is written; a `triage.run_failed` audit event records the
failure and `TriageRunnerError` is raised for the caller to surface.

Public contract: `run_triage` raises ONLY `TriageRunnerError`. Every
failure path leaves exactly one `triage.run_failed` audit row — the outer
handler records for all unexpected (non-`TriageRunnerError`) exceptions,
while internal paths that already recorded set `_already_recorded = True`
so the outer handler skips a second write.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime
from typing import Any, cast

from sqlalchemy.orm import Session

from audit.log import record_event
from corpus.check_mapping import load_check_mapping
from corpus.loader import current_corpus_version, load_section
from db.models import (
    StageApplicability,
    StageName,
    Submission,
    SubmissionStage,
    TriageClassification,
)
from db.session import SessionLocal
from llm import client as llm_client
from llm.parsing import try_parse_payload
from llm.prompts import triage_classifier
from llm.providers import Provider, ProviderName
from settings.models import LLMSettings
from settings.store import SettingsGroup, get_group
from submission_text import assemble_submission_text
from telemetry.catalog import load_catalog
from telemetry.emit import emit_suggestion_surfaced
from telemetry.models import SuggestionSurfaced
from triage.schemas import TriageResultPayload

log = logging.getLogger(__name__)

TRIAGE_SUGGESTION_ID = "triage.classification"

# The check_to_section.yaml entries whose citations form the classifier's
# corpus-injected regulation block. Order is prompt-stable — do not reorder
# without bumping the prompt version.
TRIAGE_CHECK_IDS: tuple[str, ...] = (
    "exempt_eligibility",
    "expedited_eligibility",
    "subpart_b_applicability",
    "subpart_c_applicability",
    "subpart_d_applicability",
)

_UNPARSEABLE_ERROR = "model output unparseable after strict retry"


class TriageRunnerError(Exception):
    """Raised when the triage runner cannot (or must not) proceed."""



#: Running a stage that already has a result is a re-run, and a re-run is a
#: deliberate act by a person. So it asks the model again instead of replaying
#: the recorded answer, and `llm.cache_bypassed` records both answers and
#: whether they differed. Without this, "re-run" would quietly mean "show me
#: the same thing again", which is not what the button says.
#:
#: A re-run carrying an analyst steer would re-ask regardless -- the steer is
#: in the prompt, so the hash differs by construction. This covers the plain
#: re-run, where nothing changed but somebody asked anyway.
#: Max output tokens for one triage call. Raised from 1024 on 2026-09-12:
#: a triage answer quotes its evidence verbatim, and the current generation of
#: models spends output budget before emitting any text at all. Below this,
#: truncation was being misdiagnosed as malformed output and answered with a
#: stricter prompt, which adds no room. The gateway now escalates a cut-off
#: answer on its own -- this is the budget that stops it needing to.
_TRIAGE_MAX_TOKENS = 4000


def _already_classified(submission_id: str) -> bool:
    with SessionLocal() as session:
        return (
            session.query(TriageClassification.id)
            .filter(TriageClassification.submission_id == submission_id)
            .first()
            is not None
        )


def run_triage(
    submission_id: str,
    *,
    provider_factory: Callable[[ProviderName], Provider] | None = None,
) -> None:
    """Run the triage classifier against a submission.

    BackgroundTask entrypoint — owns its sessions. `provider_factory` is
    threaded through to `llm.client.call` for test injection.

    Always raises `TriageRunnerError` on failure (never a bare exception).
    Every failure leaves exactly one `triage.run_failed` audit row:
    - Internal paths that already recorded the event set `_already_recorded`
      before raising `TriageRunnerError`, so the outer handler skips writing.
    - All other exceptions (provider errors, unexpected crashes) are caught
      by the outer handler, which records the event then re-raises wrapped
      as `TriageRunnerError`.
    """
    _already_recorded = False
    llm_call_id_for_error: str | None = None
    # Tracks whether the submission row was confirmed to exist; if not, audit
    # events must use submission_id=None to avoid writing an FK to a phantom row.
    _submission_found = False

    try:
        with SessionLocal() as session:
            # Check existence first so _submission_found is set before any other
            # preflight check raises — the FK is only valid once the row exists.
            if session.get(Submission, submission_id) is None:
                raise TriageRunnerError(f"submission {submission_id} not found")
            _submission_found = True
            _preflight(session, submission_id)
            submission_text = assemble_submission_text(session, submission_id)
            _mark_triage_entered(session, submission_id)
            session.commit()

        sections, regulation_text = _load_regulation_block()
        corpus_version = current_corpus_version()
        llm_settings = cast(LLMSettings, get_group(SettingsGroup.LLM))

        is_rerun = _already_classified(submission_id)
        payload: TriageResultPayload | None = None
        result = None
        for strict in (False, True):
            rendered = triage_classifier.render_user_prompt(
                submission_text=submission_text,
                regulation_text=regulation_text,
                corpus_version=corpus_version,
                strict=strict,
            )
            try:
                result = llm_client.call(
                    provider=llm_settings.triage_provider,
                    prompt_id=triage_classifier.PROMPT_ID,
                    prompt_version=triage_classifier.PROMPT_VERSION,
                    model=llm_settings.triage_model,
                    system=triage_classifier.SYSTEM,
                    messages=[{"role": "user", "content": rendered}],
                    submission_id=submission_id,
                    sections_referenced=sections,
                    max_tokens=_TRIAGE_MAX_TOKENS,
                    bypass_cache=is_rerun,
                    provider_factory=provider_factory,
                )
                llm_call_id_for_error = result.llm_call_id
            except Exception:
                # llm.client writes the llm_calls row before re-raising;
                # that row is the audit recovery path for the failed call.
                raise
            payload = try_parse_payload(result.text, TriageResultPayload)
            if payload is not None:
                break
            log.warning(
                "triage for submission %s: unparseable output (strict=%s)",
                submission_id,
                strict,
            )

        if payload is None or result is None:
            # No row — see the module docstring for the asymmetry vs gates.
            _record_run_failed(
                submission_id,
                {
                    "error": _UNPARSEABLE_ERROR,
                    "llm_call_id": result.llm_call_id if result else None,
                },
            )
            _already_recorded = True
            raise TriageRunnerError(
                f"triage for submission {submission_id}: {_UNPARSEABLE_ERROR}"
            )

        with SessionLocal() as session:
            _upsert_classification(
                session,
                submission_id=submission_id,
                payload=payload,
                llm_call_id=result.llm_call_id,
                prompt_version=triage_classifier.PROMPT_VERSION,
            )
            record_event(
                event_type="triage.proposed",
                submission_id=submission_id,
                payload={
                    "review_type": payload.review_type,
                    "subpart_b": payload.subpart_b,
                    "subpart_c": payload.subpart_c,
                    "subpart_d": payload.subpart_d,
                    "llm_call_id": result.llm_call_id,
                },
                session=session,
            )
            emit_suggestion_surfaced(
                session,
                submission_id=submission_id,
                user_id=None,
                event=SuggestionSurfaced(
                    suggestion_id=TRIAGE_SUGGESTION_ID,
                    suggestion_version=load_catalog().version,
                    outcome_code=payload.review_type,
                    llm_call_id=result.llm_call_id,
                    model=result.model,
                ),
            )
            session.commit()

    except TriageRunnerError as exc:
        if not _already_recorded:
            err_payload_tre: dict[str, Any] = {"error": str(exc)[:500]}
            if llm_call_id_for_error is not None:
                err_payload_tre["llm_call_id"] = llm_call_id_for_error
            _audit_sid = submission_id if _submission_found else None
            _record_run_failed(_audit_sid, err_payload_tre)
        raise
    except Exception as exc:
        err_payload: dict[str, Any] = {"error": str(exc)[:500]}
        if llm_call_id_for_error is not None:
            err_payload["llm_call_id"] = llm_call_id_for_error
        _audit_sid2 = submission_id if _submission_found else None
        _record_run_failed(_audit_sid2, err_payload)
        raise TriageRunnerError(str(exc)) from exc


def _preflight(session: Session, submission_id: str) -> None:
    """Validate the run conditions before any LLM call is burned.

    The caller has already confirmed the submission exists. This function
    checks: the TRIAGE stage is `applicable` (jurisdictional must have
    completed and not short-circuited), and triage has not been
    analyst-confirmed (a confirmed triage is immutable).
    """
    submission = session.get(Submission, submission_id)
    if submission is not None and submission.triage_confirmed_at is not None:  # submission always non-None here
        raise TriageRunnerError(
            f"submission {submission_id} has a confirmed triage classification; "
            "confirmed triage is immutable — re-running is not allowed"
        )
    stage = (
        session.query(SubmissionStage)
        .filter_by(
            submission_id=submission_id,
            stage_name=StageName.TRIAGE.value,
        )
        .one_or_none()
    )
    if stage is None or stage.applicability != StageApplicability.APPLICABLE.value:
        applicability = stage.applicability if stage is not None else "missing"
        raise TriageRunnerError(
            f"submission {submission_id}: triage stage is {applicability!r}, "
            "not 'applicable' — the jurisdictional stage must complete first"
        )


def _load_regulation_block() -> tuple[list[str], str]:
    """Resolve the union of the triage checks' citations and load their
    pinned section bodies (the citation-gateway rule — no regulation text
    is hardcoded here).

    Returns ``(sections_referenced, regulation_text)``.
    """
    mapping = load_check_mapping()
    sections: list[str] = []
    for check_id in TRIAGE_CHECK_IDS:
        for citation in mapping[check_id].citations:
            if citation not in sections:
                sections.append(citation)
    parts: list[str] = []
    for section_id in sections:
        section = load_section(section_id)
        parts.append(f"===== {section.citation} ({section_id}) =====\n{section.body}")
    return sections, "\n\n".join(parts)


def _upsert_classification(
    session: Session,
    *,
    submission_id: str,
    payload: TriageResultPayload,
    llm_call_id: str,
    prompt_version: str,
) -> None:
    """Write the classification row, replacing an analyst-undecided row in
    place (the unique constraint on submission_id forbids duplicates).

    A row that already carries an analyst decision is immutable — that
    state is also guarded up front in `_preflight` via
    `Submission.triage_confirmed_at`, but the guard repeats here so a race
    (or a decided-but-unconfirmed row) cannot be silently overwritten.
    """
    row = (
        session.query(TriageClassification)
        .filter_by(submission_id=submission_id)
        .one_or_none()
    )
    if row is not None and (
        row.analyst_action is not None or row.analyst_decided_at is not None
    ):
        raise TriageRunnerError(
            f"triage classification for submission {submission_id} already "
            "carries an analyst decision; decided classifications are immutable"
        )
    if row is None:
        row = TriageClassification(submission_id=submission_id)
        session.add(row)
    row.proposed_review_type = payload.review_type
    row.subpart_b = payload.subpart_b
    row.subpart_c = payload.subpart_c
    row.subpart_d = payload.subpart_d
    row.evidence_excerpt = payload.evidence_excerpt
    row.reasoning = payload.reasoning
    row.confidence = payload.confidence
    row.llm_call_id = llm_call_id
    row.prompt_version = prompt_version
    session.flush()


def _mark_triage_entered(session: Session, submission_id: str) -> None:
    """Set the triage stage row's `entered_at` (if null)."""
    stage = (
        session.query(SubmissionStage)
        .filter_by(
            submission_id=submission_id,
            stage_name=StageName.TRIAGE.value,
        )
        .one_or_none()
    )
    if stage is not None and stage.entered_at is None:
        stage.entered_at = datetime.utcnow()
        session.flush()


def _record_run_failed(submission_id: str | None, payload: dict[str, Any]) -> None:
    """Record a `triage.run_failed` audit event in its own short session.

    ``submission_id`` is ``None`` when the submission was not found — passing
    ``None`` avoids writing an FK reference to a nonexistent row.
    """
    with SessionLocal() as session:
        record_event(
            event_type="triage.run_failed",
            submission_id=submission_id,
            payload=payload,
            session=session,
        )
        session.commit()
