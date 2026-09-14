"""The queue: every open submission, who has it, where it is, how long.

SME round two, item 4 (2026-09-14): "the audit page is useless right now."
The audit trail answers "what happened"; an IRB office's morning question is
"what is waiting, and on whom". That is a different read over the same
tables, and this module is it.

**Nothing here is new state.** A row is assembled from facts other code
already records, each read from where it is true:

- WHO — `submissions.analyst_user_*` and `assigned_at`, written only by
  `review/assignment.py`. The name is the attribution snapshot, so a row
  still names its analyst after the account is gone.
- WHERE — `submission_stages`, through `api/stages.py::derive_current_stage`,
  the same derivation the study page uses, so the queue and the study record
  cannot disagree about which stage a submission is at.
- HOW LONG — `entered_at` on the current stage. The stage runners set it
  when they start; a stage that has become current but not yet been started
  has no `entered_at`, and is dated from the moment the previous stage
  completed, which is when it became the thing waiting. Intake is dated from
  the submission itself.
- LIVE — `run_progress.any_running`, the in-process fact. "Review, 3 days"
  and "review, 3 days, a run is on it right now" are different rows.

**Open means the study is neither closed nor archived.** Closed is the
regulatory end: the retention clock is running and nothing is being worked.
Archived is housekeeping — "out of the way" — and a queue is precisely the
list of things that are in the way; an archived study is one somebody chose
to take off it, and unarchiving puts it back. Both are recorded on the study,
neither on the submission, so the filter is on the join.

Oldest first. The row that has waited longest is the one the office most
needs to see, and a default sort by anything else would bury it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

import run_progress
from api.stages import derive_current_stage, get_stages
from attribution import attributed_name
from db.models import StageApplicability, Study, StudyStatus, Submission, SubmissionStage


@dataclass(frozen=True, slots=True)
class QueueRow:
    submission_id: str
    submission_kind: str
    study_id: str
    study_title: str
    protocol_number: str | None
    pi_name: str
    study_status: str
    assignee_id: str | None
    assignee_name: str | None
    assigned_at: datetime | None
    #: `None` only when a submission has no stage rows at all, which the
    #: product never produces (`initialize_stages` runs at creation).
    current_stage: str | None
    #: When the current stage became the thing waiting. See the module
    #: docstring for how it is dated.
    stage_since: datetime
    #: Every applicable stage has completed; nothing is waiting. The row still
    #: appears — the study is open — but the screen can say "done".
    settled: bool
    created_at: datetime
    live_run: bool


def _stage_since(stages: list[SubmissionStage], current: str | None, fallback: datetime) -> datetime:
    """The moment the current stage started waiting.

    Its own `entered_at` when a runner has started it; otherwise the
    `completed_at` of the nearest earlier stage that completed, which is when
    this one became current; otherwise the submission's own creation.
    """
    if current is None:
        return fallback
    idx = next((i for i, s in enumerate(stages) if s.stage_name == current), None)
    if idx is None:
        return fallback
    if stages[idx].entered_at is not None:
        return stages[idx].entered_at
    for earlier in reversed(stages[:idx]):
        if earlier.completed_at is not None:
            return earlier.completed_at
    return fallback


def _settled(stages: list[SubmissionStage]) -> bool:
    return bool(stages) and all(
        s.applicability != StageApplicability.APPLICABLE.value or s.completed_at is not None
        for s in stages
    ) and not any(s.applicability == StageApplicability.PENDING.value for s in stages)


def queue_rows(
    session: Session,
    *,
    assignee_id: str | None = None,
    unassigned_only: bool = False,
) -> list[QueueRow]:
    """Every submission on an open study, oldest first.

    `assignee_id` narrows to one person's rows — the analyst's own queue.
    `unassigned_only` narrows to the pool nobody holds — what an analyst may
    claim from. The two are exclusive by meaning; asking for both is an
    empty list, not an error.
    """
    stmt = (
        select(Submission, Study)
        .join(Study, Study.id == Submission.study_id)
        .where(Study.status != StudyStatus.CLOSED.value)
        .where(Study.archived_at.is_(None))
        .order_by(Submission.created_at, Submission.id)
    )
    if assignee_id is not None:
        stmt = stmt.where(Submission.analyst_user_id_fk == assignee_id)
    if unassigned_only:
        stmt = stmt.where(Submission.analyst_user_id_fk.is_(None))

    rows: list[QueueRow] = []
    for submission, study in session.execute(stmt):
        stages = get_stages(session, submission.id)
        current = derive_current_stage(stages)
        rows.append(
            QueueRow(
                submission_id=submission.id,
                submission_kind=submission.kind,
                study_id=study.id,
                study_title=study.title,
                protocol_number=study.protocol_number,
                pi_name=study.pi_name,
                study_status=study.status,
                assignee_id=submission.analyst_user_id_fk,
                assignee_name=attributed_name(
                    submission.analyst_user_name, session, submission.analyst_user_id_fk
                ),
                assigned_at=submission.assigned_at,
                current_stage=current,
                stage_since=_stage_since(stages, current, submission.created_at),
                settled=_settled(stages),
                created_at=submission.created_at,
                live_run=run_progress.any_running(submission.id),
            )
        )
    return rows


__all__ = ["QueueRow", "queue_rows"]
