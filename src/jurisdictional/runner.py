"""Stage 2 jurisdictional gate runner.

`run_gates(submission_id)` is the BackgroundTask entrypoint — it owns its
sessions the same way `pipeline.parse_and_deidentify` does. For each gate
in `GATE_ORDER` it:

1. resolves the gate's citations via `corpus.check_mapping` and loads the
   pinned section bodies through `corpus.loader.load_section` (the
   citation-gateway rule — no regulation text is hardcoded here);
2. calls the gate prompt through `llm.client.call` (the LLM gateway);
3. parses a `GateResultPayload` from the response, retrying once with the
   prompt's strict suffix on malformed output (same pattern as
   `deidentify.llm_verification`);
4. writes/updates the `jurisdictional_checks` row, records a
   `juris.gate_ran` audit event, and emits a `signal.suggestion_surfaced`
   telemetry event.

All three gates ALWAYS run — an LLM "no" is not a decision; the analyst
short-circuits via the HITL decision layer (R3 Task 4). Gates that already
carry an analyst decision are immutable: re-running raises
`GateRunnerError` (surfaced as a 409 at the API layer, R3 Task 5).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime
from typing import cast

from sqlalchemy.orm import Session

import run_progress as progress
import submission_text as submission_text_module
from audit.log import record_event
from corpus.check_mapping import load_check_mapping
from corpus.loader import current_corpus_version, load_section
from db.models import (
    GateName,
    GateResult,
    JurisdictionalCheck,
    StageName,
    Submission,
    SubmissionStage,
)
from db.session import SessionLocal
from jurisdictional.schemas import GateResultPayload
from llm import client as llm_client
from llm.parsing import try_parse_payload
from llm.prompts import (
    jurisdictional_human_subjects,
    jurisdictional_institution_engaged,
    jurisdictional_is_research,
)
from llm.providers import Provider, ProviderName
from settings.models import LLMSettings
from settings.store import SettingsGroup, get_group
from submission_text import SubmissionTextError
from telemetry.catalog import load_catalog
from telemetry.emit import emit_suggestion_surfaced
from telemetry.models import SuggestionSurfaced

log = logging.getLogger(__name__)

GATE_ORDER: tuple[GateName, ...] = (
    GateName.IS_RESEARCH,
    GateName.HUMAN_SUBJECTS,
    GateName.INSTITUTION_ENGAGED,
)

GATE_SUGGESTION_IDS: dict[GateName, str] = {
    gate: f"juris.gate.{gate}" for gate in GATE_ORDER
}

#: Progress key for this stage. Must match the string the API claims under.
PROGRESS_STAGE = "jurisdictional"

_GATE_PROMPT_MODULES = {
    GateName.IS_RESEARCH: jurisdictional_is_research,
    GateName.HUMAN_SUBJECTS: jurisdictional_human_subjects,
    GateName.INSTITUTION_ENGAGED: jurisdictional_institution_engaged,
}

_UNPARSEABLE_REASONING = "model output unparseable after strict retry"


class GateRunnerError(Exception):
    """Raised when the gate runner cannot (or must not) proceed."""



#: Running a stage that already has a result is a re-run, and a re-run is a
#: deliberate act by a person. So it asks the model again instead of replaying
#: the recorded answer, and `llm.cache_bypassed` records both answers and
#: whether they differed. Without this, "re-run" would quietly mean "show me
#: the same thing again", which is not what the button says.
#:
#: A re-run carrying an analyst steer would re-ask regardless -- the steer is
#: in the prompt, so the hash differs by construction. This covers the plain
#: re-run, where nothing changed but somebody asked anyway.
#: Max output tokens for one gate call. Raised from 1024 on 2026-09-12:
#: a gate answer quotes its evidence verbatim, and the current generation of
#: models spends output budget before emitting any text at all. Below this,
#: truncation was being misdiagnosed as malformed output and answered with a
#: stricter prompt, which adds no room. The gateway now escalates a cut-off
#: answer on its own -- this is the budget that stops it needing to.
_GATE_MAX_TOKENS = 4000


def _gate_already_ran(submission_id: str, gate: str) -> bool:
    with SessionLocal() as session:
        return (
            session.query(JurisdictionalCheck.id)
            .filter(
                JurisdictionalCheck.submission_id == submission_id,
                JurisdictionalCheck.gate == gate,
            )
            .first()
            is not None
        )


def assemble_submission_text(session: Session, submission_id: str) -> str:
    """Assemble the submission's de-identified text via the shared
    `submission_text` module, re-raising `SubmissionTextError` as
    `GateRunnerError` to preserve this runner's public API.
    """
    try:
        return submission_text_module.assemble_submission_text(
            session, submission_id
        )
    except SubmissionTextError as exc:
        raise GateRunnerError(str(exc)) from exc


def run_gates(
    submission_id: str,
    *,
    provider_factory: Callable[[ProviderName], Provider] | None = None,
) -> None:
    """Run all three jurisdictional gates, reporting progress as they go.

    Thin wrapper around `_run_gates`. It exists for the `finally`: the claim
    taken by the run endpoint must be released however this ends, including
    when a gate raises `GateRunnerError`. A run that failed is a run that is
    no longer happening, and a stuck flag would lock the submission out of
    ever being re-run.
    """
    try:
        _run_gates(submission_id, provider_factory=provider_factory)
    finally:
        progress.end(PROGRESS_STAGE, submission_id)


def _run_gates(
    submission_id: str,
    *,
    provider_factory: Callable[[ProviderName], Provider] | None = None,
) -> None:
    """Run all three jurisdictional gates against a submission.

    BackgroundTask entrypoint — owns its sessions like
    `pipeline.parse_and_deidentify`. `provider_factory` is threaded through
    to `llm.client.call` for test injection.

    Each gate is attempted regardless of prior gate failures — partial
    coverage beats none, and upsert semantics make a later re-run coherent.
    If any gate fails, `GateRunnerError` is raised after all gates have been
    attempted, listing which gates failed. Mirrors the catch-record-mark
    pattern in `src/pipeline.py`.
    """
    submission_found = False
    try:
        with SessionLocal() as session:
            if session.get(Submission, submission_id) is None:
                raise GateRunnerError(f"submission {submission_id} not found")
            submission_found = True
            _refuse_decided_gates(session, submission_id)
            submission_text = assemble_submission_text(session, submission_id)
            _mark_jurisdictional_entered(session, submission_id)
            session.commit()
    except Exception as exc:
        with SessionLocal() as session:
            record_event(
                event_type="juris.run_failed",
                # NULL when the submission does not exist. audit_events.
                # submission_id is a real FK, so referencing an id we just
                # reported as missing makes the ERROR HANDLER raise an
                # IntegrityError that masks the original failure. SQLite hid
                # this for months by not enforcing foreign keys at all; it
                # surfaced the first time the suite ran against Postgres.
                # Mirrors review.runner's `_audit_sid` handling.
                submission_id=submission_id if submission_found else None,
                payload={"error": str(exc)[:500]},
                session=session,
            )
            session.commit()
        raise

    llm_settings = cast(LLMSettings, get_group(SettingsGroup.LLM))
    failed_gates: list[str] = []
    for gate in GATE_ORDER:
        progress.step(PROGRESS_STAGE, submission_id, gate)
        try:
            _run_single_gate(
                submission_id=submission_id,
                gate=gate,
                submission_text=submission_text,
                llm_settings=llm_settings,
                provider_factory=provider_factory,
            )
        except Exception as exc:
            failed_gates.append(gate)
            with SessionLocal() as session:
                record_event(
                    event_type="juris.gate_failed",
                    submission_id=submission_id,
                    payload={"gate": gate, "error": str(exc)[:500]},
                    session=session,
                )
                session.commit()
            log.exception(
                "gate %s failed for submission %s", gate, submission_id
            )

    if failed_gates:
        raise GateRunnerError(
            f"submission {submission_id}: gate(s) {failed_gates} failed; "
            "see juris.gate_failed audit events for details"
        )


def _refuse_decided_gates(session: Session, submission_id: str) -> None:
    """Refuse the run if any gate carries a TERMINAL analyst decision (yes/no).

    Terminal decisions are immutable — refuse the whole run up front so no
    LLM calls are burned before the conflict surfaces. Gates with a
    `needs_review` analyst decision are explicitly non-terminal: a re-run
    resets their `analyst_*` fields to NULL (via the existing upsert path
    in `_upsert_check`) so the fresh LLM result awaits a fresh decision.

    Synchronous mirror: the ``run_jurisdictional_gates`` endpoint in
    ``src/api/jurisdictional.py`` replicates this check so the conflict
    surfaces as a 409 before any background task is queued — both must
    change together whenever the terminal-decision logic changes.
    """
    terminal_decided = (
        session.query(JurisdictionalCheck)
        .filter_by(submission_id=submission_id)
        .filter(JurisdictionalCheck.analyst_decision.is_not(None))
        .filter(
            JurisdictionalCheck.analyst_decision != GateResult.NEEDS_REVIEW.value
        )
        .all()
    )
    if terminal_decided:
        gates = sorted(row.gate for row in terminal_decided)
        raise GateRunnerError(
            f"submission {submission_id} has terminally-decided gates {gates}; "
            "terminal decisions (yes/no) are immutable — re-running is not allowed"
        )


def _mark_jurisdictional_entered(session: Session, submission_id: str) -> None:
    """Set the jurisdictional stage row's `entered_at` at run start (if null)."""
    stage = (
        session.query(SubmissionStage)
        .filter_by(
            submission_id=submission_id,
            stage_name=StageName.JURISDICTIONAL.value,
        )
        .one_or_none()
    )
    if stage is not None and stage.entered_at is None:
        stage.entered_at = datetime.utcnow()
        session.flush()


