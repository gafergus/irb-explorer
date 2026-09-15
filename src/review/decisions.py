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
- **Completion.** The review completes (and the determination stage flips to
  applicable, `stage.applicability_activated`) ONLY when EVERY expected check
  for the confirmed review type produced a row AND every present check is
  resolved. So the LAST finding reaching a terminal status completes the
  review only if no expected check is missing; a partial run (any check
  failed to produce a row) leaves the review incomplete so the analyst can
  re-run. A review that produced zero findings (all expected checks ran and
  pass / not_applicable) completes the same way via
  `complete_review_if_resolved` (called by the POST run endpoint and
  internally by `decide_finding`).
- **Sessions.** The caller owns the commit (the API layer commits); this
  module only flushes so returned objects carry fresh state.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session

from attribution import actor_display_name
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
    Submission,
    SubmissionStage,
)
from review.constants import REQUIRED_DOCS_CHECK_ID, REVIEW_CHECK_SUGGESTION_PREFIX
from review.routing import checks_for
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

    ``complete`` is True iff EVERY expected check for the submission's
    confirmed review type produced a ReviewCheck row AND every present check
    is resolved (pass/not_applicable, the deterministic required_docs row, or
    a finding with a terminal status). A partial run — any expected check
    that failed to produce a row (provider/parse failure) — leaves
    ``complete=False`` with ``checks_missing > 0`` so the analyst can re-run
    before the determination gate opens; the system must not open the Stage 5
    determination on a review that never evaluated some regulatory criteria
    (design.md §3.3 constraint 3). The counts feed the Task-5 API.

    ``checks_expected`` is the size of the expected set (route + required_docs)
    for the confirmed review type; ``checks_missing`` is how many of those
    produced no row. Both are 0 when the review type is unconfirmed.
    """

    complete: bool
    total_checks: int
    checks_expected: int
    checks_missing: int
    findings_total: int
    findings_pending: int
    findings_terminal: int


def _stage_4_finding(session: Session, submission_id: str, finding_id: str) -> Finding:
    """The finding an analyst may disposition or reopen: a Stage 4 one.

    A finding the Stage 5 re-review wrote (`revision_id` set) is not
    dispositioned. It is the model's reading of the PI's response, shown
    beside the stipulation it speaks to; the analyst's decision on that
    response is the stipulation's adequacy, made through
    `mark_stipulation_adequacy`. Letting it be dispositioned here would give
    the same response two records that could disagree, and would let a
    later re-review overwrite a decision.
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
    if finding.revision_id is not None:
        raise FindingDecisionError(
            f"finding {finding_id} belongs to the re-review of a PI response; "
            "judge the stipulation's adequacy instead"
        )
    return finding


