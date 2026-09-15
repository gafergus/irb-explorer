"""Ingesting an institution document: parse → de-identify → chunk → embed.

**Everything goes through de-identification. There is no "SOPs aren't PHI"
carve-out.**

Past determinations and precedent decisions are unambiguously identity-bearing.
SOPs *usually* are not — but "usually" is how leaks happen, the classification
would be an operator assertion made at upload time under time pressure, and one
misclassified upload puts identifiers into every retrieved prompt for every
future submission, permanently and silently. The pipeline already exists and
runs in the background. There is no engineering saving worth that.

De-identification runs **per section** rather than over the flattened document,
because the KB path needs the section structure that flattening destroys —
heading and page are what a retrieved chunk shows the analyst. N verification
calls per document, once, at ingest: an SOP with 20 sections costs 20 cheap
calls one time, ever, not per review.

Runs as a BackgroundTask, mirroring ``pipeline.parse_and_deidentify``.
"""

from __future__ import annotations

import json
import logging
from typing import cast

from audit.log import record_event
from db.models import DeidStatus, KBChunk, KBDocument, ParseStatus
from db.session import SessionLocal
from deidentify.llm_verification import verify_with_llm
from deidentify.presidio_pass import deidentify_text
from ingest.storage import (
    open_local_copy,
    read_text,
    write_kb_deidentified,
    write_kb_parsed,
)
from kb.chunking import SourceSection, chunk_sections
from kb.conflicts import check_document_conflicts
from kb.embed import (
    EMBEDDING_MODEL_NAME,
    EmbeddingUnavailable,
    embed_texts,
    embedding_capability,
    to_bytes,
)
from kb.index import invalidate_index
from parsing.docling_parser import ParsedDocument
from parsing.router import parse_document
from settings.models import KBSettings
from settings.store import SettingsGroup, get_group

log = logging.getLogger(__name__)


def ingest_kb_document(kb_document_id: str) -> None:
    """Full ingest for one KB document. Safe to call synchronously in tests.

    The last step asks whether the document contradicts the regulation
    (SME round two, item 2, 2026-09-14). It runs after embedding because it
    ranks pinned sections against each chunk's own vector, and it never
    raises — whatever stops it lands on the document as a status.
    """
    parse_kb_document(kb_document_id)
    deidentify_kb_document(kb_document_id)
    chunk_kb_document(kb_document_id)
    embed_kb_document(kb_document_id)
    check_document_conflicts(kb_document_id)


def parse_kb_document(kb_document_id: str) -> None:
    with SessionLocal() as session:
        doc = session.get(KBDocument, kb_document_id)
        if doc is None:
            log.warning("parse_kb_document: %s not found", kb_document_id)
            return
        doc.parse_status = ParseStatus.PARSING
        session.commit()

    try:
        with SessionLocal() as session:
            doc = session.get(KBDocument, kb_document_id)
            original_path = doc.original_path
        with open_local_copy(original_path) as local:
            parsed = parse_document(local)
        locator = write_kb_parsed(kb_document_id, parsed.model_dump_json(indent=2))
        with SessionLocal() as session:
            doc = session.get(KBDocument, kb_document_id)
            doc.parsed_path = locator
            doc.parse_status = ParseStatus.DONE
            record_event(
                event_type="kb.parsed",
                payload={
                    "kb_document_id": kb_document_id,
                    "section_count": len(parsed.sections),
                    "backend": parsed.metadata.get("backend", "unknown"),
                },
                session=session,
            )
            session.commit()
    except Exception as exc:
        log.exception("kb parse failed for %s", kb_document_id)
        with SessionLocal() as session:
            doc = session.get(KBDocument, kb_document_id)
            if doc is None:
                return
            doc.parse_status = ParseStatus.FAILED
            doc.parse_error = str(exc)[:1000]
            record_event(
                event_type="kb.parse_failed",
                payload={"kb_document_id": kb_document_id, "error": str(exc)[:500]},
                session=session,
            )
            session.commit()


