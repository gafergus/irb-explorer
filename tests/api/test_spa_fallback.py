"""The packaged SPA must fall back to index.html for client-side routes.

A browser reload or bookmark on /admin, /studies/:id, or /admin/brand used to
return a JSON 404 (plain StaticFiles has no fallback), breaking the app on
refresh. These pin the fallback and its guard rails: API 404s stay JSON, and a
genuinely missing asset still 404s rather than silently returning HTML.
"""

from __future__ import annotations

import app as app_module
from fastapi.testclient import TestClient


def _client(monkeypatch, tmp_path) -> TestClient:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(
        "<!doctype html><title>IRB Explorer</title><div id=root></div>"
    )
    (dist / "assets" / "app.js").write_text("console.log('app')")
    monkeypatch.setenv("SERVE_FRONTEND", "1")
    monkeypatch.setattr(app_module, "FRONTEND_DIST", dist)
    return TestClient(app_module.create_app())


def test_client_routes_fall_back_to_index(monkeypatch, tmp_path):
    c = _client(monkeypatch, tmp_path)
    for path in ("/admin", "/admin/brand", "/studies/abc-123-def", "/dashboard"):
        r = c.get(path)
        assert r.status_code == 200, path
        assert "text/html" in r.headers["content-type"], path
        assert "<div id=root>" in r.text, path


def test_root_serves_index(monkeypatch, tmp_path):
    c = _client(monkeypatch, tmp_path)
    r = c.get("/")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]


def test_real_asset_is_served(monkeypatch, tmp_path):
    c = _client(monkeypatch, tmp_path)
    r = c.get("/assets/app.js")
    assert r.status_code == 200
    assert "console.log" in r.text


def test_missing_asset_still_404s(monkeypatch, tmp_path):
    # A missing *.js must NOT receive index.html — that would mask real 404s.
    c = _client(monkeypatch, tmp_path)
    assert c.get("/assets/missing.js").status_code == 404


def test_unknown_api_route_stays_json_404(monkeypatch, tmp_path):
    c = _client(monkeypatch, tmp_path)
    r = c.get("/api/does-not-exist")
    assert r.status_code == 404
    assert "text/html" not in r.headers.get("content-type", "")
