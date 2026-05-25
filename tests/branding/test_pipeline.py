from pathlib import Path

from branding.extractor import RenderResult
from branding.models import BrandKitCandidates
from branding.pipeline import extract_and_score
from db.models import BrandKitVersion
from db.session import SessionLocal

FIXTURES = Path(__file__).parent / "fixtures"


class _StubAnthropic:
    """Stand-in for anthropic.Anthropic.messages.create — see Task 9 Step 3."""

    def __init__(self):
        self.messages = self

    def create(self, **kwargs):
        payload = BrandKitCandidates(
            primary_candidates=["#a51c30"],
            secondary_candidates=["#1e1e1e"],
            accent_candidates=["#7a5c0d"],
            heading_font_candidates=[{"family": "Crimson Text", "source": "google", "weight": 700}],
            body_font_candidates=[{"family": "Inter", "source": "google", "weight": 400}],
            light_dark_intent="light",
            radius_px=6,
            rationale="dominant CTA is crimson",
        )

        class _Block:
            text = payload.model_dump_json()

        class _Usage:
            input_tokens = 200
            output_tokens = 80

        class _Response:
            content = [_Block()]
            usage = _Usage()

        return _Response()


def test_pipeline_writes_version_with_applied_kit(monkeypatch):
    html = (FIXTURES / "serif_university.html").read_text()
    import base64
    png = base64.b64decode(
        b"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNgAAIAAAUAAen63NgAAAAASUVORK5CYII="
    )

    def fake_render(url, **kw):
        return RenderResult(html=html, screenshot_png=png, final_url=url)

    from llm import client as llm_client
    real_call_vision = llm_client.call_vision

    def vision_with_stub(**kw):
        return real_call_vision(client_factory=lambda: _StubAnthropic(), **kw)

    monkeypatch.setattr(llm_client, "call_vision", vision_with_stub)

    version_id = extract_and_score("https://example.edu", render=fake_render)

    with SessionLocal() as s:
        v = s.get(BrandKitVersion, version_id)
        assert v is not None
        assert v.confirmed_at is None  # draft
        assert v.applied_kit["primary"] == "#a51c30"
        assert v.contrast_report["all_pass"] is True
        assert v.raw_kit["primary_candidates"] == ["#a51c30"]


def test_pipeline_falls_back_when_vision_call_fails(monkeypatch):
    """If Claude vision raises, pipeline still produces a version using scraped candidates."""
    html = (FIXTURES / "serif_university.html").read_text()
    import base64
    png = base64.b64decode(
        b"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNgAAIAAAUAAen63NgAAAAASUVORK5CYII="
    )

    def fake_render(url, **kw):
        return RenderResult(html=html, screenshot_png=png, final_url=url)

    from llm import client as llm_client

    def boom(**kw):
        raise RuntimeError("simulated vision API failure")

    monkeypatch.setattr(llm_client, "call_vision", boom)

    version_id = extract_and_score("https://example.edu", render=fake_render)

    with SessionLocal() as s:
        v = s.get(BrandKitVersion, version_id)
        assert v is not None
        assert v.applied_kit["primary"] is not None
        assert v.llm_call_id is None  # vision failed, no LLM row attached
        assert "vision call failed" in v.raw_kit["rationale"]