def deidentify_kb_document(kb_document_id: str) -> None:
    """De-identify per section, preserving the structure chunking needs."""
    with SessionLocal() as session:
        doc = session.get(KBDocument, kb_document_id)
        if doc is None or doc.parse_status != ParseStatus.DONE or not doc.parsed_path:
            return
        doc.deid_status = DeidStatus.RUNNING
        parsed_path = doc.parsed_path
        session.commit()

    try:
        parsed = ParsedDocument.model_validate_json(read_text(parsed_path))
        redacted_sections: list[dict] = []
        needs_review = False
        total_presidio = 0
        total_llm_added = 0

        for section in parsed.sections:
            body = (section.text or "").strip()
            if not body:
                continue
            presidio = deidentify_text(body)
            # submission_id=None is legal here (branding does the same); this
            # document belongs to no submission.
            verification = verify_with_llm(presidio, submission_id=None)
            needs_review = needs_review or verification.needs_human_review
            total_presidio += len(verification.presidio_spans)
            total_llm_added += len(verification.llm_added_spans)
            redacted_sections.append(
                {
                    "heading": section.heading,
                    "page": section.page,
                    "redacted_text": verification.redacted_text,
                }
            )

        locator = write_kb_deidentified(
            kb_document_id,
            json.dumps(
                {
                    "sections": redacted_sections,
                    "needs_human_review": needs_review,
                    "presidio_span_count": total_presidio,
                    "llm_added_span_count": total_llm_added,
                },
                indent=2,
            ),
        )
        with SessionLocal() as session:
            doc = session.get(KBDocument, kb_document_id)
            if doc is None:
                return
            doc.deidentified_path = locator
            doc.deid_status = (
                DeidStatus.NEEDS_HUMAN_REVIEW if needs_review else DeidStatus.DONE
            )
            record_event(
                event_type=(
                    "kb.deid_needs_human_review" if needs_review else "kb.deid_done"
                ),
                payload={
                    "kb_document_id": kb_document_id,
                    "presidio_span_count": total_presidio,
                    "llm_added_span_count": total_llm_added,
                    "needs_human_review": needs_review,
                    "section_count": len(redacted_sections),
                },
                session=session,
            )
            session.commit()
    except Exception as exc:
        log.exception("kb de-identification failed for %s", kb_document_id)
        with SessionLocal() as session:
            doc = session.get(KBDocument, kb_document_id)
            if doc is None:
                return
            doc.deid_status = DeidStatus.FAILED
            doc.deid_error = str(exc)[:1000]
            record_event(
                event_type="kb.deid_failed",
                payload={"kb_document_id": kb_document_id, "error": str(exc)[:500]},
                session=session,
            )
            session.commit()


def chunk_kb_document(kb_document_id: str) -> int:
    """Chunk the DE-IDENTIFIED text. Returns the chunk count.

    Refuses a document still flagged ``needs_human_review``: chunking it would
    push text an operator has not cleared into every future retrieved prompt.
    """
    settings = cast(KBSettings, get_group(SettingsGroup.KB))
    with SessionLocal() as session:
        doc = session.get(KBDocument, kb_document_id)
        if doc is None or not doc.deidentified_path:
            return 0
        if doc.deid_status != DeidStatus.DONE:
            log.info(
                "kb chunking skipped for %s: deid_status=%s",
                kb_document_id,
                doc.deid_status,
            )
            return 0
        deid_path = doc.deidentified_path

    payload = json.loads(read_text(deid_path))
    sections = [
        SourceSection(
            heading=s.get("heading") or "",
            text=s.get("redacted_text") or "",
            page=s.get("page"),
        )
        for s in payload.get("sections", [])
    ]
    chunks = chunk_sections(
        sections,
        max_chunk_chars=settings.max_chunk_chars,
        min_chunk_chars=settings.min_chunk_chars,
    )

    with SessionLocal() as session:
        for existing in (
            session.query(KBChunk).filter_by(kb_document_id=kb_document_id).all()
        ):
            session.delete(existing)
        session.flush()
        for chunk in chunks:
            session.add(
                KBChunk(
                    kb_document_id=kb_document_id,
                    seq=chunk.seq,
                    heading=chunk.heading,
                    page=chunk.page,
                    text=chunk.text,
                    content_sha256=chunk.content_sha256,
                    char_count=chunk.char_count,
                )
            )
        record_event(
            event_type="kb.chunked",
            payload={"kb_document_id": kb_document_id, "count": len(chunks)},
            session=session,
        )
        session.commit()
    invalidate_index()
    return len(chunks)


def embed_kb_document(kb_document_id: str) -> int:
    """Embed a document's chunks. Returns the count embedded.

    A no-op with no pack installed: chunks keep ``embedding = NULL`` and the
    admin surface reports "N chunks awaiting embedding". Retrieval then returns
    nothing, so the prompt gets no KB block — never a degraded one.
    """
    if not embedding_capability().available:
        return 0
    with SessionLocal() as session:
        rows = (
            session.query(KBChunk)
            .filter_by(kb_document_id=kb_document_id)
            .order_by(KBChunk.seq)
            .all()
        )
        pending = [c for c in rows if c.embedding is None]
        if not pending:
            return 0
        try:
            vectors = embed_texts([c.text for c in pending])
        except EmbeddingUnavailable:
            return 0
        for chunk, vector in zip(pending, vectors):
            chunk.embedding = to_bytes(vector)
            chunk.embedding_dim = len(vector)
            chunk.embedding_model = EMBEDDING_MODEL_NAME
        record_event(
            event_type="kb.embedded",
            payload={"kb_document_id": kb_document_id, "count": len(pending)},
            session=session,
        )
        session.commit()
    invalidate_index()
    return len(pending)


def reindex_all() -> int:
    """Embed every chunk still missing a vector. Returns the count embedded."""
    with SessionLocal() as session:
        doc_ids = [
            row.id
            for row in session.query(KBDocument).filter_by(active=True).all()
        ]
    return sum(embed_kb_document(doc_id) for doc_id in doc_ids)


__all__ = [
    "chunk_kb_document",
    "deidentify_kb_document",
    "embed_kb_document",
    "ingest_kb_document",
    "parse_kb_document",
    "reindex_all",
]
