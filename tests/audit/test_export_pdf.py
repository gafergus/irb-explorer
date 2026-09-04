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
from conftest import ensure_submissions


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


def test_redacted_pdf_cover_block_drops_the_analyst_typed_filter_fields():
    """Third surface of the same leak: the PDF renders the manifest as a
    cover block, above rows whose user_id is pseudonymised."""
    ensure_submissions("sub-9")
    record_event(
        event_type="study.document_attached",
        submission_id="sub-9",
        user_id="carol@example.edu",
        payload={"filename": "SmithJ_consent.pdf", "kind": "consent"},
    )
    filt = AuditFilter(
        submission_id="sub-9",
        user="carol@example.edu",
        payload_contains="SmithJ_consent.pdf",
    )

    with SessionLocal() as s:
        redacted = _squash(_extract_text(render_pdf(s, filt, redaction="redacted")))
        full = _squash(_extract_text(render_pdf(s, filt, redaction="full")))

    assert _squash("carol@example.edu") not in redacted
    assert _squash("SmithJ_consent.pdf") not in redacted
    assert _squash("sub-9") in redacted  # scope still legible
    # Full keeps the query — it is part of the compliance evidence.
    assert _squash("carol@example.edu") in full


def test_pdf_cover_block_shows_the_filter_line_even_when_empty():
    """CSV and JSONL print `filter: {}` for an unfiltered export — CSV emits
    every manifest key unconditionally, and JSONL serialises the whole
    manifest dict. The PDF cover block used to drop any manifest value that
    was falsy, `filter: {}` included, so a reader comparing two formats of
    the same export would see the line in two of them and not the third.
    """
    record_event(event_type="study.created", payload={})
    with SessionLocal() as s:
        text = _squash(_extract_text(render_pdf(s, AuditFilter(), redaction="full")))
    assert _squash("filter: {}") in text


def test_payload_markup_does_not_crash_the_renderer():
    """reportlab's Paragraph parses a mini-XML dialect, and unescaped `<`
    raises. Reachable from ordinary data: parse.failed / deid.failed store
    `str(exc)[:500]` from a broad except around raw document parsing, and
    parser exceptions routinely contain `<`."""
    record_event(event_type="parse.failed", payload={"error": "R&D <tag"})
    record_event(event_type="deid.failed", payload={"error": "<b>bold</b> and <i>x"})
    with SessionLocal() as s:
        out = render_pdf(s, AuditFilter(), redaction="full")
    assert out.startswith(b"%PDF-")


def test_filter_markup_does_not_crash_the_renderer():
    """The cover block interpolates analyst-typed filter text, so a
    `payload_contains` containing `<` would kill the PDF whatever is stored."""
    record_event(event_type="llm.call", payload={"note": "ok"})
    with SessionLocal() as s:
        out = render_pdf(
            s, AuditFilter(payload_contains="<unclosed"), redaction="full"
        )
    assert out.startswith(b"%PDF-")


def test_markup_in_a_payload_prints_literally():
    """The crash is only half of it. Where Paragraph does NOT raise, `<b>x</b>`
    renders as bold instead of printing — a compliance chronology silently
    reformatting its own evidence is wrong even when it succeeds."""
    record_event(event_type="llm.call", payload={"note": "<b>literal</b>"})
    with SessionLocal() as s:
        text = _squash(_extract_text(render_pdf(s, AuditFilter(), redaction="full")))
    assert _squash("<b>literal</b>") in text


def test_the_pdf_names_the_actor_and_not_only_their_uuid():
    """The formatted chronology is what an auditor is handed, and a uuid
    names nobody.

    CSV and JSONL have carried `user_name` (migration 0031's attribution
    snapshot) since it existed; the PDF's User column printed `user_id`
    alone, so the one format built for a human to read was the one that
    dropped the attribution — and it is also the format most likely to be
    read after the account is gone, when the uuid can no longer be looked up.

    Mutation: restore `_para(row.get("user_id") or "—", ...)` in `render_pdf`.
    The first assertion fails.
    """
    from attribution import display_name_of
    from db.models import User

    with SessionLocal() as s:
        actor = User(
            subject_id="idp:pat",
            email="pat@example.edu",
            display_name="Pat Nakamura",
            institution="Test University",
        )
        s.add(actor)
        s.commit()
        actor_id = actor.id
        assert display_name_of(actor) == "Pat Nakamura"

    record_event(
        event_type="study.closed",
        user_id="pat@example.edu",
        user_id_fk=actor_id,
        payload={"reason": "complete"},
    )

    with SessionLocal() as s:
        full = _squash(_extract_text(render_pdf(s, AuditFilter(), redaction="full")))
        redacted = _squash(
            _extract_text(render_pdf(s, AuditFilter(), redaction="redacted"))
        )

    assert _squash("Pat Nakamura") in full
    assert _squash("pat@example.edu") in full
    # The name identifies a person more directly than the uuid does, so
    # redaction pseudonymises it like the other identity columns. Mutation:
    # drop `user_name` from `redact._IDENTITY_COLUMNS` — the redacted PDF
    # would then print every actor it was pseudonymising.
    assert _squash("Pat Nakamura") not in redacted
    assert _squash("pat@example.edu") not in redacted
    assert _squash("study.closed") in redacted
