"""The learning loop refuses, and refuses below the settings layer.

SME ask 4.2 (LL1), answered 2026-08-15:

    "To start off, I think having the system behave identically for everyone
    is best."

The question asked was precisely whether the office wanted the system to learn
its calibration at all, or would rather corrections stayed with the individual
case. These tests pin the answer.

They deliberately do NOT use the package's ``_learning_enabled`` fixture — the
conftest turns the loop on for every other module here, so this file opts out
by overriding it. Without that, this suite would be testing nothing.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.admin import irb_router as admin_irb_router
from api.admin import router as admin_router
from auth.dependency import AuthUser, get_current_user
from auth.roles import Module, ModuleRole
from db.models import CandidateKind, ElementType, UserRole
from db.session import SessionLocal
from learning import candidates as candidates_mod
from learning import sets as sets_mod
from learning.policy import (
    LEARNING_LOOP_ENABLED,
    LearningLoopDisabled,
    assert_learning_enabled,
    learning_loop_enabled,
)


@pytest.fixture(autouse=True)
def _learning_enabled() -> None:
    """Override the package fixture: this module tests the OFF state."""
    return None


@pytest.fixture
def client() -> TestClient:
    """An admin client — the refusal must be a policy 409, not a role 403."""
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

    app = FastAPI()
    app.include_router(admin_router)
    # Removed documents are IRB Review's own surface and ride the sibling
    # router — mount both, as the real app does.
    app.include_router(admin_irb_router)
    app.dependency_overrides[get_current_user] = lambda: AuthUser(
        id="admin-1",
        subject_id="local:admin",
        email="reviewer@example.edu",
        display_name="Reviewer",
        module_roles={Module.IRB_REVIEW: ModuleRole.ADMIN},
    )
    return TestClient(app)


def test_the_switch_is_off() -> None:
    assert LEARNING_LOOP_ENABLED is False
    assert learning_loop_enabled() is False


def test_the_refusal_names_the_sme_decision() -> None:
    """An operator who hits this must be able to find out why without
    reading the commit history."""
    with pytest.raises(LearningLoopDisabled) as exc:
        assert_learning_enabled()
    message = str(exc.value)
    assert "4.2" in message
    assert "identically for everyone" in message
    assert "src/learning/policy.py" in message


def test_creating_a_candidate_refuses() -> None:
    with SessionLocal() as s, pytest.raises(LearningLoopDisabled):
        candidates_mod.create_candidate(
            s,
            element_type=ElementType.REVIEW_CHECK,
            kind=CandidateKind.FALSE_POSITIVE,
            situation="A blood draw by a qualified professional.",
            correct_behavior="Treat as minimal risk without an explicit statement.",
            check_id="risks_minimized",
        )


def test_approving_a_candidate_refuses() -> None:
    """Gated separately from creation: a candidate that predates the switch
    must not become approvable."""
    with SessionLocal() as s, pytest.raises(LearningLoopDisabled):
        candidates_mod.approve_candidate(s, candidate_id="any-id")


def test_publishing_a_set_refuses() -> None:
    """The act the SME actually declined — where words written about one
    submission enter every future review."""
    with SessionLocal() as s, pytest.raises(LearningLoopDisabled):
        sets_mod.publish_example_set(
            s, check_id="risks_minimized", candidate_ids=["any-id"]
        )


def test_no_setting_can_turn_it_on() -> None:
    """The distinction that makes this a refusal rather than a default.

    The feature already shipped switched off via settings. Leaving it there
    would have answered a different question: "defaults to off" is not the
    same statement as "we do not want this", and a value an operator can flip
    is not a decision an SME made.
    """
    import inspect

    from learning import policy

    source = inspect.getsource(policy.assert_learning_enabled)
    assert "get_group" not in source
    assert "Settings" not in source


def test_the_api_returns_409_not_500(client: TestClient) -> None:
    resp = client.post(
        "/api/admin/learning/candidates",
        json={
            "element_type": "review_check",
            "kind": "false_positive",
            "situation": "A blood draw by a qualified professional.",
            "correct_behavior": "Treat as minimal risk.",
            "check_id": "risks_minimized",
        },
    )
    assert resp.status_code == 409, resp.text
    assert "identically for everyone" in resp.json()["detail"]


def test_publishing_via_the_api_returns_409(client: TestClient) -> None:
    resp = client.post(
        "/api/admin/learning/sets",
        json={"check_id": "risks_minimized", "candidate_ids": ["any-id"]},
    )
    assert resp.status_code == 409, resp.text


def test_status_explains_itself(client: TestClient) -> None:
    """A UI offering a button that always 409s is worse than one that says
    why."""
    body = client.get("/api/admin/learning/status").json()
    assert body["enabled"] is False
    assert "identically for every institution" in body["reason"]
    # ...and no jargon from the code leaks into what an analyst reads.
    assert "policy.py" not in body["reason"]
    assert "409" not in body["reason"]


def test_reading_is_not_blocked(client: TestClient) -> None:
    """An institution that published a set before this landed keeps seeing it.
    The refusal is on creating, not on looking."""
    assert client.get("/api/admin/learning/candidates").status_code == 200
    assert client.get("/api/admin/learning/sets").status_code == 200


def test_the_mechanism_is_not_deleted() -> None:
    """The SME said "to start off". Re-enabling should be a flag flip plus a
    conversation, not a rebuild."""
    assert callable(candidates_mod.create_candidate)
    assert callable(candidates_mod.approve_candidate)
    assert callable(sets_mod.publish_example_set)
    from learning.promotion import run_phi_gate

    assert callable(run_phi_gate)
