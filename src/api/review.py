"""Stage 4 review API — run / state / finding-disposition endpoints (R5 Task 5).

Three endpoints under ``/api/submissions/{submission_id}/review``, mirroring
the Stage 3 triage triad exactly (router, auth, BackgroundTasks, error→HTTP
mapping, shared ``build_*_state``, commit-on-success, Literal pinning):

- ``POST .../run`` → 202 ``{"status": "queued"}``; queues
  `review.runner.run_review_and_finalize` as a BackgroundTask. Refuses
  synchronously with 409 when the review stage is not applicable (triage not
  confirmed / short-circuited) or when the review stage is already completed
  (mirrors the runner's ``_preflight`` so the client gets the conflict
  synchronously instead of digging it out of a failed background task). The
  finalize wrapper (NOT bare ``run_review``) is queued so a zero-finding
  all-pass review completes without an analyst disposition (Task 4).
- ``GET ...`` → 200 `ReviewState` (checks empty / required_docs null /
  completion.complete False pre-run). PURE READ — never finalizes.
- ``POST .../findings/{finding_id}/disposition`` → 200 updated `FindingOut`.

Error mapping for the disposition endpoint (domain errors raised by
`review.decisions.decide_finding`):

- `FindingNotFoundError` (no such finding for this submission) → **404**.
- `FindingAlreadyDecidedError` (terminal disposition is immutable) → **409**.
- `FindingDecisionError` (validation-type: missing modified_text, bad
  reason_code, incoherent action) → **422**.

DUAL VOCABULARY: ``ReviewCheck.outcome`` holds different vocabularies per
``check_id`` — the ``required_docs`` row uses complete | missing_required |
missing_conditional, every LLM check uses the pass/fail ReviewOutcome enum.
`build_review_state` branches on ``check_id`` (splitting the required_docs row
into ``ReviewState.required_docs``), never typing ``outcome`` as one Literal
across all rows.

The decisions module only flushes — this router owns the commit.
"""

from __future__ import annotations

from typing import Annotated, Literal, cast

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from api.schemas import (
    ClarificationLetterOut,
    ClarificationLetterState,
    FindingOut,
    RequiredDocsOut,
    ReviewCheckOut,
    ReviewCompletionOut,
    ReviewState,
)
from auth.dependency import AuthUser, get_current_user
from audit.log import record_event
from db.models import (
    ClarificationLetter,
    Finding,
    FindingAction,
    ReviewCheck,
    StageApplicability,
    StageName,
    Submission,
    SubmissionStage,
)
from db.session import get_session
from learning import intake as learning_intake
from review.constants import REQUIRED_DOCS_CHECK_ID
from review.decisions import (
    reopen_finding,
    FindingAlreadyDecidedError,
    FindingDecisionError,
    FindingNotFoundError,
    decide_finding,
    review_completion_state,
)
import run_progress as progress
from letters import clarification
from letters.generator import LetterError
from review.runner import (
    PROGRESS_STAGE,
    ROUTING,
    run_review_and_finalize,
)
from settings.models import StyleSettings
from settings.store import SettingsGroup, get_group
from style.api import lint_field

router = APIRouter(
    prefix="/api",
    tags=["review"],
    dependencies=[Depends(get_current_user)],
)


class FindingDispositionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["accept", "modify", "reject", "needs_clarification"]
    reason_code: str | None = None
    modified_text: str | None = None
    modified_severity: Literal["major", "minor"] | None = None
    #: Required for `needs_clarification`: what to ask the investigator.
    clarification_request: str | None = None


class FindingReopenIn(BaseModel):
    """Undo a disposition. Optional note on why."""

    model_config = ConfigDict(extra="forbid")

    reason: str | None = None


def _finding_out(finding: Finding, *, lint_enabled: bool) -> FindingOut:
    """Wire a finding, linting the text the analyst actually reads.

    When the analyst has supplied ``modified_text`` that is what appears in the
    letter, so that is what gets linted — linting the superseded model text
    would flag words nobody will read. ``evidence_excerpt`` is never linted: it
    is a verbatim quote from the submission, and the PI's words are not ours to
    correct.
    """
    out = FindingOut.model_validate(finding)
    displayed = finding.modified_text or finding.finding_text
    out.lint_flags = lint_field(displayed, enabled=lint_enabled)
    return out


