"""A flagged passage is still retrieved, and says on its face that it was flagged.

SME round two, item 2 (2026-09-14) asked for inconsistencies to be *called
out*, not for the policy to be hidden. So a chunk with an open or confirmed
conflict is retrieved exactly as before; what changes is one line inside the
KB fence naming the section and the date, and stating that the regulation
governs. A dismissed conflict renders nothing — the administrator has said it
is not one.
"""

from __future__ import annotations

from datetime import datetime

from db.models import KBChunk, KBDocument, KBPolicyConflict
from db.session import SessionLocal
from kb import retrieve as retrieve_module
from kb.index import IndexedChunk
from kb.retrieve import RetrievedChunk, render_kb_block, retrieve
from settings.models import KBSettings
from settings.store import SettingsGroup, set_group

WHEN = datetime(2026, 9, 14, 15, 30)


def _seed(dispositions: list[str]) -> tuple[str, str]:
    with SessionLocal() as s:
        doc = KBDocument(
            title="IRB SOP 7", kind="sop", filename="sop7.pdf", original_path="/tmp/x"
        )
        s.add(doc)
        s.flush()
        chunk = KBChunk(
            kb_document_id=doc.id,
            seq=0,
            heading="Expedited review",
            text="Expedited review is available for greater than minimal risk studies.",
            content_sha256="b" * 64,
            char_count=70,
        )
        s.add(chunk)
        s.flush()
        for i, disposition in enumerate(dispositions):
            s.add(
                KBPolicyConflict(
                    kb_chunk_id=chunk.id,
                    kb_document_id=doc.id,
                    section_id="45_CFR_46.110" if i == 0 else "45_CFR_46.111",
                    kind="permits_forbidden",
                    policy_quote="greater than minimal risk",
                    regulation_quote="no more than minimal risk",
                    rationale="r",
                    detected_at=WHEN,
                    corpus_version="test",
                    disposition=disposition,
                )
            )
        s.commit()
        return doc.id, chunk.id


def _chunk(chunk_id: str, doc_id: str, notices: tuple[str, ...] = ()) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk_id,
        kb_document_id=doc_id,
        content_sha256="b" * 64,
        score=0.9,
        heading="Expedited review",
        page=3,
        text="Expedited review is available for greater than minimal risk studies.",
        doc_title="IRB SOP 7",
        effective_date=None,
        conflict_notices=notices,
    )


# --- rendering -----------------------------------------------------------


def test_an_open_conflict_renders_a_notice_inside_the_block() -> None:
    block = render_kb_block(
        [
            _chunk(
                "c1",
                "d1",
                (
                    "This institutional passage was flagged on 2026-09-14 as "
                    "conflicting with 45 CFR § 46.110; the regulation governs.",
                ),
            )
        ]
    )
    assert "[KB-1] IRB SOP 7 — Expedited review (p. 3)" in block
    assert "greater than minimal risk studies." in block
    assert "NOTICE: This institutional passage was flagged on 2026-09-14" in block
    assert "45 CFR § 46.110; the regulation governs." in block
    # The passage itself is unchanged and still there — called out, not hidden.
    assert block.index("NOTICE:") > block.index("greater than minimal risk")


def test_no_notice_renders_nothing_extra() -> None:
    block = render_kb_block([_chunk("c1", "d1")])
    assert "NOTICE" not in block
    assert "flagged" not in block


# --- what retrieval attaches ------------------------------------------------


def _hit(monkeypatch, chunk_id: str, doc_id: str) -> None:
    set_group(
        SettingsGroup.KB,
        KBSettings(enabled=True, retrieval_enabled=True, stages_enabled=["review"]),
    )

    class _Ready:
        available = True
        reason = "Ready."

    indexed = IndexedChunk(
        chunk_id=chunk_id,
        kb_document_id=doc_id,
        content_sha256="b" * 64,
        heading="Expedited review",
        page=None,
        text="Expedited review is available for greater than minimal risk studies.",
        doc_title="IRB SOP 7",
        doc_kind="sop",
        effective_date=None,
    )

    class _OneHit:
        def search(self, *_a, **_k):
            return [(indexed, 0.9)]

    monkeypatch.setattr(retrieve_module, "embedding_capability", lambda: _Ready())
    monkeypatch.setattr(retrieve_module, "embed_texts", lambda _t: [[0.0, 1.0]])
    monkeypatch.setattr(retrieve_module, "get_index", lambda _s: _OneHit())


def test_open_and_confirmed_conflicts_are_carried_and_dismissed_are_not(
    monkeypatch,
) -> None:
    doc_id, chunk_id = _seed(["open", "dismissed"])
    _hit(monkeypatch, chunk_id, doc_id)
    with SessionLocal() as session:
        result = retrieve(session, query="expedited", stage="review")

    assert len(result.chunks) == 1, "the flagged passage is still retrieved"
    chunk = result.chunks[0]
    assert chunk.conflict_notices == (
        "This institutional passage was flagged on 2026-09-14 as conflicting "
        "with 45 CFR § 46.110; the regulation governs.",
    )
    block = render_kb_block(result.chunks)
    assert "46.110" in block
    assert "46.111" not in block, "the dismissed conflict must not render"


def test_a_confirmed_conflict_is_carried(monkeypatch) -> None:
    doc_id, chunk_id = _seed(["confirmed"])
    _hit(monkeypatch, chunk_id, doc_id)
    with SessionLocal() as session:
        result = retrieve(session, query="expedited", stage="review")
    assert len(result.chunks[0].conflict_notices) == 1


def test_a_dismissed_conflict_alone_renders_nothing(monkeypatch) -> None:
    doc_id, chunk_id = _seed(["dismissed"])
    _hit(monkeypatch, chunk_id, doc_id)
    with SessionLocal() as session:
        result = retrieve(session, query="expedited", stage="review")
    assert result.chunks[0].conflict_notices == ()
    assert "flagged" not in render_kb_block(result.chunks)


def test_the_audit_reference_is_unchanged_by_the_notice() -> None:
    """`kb_chunks_referenced` pins content, and a notice is not content."""
    ref = _chunk("c1", "d1", ("anything",)).as_reference()
    assert set(ref) == {"chunk_id", "kb_document_id", "content_sha256", "score"}
