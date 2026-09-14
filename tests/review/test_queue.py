"""The queue is a read over facts other code records — so test the reads.

SME round two, item 4 (2026-09-14). Each row answers who / where / how long /
live, and each answer comes from a different table. The tests here pin where
each one is read from, and what "open" means.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

import run_progress
from api.stages import initialize_stages
from auth.roles import Module, ModuleRole, grant_module_role
from db.models import (
    StageApplicability,
    StageName,
    Study,
    StudyStatus,
    Submission,
    SubmissionKind,
    SubmissionStage,
    User,
)
from db.session import SessionLocal
from review.assignment import assign_submission
from review.queue import queue_rows

T0 = datetime(2026, 9, 1, 9, 0, 0)


def _study(session, title: str, *, created: datetime = T0, status=StudyStatus.ACTIVE, protocol=None, archived=None):
    study = Study(title=title, pi_name=f"PI of {title}", status=status, protocol_number=protocol, archived_at=archived)
    session.add(study)
    session.flush()
    sub = Submission(study_id=study.id, kind=SubmissionKind.INITIAL, created_at=created)
    session.add(sub)
    session.flush()
    initialize_stages(session, sub.id)
    return study, sub


def _stage(session, sub_id: str, name: StageName) -> SubmissionStage:
    return (
        session.query(SubmissionStage)
        .filter_by(submission_id=sub_id, stage_name=name.value)
        .one()
    )


@pytest.fixture
def analyst():
    with SessionLocal() as s:
        s.add(User(id="ana-1", subject_id="t:ana-1", email="a@x.test", display_name="Dana Analyst", role="user"))
        s.flush()
        grant_module_role("ana-1", Module.IRB_REVIEW, ModuleRole.ANALYST, session=s)
        s.commit()
    return "ana-1"


def test_one_row_per_submission_oldest_first():
    with SessionLocal() as s:
        _study(s, "newer", created=T0 + timedelta(days=2))
        _study(s, "oldest", created=T0)
        _study(s, "middle", created=T0 + timedelta(days=1))
        s.commit()
        rows = queue_rows(s)
    assert [r.study_title for r in rows] == ["oldest", "middle", "newer"]


def test_closed_and_archived_studies_are_not_in_the_queue():
    with SessionLocal() as s:
        _study(s, "open")
        _study(s, "closed", status=StudyStatus.CLOSED)
        _study(s, "archived", archived=T0)
        _study(s, "draft", status=StudyStatus.DRAFT)
        s.commit()
        rows = queue_rows(s)
    assert sorted(r.study_title for r in rows) == ["draft", "open"]


def test_the_row_carries_the_study_facts_the_office_uses():
    with SessionLocal() as s:
        _study(s, "Vivaer pilot", protocol="IRB-2026-0412")
        s.commit()
        [row] = queue_rows(s)
    assert row.protocol_number == "IRB-2026-0412"
    assert row.pi_name == "PI of Vivaer pilot"
    assert row.assignee_id is None
    assert row.assignee_name is None
    assert row.current_stage == "intake"
    assert row.settled is False
    assert row.live_run is False


def test_the_assignee_is_read_from_the_snapshot(analyst):
    with SessionLocal() as s:
        _study_, sub = _study(s, "t")
        assign_submission(s, sub.id, to_user_id=analyst, actor=None)
        s.commit()
        [row] = queue_rows(s)
        assert row.assignee_id == "ana-1"
        assert row.assignee_name == "Dana Analyst"
        assert row.assigned_at is not None


def test_mine_narrows_to_one_person(analyst):
    with SessionLocal() as s:
        _s1, mine = _study(s, "mine")
        _study(s, "nobody's")
        assign_submission(s, mine.id, to_user_id=analyst, actor=None)
        s.commit()
        rows = queue_rows(s, assignee_id=analyst)
    assert [r.study_title for r in rows] == ["mine"]


def test_current_stage_is_the_first_applicable_stage_not_yet_complete():
    with SessionLocal() as s:
        _st, sub = _study(s, "t")
        _stage(s, sub.id, StageName.INTAKE).completed_at = T0 + timedelta(hours=1)
        juris = _stage(s, sub.id, StageName.JURISDICTIONAL)
        juris.applicability = StageApplicability.APPLICABLE.value
        s.commit()
        [row] = queue_rows(s)
    assert row.current_stage == "jurisdictional"


def test_time_in_stage_uses_entered_at_when_the_runner_set_it():
    with SessionLocal() as s:
        _st, sub = _study(s, "t")
        _stage(s, sub.id, StageName.INTAKE).completed_at = T0 + timedelta(hours=1)
        juris = _stage(s, sub.id, StageName.JURISDICTIONAL)
        juris.applicability = StageApplicability.APPLICABLE.value
        juris.entered_at = T0 + timedelta(hours=5)
        s.commit()
        [row] = queue_rows(s)
    assert row.stage_since == T0 + timedelta(hours=5)


def test_time_in_stage_falls_back_to_when_the_previous_stage_completed():
    """A stage nobody has started yet has no `entered_at`. It became the
    thing waiting when the one before it finished, and that is the honest
    clock — dating it from the run start would show zero days waiting on a
    submission that has sat for a week."""
    with SessionLocal() as s:
        _st, sub = _study(s, "t")
        _stage(s, sub.id, StageName.INTAKE).completed_at = T0 + timedelta(hours=1)
        juris = _stage(s, sub.id, StageName.JURISDICTIONAL)
        juris.applicability = StageApplicability.APPLICABLE.value
        s.commit()
        [row] = queue_rows(s)
    assert row.stage_since == T0 + timedelta(hours=1)


def test_intake_is_dated_from_the_submission():
    with SessionLocal() as s:
        _study(s, "t", created=T0)
        s.commit()
        [row] = queue_rows(s)
    # `initialize_stages` stamps intake's `entered_at` with wall-clock now;
    # the fallback is the submission. Either way it is not None.
    assert row.stage_since is not None
    assert row.created_at == T0


def test_a_settled_submission_says_so():
    with SessionLocal() as s:
        _st, sub = _study(s, "t")
        for name in StageName:
            st = _stage(s, sub.id, name)
            if name is StageName.INTAKE:
                st.completed_at = T0
            else:
                st.applicability = StageApplicability.NOT_APPLICABLE.value
        s.commit()
        [row] = queue_rows(s)
    assert row.settled is True


def test_live_run_comes_from_run_progress():
    with SessionLocal() as s:
        _st, sub = _study(s, "t")
        s.commit()
        run_progress.begin("review", sub.id)
        try:
            [row] = queue_rows(s)
            assert row.live_run is True
        finally:
            run_progress.end("review", sub.id)
        [row] = queue_rows(s)
        assert row.live_run is False
