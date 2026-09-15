"""Does this institution's policy contradict the regulation? Asked at ingest.

SME round two, item 2 (2026-09-14): "if policies/KB conflict with the regs,
VIA will call out the inconsistencies — perhaps during onboarding as part of
building the KB."

The knowledge base was already fenced as *not regulation*, so a retrieved
passage could not be cited as law. Nothing asked whether it *contradicted*
the law. A policy saying greater-than-minimal-risk studies qualify for
expedited review would sit unchallenged and be retrieved into every check it
resembled. This module is the check.

**One gateway call per chunk, once.** For each embedded chunk: rank the
pinned corpus sections by cosine similarity against the chunk's own vector
(the one ``embed_kb_document`` already wrote — no second embedding), inject
the top ``SECTIONS_PER_CHUNK`` bodies, and ask the narrow question the
prompt module frames. The model may only name a section it was shown, and a
``section_id`` that does not resolve through ``corpus.loader`` — or was not
in the candidate list — drops that conflict, the same rule findings live
under. The corpus-side index is built once per (corpus version, embedding
model) and held in-process.

**Bounded, and loud past the bound.** ``KBSettings.conflict_check_max_chunks``
caps how many passages of ONE document reach the model. Past it the check
stops and writes ``capped`` on the document with the numbers; it never skips
silently, because "0 conflicts" on a document that was half-read is a false
clean bill. Token totals are logged as they accrue and recorded on
``kb.conflict_checked``.

**Re-checking is free.** The gateway keys its recorded answers on the whole
rendered prompt, and nothing here bypasses that: the same passage against
the same sections is a cache hit. A conflict an administrator already
decided (``confirmed`` / ``dismissed``) is never re-opened by a re-check;
only ``open`` rows are replaced.

Every status the check can leave says why — ``unavailable`` for no embedding
pack (and so no way to pick sections), ``capped``, ``failed`` with the error.
See "An empty knowledge base says why it is empty" in CLAUDE.md; the same
rule applies here for the same reason.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, cast

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from audit.log import record_event
from corpus.loader import (
    SectionNotFound,
    current_corpus_version,
    list_sections,
    load_section,
)
from db.models import (
    ConflictCheckStatus,
    ConflictDisposition,
    ConflictKind,
    KBChunk,
    KBDocument,
    KBPolicyConflict,
)
from db.session import SessionLocal
from kb.embed import (
    EMBEDDING_MODEL_NAME,
    EmbeddingUnavailable,
    embed_texts,
    embedding_capability,
    from_bytes,
)
from llm import client as llm_client
from llm.client import CallContext
from llm.parsing import try_parse_payload
from llm.prompts import kb_conflict_check
from llm.providers import Provider, ProviderName
from settings.models import KBSettings, LLMSettings
from settings.store import SettingsGroup, get_group

log = logging.getLogger(__name__)

#: How many pinned sections one passage is checked against. Three is enough
#: to cover the section a passage is plainly about plus its neighbours
#: (§ 46.110 with § 46.104 and § 46.111); more dilutes the prompt with text
#: the passage does not resemble, and every section is another chance for a
#: citation from the wrong provision.
SECTIONS_PER_CHUNK = 3

#: Output budget for one conflict call. The answer quotes both sides
#: verbatim, and the current model generation spends output budget before
#: emitting text — see `tests/llm/test_truncation.py`, which asserts every
#: budget in the product in one place.
_CONFLICT_MAX_TOKENS = 4000

#: Log the running token total this often. Frequent enough to watch a large
#: manual go through; not one line per passage.
_SPEND_LOG_EVERY = 25


class ProposedConflict(BaseModel):
    """One conflict as the model proposes it, before the citation gateway."""

    model_config = ConfigDict(extra="forbid")

    section_id: str
    kind: Literal["permits_forbidden", "forbids_required", "misstates"]
    policy_quote: str = Field(min_length=1)
    regulation_quote: str = Field(min_length=1)
    rationale: str = Field(min_length=1)


class ConflictCheckPayload(BaseModel):
    """The model's whole answer. An empty list is the ordinary one."""

    model_config = ConfigDict(extra="forbid")

    conflicts: list[ProposedConflict] = Field(default_factory=list)


