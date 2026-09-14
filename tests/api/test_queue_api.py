"""The queue and the assignee routes, door by door.

SME round two, item 4 (2026-09-14), decision D3. What is pinned here is who
may open which door: an admin assigns anyone; an analyst claims only for
themself and only what nobody holds; an outsider sees a 404 and learns
nothing; and the admin queue is the module admin's, the "mine" queue any
member's.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

import run_progress
from auth.roles import Module, ModuleRole, grant_module_role
from db.models import AuditEvent, Study, StudyStatus, Submission, User
from db.session import SessionLocal
from tests.conftest import ensure_submissions

ADMIN = {Module.IRB_REVIEW: ModuleRole.ADMIN}
ANALYST = {Module.IRB_REVIEW: ModuleRole.ANALYST}


@pytest.fixture
def people():
    with SessionLocal() as s:
        for uid, name, role in (
            ("admin-1", "Ada Admin", ModuleRole.ADMIN),
            ("ana-1", "Dana Analyst", ModuleRole.ANALYST),
            ("ana-2", "Eli Analyst", ModuleRole.ANALYST),
            ("outsider", "Ora Outsider", None),
        ):
            s.add(User(id=uid, subject_id=f"t:{uid}", email=f"{uid}@x.test", display_name=name, role="user"))
            s.flush()
            if role is not None:
                grant_module_role(uid, Module.IRB_REVIEW, role, session=s)
        s.commit()
    ensure_submissions("sub-1", "sub-2")


def _assignee(sub_id: str) -> str | None:
    with SessionLocal() as s:
        return s.get(Submission, sub_id).analyst_user_id_fk


# --- PUT /assignee -------------------------------------------------------------


def test_an_admin_assigns_anyone(client_factory, people):
    c = client_factory(module_roles=ADMIN, user_id="admin-1")
    r = c.put("/api/submissions/sub-1/assignee", json={"user_id": "ana-2"})
    assert r.status_code == 200, r.text
    assert r.json() == {
        "submission_id": "sub-1",
        "assignee_id": "ana-2",
        "assignee_name": "Eli Analyst",
        "assigned_at": r.json()["assigned_at"],
    }
    assert r.json()["assigned_at"] is not None
    with SessionLocal() as s:
        [ev] = s.scalars(select(AuditEvent).where(AuditEvent.event_type == "review.assigned"))
        assert ev.user_id_fk == "admin-1"
        assert ev.payload["source"] == "admin"


def test_a_system_admin_assigns_by_the_waterfall(client_factory, people):
    c = client_factory(is_system_admin=True, user_id="sys-1")
    r = c.put("/api/submissions/sub-1/assignee", json={"user_id": "ana-1"})
    assert r.status_code == 200, r.text


def test_an_analyst_claims_an_unassigned_submission_for_themself(client_factory, people):
    c = client_factory(module_roles=ANALYST, user_id="ana-1")
    r = c.put("/api/submissions/sub-1/assignee", json={"user_id": "ana-1"})
    assert r.status_code == 200, r.text
    assert _assignee("sub-1") == "ana-1"
    with SessionLocal() as s:
        [ev] = s.scalars(select(AuditEvent).where(AuditEvent.event_type == "review.assigned"))
        assert ev.payload["source"] == "self_claim"


def test_an_analyst_cannot_assign_a_colleague(client_factory, people):
    c = client_factory(module_roles=ANALYST, user_id="ana-1")
    r = c.put("/api/submissions/sub-1/assignee", json={"user_id": "ana-2"})
    assert r.status_code == 403
    assert _assignee("sub-1") is None


def test_an_analyst_cannot_take_a_submission_somebody_holds(client_factory, people):
    client_factory(module_roles=ADMIN, user_id="admin-1").put(
        "/api/submissions/sub-1/assignee", json={"user_id": "ana-2"}
    )
    c = client_factory(module_roles=ANALYST, user_id="ana-1")
    r = c.put("/api/submissions/sub-1/assignee", json={"user_id": "ana-1"})
    assert r.status_code == 409
    assert "Eli Analyst" in r.json()["detail"]
    assert _assignee("sub-1") == "ana-2"


def test_claiming_what_you_already_hold_is_a_quiet_200(client_factory, people):
    c = client_factory(module_roles=ANALYST, user_id="ana-1")
    c.put("/api/submissions/sub-1/assignee", json={"user_id": "ana-1"})
    r = c.put("/api/submissions/sub-1/assignee", json={"user_id": "ana-1"})
    assert r.status_code == 200
    with SessionLocal() as s:
        n = len(list(s.scalars(select(AuditEvent).where(AuditEvent.event_type.like("review.%assigned")))))
    assert n == 1


def test_assigning_an_outsider_is_refused_with_the_gateway_sentence(client_factory, people):
    c = client_factory(module_roles=ADMIN, user_id="admin-1")
    r = c.put("/api/submissions/sub-1/assignee", json={"user_id": "outsider"})
    assert r.status_code == 409
    assert "no role in IRB Review" in r.json()["detail"]


def test_assigning_on_a_closed_study_is_refused(client_factory, people):
    with SessionLocal() as s:
        s.get(Study, s.get(Submission, "sub-1").study_id).status = StudyStatus.CLOSED
        s.commit()
    c = client_factory(module_roles=ADMIN, user_id="admin-1")
    r = c.put("/api/submissions/sub-1/assignee", json={"user_id": "ana-1"})
    assert r.status_code == 409
    assert "closed" in r.json()["detail"]


def test_an_outsider_gets_404_not_403(client_factory, people):
    """No role in the module: the surface does not exist for them."""
    c = client_factory(module_roles={}, user_id="outsider")
    assert c.put("/api/submissions/sub-1/assignee", json={"user_id": "outsider"}).status_code == 404
    assert c.get("/api/queue/mine").status_code == 404


def test_unknown_submission_is_404(client_factory, people):
    c = client_factory(module_roles=ADMIN, user_id="admin-1")
    assert c.put("/api/submissions/nope/assignee", json={"user_id": "ana-1"}).status_code == 404
    assert c.delete("/api/submissions/nope/assignee").status_code == 404


# --- DELETE /assignee ----------------------------------------------------------


def test_an_admin_unassigns(client_factory, people):
    c = client_factory(module_roles=ADMIN, user_id="admin-1")
    c.put("/api/submissions/sub-1/assignee", json={"user_id": "ana-1"})
    r = c.delete("/api/submissions/sub-1/assignee")
    assert r.status_code == 200, r.text
    assert r.json()["assignee_id"] is None
    assert _assignee("sub-1") is None


def test_an_analyst_cannot_unassign_even_themself(client_factory, people):
    c = client_factory(module_roles=ANALYST, user_id="ana-1")
    c.put("/api/submissions/sub-1/assignee", json={"user_id": "ana-1"})
    assert c.delete("/api/submissions/sub-1/assignee").status_code == 403
    assert _assignee("sub-1") == "ana-1"


# --- GET /api/admin/queue ------------------------------------------------------


def test_the_admin_queue_lists_every_open_submission(client_factory, people):
    admin = client_factory(module_roles=ADMIN, user_id="admin-1")
    admin.put("/api/submissions/sub-2/assignee", json={"user_id": "ana-1"})
    r = admin.get("/api/admin/queue")
    assert r.status_code == 200, r.text
    rows = {row["submission_id"]: row for row in r.json()}
    assert set(rows) == {"sub-1", "sub-2"}
    assert rows["sub-1"]["assignee_name"] is None
    assert rows["sub-2"]["assignee_name"] == "Dana Analyst"
    assert rows["sub-2"]["current_stage"] in (None, "intake")
    assert rows["sub-2"]["live_run"] is False
    assert {"study_title", "protocol_number", "pi_name", "stage_since", "created_at"} <= set(rows["sub-1"])


def test_the_admin_queue_shows_a_live_run(client_factory, people):
    admin = client_factory(module_roles=ADMIN, user_id="admin-1")
    run_progress.begin("review", "sub-1")
    try:
        rows = {row["submission_id"]: row for row in admin.get("/api/admin/queue").json()}
    finally:
        run_progress.end("review", "sub-1")
    assert rows["sub-1"]["live_run"] is True
    assert rows["sub-2"]["live_run"] is False


def test_the_admin_queue_is_oldest_first(client_factory, people):
    with SessionLocal() as s:
        s.get(Submission, "sub-1").created_at = datetime(2026, 9, 10)
        s.get(Submission, "sub-2").created_at = datetime(2026, 9, 1)
        s.commit()
    admin = client_factory(module_roles=ADMIN, user_id="admin-1")
    assert [r["submission_id"] for r in admin.get("/api/admin/queue").json()] == ["sub-2", "sub-1"]


def test_the_admin_queue_is_the_module_admins(client_factory, people):
    assert client_factory(module_roles=ANALYST, user_id="ana-1").get("/api/admin/queue").status_code == 403
    assert client_factory(module_roles={}, user_id="outsider").get("/api/admin/queue").status_code == 404
    assert client_factory(module_roles={Module.CONSENT: ModuleRole.ADMIN}, user_id="c").get("/api/admin/queue").status_code == 404
    assert client_factory(is_system_admin=True, user_id="sys").get("/api/admin/queue").status_code == 200


# --- GET /api/queue/mine -------------------------------------------------------


def test_mine_is_the_callers_own_rows(client_factory, people):
    admin = client_factory(module_roles=ADMIN, user_id="admin-1")
    admin.put("/api/submissions/sub-1/assignee", json={"user_id": "ana-1"})
    admin.put("/api/submissions/sub-2/assignee", json={"user_id": "ana-2"})
    mine = client_factory(module_roles=ANALYST, user_id="ana-1").get("/api/queue/mine")
    assert mine.status_code == 200, mine.text
    assert [r["submission_id"] for r in mine.json()] == ["sub-1"]


def test_mine_is_empty_when_nothing_is_yours(client_factory, people):
    assert client_factory(module_roles=ANALYST, user_id="ana-1").get("/api/queue/mine").json() == []


def test_unassigned_is_the_pool_an_analyst_may_claim_from(client_factory, people):
    admin = client_factory(module_roles=ADMIN, user_id="admin-1")
    admin.put("/api/submissions/sub-1/assignee", json={"user_id": "ana-2"})
    ana = client_factory(module_roles=ANALYST, user_id="ana-1")
    pool = ana.get("/api/queue/unassigned")
    assert pool.status_code == 200, pool.text
    assert [r["submission_id"] for r in pool.json()] == ["sub-2"]
    ana.put("/api/submissions/sub-2/assignee", json={"user_id": "ana-1"})
    assert ana.get("/api/queue/unassigned").json() == []
    assert [r["submission_id"] for r in ana.get("/api/queue/mine").json()] == ["sub-2"]
    assert client_factory(module_roles={}, user_id="outsider").get("/api/queue/unassigned").status_code == 404


# --- protocol number -----------------------------------------------------------


def test_protocol_number_is_editable_on_an_active_study(client_factory, people):
    admin = client_factory(module_roles=ADMIN, user_id="admin-1")
    with SessionLocal() as s:
        sid = s.get(Submission, "sub-1").study_id
        assert s.get(Study, sid).status == StudyStatus.ACTIVE
    r = admin.patch(f"/api/studies/{sid}", json={"protocol_number": " IRB-2026-0412 "})
    assert r.status_code == 200, r.text
    assert r.json()["protocol_number"] == "IRB-2026-0412"
    # Title is what was reviewed, and stays draft-only.
    assert admin.patch(f"/api/studies/{sid}", json={"title": "x"}).status_code == 409
    # Blank clears it.
    assert admin.patch(f"/api/studies/{sid}", json={"protocol_number": ""}).json()["protocol_number"] is None
    row = next(r for r in admin.get("/api/admin/queue").json() if r["submission_id"] == "sub-1")
    assert row["protocol_number"] is None


def test_protocol_number_rides_the_queue_and_the_study_list(client_factory, people):
    admin = client_factory(module_roles=ADMIN, user_id="admin-1")
    with SessionLocal() as s:
        sid = s.get(Submission, "sub-1").study_id
    admin.patch(f"/api/studies/{sid}", json={"protocol_number": "STUDY00004123"})
    row = next(r for r in admin.get("/api/admin/queue").json() if r["submission_id"] == "sub-1")
    assert row["protocol_number"] == "STUDY00004123"
    listed = next(s for s in admin.get("/api/studies").json() if s["id"] == sid)
    assert listed["protocol_number"] == "STUDY00004123"
