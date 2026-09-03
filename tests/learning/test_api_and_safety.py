"""The review-queue API, and the anchoring line the loop must not cross."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.admin import irb_router as admin_irb_router
from api.admin import router as admin_router
from auth.dependency import AuthUser, get_current_user
from auth.roles import Module, ModuleRole
from db.models import CandidateStatus, UserRole
from db.session import SessionLocal

FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "src"


@pytest.fixture
def app() -> FastAPI:
    # A REAL user row: created_by / reviewed_by are foreign keys to users.id,
    # and SQLite now enforces them (see docs/postgres.md). An injected AuthUser
    # with no backing row used to insert fine and would fail on Postgres.
    from db.models import User

    with SessionLocal() as s:
        if s.get(User, "admin-1") is None:
            s.add(
                User(
                    id="admin-1",
                    subject_id="local:admin",
                    email="reviewer@example.edu",
                    display_name="Reviewer",
                    role=UserRole.ADMIN,
                )
            )
            s.commit()

    a = FastAPI()
    a.include_router(admin_router)
    # Learning is IRB Review's own surface now, and rides the sibling
    # router — mount both, as the real app does.
    a.include_router(admin_irb_router)
    a.dependency_overrides[get_current_user] = lambda: AuthUser(
        id="admin-1",
        subject_id="local:admin",
        email="reviewer@example.edu",
        display_name="Reviewer",
        module_roles={Module.IRB_REVIEW: ModuleRole.ADMIN},
    )
    return a


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    return TestClient(app)


def _propose(client: TestClient, **overrides) -> dict:
    body = {
        "element_type": "review_check",
        "kind": "false_positive",
        "check_id": "data_monitoring",
        "situation": "A Phase 1 study with an existing DSMB charter attached.",
        "correct_behavior": "Pass. An attached charter satisfies the criterion.",
    }
    body.update(overrides)
    resp = client.post("/api/admin/learning/candidates", json=body)
    assert resp.status_code == 201, resp.text
    return resp.json()


def _clear_gate(monkeypatch, *, needs_review: bool = False) -> None:
    class _V:
        redacted_text = "cleared text"
        presidio_spans: list = []
        llm_added_spans: list = []
        error_message = "flagged" if needs_review else None

        def __init__(self):
            self.needs_human_review = needs_review

    monkeypatch.setattr("learning.promotion.deidentify_text", lambda t: t)
    monkeypatch.setattr(
        "learning.promotion.verify_with_llm", lambda r, submission_id=None: _V()
    )


# --- queue -------------------------------------------------------------------


def test_propose_and_list(client: TestClient) -> None:
    created = _propose(client)
    assert created["status"] == "pending"
    assert created["phi_gate_passed"] is False

    body = client.get("/api/admin/learning/candidates?status=pending").json()
    assert len(body) == 1
    assert body[0]["check_id"] == "data_monitoring"


def test_half_an_example_is_refused(client: TestClient) -> None:
    resp = client.post(
        "/api/admin/learning/candidates",
        json={
            "element_type": "review_check",
            "kind": "style",
            "situation": "something",
            "correct_behavior": "  ",
        },
    )
    assert resp.status_code == 422


def test_request_body_is_closed(client: TestClient) -> None:
    resp = client.post(
        "/api/admin/learning/candidates",
        json={
            "element_type": "review_check",
            "kind": "style",
            "situation": "a",
            "correct_behavior": "b",
            "sneaky": "x",
        },
    )
    assert resp.status_code == 422


def test_approve_runs_the_gate_and_returns_the_redacted_text(
    client: TestClient, monkeypatch
) -> None:
    _clear_gate(monkeypatch)
    candidate = _propose(client)
    resp = client.post(f"/api/admin/learning/candidates/{candidate['id']}/approve")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "approved"
    assert body["phi_gate_passed"] is True
    assert body["situation"] == "cleared text"


def test_blocked_approval_is_a_422_the_reviewer_can_act_on(
    client: TestClient, monkeypatch
) -> None:
    """Not a 500: the text is the problem and it can be rewritten."""
    _clear_gate(monkeypatch, needs_review=True)
    candidate = _propose(client)
    resp = client.post(f"/api/admin/learning/candidates/{candidate['id']}/approve")
    assert resp.status_code == 422
    assert "will not be promoted" in resp.json()["detail"]

    still = client.get("/api/admin/learning/candidates").json()[0]
    assert still["status"] == CandidateStatus.PENDING.value


def test_reject_requires_a_catalog_reason_code(client: TestClient) -> None:
    candidate = _propose(client)
    bad = client.post(
        f"/api/admin/learning/candidates/{candidate['id']}/reject",
        json={"reason_code": "invented"},
    )
    assert bad.status_code == 422
    good = client.post(
        f"/api/admin/learning/candidates/{candidate['id']}/reject",
        json={"reason_code": "duplicate"},
    )
    assert good.status_code == 200
    assert good.json()["status"] == "rejected"


def test_re_reviewing_is_409(client: TestClient) -> None:
    candidate = _propose(client)
    client.post(
        f"/api/admin/learning/candidates/{candidate['id']}/reject",
        json={"reason_code": "duplicate"},
    )
    again = client.post(
        f"/api/admin/learning/candidates/{candidate['id']}/reject",
        json={"reason_code": "duplicate"},
    )
    assert again.status_code == 409


# --- publish + preview -------------------------------------------------------


def test_publish_and_preview_show_the_same_text(
    client: TestClient, monkeypatch
) -> None:
    _clear_gate(monkeypatch)
    candidate = _propose(client)
    client.post(f"/api/admin/learning/candidates/{candidate['id']}/approve")

    published = client.post(
        "/api/admin/learning/sets",
        json={"check_id": "data_monitoring", "candidate_ids": [candidate["id"]]},
    )
    assert published.status_code == 201
    body = published.json()

    preview = client.get("/api/admin/learning/sets/data_monitoring/preview").json()
    assert preview["has_active_set"] is True
    assert preview["rendered_block"] == body["rendered_block"]
    assert preview["example_set_hash"] == body["content_sha256"]


def test_preview_for_a_check_with_no_set_is_honest(client: TestClient) -> None:
    body = client.get("/api/admin/learning/sets/informed_consent/preview").json()
    assert body["has_active_set"] is False
    assert body["rendered_block"] == ""
    assert body["example_set_version"] is None


def test_publishing_an_unapproved_candidate_is_422(client: TestClient) -> None:
    candidate = _propose(client)
    resp = client.post(
        "/api/admin/learning/sets",
        json={"check_id": "data_monitoring", "candidate_ids": [candidate["id"]]},
    )
    assert resp.status_code == 422


# --- the anchoring line ------------------------------------------------------


def test_no_analyst_surface_calls_a_signal_or_learning_endpoint() -> None:
    """signal-and-moat.md §6: nothing may nudge an analyst toward "the cohort
    approves these" before their own review.

    Calibration examples and benchmark counts are inputs to the MODEL and
    material for the ADMIN. A component in the study/review tree fetching them
    would turn transparency into influence.
    """
    analyst_surfaces = [
        FRONTEND / "components" / "ReviewPanel.tsx",
        FRONTEND / "components" / "DeterminationPanel.tsx",
        FRONTEND / "components" / "TriagePanel.tsx",
        FRONTEND / "components" / "JurisdictionalPanel.tsx",
        FRONTEND / "components" / "ElementFeedback.tsx",
        FRONTEND / "pages" / "StudyPage.tsx",
    ]
    offenders: list[str] = []
    for path in analyst_surfaces:
        if not path.exists():
            continue
        text = path.read_text()
        for needle in ("admin/learning", "admin/signal", "/api/admin/kb/search"):
            if needle in text:
                offenders.append(f"{path.name} → {needle}")
    assert not offenders, (
        "an analyst-facing surface reaches an aggregate/learning endpoint: "
        f"{offenders}"
    )


def test_learning_routes_are_admin_only(app: FastAPI) -> None:
    def _non_admin() -> AuthUser:
        return AuthUser(
            id="u1",
            subject_id="local:u",
            email="analyst@example.edu",
            display_name="Analyst",
            module_roles={Module.IRB_REVIEW: ModuleRole.ANALYST},
        )

    app.dependency_overrides[get_current_user] = _non_admin
    resp = TestClient(app).get("/api/admin/learning/candidates")
    assert resp.status_code == 403


def test_d1_q4_landed_in_the_portable_prompts_not_the_local_mechanism() -> None:
    """SME ask D1 Q4 / 2.2 was ANSWERED on 2026-08-15, and it landed where it
    had to: in the shipped prompt modules.

    This test used to guard the ask against being quietly closed by the local
    example mechanism — layer (a), one institution only — instead of by a
    PROMPT_VERSION bump every institution benefits from. That risk is now
    spent, and the guard inverts: the answer must be IN the prompts, and must
    not have been pushed into the local mechanism instead.
    """
    prompts = Path(__file__).resolve().parents[2] / "src" / "llm" / "prompts"
    with_guidance = [
        p
        for p in prompts.glob("check_*.py")
        if "DO_NOT_FLAG" in p.read_text()
    ]
    assert len(with_guidance) >= 9, (
        "check prompt modules lost the ask-2.2 false-positive guidance; it is "
        "product content and must not be reduced to a local example set"
    )
    # ...and no module may still claim the ask is outstanding.
    stale = [
        p.name
        for p in prompts.glob("check_*.py")
        if "false-positives guidance is pending" in p.read_text()
    ]
    assert not stale, f"modules still claim D1 Q4 is pending: {stale}"
