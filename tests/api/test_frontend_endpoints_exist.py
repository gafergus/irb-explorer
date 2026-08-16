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

import re
from pathlib import Path

import pytest

from app import create_app

FRONTEND_SRC = Path(__file__).resolve().parents[2] / "frontend" / "src"

#: The URL argument of a `fetch(...)` call.
_FETCH = re.compile(r"""fetch\(\s*[`"'](?P<url>/api/[^`"'?]*)[`"']""")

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
    """(path, method) pairs the frontend calls, with interpolations masked."""
    calls: set[tuple[str, str]] = set()
    for path in FRONTEND_SRC.rglob("*.ts*"):
        if path.name.endswith((".test.ts", ".test.tsx")) or path.name == "types.gen.ts":
            continue
        source = path.read_text()
        for match in _FETCH.finditer(source):
            window = source[match.end() : match.end() + _OPTIONS_WINDOW]
            # Only trust a method found before the next fetch( in the window.
            next_fetch = window.find("fetch(")
            if next_fetch != -1:
                window = window[:next_fetch]
            found = _METHOD.search(window)
            url = _INTERPOLATION.sub("{}", match.group("url")).rstrip("/")
            method = (found.group("method") if found else "GET").upper()
            calls.add((url or "/", method))
    return calls


def _route_table() -> list[tuple[list[str], set[str]]]:
    """Registered routes as (path segments with params masked, methods)."""
    table: list[tuple[list[str], set[str]]] = []
    for route in create_app().routes:
        path = getattr(route, "path", None)
        methods = getattr(route, "methods", None)
        if not path or not methods:
            continue
        segments = [
            "{}" if seg.startswith("{") else seg
            for seg in path.rstrip("/").split("/")
        ]
        table.append((segments, {m.upper() for m in methods}))
    return table


def _matches(call_path: str, call_method: str, table) -> bool:
    wanted = call_path.rstrip("/").split("/")
    for segments, methods in table:
        if len(segments) != len(wanted):
            continue
        if all(s == "{}" or s == w for s, w in zip(segments, wanted)):
            if call_method in methods:
                return True
    return False


def test_the_scanner_finds_the_frontends_calls() -> None:
    """Guard the regex itself — a broken scanner would vacuously pass."""
    calls = _frontend_calls()
    assert len(calls) > 10, f"only found {len(calls)} fetch calls; scanner broken?"
    assert any(p.startswith("/api/auth") for p, _ in calls)


@pytest.mark.parametrize("call", sorted(_frontend_calls()))
def test_frontend_endpoint_exists(call: tuple[str, str]) -> None:
    path, method = call
    assert _matches(path, method, _route_table()), (
        f"the frontend calls {method} {path}, which no backend route serves.\n"
        "In the packaged app this returns 405 (not 404) because the SPA is "
        "mounted at / and StaticFiles rejects non-GET before the fallback."
    )


def test_the_sign_in_page_posts_to_the_route_that_exists() -> None:
    """The specific regression. `/api/auth/login` does not exist; the local
    sign-in route is `/api/auth/local/login`."""
    source = (FRONTEND_SRC / "pages" / "SignInPage.tsx").read_text()
    assert '"/api/auth/local/login"' in source
    assert '"/api/auth/login"' not in source