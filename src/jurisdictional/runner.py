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

import json
import logging
import re
from collections.abc import Callable
from datetime import datetime
from typing import cast

from pydantic import ValidationError
from sqlalchemy.orm import Session

from audit.log import record_event
from corpus.check_mapping import load_check_mapping
from corpus.loader import current_corpus_version, load_section
from db.models import (
    DeidStatus,
    Document,
    GateName,
    GateResult,
    JurisdictionalCheck,
    StageName,
    Submission,
    SubmissionStage,
)
from db.session import SessionLocal
from ingest.storage import read_text
from jurisdictional.schemas import GateResultPayload
from llm import client as llm_client
from llm.prompts import (
    jurisdictional_human_subjects,
    jurisdictional_institution_engaged,
    jurisdictional_is_research,
)
from llm.providers import Provider, ProviderName
from settings.models import LLMSettings
from settings.store import SettingsGroup, get_group
from telemetry.catalog import load_catalog
from telemetry.emit import emit_suggestion_surfaced
from telemetry.models import SuggestionSurfaced

log = logging.getLogger(__name__)

# ~100k tokens; truncate assembled submission text at this byte limit.
MAX_SUBMISSION_TEXT_CHARS = 400_000

GATE_ORDER: tuple[GateName, ...] = (
    GateName.IS_RESEARCH,
    GateName.HUMAN_SUBJECTS,
    GateName.INSTITUTION_ENGAGED,
)

GATE_SUGGESTION_IDS: dict[GateName, str] = {
    gate: f"juris.gate.{gate}" for gate in GATE_ORDER
}

_GATE_PROMPT_MODULES = {
    GateName.IS_RESEARCH: jurisdictional_is_research,
    GateName.HUMAN_SUBJECTS: jurisdictional_human_subjects,
    GateName.INSTITUTION_ENGAGED: jurisdictional_institution_engaged,
}

_UNPARSEABLE_REASONING = "model output unparseable after strict retry"

_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)


class GateRunnerError(Exception):
    """Raised when the gate runner cannot (or must not) proceed."""


def assemble_submission_text(session: Session, submission_id: str) -> str:
    """Concatenate the de-identified text of every `deid_status == done`
    document on the submission, with document-kind headers.

    Reads each document's `deidentified_path` blob (JSON written by
    `pipeline.deidentify_document_task`) and extracts `redacted_text`.
    Raises `GateRunnerError` when no de-identified document exists.
    """
    documents = (
        session.query(Document)
        .filter_by(submission_id=submission_id, deid_status=DeidStatus.DONE.value)
        .order_by(Document.created_at, Document.id)
        .all()
    )
    parts: list[str] = []
    skipped_pathless = 0
    for doc in documents:
        if not doc.deidentified_path:
            log.warning(
                "document %s on submission %s has deid_status=done but no "
                "deidentified_path — skipping",
                doc.id,
                submission_id,
            )
            skipped_pathless += 1
            continue
        try:
            blob = json.loads(read_text(doc.deidentified_path))
        except Exception as exc:
            raise GateRunnerError(
                f"de-identified blob unreadable for document {doc.id}: {exc}"
            ) from exc
        parts.append(
            f"=== {doc.kind}: {doc.filename} ===\n\n{blob['redacted_text']}"
        )
    if not parts:
        if skipped_pathless:
            # All deid_status=done docs were pathless — give a specific message.
            raise GateRunnerError(
                f"submission {submission_id} has {skipped_pathless} de-identified "
                "document(s) with deid_status=done but none have a deidentified_path"
            )
        raise GateRunnerError(
            f"submission {submission_id} has no de-identified documents — "
            "gates need de-identified text to run"
        )

    assembled = "\n\n".join(parts)

    # Text budget: truncate at a document boundary where possible.
    # OPEN: real chunking strategy for oversize submissions (R5 shares this problem)
    if len(assembled) > MAX_SUBMISSION_TEXT_CHARS:
        original_size = len(assembled)
        # Walk backwards from the limit to find the last document boundary.
        cutoff = assembled.rfind("\n\n===", 0, MAX_SUBMISSION_TEXT_CHARS)
        if cutoff <= 0:
            cutoff = MAX_SUBMISSION_TEXT_CHARS
        assembled = (
            assembled[:cutoff]
            + "\n\n=== TRUNCATED: submission text exceeded budget ==="
        )
        log.warning(
            "submission %s: assembled text %d chars exceeds budget %d; "
            "truncated at char %d",
            submission_id,
            original_size,
            MAX_SUBMISSION_TEXT_CHARS,
            cutoff,
        )

    return assembled


def run_gates(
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
    try:
        with SessionLocal() as session:
            if session.get(Submission, submission_id) is None:
                raise GateRunnerError(f"submission {submission_id} not found")
            _refuse_decided_gates(session, submission_id)
            submission_text = assemble_submission_text(session, submission_id)
            _mark_jurisdictional_entered(session, submission_id)
            session.commit()
    except Exception as exc:
        with SessionLocal() as session:
            record_event(
                event_type="juris.run_failed",
                submission_id=submission_id,
                payload={"error": str(exc)[:500]},
                session=session,
            )
            session.commit()
        raise

    llm_settings = cast(LLMSettings, get_group(SettingsGroup.LLM))
    failed_gates: list[str] = []
    for gate in GATE_ORDER:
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
            max_tokens=1024,
            provider_factory=provider_factory,
        )
        payload = _try_parse_payload(result.text)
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


def _try_parse_payload(text: str) -> GateResultPayload | None:
    """Best-effort `GateResultPayload` extraction from a model response.

    Accepts bare JSON or JSON inside a markdown code fence. Tolerates
    trailing prose after valid JSON via raw_decode. Returns None on any
    parse/validation failure (caller retries with the strict suffix).
    """
    if not text:
        return None
    candidates: list[str] = []
    stripped = text.strip()
    if stripped.startswith("{"):
        candidates.append(stripped)
    fence = _JSON_FENCE_RE.search(stripped)
    if fence:
        candidates.append(fence.group(1))
    decoder = json.JSONDecoder()
    for candidate in candidates:
        try:
            obj, _ = decoder.raw_decode(candidate)
            return GateResultPayload.model_validate(obj)
        except (json.JSONDecodeError, ValidationError) as exc:
            log.debug("_try_parse_payload: parse attempt failed: %s", exc)
            continue
    return None
