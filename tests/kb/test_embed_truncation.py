"""Long passages must not blow up the embedder.

bge-small-en-v1.5 has a hard 512-token position limit. The batch builder padded
every sequence to the longest in the batch with no cap, so one dense chunk took
the whole run down inside ONNX Runtime:

    [ONNXRuntimeError] FAIL : Add node '/embeddings/Add_1'
    Attempting to broadcast an axis by a dimension other than 1. 512 by 545

This was not hypothetical or rare. ``chunking.DEFAULT_MAX_CHUNK_CHARS`` is 2000
characters — comfortably under 512 tokens for ordinary prose, and comfortably
over it for the dense, citation-heavy sentences an SOP is full of. Indexing the
Tulane policy manual (807 chunks) failed on exactly this.

Truncation rather than rejection: an over-long section still has to be
retrievable, and the first 512 tokens of a policy section carry its heading and
opening statement — the part a similarity query matches on. Dropping the chunk
would silently remove institutional content from retrieval, which is worse.
"""

from __future__ import annotations

from kb.embed import MAX_SEQUENCE_TOKENS, build_batch


class _Enc:
    """The shape ``tokenizers.Encoding`` presents to the batch builder."""

    def __init__(self, n: int) -> None:
        self.ids = list(range(1, n + 1))
        self.attention_mask = [1] * n


def test_the_model_limit_is_the_documented_512():
    assert MAX_SEQUENCE_TOKENS == 512


def test_a_batch_never_exceeds_the_model_limit():
    ids, mask = build_batch([_Enc(545)])
    assert ids.shape == (1, MAX_SEQUENCE_TOKENS)
    assert mask.shape == (1, MAX_SEQUENCE_TOKENS)


def test_an_over_long_sequence_keeps_its_first_tokens():
    """The head, not the tail — a section's heading and opening claim."""
    ids, _ = build_batch([_Enc(600)])
    assert ids[0][0] == 1
    assert ids[0][MAX_SEQUENCE_TOKENS - 1] == MAX_SEQUENCE_TOKENS


def test_short_sequences_are_padded_to_the_batch_not_to_the_limit():
    """Padding to 512 always would make every batch 512 wide for no reason."""
    ids, mask = build_batch([_Enc(3), _Enc(7)])
    assert ids.shape == (2, 7)
    assert mask[0].tolist() == [1, 1, 1, 0, 0, 0, 0]
    assert ids[0].tolist() == [1, 2, 3, 0, 0, 0, 0]


def test_a_mixed_batch_clamps_only_the_long_one():
    ids, mask = build_batch([_Enc(10), _Enc(900)])
    assert ids.shape == (2, MAX_SEQUENCE_TOKENS)
    assert mask[0].sum() == 10
    assert mask[1].sum() == MAX_SEQUENCE_TOKENS
