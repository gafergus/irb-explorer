"""Knowledge-base admin API.

    POST   /api/admin/kb/documents                → 202, ingest in background
    GET    /api/admin/kb/documents                → list + status + chunk counts
    GET    /api/admin/kb/documents/{id}           → detail + chunk preview
    POST   /api/admin/kb/documents/{id}/supersede → replace, don't delete
    DELETE /api/admin/kb/documents/{id}
    POST   /api/admin/kb/reindex                  → 202
    GET    /api/admin/kb/capability               → can retrieval run?
    GET    /api/admin/kb/search?q=...             → EXACTLY what would be injected

That last route matters more than its size suggests. An admin can type a
question and see the verbatim block a check would be given — which is the
difference between "we have a knowledge base" and "I can show you what it
does". Trust in retrieval comes from being able to look at it.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    UploadFile,
)
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from audit.log import record_event
from auth.dependency import AuthUser, get_current_user
from db.models import (
    INGESTIBLE_KB_KINDS,
    KBChunk,
    KBDocument,
    KBDocumentKind,
)
from db.session import get_session
from ingest.storage import write_kb_original
from kb.embed import embedding_capability
from kb.index import invalidate_index
from kb.ingest import ingest_kb_document, reindex_all
from kb.retrieve import render_kb_block, retrieve

router = APIRouter(prefix="/kb", tags=["admin", "kb"])


# --- schemas ----------------------------------------------------------------


class KBDocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    kind: str
    filename: str
    parse_status: str
    parse_error: str | None
    deid_status: str
    deid_error: str | None
    effective_date: datetime | None
    superseded_by_id: str | None
    active: bool
    created_at: datetime
    chunk_count: int = 0
    embedded_count: int = 0


class KBChunkOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    seq: int
    heading: str | None
    page: int | None
    text: str
    char_count: int
    content_sha256: str
    embedded: bool = False


class KBDocumentDetail(KBDocumentOut):
    chunks: list[KBChunkOut] = []


class KBCapabilityOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    retrieval_available: bool
    reason: str
    model: str | None = None
    total_chunks: int
    embedded_chunks: int
    awaiting_embedding: int


class KBSearchHit(BaseModel):
    chunk_id: str
    kb_document_id: str
    doc_title: str
    heading: str | None
    page: int | None
    score: float
    text: str


class KBSearchOut(BaseModel):
    """What a check would actually receive, verbatim."""

    query: str
    hits: list[KBSearchHit]
    injected_block: str


class SupersedeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    superseded_by_id: str


# --- helpers ----------------------------------------------------------------


def _counts(session: Session, document_id: str) -> tuple[int, int]:
    total = session.scalar(
        select(func.count(KBChunk.id)).where(KBChunk.kb_document_id == document_id)
    )
    embedded = session.scalar(
        select(func.count(KBChunk.id)).where(
            KBChunk.kb_document_id == document_id,
            KBChunk.embedding.is_not(None),
        )
    )
    return int(total or 0), int(embedded or 0)


def _to_out(session: Session, doc: KBDocument) -> KBDocumentOut:
    total, embedded = _counts(session, doc.id)
    out = KBDocumentOut.model_validate(doc)
    out.chunk_count = total
    out.embedded_count = embedded
    return out


def _require(session: Session, document_id: str) -> KBDocument:
    doc = session.get(KBDocument, document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail=f"kb document {document_id} not found")
    return doc


# --- routes -----------------------------------------------------------------


@router.post("/documents", status_code=202, response_model=KBDocumentOut)
def upload_document(
    background: BackgroundTasks,
    session: Annotated[Session, Depends(get_session)],
    user: Annotated[AuthUser, Depends(get_current_user)],
    file: Annotated[UploadFile, File()],
    title: Annotated[str, Form()],
    kind: Annotated[KBDocumentKind, Form()] = KBDocumentKind.SOP,
    effective_date: Annotated[str | None, Form()] = None,
) -> KBDocumentOut:
    """Accept an institution document and ingest it in the background.

    Every kind goes through the same parse + de-identification path. The kind
    is descriptive, not a permission — see kb/ingest.py for why there is no
    "SOPs aren't PHI" shortcut.

    One kind is refused outright: past determinations. SME ask 6.2, 2026-08-15:
    "The system will have no knowledge of prior determinations."
    """
    if kind.value not in INGESTIBLE_KB_KINDS:
        raise HTTPException(
            status_code=422,
            detail=(
                "Past determinations are not accepted into the knowledge base. "
                "The subject-matter reviewers decided the system will have no "
                "knowledge of prior determinations."
            ),
        )
    data = file.file.read()
    if not data:
        raise HTTPException(status_code=422, detail="empty upload")

    doc = KBDocument(
        title=title.strip(),
        kind=kind.value,
        filename=file.filename or "document",
        original_path="",
        uploaded_by=user.id,
        effective_date=(
            datetime.fromisoformat(effective_date) if effective_date else None
        ),
    )
    session.add(doc)
    session.flush()
    doc.original_path = write_kb_original(doc.id, doc.filename, data)
    record_event(
        event_type="kb.uploaded",
        user_id=user.email,
        payload={"kb_document_id": doc.id, "kind": doc.kind},
        session=session,
    )
    session.commit()
    session.refresh(doc)
    background.add_task(ingest_kb_document, doc.id)
    return _to_out(session, doc)


@router.get("/documents", response_model=list[KBDocumentOut])
def list_documents(
    session: Annotated[Session, Depends(get_session)],
    include_inactive: bool = False,
) -> list[KBDocumentOut]:
    stmt = select(KBDocument).order_by(KBDocument.created_at.desc())
    if not include_inactive:
        stmt = stmt.where(KBDocument.active.is_(True))
    return [_to_out(session, d) for d in session.scalars(stmt).all()]


@router.get("/documents/{document_id}", response_model=KBDocumentDetail)
def get_document(
    document_id: str,
    session: Annotated[Session, Depends(get_session)],
) -> KBDocumentDetail:
    doc = _require(session, document_id)
    base = _to_out(session, doc)
    chunks = session.scalars(
        select(KBChunk)
        .where(KBChunk.kb_document_id == document_id)
        .order_by(KBChunk.seq)
    ).all()
    detail = KBDocumentDetail(**base.model_dump())
    detail.chunks = [
        KBChunkOut(
            id=c.id,
            seq=c.seq,
            heading=c.heading,
            page=c.page,
            text=c.text,
            char_count=c.char_count,
            content_sha256=c.content_sha256,
            embedded=c.embedding is not None,
        )
        for c in chunks
    ]
    return detail


@router.post("/documents/{document_id}/supersede", response_model=KBDocumentOut)
def supersede_document(
    document_id: str,
    body: SupersedeIn,
    session: Annotated[Session, Depends(get_session)],
    user: Annotated[AuthUser, Depends(get_current_user)],
) -> KBDocumentOut:
    """Mark a document replaced by a newer one.

    Supersede rather than delete: a determination made under the old SOP is
    still correctly explained by it, and ``llm_calls.kb_chunks_referenced``
    pins content hashes so past calls stay provable.
    """
    doc = _require(session, document_id)
    replacement = _require(session, body.superseded_by_id)
    if replacement.id == doc.id:
        raise HTTPException(status_code=422, detail="a document cannot supersede itself")
    doc.superseded_by_id = replacement.id
    doc.active = False
    record_event(
        event_type="kb.superseded",
        user_id=user.email,
        payload={"kb_document_id": doc.id, "superseded_by_id": replacement.id},
        session=session,
    )
    session.commit()
    invalidate_index()
    session.refresh(doc)
    return _to_out(session, doc)


@router.delete("/documents/{document_id}", status_code=204)
def delete_document(
    document_id: str,
    session: Annotated[Session, Depends(get_session)],
    user: Annotated[AuthUser, Depends(get_current_user)],
) -> None:
    doc = _require(session, document_id)
    session.delete(doc)
    record_event(
        event_type="kb.deleted",
        user_id=user.email,
        payload={"kb_document_id": document_id},
        session=session,
    )
    session.commit()
    invalidate_index()


@router.post("/reindex", status_code=202)
def reindex(background: BackgroundTasks) -> dict:
    """Embed every chunk still missing a vector — e.g. after installing the pack."""
    background.add_task(reindex_all)
    return {"status": "queued"}


@router.get("/capability", response_model=KBCapabilityOut)
def capability(session: Annotated[Session, Depends(get_session)]) -> KBCapabilityOut:
    """Whether retrieval can return anything, and how much is indexed."""
    cap = embedding_capability()
    total = int(session.scalar(select(func.count(KBChunk.id))) or 0)
    embedded = int(
        session.scalar(
            select(func.count(KBChunk.id)).where(KBChunk.embedding.is_not(None))
        )
        or 0
    )
    return KBCapabilityOut(
        retrieval_available=cap.available,
        reason=cap.reason,
        model=cap.model,
        total_chunks=total,
        embedded_chunks=embedded,
        awaiting_embedding=total - embedded,
    )


@router.get("/search", response_model=KBSearchOut)
def search(
    session: Annotated[Session, Depends(get_session)],
    q: str,
) -> KBSearchOut:
    """Preview retrieval: exactly what a check would be given for this query.

    Runs against the ``review`` stage settings, which is what an admin is
    actually asking about.
    """
    hits = retrieve(session, query=q, stage="review")
    return KBSearchOut(
        query=q,
        hits=[
            KBSearchHit(
                chunk_id=h.chunk_id,
                kb_document_id=h.kb_document_id,
                doc_title=h.doc_title,
                heading=h.heading,
                page=h.page,
                score=h.score,
                text=h.text,
            )
            for h in hits
        ],
        injected_block=render_kb_block(hits),
    )


__all__ = ["router"]


# --- "prove exactly what the model saw" -------------------------------------

_context_router = APIRouter(prefix="/llm-calls", tags=["admin", "kb"])


class ResolvedSection(BaseModel):
    section_id: str
    citation: str
    body: str


class ResolvedChunk(BaseModel):
    chunk_id: str
    kb_document_id: str
    content_sha256: str
    score: float | None = None
    doc_title: str | None = None
    heading: str | None = None
    text: str | None = None
    #: False when the chunk row is gone or its text has changed since the call.
    #: An honest "we cannot show you this any more" beats showing current text
    #: and implying it is what the model saw.
    verifiable: bool = True
    note: str | None = None


class CallContextOut(BaseModel):
    """Everything that went into one LLM call besides the submission itself.

    This is the endpoint that makes `llm_calls.kb_chunks_referenced` mean
    something. A column recording chunk ids is a promise; being able to resolve
    them back to text, with a hash check proving the text has not changed, is a
    capability.
    """

    llm_call_id: str
    prompt_id: str
    prompt_version: str
    house_style_version: str | None
    steer_hash: str | None
    steer_round: int | None
    example_set_version: str | None
    sections: list[ResolvedSection]
    kb_chunks: list[ResolvedChunk]


@_context_router.get("/{llm_call_id}/context", response_model=CallContextOut)
def call_context(
    llm_call_id: str,
    session: Annotated[Session, Depends(get_session)],
) -> CallContextOut:
    from corpus.loader import SectionNotFound, load_section
    from db.models import LLMCall

    call = session.get(LLMCall, llm_call_id)
    if call is None:
        raise HTTPException(status_code=404, detail=f"llm call {llm_call_id} not found")

    sections: list[ResolvedSection] = []
    for section_id in call.sections_referenced or []:
        try:
            section = load_section(section_id)
        except (SectionNotFound, FileNotFoundError):
            continue
        sections.append(
            ResolvedSection(
                section_id=section.section_id,
                citation=section.citation,
                body=section.body,
            )
        )

    chunks: list[ResolvedChunk] = []
    for ref in call.kb_chunks_referenced or []:
        row = session.get(KBChunk, ref.get("chunk_id"))
        if row is None:
            chunks.append(
                ResolvedChunk(
                    chunk_id=ref.get("chunk_id", ""),
                    kb_document_id=ref.get("kb_document_id", ""),
                    content_sha256=ref.get("content_sha256", ""),
                    score=ref.get("score"),
                    verifiable=False,
                    note="The source chunk has been deleted. The recorded hash "
                    "still identifies what was sent.",
                )
            )
            continue
        matches = row.content_sha256 == ref.get("content_sha256")
        doc = session.get(KBDocument, row.kb_document_id)
        chunks.append(
            ResolvedChunk(
                chunk_id=row.id,
                kb_document_id=row.kb_document_id,
                content_sha256=ref.get("content_sha256", ""),
                score=ref.get("score"),
                doc_title=doc.title if doc else None,
                heading=row.heading,
                text=row.text if matches else None,
                verifiable=matches,
                note=None
                if matches
                else "This chunk's text has changed since the call. The text "
                "shown to the model is not recoverable; only its hash is.",
            )
        )

    return CallContextOut(
        llm_call_id=call.id,
        prompt_id=call.prompt_id,
        prompt_version=call.prompt_version,
        house_style_version=call.house_style_version,
        steer_hash=call.steer_hash,
        steer_round=call.steer_round,
        example_set_version=call.example_set_version,
        sections=sections,
        kb_chunks=chunks,
    )


context_router = _context_router
__all__ = ["context_router", "router"]