@dataclass(frozen=True, slots=True)
class ConflictCheckResult:
    """What one document's check did, for the caller and the log."""

    status: ConflictCheckStatus
    chunks_checked: int = 0
    chunks_total: int = 0
    conflicts_found: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    detail: str = ""


# --- the corpus-side index --------------------------------------------------


class SectionIndex:
    """Every pinned section body as one normalised matrix, for cosine ranking.

    Same brute-force shape as ``kb.index.KBIndex`` and for the same reason:
    184 rows by 384 dims is nothing, and there is no third algorithm to
    maintain.
    """

    def __init__(self, section_ids: list[str], matrix) -> None:
        self.section_ids = section_ids
        self._matrix = matrix

    def __len__(self) -> int:
        return len(self.section_ids)

    def search(self, vector, *, top_k: int) -> list[str]:
        """The ``top_k`` section ids most similar to ``vector``, best first."""
        import numpy as np

        if not self.section_ids or top_k <= 0:
            return []
        q = np.asarray(vector, dtype=np.float32)
        norm = float(np.linalg.norm(q))
        if norm == 0.0:
            return []
        scores = self._matrix @ (q / norm)
        k = min(top_k, len(self.section_ids))
        top = np.argpartition(-scores, k - 1)[:k]
        top = top[np.argsort(-scores[top])]
        return [self.section_ids[i] for i in top]


def build_section_index(section_ids: list[str] | None = None) -> SectionIndex:
    """Embed the corpus section bodies. Raises ``EmbeddingUnavailable``."""
    import numpy as np

    ids = list(section_ids) if section_ids is not None else list_sections()
    bodies = [load_section(sid).body for sid in ids]
    vectors = embed_texts(bodies)
    if not vectors:
        return SectionIndex([], np.zeros((0, 0), dtype=np.float32))
    matrix = np.asarray(vectors, dtype=np.float32)
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return SectionIndex(ids, matrix / norms)


_section_index: tuple[tuple[str, str], SectionIndex] | None = None


def get_section_index() -> SectionIndex:
    """The process-wide section index, rebuilt when the corpus or model moves."""
    global _section_index
    key = (current_corpus_version(), EMBEDDING_MODEL_NAME)
    if _section_index is None or _section_index[0] != key:
        log.info("kb.conflicts: building the section index for corpus %s", key[0])
        _section_index = (key, build_section_index())
    return _section_index[1]


def invalidate_section_index() -> None:
    """Drop the cached index. Tests and the corpus refresh use this."""
    global _section_index
    _section_index = None


# --- the check ----------------------------------------------------------------


def _regulation_block(section_ids: list[str]) -> str:
    parts = []
    for sid in section_ids:
        section = load_section(sid)
        parts.append(f"===== {section.citation} ({sid}) =====\n{section.body}")
    return "\n\n".join(parts)


def _set_status(
    kb_document_id: str, status: ConflictCheckStatus, detail: str | None
) -> None:
    with SessionLocal() as session:
        doc = session.get(KBDocument, kb_document_id)
        if doc is None:
            return
        doc.conflict_check_status = status.value
        doc.conflict_check_detail = detail
        session.commit()


def _keep(
    proposed: ProposedConflict, candidates: list[str], chunk_id: str
) -> bool:
    """The citation gateway, applied to a proposed conflict.

    Dropped, with a warning, when the id does not resolve (hard constraint 1)
    or was not among the sections the model was shown — a real section from
    outside the list is a citation from memory, and its regulation_quote
    cannot be verbatim from text the model never had.
    """
    if proposed.section_id not in candidates:
        log.warning(
            "kb.conflicts: dropping a conflict on chunk %s citing %s, which was "
            "not among the sections shown (%s)",
            chunk_id,
            proposed.section_id,
            ", ".join(candidates),
        )
        return False
    try:
        load_section(proposed.section_id)
    except SectionNotFound:
        log.warning(
            "kb.conflicts: dropping a conflict on chunk %s citing %s, which does "
            "not resolve in the pinned corpus",
            chunk_id,
            proposed.section_id,
        )
        return False
    return True


