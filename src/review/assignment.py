"""Who is working a submission. The only writer of the assignee columns.

SME round two, item 4 (2026-09-14): "the audit page is useless right now."
What an IRB office runs on is a queue — every open submission, who has it,
and how long they have had it. Decision D3 (product owner, same day):
assignment is per submission, because a submission is the unit of review; a
module admin assigns; an analyst may claim an unassigned one; every change
of hands is audited; attribution is a snapshot with no foreign key.

**The columns already existed.** `submissions.analyst_id`,
`analyst_user_id_fk` and `analyst_user_name` were created by the intake work
and given their name snapshot by migration 0031, and nothing in `src/` ever
wrote them. They ARE the assignee. This module does not add a parallel set,
and `tests/review/test_assignment.py::
test_review_assignment_is_the_only_writer_of_the_assignee_columns` holds
that nothing else writes them — the same single-writer discipline
`auth/roles.py::grant_module_role` has over `user_module_roles`, for the same
reason: a second writer is a second place for the audit trail to be wrong.

**Silent when nothing changed.** Assigning to the person who already holds
it writes no row and no event, or every repeated click would bury the real
handover. `review.assigned` is the first assignment, `review.reassigned` a
change of hands, `review.unassigned` a clearing — three event types, because
"who had it before" is the question a reassignment answers and the other two
do not have to.

**Two refusals, both `AssignmentRefused` (a 409 at the route).** Someone with
no role in IRB Review cannot be the assignee: the queue's whole purpose is to
say who is working what, and a name that cannot open the submission is not
an answer. A closed study cannot be assigned: closure started the retention
clock, and nothing is being worked on. A system administrator IS assignable
without a module row, because `AuthUser.has_module` says the system tier is
in every module and the check here has to agree with the gate.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from attribution import actor_display_name
from audit.log import record_event
from auth.roles import Module, is_system_admin
from db.models import Study, StudyStatus, Submission, User, UserModuleRole


class AssignmentRefused(Exception):
    """The assignment is well-formed and the answer is no. Routes map it to 409."""


def _load(session: Session, submission_id: str) -> tuple[Submission, Study]:
    submission = session.get(Submission, submission_id)
    if submission is None:
        raise LookupError(f"submission {submission_id} not found")
    study = session.get(Study, submission.study_id)
    if study is None:  # pragma: no cover — FK-enforced
        raise LookupError(f"study for submission {submission_id} not found")
    return submission, study


def _refuse_if_closed(study: Study) -> None:
    if study.status == StudyStatus.CLOSED:
        raise AssignmentRefused(
            "the study is closed; a closed study is not being worked on"
        )


def _refuse_unless_irb_review_member(session: Session, user_id: str) -> None:
    if session.get(User, user_id) is None:
        raise AssignmentRefused(f"no such user: {user_id}")
    in_module = session.scalar(
        select(UserModuleRole.id)
        .where(UserModuleRole.user_id == user_id)
        .where(UserModuleRole.module == Module.IRB_REVIEW.value)
    )
    if in_module is None and not is_system_admin(user_id, session=session):
        raise AssignmentRefused(
            "that person holds no role in IRB Review and cannot be assigned"
        )


def assign_submission(
    session: Session,
    submission_id: str,
    *,
    to_user_id: str,
    actor: str | None,
    source: str = "admin",
) -> Submission:
    """Hand `submission_id` to `to_user_id`, recording who did it and when.

    `actor` is the acting `users.id` (the audit row's `user_id_fk`; the
    name beside it is resolved by `record_event`). `source` is provenance —
    `"admin"` when an administrator assigned, `"self_claim"` when an analyst
    took an unassigned one — and rides the payload, so the trail says which
    door the assignment came through.

    Takes the caller's session and does not commit, like `grant_module_role`:
    the route decides the transaction.
    """
    submission, study = _load(session, submission_id)
    _refuse_if_closed(study)
    _refuse_unless_irb_review_member(session, to_user_id)

    previous = submission.analyst_user_id_fk
    if previous == to_user_id:
        return submission

    submission.analyst_user_id_fk = to_user_id
    submission.analyst_id = to_user_id
    submission.analyst_user_name = actor_display_name(session, to_user_id)
    submission.assigned_at = datetime.now(UTC).replace(tzinfo=None)
    session.flush()

    event_type = "review.assigned" if previous is None else "review.reassigned"
    record_event(
        event_type=event_type,
        submission_id=submission.id,
        user_id=actor,
        user_id_fk=actor,
        payload={
            "submission_id": submission.id,
            "assignee_id": to_user_id,
            "previous_assignee_id": previous,
            "source": source,
        },
        session=session,
    )
    return submission


def unassign_submission(
    session: Session,
    submission_id: str,
    *,
    actor: str | None,
    source: str = "admin",
) -> Submission:
    """Clear the assignee. A no-op, and no event, when there is none.

    Not refused on a closed study: taking a name OFF something nobody is
    working on is tidying, and the refusal exists to stop work being handed
    out, not taken back.
    """
    submission, _study = _load(session, submission_id)
    previous = submission.analyst_user_id_fk
    if previous is None:
        return submission

    submission.analyst_user_id_fk = None
    submission.analyst_id = None
    submission.analyst_user_name = None
    submission.assigned_at = None
    session.flush()

    record_event(
        event_type="review.unassigned",
        submission_id=submission.id,
        user_id=actor,
        user_id_fk=actor,
        payload={
            "submission_id": submission.id,
            "assignee_id": None,
            "previous_assignee_id": previous,
            "source": source,
        },
        session=session,
    )
    return submission


__all__ = ["AssignmentRefused", "assign_submission", "unassign_submission"]
