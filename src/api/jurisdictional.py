"""Stage 2 jurisdictional gate API (R3 Task 5).

Three endpoints under `/api/submissions/{submission_id}/jurisdictional`:

- ``POST .../run`` → 202 ``{"status": "queued"}``; queues
  `jurisdictional.runner.run_gates` as a BackgroundTask. Refuses
  synchronously with 409 when intake is not complete or when any gate
  already carries a TERMINAL analyst decision (mirrors the runner's
  `_refuse_decided_gates` semantics so the client never has to dig the
  conflict out of a failed background task). A `needs_review` analyst
  decision is non-terminal and does NOT block a re-run.
- ``GET ...`` → 200 `JurisdictionalState` (empty checks pre-run).
- ``POST .../{gate}/decision`` → 200 updated `JurisdictionalCheckOut`.

Error mapping for the decision endpoint (domain errors raised by
`jurisdictional.decisions.decide_gate`):

- `GateNotRunError` (no check row yet) → **404** — the resource being
  decided does not exist until the runner has produced it.
- `GateAlreadyDecidedError` (terminal yes/no decision present) → **409**.
- `GateDecisionError` (validation-type: incoherent action/decision,
  missing or non-catalog reason_code) → **422**.
- A `gate` path param outside the three `GateName` values → **422**
  (FastAPI enum validation).

The decisions module only flushes — this router owns the commit.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

import run_progress as progress
from api.schemas import JurisdictionalCheckOut, JurisdictionalState
from auth.dependency import AuthUser, get_current_user
from db.models import (
    AnalystAction,
    GateName,
    GateResult,
    JurisdictionalCheck,
    StageApplicability,
    StageName,
    Submission,
    SubmissionStage,
)
from db.session import get_session
from jurisdictional.decisions import (
    SHORT_CIRCUIT,
    GateAlreadyDecidedError,
    GateDecisionError,
    GateNotRunError,
    decide_gate,
)
from jurisdictional.runner import GATE_ORDER, PROGRESS_STAGE, run_gates

router = APIRouter(
    prefix="/api",
    tags=["jurisdictional"],
    dependencies=[Depends(get_current_user)],
)


class GateDecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["accept", "override", "needs_clarification"]
    decision: Literal["yes", "no", "needs_review"]
    reason_code: str | None = None


def build_jurisdictional_state(
    session: Session, submission_id: str
) -> JurisdictionalState:
    """Assemble the Stage 2 state view-model for one submission.

    Checks are ordered by `GATE_ORDER`. `short_circuited` is true when any
    stage row sits at `not_applicable` with a short-circuit source event
    (only jurisdictional decisions set that linkage today).
    `outcome_preview` surfaces the `SHORT_CIRCUIT` outcome implied by the
    most recent analyst-decided "no" gate (last-writer-wins, matching the
    decision layer's re-short-circuit semantics); the outcome itself is
    drafted at R6.
    """
    rows = (
        session.query(JurisdictionalCheck)
        .filter_by(submission_id=submission_id)
        .all()
    )
    by_gate = {row.gate: row for row in rows}
    checks = [
        JurisdictionalCheckOut.model_validate(by_gate[gate.value])
        for gate in GATE_ORDER
        if gate.value in by_gate
    ]

    juris_stage = (
        session.query(SubmissionStage)
        .filter_by(
            submission_id=submission_id,
            stage_name=StageName.JURISDICTIONAL.value,
        )
        .one_or_none()
    )

    short_circuited = (
        session.query(SubmissionStage)
        .filter_by(
            submission_id=submission_id,
            applicability=StageApplicability.NOT_APPLICABLE.value,
        )
        .filter(SubmissionStage.short_circuit_source_event_id.is_not(None))
        .count()
        > 0
    )

    outcome_preview: str | None = None
    no_rows = [
        row
        for row in rows
        if row.analyst_decision == GateResult.NO.value
        and row.analyst_decided_at is not None
    ]
    if no_rows:
        latest_no = max(
            no_rows,
            # The filter above guarantees non-null; datetime.min keeps mypy happy.
            key=lambda row: row.analyst_decided_at or datetime.min,
        )
        outcome_preview = SHORT_CIRCUIT[GateName(latest_no.gate)].outcome

    # Position from the database, liveness from the process — see
    # run_progress.py for why those are two different questions.
    run = progress.state(PROGRESS_STAGE, submission_id)
    return JurisdictionalState(
        submission_id=submission_id,
        running=run.running,
        current_step=run.current_step,
        gates_done=len(checks),
        gates_expected=len(GATE_ORDER),
        checks=checks,
        stage_applicability=(
            juris_stage.applicability
            if juris_stage is not None
            else StageApplicability.PENDING.value
        ),
        stage_entered_at=juris_stage.entered_at if juris_stage else None,
        stage_completed_at=juris_stage.completed_at if juris_stage else None,
        short_circuited=short_circuited,
        outcome_preview=outcome_preview,
    )


def _require_submission(session: Session, submission_id: str) -> Submission:
    submission = session.get(Submission, submission_id)
    if submission is None:
        raise HTTPException(status_code=404, detail="submission not found")
    return submission


@router.post(
    "/submissions/{submission_id}/jurisdictional/run", status_code=202
)
def run_jurisdictional_gates(
    submission_id: str,
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
) -> dict[str, str]:
    """Queue the Stage 2 gate runner for this submission.

    Synchronous refusals (409) — see module docstring: intake must be
    complete, and no gate may carry a terminal analyst decision.
    """
    _require_submission(session, submission_id)

    intake = (
        session.query(SubmissionStage)
        .filter_by(
            submission_id=submission_id, stage_name=StageName.INTAKE.value
        )
        .one_or_none()
    )
    if intake is None or intake.completed_at is None:
        raise HTTPException(status_code=409, detail="intake not complete")

    # Cheap mirror of the runner's _refuse_decided_gates so the conflict
    # surfaces as a synchronous 409 instead of a background failure.
    # needs_review-decided gates are non-terminal and do not block.
    terminal_decided = (
        session.query(JurisdictionalCheck)
        .filter_by(submission_id=submission_id)
        .filter(JurisdictionalCheck.analyst_decision.is_not(None))
        .filter(
            JurisdictionalCheck.analyst_decision
            != GateResult.NEEDS_REVIEW.value
        )
        .all()
    )
    if terminal_decided:
        gates = sorted(row.gate for row in terminal_decided)
        raise HTTPException(
            status_code=409,
            detail=(
                f"gate(s) {gates} carry terminal analyst decisions; "
                "terminal decisions are immutable — re-running is not allowed"
            ),
        )

    # Claim the run BEFORE queueing. Two rapid POSTs used to both pass the
    # checks above and queue concurrently: the unique constraint on
    # (submission_id, gate) kept the data coherent, but the second run burned
    # duplicate LLM spend and could emit a spurious juris.gate_failed. The
    # claim and the check happen under one lock, so the second click cannot
    # get past it. `run_gates` releases it in a finally.
    try:
        progress.begin(PROGRESS_STAGE, submission_id)
    except progress.AlreadyRunning as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    background_tasks.add_task(run_gates, submission_id)
    return {"status": "queued"}


@router.get(
    "/submissions/{submission_id}/jurisdictional",
    response_model=JurisdictionalState,
)
def get_jurisdictional_state(
    submission_id: str,
    session: Session = Depends(get_session),
) -> JurisdictionalState:
    """Current Stage 2 state — 200 with empty checks when not yet run."""
    _require_submission(session, submission_id)
    return build_jurisdictional_state(session, submission_id)


@router.post(
    "/submissions/{submission_id}/jurisdictional/{gate}/decision",
    response_model=JurisdictionalCheckOut,
)
def decide_jurisdictional_gate(
    submission_id: str,
    gate: GateName,
    body: GateDecisionIn,
    user: Annotated[AuthUser, Depends(get_current_user)],
    session: Session = Depends(get_session),
) -> JurisdictionalCheckOut:
    """Record the analyst's HITL decision on one gate.

    `user_id` on the audit events is the analyst's email (human-readable
    actor string); `user_id_fk` is the `users.id` stored, with the analyst's
    name, on the check
    row. The decisions module only flushes — this endpoint commits.
    """
    _require_submission(session, submission_id)
    try:
        check = decide_gate(
            session,
            submission_id=submission_id,
            gate=gate,
            action=AnalystAction(body.action),
            decision=GateResult(body.decision),
            reason_code=body.reason_code,
            user_id=user.email,
            user_id_fk=user.id,
        )
    except GateAlreadyDecidedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except GateNotRunError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except GateDecisionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    session.commit()
    return JurisdictionalCheckOut.model_validate(check)
