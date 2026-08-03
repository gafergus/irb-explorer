"""PDF export. The cap is a real limit, honestly surfaced — never a silent
truncation presented as a complete record."""

from __future__ import annotations

import pytest

from audit.export import PDF_MAX_EVENTS, PdfTooLarge, render_pdf
from audit.log import record_event
from audit.query import AuditFilter
from db.session import SessionLocal


def test_pdf_starts_with_the_pdf_magic_bytes():
    record_event(event_type="study.created", payload={})
    with SessionLocal() as s:
        out = render_pdf(s, AuditFilter(), redaction="full")
    assert out.startswith(b"%PDF-")


def test_pdf_is_produced_for_an_empty_filter_result():
    """An empty chronology is a valid answer, not an error."""
    with SessionLocal() as s:
        out = render_pdf(s, AuditFilter(), redaction="full")
    assert out.startswith(b"%PDF-")


def test_over_cap_raises_rather_than_truncating(monkeypatch):
    monkeypatch.setattr("audit.export.PDF_MAX_EVENTS", 2)
    for i in range(3):
        record_event(event_type="llm.call", payload={"n": i})
    with SessionLocal() as s:
        with pytest.raises(PdfTooLarge) as exc:
            render_pdf(s, AuditFilter(), redaction="full")
    assert "2" in str(exc.value)
    assert "CSV" in str(exc.value) or "JSONL" in str(exc.value)


def test_cap_is_documented_as_five_thousand():
    assert PDF_MAX_EVENTS == 5000