def _ordered_check_index(review_type: str | None) -> dict[str, int]:
    """ROUTING-order rank for each LLM check_id of a review type.

    Unknown / unconfirmed review types yield an empty index — those checks
    sort to the end, preserving a deterministic (insertion) order.
    """
    route = ROUTING.get(review_type, ()) if review_type is not None else ()
    return {check_id: i for i, check_id in enumerate(route)}


def build_review_state(session: Session, submission_id: str) -> ReviewState:
    """Assemble the Stage 4 state view-model for one submission.

    Splits the deterministic ``required_docs`` row out of the LLM-check list
    (DUAL VOCABULARY — see module docstring), orders the LLM checks per
    ROUTING for the confirmed review type, and computes the completion
    snapshot via ``review_completion_state``.
    """
    submission = session.get(Submission, submission_id)
    review_type = submission.triage_classification if submission else None

    # Stage 4 rows only — a re-review of a PI response lives on the
    # determination state, keyed by its revision.
    rows = (
        session.query(ReviewCheck)
        .filter_by(submission_id=submission_id, revision_id=None)
        .all()
    )
    required_docs: RequiredDocsOut | None = None
    llm_rows: list[ReviewCheck] = []
    for row in rows:
        if row.check_id == REQUIRED_DOCS_CHECK_ID:
            required_docs = RequiredDocsOut.model_validate(row)
        else:
            llm_rows.append(row)

    rank = _ordered_check_index(review_type)
    llm_rows.sort(key=lambda r: (rank.get(r.check_id, len(rank)), r.check_id))
    checks = [ReviewCheckOut.model_validate(r) for r in llm_rows]

    lint_enabled = cast(
        StyleSettings, get_group(SettingsGroup.STYLE)
    ).lint_enabled
    findings = [
        _finding_out(f, lint_enabled=lint_enabled)
        for f in session.query(Finding)
        .filter_by(submission_id=submission_id, revision_id=None)
        .order_by(Finding.created_at, Finding.id)
        .all()
    ]

    stage = _review_stage(session, submission_id)
    completion = review_completion_state(session, submission_id)

    # Position from the database, liveness from the process — see
    # review/progress.py for why those are two different questions.
    run = progress.state(PROGRESS_STAGE, submission_id)
    return ReviewState(
        submission_id=submission_id,
        review_type=review_type,
        running=run.running,
        current_step=run.current_step,
        checks_done=completion.total_checks,
        checks_expected=completion.checks_expected,
        checks=checks,
        required_docs=required_docs,
        findings=findings,
        stage_applicability=(
            stage.applicability
            if stage is not None
            else StageApplicability.PENDING.value
        ),
        stage_entered_at=stage.entered_at if stage else None,
        stage_completed_at=stage.completed_at if stage else None,
        completion=ReviewCompletionOut(
            complete=completion.complete,
            total_checks=completion.total_checks,
            checks_expected=completion.checks_expected,
            checks_missing=completion.checks_missing,
            findings_total=completion.findings_total,
            findings_pending=completion.findings_pending,
            findings_terminal=completion.findings_terminal,
        ),
    )


def _review_stage(
    session: Session, submission_id: str
) -> SubmissionStage | None:
    return (
        session.query(SubmissionStage)
        .filter_by(submission_id=submission_id, stage_name=StageName.REVIEW.value)
        .one_or_none()
    )


def _require_submission(session: Session, submission_id: str) -> Submission:
    submission = session.get(Submission, submission_id)
    if submission is None:
        raise HTTPException(status_code=404, detail="submission not found")
    return submission


