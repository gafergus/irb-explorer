"""PDF export. The cap is a real limit, honestly surfaced — never a silent
truncation presented as a complete record."""

from __future__ import annotations

import io
import re

import pytest

from audit.export import PDF_MAX_EVENTS, PdfTooLarge, render_pdf
from audit.log import record_event
from audit.query import AuditFilter
from db.session import SessionLocal


def _extract_text(pdf_bytes: bytes) -> str:
    """Text of every page. pypdfium2 is a DECLARED dep; pdfminer is only
    transitive and would make this test hostage to an upstream change."""
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(io.BytesIO(pdf_bytes))
    try:
        return "\n".join(
            doc[i].get_textpage().get_text_range() for i in range(len(doc))
        )
    finally:
        doc.close()


def _squash(s: str) -> str:
    """Drop all whitespace before substring comparison.

    reportlab's Paragraph cells are narrow (see the audit table's
    colWidths), so long tokens — an event_type, an email, a filename — wrap
    mid-word with no hyphen; pypdfium2 then reports the wrap as a bare
    \\r\\n with the consumed space or hyphen gone. Comparing raw extracted
    text against an un-wrapped needle would flake on exactly the content
    this test exists to protect, so both sides are squashed the same way
    before comparison. This does not weaken the assertion: a truly-absent
    string (the redacted email/filename) still cannot appear as a
    contiguous run of characters in the squashed haystack.
    """
    return re.sub(r"\s+", "", s)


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


def test_exactly_at_the_cap_still_renders(monkeypatch):
    monkeypatch.setattr("audit.export.PDF_MAX_EVENTS", 3)
    for i in range(3):
        record_event(event_type="llm.call", payload={"n": i})
    with SessionLocal() as s:
        assert render_pdf(s, AuditFilter(), redaction="full").startswith(b"%PDF-")


def test_pdf_carries_the_content_in_full_and_drops_pii_when_redacted():
    """One test, both halves: the PDF must contain the record, and the
    redacted variant must not contain identity.

    Asserting only `startswith(b"%PDF-")` would pass for a valid but EMPTY
    PDF, so content presence is checked too — otherwise the redaction half
    could pass vacuously by rendering nothing at all.
    """
    record_event(
        event_type="study.document_attached",
        user_id="analyst@example.org",
        payload={"filename": "SmithJ_consent_v2.pdf", "kind": "consent"},
    )

    with SessionLocal() as s:
        full = _squash(_extract_text(render_pdf(s, AuditFilter(), redaction="full")))
        redacted = _squash(
            _extract_text(render_pdf(s, AuditFilter(), redaction="redacted"))
        )

    # The record really is in there — guards against an empty-PDF false pass.
    assert _squash("study.document_attached") in full
    assert _squash("analyst@example.org") in full
    assert _squash("SmithJ_consent_v2.pdf") in full

    # ...and identity is gone from the redacted variant.
    assert _squash("analyst@example.org") not in redacted
    assert _squash("SmithJ_consent_v2.pdf") not in redacted
    assert _squash("study.document_attached") in redacted  # still a usable record
