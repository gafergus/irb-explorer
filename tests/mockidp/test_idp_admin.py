"""Without this screen, preparing a demo means editing SQLite by hand --
which makes the mock a liability rather than an asset."""

import pytest

from auth.roles import Module, ModuleRole

ADMIN = {Module.IRB_REVIEW: ModuleRole.ADMIN}


def test_an_admin_can_add_a_directory_user(mock_idp_client_as_admin):
    resp = mock_idp_client_as_admin.post(
        "/api/admin/mock-idp/users",
        json={
            "email": "new@uni.test",
            "password": "pw",
            "display_name": "New",
            "groups": ["irb-analysts"],
        },
    )
    assert resp.status_code == 201
    listed = mock_idp_client_as_admin.get("/api/admin/mock-idp/users").json()
    assert [u["email"] for u in listed] == ["new@uni.test"]


def test_adding_a_directory_user_creates_no_app_user(mock_idp_client_as_admin):
    """The separation is the point: the app learns about a person only when
    they sign in and present claims."""
    from db.models import User
    from db.session import SessionLocal

    mock_idp_client_as_admin.post(
        "/api/admin/mock-idp/users",
        json={"email": "ghost@uni.test", "password": "pw", "groups": []},
    )
    with SessionLocal() as s:
        assert s.query(User).filter_by(email="ghost@uni.test").one_or_none() is None


def test_the_screen_is_absent_when_the_provider_is_not_mock(oidc_client_as_admin):
    """Shipping a way to mint directory users into a customer's deployment
    would be a hole, not a convenience."""
    assert oidc_client_as_admin.get("/api/admin/mock-idp/users").status_code == 404


def test_an_analyst_cannot_reach_it(client_factory):
    c = client_factory(module_roles={Module.IRB_REVIEW: ModuleRole.ANALYST})
    assert c.get("/api/admin/mock-idp/users").status_code == 403


def test_deleting_a_directory_user_leaves_a_provisioned_app_user_untouched(
    mock_idp_client_as_admin,
):
    """Removing someone from the directory has no bearing on whoever the app
    already provisioned from an earlier sign-in -- the two tables agree on
    nothing but a subject id, and the app never re-reads the directory after
    login."""
    from db.models import User
    from db.session import SessionLocal

    add = mock_idp_client_as_admin.post(
        "/api/admin/mock-idp/users",
        json={"email": "already-signed-in@uni.test", "password": "pw", "groups": []},
    )
    subject_id = add.json()["subject_id"]

    with SessionLocal() as s:
        s.add(
            User(
                subject_id=subject_id,
                email="already-signed-in@uni.test",
                role="user",
            )
        )
        s.commit()

    resp = mock_idp_client_as_admin.delete(f"/api/admin/mock-idp/users/{subject_id}")
    assert resp.status_code == 204

    listed = mock_idp_client_as_admin.get("/api/admin/mock-idp/users").json()
    assert listed == []

    with SessionLocal() as s:
        app_user = s.query(User).filter_by(subject_id=subject_id).one_or_none()
        assert app_user is not None
        assert app_user.email == "already-signed-in@uni.test"
