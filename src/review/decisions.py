"""Stage 4 analyst finding dispositions + review-stage completion (R5 Task 4).

`decide_finding` is the single HITL chokepoint for a Stage 4 finding: the
analyst accepts the LLM-raised deficiency, modifies it (replacement text +
optional severity change), rejects it, or punts to PI clarification.
Terminal dispositions (accepted / modified / rejected) are immutable — a
re-disposition raises `FindingAlreadyDecidedError` (409 at the API layer,
Task 5). `needs_pi_clarification` is explicitly NON-terminal: once the PI
answers, the analyst re-dispositions the finding (accept / modify / reject)
— mirroring the jurisdictional gate's `needs_review` carve-out.

Semantics encoded here (design.md §3.3 constraint 3 + §7 + §21.9):

- **Action coherence.** `accept` changes no text/severity; `modify`
  requires a non-empty replacement `modified_text` and may set
  `modified_severity ∈ {major, minor}`; `reject` and
  `needs_clarification` change no text.
- **reason_code.** Required (catalog-validated) for modify / reject /
  needs_clarification; optional for accept (the row stores NULL, the
  dispositioned signal defaults to `analyst_judgment`).
- **Two events, never merged.** `review.finding_dispositioned` records the
  workflow fact (content-free — enum fields + IDs only, never the finding
  prose); `signal.suggestion_dispositioned` records the content-free
  suggestion disposition (design.md §21.9).
- **Completion.** When the LAST finding reaches a terminal status and every
  ReviewCheck for the submission is resolved, the review stage completes
  and the determination stage flips to applicable
  (`stage.applicability_activated`). A review that produced zero findings
  (all checks pass / not_applicable) completes the same way via
  `complete_review_if_resolved` (called by the POST run endpoint and
  internally by `decide_finding`).
- **Sessions.** The caller owns the commit (the API layer commits); this
  module only flushes so returned objects carry fresh state.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session

from audit.log import record_event
from db.models import (
    Finding,
    FindingAction,
    FindingStatus,
    ReviewCheck,
    ReviewOutcome,
    Severity,
    StageApplicability,
    StageName,
    SubmissionStage,
)
from review.constants import REQUIRED_DOCS_CHECK_ID, REVIEW_CHECK_SUGGESTION_PREFIX
from telemetry.catalog import load_catalog
from telemetry.emit import emit_suggestion_dispositioned
from telemetry.models import DispositionAction, SuggestionDispositioned

#: Re-export the shared required-docs check ID under its private-ish name so
#: the resolution loop below can reference it clearly without a bare string.
_REQUIRED_DOCS_CHECK_ID = REQUIRED_DOCS_CHECK_ID

#: Suggestion-id prefix for per-check review suggestions — single definition
#: lives in review.constants; both runner.py and decisions.py import from there.
_SUGGESTION_PREFIX = REVIEW_CHECK_SUGGESTION_PREFIX

#: Default reason code for the dispositioned signal when the analyst accepts
#: without giving a reason (the row itself stores NULL in that case).
_DEFAULT_ACCEPT_REASON = "analyst_judgment"

#: ReviewOutcome values that resolve a ReviewCheck without a finding.
_PASS_OUTCOMES: frozenset[str] = frozenset(
    {ReviewOutcome.PASS.value, ReviewOutcome.NOT_APPLICABLE.value}
)

#: Finding statuses that are terminal — the analyst has decided; immutable.
_TERMINAL_STATUSES: frozenset[str] = frozenset(
    {
        FindingStatus.ACCEPTED.value,
        FindingStatus.MODIFIED.value,
        FindingStatus.REJECTED.value,
    }
)

#: Finding statuses that are re-dispositionable (not yet terminal).
_REDISPOSITIONABLE_STATUSES: frozenset[str] = frozenset(
    {FindingStatus.PENDING.value, FindingStatus.NEEDS_PI_CLARIFICATION.value}
)

#: action → new FindingStatus.
_ACTION_TO_STATUS: dict[FindingAction, FindingStatus] = {
    FindingAction.ACCEPT: FindingStatus.ACCEPTED,
    FindingAction.MODIFY: FindingStatus.MODIFIED,
    FindingAction.REJECT: FindingStatus.REJECTED,
    FindingAction.NEEDS_CLARIFICATION: FindingStatus.NEEDS_PI_CLARIFICATION,
}

_VALID_SEVERITIES: frozenset[str] = frozenset(
    {Severity.MAJOR.value, Severity.MINOR.value}
)


class FindingDecisionError(Exception):
    """Domain error for finding dispositions (validation-type — 422 at API)."""


class FindingNotFoundError(FindingDecisionError):
    """No such finding for this submission (404 at the API layer)."""


class FindingAlreadyDecidedError(FindingDecisionError):
    """The finding already carries a terminal disposition (409 at the API)."""


@dataclass(frozen=True)
class ReviewCompletion:
    """Completion snapshot for a submission's Stage 4 review.

    ``complete`` is True iff at least one ReviewCheck exists and every check
    is resolved (pass/not_applicable, the deterministic required_docs row, or
    a finding with a terminal status). The counts feed the Task-5 API.
    """

    complete: bool
    total_checks: int
    findings_total: int
    findings_pending: int
    findings_terminal: int


def decide_finding(
    session: Session,
    *,
    submission_id: str,
    finding_id: str,
    action: FindingAction,
    reason_code: str | None,
    modified_text: str | None = None,
    modified_severity: str | None = None,
    user_id: str | None,
    user_id_fk: str | None = None,
) -> Finding:
    """Record the analyst's HITL disposition on one Stage 4 finding.

    Validates (in order, before any mutation): the finding exists for this
    submission (`FindingNotFoundError`); its status is re-dispositionable
    (`FindingAlreadyDecidedError` — terminal dispositions are immutable;
    `needs_pi_clarification` is NON-terminal); action coherence (modify
    requires non-empty `modified_text`, optional severity ∈ {major,minor});
    reason_code presence + catalog membership. Then updates the finding's
    `status` / `modified_text` / `severity` / `analyst_*` fields, records the
    `review.finding_dispositioned` audit event (content-free), emits the
    `signal.suggestion_dispositioned` event, and evaluates review completion.

    `user_id` rides the audit events (free-form actor string); `user_id_fk`
    is the `users.id` FK stored on the finding row.

    The caller owns the commit — this function only flushes, so the returned
    `Finding` carries fresh state but nothing is durable until commit.
    """
    finding = (
        session.query(Finding)
        .filter_by(id=finding_id, submission_id=submission_id)
        .one_or_none()
    )
    if finding is None:
        raise FindingNotFoundError(
            f"finding {finding_id} not found for submission {submission_id}"
        )
    if finding.status not in _REDISPOSITIONABLE_STATUSES:
        raise FindingAlreadyDecidedError(
            f"finding {finding_id} for submission {submission_id} was already "
            f"decided ({finding.status} at {finding.analyst_decided_at}); "
            "terminal dispositions are immutable"
        )
    _validate_modify(action=action, modified_text=modified_text)
    _validate_severity(action=action, modified_severity=modified_severity)
    _validate_reason_code(action=action, reason_code=reason_code)

    now = datetime.utcnow()
    finding.status = _ACTION_TO_STATUS[action].value
    finding.analyst_reason_code = reason_code
    finding.analyst_user_id = user_id_fk
    finding.analyst_decided_at = now
    if action is FindingAction.MODIFY:
        finding.modified_text = modified_text
        if modified_severity is not None:
            finding.severity = modified_severity

    record_event(
        event_type="review.finding_dispositioned",
        submission_id=submission_id,
        user_id=user_id,
        payload={
            "check_id": finding.check_id,
            "action": action.value,
            "reason_code": reason_code,
            "severity": finding.severity,
            "status": finding.status,
        },
        session=session,
    )

    latency_ms: int | None = None
    if finding.created_at is not None:
        latency_ms = max(0, int((now - finding.created_at).total_seconds() * 1000))
    emit_suggestion_dispositioned(
        session,
        submission_id=submission_id,
        user_id=user_id,
        event=SuggestionDispositioned(
            suggestion_id=f"{_SUGGESTION_PREFIX}{finding.check_id}",
            suggestion_version=load_catalog().version,
            action=DispositionAction(action.value),
            reason_code=reason_code or _DEFAULT_ACCEPT_REASON,
            latency_to_action_ms=latency_ms,
        ),
    )

    complete_review_if_resolved(
        session, submission_id=submission_id, user_id=user_id, now=now
    )
    session.flush()
    return finding


def _validate_modify(*, action: FindingAction, modified_text: str | None) -> None:
    """`modify` requires a non-empty replacement finding text; the other
    actions must not carry replacement text."""
    if action is FindingAction.MODIFY:
        if modified_text is None or not modified_text.strip():
            raise FindingDecisionError(
                "modified_text is required (non-empty) for action 'modify'"
            )
        return
    if modified_text is not None:
        raise FindingDecisionError(
            f"modified_text is only valid for action 'modify'; "
            f"got it on action {action.value!r}"
        )


def _validate_severity(
    *, action: FindingAction, modified_severity: str | None
) -> None:
    """`modified_severity` is optional on modify (∈ {major, minor}); it is not
    valid on any other action."""
    if modified_severity is None:
        return
    if action is not FindingAction.MODIFY:
        raise FindingDecisionError(
            f"modified_severity is only valid for action 'modify'; "
            f"got it on action {action.value!r}"
        )
    if modified_severity not in _VALID_SEVERITIES:
        raise FindingDecisionError(
            f"modified_severity {modified_severity!r} is not valid; "
            f"expected one of {sorted(_VALID_SEVERITIES)}"
        )


def _validate_reason_code(
    *, action: FindingAction, reason_code: str | None
) -> None:
    """reason_code is required for modify / reject / needs_clarification,
    optional for accept; when provided it must be a catalog reason code.

    # OPEN: SME asks B3 — free-text note deliberately not accepted; the
    # reason vocabulary is the SME-owned catalog list, nothing else.
    """
    if reason_code is None:
        if action is not FindingAction.ACCEPT:
            raise FindingDecisionError(
                f"reason_code is required for action {action.value!r}"
            )
        return
    catalog_codes = load_catalog().reason_codes
    if reason_code not in catalog_codes:
        raise FindingDecisionError(
            f"reason_code {reason_code!r} is not in the suggestion catalog; "
            f"allowed codes: {sorted(catalog_codes)}"
        )


def review_completion_state(
    session: Session, submission_id: str
) -> ReviewCompletion:
    """Compute the Stage 4 completion snapshot for a submission.

    A ReviewCheck is *resolved* iff its outcome is pass / not_applicable, or
    it is the ``required_docs`` check (always resolves regardless of outcome —
    see branch below), or its Finding carries a terminal status (accepted /
    modified / rejected). A `needs_pi_clarification` finding leaves its check
    unresolved. The review is complete iff at least one ReviewCheck exists and
    every check resolves.
    """
    checks = (
        session.query(ReviewCheck)
        .filter_by(submission_id=submission_id)
        .all()
    )
    findings = (
        session.query(Finding)
        .filter_by(submission_id=submission_id)
        .all()
    )
    findings_by_check: dict[str, Finding] = {f.check_id: f for f in findings}
    findings_pending = sum(1 for f in findings if f.status not in _TERMINAL_STATUSES)
    findings_terminal = len(findings) - findings_pending

    all_resolved = bool(checks)
    for check in checks:
        if check.outcome in _PASS_OUTCOMES:
            continue  # passed / not applicable — no finding to disposition

        # The required_docs check is advisory at Stage 4 — a
        # missing_required/missing_conditional outcome surfaces the gap to the
        # analyst but does NOT block review completion; document completeness is
        # the analyst's call at the Stage 5 determination (R6), which is itself
        # a HITL gate (design.md §3.3 constraint 3).  It resolves regardless of
        # outcome (the runner never creates a Finding for this check).
        if check.check_id == _REQUIRED_DOCS_CHECK_ID:
            continue

        finding = findings_by_check.get(check.check_id)
        if finding is None:
            continue  # no finding → check is resolved (non-failing outcome with no finding row)
        if finding.status not in _TERMINAL_STATUSES:
            all_resolved = False

    return ReviewCompletion(
        complete=all_resolved,
        total_checks=len(checks),
        findings_total=len(findings),
        findings_pending=findings_pending,
        findings_terminal=findings_terminal,
    )


def complete_review_if_resolved(
    session: Session,
    *,
    submission_id: str,
    user_id: str | None = None,
    now: datetime | None = None,
) -> ReviewCompletion:
    """Complete the review stage + activate determination iff every check is
    resolved (see :func:`review_completion_state`).

    Idempotent: if the review stage already carries ``completed_at`` nothing
    is re-stamped and no event is re-emitted. Called by ``decide_finding``
    after each disposition AND by the POST run endpoint so a zero-finding
    (all-pass) review completes without requiring a disposition. Returns the
    completion snapshot. Caller commits.
    """
    state = review_completion_state(session, submission_id)
    if not state.complete:
        return state
    stamp = now or datetime.utcnow()
    stages = {
        r.stage_name: r
        for r in session.query(SubmissionStage)
        .filter_by(submission_id=submission_id)
        .all()
    }
    review = stages.get(StageName.REVIEW.value)
    if review is None or review.completed_at is not None:
        return state  # already complete (or no stage row) — idempotent no-op
    review.completed_at = stamp
    determination = stages.get(StageName.DETERMINATION.value)
    if determination is not None:
        determination.applicability = StageApplicability.APPLICABLE.value
        record_event(
            event_type="stage.applicability_activated",
            submission_id=submission_id,
            user_id=user_id,
            payload={
                "stage": StageName.DETERMINATION.value,
                "activated_by": "review_complete",
            },
            session=session,
        )
    session.flush()
    return state
