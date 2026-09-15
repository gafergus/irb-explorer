"""Stage 4 review-check runner.

`run_review(submission_id)` is the BackgroundTask entrypoint — it owns its
sessions the same way `triage.run_triage` and `jurisdictional.run_gates`
do. It walks the pathway-specific check route (per the confirmed triage
classification), runs one LLM call per check (with one strict retry on
malformed output), upserts a `ReviewCheck` row per check and a pending
`Finding` per failing check, then runs the deterministic required-docs
check. Every proposal is advisory only — design.md §3.3 hard constraint 3;
the analyst dispositions every finding in the HITL layer (R5 Task 4).

Routing (design.md §5.9 "Checklist Runner" + §5.13 lines 419–422):
  - exempt    → `exempt.py` only            → ``exempt_eligibility``
  - expedited → `expedited.py`              → ``expedited_eligibility``
  - convened  → walks §46.111(a)(1)–(7)+(b) → the 8 §46.111 checks
ALL review types additionally run the deterministic ``required_docs``
check. NOTE design.md routes expedited to the expedited-eligibility check
ONLY (it does NOT add the 8 §46.111 checks); see the runner report for the
discrepancy with the R5 survey's working hypothesis.

Per-check failure isolation mirrors the R3 gate runner: a check whose LLM
output cannot be parsed (after one strict retry), or whose provider call
raises, records a `review.check_failed` audit event, writes NO ReviewCheck
row for that check, and the run CONTINUES through the remaining checks. If
any check failed, `run_review` raises `ReviewRunnerError` at the very end
(after recording everything it could). Pre-flight / assembly failures
record exactly one `review.run_failed` audit event and raise immediately.

Public contract: `run_review` raises ONLY `ReviewRunnerError`.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime
from typing import Any, cast

from sqlalchemy.orm import Session

import run_progress as progress
from audit.log import record_event
from corpus.check_mapping import load_check_mapping
from corpus.loader import current_corpus_version, load_section
from db.models import (
    Finding,
    FindingStatus,
    ReviewCheck,
    ReviewOutcome,
    Severity,
    StageApplicability,
    StageName,
    Submission,
    SubmissionStage,
)
from db.session import SessionLocal
from kb.retrieve import render_kb_block, retrieve_for_check
from learning.sets import active_example_block
from llm import client as llm_client
from llm.client import CallContext
from llm.parsing import try_parse_payload
from llm.prompts.check_shared import CHECK_PROMPTS
from llm.prompts.house_style import render_style_block, style_version
from llm.providers import Provider, ProviderName
from review.constants import REQUIRED_DOCS_CHECK_ID, REVIEW_CHECK_SUGGESTION_PREFIX
from review.routing import (
    ROUTING,
    ReviewRunnerError,
    checks_for,
    fda_framework_for,
)
from review.schemas import ReviewCheckPayload
from settings.models import LLMSettings, StyleSettings
from settings.store import SettingsGroup, get_group
from submission_text import assemble_submission_text, readable_document_kinds
from telemetry.catalog import load_catalog
from telemetry.emit import emit_suggestion_surfaced
from telemetry.models import SuggestionSurfaced
from triage.document_requirements import evaluate_requirements

log = logging.getLogger(__name__)

# ROUTING, checks_for, and ReviewRunnerError now live in review.routing so
# decisions.py can import the expected-check route without a cycle; they are
# re-exported here for backwards compatibility with existing importers
# (tests + api do `from review.runner import ROUTING / checks_for /
# ReviewRunnerError`).
__all__ = [
    "ROUTING",
    "ReviewRunnerError",
    "checks_for",
    "run_review",
    "run_review_and_finalize",
]

# REQUIRED_DOCS_CHECK_ID and REVIEW_CHECK_SUGGESTION_PREFIX are the single
# definitions for the whole review package; imported from review.constants above.
# Re-export REQUIRED_DOCS_CHECK_ID as a public name so existing callers that
# import it from this module continue to work without a breaking change.
# (decisions.py uses _REQUIRED_DOCS_CHECK_ID which aliases the same constant.)

#: Stage key for review.progress. Matches the SubmissionStage name so the API
#: can ask "is the review running?" without a second vocabulary.
PROGRESS_STAGE = "review"

#: Max output tokens for a single review-check LLM call.
#:
#: Raised from 1500 on 2026-09-12. At 1500, truncation -- not malformed output
#: -- accounted for 8 of 9 strict retries across a three-model comparison, and
#: on one check (`informed_consent`, a study with two consent forms) the answer
#: did not fit twice, so no row was written and the review stayed incomplete
#: with the determination gate shut. A finding carries a verbatim evidence
#: excerpt and reasoning; on a long consent form that is simply more than 1500
#: tokens, and the reasoning models of the current generation spend output
#: budget before emitting any text at all.
#:
#: The cost of raising it is bounded and small: output tokens are billed only
#: when produced, and a check that answers in 400 tokens still costs 400. The
#: cost of leaving it was a silently incomplete review.
_CHECK_MAX_TOKENS = 8000

# Per-check suggestion-id prefix — single definition lives in review.constants.
_SUGGESTION_PREFIX = REVIEW_CHECK_SUGGESTION_PREFIX
_REQUIRED_DOCS_SUGGESTION_ID = "review.required_docs"

# A Finding carrying any of these statuses is terminal — its presence
# blocks a re-run (the analyst has already dispositioned the review).
_TERMINAL_FINDING_STATUSES: frozenset[str] = frozenset(
    {
        FindingStatus.ACCEPTED.value,
        FindingStatus.MODIFIED.value,
        FindingStatus.REJECTED.value,
    }
)

_VALID_OUTCOMES: frozenset[str] = frozenset(o.value for o in ReviewOutcome)



#: Running a check that already has a row is a re-run, and a re-run is a
#: deliberate act by a person. So it asks the model again instead of replaying
#: the recorded answer, and `llm.cache_bypassed` records both answers and
#: whether they differed. Without this, "re-run" would quietly mean "show me
#: the same thing again", which is not what the button says.
#:
#: A re-run carrying an analyst steer would re-ask regardless -- the steer is
#: in the prompt, so the hash differs by construction. This covers the plain
#: re-run, where nothing changed but somebody asked anyway. The completed-
#: review and dispositioned-finding guards in `_preflight` still refuse the
#: re-runs that must not happen at all.
def _check_already_ran(submission_id: str, check_id: str) -> bool:
    with SessionLocal() as session:
        return (
            session.query(ReviewCheck.id)
            .filter(
                ReviewCheck.submission_id == submission_id,
                ReviewCheck.check_id == check_id,
                ReviewCheck.revision_id.is_(None),
            )
            .first()
            is not None
        )


def run_review(
    submission_id: str,
    *,
    provider_factory: Callable[[ProviderName], Provider] | None = None,
) -> None:
    """Run the Stage 4 review checks against a submission.

    BackgroundTask entrypoint — owns its sessions. `provider_factory` is
    threaded through to `llm.client.call` for test injection. Always raises
    `ReviewRunnerError` on failure (never a bare exception).
    """
    _already_recorded = False
    _submission_found = False

    try:
        with SessionLocal() as session:
            if session.get(Submission, submission_id) is None:
                raise ReviewRunnerError(f"submission {submission_id} not found")
            _submission_found = True
            review_type, attached_kinds = _preflight(session, submission_id)
            submission_text = assemble_submission_text(session, submission_id)
            _mark_review_entered(session, submission_id)
            session.commit()

        corpus_version = current_corpus_version()
        llm_settings = cast(LLMSettings, get_group(SettingsGroup.LLM))
        style_settings = cast(StyleSettings, get_group(SettingsGroup.STYLE))
        catalog_version = load_catalog().version

        failed: list[str] = []
        for check_id in checks_for(review_type):
            # So the console can say which criterion is being evaluated rather
            # than leaving the analyst watching an unchanged screen for the
            # minutes this takes.
            progress.step(PROGRESS_STAGE, submission_id, check_id)
            ok = _run_one_check(
                submission_id=submission_id,
                check_id=check_id,
                submission_text=submission_text,
                corpus_version=corpus_version,
                review_type=review_type,
                llm_settings=llm_settings,
                style_settings=style_settings,
                catalog_version=catalog_version,
                provider_factory=provider_factory,
            )
            if not ok:
                failed.append(check_id)

        _run_required_docs_check(
            submission_id=submission_id,
            review_type=review_type,
            attached_kinds=attached_kinds,
            catalog_version=catalog_version,
        )

        if failed:
            _already_recorded = True  # each failure recorded its own event
            raise ReviewRunnerError(
                f"review for submission {submission_id}: "
                f"{len(failed)} check(s) failed: {', '.join(failed)}"
            )

    except ReviewRunnerError as exc:
        if not _already_recorded:
            _audit_sid = submission_id if _submission_found else None
            _record_run_failed(_audit_sid, {"error": str(exc)[:500]})
        raise
    except Exception as exc:
        _audit_sid2 = submission_id if _submission_found else None
        _record_run_failed(_audit_sid2, {"error": str(exc)[:500]})
        raise ReviewRunnerError(str(exc)) from exc


def run_review_and_finalize(
    submission_id: str,
    *,
    provider_factory: Callable[[ProviderName], Provider] | None = None,
) -> None:
    """BackgroundTask entrypoint: run the review, then finalize completion.

    The POST run endpoint queues THIS (not bare ``run_review``) so a
    zero-finding, all-pass review completes the review stage + activates the
    determination stage without requiring an analyst disposition — Task 4's
    `complete_review_if_resolved` must fire after the run produces its checks.

    Finalize runs in a ``finally`` so a fully-successful run completes even
    though ``run_review`` is fire-and-forget. It completes the review stage
    ONLY when every expected check for the submission's review type produced
    a ReviewCheck row AND all are resolved (`review_completion_state`); a
    PARTIAL run — any check that failed to produce a row (provider/parse
    failure) — leaves the review incomplete (`complete=False`), so finalize
    is a safe no-op and the analyst can re-run to evaluate the missing
    criteria. A pre-flight failure leaves zero ReviewCheck rows, likewise a
    no-op. Finalize's own errors are logged, never swallowed as success and
    never masking the runner's ``ReviewRunnerError``.
    """
    # Local import: decisions imports nothing from runner, so this is acyclic;
    # keeping it function-local avoids a module-level runner→decisions edge.
    from review.decisions import complete_review_if_resolved

    try:
        run_review(submission_id, provider_factory=provider_factory)
    finally:
        # Release the claim BEFORE finalize: a run that raised is a run that
        # is no longer happening, and leaving the flag set would lock the
        # submission out of ever being re-run.
        progress.end(PROGRESS_STAGE, submission_id)
        try:
            with SessionLocal() as session:
                complete_review_if_resolved(
                    session, submission_id=submission_id, user_id=None
                )
                session.commit()
        except Exception:  # never mask the runner result; surface for ops
            log.exception(
                "review finalize failed for submission %s", submission_id
            )


def _preflight(
    session: Session, submission_id: str
) -> tuple[str, list[str]]:
    """Validate run conditions; return ``(review_type, attached_kinds)``.

    The caller has already confirmed the submission exists. Checks: the
    REVIEW stage is `applicable`; triage is confirmed (the denormalized
    `triage_classification` is set); the review stage is not already
    `completed_at`; and no Finding carries a terminal disposition (re-run is
    otherwise allowed — it replaces undecided ReviewCheck rows + pending
    Findings in place).
    """
    submission = cast(Submission, session.get(Submission, submission_id))
    if submission.triage_classification is None:
        raise ReviewRunnerError(
            f"submission {submission_id} has no confirmed triage "
            "classification; triage must be confirmed before review runs"
        )
    stage = _review_stage(session, submission_id)
    if stage is None or stage.applicability != StageApplicability.APPLICABLE.value:
        applicability = stage.applicability if stage is not None else "missing"
        raise ReviewRunnerError(
            f"submission {submission_id}: review stage is {applicability!r}, "
            "not 'applicable' — triage must complete first"
        )
    if stage.completed_at is not None:
        raise ReviewRunnerError(
            f"submission {submission_id}: review stage is already complete; "
            "re-running a completed review is not allowed"
        )
    terminal = (
        session.query(Finding)
        .filter(
            Finding.submission_id == submission_id,
            Finding.status.in_(_TERMINAL_FINDING_STATUSES),
            Finding.revision_id.is_(None),
        )
        .first()
    )
    if terminal is not None:
        raise ReviewRunnerError(
            f"submission {submission_id} has a dispositioned finding "
            f"({terminal.status}); re-running review is not allowed"
        )
    # Removed, or not de-identified, both count as missing -- see
    # `submission_text.readable_document_kinds`, which is the one place that
    # decides it so this path cannot drift from the text the model is given.
    attached_kinds = readable_document_kinds(session, submission_id)
    return submission.triage_classification, attached_kinds


def _run_one_check(
    *,
    submission_id: str,
    check_id: str,
    submission_text: str,
    corpus_version: str,
    review_type: str | None,
    llm_settings: LLMSettings,
    style_settings: StyleSettings,
    catalog_version: str,
    provider_factory: Callable[[ProviderName], Provider] | None,
    revision_id: str | None = None,
    bypass_cache: bool | None = None,
) -> bool:
    """Run one LLM-backed review check. Returns True on success.

    On a parse double-failure OR a provider exception: records
    `review.check_failed`, writes NO ReviewCheck row, returns False (the
    caller continues to the next check and raises at the end).

    ``revision_id`` set means this is the re-review of a PI response (Stage
    5): the row and any finding land in that revision's set, beside the
    Stage 4 set and never in place of it. ``bypass_cache`` None means "decide
    from whether this check already ran" — the Stage 4 rule; a re-review
    passes True outright, since new material is a deliberate re-ask.
    """
    module = CHECK_PROMPTS[check_id]
    sections, regulation_text = _load_regulation_block(
        check_id, fda_framework_for(review_type) if review_type else None
    )
    # House voice: shapes finding_text, which flows onward into stipulations
    # and letters. PROMPT_VERSION names the template (which has the slot);
    # house_style_version names what filled it on this call.
    house_style = render_style_block(style_settings.institution_addendum)
    house_style_version = style_version(style_settings.institution_addendum)

    # Institutional context. Queried by the check's own criterion, never by the
    # submission, so retrieval is deterministic per (check_id, review_type, KB
    # state, model) — the same check on two submissions sees the same context.
    # Returns no chunks when the KB is off, unusable, or nothing clears
    # min_score, in which case NO block is injected rather than a degraded one.
    # The `outcome` is what separates those cases on the `llm_calls` row --
    # without it, a knowledge base that could not run looks exactly like one
    # with nothing relevant to say.
    with SessionLocal() as kb_session:
        kb_result = retrieve_for_check(
            kb_session,
            criterion=getattr(module, "CRITERION", ""),
            where_to_look=getattr(module, "WHERE_TO_LOOK", ""),
            review_type=review_type,
        )
    kb_chunks = kb_result.chunks
    kb_context = render_kb_block(kb_chunks)
    kb_references = [c.as_reference() for c in kb_chunks] or None

    # Institution calibration examples: analyst corrections that a reviewer
    # approved and published. The block was frozen at publish, so what goes in
    # here is byte-identical to what example_set_hash names.
    #
    # This slot is where SME ask D1 Q4 (false-positive guidance) would ALSO
    # land — but as a PROMPT_VERSION bump, portable to every institution. This
    # mechanism is local-only. It supplements D1 Q4; it does not answer it.
    with SessionLocal() as ex_session:
        examples, example_version, example_hash = active_example_block(
            ex_session, check_id
        )
    payload: ReviewCheckPayload | None = None
    llm_call_id: str | None = None
    model: str | None = None
    is_rerun = (
        bypass_cache
        if bypass_cache is not None
        else _check_already_ran(submission_id, check_id)
    )
    try:
        for strict in (False, True):
            rendered = module.render_user_prompt(  # type: ignore[attr-defined]
                submission_text=submission_text,
                regulation_text=regulation_text,
                corpus_version=corpus_version,
                house_style=house_style,
                kb_context=kb_context,
                institution_examples=examples,
                strict=strict,
            )
            result = llm_client.call(
                provider=llm_settings.review_provider,
                prompt_id=module.PROMPT_ID,  # type: ignore[attr-defined]
                prompt_version=module.PROMPT_VERSION,  # type: ignore[attr-defined]
                model=llm_settings.review_model,
                system=module.SYSTEM,  # type: ignore[attr-defined]
                messages=[{"role": "user", "content": rendered}],
                submission_id=submission_id,
                sections_referenced=sections,
                context=CallContext(
                    house_style_version=house_style_version,
                    kb_chunks_referenced=kb_references,
                    kb_retrieval_outcome=kb_result.outcome,
                    example_set_version=example_version,
                    example_set_hash=example_hash,
                ),
                max_tokens=_CHECK_MAX_TOKENS,
                bypass_cache=is_rerun,
                provider_factory=provider_factory,
            )
            llm_call_id = result.llm_call_id
            model = result.model
            payload = try_parse_payload(result.text, ReviewCheckPayload)
            if payload is not None:
                break
            log.warning(
                "review check %s for submission %s: unparseable (strict=%s)",
                check_id,
                submission_id,
                strict,
            )
    except Exception as exc:  # provider/API failure — mirror R3 per-gate
        _record_check_failed(
            submission_id, check_id, str(exc)[:500], llm_call_id, revision_id
        )
        return False

    if payload is None or payload.outcome not in _VALID_OUTCOMES:
        reason = (
            "model output unparseable after strict retry"
            if payload is None
            else f"outcome {payload.outcome!r} not a valid ReviewOutcome"
        )
        _record_check_failed(submission_id, check_id, reason, llm_call_id, revision_id)
        return False

    _persist_check(
        check_id=check_id,
        submission_id=submission_id,
        payload=payload,
        sections=sections,
        llm_call_id=cast(str, llm_call_id),
        prompt_version=module.PROMPT_VERSION,  # type: ignore[attr-defined]
        model=model,
        catalog_version=catalog_version,
        revision_id=revision_id,
    )
    return True


def _persist_check(
    *,
    check_id: str,
    submission_id: str,
    payload: ReviewCheckPayload,
    sections: list[str],
    llm_call_id: str,
    prompt_version: str,
    model: str | None,
    catalog_version: str,
    revision_id: str | None = None,
) -> None:
    """Upsert the ReviewCheck (+ a pending Finding on failure), then record
    the `review.check_ran` audit event and the content-free surfaced signal.
    One commit for this check's writes (mirrors triage's per-unit commit)."""
    first_citation = sections[0] if sections else None
    with SessionLocal() as session:
        check = _upsert_review_check(
            session,
            submission_id=submission_id,
            check_id=check_id,
            payload=payload,
            citation_section_id=first_citation,
            llm_call_id=llm_call_id,
            prompt_version=prompt_version,
            revision_id=revision_id,
        )
        _sync_finding(
            session,
            submission_id=submission_id,
            check_id=check_id,
            review_check=check,
            payload=payload,
            citation_section_id=first_citation,
            llm_call_id=llm_call_id,
            revision_id=revision_id,
        )
        record_event(
            event_type="review.check_ran",
            submission_id=submission_id,
            payload={
                "check_id": check_id,
                "outcome": payload.outcome,
                "llm_call_id": llm_call_id,
                "revision_id": revision_id,
            },
            session=session,
        )
        emit_suggestion_surfaced(
            session,
            submission_id=submission_id,
            user_id=None,
            event=SuggestionSurfaced(
                suggestion_id=f"{_SUGGESTION_PREFIX}{check_id}",
                suggestion_version=catalog_version,
                outcome_code=payload.outcome,
                llm_call_id=llm_call_id,
                model=model,
            ),
        )
        session.commit()


def _upsert_review_check(
    session: Session,
    *,
    submission_id: str,
    check_id: str,
    payload: ReviewCheckPayload,
    citation_section_id: str | None,
    llm_call_id: str,
    prompt_version: str,
    revision_id: str | None = None,
) -> ReviewCheck:
    """Replace the undecided ReviewCheck row in place (one row per check —
    per (submission_id, check_id) at Stage 4, per (revision_id, check_id)
    for a re-review; both unique at the database)."""
    row = (
        session.query(ReviewCheck)
        .filter_by(
            submission_id=submission_id, check_id=check_id, revision_id=revision_id
        )
        .one_or_none()
    )
    if row is None:
        row = ReviewCheck(
            submission_id=submission_id, check_id=check_id, revision_id=revision_id
        )
        session.add(row)
    row.outcome = payload.outcome
    row.evidence_excerpt = payload.evidence_excerpt
    row.reasoning = payload.reasoning
    row.confidence = payload.confidence
    row.citation_section_id = citation_section_id
    row.llm_call_id = llm_call_id
    row.prompt_version = prompt_version
    session.flush()
    return row


def _sync_finding(
    session: Session,
    *,
    submission_id: str,
    check_id: str,
    review_check: ReviewCheck,
    payload: ReviewCheckPayload,
    citation_section_id: str | None,
    llm_call_id: str,
    revision_id: str | None = None,
) -> None:
    """Upsert the pending Finding for a failing check, or delete a stale
    pending Finding when the check no longer fails (re-run flipped to pass).

    One finding per failing check at MVP — replaced in place on re-run. A
    Finding carrying a terminal disposition can never reach here (pre-flight
    refuses the re-run), so deleting/replacing only ever touches a pending
    Finding.
    """
    # one_or_none() relies on the one-pending-finding-per-check invariant
    # (partial unique index uq_findings_pending_per_check); a terminal finding
    # never reaches here (pre-flight refuses the re-run).
    existing = (
        session.query(Finding)
        .filter_by(
            submission_id=submission_id, check_id=check_id, revision_id=revision_id
        )
        .one_or_none()
    )
    failing = payload.outcome in (
        ReviewOutcome.FAIL_MAJOR.value,
        ReviewOutcome.FAIL_MINOR.value,
    )
    if not failing:
        if existing is not None:
            session.delete(existing)
            session.flush()
        return
    severity = (
        Severity.MAJOR
        if payload.outcome == ReviewOutcome.FAIL_MAJOR.value
        else Severity.MINOR
    )
    if existing is None:
        existing = Finding(
            submission_id=submission_id, check_id=check_id, revision_id=revision_id
        )
        session.add(existing)
    existing.review_check_id = review_check.id
    existing.severity = severity
    existing.status = FindingStatus.PENDING.value
    existing.finding_text = payload.finding_text
    existing.evidence_excerpt = payload.evidence_excerpt
    existing.citation_section_id = citation_section_id
    existing.llm_call_id = llm_call_id
    session.flush()


def _humanise_kind(kind: str) -> str:
    """`ifu_user_manual` -> `IFU / user manual`, for a human-facing sentence."""
    special = {
        "ifu_user_manual": "IFU / user manual",
        "hipaa_auth": "HIPAA authorization",
        "ib_drug_label": "investigator brochure / drug label",
        "fda_510k_pma_order": "FDA 510(k) / PMA order",
        "fda_ind_ide_letter": "FDA IND / IDE letter",
    }
    return special.get(kind, kind.replace("_", " "))


def _join(kinds: list[str]) -> str:
    names = [_humanise_kind(k) for k in kinds]
    if len(names) == 1:
        return names[0]
    return ", ".join(names[:-1]) + f" and {names[-1]}"


def _describe_gaps(gaps) -> str:
    """One or two plain sentences an analyst can act on.

    REWRITTEN 2026-08-15. SME ask 7.5 (UI4) put the previous wording in front
    of a reviewer and got this back:

        "I don't understand what the purpose of this sentence is. Is it for
        the model? The user? I don't want users seeing phrases like 'advisory
        – this does not block the review.'"

    Two separate faults, both fixed here. First, "Advisory — this does not
    block the review" describes the software's own internal control flow; an
    analyst does not need to be told what the tool will not do, and saying it
    invites the question of what else it might. Second, "Missing required:"
    reads as a field label rather than a sentence.

    The policy is unchanged and is not the analyst's problem to read about:
    ask 1.3 confirmed "Surface, not block", so a gap is shown and the review
    still completes. The analyst decides at the determination.
    """
    parts: list[str] = []
    if gaps.missing_required:
        parts.append(f"Not included: {_join(gaps.missing_required)}.")
    if gaps.missing_conditional:
        parts.append(
            f"May be needed depending on the study: "
            f"{_join(gaps.missing_conditional)}."
        )
    if not parts:
        return "All documents required for this review type are attached."
    return " ".join(parts)


def _run_required_docs_check(
    *,
    submission_id: str,
    review_type: str,
    attached_kinds: list[str],
    catalog_version: str,
    revision_id: str | None = None,
) -> str:
    """The deterministic required-documents check (always runs, every route).

    Uses the `review.required_docs` outcome vocabulary
    (complete | missing_required | missing_conditional) — NOT the per-check
    pass/fail ReviewOutcome enum. The ReviewCheck.outcome column is
    String(16), so the string is stored directly. No Finding is created.
    """
    # DUAL VOCABULARY (Task-5 API/frontend contract): the required_docs row
    # stores the review.required_docs vocabulary (complete | missing_required |
    # missing_conditional) in ReviewCheck.outcome — NOT the per-check
    # pass/fail ReviewOutcome enum that LLM-backed checks store. Consumers MUST
    # branch on check_id == "required_docs" rather than parsing outcome as a
    # single enum across all rows. See the DUAL VOCABULARY note on
    # ReviewCheck.outcome in db/models.py.
    gaps = evaluate_requirements(review_type, attached_kinds)
    if gaps.missing_required:
        outcome = "missing_required"
    elif gaps.missing_conditional:
        outcome = "missing_conditional"
    else:
        outcome = "complete"
    # Written for the analyst who reads it, not for a log. This string is
    # rendered verbatim on the review screen; a Python repr of a list is
    # developer output leaking into a regulatory workflow.
    reasoning = _describe_gaps(gaps)
    with SessionLocal() as session:
        row = (
            session.query(ReviewCheck)
            .filter_by(
                submission_id=submission_id,
                check_id=REQUIRED_DOCS_CHECK_ID,
                revision_id=revision_id,
            )
            .one_or_none()
        )
        if row is None:
            row = ReviewCheck(
                submission_id=submission_id,
                check_id=REQUIRED_DOCS_CHECK_ID,
                revision_id=revision_id,
            )
            session.add(row)
        row.outcome = outcome
        row.evidence_excerpt = None
        row.reasoning = reasoning
        row.confidence = None
        row.citation_section_id = None
        row.llm_call_id = None
        row.prompt_version = None
        session.flush()
        record_event(
            event_type="review.required_docs_checked",
            submission_id=submission_id,
            payload={
                "outcome": outcome,
                "missing_required": gaps.missing_required,
                "missing_conditional": gaps.missing_conditional,
                "revision_id": revision_id,
            },
            session=session,
        )
        emit_suggestion_surfaced(
            session,
            submission_id=submission_id,
            user_id=None,
            event=SuggestionSurfaced(
                suggestion_id=_REQUIRED_DOCS_SUGGESTION_ID,
                suggestion_version=catalog_version,
                outcome_code=outcome,
                llm_call_id=None,
                model=None,
            ),
        )
        session.commit()
    return outcome


def _load_regulation_block(
    check_id: str, fda_framework: str | None = None
) -> tuple[list[str], str]:
    """Resolve a check's citations and load their pinned section bodies (the
    citation-gateway rule — no regulation text is hardcoded here).

    ``fda_framework`` ("drug" / "device" / None) comes from the submission's
    review type. When set, the check's FDA citations are appended to its
    45 CFR 46 ones — SME ask 2.3: the FDA checks run "in tandem with the HHS
    regulations", never instead of them. That is why the HHS block is built
    first and the FDA block appended, both under the same AUTHORITATIVE fence.

    Returns ``(sections_referenced, regulation_text)``.
    """
    mapping = load_check_mapping()
    sections: list[str] = []
    for citation in mapping[check_id].citations_for(fda_framework):
        if citation not in sections:
            sections.append(citation)

    # Two citations into the same section (e.g. `limited_irb_review` cites both
    # § 46.111(a)(7) and (a)(8)) resolve to ONE file, because subsection IDs
    # collapse to their parent. Dedupe on the resolved body so the section is
    # injected once — `sections` still carries every citation verbatim, since
    # that list is what rides the audit trail as `sections_referenced`.
    parts: list[str] = []
    seen_bodies: set[str] = set()
    for section_id in sections:
        section = load_section(section_id)
        key = str(section.source_path)
        if key in seen_bodies:
            continue
        seen_bodies.add(key)
        parts.append(f"===== {section.citation} ({section_id}) =====\n{section.body}")
    return sections, "\n\n".join(parts)


def _review_stage(session: Session, submission_id: str) -> SubmissionStage | None:
    return (
        session.query(SubmissionStage)
        .filter_by(submission_id=submission_id, stage_name=StageName.REVIEW.value)
        .one_or_none()
    )


def _mark_review_entered(session: Session, submission_id: str) -> None:
    """Set the review stage row's `entered_at` (if null)."""
    stage = _review_stage(session, submission_id)
    if stage is not None and stage.entered_at is None:
        stage.entered_at = datetime.utcnow()
        session.flush()


def _record_check_failed(
    submission_id: str,
    check_id: str,
    reason: str,
    llm_call_id: str | None,
    revision_id: str | None = None,
) -> None:
    """Record a `review.check_failed` audit event in its own short session."""
    with SessionLocal() as session:
        record_event(
            event_type="review.check_failed",
            submission_id=submission_id,
            payload={
                "check_id": check_id,
                "reason": reason,
                "llm_call_id": llm_call_id,
                "revision_id": revision_id,
            },
            session=session,
        )
        session.commit()


def _record_run_failed(submission_id: str | None, payload: dict[str, Any]) -> None:
    """Record a `review.run_failed` audit event in its own short session.

    ``submission_id`` is ``None`` when the submission was not found — passing
    ``None`` avoids writing an FK reference to a nonexistent row.
    """
    with SessionLocal() as session:
        record_event(
            event_type="review.run_failed",
            submission_id=submission_id,
            payload=payload,
            session=session,
        )
        session.commit()
