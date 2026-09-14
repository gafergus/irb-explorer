"""A router states its access rule once, and structurally.

The per-route `Depends(require_admin)` decorations were not that many
decisions: the sites cluster by file, every file is one APIRouter with one
prefix, and every route in a router shares a scope. Gating at the router makes
the rule readable without reading the routes -- and makes "someone forgot a
decorator" a test failure rather than a hole.

*This docstring used to open "43 per-route decorations". Nothing counted 43;
the figures that survive counting are 20 route parameters removed and 64 route
decorators now covered, both derived and pinned in
`tests/auth/test_route_count.py`. A number in a docstring that no test derives
is a number that drifts, which is why the count moved to a test and this
sentence no longer carries one.*
"""

import ast
import functools
import pathlib

import pytest

SRC = pathlib.Path(__file__).resolve().parents[2] / "src"


def _serves_routes(tree: ast.Module) -> bool:
    """Whether this file declares a router or mounts one.

    Both halves are needed, and neither is a substring match. `APIRouter(...)`
    is where a gate is declared; `include_router(...)` is where one can be
    *added* to a router that declared none — `app.include_router(r,
    dependencies=[...])` is a live route gate written in a file that contains
    no router of its own.
    """
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Name) and func.id == "APIRouter":
            return True
        if isinstance(func, ast.Attribute) and func.attr == "include_router":
            return True
    return False


@functools.lru_cache(maxsize=1)
def _source_paths() -> tuple[pathlib.Path, ...]:
    """Every file in `src/` that serves routes, plus all of `src/api/`.

    This used to be `src/api/**` plus `web/brand_routes.py`, and said so
    honestly in its callers' docstrings — but honest about a hole is still a
    hole. Four route-serving files sat outside it: `modules/consent/api.py`,
    `web/routes.py`, `mockidp/server.py` and `app.py`. The first of those is
    the likeliest place a vendor-gated surface would ever land, because a
    module's own `api.py` is where a module's routes live and a module is
    exactly the kind of thing a vendor gets asked to reach into. `app.py` is
    the second, since `include_router(dependencies=[...])` gates routes from
    a file that declares no router at all.

    `src/api/**` stays in unconditionally rather than being filtered down to
    the route-serving files in it: the two "this name is gone" tests below
    want the helper modules beside the routers too, and narrowing that to buy
    a widening elsewhere would be a trade, not a fix.
    """
    paths = set((SRC / "api").rglob("*.py"))
    for path in SRC.rglob("*.py"):
        if path in paths:
            continue
        try:
            tree = ast.parse(path.read_text())
        except SyntaxError:  # pragma: no cover — a file that cannot parse
            continue          # cannot mount a route either.
        if _serves_routes(tree):
            paths.add(path)
    return tuple(sorted(paths))


def _sources():
    for path in _source_paths():
        yield path, path.read_text()


def test_the_scan_reaches_every_file_that_serves_routes():
    """The tripwires below are worth exactly what this covers, so pin it.

    Mutation: revert `_source_paths` to `src/api/**` plus
    `web/brand_routes.py`. Four route-serving files vanish from every scan in
    this file and nothing else fails — which is how the hole survived.
    """
    scanned = {p for p, _ in _sources()}
    serving = {
        path
        for path in SRC.rglob("*.py")
        if _serves_routes(ast.parse(path.read_text()))
    }
    missed = sorted(str(p.relative_to(SRC)) for p in serving - scanned)
    assert missed == [], f"declares or mounts a router but is never scanned: {missed}"
    assert "modules/consent/api.py" in {str(p.relative_to(SRC)) for p in scanned}
    assert "app.py" in {str(p.relative_to(SRC)) for p in scanned}


