"""Institution knowledge base — this office's own SOPs and past decisions.

Put the boundary first, because everything else follows from it:

    ``corpus/`` is **keyed and deterministic**. ``institution_kb`` is
    **retrieved and probabilistic**. Different tables, different loaders,
    different prompt blocks, different UI treatment. They never mix.
    Retrieval never touches the regulatory corpus.

design.md lists "vector RAG over the regulatory corpus" under What Not to
Build, and that stands. The reason is not squeamishness about retrieval — it
is that a Stage 4 check must see exactly the sections
``check_to_section.yaml`` maps it to, every time, and ``llm_calls.
sections_referenced`` must be able to prove it. Similarity search breaks that
property. So similarity search is confined to content the institution wrote,
where the property does not apply.

Three consequences, all enforced in code rather than by discipline:

1. **No KB id can reach a citation slot.** ``Finding.citation_section_id``
   still resolves through ``corpus.loader``, and the check response schema
   gains no KB field. A retrieved chunk is recorded on
   ``llm_calls.kb_chunks_referenced`` and nowhere else. Hard constraint #1 is
   untouched — ``corpus.check_mapping.validate_mapping`` reads only
   ``check_to_section.yaml``, so a KB is provably invisible to it.

2. **Retrieval is deterministic per (check_id, review_type, KB state, model).**
   The query text is the check's own criterion, not the submission. Two
   submissions running the same check see the same institutional context,
   which is a large auditability win and is what makes the admin search
   preview honest rather than decorative.

3. **The prompt block says what it is not.** Retrieved text is fenced,
   labelled local practice, and explicitly forbidden as a citation or as
   evidence. The UI never renders it in the citation component. An analyst who
   confuses precedent for regulation once will do it again, and the letter goes
   out.
"""

from __future__ import annotations

from kb.chunking import chunk_sections
from kb.embed import EmbeddingUnavailable, embedding_capability, embed_texts
from kb.index import KBIndex, invalidate_index
from kb.retrieve import RetrievedChunk, render_kb_block, retrieve_for_check

__all__ = [
    "EmbeddingUnavailable",
    "KBIndex",
    "RetrievedChunk",
    "chunk_sections",
    "embed_texts",
    "embedding_capability",
    "invalidate_index",
    "render_kb_block",
    "retrieve_for_check",
]
