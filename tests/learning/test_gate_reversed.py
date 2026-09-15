"""The learning loop was declined, then turned on behind an admin gate, and
this is where that reversal is recorded.

SME ask 4.2 (LL1), answered 2026-08-15:

    "To start off, I think having the system behave identically for everyone
    is best."

``learning/policy.py`` hard-gated the loop off on that answer, below the
settings layer, so that no operator could flip it alone. The SME reversed
it on 2026-09-14, through the product owner, asking for admins to integrate
*some* analyst corrections:

    "this should affect the BEHAVIOR of the system. They need an easy way to
    see what was done and how it will be integrated."

That is the loop with a human in the gate. The source constant became a
runtime setting (``LearningSettings.enabled``), off by default and a system
administrator's to change; what was NOT loosened is the review step — every
correction still waits for an IRB Review admin to approve it, and every
approval still runs the PHI gate.

``test_disabled.py`` is this file's predecessor and is gone. A deleted test
with no successor is how a decision quietly becomes an accident; this one
says out loud that the loop being reachable is deliberate, who asked for it,
and in what words.

These tests do NOT use the package's ``_learning_enabled`` fixture — the
conftest turns the loop on for every other module here, so this file opts
out by overriding it and switches the setting itself where a test needs it.
"""

from __future__ import annotations

import inspect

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
from learning import policy
from learning import sets as sets_mod
from learning.policy import (
    LearningLoopDisabled,
    assert_learning_enabled,
    learning_loop_enabled,
)
from settings.models import LearningSettings
from settings.store import SettingsGroup, get_group, set_group


@pytest.fixture(autouse=True)
def _learning_enabled() -> None:
    """Override the package fixture: this module drives the switch itself."""
    return None


def _switch(enabled: bool) -> None:
    set_group(SettingsGroup.LEARNING, LearningSettings(enabled=enabled))


@pytest.fixture
def client() -> TestClient:
    """An IRB admin client — the refusal must be a policy 409, not a role 403."""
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
    app.include_router(admin_irb_router)
    app.dependency_overrides[get_current_user] = lambda: AuthUser(
        id="admin-1",
        subject_id="local:admin",
        email="reviewer@example.edu",
        display_name="Reviewer",
        module_roles={Module.IRB_REVIEW: ModuleRole.ADMIN},
    )
    return TestClient(app)


# --- the default is off, and the setting is the switch ----------------------


def test_the_switch_is_off_by_default() -> None:
    assert LearningSettings().enabled is False
    assert learning_loop_enabled() is False


def test_there_is_no_source_constant_left_to_flip() -> None:
    """The gate reads the setting. A module constant beside it would be a
    second switch, and two switches disagree."""
    assert not hasattr(policy, "LEARNING_LOOP_ENABLED")
    source = inspect.getsource(policy.assert_learning_enabled)
    assert "learning_loop_enabled()" in source


def test_the_setting_turns_it_on() -> None:
    _switch(True)
    assert learning_loop_enabled() is True
    assert_learning_enabled()  # does not raise
    _switch(False)
    assert learning_loop_enabled() is False


def test_the_refusal_says_where_the_switch_is_and_who_reversed_the_decline() -> None:
    """An operator who hits this must be able to find out why, and what to
    do, without reading the commit history."""
    with pytest.raises(LearningLoopDisabled) as exc:
        assert_learning_enabled()
    message = str(exc.value)
    assert "4.2" in message
    assert "2026-09-14" in message
    assert "Analyst feedback" in message  # the admin panel tab that holds it
    assert "system administrator" in message


def test_the_module_docstring_records_both_decisions_verbatim() -> None:
    """The model for this is tests/auth/test_reviewer_role_retired.py: a
    reversal is recorded at the gate with the date, who asked, and their
    words — so the gate being open can be traced to a person, not a diff."""
    doc = policy.__doc__ or ""
    assert "2026-08-15" in doc
    assert "identically for everyone" in doc
    assert "2026-09-14" in doc
    assert "affect the BEHAVIOR of the system" in doc
    assert "how it will be integrated" in doc


# --- off means every write refuses, and reads still work --------------------


def test_creating_a_candidate_refuses_when_off() -> None:
    with SessionLocal() as s, pytest.raises(LearningLoopDisabled):
        candidates_mod.create_candidate(
            s,
            element_type=ElementType.REVIEW_CHECK,
            kind=CandidateKind.FALSE_POSITIVE,
            situation="A blood draw by a qualified professional.",
            correct_behavior="Treat as minimal risk without an explicit statement.",
            check_id="risks_minimized",
        )


def test_approving_a_candidate_refuses_when_off() -> None:
    """Gated separately from creation: a candidate created while the loop was
    on must not become approvable after it is switched off."""
    with SessionLocal() as s, pytest.raises(LearningLoopDisabled):
        candidates_mod.approve_candidate(s, candidate_id="any-id")


def test_publishing_a_set_refuses_when_off() -> None:
    with SessionLocal() as s, pytest.raises(LearningLoopDisabled):
        sets_mod.publish_example_set(
            s, check_id="risks_minimized", candidate_ids=["any-id"]
        )


def test_the_api_returns_409_not_500_when_off(client: TestClient) -> None:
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
    assert "Analyst feedback" in resp.json()["detail"]


def test_status_explains_itself_in_both_states(client: TestClient) -> None:
    body = client.get("/api/admin/learning/status").json()
    assert body["enabled"] is False
    assert "system administrator" in body["reason"]
    assert "policy.py" not in body["reason"]

    _switch(True)
    body = client.get("/api/admin/learning/status").json()
    assert body["enabled"] is True
    assert body["reason"] == ""


def test_reading_is_not_blocked_when_off(client: TestClient) -> None:
    assert client.get("/api/admin/learning/candidates").status_code == 200
    assert client.get("/api/admin/learning/sets").status_code == 200


# --- the switch is a system administrator's --------------------------------


def test_the_setting_endpoint_is_system_admin_only(client_factory) -> None:
    """An IRB module admin curates what is taught; turning the loop on at all
    is install configuration, like every other settings group."""
    irb_admin = client_factory(module_roles={Module.IRB_REVIEW: ModuleRole.ADMIN})
    assert irb_admin.get("/api/admin/settings/learning").status_code == 403
    assert (
        irb_admin.put("/api/admin/settings/learning", json={"enabled": True}).status_code
        == 403
    )
    assert learning_loop_enabled() is False

    system_admin = client_factory(is_system_admin=True)
    assert system_admin.get("/api/admin/settings/learning").json() == {"enabled": False}
    resp = system_admin.put("/api/admin/settings/learning", json={"enabled": True})
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"enabled": True}
    assert learning_loop_enabled() is True
    assert get_group(SettingsGroup.LEARNING).enabled is True