@dataclass(frozen=True, slots=True)
class _Passage:
    """What one call needs from a chunk, read before the session closes.

    No session is held open across a provider round trip: the gateway writes
    its own rows in its own session, and a long-lived reader beside a writer
    is exactly the shape SQLite's busy timeout exists to absorb.
    """

    chunk_id: str
    kb_document_id: str
    content_sha256: str
    text: str
    embedding: bytes


def _ask(
    passage: _Passage,
    candidates: list[str],
    *,
    corpus_version: str,
    llm_settings: LLMSettings,
    provider_factory: Callable[[ProviderName], Provider] | None,
) -> tuple[ConflictCheckPayload | None, llm_client.LLMResult | None]:
    """One passage, one call — plus one strict retry on malformed output."""
    regulation_text = _regulation_block(candidates)
    reference = [
        {
            "chunk_id": passage.chunk_id,
            "kb_document_id": passage.kb_document_id,
            "content_sha256": passage.content_sha256,
        }
    ]
    result = None
    for strict in (False, True):
        rendered = kb_conflict_check.render_user_prompt(
            policy_text=passage.text,
            regulation_text=regulation_text,
            section_ids=candidates,
            corpus_version=corpus_version,
            strict=strict,
        )
        result = llm_client.call(
            provider=llm_settings.review_provider,
            prompt_id=kb_conflict_check.PROMPT_ID,
            prompt_version=kb_conflict_check.PROMPT_VERSION,
            model=llm_settings.review_model,
            system=kb_conflict_check.SYSTEM,
            messages=[{"role": "user", "content": rendered}],
            sections_referenced=candidates,
            context=CallContext(kb_chunks_referenced=reference),
            max_tokens=_CONFLICT_MAX_TOKENS,
            provider_factory=provider_factory,
        )
        payload = try_parse_payload(result.text, ConflictCheckPayload)
        if payload is not None:
            return payload, result
        log.warning(
            "kb.conflicts: unparseable output for chunk %s (strict=%s)",
            passage.chunk_id,
            strict,
        )
    return None, result


def _store(
    session: Session,
    chunk: KBChunk,
    kept: list[ProposedConflict],
    *,
    llm_call_id: str,
    corpus_version: str,
) -> int:
    """Replace the chunk's OPEN conflicts with what the model proposed.

    A row an administrator has already decided is left alone, and the same
    (section, kind) is not re-opened beside it: their decision stands until
    they change it, not until the check runs again.
    """
    decided = {
        (row.section_id, row.kind)
        for row in chunk.conflicts
        if row.disposition != ConflictDisposition.OPEN.value
    }
    for row in list(chunk.conflicts):
        if row.disposition == ConflictDisposition.OPEN.value:
            session.delete(row)
    session.flush()

    written = 0
    for proposed in kept:
        if (proposed.section_id, proposed.kind) in decided:
            continue
        row = KBPolicyConflict(
            kb_chunk_id=chunk.id,
            kb_document_id=chunk.kb_document_id,
            section_id=proposed.section_id,
            kind=ConflictKind(proposed.kind).value,
            policy_quote=proposed.policy_quote,
            regulation_quote=proposed.regulation_quote,
            rationale=proposed.rationale,
            llm_call_id=llm_call_id,
            detected_at=datetime.utcnow(),
            corpus_version=corpus_version,
        )
        session.add(row)
        session.flush()
        record_event(
            event_type="kb.conflict_detected",
            payload={
                "conflict_id": row.id,
                "kb_document_id": chunk.kb_document_id,
                "kb_chunk_id": chunk.id,
                "section_id": row.section_id,
                "kind": row.kind,
                "llm_call_id": llm_call_id,
            },
            session=session,
        )
        written += 1
    return written