def _run_single_gate(
    *,
    submission_id: str,
    gate: GateName,
    submission_text: str,
    llm_settings: LLMSettings,
    provider_factory: Callable[[ProviderName], Provider] | None,
) -> None:
    """LLM-call one gate (with one strict retry on malformed output) and
    persist the check row + audit + signal events."""
    module = _GATE_PROMPT_MODULES[gate]
    citations = load_check_mapping()[gate].citations
    # Each gate currently has exactly one citation; first-wins if SMEs ever add more.
    regulation_text = "\n\n".join(load_section(c).body for c in citations)
    corpus_version = current_corpus_version()

    is_rerun = _gate_already_ran(submission_id, gate)
    payload: GateResultPayload | None = None
    result = None
    for strict in (False, True):
        rendered = module.render_user_prompt(
            submission_text=submission_text,
            regulation_text=regulation_text,
            corpus_version=corpus_version,
            strict=strict,
        )
        result = llm_client.call(
            provider=llm_settings.jurisdictional_provider,
            prompt_id=module.PROMPT_ID,
            prompt_version=module.PROMPT_VERSION,
            model=llm_settings.jurisdictional_model,
            system=module.SYSTEM,
            messages=[{"role": "user", "content": rendered}],
            submission_id=submission_id,
            sections_referenced=list(citations),
            max_tokens=_GATE_MAX_TOKENS,
            bypass_cache=is_rerun,
            provider_factory=provider_factory,
        )
        payload = try_parse_payload(result.text, GateResultPayload)
        if payload is not None:
            break
        log.warning(
            "gate %s for submission %s: unparseable output (strict=%s)",
            gate,
            submission_id,
            strict,
        )

    if result is None:
        raise GateRunnerError(
            f"gate {gate} for submission {submission_id}: LLM loop did not run"
        )

    with SessionLocal() as session:
        _upsert_check(
            session,
            submission_id=submission_id,
            gate=gate,
            payload=payload,
            llm_call_id=result.llm_call_id,
            prompt_version=module.PROMPT_VERSION,
            citation_section_id=citations[0],
        )
        gate_result = payload.result if payload is not None else "needs_review"
        # OPEN: SME asks B3/catalog — distinct outcome code for 'unparseable' vs
        # model-judged needs_review (catalog change, SME-owned)
        record_event(
            event_type="juris.gate_ran",
            submission_id=submission_id,
            payload={
                "gate": gate,
                "result": gate_result,
                "llm_call_id": result.llm_call_id,
            },
            session=session,
        )
        emit_suggestion_surfaced(
            session,
            submission_id=submission_id,
            user_id=None,
            event=SuggestionSurfaced(
                suggestion_id=GATE_SUGGESTION_IDS[gate],
                suggestion_version=load_catalog().version,
                outcome_code=gate_result,
                llm_call_id=result.llm_call_id,
                model=result.model,
            ),
        )
        session.commit()


