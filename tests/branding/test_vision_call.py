from typing import Any

from db.models import LLMCall
from db.session import SessionLocal
from llm.client import LLMResult, call_vision
from llm.providers import ProviderResult


class _StubProvider:
    """Stand-in Provider — captures the messages sent through the gateway."""

    def __init__(self) -> None:
        self.last_messages: list[dict[str, Any]] | None = None

    def send(self, *, system, messages, model, max_tokens) -> ProviderResult:
        self.last_messages = messages
        return ProviderResult(text='{"ok": true}', input_tokens=10, output_tokens=5)


def test_call_vision_writes_llm_call_row_and_serializes_image():
    stub = _StubProvider()
    result = call_vision(
        prompt_id="brand_extract",
        prompt_version="brand_extract@v1",
        model="claude-opus-4-7",
        system="extract a brand kit",
        user_text="here is a page",
        image_png=b"\x89PNG\r\n\x1a\nfake",
        provider_factory=lambda _name: stub,
    )
    assert isinstance(result, LLMResult)
    # Image is the first content block in the user message
    assert stub.last_messages is not None
    assert stub.last_messages[0]["content"][0]["type"] == "image"
    # Audit row written
    with SessionLocal() as s:
        rows = s.query(LLMCall).all()
        assert len(rows) == 1
        assert rows[0].prompt_id == "brand_extract"
