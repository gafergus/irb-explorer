"""The brand wizard accepts a bare domain, not just a fully-schemed URL.

The wizard's field asks for "the institution's website URL" and operators type
what they'd type in a browser bar — `nyspi.org`. Pydantic's `HttpUrl` rejects
that at request-validation time, so the 422 came back BEFORE the route body ran
and carried a list-shaped `detail` the frontend then discarded, surfacing as a
contentless "Extraction failed (422)."

These pin the normalization. The paired frontend fix (surfacing list-shaped
validation details) lives in `frontend/src/api/client.ts`.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import create_app


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("BRAND_ADMIN_ENABLED", "true")
    monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", "admin@dev.local")

    import web.brand_routes as routes

    captured: dict = {}

    def _fake_extract(url, *, guidelines_url=None):
        captured["url"] = url
        captured["guidelines_url"] = guidelines_url
        return 999

    monkeypatch.setattr(routes, "extract_and_score", _fake_extract)
    c = TestClient(create_app())
    c.captured = captured  # type: ignore[attr-defined]
    return c


@pytest.mark.parametrize(
    "typed,expected_host",
    [
        ("nyspi.org", "https://nyspi.org"),
        ("www.columbia.edu", "https://www.columbia.edu"),
        ("  nyspi.org  ", "https://nyspi.org"),
    ],
)
def test_bare_domain_is_accepted_and_https_prefixed(client, typed, expected_host):
    r = client.post("/api/admin/brand/extract", json={"url": typed})
    assert r.status_code == 200, r.json()
    assert client.captured["url"].startswith(expected_host)  # type: ignore[attr-defined]


def test_explicit_https_is_unchanged(client):
    r = client.post("/api/admin/brand/extract", json={"url": "https://nyspi.org"})
    assert r.status_code == 200
    assert client.captured["url"].startswith("https://nyspi.org")  # type: ignore[attr-defined]


def test_explicit_http_is_not_upgraded(client):
    """Don't silently change the operator's scheme — only supply a missing one."""
    r = client.post("/api/admin/brand/extract", json={"url": "http://intranet.local"})
    assert r.status_code == 200
    assert client.captured["url"].startswith("http://intranet.local")  # type: ignore[attr-defined]


def test_guidelines_url_is_normalized_too(client):
    r = client.post(
        "/api/admin/brand/extract",
        json={"url": "nyspi.org", "guidelines_url": "nyspi.org/brand.pdf"},
    )
    assert r.status_code == 200
    assert client.captured["guidelines_url"].startswith(  # type: ignore[attr-defined]
        "https://nyspi.org/brand.pdf"
    )


def test_blank_guidelines_url_is_treated_as_absent(client):
    r = client.post(
        "/api/admin/brand/extract", json={"url": "nyspi.org", "guidelines_url": "   "}
    )
    assert r.status_code == 200
    assert client.captured["guidelines_url"] is None  # type: ignore[attr-defined]


def test_genuine_garbage_is_still_rejected(client):
    """Normalization must not turn validation off."""
    r = client.post("/api/admin/brand/extract", json={"url": "not a url at all"})
    assert r.status_code == 422
