"""Two documents never share a file on disk, whatever they are called.

Found 2026-09-15 by walking the built bundle: six uploads of one PDF into one
submission, and the first two -- 40 ms apart -- parsed to garbage (every glyph
shifted by one: pdfminer's fallback font decoding, reading a file that was
being rewritten underneath it). Four parallel uploads made one parse fail
outright with "No /Root object". And the same cache-keyed review therefore ran
twice with two different texts, which is the determinism guarantee failing at
the layer below the one that promises it.

`write_original` stored at `originals/{submission_id}/{filename}` -- keyed on
the FILENAME. `parsed/` and `deidentified/` had always been keyed on the
document id. So two documents with the same name in one submission shared one
file, a concurrent upload overwrote it mid-parse, and -- worse, and silent --
uploading a different file under an already-used name replaced the earlier
document's bytes on disk while its row went on pointing at them. "The row and
the bytes both stay" did not hold for a same-named upload.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from llm_stub import seed_submission

from db.models import Document, DocumentKind, Submission
from db.session import SessionLocal
from ingest.upload import attach_document


@pytest.fixture(autouse=True)
def _one_submission():
    """Every upload in a test goes to ONE submission -- the bug is same-named
    files sharing a path within a submission."""
    global _SID
    _SID = seed_submission([])
    yield
    _SID = None


_SID: str | None = None


def _attach(name: str, data: bytes) -> Document:
    with SessionLocal() as s:
        sub = s.get(Submission, _SID)
        doc = attach_document(s, sub, kind=DocumentKind.PROTOCOL, filename=name, data=data)
        s.commit()
        s.refresh(doc)
        return doc


def test_two_same_named_uploads_land_in_two_files() -> None:
    a = _attach("protocol.pdf", b"first document")
    b = _attach("protocol.pdf", b"second document")
    assert a.original_path != b.original_path
    assert Path(a.original_path).read_bytes() == b"first document"
    assert Path(b.original_path).read_bytes() == b"second document"


def test_the_path_is_keyed_on_the_document_id_like_its_siblings() -> None:
    doc = _attach("consent.pdf", b"x")
    assert doc.id in doc.original_path, (
        "originals must be keyed on document id, as parsed/ and deidentified/ are"
    )


def test_the_filename_is_still_there_for_download() -> None:
    """Keyed on id does not mean losing the name: the download link and the
    audit trail both want it."""
    doc = _attach("Study Protocol v2.pdf", b"x")
    assert doc.original_path.endswith("Study Protocol v2.pdf")


def test_uploading_a_different_file_under_a_used_name_does_not_replace_the_first() -> None:
    """The silent one. Before, this overwrote the earlier document's bytes on
    disk while its row still pointed there."""
    a = _attach("icf.pdf", b"the real consent form")
    _attach("icf.pdf", b"a different file, same name")
    assert Path(a.original_path).read_bytes() == b"the real consent form"
