from pathlib import Path

from fastapi.testclient import TestClient
from llm_stub import _SeqProvider, make_factory

from app import create_app
from branding.extractor import RenderResult
from branding.models import BrandKitCandidates

FIXTURES = Path(__file__).parent / "fixtures"

#: Deliberately NOT the fixture's own `theme-color` (#0066b2). When the two
#: matched, a stub the gateway never reached (it passed a `client_factory=`
#: kwarg `call_vision` no longer takes) was indistinguishable from the scraped
#: fallback, and this test passed on the fallback for as long as the gateway
#: had been refusing the kwarg.
_VISION_PRIMARY = "#123456"

_VISION_ANSWER = BrandKitCandidates(
    primary_candidates=[_VISION_PRIMARY],
    secondary_candidates=["#1a1a1a"],
    accent_candidates=["#888888"],
    heading_font_candidates=[{"family": "Source Sans 3", "source": "google", "weight": 600}],
    body_font_candidates=[{"family": "Source Sans 3", "source": "google", "weight": 400}],
    light_dark_intent="light", radius_px=4, rationale="",
).model_dump_json()


def test_extract_endpoint_requires_admin_flag(monkeypatch):
    # Explicitly set the flag off — an env var overrides the .env file in
    # pydantic-settings, so this asserts the disabled case regardless of a
    # local .env that may have BRAND_ADMIN_ENABLED=true.
    monkeypatch.setenv("BRAND_ADMIN_ENABLED", "false")
    client = TestClient(create_app())
    r = client.post("/api/admin/brand/extract", json={"url": "https://example.org"})
    assert r.status_code == 404


def test_extract_endpoint_runs_pipeline(monkeypatch):
    monkeypatch.setenv("BRAND_ADMIN_ENABLED", "true")
    monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", "admin@dev.local")
    html = (FIXTURES / "sans_hospital.html").read_text()
    import base64
    png = base64.b64decode(b"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNgAAIAAAUAAen63NgAAAAASUVORK5CYII=")

    from branding import pipeline as _pipeline_mod
    from llm import client as llm_client

    # Patch render_page inside the pipeline module (used as default arg).
    monkeypatch.setattr(_pipeline_mod, "render_page", lambda url, **kw: RenderResult(html=html, screenshot_png=png, final_url=url))

    stub = _SeqProvider(default=_VISION_ANSWER)
    real = llm_client.call_vision
    monkeypatch.setattr(
        llm_client,
        "call_vision",
        lambda **kw: real(provider_factory=make_factory(stub), **kw),
    )

    # Also patch the default in extract_and_score so brand_routes picks it up.
    import web.brand_routes as _routes
    orig_extract = _routes.extract_and_score
    monkeypatch.setattr(
        _routes,
        "extract_and_score",
        lambda url, *, guidelines_url=None: orig_extract(
            url,
            guidelines_url=guidelines_url,
            render=lambda u, **kw: RenderResult(html=html, screenshot_png=png, final_url=u),
        ),
    )

    client = TestClient(create_app())
    r = client.post("/api/admin/brand/extract", json={"url": "https://beacon.example.org"})
    assert r.status_code == 200
    version_id = r.json()["version_id"]

    status = client.get(f"/api/admin/brand/extract/{version_id}")
    assert status.status_code == 200
    body = status.json()
    assert body["status"] == "ready"
    assert len(stub.calls) == 1, "the vision stub was never reached"
    assert body["raw_kit"]["primary_candidates"] == [_VISION_PRIMARY]
    # What the wizard reads to decide whether to show the fallback notice.
    assert body["raw_kit"]["extraction"] == {"status": "ok"}


def test_a_refused_url_is_a_readable_422_not_a_500(monkeypatch) -> None:
    """The SSRF guard doing its job must not look like the feature breaking.
    Walking the built bundle 2026-09-16: loopback and 169.254.169.254 were
    correctly refused -- and the route answered a bare 500."""
    monkeypatch.setenv("BRAND_ADMIN_ENABLED", "true")
    monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", "admin@dev.local")
    from outbound_urls import UnsafeOutboundURLError
    from web import brand_routes

    def _refuse(url, **_kw):
        raise UnsafeOutboundURLError(f"{url} resolves to a private address")

    monkeypatch.setattr(brand_routes, "extract_and_score", _refuse)
    client = TestClient(create_app())
    r = client.post("/api/admin/brand/extract", json={"url": "http://169.254.169.254/"})
    assert r.status_code == 422, r.text
    assert "private address" in r.json()["detail"]
