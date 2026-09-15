"""Retrieval for a Stage 4 check, and the prompt block it produces.

**The query is the check's own criterion, not the submission.**

That choice is the whole design. Embedding the submission would answer the
wrong question ("what in our SOPs resembles this protocol?") at up to 400k
characters of cost, and would make retrieval vary per submission — so "what the
model saw" would be unreproducible and the admin search preview would be a
fiction.

Querying by criterion instead makes retrieval **deterministic per
(check_id, review_type, KB state, embedding model)**. The same check on two
submissions sees the same institutional context. That is a large auditability
win, and it is what lets an admin type a question into the KB search box and
see verbatim what a check would actually be given.

The block this module renders is the other half of the contract. It says, in
the prompt, what the content is *not*: not regulation, not evidence, not a
citation, and subordinate to the REGULATIONS block. Those sentences are the
mechanism by which institutional practice cannot be mistaken for federal law —
not politeness.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from db.models import ConflictDisposition, KBPolicyConflict
from kb.embed import EmbeddingUnavailable, embed_texts, embedding_capability
from kb.index import IndexedChunk, get_index
from settings.models import KBSettings
from settings.store import SettingsGroup, get_group

log = logging.getLogger(__name__)

#: Stages where institutional practice may inform a judgement.
#:
#: CHANGED 2026-08-15 — SME ask 6.1 (KB1). Engineering had made a restrictive
#: choice and asked for it to be ratified rather than assumed: institutional
#: documents were REFUSED at the jurisdictional gates and at triage, in code
#: rather than in a setting, on the reasoning that "is this activity research
#: under § 46.102(l)?" is a federal-definition question and injecting local
#: precedent there is how an institution's habit becomes a regulatory
#: conclusion.
#:
#: The SME answered all three sub-questions with one line: "The system should
#: be as deeply familiar with local context as possible." So the refusal is
#: lifted and every stage is retrievable.
#:
#: What did NOT change, and must not: local practice can still never be cited
#: as regulation. That is enforced structurally — the ``_KB_FENCE`` preamble in
#: ``llm/prompts/check_shared.py`` says so in the prompt, findings carry a
#: ``citation_section_id`` that resolves against the corpus loader or the
#: letter refuses to render, and ``tests/kb/`` pins both. Widening WHERE local
#: context is visible does not widen what it is allowed to be.
RETRIEVABLE_STAGES: frozenset[str] = frozenset(
    {"jurisdictional", "triage", "review", "determination"}
)

#: Empty since 2026-08-15 (see above). Kept as a live enforcement point rather
#: than deleted: ``retrieval_enabled_for`` still consults it, so restoring a
#: refusal for some future stage is a one-line change to this set and not a
#: re-derivation of the control.
FORBIDDEN_STAGES: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class RetrievedChunk:
    """One retrieved passage plus what the audit row needs to pin it."""

    chunk_id: str
    kb_document_id: str
    content_sha256: str
    score: float
    heading: str | None
    page: int | None
    text: str
    doc_title: str
    effective_date: str | None
    #: One line per open or confirmed regulation conflict on this passage
    #: (SME round two, item 2, 2026-09-14). Rendered inside the KB fence so
    #: the model reads the passage AND that it was flagged; never part of
    #: ``as_reference``, because a notice is not content.
    conflict_notices: tuple[str, ...] = ()

    def as_reference(self) -> dict:
        """The shape stored in ``llm_calls.kb_chunks_referenced``.

        Content-hashed on purpose: a reviewer can prove what the model saw even
        after the source document is superseded or deleted.
        """
        return {
            "chunk_id": self.chunk_id,
            "kb_document_id": self.kb_document_id,
            "content_sha256": self.content_sha256,
            "score": round(self.score, 4),
        }


def _to_retrieved(
    chunk: IndexedChunk, score: float, notices: tuple[str, ...] = ()
) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk.chunk_id,
        kb_document_id=chunk.kb_document_id,
        content_sha256=chunk.content_sha256,
        score=score,
        heading=chunk.heading,
        page=chunk.page,
        text=chunk.text,
        doc_title=chunk.doc_title,
        effective_date=chunk.effective_date,
        conflict_notices=notices,
    )


#: Dispositions whose conflict is still called out in retrieval. ``dismissed``
#: is deliberately absent: an administrator has said it is not a conflict.
_NOTICED_DISPOSITIONS: frozenset[str] = frozenset(
    {ConflictDisposition.OPEN.value, ConflictDisposition.CONFIRMED.value}
)


_CFR_ID_RE = re.compile(r"^(45|21)_CFR_(\d+(?:\.\d+)?)$")


def _section_for_notice(section_id: str) -> str:
    """``45_CFR_46.110`` → ``45 CFR § 46.110``, by string shape alone.

    Deliberately NOT ``corpus.loader.citation_label``: retrieval must never
    reach into the regulatory corpus (``tests/kb/test_boundary.py`` pins it).
    The id was resolved through the loader when the conflict was written, so
    formatting it here is a rendering of a validated key, not a lookup.
    """
    match = _CFR_ID_RE.match(section_id)
    if match:
        return f"{match.group(1)} CFR § {match.group(2)}"
    if section_id.startswith("OHRP_GUIDANCE_"):
        return f"OHRP guidance ({section_id.removeprefix('OHRP_GUIDANCE_')})"
    return section_id


def conflict_notice(section_id: str, detected_at: datetime) -> str:
    """The one sentence a flagged passage carries into the prompt."""
    return (
        f"This institutional passage was flagged on {detected_at.date().isoformat()} "
        f"as conflicting with {_section_for_notice(section_id)}; the regulation "
        "governs."
    )


def _notices_for(session: Session, chunk_ids: list[str]) -> dict[str, tuple[str, ...]]:
    """Open and confirmed conflicts per chunk, as rendered notice lines."""
    if not chunk_ids:
        return {}
    rows = session.scalars(
        select(KBPolicyConflict)
        .where(
            KBPolicyConflict.kb_chunk_id.in_(chunk_ids),
            KBPolicyConflict.disposition.in_(_NOTICED_DISPOSITIONS),
        )
        .order_by(KBPolicyConflict.detected_at, KBPolicyConflict.section_id)
    ).all()
    out: dict[str, list[str]] = {}
    for row in rows:
        out.setdefault(row.kb_chunk_id, []).append(
            conflict_notice(row.section_id, row.detected_at)
        )
    return {k: tuple(v) for k, v in out.items()}


def build_query(*, criterion: str, where_to_look: str, review_type: str | None) -> str:
    """The retrieval query for a check.

    Criterion + where-to-look + pathway. Deliberately excludes the submission:
    see the module docstring.
    """
    parts = [criterion.strip(), where_to_look.strip()]
    if review_type:
        parts.append(f"Review pathway: {review_type}")
    return "\n\n".join(p for p in parts if p)


def retrieval_enabled_for(stage: str) -> bool:
    """Whether retrieval may run for a stage, per settings AND the hard rule."""
    if stage in FORBIDDEN_STAGES:
        return False
    settings = cast(KBSettings, get_group(SettingsGroup.KB))
    if not (settings.enabled and settings.retrieval_enabled):
        return False
    return stage in set(settings.stages_enabled) & RETRIEVABLE_STAGES


class RetrievalOutcome(StrEnum):
    """Why retrieval returned what it did.

    Four ways to get no chunks, and they are not the same fact. `NO_MATCHES`
    is a working knowledge base with nothing relevant to say -- an ordinary
    result. `UNAVAILABLE` is a misconfiguration: the knowledge base could not
    run, and somebody has to go and fix it. Until these were distinguished
    both looked identical downstream -- no block in the prompt, no log line,
    `kb_chunks_referenced` NULL -- and the difference had to be guessed.
    """

    HITS = "hits"
    DISABLED = "disabled"
    UNAVAILABLE = "unavailable"
    NO_MATCHES = "no_matches"


@dataclass(frozen=True, slots=True)
class Retrieval:
    """What retrieval produced, and why.

    `chunks` stays the whole of what reaches the prompt; the rest is for the
    record. `render_kb_block` still takes a plain list, so nothing about the
    model's input changes here.
    """

    chunks: list[RetrievedChunk] = field(default_factory=list)
    outcome: RetrievalOutcome = RetrievalOutcome.NO_MATCHES
    detail: str = ""


def retrieve(
    session: Session,
    *,
    query: str,
    stage: str,
) -> Retrieval:
    """Retrieve institutional context for a query, or nothing at all.

    Returns no chunks — never a partial or degraded result — when retrieval is
    disabled for the stage, when no embedding pack is usable, or when nothing
    clears ``min_score``. The caller then injects no block, which is the right
    behaviour: "some institutional context" is a worse input than none,
    because the model cannot tell which it received.

    What is new is that the *reason* comes back with it. Returning a bare
    ``[]`` made a broken knowledge base indistinguishable from a working one
    with nothing to say, and that silence corrupted two measurements before
    anybody noticed the knowledge base had never run at all.
    """
    if not retrieval_enabled_for(stage):
        return Retrieval(outcome=RetrievalOutcome.DISABLED, detail=f"stage={stage}")

    capability = embedding_capability()
    if not capability.available:
        # Loud on purpose. This is not a result, it is an installation that
        # needs attention, and the only other evidence of it is an absence.
        log.warning(
            "knowledge base cannot run: %s (retrieval for stage %r returned "
            "nothing; this is a configuration problem, not an empty result)",
            capability.reason,
            stage,
        )
        return Retrieval(
            outcome=RetrievalOutcome.UNAVAILABLE, detail=capability.reason
        )

    settings = cast(KBSettings, get_group(SettingsGroup.KB))
    if settings.top_k <= 0:
        return Retrieval(outcome=RetrievalOutcome.DISABLED, detail="top_k=0")

    try:
        vectors = embed_texts([query])
    except EmbeddingUnavailable as exc:
        # `embedding_capability()` checks the filesystem, not importability,
        # so a pack that is present but not on `sys.path` reaches here having
        # answered "Ready." -- see `src/app.py`, where this took out the KB in
        # the Docker image. Same fact to an operator: it could not run.
        log.warning(
            "knowledge base cannot run: %s (retrieval for stage %r returned "
            "nothing; this is a configuration problem, not an empty result)",
            exc,
            stage,
        )
        return Retrieval(outcome=RetrievalOutcome.UNAVAILABLE, detail=str(exc))
    if not vectors:
        return Retrieval(
            outcome=RetrievalOutcome.UNAVAILABLE, detail="embedder returned no vector"
        )

    index = get_index(session)
    hits = index.search(
        vectors[0], top_k=settings.top_k, min_score=settings.min_score
    )

    kept: list[tuple[IndexedChunk, float]] = []
    budget = settings.max_context_chars
    for chunk, score in hits:
        if len(chunk.text) > budget:
            break
        budget -= len(chunk.text)
        kept.append((chunk, score))
    if not kept:
        return Retrieval(
            outcome=RetrievalOutcome.NO_MATCHES,
            detail=f"min_score={settings.min_score}",
        )
    # A flagged passage is still retrieved -- the SME asked for the
    # inconsistency to be called out, not for the policy to be hidden -- and
    # the notice rides the chunk so every renderer of the block carries it.
    notices = _notices_for(session, [c.chunk_id for c, _ in kept])
    out = [_to_retrieved(c, s, notices.get(c.chunk_id, ())) for c, s in kept]
    return Retrieval(chunks=out, outcome=RetrievalOutcome.HITS)


def retrieve_for_check(
    session: Session,
    *,
    criterion: str,
    where_to_look: str,
    review_type: str | None,
) -> Retrieval:
    """Retrieval for one Stage 4 review check."""
    return retrieve(
        session,
        query=build_query(
            criterion=criterion, where_to_look=where_to_look, review_type=review_type
        ),
        stage="review",
    )


def render_kb_block(chunks: list[RetrievedChunk]) -> str:
    """Render retrieved chunks as the body of the INSTITUTIONAL CONTEXT block.

    The surrounding fence — including the "NOT regulation, NOT evidence, never
    cite this as a CFR section" preamble — lives in
    ``llm.prompts.check_shared._KB_FENCE``, so every consumer of the slot gets
    the guardrail whether or not they remember to.

    Returns "" for an empty list, which omits the block entirely.
    """
    if not chunks:
        return ""
    parts: list[str] = []
    for i, chunk in enumerate(chunks, start=1):
        bits = [chunk.doc_title]
        if chunk.heading:
            bits.append(chunk.heading)
        locator = " — ".join(bits)
        meta: list[str] = []
        if chunk.page is not None:
            meta.append(f"p. {chunk.page}")
        if chunk.effective_date:
            meta.append(f"effective {chunk.effective_date}")
        suffix = f" ({', '.join(meta)})" if meta else ""
        body = chunk.text
        for notice in chunk.conflict_notices:
            body += f"\nNOTICE: {notice}"
        parts.append(f"[KB-{i}] {locator}{suffix}\n{body}")
    return "\n\n".join(parts)


__all__ = [
    "FORBIDDEN_STAGES",
    "RETRIEVABLE_STAGES",
    "RetrievedChunk",
    "build_query",
    "conflict_notice",
    "render_kb_block",
    "retrieval_enabled_for",
    "retrieve",
    "Retrieval",
    "RetrievalOutcome",
    "retrieve_for_check",
]