def _preflight(kb_document_id: str) -> tuple[list[str], str | None]:
    """The embedded chunk ids in order, or the reason the check cannot run."""
    with SessionLocal() as session:
        if session.get(KBDocument, kb_document_id) is None:
            return [], f"kb document {kb_document_id} not found"
        capability = embedding_capability()
        if not capability.available:
            return [], capability.reason
        rows = session.execute(
            select(KBChunk.id, KBChunk.embedding.is_not(None))
            .where(KBChunk.kb_document_id == kb_document_id)
            .order_by(KBChunk.seq)
        ).all()
    if not rows:
        return [], None
    if not all(embedded for _, embedded in rows):
        return [], (
            "The passages of this document have not been indexed, so there is "
            "no way to choose the regulation sections each one resembles. "
            "Index the knowledge base and the check will run."
        )
    return [chunk_id for chunk_id, _ in rows], None


def check_document_conflicts(
    kb_document_id: str,
    *,
    provider_factory: Callable[[ProviderName], Provider] | None = None,
) -> ConflictCheckResult:
    """Check every embedded passage of one document against the regulation.

    Runs at the end of ``ingest_kb_document`` and owns its sessions the same
    way the rest of the ingest does. Never raises: every failure lands on the
    document as a status somebody can read.
    """
    chunk_ids, blocker = _preflight(kb_document_id)
    if blocker is not None:
        if "not found" in blocker:
            return ConflictCheckResult(status=ConflictCheckStatus.FAILED, detail=blocker)
        return _unavailable(kb_document_id, blocker, total=0)

    kb_settings = cast(KBSettings, get_group(SettingsGroup.KB))
    cap = kb_settings.conflict_check_max_chunks
    total = len(chunk_ids)
    _set_status(kb_document_id, ConflictCheckStatus.RUNNING, None)

    try:
        outcome = _run(
            kb_document_id,
            chunk_ids[:cap],
            total=total,
            provider_factory=provider_factory,
        )
    except EmbeddingUnavailable as exc:
        # The pack answered Ready to the filesystem check and then could not
        # be imported -- the same fault `kb.retrieve` documents.
        return _unavailable(kb_document_id, str(exc), total=total)
    except Exception as exc:  # noqa: BLE001 -- every failure must land on the row
        log.exception("kb.conflicts: check failed for %s", kb_document_id)
        result = ConflictCheckResult(
            status=ConflictCheckStatus.FAILED,
            chunks_total=total,
            detail=str(exc)[:1000],
        )
        _set_status(kb_document_id, result.status, result.detail)
        _record_checked(kb_document_id, result)
        return result

    result = _conclude(outcome, total=total, cap=cap)
    _set_status(kb_document_id, result.status, result.detail or None)
    _record_checked(kb_document_id, result)
    return result


def _unavailable(kb_document_id: str, reason: str, *, total: int) -> ConflictCheckResult:
    """Loud on purpose: a configuration problem, not a clean result."""
    log.warning(
        "kb.conflicts: cannot check %s: %s (this is a configuration problem, "
        "not a clean result)",
        kb_document_id,
        reason,
    )
    result = ConflictCheckResult(
        status=ConflictCheckStatus.UNAVAILABLE, chunks_total=total, detail=reason
    )
    _set_status(kb_document_id, result.status, reason)
    _record_checked(kb_document_id, result)
    return result


@dataclass(slots=True)
class _RunOutcome:
    checked: int = 0
    unparseable: int = 0
    conflicts: int = 0
    input_tokens: int = 0
    output_tokens: int = 0