def test_the_bare_require_admin_is_gone():
    """Its replacements say which module, or say install-wide on purpose."""
    offenders = [
        str(p.relative_to(SRC))
        for p, text in _sources()
        if "require_admin" in text
    ]
    assert offenders == [], (
        "require_admin no longer exists; use require_module_admin(Module.X), "
        f"require_system_admin() or require_any_module_admin(). Still "
        f"referenced in: {offenders}"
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
#:
#: `require_install_admin` was here until 2026-09-04 and is gone, not renamed
#: in place: it meant "admin of ANY module", so it was the weakest of these
#: three and sat on every install-wide router. Its two replacements are named
#: for what they ask. `require_any_module_admin` is still the weakest and is
#: right for exactly one router (`api/admin/users.py`) — it is listed because
#: a router carrying it IS scoped, which is all this file claims; whether it
#: is scoped *correctly* is `tests/auth/test_system_admin_scope.py`'s
#: question, endpoint by endpoint.
ADMIN_GATES = (
    "require_system_admin",
    "require_any_module_admin",
    "require_module_admin",
)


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
        "api/admin/system_admins.py",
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
        "api/admin/queue.py",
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


#: Every router in an admin file that does NOT declare an admin gate itself,
#: with the reason it is allowed not to. The set is the assertion: a new
#: router appearing in one of these files fails until it is either gated or
#: named here with a justification somebody wrote down.
#:
#: This replaced a version that claimed "every other APIRouter under src/api
#: and src/web either carries an admin dependency or is mounted under one that
#: does" and then read exactly one file. The claim was true; nothing held it,
#: and the same shape of gap ("asserts the easy half") was found five times on
#: this branch.
_UNGATED_BY_DESIGN = {
    "web/brand_routes.py:router": (
        "public: the theme has to render before sign-in"
    ),
    "api/admin/mockidp.py:router": (
        "mounted on the system-admin router; its own dependency is the "
        "not-the-mock-provider 404, not an admin gate"
    ),
}


def _admin_scope_files() -> list[pathlib.Path]:
    """The files whose routers must all be admin-scoped: everything under
    `src/api/admin/` plus the brand wizard, which made the same move
    separately. Globbed rather than listed, so a NEW admin module is covered
    the day it is added rather than the day someone remembers this file."""
    return sorted((SRC / "api" / "admin").glob("*.py")) + [
        SRC / "web" / "brand_routes.py"
    ]


def _routers_in(path: pathlib.Path) -> list[tuple[str, bool]]:
    """`(name, declares_an_admin_gate)` for every `X = APIRouter(...)` in the
    file. `dependencies=[...]` alone is not enough — `mockidp.py` has one that
    is a provider check, and `brand_routes.py` has a public router beside a
    gated one, so a test satisfied by any dependency would be satisfied by
    exactly the wrong things."""
    out = []
    for node in ast.walk(ast.parse(path.read_text())):
        if not isinstance(node, ast.Assign):
            continue
        call = node.value
        if not (
            isinstance(call, ast.Call)
            and isinstance(call.func, ast.Name)
            and call.func.id == "APIRouter"
        ):
            continue
        rendered = "".join(
            ast.unparse(kw.value) for kw in call.keywords if kw.arg == "dependencies"
        )
        gated = any(gate in rendered for gate in ADMIN_GATES)
        for target in node.targets:
            if isinstance(target, ast.Name):
                out.append((target.id, gated))
    return out


#: The gate each router must declare — not merely *a* gate, but WHICH one.
#: Keys are `<file>:<router name>`, values the factory it must name.
#:
#: This closes the hole `_UNGATED_BY_DESIGN` alone left open. The check below
#: it accepts any member of `ADMIN_GATES`, so downgrading a router from
#: `require_system_admin` to `require_any_module_admin` — restoring, in
#: effect, the "admin of ANY module" meaning that produced three privilege
#: escalations — left every structural test green. The two routers that were
#: not pinned behaviourally at all (`retention`, and `brand`, the tenth wrong
#: call site) could have been silently reopened that way with nothing
#: failing. They are now pinned in
#: `tests/auth/test_system_admin_scope.py` AND here, because the behavioural
#: witness proves what one caller can reach and this proves what the rule
#: says — a router that is right for the witness's caller and wrong for
#: everyone else fails here first.
#:
#: A change to any value is a change to who may use that surface, so it
#: should be as hard to make by accident as adding a route without a gate.
_ROUTER_SCOPES = {
    # The three parents in `api/admin/__init__.py`. They matter most: a
    # FastAPI child cannot loosen a dependency its parent declares, so these
    # are what actually decide the files mounted under them, and every one of
    # those files declares its own gate a second time on top.
    "api/admin/__init__.py:router": "require_system_admin",
    "api/admin/__init__.py:any_admin_router": "require_any_module_admin",
    "api/admin/__init__.py:irb_router": "require_module_admin",
    # Install-wide: configuration, and each of these is authority over every
    # module's records in disguise.
    "api/admin/settings.py:router": "require_system_admin",
    "api/admin/retention.py:router": "require_system_admin",
    "api/admin/signal.py:router": "require_system_admin",
    "api/admin/mlpacks.py:router": "require_system_admin",
    "api/admin/environment.py:router": "require_system_admin",
    # Which modules this install runs. Install-wide by construction: it
    # names every module in the release, and it has to stay reachable when
    # every module is off, so no module can own it.
    "api/admin/modules.py:router": "require_system_admin",
    "api/admin/vendor.py:router": "require_system_admin",
    "api/admin/system_admins.py:router": "require_system_admin",
    "web/brand_routes.py:admin_router": "require_system_admin",
    # Any admin may reach these; their CONTENT is then filtered per caller.
    # `users.py::_must_administer` decides per module which rows they may
    # touch, and `audit.py::_filter` binds the caller's visible scopes
    # (migration 0030). A gate this weak is only defensible where something
    # else narrows what comes back, so each entry names the thing that does.
    # The audit trail is here after two moves in one day: install-wide (a
    # Consent-only admin could export IRB Review's whole trail), then
    # `require_module_admin` (fail-closed, and it locked the system admin out
    # of their own configuration log), and now the gate that admits any admin
    # with the rows filtered per caller. `tests/auth/test_audit_scope_
    # visibility.py` is what makes that third position safe rather than a
    # return to the first.
    "api/admin/users.py:router": "require_any_module_admin",
    "api/admin/audit.py:router": "require_any_module_admin",
    # Reading the module catalogue. The weakest admin gate with NO content
    # filter behind it, which is the one combination the comment above says is
    # indefensible — and it is defensible here for a different reason: there is
    # nothing to filter. The rows are a name, a description, and whether the
    # institution has the module; showing an administrator a product they have
    # not bought is the product decision, not a leak. What would make it a leak
    # is a route becoming reachable by being listed, and none does —
    # `app.py` mounts `registry.active()`, and `tests/modules/test_modules_api.
    # py::test_a_module_that_is_only_available_still_404s_at_its_endpoints`
    # holds that.
    "api/admin/modules.py:catalog_router": "require_any_module_admin",
    # IRB Review's own content.
    "api/admin/documents.py:router": "require_module_admin",
    "api/admin/kb.py:router": "require_module_admin",
    "api/admin/kb.py:_context_router": "require_module_admin",
    "api/admin/learning.py:router": "require_module_admin",
    # The queue: every analyst's workload, which is a staffing view of IRB
    # Review's own work. An analyst's own rows are on a member router in
    # `api/queue.py`, outside this file's remit.
    "api/admin/queue.py:router": "require_module_admin",
}


def _declared_gates(path: pathlib.Path) -> dict[str, str | None]:
    """`{router name: the ADMIN_GATES member it declares}` for one file.

    `None` for a router that declares none. A router naming two of them would
    be ambiguous about its own rule, so that is an error rather than a pick.
    """
    out: dict[str, str | None] = {}
    for node in ast.walk(ast.parse(path.read_text())):
        if not isinstance(node, ast.Assign):
            continue
        call = node.value
        if not (
            isinstance(call, ast.Call)
            and isinstance(call.func, ast.Name)
            and call.func.id == "APIRouter"
        ):
            continue
        rendered = "".join(
            ast.unparse(kw.value) for kw in call.keywords if kw.arg == "dependencies"
        )
        named = [gate for gate in ADMIN_GATES if gate in rendered]
        assert len(named) <= 1, (
            f"{path.name}: a router naming more than one of {ADMIN_GATES} "
            f"does not state one rule: {rendered}"
        )
        for target in node.targets:
            if isinstance(target, ast.Name):
                out[target.id] = named[0] if named else None
    return out


def test_every_admin_router_declares_the_scope_it_is_supposed_to():
    """Which gate, not merely that there is one.

    The check below this one is satisfied by any of the three factories, and
    they are not interchangeable: `require_any_module_admin` is the weakest
    claim in the system (it is the old `require_install_admin`, renamed), and
    a router moved onto it is a router reopened to an admin of one module.
    That is the exact regression the rename was mandated to prevent, and
    until this test existed the suite would have stayed green through it for
    `api/admin/retention.py` and `web/brand_routes.py`.

    One equality rather than a loop of `in` checks, so the mapping is
    asserted in BOTH directions: a router that disappears, or one that
    appears without an entry here, fails just as a downgraded one does.

    Mutations, all of which must fail this:
      - change any value to another member of `ADMIN_GATES`;
      - swap any router's declared gate in `src/`;
      - delete an entry while its router still exists.
    """
    actual = {
        f"{path.relative_to(SRC)}:{name}": gate
        for path in _admin_scope_files()
        for name, gate in _declared_gates(path).items()
        if gate is not None
    }
    assert actual == _ROUTER_SCOPES, (
        "A router's declared gate must match its recorded scope. "
        f"Wrong or unexpected: "
        f"{ {k: v for k, v in actual.items() if _ROUTER_SCOPES.get(k) != v} }; "
        f"recorded but gone or now ungated: "
        f"{ {k: v for k, v in _ROUTER_SCOPES.items() if actual.get(k) != v} }"
    )


def test_every_router_in_an_admin_file_is_gated_or_named_as_an_exception():
    """What the old docstring claimed, now actually checked.

    Walks every router in every admin file — `src/api/admin/*.py` and the
    brand wizard — and requires each to either declare an admin gate itself
    or appear in `_UNGATED_BY_DESIGN` with a reason.

    Mutations, all of which must fail this:
      - add `x = APIRouter()` to any `src/api/admin/*.py` file;
      - drop `dependencies=` from `api/admin/audit.py`'s router;
      - delete an entry from `_UNGATED_BY_DESIGN` while its router still
        exists (proves the allowlist is asserted, not merely consulted).
    """
    ungated = {
        f"{path.relative_to(SRC)}:{name}"
        for path in _admin_scope_files()
        for name, gated in _routers_in(path)
        if not gated
    }
    assert ungated == set(_UNGATED_BY_DESIGN), (
        "Every APIRouter in an admin file must declare one of "
        f"{ADMIN_GATES}, or be listed in _UNGATED_BY_DESIGN with the reason "
        "it is safe. Unexpected: "
        f"{sorted(ungated - set(_UNGATED_BY_DESIGN))}; "
        f"listed but gone: {sorted(set(_UNGATED_BY_DESIGN) - ungated)}"
    )


def _alias_for(tree: ast.Module, module: str, name: str) -> str | None:
    """The local name `from .<module> import <name> as X` bound, or None.

    `module` is the bare module name: a relative `ImportFrom` stores the dots
    in `node.level` and the name in `node.module`, so `.mockidp` is
    `module="mockidp", level=1`.

    Resolving the alias is the whole point: an earlier draft matched on the
    substring "router", which appears in every `include_router(...)` call and
    so reported a parent for a router that was not mounted at all.
    """
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == module:
            for alias in node.names:
                if alias.name == name:
                    return alias.asname or alias.name
    return None


def test_each_ungated_router_that_is_mounted_is_mounted_under_a_gated_parent():
    """The half the allowlist alone cannot promise.

    `_UNGATED_BY_DESIGN`'s reason for `mockidp.py:router` is "mounted on the
    install-wide router". A comment cannot keep that true, so this reads
    `api/admin/__init__.py`, resolves the import alias the router was bound
    to, and requires an `include_router` of exactly that alias on `router`,
    `any_admin_router` or `irb_router`.

    Mutations, both of which must fail this:
      - comment out `router.include_router(mockidp_router)` — an ungated
        router then hangs off nothing, and its allowlist entry is a lie;
      - move it onto a bare `APIRouter()` defined in that file.

    `brand_routes.py:router` is excluded: it is public by design and is
    mounted in `app.py`, not here.
    """
    tree = ast.parse((SRC / "api" / "admin" / "__init__.py").read_text())
    mounts: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "include_router"
            and isinstance(node.func.value, ast.Name)
            and len(node.args) == 1
            and isinstance(node.args[0], ast.Name)
        ):
            continue
        mounts.setdefault(node.args[0].id, set()).add(node.func.value.id)

    for key in _UNGATED_BY_DESIGN:
        path, name = key.split(":")
        if not path.startswith("api/admin/"):
            continue
        module = path.rsplit("/", 1)[1].removesuffix(".py")
        alias = _alias_for(tree, module, name)
        assert alias is not None, (
            f"{key} is listed as ungated-but-mounted, yet "
            f"api/admin/__init__.py does not import `{name}` from `{module}`."
        )
        parents = mounts.get(alias, set())
        assert parents and parents <= {"router", "any_admin_router", "irb_router"}, (
            f"{key} declares no admin gate of its own, so it must be mounted "
            f"on `router`, `any_admin_router` or `irb_router` in "
            f"api/admin/__init__.py. "
            f"Found parents for `{alias}`: {parents or 'none'}"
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


def test_the_vendor_tier_gates_no_route_yet():
    """`require_super_admin` is declared and mounted on nothing, and that is
    the honest state of it as of 2026-09-05.

    Pinned rather than left implicit because three docstrings described it as
    though a live grant conferred access — including
    `auth.roles.LastSystemAdminError`, which offered it as the recovery path
    from a lost system administrator. It cannot be: nothing consults the
    privilege, and `api/admin/vendor.py` is itself gated on
    `require_system_admin`, so an install with no system administrator cannot
    issue a grant either.

    This test is the tripwire on the product decision, not a preference. When
    somebody wires the vendor tier to the install-wide setup and diagnostics
    surface it was designed for, this fails, and the fix is to delete it
    *and* the "declared, not yet load-bearing" paragraphs it guards. A green
    suite must never be compatible with both stories.

    Mutation: add `dependencies=[Depends(require_super_admin())]` to any
    router `src/` serves — verified 2026-09-05 on `modules/consent/api.py`,
    which is outside the old `src/api/**` scan and is the likeliest place a
    vendor-gated surface would actually land.
    """
    # AST, not a substring: `api/admin/modules.py` names the factory in prose
    # to argue that it would be the WRONG gate there, and a grep cannot tell
    # that sentence from a mount. Scanned over every route-serving file in
    # `src/`, not just `src/api/**` — see `_source_paths`.
    mounted = sorted(
        str(p.relative_to(SRC))
        for p, text in _sources()
        if any(
            isinstance(n, ast.Name) and n.id == "require_super_admin"
            for n in ast.walk(ast.parse(text))
        )
    )
    assert mounted == [], (
        "require_super_admin now gates a route. That is a product decision "
        "about what a vendor may reach on a live install — if it was made "
        "deliberately, delete this test and the 'declared, not yet "
        "load-bearing' notes in auth/dependency.py and auth/roles.py that it "
        f"guards. Mounted in: {mounted}"
    )
