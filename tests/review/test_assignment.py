"""Who is working a submission — the one writer, and what it refuses.

SME round two, item 4 (2026-09-14), decision D3: assignment is per
submission; a module admin assigns, an analyst may claim an unassigned one;
reassignment is audited; attribution is a snapshot with no FK.

The assignee columns (`analyst_id`, `analyst_user_id_fk`,
`analyst_user_name`) existed since intake and nothing wrote them.
`review/assignment.py` is now their only writer, the way `grant_module_role`
is the only writer of `user_module_roles` — and the structural test at the
bottom is what makes that a rule rather than a docstring.
"""

from __future__ import annotations

import ast
import pathlib

import pytest
from sqlalchemy import select

from auth.roles import Module, ModuleRole, grant_module_role, grant_system_admin
from db.models import AuditEvent, Study, StudyStatus, Submission, User
from db.session import SessionLocal
from review.assignment import (
    AssignmentRefused,
    assign_submission,
    unassign_submission,
)
from tests.conftest import ensure_submissions

SRC = pathlib.Path(__file__).resolve().parents[2] / "src"


def _user(session, uid: str, name: str, *, role: ModuleRole | None = ModuleRole.ANALYST):
    session.add(User(id=uid, subject_id=f"test:{uid}", email=f"{uid}@x.test", display_name=name, role="user"))
    session.flush()
    if role is not None:
        grant_module_role(uid, Module.IRB_REVIEW, role, session=session)
    return uid


@pytest.fixture
def people():
    """An admin, two analysts, and someone with no role in IRB Review."""
    with SessionLocal() as s:
        _user(s, "admin-1", "Ada Admin", role=ModuleRole.ADMIN)
        _user(s, "ana-1", "Dana Analyst")
        _user(s, "ana-2", "Eli Analyst")
        _user(s, "outsider", "Ora Outsider", role=None)
        s.commit()
    ensure_submissions("sub-1")
    return {"admin": "admin-1", "a": "ana-1", "b": "ana-2", "out": "outsider"}


def _events(event_type: str | None = None) -> list[AuditEvent]:
    with SessionLocal() as s:
        stmt = select(AuditEvent).order_by(AuditEvent.seq)
        if event_type:
            stmt = stmt.where(AuditEvent.event_type == event_type)
        return list(s.scalars(stmt))


# --- assigning -----------------------------------------------------------------


def test_assigning_writes_all_three_columns_and_the_timestamp(people):
    with SessionLocal() as s:
        sub = assign_submission(s, "sub-1", to_user_id=people["a"], actor=people["admin"])
        s.commit()
        assert sub.analyst_user_id_fk == "ana-1"
        assert sub.analyst_id == "ana-1"
        assert sub.analyst_user_name == "Dana Analyst"
        assert sub.assigned_at is not None


def test_first_assignment_is_review_assigned(people):
    with SessionLocal() as s:
        assign_submission(s, "sub-1", to_user_id=people["a"], actor=people["admin"])
        s.commit()
    [ev] = _events("review.assigned")
    assert ev.submission_id == "sub-1"
    assert ev.user_id_fk == "admin-1"
    assert ev.payload == {
        "submission_id": "sub-1",
        "assignee_id": "ana-1",
        "previous_assignee_id": None,
        "source": "admin",
    }
    assert _events("review.reassigned") == []


def test_changing_the_assignee_is_review_reassigned_and_names_the_previous(people):
    with SessionLocal() as s:
        assign_submission(s, "sub-1", to_user_id=people["a"], actor=people["admin"])
        assign_submission(s, "sub-1", to_user_id=people["b"], actor=people["admin"])
        s.commit()
        sub = s.get(Submission, "sub-1")
        assert sub.analyst_user_id_fk == "ana-2"
        assert sub.analyst_user_name == "Eli Analyst"
    [ev] = _events("review.reassigned")
    assert ev.payload["previous_assignee_id"] == "ana-1"
    assert ev.payload["assignee_id"] == "ana-2"


def test_reassigning_to_the_same_person_writes_nothing(people):
    """The same rule `grant_module_role` follows: a no-op is not an event,
    or every repeated click would bury the real handover."""
    with SessionLocal() as s:
        assign_submission(s, "sub-1", to_user_id=people["a"], actor=people["admin"])
        s.commit()
        first_at = s.get(Submission, "sub-1").assigned_at
        assign_submission(s, "sub-1", to_user_id=people["a"], actor=people["admin"])
        s.commit()
        assert s.get(Submission, "sub-1").assigned_at == first_at
    assert len(_events("review.assigned")) == 1
    assert _events("review.reassigned") == []


def test_self_claim_carries_its_source(people):
    with SessionLocal() as s:
        assign_submission(
            s, "sub-1", to_user_id=people["a"], actor=people["a"], source="self_claim"
        )
        s.commit()
    [ev] = _events("review.assigned")
    assert ev.payload["source"] == "self_claim"


def test_unassigning_clears_all_three_columns_and_is_audited(people):
    with SessionLocal() as s:
        assign_submission(s, "sub-1", to_user_id=people["a"], actor=people["admin"])
        unassign_submission(s, "sub-1", actor=people["admin"])
        s.commit()
        sub = s.get(Submission, "sub-1")
        assert sub.analyst_user_id_fk is None
        assert sub.analyst_id is None
        assert sub.analyst_user_name is None
        assert sub.assigned_at is None
    [ev] = _events("review.unassigned")
    assert ev.payload == {
        "submission_id": "sub-1",
        "assignee_id": None,
        "previous_assignee_id": "ana-1",
        "source": "admin",
    }


