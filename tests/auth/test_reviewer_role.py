"""The subject-matter reviewer role.

SME ask 4.3 (LL2 / HV6 / KB2 Q3), answered 2026-08-15. Three answers shape
this:

    Q1, who should approve — "Not specific to NYSPI: generally, the IRB
        director or designee."
    Q2, should the software grow a distinct reviewer role separate from
        system administrator — "Yes."
    Q3, may an analyst approve their own proposed example — "Analyst can
        approve it themselves."

Q2 is what these tests pin. Q3 is what they pin the ABSENCE of: no
separation-of-duties rule was built, deliberately.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.admin import reviewer_router as admin_reviewer_router
from api.admin import router as admin_router
from auth.dependency import AuthUser, get_current_user
from db.models import CONTENT_REVIEWER_ROLES, UserRole


def _user(role: UserRole) -> AuthUser:
    return AuthUser(
        id=f"user-{role.value}",
        subject_id=f"local:{role.value}",
        email=f"{role.value}@example.edu",
        display_name=role.value.title(),
        role=role,
    )


def _client(role: UserRole) -> TestClient:
    app = FastAPI()
    app.include_router(admin_router)
    app.include_router(admin_reviewer_router)
    app.dependency_overrides[get_current_user] = lambda: _user(role)
    return TestClient(app)


# --- the role exists ---------------------------------------------------------


def test_reviewer_is_a_role() -> None:
    assert UserRole.REVIEWER.value == "reviewer"
    assert {r.value for r in UserRole} == {"user", "reviewer", "admin"}


def test_only_three_roles_exist() -> None:
    """SME ask 8.4: "No need for finer roles." Reviewer is the one addition,
    and that is the end of it."""
    assert len(list(UserRole)) == 3


def test_content_reviewer_roles_includes_admin() -> None:
    """An admin can already reach these settings. The point of the reviewer
    role is to grant this WITHOUT granting admin, not to take it away."""
    assert CONTENT_REVIEWER_ROLES == {"reviewer", "admin"}


@pytest.mark.parametrize(
    ("role", "expected"),
    [(UserRole.USER, False), (UserRole.REVIEWER, True), (UserRole.ADMIN, True)],
)
def test_is_content_reviewer(role: UserRole, expected: bool) -> None:
    assert _user(role).is_content_reviewer is expected


@pytest.mark.parametrize(
    ("role", "expected"),
    [(UserRole.USER, False), (UserRole.REVIEWER, False), (UserRole.ADMIN, True)],
)
def test_a_reviewer_is_not_an_admin(role: UserRole, expected: bool) -> None:
    """The whole point of the role: it is not a back door to admin."""
    assert _user(role).is_admin is expected


# --- what the role opens -----------------------------------------------------


def test_a_reviewer_may_reach_the_knowledge_base() -> None:
    """The KB is what "which of your documents it may consult" means."""
    assert _client(UserRole.REVIEWER).get("/api/admin/kb/documents").status_code == 200


def test_an_admin_may_still_reach_the_knowledge_base() -> None:
    assert _client(UserRole.ADMIN).get("/api/admin/kb/documents").status_code == 200


def test_an_ordinary_user_may_not() -> None:
    resp = _client(UserRole.USER).get("/api/admin/kb/documents")
    assert resp.status_code == 403
    assert "Reviewer or admin" in resp.json()["detail"]


# --- what it does not open ---------------------------------------------------


def test_a_reviewer_is_not_given_the_admin_surface() -> None:
    """Settings, users, retention, the audit trail — none of these are what
    the SME granted. A reviewer decides content, not configuration."""
    client = _client(UserRole.REVIEWER)
    for path in (
        "/api/admin/settings/llm",
        "/api/admin/users",
        "/api/admin/settings/retention",
    ):
        assert client.get(path).status_code == 403, path


def test_no_separation_of_duties_is_enforced() -> None:
    """SME ask 4.3 Q3: "Analyst can approve it themselves."

    Engineering had not enforced a different-person rule and asked whether one
    was wanted. The answer was no, so this is a test that nothing was added —
    the kind of decision that quietly reverses itself unless it is pinned.
    """
    import inspect

    from auth import dependency

    source = inspect.getsource(dependency.require_content_reviewer)
    for marker in ("proposed_by", "created_by", "author", "same_user"):
        assert marker not in source, (
            f"a separation-of-duties check appeared ({marker!r}); the SME "
            "explicitly declined one"
        )
