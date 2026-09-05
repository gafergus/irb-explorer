"""Every API path the frontend calls must exist on the backend.

This exists because the sign-in page never worked. `SignInPage.tsx` posted to
`/api/auth/login`; the route is `/api/auth/local/login`. Nothing caught it:
the frontend compiles (it is a string literal), the backend tests pass (they
call the real route), and the two halves are only ever joined in a browser.

The failure mode made it worse. The built SPA is mounted at `/`, and
Starlette's `StaticFiles` rejects any non-GET before the SPA's 404 fallback
runs — so a POST to a misspelled `/api/...` path came back **405 Method Not
Allowed** rather than 404. "Method not allowed" points at the verb, which is
the one thing that was right.

So this test walks the frontend source for literal fetch calls and checks each
path and method against the real FastAPI route table. Path parameters are
matched structurally: `/api/submissions/${id}/review` matches the route
`/api/submissions/{submission_id}/review`.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from functools import lru_cache
from pathlib import Path

import pytest


FRONTEND_SRC = Path(__file__).resolve().parents[2] / "frontend" / "src"

#: The URL argument of a `fetch(...)` call — either a literal starting with
#: `/api/`, or one starting with a `${BASE}` interpolation of a module-level
#: constant. Most of this frontend uses the second form
#: (``const BASE = "/api/admin/kb"`` … ``fetch(`${BASE}/documents`)``), so a
#: scanner that only understood literals would have covered 15 of 69 calls
#: and quietly reported success for the rest.
_FETCH = re.compile(
    r"""fetch\(\s*[`"'](?P<url>(?:/api/|\$\{[A-Za-z_][A-Za-z0-9_]*\})[^`"'?]*)[`"']"""
)

#: `const ADMIN = "/api/admin"` — a module-level API base.
_BASE_CONST = re.compile(
    r"""const\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s*=\s*["'](?P<value>/api/[^"']*)["']"""
)

#: A leading `${NAME}` to resolve against those constants.
_LEADING_CONST = re.compile(r"^\$\{(?P<name>[A-Za-z_][A-Za-z0-9_]*)\}")

#: `method: "POST"` in the options object. Searched in a bounded window after
#: the URL rather than "up to the closing paren": request bodies routinely
#: contain `JSON.stringify({...})`, whose `)` would end the match early and
#: silently downgrade every POST to a GET.
_METHOD = re.compile(r"""method:\s*["'](?P<method>[A-Za-z]+)["']""")

#: How far past the URL to look for the method. Long enough for a headers +
#: body options object, short enough not to reach the next fetch call.
_OPTIONS_WINDOW = 400

#: `${...}` in a template literal — stands in for a path parameter.
_INTERPOLATION = re.compile(r"\$\{[^}]*\}")


def _frontend_calls() -> set[tuple[str, str]]:
    """(path, method) pairs the frontend calls, with interpolations masked.

    Unresolvable calls are dropped rather than guessed at — but
    :func:`test_scanner_resolves_almost_every_call` holds the drop rate down,
    so a refactor that hides the API surface from this test fails loudly
    instead of silently shrinking its coverage.
    """
    calls: set[tuple[str, str]] = set()
    for path in FRONTEND_SRC.rglob("*.ts*"):
        if path.name.endswith((".test.ts", ".test.tsx")) or path.name == "types.gen.ts":
            continue
        source = path.read_text()
        bases = {m.group("name"): m.group("value") for m in _BASE_CONST.finditer(source)}
        for match in _FETCH.finditer(source):
            window = source[match.end() : match.end() + _OPTIONS_WINDOW]
            # Only trust a method found before the next fetch( in the window.
            next_fetch = window.find("fetch(")
            if next_fetch != -1:
                window = window[:next_fetch]
            found = _METHOD.search(window)

            url = match.group("url")
            lead = _LEADING_CONST.match(url)
            if lead:
                base = bases.get(lead.group("name"))
                if base is None:
                    continue  # a base we cannot resolve; counted by the test below
                url = base + url[lead.end() :]

            url = _INTERPOLATION.sub("{}", url).rstrip("/")
            method = (found.group("method") if found else "GET").upper()
            calls.add((url or "/", method))
    return calls


def _total_fetch_calls() -> int:
    """Every `fetch(` in the frontend, resolvable or not."""
    total = 0
    for path in FRONTEND_SRC.rglob("*.ts*"):
        if path.name.endswith((".test.ts", ".test.tsx")) or path.name == "types.gen.ts":
            continue
        total += path.read_text().count("fetch(")
    return total


@lru_cache(maxsize=1)
def _route_table() -> tuple[tuple[tuple[str, ...], frozenset[str]], ...]:
    """What the app declares it serves, as (path segments, methods).

    Read from the app's own OpenAPI schema, NOT by walking ``app.routes``.

    Walking the route list is what broke this test in CI for its whole life,
    and the cause was version drift nobody could see: this repo does not pin
    FastAPI, so CI resolved 0.141/starlette 1.6 while the dev machine had
    0.136/starlette 1.0. On the newer version ``include_router`` no longer
    copies each route onto the app — it appends one opaque
    ``fastapi.routing._IncludedRouter``, a ``BaseRoute`` with no ``.path``
    and no ``.routes`` to recurse into. A walker looking for ``.path``
    therefore saw four built-in doc routes and concluded the app served
    nothing, and 68 assertions each named a real endpoint while none of them
    was the problem.

    The app was never broken: on that same version `/api/healthz` answers 200
    and `/api/studies` answers 401. The schema says so too, and it is the
    app's own statement of its surface rather than an inference from an
    internal data structure that is free to change shape.

    Enumerated in a subprocess so this is what a *freshly started* app
    declares — the same thing production gets — and cached, because it costs
    an interpreter start and ~68 parametrized cases need it.
    """
    script = (
        "import json, os\n"
        # Feature-flagged routes still exist; the question is whether a route
        # is registered for the URL, not whether this environment enables it.
        "os.environ['BRAND_ADMIN_ENABLED'] = 'true'\n"
        "from app import create_app\n"
        "a = create_app()\n"
        "paths = a.openapi().get('paths', {})\n"
        "out = [[p, sorted(m.upper() for m in ops)] for p, ops in paths.items()]\n"
        # Routes hidden from the schema (include_in_schema=False) still serve,
        # so pick up anything the walk can still see and merge it in.
        "out += [\n"
        "    [r.path, sorted(r.methods)]\n"
        "    for r in a.routes\n"
        "    if getattr(r, 'path', None) and getattr(r, 'methods', None)\n"
        "]\n"
        "print('ROUTES_JSON:' + json.dumps(out))\n"
    )
    env = dict(os.environ)
    src = str(Path(__file__).resolve().parents[2] / "src")
    env["PYTHONPATH"] = src + os.pathsep + env.get("PYTHONPATH", "")
    try:
        proc = subprocess.run(
            [sys.executable, "-c", script],
            capture_output=True,
            text=True,
            env=env,
            # Importing the app pulls in torch/spacy on a cold cache, so this
            # is generous — but bounded. An unbounded wait would turn a broken
            # import into a hung CI job, which is worse than a failed one.
            timeout=300,
            # Outside the repo, so a relative "src" left on PYTHONPATH by the
            # caller cannot resolve and mask a broken absolute one.
            cwd=tempfile.gettempdir(),
        )
    except subprocess.TimeoutExpired as exc:  # pragma: no cover - CI guard
        raise AssertionError(
            "enumerating routes in a subprocess timed out after 300s; the app "
            "is hanging on import rather than failing"
        ) from exc
    marker = "ROUTES_JSON:"
    line = next(
        (ln for ln in proc.stdout.splitlines() if ln.startswith(marker)), None
    )
    assert line is not None, (
        "could not enumerate routes in a subprocess.\n"
        f"exit={proc.returncode}\nstdout={proc.stdout[-2000:]}\n"
        f"stderr={proc.stderr[-2000:]}"
    )
    routes = json.loads(line[len(marker):])
    return tuple(
        (
            tuple(
                "{}" if seg.startswith("{") else seg
                for seg in path.rstrip("/").split("/")
            ),
            frozenset(m.upper() for m in methods),
        )
        for path, methods in routes
    )


def _matches(call_path: str, call_method: str, table) -> bool:
    wanted = call_path.rstrip("/").split("/")
    for segments, methods in table:
        if len(segments) != len(wanted):
            continue
        if all(s == "{}" or s == w for s, w in zip(segments, wanted)):
            if call_method in methods:
                return True
    return False


def test_the_route_table_is_populated() -> None:
    """Guard the other half — an empty table makes every call look misrouted.

    Both halves of this test can rot independently: a broken scanner passes
    vacuously, and an empty route table fails everything at once. The second
    is the more confusing failure, because 68 assertions each name a real
    endpoint and none of them is the problem. This one says it in one line.
    """
    table = _route_table()
    assert len(table) > 50, (
        f"only {len(table)} routes registered; the app is not starting with "
        f"its routers. Sample: {['/'.join(s) for s, _ in table[:10]]}"
    )


def test_the_scanner_finds_the_frontends_calls() -> None:
    """Guard the regex itself — a broken scanner would vacuously pass."""
    calls = _frontend_calls()
    assert len(calls) > 10, f"only found {len(calls)} fetch calls; scanner broken?"
    assert any(p.startswith("/api/auth") for p, _ in calls)


def test_scanner_resolves_almost_every_call() -> None:
    """Coverage is the thing that quietly rots, so it is asserted.

    The first version of this scanner only understood URLs written as string
    literals. This frontend mostly writes them as ``fetch(`${BASE}/…`)``
    against a module-level constant, so that version resolved 15 of 69 calls
    and reported a clean pass for the rest — a test that looked like it
    covered the class while covering a fifth of it.

    Dropping below this floor means a refactor has hidden the API surface
    again. Fix the scanner; do not lower the number.
    """
    resolved = len(_frontend_calls())
    total = _total_fetch_calls()
    assert total > 40, f"only {total} fetch calls seen; is the scan path right?"
    ratio = resolved / total
    assert ratio > 0.55, (
        f"only {resolved}/{total} ({ratio:.0%}) of fetch calls resolve to a "
        "checkable path. The rest are invisible to this test."
    )


@pytest.mark.parametrize("call", sorted(_frontend_calls()))
def test_frontend_endpoint_exists(call: tuple[str, str]) -> None:
    path, method = call
    table = _route_table()
    assert _matches(path, method, table), (
        f"the frontend calls {method} {path}, which no backend route serves.\n"
        "In the packaged app this returns 405 (not 404) because the SPA is "
        "mounted at / and StaticFiles rejects non-GET before the fallback.\n"
        # Diagnostics: when EVERY call fails at once the cause is the table,
        # not the frontend. Printing what the scanner actually saw turns that
        # into a readable answer instead of 68 identical assertions.
        f"Route table held {len(table)} routes; "
        f"sample: {['/'.join(s) for s, _ in table[:6]]}"
    )


#: `window.location.href = "/api/..."` — a real browser navigation, which the
#: `fetch` scanner above cannot see. The sign-in page uses one deliberately:
#: the federated door answers with a 302 to the IdP, and a `fetch()` would
#: follow that redirect invisibly instead of taking the browser there.
_NAVIGATION = re.compile(
    r"""location\.href\s*=\s*["'](?P<url>/api/[^"'?]*)["']"""
)


def test_the_sign_in_page_posts_to_the_route_that_exists() -> None:
    """The original regression: the password form must POST to
    `/api/auth/local/login`.

    This used to also assert `"/api/auth/login"` appears nowhere in the file,
    on the premise that no such route existed. **That premise expired on
    branch `feat/identity-and-module-roles`**: the `AuthProvider` seam gave
    `GET /api/auth/login` a real implementation (start the federated round
    trip with whichever provider is configured), and the page navigates to it
    on purpose. A blanket string ban would now forbid the correct code.

    So the guard is restated structurally instead of textually: every `/api/`
    path this page *navigates* to must be a real GET route. That still
    catches the class of bug this file exists for — a hand-written path with
    nothing behind it — without pinning one particular path as forbidden
    forever.
    """
    source = (FRONTEND_SRC / "pages" / "SignInPage.tsx").read_text()
    assert '"/api/auth/local/login"' in source

    table = _route_table()
    navigations = sorted({m.group("url") for m in _NAVIGATION.finditer(source)})
    assert navigations, "scanner found no navigations; the page or the regex changed"
    unrouted = [u for u in navigations if not _matches(u, "GET", table)]
    assert not unrouted, (
        f"SignInPage navigates to {unrouted}, which the app does not serve as "
        f"GET. A navigation to a missing /api path lands on the SPA fallback "
        f"and silently does nothing."
    )
