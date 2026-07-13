from pathlib import Path

from fastapi.testclient import TestClient

from app import create_app
from branding.extractor import RenderResult
from branding.models import BrandKitCandidates

FIXTURES = Path(__file__).parent / "fixtures"


class _StubAnthropic:
    def __init__(self):
        self.messages = self

    def create(self, **kw):
        payload = BrandKitCandidates(
            primary_candidates=["#0066b2"],
            secondary_candidates=["#1a1a1a"],
            accent_candidates=["#888888"],
            heading_font_candidates=[{"family": "Source Sans 3", "source": "google", "weight": 600}],
            body_font_candidates=[{"family": "Source Sans 3", "source": "google", "weight": 400}],
            light_dark_intent="light", radius_px=4, rationale="",
        )

        class _Block:
            text = payload.model_dump_json()

        class _Usage:
            input_tokens = 100
            output_tokens = 40

        class _Response:
            content = [_Block()]
            usage = _Usage()

        return _Response()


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

    real = llm_client.call_vision
    monkeypatch.setattr(llm_client, "call_vision", lambda **kw: real(client_factory=lambda: _StubAnthropic(), **kw))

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
    assert body["applied_kit"]["primary"] == "#0066b2"