@router.post("/submissions/{submission_id}/review/run", status_code=202)
def run_review_checks(
    submission_id: str,
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
) -> dict[str, str]:
    """Queue the Stage 4 review checks for this submission.

    Synchronous refusals (409) — see module docstring: the review stage must
    be applicable (triage confirmed, not short-circuited), and the review
    stage must not already be completed.
    """
    _require_submission(session, submission_id)

    stage = _review_stage(session, submission_id)
    if stage is None or stage.applicability != StageApplicability.APPLICABLE.value:
        raise HTTPException(
            status_code=409,
            detail=(
                "review stage not applicable — triage is not confirmed or the "
                "submission was short-circuited"
            ),
        )
    if stage.completed_at is not None:
        raise HTTPException(
            status_code=409,
            detail=(
                "review already completed; re-running a completed review is "
                "not allowed"
            ),
        )

    # Claim the run BEFORE queueing. Two rapid POSTs used to both pass the
    # checks above and queue concurrently: the unique constraint on
    # (submission_id, check_id) kept the data coherent, but the second run
    # burned duplicate LLM spend and could emit a spurious review.run_failed.
    # The claim and the check happen under one lock, so the second click
    # cannot get past it.
    try:
        progress.begin(PROGRESS_STAGE, submission_id)
    except progress.AlreadyRunning as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    background_tasks.add_task(run_review_and_finalize, submission_id)
    return {"status": "queued"}


@router.get(
    "/submissions/{submission_id}/review",
    response_model=ReviewState,
)
def get_review_state(
    submission_id: str,
    session: Session = Depends(get_session),
) -> ReviewState:
    """Current Stage 4 state — 200 with empty checks when not yet run.

    Pure read: never calls ``complete_review_if_resolved``.
    """
    _require_submission(session, submission_id)
    return build_review_state(session, submission_id)


@router.post(
    "/submissions/{submission_id}/review/findings/{finding_id}/disposition",
    response_model=FindingOut,
)
def disposition_finding(
    submission_id: str,
    finding_id: str,
    body: FindingDispositionIn,
    user: Annotated[AuthUser, Depends(get_current_user)],
    session: Session = Depends(get_session),
) -> FindingOut:
    """Record the analyst's HITL disposition on one Stage 4 finding.

    `user_id` on the audit events is the analyst's email; `user_id_fk` is the
    `users.id` stored (with the analyst's name) on the finding row. The decisions module only flushes
    — this endpoint commits (which also persists any review-stage completion
    triggered by dispositioning the last finding).
    """
    _require_submission(session, submission_id)
    try:
        finding = decide_finding(
            session,
            submission_id=submission_id,
            finding_id=finding_id,
            action=FindingAction(body.action),
            reason_code=body.reason_code,
            modified_text=body.modified_text,
            modified_severity=body.modified_severity,
            clarification_request=body.clarification_request,
            user_id=user.email,
            user_id_fk=user.id,
        )
    except FindingAlreadyDecidedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except FindingNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except FindingDecisionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    session.commit()
    # A rewrite is a correction of the model. With the learning loop on it is
    # queued for an admin to consider as a calibration example — AFTER the
    # commit, because the intake runs the PHI gate through the LLM gateway,
    # which opens its own session, and doing that inside this transaction
    # would deadlock SQLite. It never raises: the disposition is recorded and
    # is the thing that matters. Cheap when the loop is off (one settings read).
    if body.action == FindingAction.MODIFY.value:
        learning_intake.propose_after_disposition(
            finding_id=finding_id, user_id=user.email, user_id_fk=user.id
        )
    # Re-lint after the disposition: an analyst who supplied modified_text
    # should see flags on their own replacement immediately, not on the model
    # text they just superseded.
    lint_enabled = cast(StyleSettings, get_group(SettingsGroup.STYLE)).lint_enabled
    return _finding_out(finding, lint_enabled=lint_enabled)


@router.post(
    "/submissions/{submission_id}/review/findings/{finding_id}/reopen",
    response_model=FindingOut,
)
def reopen_finding_endpoint(
    submission_id: str,
    finding_id: str,
    body: FindingReopenIn,
    user: Annotated[AuthUser, Depends(get_current_user)],
    session: Session = Depends(get_session),
) -> FindingOut:
    """Undo a disposition, returning the finding to `pending`.

    Dispositions used to be permanent: one click and the finding could never
    be revisited, which made a mis-click unrecoverable and made
    `needs_pi_clarification` a trap — it left the check unresolved, so the
    review could not complete either.

    Nothing is erased. The original disposition event stays in the trail, this
    writes `review.finding_reopened` naming the status being undone, and a
    later re-disposition writes its own. The record gains a step rather than
    losing one.
    """
    _require_submission(session, submission_id)
    try:
        finding = reopen_finding(
            session,
            submission_id=submission_id,
            finding_id=finding_id,
            reason=body.reason,
            user_id=user.email,
            user_id_fk=user.id,
        )
    except FindingNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    session.commit()
    lint_enabled = cast(StyleSettings, get_group(SettingsGroup.STYLE)).lint_enabled
    return _finding_out(finding, lint_enabled=lint_enabled)