def test_unassigning_an_unassigned_submission_writes_nothing(people):
    with SessionLocal() as s:
        unassign_submission(s, "sub-1", actor=people["admin"])
        s.commit()
    assert _events("review.unassigned") == []


# --- refusals ------------------------------------------------------------------


def test_refuses_someone_with_no_role_in_irb_review(people):
    with SessionLocal() as s:
        with pytest.raises(AssignmentRefused, match="no role in IRB Review"):
            assign_submission(s, "sub-1", to_user_id=people["out"], actor=people["admin"])
        s.rollback()
        assert s.get(Submission, "sub-1").analyst_user_id_fk is None
    assert _events("review.assigned") == []


def test_refuses_a_user_that_does_not_exist(people):
    with SessionLocal() as s:
        with pytest.raises(AssignmentRefused):
            assign_submission(s, "sub-1", to_user_id="nobody", actor=people["admin"])


def test_a_system_admin_is_assignable_without_a_module_row(people):
    """The waterfall: `AuthUser.has_module` says a system admin is in every
    module, and the assignee check must agree with the gate."""
    with SessionLocal() as s:
        _user(s, "sys-1", "Sam System", role=None)
        grant_system_admin("sys-1", session=s, granted_by=None)
        s.commit()
    with SessionLocal() as s:
        sub = assign_submission(s, "sub-1", to_user_id="sys-1", actor=people["admin"])
        assert sub.analyst_user_id_fk == "sys-1"


def test_refuses_a_closed_study(people):
    with SessionLocal() as s:
        study = s.get(Study, s.get(Submission, "sub-1").study_id)
        study.status = StudyStatus.CLOSED
        s.commit()
    with SessionLocal() as s:
        with pytest.raises(AssignmentRefused, match="closed"):
            assign_submission(s, "sub-1", to_user_id=people["a"], actor=people["admin"])


def test_refuses_an_unknown_submission(people):
    with SessionLocal() as s:
        with pytest.raises(LookupError):
            assign_submission(s, "missing", to_user_id=people["a"], actor=people["admin"])


# --- the snapshot outlives the account ----------------------------------------


def test_the_assignee_name_survives_deleting_the_user(people):
    with SessionLocal() as s:
        assign_submission(s, "sub-1", to_user_id=people["a"], actor=people["admin"])
        s.commit()
    with SessionLocal() as s:
        from db.models import UserModuleRole

        s.execute(UserModuleRole.__table__.delete().where(UserModuleRole.user_id == "ana-1"))
        s.delete(s.get(User, "ana-1"))
        s.commit()
    with SessionLocal() as s:
        sub = s.get(Submission, "sub-1")
        assert sub.analyst_user_id_fk == "ana-1"
        assert sub.analyst_user_name == "Dana Analyst"


# --- single writer -------------------------------------------------------------

#: The assignee columns whose NAMES are unique to `submissions`. The fourth,
#: `analyst_user_name`, is the name-snapshot column every dispositioned table
#: carries (findings, triage, gate results — five other writers, all
#: legitimate), and an AST scan cannot tell a `Finding` from a `Submission`
#: on the left of a dot. The three below have no other home in the schema, so
#: a write to one of them anywhere else IS a second assignee writer.
_ASSIGNEE_COLUMNS = {"analyst_user_id_fk", "analyst_id", "assigned_at"}


def _attribute_writes(path: pathlib.Path) -> set[str]:
    """Names on the LEFT of an `x.<attr> = ...` in this file, limited to the
    assignee columns. `Submission(analyst_id=...)` keyword construction is
    also a write, so keywords to a call named `Submission` count too — and
    only that call: `QueueRow(assigned_at=...)` and the wire models carry
    the same field name outward, and reading is not writing."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for t in targets:
                if isinstance(t, ast.Attribute) and t.attr in _ASSIGNEE_COLUMNS:
                    found.add(t.attr)
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "Submission"
        ):
            for kw in node.keywords:
                if kw.arg in _ASSIGNEE_COLUMNS:
                    found.add(kw.arg)
    return found


def test_review_assignment_is_the_only_writer_of_the_assignee_columns():
    """Mutation: write `submission.analyst_user_id_fk = ...` anywhere else in
    `src/`. This names the file.

    `db/models.py` is excluded because a `mapped_column(...)` keyword is a
    declaration, not a write; `assigned_at=` there would otherwise match.
    """
    offenders = {
        str(p.relative_to(SRC)): sorted(w)
        for p in SRC.rglob("*.py")
        if p.name != "models.py"
        and p != SRC / "review" / "assignment.py"
        and (w := _attribute_writes(p))
    }
    assert offenders == {}, (
        "Only review/assignment.py may write the assignee columns "
        f"({sorted(_ASSIGNEE_COLUMNS)}). Also written in: {offenders}"
    )
    # And the gateway itself does write them — otherwise the test above is
    # satisfied by nobody writing anything.
    assert _attribute_writes(SRC / "review" / "assignment.py") == _ASSIGNEE_COLUMNS