def _run(
    kb_document_id: str,
    chunk_ids: list[str],
    *,
    total: int,
    provider_factory: Callable[[ProviderName], Provider] | None,
) -> _RunOutcome:
    outcome = _RunOutcome()
    if not chunk_ids:
        return outcome
    index = get_section_index()
    corpus_version = current_corpus_version()
    llm_settings = cast(LLMSettings, get_group(SettingsGroup.LLM))

    for n, chunk_id in enumerate(chunk_ids, start=1):
        with SessionLocal() as session:
            chunk = session.get(KBChunk, chunk_id)
            if chunk is None or chunk.embedding is None:
                continue
            passage = _Passage(
                chunk_id=chunk.id,
                kb_document_id=chunk.kb_document_id,
                content_sha256=chunk.content_sha256,
                text=chunk.text,
                embedding=chunk.embedding,
            )
        candidates = index.search(
            from_bytes(passage.embedding), top_k=SECTIONS_PER_CHUNK
        )
        payload, result = _ask(
            passage,
            candidates,
            corpus_version=corpus_version,
            llm_settings=llm_settings,
            provider_factory=provider_factory,
        )
        if result is not None:
            outcome.input_tokens += result.input_tokens or 0
            outcome.output_tokens += result.output_tokens or 0
        if payload is None or result is None:
            outcome.unparseable += 1
            continue
        kept = [c for c in payload.conflicts if _keep(c, candidates, passage.chunk_id)]
        with SessionLocal() as session:
            chunk = session.get(KBChunk, chunk_id)
            if chunk is None:
                continue
            outcome.conflicts += _store(
                session,
                chunk,
                kept,
                llm_call_id=result.llm_call_id,
                corpus_version=corpus_version,
            )
            session.commit()
        outcome.checked += 1
        if n % _SPEND_LOG_EVERY == 0 or n == len(chunk_ids):
            log.info(
                "kb.conflicts: %s — %d of %d passages checked, %d conflicts, "
                "%d input / %d output tokens so far",
                kb_document_id,
                n,
                total,
                outcome.conflicts,
                outcome.input_tokens,
                outcome.output_tokens,
            )
    return outcome


def _conclude(outcome: _RunOutcome, *, total: int, cap: int) -> ConflictCheckResult:
    common = dict(
        chunks_checked=outcome.checked,
        chunks_total=total,
        conflicts_found=outcome.conflicts,
        input_tokens=outcome.input_tokens,
        output_tokens=outcome.output_tokens,
    )
    if outcome.unparseable:
        return ConflictCheckResult(
            status=ConflictCheckStatus.FAILED,
            detail=(
                f"Checked {outcome.checked} of {total} passages; "
                f"{outcome.unparseable} could not be checked because the model's "
                "answer was not readable after a retry. Re-run the check."
            ),
            **common,
        )
    if total > cap:
        return ConflictCheckResult(
            status=ConflictCheckStatus.CAPPED,
            detail=(
                f"Checked {outcome.checked} of {total} passages. The per-document "
                f"cap (kb.conflict_check_max_chunks = {cap}) stopped the rest; "
                "raise it and re-run the check to cover them."
            ),
            **common,
        )
    return ConflictCheckResult(status=ConflictCheckStatus.DONE, **common)


def _record_checked(kb_document_id: str, result: ConflictCheckResult) -> None:
    record_event(
        event_type="kb.conflict_checked",
        payload={
            "kb_document_id": kb_document_id,
            "status": result.status.value,
            "chunks_checked": result.chunks_checked,
            "chunks_total": result.chunks_total,
            "conflict_count": result.conflicts_found,
            "input_tokens": result.input_tokens,
            "output_tokens": result.output_tokens,
        },
    )


__all__ = [
    "SECTIONS_PER_CHUNK",
    "ConflictCheckPayload",
    "ConflictCheckResult",
    "ProposedConflict",
    "SectionIndex",
    "build_section_index",
    "check_document_conflicts",
    "get_section_index",
    "invalidate_section_index",
]
