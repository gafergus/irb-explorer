"""Text embedding for knowledge-base retrieval.

**Local by default, and remote deliberately unimplemented.**

The model is ``bge-small-en-v1.5`` (384-dim) running on ONNX Runtime, shipped
as an ML pack. ``onnxruntime`` and ``tokenizers`` both publish macOS wheels for
arm64 and x86_64 and pull no torch; sentence-transformers would drag in ~800 MB
of torch that ``IRB Explorer.spec`` excludes on purpose, and would be
arm64-only.

A remote embedding API through the existing gateway was considered and
declined. For: no pack, no bundle weight, a better model, and the gateway would
audit-log it. Against, decisively: the text is institutional precedent whose
"de-identified" status means "scrubbed by a pipeline we ourselves ship with a
``needs_human_review`` state" — not "safe to transmit". Embedding the KB
bulk-transmits the entire precedent library in one operation, unlike
per-submission calls that at least map to a workflow step an analyst
initiated. The design partner is a psychiatric institute. The ``Embedder``
protocol below keeps the seam open without shipping the behaviour.

**When no pack is installed, nothing degrades — it is simply absent.**
Documents still ingest, chunks still store, ``embedding`` stays NULL, and
retrieval returns no results so the prompt gets no KB block at all. Never a
partial or lower-quality block: "some institutional context" is a worse input
than none, because the model cannot tell which it received.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from mlpacks.catalog import get_spec, platform_matches
from mlpacks.models import PackSpec
from mlpacks.paths import complete_marker, pack_dir

log = logging.getLogger(__name__)

#: Pack id in ``corpus/ml_packs.yaml``.
#:
#: OPEN — LINUX HAS NO EMBEDDING PACK. The catalog publishes darwin-arm64 and
#: darwin-x86_64 only, so on the Docker deployment ``embedding_capability()``
#: always returns "does not support this platform" and the knowledge base can
#: never become searchable there. Documents still ingest and chunk; retrieval
#: simply returns nothing, which is the designed no-pack behaviour rather than a
#: crash. But the server deployment is the multi-user one, so this is the
#: install that most needs the KB. Surfaced by CI running on Linux for the first
#: time (2026-08-05). Publishing a linux-x86_64 entry is the fix; onnxruntime
#: and tokenizers both ship manylinux wheels, so nothing blocks it but the
#: build-and-checksum step.
EMBED_PACK_ID = "embed-bge-small"

#: Path INSIDE the pack to the ONNX model directory. Always an explicit local
#: path — a bare model name would attempt a network fetch, and this must never
#: touch the network.
MODEL_RELPATH = "models/bge-small-en-v1.5"

EMBEDDING_MODEL_NAME = "bge-small-en-v1.5"
EMBEDDING_DIM = 384


class EmbeddingUnavailable(RuntimeError):
    """No embedding backend is installed or usable."""


class Embedder(Protocol):
    """The seam a remote backend would implement. Local pack is the only impl."""

    def embed(self, texts: list[str]) -> list[list[float]]: ...


@dataclass(frozen=True, slots=True)
class Capability:
    available: bool
    reason: str
    model: str | None = None
    dim: int | None = None


def _spec() -> PackSpec | None:
    try:
        return get_spec(EMBED_PACK_ID)
    except (KeyError, LookupError):
        return None


def _model_dir(spec: PackSpec) -> Path:
    return pack_dir(spec) / MODEL_RELPATH


def embedding_capability() -> Capability:
    """Whether embeddings can be produced right now, and why not when they cannot.

    The admin UI reads this rather than guessing, so "N chunks awaiting
    embedding" and the reindex button cannot disagree with the server.
    """
    spec = _spec()
    if spec is None:
        return Capability(
            False, "No embedding pack is published for this platform."
        )
    if not platform_matches(spec):
        return Capability(
            False, "The embedding pack does not support this platform."
        )
    if not complete_marker(spec).exists():
        return Capability(
            False,
            "Embedding model is not installed. Install it from "
            "Admin → Components. Documents can still be uploaded; they will be "
            "indexed once it is available.",
        )
    if not _model_dir(spec).exists():
        return Capability(
            False,
            "The installed embedding pack is missing its model files. "
            "Reinstall it from Admin → Components.",
        )
    return Capability(
        True, "Ready.", model=EMBEDDING_MODEL_NAME, dim=EMBEDDING_DIM
    )


#: bge-small-en-v1.5 is a BERT-family model with 512 learned position
#: embeddings. Feeding it a longer sequence does not degrade gracefully — it
#: fails inside ONNX Runtime with a broadcast error naming the two lengths
#: ("512 by 545"), which says nothing about which document caused it.
#:
#: `chunking.DEFAULT_MAX_CHUNK_CHARS` is 2000 characters. That is under the
#: limit for ordinary prose and over it for the dense, citation-heavy writing
#: an SOP is made of, so this is a routine input rather than an edge case.
MAX_SEQUENCE_TOKENS = 512

#: Sequences per ONNX forward pass.
#:
#: ``embed_kb_document`` hands ``embed_texts`` every pending chunk of a
#: document at once. Unbatched that is one forward pass over the whole
#: document, and ONNX Runtime materialises every layer's activations for the
#: entire batch at the same time. Measured on Tulane's 807-chunk HRPP manual:
#: **15.7 GB resident and still climbing** before the run was killed.
#:
#: 32 keeps peak memory in the low hundreds of MB with no measurable throughput
#: cost at this model size. The vectors are identical either way — only the
#: peak differs, and unbatched a real policy manual cannot be indexed at all on
#: a normal machine.
EMBED_BATCH_SIZE = 32


def build_batch(encodings: list) -> tuple:
    """Pad a batch of tokenizer encodings into (input_ids, attention_mask).

    Padded to the longest sequence *in the batch*, then clamped to
    :data:`MAX_SEQUENCE_TOKENS`. Padding every batch to 512 regardless would
    make short batches several times more expensive for no benefit.

    Over-long sequences keep their FIRST tokens. For a policy section that is
    the heading and opening statement — the part a similarity query matches on.
    Dropping the chunk instead would silently remove institutional content from
    retrieval, which is a worse failure than a truncated vector.

    Separated from the embedder so it is testable without the ML pack
    installed, which is what let this ship broken.
    """
    import numpy as np

    width = min(max(len(e.ids) for e in encodings), MAX_SEQUENCE_TOKENS)
    ids = np.zeros((len(encodings), width), dtype=np.int64)
    mask = np.zeros((len(encodings), width), dtype=np.int64)
    for i, enc in enumerate(encodings):
        n = min(len(enc.ids), width)
        ids[i, :n] = enc.ids[:n]
        mask[i, :n] = enc.attention_mask[:n]
    return ids, mask


class _OnnxEmbedder:
    """bge-small-en-v1.5 over ONNX Runtime, loaded from the installed pack."""

    def __init__(self, model_dir: Path) -> None:
        try:
            import onnxruntime  # type: ignore[import-not-found]
            from tokenizers import Tokenizer  # type: ignore[import-not-found]
        except ImportError as exc:  # pragma: no cover - requires the pack
            raise EmbeddingUnavailable(
                "The embedding pack is installed but not importable. Restart "
                "the application so it is activated on sys.path."
            ) from exc
        self._tokenizer = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
        # Belt: the tokenizer stops emitting ids past the model's limit.
        # `build_batch` is the braces — a tokenizer.json without a truncation
        # section would otherwise hand back a 545-token encoding and take the
        # whole run down inside ONNX Runtime.
        self._tokenizer.enable_truncation(max_length=MAX_SEQUENCE_TOKENS)
        self._session = onnxruntime.InferenceSession(
            str(model_dir / "model.onnx"), providers=["CPUExecutionProvider"]
        )

    def embed(self, texts: list[str]) -> list[list[float]]:  # pragma: no cover
        import numpy as np

        encodings = [self._tokenizer.encode(t) for t in texts]
        ids, mask = build_batch(encodings)
        outputs = self._session.run(
            None,
            {
                "input_ids": ids,
                "attention_mask": mask,
                "token_type_ids": np.zeros_like(ids),
            },
        )
        # bge uses the CLS token, then L2-normalises.
        cls = outputs[0][:, 0]
        norms = np.linalg.norm(cls, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        return (cls / norms).astype("float32").tolist()


_embedder: Embedder | None = None


def get_embedder() -> Embedder:
    """Return the process-wide embedder, loading the model on first use."""
    global _embedder
    if _embedder is not None:
        return _embedder
    cap = embedding_capability()
    if not cap.available:
        raise EmbeddingUnavailable(cap.reason)
    spec = _spec()
    assert spec is not None
    _embedder = _OnnxEmbedder(_model_dir(spec))
    return _embedder


def reset_embedder() -> None:
    """Drop the cached model. Called after a pack install/uninstall."""
    global _embedder
    _embedder = None


def embed_texts(texts: list[str]) -> list[list[float]]:
    """Embed texts in memory-bounded batches, preserving input order.

    Order is load-bearing: ``kb.ingest.embed_kb_document`` zips the returned
    vectors back onto its chunk rows by position.

    Raises :class:`EmbeddingUnavailable` with no pack.
    """
    if not texts:
        return []
    embedder = get_embedder()
    out: list[list[float]] = []
    for start in range(0, len(texts), EMBED_BATCH_SIZE):
        out.extend(embedder.embed(texts[start : start + EMBED_BATCH_SIZE]))
    return out


def to_bytes(vector: list[float]) -> bytes:
    """float32 bytes for the ``kb_chunks.embedding`` column."""
    import numpy as np

    return np.asarray(vector, dtype=np.float32).tobytes()


def from_bytes(blob: bytes):
    """Read a stored vector back as a 1-D float32 numpy array."""
    import numpy as np

    return np.frombuffer(blob, dtype=np.float32)


__all__ = [
    "EMBEDDING_DIM",
    "EMBEDDING_MODEL_NAME",
    "EMBED_BATCH_SIZE",
    "MAX_SEQUENCE_TOKENS",
    "build_batch",
    "EMBED_PACK_ID",
    "Capability",
    "Embedder",
    "EmbeddingUnavailable",
    "embed_texts",
    "embedding_capability",
    "from_bytes",
    "get_embedder",
    "reset_embedder",
    "to_bytes",
]
