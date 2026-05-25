from db.models import LLMCall
from db.session import SessionLocal
from llm.client import LLMResult, call_vision


class _StubAnthropic:
    """Mimics the surface of `anthropic.Anthropic` used by client.call()."""

    def __init__(self):
        self.messages = self
        self.last_call_kwargs = None

    def create(self, **kwargs):
        self.last_call_kwargs = kwargs

        class _Block:
            text = '{"ok": true}'

        class _Usage:
            input_tokens = 10
            output_tokens = 5

        class _Response:
            content = [_Block()]
            usage = _Usage()

        return _Response()


def test_call_vision_writes_llm_call_row_and_serializes_image():
    stub = _StubAnthropic()
    result = call_vision(
        prompt_id="brand_extract",
        prompt_version="brand_extract@v1",
        model="claude-opus-4-7",
        system="extract a brand kit",
        user_text="here is a page",
        image_png=b"\x89PNG\r\n\x1a\nfake",
        client_factory=lambda: stub,
    )
    assert isinstance(result, LLMResult)
    # Image is the first content block in the user message
    sent_messages = stub.last_call_kwargs["messages"]
    assert sent_messages[0]["content"][0]["type"] == "image"
    # Audit row written
    with SessionLocal() as s:
        rows = s.query(LLMCall).all()
        assert len(rows) == 1
        assert rows[0].prompt_id == "brand_extract"
