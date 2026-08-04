"""Brute-force similarity over the chunk table.

**This is the correct algorithm at this scale, not a compromise.** 10,000
chunks x 384 dims x float32 is 15 MB resident, and a ``(10000, 384) @ (384,)``
matmul is roughly 4 MFLOP — sub-millisecond. An institution knowledge base is
thousands of chunks, not millions.

The alternatives were both worse for concrete, verified reasons:

- ``sqlite-vec`` is not merely awkward, it is **impossible**: the CPython that
  PyInstaller freezes was built without
  ``--enable-loadable-sqlite-extensions``, so it can load no SQLite extension
  at all. Shipping it is a build-system change, not a dependency choice.
- ``pgvector`` would **fork the product**. SQLite is the shipping artifact (the
  signed desktop app), and the Postgres code path in ``audit/chain.py`` is
  annotated as never having executed. A pgvector-only KB means the flagship
  build has no knowledge base.

numpy is already resident inside the built ``.app`` (collected transitively via
spacy), so this adds no bundle weight and no codesigning surface. Note
``sklearn`` is explicitly excluded in the spec — use raw numpy, never
``sklearn.metrics.pairwise``.

The index is a module-level singleton invalidated on any KB write, following
the existing ``ingest.storage.reset_storage_backend`` /
``parsing.router._docling_importable.cache_clear`` pattern.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from db.models import KBChunk, KBDocument
from kb.embed import from_bytes

log = logging.getLogger(__name__)

#: Above this, a linear scan stops being obviously fine and someone should
#: revisit. Logged and audit-emitted rather than silently tolerated — the point
#: is to notice, not to pretend this scales forever.
INDEX_SIZE_WARNING_THRESHOLD = 50_000


@dataclass(frozen=True, slots=True)
class IndexedChunk:
    chunk_id: str
    kb_document_id: str
    content_sha256: str
    heading: str | None
    page: int | None
    text: str
    doc_title: str
    doc_kind: str
    effective_date: str | None


class KBIndex:
    """All embedded chunks of active documents, as one normalised matrix."""

    def __init__(self, chunks: list[IndexedChunk], matrix) -> None:
        self.chunks = chunks
        self._matrix = matrix

    def __len__(self) -> int:
        return len(self.chunks)

    @property
    def is_empty(self) -> bool:
        return not self.chunks

    def search(self, query_vector: list[float], *, top_k: int, min_score: float):
        """Return ``[(IndexedChunk, score), ...]`` above ``min_score``.

        Scores are cosine similarity. Both sides are L2-normalised, so the
        matmul IS the cosine — no division at query time.
        """
        if self.is_empty or top_k <= 0:
            return []
        import numpy as np

        q = np.asarray(query_vector, dtype=np.float32)
        norm = float(np.linalg.norm(q))
        if norm == 0.0:
            return []
        q = q / norm

        scores = self._matrix @ q
        # argpartition is O(n) where a full sort is O(n log n); at 50k chunks
        # that is the difference between "free" and "noticeable".
        k = min(top_k, len(self.chunks))
        top = np.argpartition(-scores, k - 1)[:k]
        top = top[np.argsort(-scores[top])]
        return [
            (self.chunks[i], float(scores[i]))
            for i in top
            if float(scores[i]) >= min_score
        ]


_index: KBIndex | None = None


def invalidate_index() -> None:
    """Drop the cached index. Call after ANY write to kb_documents/kb_chunks."""
    global _index
    _index = None


def build_index(session: Session) -> KBIndex:
    """Load every embedded chunk of every active document into one matrix."""
    import numpy as np

    rows = session.execute(
        select(KBChunk, KBDocument)
        .join(KBDocument, KBChunk.kb_document_id == KBDocument.id)
        .where(
            KBChunk.embedding.is_not(None),
            KBDocument.active.is_(True),
        )
        .order_by(KBChunk.kb_document_id, KBChunk.seq)
    ).all()

    chunks: list[IndexedChunk] = []
    vectors: list = []
    for chunk, document in rows:
        vec = from_bytes(chunk.embedding)
        if vec.size == 0:
            continue
        chunks.append(
            IndexedChunk(
                chunk_id=chunk.id,
                kb_document_id=chunk.kb_document_id,
                content_sha256=chunk.content_sha256,
                heading=chunk.heading,
                page=chunk.page,
                text=chunk.text,
                doc_title=document.title,
                doc_kind=document.kind,
                effective_date=(
                    document.effective_date.date().isoformat()
                    if document.effective_date
                    else None
                ),
            )
        )
        vectors.append(vec)

    if not vectors:
        return KBIndex([], np.zeros((0, 0), dtype=np.float32))

    matrix = np.vstack(vectors).astype(np.float32)
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    matrix = matrix / norms

    if len(chunks) > INDEX_SIZE_WARNING_THRESHOLD:
        log.warning(
            "kb.index_size_warning: %d chunks exceeds the %d linear-scan "
            "threshold; revisit the retrieval approach",
            len(chunks),
            INDEX_SIZE_WARNING_THRESHOLD,
        )
    return KBIndex(chunks, matrix)


def get_index(session: Session) -> KBIndex:
    """The process-wide index, built on first use after each invalidation."""
    global _index
    if _index is None:
        _index = build_index(session)
    return _index


__all__ = [
    "INDEX_SIZE_WARNING_THRESHOLD",
    "IndexedChunk",
    "KBIndex",
    "build_index",
    "get_index",
    "invalidate_index",
]