def decide_finding(
    session: Session,
    *,
    submission_id: str,
    finding_id: str,
    action: FindingAction,
    reason_code: str | None,
    modified_text: str | None = None,
    modified_severity: str | None = None,
    clarification_request: str | None = None,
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
    is the `users.id` stored on the finding row, beside the display-name
    snapshot taken here (see attribution.py).

    The caller owns the commit — this function only flushes, so the returned
    `Finding` carries fresh state but nothing is durable until commit.
    """
    finding = _stage_4_finding(session, submission_id, finding_id)
    if finding.status not in _REDISPOSITIONABLE_STATUSES:
        raise FindingAlreadyDecidedError(
            f"finding {finding_id} for submission {submission_id} was already "
            f"decided ({finding.status} at {finding.analyst_decided_at}); "
            "terminal dispositions are immutable"
        )
    _validate_modify(action=action, modified_text=modified_text)
    _validate_severity(action=action, modified_severity=modified_severity)
    _validate_reason_code(action=action, reason_code=reason_code)
    _validate_clarification(action=action, clarification_request=clarification_request)

    now = datetime.utcnow()
    finding.status = _ACTION_TO_STATUS[action].value
    finding.analyst_reason_code = reason_code
    finding.analyst_user_id = user_id_fk
    finding.analyst_user_name = actor_display_name(session, user_id_fk)
    finding.analyst_decided_at = now
    if action is FindingAction.MODIFY:
        finding.modified_text = modified_text
        if modified_severity is not None:
            finding.severity = modified_severity
    if action is FindingAction.NEEDS_CLARIFICATION:
        finding.clarification_request = (clarification_request or "").strip()

    record_event(
        event_type="review.finding_dispositioned",
        submission_id=submission_id,
        user_id=user_id,
        user_id_fk=user_id_fk,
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


def reopen_finding(
    session: Session,
    *,
    submission_id: str,
    finding_id: str,
    reason: str | None = None,
    user_id: str | None,
    user_id_fk: str | None = None,
) -> Finding:
    """Undo a disposition, returning the finding to `pending`.

    **Why this exists.** Terminal dispositions were immutable: one click on
    Accept, Modify or Reject and the finding could never be revisited. That is
    defensible as a record-keeping stance and indefensible as an interface —
    a mis-click was permanent, and `needs_pi_clarification` was worse, because
    it left the check unresolved so the review could never complete either.
    Pressing a button once should not trap a submission.

    **What immutability was protecting, and how that is preserved.** The point
    was never that an analyst cannot change their mind; it was that the record
    must not quietly rewrite itself. So this does not erase anything. The
    original `review.finding_dispositioned` event stays in the audit trail,
    this adds a `review.finding_reopened` event carrying the status being
    undone, and a later re-disposition adds its own. Accept → reopen → reject
    reads as three deliberate acts in order, which is a better record than a
    single accept that someone was stuck with.

    Idempotent on an already-pending finding: reopening one is a no-op rather
    than an error, because the button may be clicked twice.
    """
    finding = _stage_4_finding(session, submission_id, finding_id)
    if finding.status == FindingStatus.PENDING.value:
        return finding

    previous_status = finding.status
    previous_reason = finding.analyst_reason_code

    finding.status = FindingStatus.PENDING.value
    finding.analyst_reason_code = None
    finding.analyst_user_id = None
    finding.analyst_user_name = None
    finding.analyst_decided_at = None
    # `modified_text` and `clarification_request` are deliberately KEPT. An
    # analyst reopening a finding to adjust their wording should not have to
    # retype it, and the audit trail records what the disposition was either
    # way.

    record_event(
        event_type="review.finding_reopened",
        submission_id=submission_id,
        user_id=user_id,
        user_id_fk=user_id_fk,
        payload={
            "check_id": finding.check_id,
            "previous_status": previous_status,
            "previous_reason_code": previous_reason,
            "reason": (reason or "").strip()[:200] or None,
        },
        session=session,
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


def _validate_clarification(
    *, action: FindingAction, clarification_request: str | None
) -> None:
    """`needs_clarification` requires the question; nothing else accepts one.

    Requiring the text is what turns this status from a dead end into a step:
    the analyst has to say what they are asking before the submission can sit
    waiting on an answer.
    """
    if action is FindingAction.NEEDS_CLARIFICATION:
        if clarification_request is None or not clarification_request.strip():
            raise FindingDecisionError(
                "clarification_request is required for action "
                "'needs_clarification' — say what you are asking the "
                "investigator, so the finding is not left waiting on a "
                "question nobody wrote down"
            )
        return
    if clarification_request is not None:
        raise FindingDecisionError(
            f"clarification_request is only valid for action "
            f"'needs_clarification'; got it on action {action.value!r}"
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

    Completion requires BOTH conditions:

    1. **Every expected check produced a row.** The expected set is
       ``checks_for(review_type) | {required_docs}`` for the submission's
       confirmed triage classification. A per-check provider/parse failure
       writes NO ReviewCheck row (the runner raises at the end), so a partial
       run leaves ``expected - present`` non-empty. Any missing expected check
       → ``complete=False`` (``checks_missing`` counts them). This stops the
       Stage 5 determination gate from opening on a review that never
       evaluated some regulatory criteria (design.md §3.3 constraint 3).
    2. **Every present check is resolved.** A ReviewCheck is *resolved* iff its
       outcome is pass / not_applicable, or it is the ``required_docs`` check
       (always resolves regardless of outcome — advisory at Stage 4), or its
       Finding carries a terminal status (accepted / modified / rejected). A
       `needs_pi_clarification` finding leaves its check unresolved.

    An unconfirmed review type (no triage classification) → ``complete=False``
    (a review cannot be complete before its type is confirmed); the expected
    set is unknowable, so ``checks_expected``/``checks_missing`` are 0.
    """
    submission = session.get(Submission, submission_id)
    review_type = submission.triage_classification if submission else None

    # Stage 4 rows only. A re-review of a PI response (Stage 5) writes its
    # own ReviewCheck / Finding set with `revision_id` set; those are answers
    # to stipulations and say nothing about whether the review completed.
    checks = (
        session.query(ReviewCheck)
        .filter_by(submission_id=submission_id, revision_id=None)
        .all()
    )
    findings = (
        session.query(Finding)
        .filter_by(submission_id=submission_id, revision_id=None)
        .all()
    )
    findings_by_check: dict[str, Finding] = {f.check_id: f for f in findings}
    findings_pending = sum(1 for f in findings if f.status not in _TERMINAL_STATUSES)
    findings_terminal = len(findings) - findings_pending

    if review_type is None:
        # No confirmed type → expected set is unknowable; never complete.
        return ReviewCompletion(
            complete=False,
            total_checks=len(checks),
            checks_expected=0,
            checks_missing=0,
            findings_total=len(findings),
            findings_pending=findings_pending,
            findings_terminal=findings_terminal,
        )

    expected = set(checks_for(review_type)) | {_REQUIRED_DOCS_CHECK_ID}
    present = {c.check_id for c in checks}
    missing = expected - present

    all_resolved = not missing  # any missing expected check → incomplete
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
        checks_expected=len(expected),
        checks_missing=len(missing),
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
