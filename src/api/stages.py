"""Stage lifecycle helpers used by the API and pipeline.

Initializes per-submission stage rows on creation and derives the
"current stage" view-model from `submission_stages` records.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from db.models import (
    STAGE_ORDER,
    StageApplicability,
    StageName,
    SubmissionStage,
)


def initialize_stages(session: Session, submission_id: str) -> list[SubmissionStage]:
    """Create one `submission_stages` row per stage. Intake is `applicable`
    immediately (the document is being processed); all other stages start
    `pending` and become applicable as upstream stages complete or
    short-circuit."""
    now = datetime.utcnow()
    rows: list[SubmissionStage] = []
    for stage in STAGE_ORDER:
        is_intake = stage == StageName.INTAKE
        rows.append(
            SubmissionStage(
                submission_id=submission_id,
                stage_name=stage.value,
                applicability=(
                    StageApplicability.APPLICABLE.value
                    if is_intake
                    else StageApplicability.PENDING.value
                ),
                entered_at=now if is_intake else None,
            )
        )
    session.add_all(rows)
    session.flush()
    return rows


def get_stages(session: Session, submission_id: str) -> list[SubmissionStage]:
    """Return submission stages ordered by `STAGE_ORDER`."""
    rows = (
        session.query(SubmissionStage)
        .filter_by(submission_id=submission_id)
        .all()
    )
    by_name = {r.stage_name: r for r in rows}
    return [by_name[s.value] for s in STAGE_ORDER if s.value in by_name]


def derive_current_stage(stages: list[SubmissionStage]) -> str | None:
    """The most-relevant stage label for the analyst right now.

    Rules:
    - If any `applicable` stage has no `completed_at`, that's current.
    - Else the first `pending` stage is current.
    - Else (all stages settled) the last applicable stage; falls through
      to None when nothing is applicable.
    """
    for stage in stages:
        if (
            stage.applicability == StageApplicability.APPLICABLE.value
            and stage.completed_at is None
        ):
            return stage.stage_name
    for stage in stages:
        if stage.applicability == StageApplicability.PENDING.value:
            return stage.stage_name
    applicable = [
        s for s in stages if s.applicability == StageApplicability.APPLICABLE.value
    ]
    return applicable[-1].stage_name if applicable else None


def mark_intake_complete(session: Session, submission_id: str) -> None:
    """Mark the intake stage `completed_at = now` once parse + de-id finish.

    Idempotent: re-running on an already-completed stage is a no-op.
    """
    stage = (
        session.query(SubmissionStage)
        .filter_by(
            submission_id=submission_id,
            stage_name=StageName.INTAKE.value,
        )
        .one_or_none()
    )
    if stage is None or stage.completed_at is not None:
        return
    stage.completed_at = datetime.utcnow()
    session.flush()
