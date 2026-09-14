"""Without this screen, preparing a demo means editing SQLite by hand --
which makes the mock a liability rather than an asset."""

from urllib.parse import parse_qs, urlparse

import pytest

from auth.roles import Module, ModuleRole

# The directory API moved behind `require_system_admin` on 2026-09-04:
# minting an identity in an `irb_review:admin` group is how a module admin
# would have escalated past `_must_administer`, so "admin of some module" was
# exactly the wrong gate for it. The module-role fixtures this file used to
# authenticate with are gone with it -- `mock_idp_client_as_admin` and
# `oidc_client_as_admin` (tests/conftest.py) now hold the system tier.


def _sign_in(client, email: str, password: str) -> None:
    """Walk the whole OIDC dance the browser walks, same helper
    `tests/auth/test_first_run.py` and `tests/mockidp/test_oidc_roundtrip.py`
    each define locally -- there is no shared conftest home for it, and this
    file needs a real session, not the dependency-override shortcut
    `mock_idp_client_as_admin` uses."""
    start = client.get("/api/auth/login", follow_redirects=False)
    state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
    posted = client.post(
        "/mock-idp/authorize",
        data={"username": email, "password": password, "state": state},
        follow_redirects=False,
    )
    code = parse_qs(urlparse(posted.headers["location"]).query)["code"][0]
    done = client.get(
        f"/api/auth/callback?code={code}&state={state}", follow_redirects=False
    )
    assert done.status_code in (302, 307), done.text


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


@pytest.mark.parametrize(
    "roles",
    [
        {Module.IRB_REVIEW: ModuleRole.ANALYST},
        {Module.IRB_REVIEW: ModuleRole.ADMIN},
        {Module.IRB_REVIEW: ModuleRole.ADMIN, Module.CONSENT: ModuleRole.ADMIN},
    ],
    ids=["analyst", "one-module-admin", "admin-of-every-module"],
)
def test_nobody_short_of_the_system_tier_can_reach_it(client_factory, roles):
    """Admin of every module is refused too, not just an analyst.

    Mutation: mount `mockidp_router` on `any_admin_router`, or give it a
    `require_any_module_admin` gate of its own. The two admin cases stop
    answering 403 — and a module admin regains a way to mint themselves into
    an `irb_review:admin` directory group.
    """
    c = client_factory(module_roles=roles)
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


def test_the_screen_404s_on_an_unconfigured_install(
    client_factory, settings_store, monkeypatch
):
    """`AuthSettings.provider` defaults to "mock" -- that is the exact state
    of an unconfigured customer install, not just an OIDC one. Every other
    test in this file exercises `oidc` vs `mock`; none pins the default
    (provider `mock`, `MOCK_IDP_ENABLED` unset) case, which is the one a
    refactor of `_require_mock_provider` to read `AuthSettings.provider`
    directly -- instead of going through `active_provider()`, which also
    checks the env opt-in -- would silently break without the rest of the
    suite noticing.

    Explicitly false rather than delenv: pydantic-settings also reads the
    developer's own `.env`, which `delenv` cannot reach, and process env
    outranks it (same reasoning as
    `test_oidc_roundtrip.py::test_without_the_env_opt_in_there_is_no_mock_idp`).
    """
    monkeypatch.setenv("MOCK_IDP_ENABLED", "false")
    settings_store.put_auth_provider("mock")
    # A SYSTEM admin, deliberately: the point is that the 404 comes from
    # `_require_mock_provider` and not from the tier gate in front of it. A
    # module admin would answer 403 here and prove nothing about the provider
    # check, which is the gate this test exists to pin.
    c = client_factory(module_roles={}, is_system_admin=True)

    assert c.get("/api/admin/mock-idp/users").status_code == 404
    assert (
        c.post(
            "/api/admin/mock-idp/users",
            json={"email": "x@uni.test", "password": "pw", "groups": []},
        ).status_code
        == 404
    )
    assert c.delete("/api/admin/mock-idp/users/some-subject").status_code == 404


def test_adding_a_duplicate_email_is_refused(mock_idp_client_as_admin):
    body = {"email": "dup@uni.test", "password": "pw", "groups": []}
    first = mock_idp_client_as_admin.post("/api/admin/mock-idp/users", json=body)
    assert first.status_code == 201

    second = mock_idp_client_as_admin.post("/api/admin/mock-idp/users", json=body)
    assert second.status_code == 409

    listed = mock_idp_client_as_admin.get("/api/admin/mock-idp/users").json()
    assert [u["email"] for u in listed] == ["dup@uni.test"]


def test_removing_a_directory_user_leaves_their_live_session_working_but_refuses_their_next_login(
    mock_idp_client,
):
    """The `User` half of "removal does not revoke access" is pinned above;
    this is the `user_sessions` half. No back-channel logout is a deliberate
    mirror of a real IdP -- see the module docstring's "Symmetrically..."
    paragraph and `src/mockidp/db.py::delete_idp_user`'s docstring."""
    from mockidp.db import create_idp_user, delete_idp_user

    row = create_idp_user(
        subject_id="s-removed", email="removed@uni.test", password="pw", groups=[]
    )
    _sign_in(mock_idp_client, "removed@uni.test", "pw")
    assert mock_idp_client.get("/api/auth/me").status_code == 200

    deleted = delete_idp_user(row.subject_id)
    assert deleted is not None

    # No back-channel logout: the session the app already opened is a real
    # `user_sessions` row, untouched by a directory edit.
    assert mock_idp_client.get("/api/auth/me").status_code == 200

    # But a fresh login is refused -- the directory no longer knows them.
    start = mock_idp_client.get("/api/auth/login", follow_redirects=False)
    state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
    resp = mock_idp_client.post(
        "/mock-idp/authorize",
        data={"username": "removed@uni.test", "password": "pw", "state": state},
        follow_redirects=False,
    )
    assert resp.status_code == 401


def test_the_directory_api_has_no_frontend_consumer():
    """`mockidp.py`'s docstring claims it is an operator API and not a screen.

    It claimed the opposite until 2026-09-04 — "Without this screen... This is
    that screen" — while nothing in `frontend/src` had ever called it. A false
    docstring is only findable by someone who goes looking; this makes it
    findable by CI instead.

    Mutation: build the directory tab (any `fetch("/api/admin/mock-idp/...")`
    in `frontend/src`) and this fails, which is correct — the docstring is
    then wrong again and has to be rewritten in the other direction.
    """
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[2] / "frontend" / "src"
    if not root.is_dir():  # pragma: no cover - frontend absent in some images
        pytest.skip("frontend/src is not present")

    # `api/types.gen.ts` is `openapi-typescript`'s rendering of the WHOLE
    # OpenAPI document, mock-idp routes included; regenerating it (2026-09-14,
    # for the queue) is what first made this test see the string. A generated
    # type is not a consumer — nothing calls a path by having a type for it.
    callers = [
        str(path.relative_to(root))
        for path in root.rglob("*.ts*")
        if path.name != "types.gen.ts" and "mock-idp" in path.read_text()
    ]
    assert callers == [], (
        "src/api/admin/mockidp.py says it is an operator/curl API with no "
        f"screen. These frontend files now call it: {callers}. Either the "
        "docstring or this test is out of date."
    )