def _upsert_check(
    session: Session,
    *,
    submission_id: str,
    gate: GateName,
    payload: GateResultPayload | None,
    llm_call_id: str,
    prompt_version: str,
    citation_section_id: str,
) -> None:
    """Write the gate's check row, replacing an undecided or needs_review row
    in place (the unique constraint on (submission, gate) forbids duplicates).

    When the existing row carries a `needs_review` analyst decision the
    `analyst_*` fields are reset to NULL — the fresh LLM result awaits a
    fresh HITL decision. Terminal decisions (yes/no) are immutable; that
    guard fires in `_refuse_decided_gates` before any gate runs, so this
    path should only ever see NULL or needs_review.
    """
    row = (
        session.query(JurisdictionalCheck)
        .filter_by(submission_id=submission_id, gate=gate)
        .one_or_none()
    )
    if row is not None and row.analyst_decision not in (
        None,
        GateResult.NEEDS_REVIEW.value,
    ):
        raise GateRunnerError(
            f"gate {gate} for submission {submission_id} already carries a "
            "terminal analyst decision; decided gates are immutable"
        )
    if row is None:
        row = JurisdictionalCheck(submission_id=submission_id, gate=gate)
        session.add(row)
    elif row.analyst_decision == GateResult.NEEDS_REVIEW.value:
        # Re-run resets analyst fields — fresh LLM result awaits fresh decision.
        row.analyst_decision = None
        row.analyst_action = None
        row.analyst_reason_code = None
        row.analyst_user_id = None
        row.analyst_user_name = None
        row.analyst_decided_at = None
    if payload is not None:
        row.result = payload.result
        row.evidence_excerpt = payload.evidence_excerpt
        row.reasoning = payload.reasoning
        row.confidence = payload.confidence
    else:
        row.result = "needs_review"
        row.evidence_excerpt = None
        row.reasoning = _UNPARSEABLE_REASONING
        row.confidence = None
    row.citation_section_id = citation_section_id
    row.llm_call_id = llm_call_id
    row.prompt_version = prompt_version
    session.flush()
