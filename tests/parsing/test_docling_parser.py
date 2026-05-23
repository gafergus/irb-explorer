from __future__ import annotations

from pathlib import Path

import pytest

from parsing.docling_parser import ParsedDocument, parse_pdf
from parsing.schedule_tables import has_schedule_of_assessments


@pytest.mark.slow
def test_parses_bio300_protocol(bio300_pdf: Path) -> None:
    """Phase 1 parser baseline: NCT04650555 must parse cleanly with sections and
    a Schedule of Activities table detected."""
    parsed = parse_pdf(bio300_pdf)

    assert isinstance(parsed, ParsedDocument)
    assert len(parsed.sections) > 0, "expected at least one section header"
    assert parsed.full_text_markdown.strip(), "expected non-empty markdown export"
    assert has_schedule_of_assessments(parsed), (
        "Schedule of Activities should be detected in NCT04650555_BIO300.pdf"
    )


def test_parsed_document_round_trip() -> None:
    """ParsedDocument must JSON-serialize and re-load identically — the pipeline
    persists this to disk between parse and de-id phases."""
    doc = ParsedDocument(
        sections=[],
        tables=[],
        full_text_markdown="hello",
        metadata={"source": "test"},
    )
    payload = doc.model_dump_json()
    restored = ParsedDocument.model_validate_json(payload)
    assert restored.full_text_markdown == "hello"
    assert restored.metadata == {"source": "test"}
