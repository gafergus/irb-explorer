"""Embedding a document must not hand the whole thing to ONNX at once.

``embed_kb_document`` calls ``embed_texts`` with every pending chunk of a
document. For Tulane's HRPP manual that is 807 chunks, and a single ONNX
forward pass over 807 x 512 tokens materialises every layer's activations for
the whole batch simultaneously. Measured: **15.7 GB resident and climbing** on
one document before it was killed.

Batching is not a performance nicety here — unbatched, a real policy manual
cannot be indexed at all on a normal machine. The vectors are identical either
way; only the peak memory differs.
"""

from __future__ import annotations

import pytest

import kb.embed as embed_mod
from kb.embed import EMBED_BATCH_SIZE, embed_texts


class _RecordingEmbedder:
    """Stands in for the ONNX session; records the batch sizes it was given."""

    def __init__(self) -> None:
        self.batches: list[int] = []

    def embed(self, texts: list[str]) -> list[list[float]]:
        self.batches.append(len(texts))
        return [[float(len(t))] * 4 for t in texts]


@pytest.fixture
def recorder(monkeypatch: pytest.MonkeyPatch) -> _RecordingEmbedder:
    rec = _RecordingEmbedder()
    monkeypatch.setattr(embed_mod, "_embedder", rec)
    return rec


def test_a_large_document_is_embedded_in_batches(recorder: _RecordingEmbedder):
    embed_texts([f"chunk {i}" for i in range(807)])
    assert max(recorder.batches) <= EMBED_BATCH_SIZE
    assert len(recorder.batches) > 1


def test_every_input_still_gets_exactly_one_vector(recorder: _RecordingEmbedder):
    out = embed_texts([f"chunk {i}" for i in range(100)])
    assert len(out) == 100


def test_order_is_preserved_across_batch_boundaries(recorder: _RecordingEmbedder):
    """Vectors are zipped back onto chunks by position — order is load-bearing."""
    texts = ["a", "bb", "ccc"] * 40
    out = embed_texts(texts)
    assert [v[0] for v in out] == [float(len(t)) for t in texts]


def test_a_small_batch_is_still_one_call(recorder: _RecordingEmbedder):
    embed_texts(["one", "two"])
    assert recorder.batches == [2]


def test_empty_input_calls_nothing(recorder: _RecordingEmbedder):
    assert embed_texts([]) == []
    assert recorder.batches == []
