"""Chunking, the numpy index, and retrieval determinism."""

from __future__ import annotations

import numpy as np
import pytest

from db.models import KBChunk, KBDocument
from db.session import SessionLocal
from kb.chunking import (
    DEFAULT_MAX_CHUNK_CHARS,
    SourceSection,
    chunk_sections,
)
from kb.embed import from_bytes, to_bytes
from kb.index import IndexedChunk, KBIndex, build_index, get_index, invalidate_index
from kb.retrieve import build_query, render_kb_block


# --- chunking ---------------------------------------------------------------


def test_section_is_the_chunk() -> None:
    sections = [
        SourceSection(heading="Scope", text="A" * 500),
        SourceSection(heading="Procedure", text="B" * 500),
    ]
    chunks = chunk_sections(sections)
    assert len(chunks) == 2
    assert chunks[0].heading == "Scope"
    assert chunks[1].heading == "Procedure"
    assert [c.seq for c in chunks] == [0, 1]


def test_heading_is_prefixed_into_the_text() -> None:
    """The heading is real context for the embedding, not just metadata.

    "Expedited review — continuing review" means something the body alone may
    not.
    """
    chunks = chunk_sections([SourceSection(heading="Expedited review", text="X" * 400)])
    assert chunks[0].text.startswith("Expedited review\n\n")


def test_oversize_section_splits_at_paragraph_boundaries() -> None:
    body = "\n\n".join(["para " + "y" * 900 for _ in range(4)])
    chunks = chunk_sections([SourceSection(heading="Long", text=body)])
    assert len(chunks) > 1
    for chunk in chunks:
        assert chunk.char_count <= DEFAULT_MAX_CHUNK_CHARS + len("Long\n\n")


def test_undersize_section_merges_forward() -> None:
    sections = [
        SourceSection(heading="Tiny", text="short"),
        SourceSection(heading="Real", text="Z" * 500),
    ]
    chunks = chunk_sections(sections)
    assert len(chunks) == 1
    assert "short" in chunks[0].text
    assert "Z" * 100 in chunks[0].text


def test_trailing_undersize_section_is_kept_not_dropped() -> None:
    """Nothing silently loses content."""
    sections = [
        SourceSection(heading="Real", text="Z" * 500),
        SourceSection(heading="Tiny", text="a stray closing note"),
    ]
    chunks = chunk_sections(sections)
    assert any("stray closing note" in c.text for c in chunks)


def test_empty_sections_are_skipped() -> None:
    chunks = chunk_sections(
        [SourceSection(heading="Blank", text="   "), SourceSection(heading="", text="")]
    )
    assert chunks == []


def test_chunk_hash_is_content_addressed() -> None:
    a = chunk_sections([SourceSection(heading="H", text="X" * 400)])[0]
    b = chunk_sections([SourceSection(heading="H", text="X" * 400)])[0]
    c = chunk_sections([SourceSection(heading="H", text="Y" * 400)])[0]
    assert a.content_sha256 == b.content_sha256
    assert a.content_sha256 != c.content_sha256
    assert len(a.content_sha256) == 64


def test_page_rides_every_derived_chunk() -> None:
    body = "\n\n".join(["p" + "q" * 900 for _ in range(3)])
    chunks = chunk_sections([SourceSection(heading="H", text=body, page=7)])
    assert len(chunks) > 1
    assert all(c.page == 7 for c in chunks)


# --- vector round-trip ------------------------------------------------------


def test_vector_round_trips_through_bytes() -> None:
    vector = [0.1, -0.25, 0.5, 0.0]
    restored = from_bytes(to_bytes(vector))
    assert restored.dtype == np.float32
    assert np.allclose(restored, np.array(vector, dtype=np.float32))


def test_float32_storage_is_compact() -> None:
    """4 bytes per dim, not a JSON array — 4-6x smaller and no parse per build."""
    assert len(to_bytes([0.0] * 384)) == 384 * 4


# --- the index --------------------------------------------------------------


def _index_of(vectors: list[list[float]]) -> KBIndex:
    chunks = [
        IndexedChunk(
            chunk_id=f"c{i}",
            kb_document_id="d",
            content_sha256="h" * 64,
            heading=f"H{i}",
            page=None,
            text=f"text {i}",
            doc_title="Doc",
            doc_kind="sop",
            effective_date=None,
        )
        for i in range(len(vectors))
    ]
    if not vectors:
        # Matches what build_index returns for an empty KB.
        return KBIndex([], np.zeros((0, 0), dtype=np.float32))
    matrix = np.asarray(vectors, dtype=np.float32)
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return KBIndex(chunks, matrix / norms)


def test_search_returns_the_nearest_chunk_first() -> None:
    index = _index_of([[1.0, 0.0], [0.0, 1.0], [0.7, 0.7]])
    hits = index.search([1.0, 0.0], top_k=3, min_score=0.0)
    assert hits[0][0].chunk_id == "c0"
    assert hits[0][1] == pytest.approx(1.0, abs=1e-5)