# ---------------------------------------------------------------------------
# PI clarification letter
#
# The analyst chooses how to ask. The text box on a finding is for a quick
# question to a PI you already have on the phone; this is for a submission
# with several open questions that wants one numbered document in the IRB's
# register. Both read the same `clarification_request` text, so neither is a
# second place to write the question down.
# ---------------------------------------------------------------------------


@router.get(
    "/submissions/{submission_id}/review/clarification-letter",
    response_model=ClarificationLetterState,
)
def get_clarification_letter(
    submission_id: str,
    session: Session = Depends(get_session),
) -> ClarificationLetterState:
    """The current letter (draft or issued) and how many questions are open."""
    _require_submission(session, submission_id)
    letter = session.scalars(
        select(ClarificationLetter)
        .where(ClarificationLetter.submission_id == submission_id)
        .order_by(ClarificationLetter.created_at.desc())
    ).first()
    return ClarificationLetterState(
        submission_id=submission_id,
        open_question_count=len(clarification.open_questions(session, submission_id)),
        letter=_clarification_letter_out(letter) if letter else None,
    )


@router.post(
    "/submissions/{submission_id}/review/clarification-letter",
    response_model=ClarificationLetterOut,
    status_code=201,
)
def draft_clarification_letter(
    submission_id: str,
    user: Annotated[AuthUser, Depends(get_current_user)],
    session: Session = Depends(get_session),
) -> ClarificationLetterOut:
    """Draft the letter from every finding awaiting PI clarification.

    A draft, never an issue — `confirmed_at` stays null until the analyst
    confirms (CLAUDE.md: letters are drafts until confirmed).
    """
    _require_submission(session, submission_id)
    try:
        letter = clarification.draft_letter(
            session, submission_id, user_id=user.id
        )
    except clarification.NoOpenQuestions as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except LetterError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    record_event(
        event_type="review.clarification_letter_drafted",
        submission_id=submission_id,
        user_id=user.id,
        user_id_fk=user.id,
        payload={
            "letter_id": letter.id,
            "template_id": letter.template_id,
            "question_count": len(letter.finding_ids),
        },
        session=session,
    )
    session.commit()
    session.refresh(letter)
    return _clarification_letter_out(letter)


@router.post(
    "/submissions/{submission_id}/review/clarification-letter/confirm",
    response_model=ClarificationLetterOut,
)
def confirm_clarification_letter(
    submission_id: str,
    user: Annotated[AuthUser, Depends(get_current_user)],
    session: Session = Depends(get_session),
) -> ClarificationLetterOut:
    """Issue the drafted letter.

    This is the explicit analyst action the draft-then-confirm rule requires,
    and it is recorded as its own audit event — the draft and the issue are
    two separate facts about who did what.
    """
    _require_submission(session, submission_id)
    letter = session.scalars(
        select(ClarificationLetter)
        .where(
            ClarificationLetter.submission_id == submission_id,
            ClarificationLetter.confirmed_at.is_(None),
        )
        .order_by(ClarificationLetter.created_at.desc())
    ).first()
    if letter is None:
        raise HTTPException(
            status_code=404, detail="no draft clarification letter to confirm"
        )
    try:
        clarification.confirm_letter(session, letter, user_id=user.id)
    except LetterError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    record_event(
        event_type="review.clarification_letter_confirmed",
        submission_id=submission_id,
        user_id=user.id,
        user_id_fk=user.id,
        payload={
            "letter_id": letter.id,
            "question_count": len(letter.finding_ids),
            "blob_ref": letter.blob_ref,
        },
        session=session,
    )
    session.commit()
    session.refresh(letter)
    return _clarification_letter_out(letter)


def _clarification_letter_out(letter: ClarificationLetter) -> ClarificationLetterOut:
    return ClarificationLetterOut(
        id=letter.id,
        submission_id=letter.submission_id,
        template_id=letter.template_id,
        rendered_markdown=letter.rendered_markdown,
        finding_ids=list(letter.finding_ids or []),
        confirmed_at=letter.confirmed_at,
        created_at=letter.created_at,
    )
