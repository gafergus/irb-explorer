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


@pytest.mark.parametrize(
    "module_path",
    [
        "api/admin/settings.py",
        "api/admin/users.py",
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
    """The APIRouter(...) call must carry `dependencies=[...]`.

    A mixed-scope router is allowed to keep route-level gates, but it must
    still declare a floor at the router -- otherwise a route added later
    inherits nothing.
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
    assert any(
        kw.arg == "dependencies" for call in router_calls for kw in call.keywords
    ), f"{module_path}: APIRouter must declare dependencies=[...]"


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