def test_min_score_filters_weak_matches() -> None:
    index = _index_of([[1.0, 0.0], [0.0, 1.0]])
    hits = index.search([1.0, 0.0], top_k=2, min_score=0.5)
    assert [h[0].chunk_id for h in hits] == ["c0"]


def test_top_k_bounds_the_result() -> None:
    index = _index_of([[1.0, 0.0], [0.9, 0.1], [0.8, 0.2]])
    assert len(index.search([1.0, 0.0], top_k=2, min_score=0.0)) == 2


def test_empty_index_returns_nothing() -> None:
    assert _index_of([]).search([1.0, 0.0], top_k=5, min_score=0.0) == []
    assert _index_of([]).is_empty


def test_zero_query_vector_returns_nothing_rather_than_dividing_by_zero() -> None:
    index = _index_of([[1.0, 0.0]])
    assert index.search([0.0, 0.0], top_k=1, min_score=0.0) == []


def test_index_only_loads_embedded_chunks_of_active_documents() -> None:
    with SessionLocal() as s:
        active = KBDocument(
            title="Active SOP", kind="sop", filename="a.pdf", original_path="x"
        )
        retired = KBDocument(
            title="Retired SOP",
            kind="sop",
            filename="b.pdf",
            original_path="y",
            active=False,
        )
        s.add_all([active, retired])
        s.flush()
        s.add_all(
            [
                KBChunk(
                    kb_document_id=active.id, seq=0, text="indexed",
                    content_sha256="a" * 64, char_count=7,
                    embedding=to_bytes([1.0, 0.0]), embedding_dim=2,
                ),
                KBChunk(  # active but not yet embedded
                    kb_document_id=active.id, seq=1, text="pending",
                    content_sha256="b" * 64, char_count=7,
                ),
                KBChunk(  # embedded but its document is retired
                    kb_document_id=retired.id, seq=0, text="retired",
                    content_sha256="c" * 64, char_count=7,
                    embedding=to_bytes([1.0, 0.0]), embedding_dim=2,
                ),
            ]
        )
        s.commit()
        index = build_index(s)
    assert len(index) == 1
    assert index.chunks[0].text == "indexed"


def test_index_is_cached_and_invalidated() -> None:
    with SessionLocal() as s:
        first = get_index(s)
        assert get_index(s) is first
        invalidate_index()
        assert get_index(s) is not first


# --- retrieval determinism ---------------------------------------------------


def test_query_is_built_from_the_criterion_not_the_submission() -> None:
    """This is what makes retrieval reproducible across submissions."""
    query = build_query(
        criterion="Risks to subjects are minimized.",
        where_to_look="Protocol procedures section.",
        review_type="convened_other",
    )
    assert "Risks to subjects are minimized." in query
    assert "Protocol procedures section." in query
    assert "convened_other" in query


def test_same_check_and_pathway_produce_an_identical_query() -> None:
    args = dict(
        criterion="Risks are minimized.",
        where_to_look="Procedures.",
        review_type="exempt",
    )
    assert build_query(**args) == build_query(**args)


def test_review_type_changes_the_query() -> None:
    a = build_query(criterion="C", where_to_look="W", review_type="exempt")
    b = build_query(criterion="C", where_to_look="W", review_type="convened_drug")
    assert a != b


# --- the rendered block ------------------------------------------------------


def test_rendered_block_shows_provenance_for_each_chunk() -> None:
    from kb.retrieve import RetrievedChunk

    block = render_kb_block(
        [
            RetrievedChunk(
                chunk_id="c1",
                kb_document_id="d1",
                content_sha256="h" * 64,
                score=0.81,
                heading="Continuing review",
                page=4,
                text="This office requires...",
                doc_title="IRB SOP 14",
                effective_date="2025-01-01",
            )
        ]
    )
    assert "[KB-1]" in block
    assert "IRB SOP 14" in block
    assert "Continuing review" in block
    assert "p. 4" in block
    assert "effective 2025-01-01" in block


def test_rendered_block_is_empty_for_no_hits() -> None:
    assert render_kb_block([]) == ""


def test_reference_shape_pins_the_content_hash() -> None:
    """What makes the audit claim survive a superseded document."""
    from kb.retrieve import RetrievedChunk

    ref = RetrievedChunk(
        chunk_id="c1",
        kb_document_id="d1",
        content_sha256="h" * 64,
        score=0.8123456,
        heading=None,
        page=None,
        text="t",
        doc_title="Doc",
        effective_date=None,
    ).as_reference()
    assert set(ref) == {"chunk_id", "kb_document_id", "content_sha256", "score"}
    assert ref["content_sha256"] == "h" * 64
    assert ref["score"] == 0.8123
    # No prose in the audit reference — the text stays in kb_chunks.
    assert "text" not in ref
