"""A router states its access rule once, and structurally.

43 per-route `Depends(require_admin)` decorations were not 43 decisions: the
sites cluster by file, every file is one APIRouter with one prefix, and every
route in a router shares a scope. Gating at the router makes the rule readable
without reading the routes -- and makes "someone forgot a decorator" a test
failure rather than a hole.
"""

import ast
import pathlib

import pytest

SRC = pathlib.Path(__file__).resolve().parents[2] / "src"


def _sources():
    for path in list((SRC / "api").rglob("*.py")) + [SRC / "web" / "brand_routes.py"]:
        yield path, path.read_text()


def test_the_bare_require_admin_is_gone():
    """Its replacements say which module, or say install-wide on purpose."""
    offenders = [
        str(p.relative_to(SRC))
        for p, text in _sources()
        if "require_admin" in text
    ]
    assert offenders == [], (
        "require_admin no longer exists; use require_module_admin(Module.X) "
        f"or require_install_admin(). Still referenced in: {offenders}"
    )


def test_require_content_reviewer_is_gone():
    """The reviewer role was retired 2026-09-03 (spec decision 2)."""
    offenders = [
        str(p.relative_to(SRC))
        for p, text in _sources()
        if "require_content_reviewer" in text
    ]
    assert offenders == []


#: The gate factories that actually restrict something. `require_module_member`
#: is deliberately absent: membership is not administration, and a router that
#: only asked for membership would be a hole, not a scope.
ADMIN_GATES = ("require_install_admin", "require_module_admin")


def _routers_with_admin_dependencies(text: str) -> list[str]:
    """The `dependencies=[...]` of every APIRouter call that names an admin
    gate, rendered back to source so a test failure is readable."""
    found = []
    for node in ast.walk(ast.parse(text)):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "APIRouter"
        ):
            continue
        for kw in node.keywords:
            if kw.arg != "dependencies":
                continue
            rendered = ast.unparse(kw.value)
            if any(gate in rendered for gate in ADMIN_GATES):
                found.append(rendered)
    return found


@pytest.mark.parametrize(
    "module_path",
    [
        "api/admin/settings.py",
        "api/admin/users.py",
        "api/admin/vendor.py",
        "api/admin/retention.py",
        "api/admin/signal.py",
        "api/admin/mlpacks.py",
        "api/admin/environment.py",
        "api/admin/audit.py",
        "api/admin/documents.py",
        "api/admin/kb.py",
        "api/admin/learning.py",
        "web/brand_routes.py",
    ],
)
def test_every_admin_router_declares_a_scope_at_the_router(module_path):
    """An APIRouter in the file must declare an *admin* dependency.

    Not merely `dependencies=[...]`: `web/brand_routes.py` holds two routers,
    one of them deliberately public, and a test that accepted any router with
    any dependency would be satisfied by the public one while the wizard sat
    wide open. Which router got which rule is pinned behaviourally in
    tests/branding/test_brand_routes.py; this says the rule exists at all, so
    a route added later inherits it instead of nothing.
    """
    text = (SRC / module_path).read_text()
    tree = ast.parse(text)
    router_calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "APIRouter"
    ]
    assert router_calls, f"{module_path} defines no APIRouter"
    gated = _routers_with_admin_dependencies(text)
    assert gated, (
        f"{module_path}: an APIRouter must declare dependencies=[...] naming "
        f"one of {ADMIN_GATES}"
    )


def test_the_public_brand_router_is_the_only_ungated_one():
    """The exception is one router in one file, and it is named here.

    Every other APIRouter under src/api and src/web either carries an admin
    dependency or is mounted under one that does. brand_routes' `router` is
    the single deliberate exception — the theme has to render before sign-in.
    If a second ungated router appears in a gated file, this fails and someone
    has to justify it.
    """
    text = (SRC / "web" / "brand_routes.py").read_text()
    tree = ast.parse(text)
    ungated = [
        target.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign)
        for target in node.targets
        if isinstance(target, ast.Name)
        and isinstance(node.value, ast.Call)
        and isinstance(node.value.func, ast.Name)
        and node.value.func.id == "APIRouter"
        and not any(kw.arg == "dependencies" for kw in node.value.keywords)
    ]
    assert ungated == ["router"], (
        "brand_routes.py may hold exactly one ungated router — the public "
        f"theme reads. Found: {ungated}"
    )



# --- the vendor gate records that it was used --------------------------------


def _client_for(gate, user):
    """One route behind `gate`, with `user` signed in."""
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient

    from auth.dependency import get_current_user

    app = FastAPI()

    @app.get("/vendor-only")
    def _route(_u=Depends(gate)) -> dict:
        return {"ok": True}

    app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app)


def _vendor(is_super_admin: bool):
    from auth.dependency import AuthUser

    return AuthUser(
        id="u-vendor",
        subject_id="mock:vendor",
        email="vendor@example.com",
        is_super_admin=is_super_admin,
    )


def test_super_admin_gate_403s_someone_without_a_live_grant():
    from auth.dependency import require_super_admin

    resp = _client_for(require_super_admin(), _vendor(False)).get("/vendor-only")
    assert resp.status_code == 403


def test_using_vendor_access_is_recorded_with_what_it_reached():
    """Availability is not use. The event is the one a reviewer asks about."""
    import sqlalchemy as sa

    from auth.dependency import require_super_admin
    from db.models import AuditEvent
    from db.session import SessionLocal

    resp = _client_for(require_super_admin(), _vendor(True)).get("/vendor-only")
    assert resp.status_code == 200

    with SessionLocal() as s:
        row = s.scalars(
            sa.select(AuditEvent).where(
                AuditEvent.event_type == "auth.superadmin_used"
            )
        ).one()
    assert row.payload == {"path": "/vendor-only", "method": "GET"}
