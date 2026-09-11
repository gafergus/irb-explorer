"""A document too long for spaCy must be chunked, never dropped.

Observed 2026-09-10 on a real 1,118,934-character protocol
(NCT02363998_Prot_Prot_000.pdf): the de-identification pass raised
``[E088] Text of length 1118934 exceeds maximum of 1000000`` and the product
excluded the document from everything it reads. Excluding was the *safe*
response -- it did not fall back to un-redacted text -- but the review then
ran on a partial submission, and a review that silently loses the protocol is
not a review anybody should rely on.
"""

from __future__ import annotations

from deidentify import presidio_pass
from deidentify.presidio_pass import deidentify_text


def test_a_short_document_is_still_one_call() -> None:
    """Nothing changes for the ordinary case: one chunk, at offset zero."""
    assert presidio_pass._split_for_analysis("hello world", 100) == [(0, "hello world")]


def test_chunks_reassemble_into_exactly_the_original_text() -> None:
    """Offsets are only meaningful if nothing is lost or duplicated at a seam."""
    text = "Paragraph one is here.\n\nParagraph two is here.\n\nAnd three.\n\nFour."
    chunks = presidio_pass._split_for_analysis(text, 25)
    assert len(chunks) > 1
    assert "".join(chunk for _offset, chunk in chunks) == text
    assert [offset for offset, _chunk in chunks] == [0] + [
        sum(len(c) for _o, c in chunks[:i]) for i in range(1, len(chunks))
    ]


def test_a_split_prefers_a_paragraph_break() -> None:
    """Entities do not straddle a blank line, so a seam there cannot cut one
    in half -- which is the only way chunking could lose PHI."""
    text = "A" * 40 + "\n\n" + "B" * 40
    chunks = presidio_pass._split_for_analysis(text, 50)
    assert chunks[0][1] == "A" * 40 + "\n\n"
    assert chunks[1][1] == "B" * 40


def test_a_chunk_boundary_always_makes_progress() -> None:
    """A single unbroken run longer than the limit must not loop forever."""
    text = "x" * 500
    chunks = presidio_pass._split_for_analysis(text, 100)
    assert "".join(c for _o, c in chunks) == text
    assert all(chunk for _offset, chunk in chunks)


def test_phi_past_the_first_chunk_is_found_and_offset_correctly(monkeypatch) -> None:
    """The bug this fixes, in miniature: PHI beyond the limit must still be
    redacted, and its span must point at the position in the ORIGINAL text --
    the whole point of the offsets is that evidence maps back to source."""
    monkeypatch.setattr(presidio_pass, "DEID_CHUNK_CHARS", 120)
    filler = "This paragraph is about the study procedures.\n\n" * 4
    text = filler + "Please contact Margaret Hollingsworth about this study."

    result = deidentify_text(text)

    people = [s for s in result.spans if s.entity_type == "PERSON"]
    assert people, f"no PERSON found; got {[(s.entity_type, s.text) for s in result.spans]}"
    found = people[0]
    assert found.start > 120, "the entity under test must be past the first chunk"
    assert text[found.start : found.end] == found.text
    assert "Margaret" not in result.redacted_text
    assert "<REDACTED:PERSON>" in result.redacted_text


def test_a_document_over_spacys_hard_limit_does_not_raise() -> None:
    """The literal reported failure. spaCy refuses past 1,000,000 characters;
    chunking is what makes the size a non-event rather than a dropped file."""
    assert presidio_pass.DEID_CHUNK_CHARS < 1_000_000
    text = "The study doctor will review your records.\n\n" * 30_000
    assert len(text) > 1_000_000
    chunks = presidio_pass._split_for_analysis(text, presidio_pass.DEID_CHUNK_CHARS)
    assert all(len(chunk) <= presidio_pass.DEID_CHUNK_CHARS for _o, chunk in chunks)
