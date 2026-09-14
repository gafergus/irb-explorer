from pathlib import Path

from branding.extractor import RenderResult
from branding.models import BrandKitCandidates
from branding.pipeline import extract_and_score
from db.models import BrandKitVersion
from db.session import SessionLocal
from llm_stub import _SeqProvider, make_factory

FIXTURES = Path(__file__).parent / "fixtures"

#: A vision answer that differs from anything the fixture page carries. The
#: serif fixture's `theme-color` is #a51c30, so a stub answering #a51c30 was
#: indistinguishable from the scraped fallback — which is how the happy-path
#: test here passed while the stub was never called: it passed a
#: `client_factory=` kwarg the gateway had stopped accepting, `call_vision`
#: raised TypeError, and the pipeline swallowed it into the fallback. The
#: same silent fallback WP-6 is about, in the test that should have caught it.
_VISION_PRIMARY = "#123456"

_VISION_ANSWER = BrandKitCandidates(
    primary_candidates=[_VISION_PRIMARY],
    secondary_candidates=["#1e1e1e"],
    accent_candidates=["#7a5c0d"],
    heading_font_candidates=[{"family": "Crimson Text", "source": "google", "weight": 700}],
    body_font_candidates=[{"family": "Inter", "source": "google", "weight": 400}],
    light_dark_intent="light",
    radius_px=6,
    rationale="dominant CTA is crimson",
).model_dump_json()

_PNG_1PX = (
    b"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNgAAIAAAUAAen63NgAAAAASUVORK5CYII="
)


def _stub_vision(monkeypatch) -> _SeqProvider:
    """Route `call_vision` through a stub provider, the way every other LLM
    test in this repo stubs the gateway. Returns the stub so a test can
    assert it was actually reached."""
    from llm import client as llm_client

    stub = _SeqProvider(default=_VISION_ANSWER)
    real = llm_client.call_vision
    monkeypatch.setattr(
        llm_client,
        "call_vision",
        lambda **kw: real(provider_factory=make_factory(stub), **kw),
    )
    return stub


def _render_for(html: str):
    import base64

    png = base64.b64decode(_PNG_1PX)

    def fake_render(url, **kw):
        return RenderResult(html=html, screenshot_png=png, final_url=url)

    return fake_render


def _extraction(version_id: int) -> dict:
    with SessionLocal() as s:
        v = s.get(BrandKitVersion, version_id)
        assert v is not None
        return v.raw_kit["extraction"]


def test_pipeline_writes_version_with_applied_kit(monkeypatch):
    html = (FIXTURES / "serif_university.html").read_text()
    stub = _stub_vision(monkeypatch)

    version_id = extract_and_score("https://example.edu", render=_render_for(html))

    assert len(stub.calls) == 1, "the vision stub was never reached"
    with SessionLocal() as s:
        v = s.get(BrandKitVersion, version_id)
        assert v is not None
        assert v.confirmed_at is None  # draft
        assert v.llm_call_id is not None  # the vision call was made and recorded
        assert v.raw_kit["primary_candidates"] == [_VISION_PRIMARY]
        assert v.contrast_report["all_pass"] is True


def test_pipeline_falls_back_when_vision_call_fails(monkeypatch):
    """If Claude vision raises, pipeline still produces a version using scraped candidates."""
    html = (FIXTURES / "serif_university.html").read_text()

    from llm import client as llm_client

    def boom(**kw):
        raise RuntimeError("simulated vision API failure")

    monkeypatch.setattr(llm_client, "call_vision", boom)

    version_id = extract_and_score("https://example.edu", render=_render_for(html))

    with SessionLocal() as s:
        v = s.get(BrandKitVersion, version_id)
        assert v is not None
        assert v.applied_kit["primary"] is not None
        assert v.llm_call_id is None  # vision failed, no LLM row attached
        assert "vision call failed" in v.raw_kit["rationale"]


# --- The failure is recorded on the version, not only in an audit event -----
#
# SME round two (WP-6): branding "fails with no error". The two stacked
# fallbacks below the vision call produced a black kit and showed it as a
# result; the only record was a `brand.extract_vision_failed` audit event
# nobody reads. `raw_kit["extraction"]` is what the wizard reads instead.


def test_happy_path_records_extraction_ok(monkeypatch):
    """`status: ok` is written explicitly, so a legacy row (no key) and a
    successful new row are different facts."""
    _stub_vision(monkeypatch)
    html = (FIXTURES / "serif_university.html").read_text()

    version_id = extract_and_score("https://example.edu", render=_render_for(html))

    assert _extraction(version_id) == {"status": "ok"}


def test_vision_failure_is_recorded_as_fallback_scraped(monkeypatch):
    from llm import client as llm_client

    def boom(**kw):
        raise RuntimeError("simulated vision API failure")

    monkeypatch.setattr(llm_client, "call_vision", boom)
    html = (FIXTURES / "serif_university.html").read_text()

    version_id = extract_and_score("https://example.edu", render=_render_for(html))

    rec = _extraction(version_id)
    assert rec["status"] == "fallback_scraped"
    assert rec["stage"] == "vision"
    assert rec["error_type"] == "RuntimeError"
    assert "simulated vision API failure" in rec["error"]


def test_vision_failure_with_unusable_scrape_is_recorded_as_fallback_default(monkeypatch):
    """A theme-color the scraper passes through unvalidated (`var(--brand)`)
    breaks the scraped fallback too; the black kit that results says so."""
    from llm import client as llm_client

    def boom(**kw):
        raise RuntimeError("simulated vision API failure")

    monkeypatch.setattr(llm_client, "call_vision", boom)
    html = '<html><head><meta name="theme-color" content="var(--brand)"></head><body></body></html>'

    version_id = extract_and_score("https://example.edu", render=_render_for(html))

    rec = _extraction(version_id)
    assert rec["status"] == "fallback_default"
    assert rec["stage"] == "vision"
    assert rec["error_type"] == "RuntimeError"
    with SessionLocal() as s:
        v = s.get(BrandKitVersion, version_id)
        assert v.applied_kit["primary"] == "#000000"


def test_recorded_error_is_capped(monkeypatch):
    from llm import client as llm_client

    def boom(**kw):
        raise RuntimeError("x" * 2000)

    monkeypatch.setattr(llm_client, "call_vision", boom)
    html = (FIXTURES / "serif_university.html").read_text()

    version_id = extract_and_score("https://example.edu", render=_render_for(html))

    assert len(_extraction(version_id)["error"]) <= 300
