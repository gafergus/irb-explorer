"""Knowledge-base admin API.

    POST   /api/admin/kb/documents                → 202, ingest in background
    GET    /api/admin/kb/documents                → list + status + chunk counts
    GET    /api/admin/kb/documents/{id}           → detail + chunk preview
    POST   /api/admin/kb/documents/{id}/supersede → replace, don't delete
    DELETE /api/admin/kb/documents/{id}
    POST   /api/admin/kb/reindex                  → 202
    GET    /api/admin/kb/capability               → can retrieval run?
    GET    /api/admin/kb/search?q=...             → EXACTLY what would be injected
    GET    /api/admin/kb/documents/{id}/conflicts → where the policy contradicts the regs
    POST   .../conflicts/{cid}/confirm            → keep the notice in retrieval
    POST   .../conflicts/{cid}/dismiss  {reason}  → not a conflict; say why
    POST   /api/admin/kb/documents/{id}/check-conflicts → 202, run the check now

That last route matters more than its size suggests. An admin can type a
question and see the verbatim block a check would be given — which is the
difference between "we have a knowledge base" and "I can show you what it
does". Trust in retrieval comes from being able to look at it.
"""

from __future__ import annotations

import base64
import binascii
import gzip
import hashlib
import io
import json
import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Response,
    UploadFile,
)
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from api.downloads import attachment_disposition
from attribution import actor_display_name, attributed_name
from audit.log import record_event
from auth.dependency import AuthUser, get_current_user, require_module_admin
from auth.roles import Module
from corpus.loader import SectionNotFound, citation_label
from db.models import (
    INGESTIBLE_KB_KINDS,
    ConflictDisposition,
    DeidStatus,
    KBChunk,
    KBDocument,
    KBDocumentKind,
    KBPolicyConflict,
    ParseStatus,
)
from db.session import get_session
from ingest.storage import read_bytes, read_text, write_kb_original
from kb.conflicts import check_document_conflicts
from kb.embed import EMBEDDING_DIM, EMBEDDING_MODEL_NAME, embedding_capability
from kb.index import invalidate_index
from kb.ingest import ingest_kb_document, reindex_all
from kb.retrieve import render_kb_block, retrieve
from upload_limits import (
    MAX_DOCUMENT_BYTES,
    MAX_KB_BUNDLE_BYTES,
    MAX_KB_BUNDLE_EXPANDED_BYTES,
)
from uploads import UploadRejectedError, read_capped, safe_filename

log = logging.getLogger(__name__)

MAX_KB_BUNDLE_CHUNKS = 100_000
_SHA256_RE = re.compile(r"[0-9a-f]{64}")

router = APIRouter(
    prefix="/kb",
    tags=["admin", "kb"],
    dependencies=[Depends(require_module_admin(Module.IRB_REVIEW))],
)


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
    #: The regulation-conflict check (SME round two, item 2). Three counts
    #: rather than one, because they answer different questions: open is
    #: what needs a decision, confirmed is what retrieval still calls out,
    #: dismissed is what an administrator said was not a conflict. The
    #: status says whether the counts are complete -- `capped`,
    #: `unavailable` and `failed` each mean they may not be.
    conflict_check_status: str = "pending"
    conflict_check_detail: str | None = None
    open_conflict_count: int = 0
    confirmed_conflict_count: int = 0
    dismissed_conflict_count: int = 0


class KBConflictOut(BaseModel):
    """One place a passage of this document contradicts the regulation."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    kb_chunk_id: str
    kb_document_id: str
    section_id: str
    #: The human citation (``45 CFR 46.110``), resolved through the corpus
    #: loader. The raw id stays for linking; the label is what a person reads.
    citation: str
    kind: str
    policy_quote: str
    regulation_quote: str
    rationale: str
    detected_at: datetime
    corpus_version: str
    disposition: str
    dispositioned_by_name: str | None
    dispositioned_at: datetime | None
    dismissal_reason: str | None
    chunk_heading: str | None = None
    chunk_seq: int | None = None


class DismissConflictIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=2000)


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


def _conflict_counts(session: Session, document_id: str) -> dict[str, int]:
    rows = session.execute(
        select(KBPolicyConflict.disposition, func.count(KBPolicyConflict.id))
        .where(KBPolicyConflict.kb_document_id == document_id)
        .group_by(KBPolicyConflict.disposition)
    ).all()
    return {disposition: int(count) for disposition, count in rows}


def _to_out(session: Session, doc: KBDocument) -> KBDocumentOut:
    total, embedded = _counts(session, doc.id)
    out = KBDocumentOut.model_validate(doc)
    out.chunk_count = total
    out.embedded_count = embedded
    by_disposition = _conflict_counts(session, doc.id)
    out.open_conflict_count = by_disposition.get(ConflictDisposition.OPEN.value, 0)
    out.confirmed_conflict_count = by_disposition.get(
        ConflictDisposition.CONFIRMED.value, 0
    )
    out.dismissed_conflict_count = by_disposition.get(
        ConflictDisposition.DISMISSED.value, 0
    )
    return out


def _conflict_out(session: Session, row: KBPolicyConflict) -> KBConflictOut:
    try:
        citation = citation_label(row.section_id)
    except SectionNotFound:
        # Written against a corpus that had it. The id still says which.
        citation = row.section_id
    chunk = session.get(KBChunk, row.kb_chunk_id)
    return KBConflictOut(
        id=row.id,
        kb_chunk_id=row.kb_chunk_id,
        kb_document_id=row.kb_document_id,
        section_id=row.section_id,
        citation=citation,
        kind=row.kind,
        policy_quote=row.policy_quote,
        regulation_quote=row.regulation_quote,
        rationale=row.rationale,
        detected_at=row.detected_at,
        corpus_version=row.corpus_version,
        disposition=row.disposition,
        dispositioned_by_name=attributed_name(
            row.dispositioned_by_name, session, row.dispositioned_by
        ),
        dispositioned_at=row.dispositioned_at,
        dismissal_reason=row.dismissal_reason,
        chunk_heading=chunk.heading if chunk else None,
        chunk_seq=chunk.seq if chunk else None,
    )


def _require_conflict(
    session: Session, document_id: str, conflict_id: str
) -> KBPolicyConflict:
    _require(session, document_id)
    row = session.get(KBPolicyConflict, conflict_id)
    if row is None or row.kb_document_id != document_id:
        raise HTTPException(
            status_code=404, detail=f"conflict {conflict_id} not found on this document"
        )
    return row


def _disposition(
    session: Session,
    user: AuthUser,
    row: KBPolicyConflict,
    *,
    to: ConflictDisposition,
    reason: str | None,
) -> KBConflictOut:
    """Record an administrator's decision on a proposed conflict.

    A decision can be changed -- a mistaken dismissal must be recoverable,
    and both directions are audited -- but not repeated: re-confirming a
    confirmed row would write an event that records nothing happening.
    """
    if row.disposition == to.value:
        raise HTTPException(
            status_code=409, detail=f"this conflict is already {to.value}"
        )
    row.disposition = to.value
    row.dispositioned_by = user.id
    row.dispositioned_by_name = actor_display_name(session, user.id)
    row.dispositioned_at = datetime.utcnow()
    row.dismissal_reason = reason
    # A literal payload, so the redaction scan can read every key: `reason`
    # is null on a confirmation and the administrator's words on a dismissal.
    record_event(
        event_type=(
            "kb.conflict_confirmed"
            if to is ConflictDisposition.CONFIRMED
            else "kb.conflict_dismissed"
        ),
        user_id=user.email,
        user_id_fk=user.id,
        payload={
            "conflict_id": row.id,
            "kb_document_id": row.kb_document_id,
            "section_id": row.section_id,
            "kind": row.kind,
            "reason": reason,
        },
        session=session,
    )
    session.commit()
    session.refresh(row)
    return _conflict_out(session, row)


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
    try:
        data = read_capped(file.file, MAX_DOCUMENT_BYTES, label="knowledge-base document")
    except UploadRejectedError as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    if not data:
        raise HTTPException(status_code=422, detail="empty upload")

    title = title.strip()
    if not title or len(title) > 255:
        raise HTTPException(status_code=422, detail="title must be 1 to 255 characters")
    try:
        parsed_effective_date = (
            datetime.fromisoformat(effective_date) if effective_date else None
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="invalid effective date") from exc

    doc = KBDocument(
        title=title,
        kind=kind.value,
        filename=safe_filename(file.filename),
        original_path="",
        uploaded_by=user.id,
        uploaded_by_name=actor_display_name(session, user.id),
        effective_date=parsed_effective_date,
    )
    session.add(doc)
    session.flush()
    doc.original_path = write_kb_original(doc.id, doc.filename, data)
    record_event(
        event_type="kb.uploaded",
        user_id=user.email,
        user_id_fk=user.id,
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
        user_id_fk=user.id,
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
        user_id_fk=user.id,
        payload={"kb_document_id": document_id},
        session=session,
    )
    session.commit()
    invalidate_index()


@router.get("/documents/{document_id}/conflicts", response_model=list[KBConflictOut])
def list_conflicts(
    document_id: str,
    session: Annotated[Session, Depends(get_session)],
) -> list[KBConflictOut]:
    """Where this document's policy contradicts the regulation.

    SME round two, item 2 (2026-09-14): "if policies/KB conflict with the
    regs, VIA will call out the inconsistencies." Open first, then confirmed,
    then dismissed; within each, in the order the passages appear.
    """
    _require(session, document_id)
    rows = session.scalars(
        select(KBPolicyConflict)
        .join(KBChunk, KBPolicyConflict.kb_chunk_id == KBChunk.id)
        .where(KBPolicyConflict.kb_document_id == document_id)
        .order_by(KBChunk.seq, KBPolicyConflict.section_id)
    ).all()
    order = {
        ConflictDisposition.OPEN.value: 0,
        ConflictDisposition.CONFIRMED.value: 1,
        ConflictDisposition.DISMISSED.value: 2,
    }
    ranked = sorted(rows, key=lambda r: order.get(r.disposition, 3))
    return [_conflict_out(session, r) for r in ranked]


@router.post(
    "/documents/{document_id}/conflicts/{conflict_id}/confirm",
    response_model=KBConflictOut,
)
def confirm_conflict(
    document_id: str,
    conflict_id: str,
    session: Annotated[Session, Depends(get_session)],
    user: Annotated[AuthUser, Depends(get_current_user)],
) -> KBConflictOut:
    """Yes, this is a conflict: keep calling it out wherever the passage is retrieved."""
    row = _require_conflict(session, document_id, conflict_id)
    return _disposition(
        session, user, row, to=ConflictDisposition.CONFIRMED, reason=None
    )


@router.post(
    "/documents/{document_id}/conflicts/{conflict_id}/dismiss",
    response_model=KBConflictOut,
)
def dismiss_conflict(
    document_id: str,
    conflict_id: str,
    body: DismissConflictIn,
    session: Annotated[Session, Depends(get_session)],
    user: Annotated[AuthUser, Depends(get_current_user)],
) -> KBConflictOut:
    """Not a conflict -- and why. The notice stops rendering; the row stays."""
    reason = body.reason.strip()
    if not reason:
        raise HTTPException(status_code=422, detail="a dismissal needs a reason")
    row = _require_conflict(session, document_id, conflict_id)
    return _disposition(
        session, user, row, to=ConflictDisposition.DISMISSED, reason=reason
    )


@router.post("/documents/{document_id}/check-conflicts", status_code=202)
def check_conflicts(
    document_id: str,
    background: BackgroundTasks,
    session: Annotated[Session, Depends(get_session)],
) -> dict:
    """Run the regulation-conflict check on one document, now.

    The check runs on its own at the end of ingest and after a bundle import,
    and each of those leaves a status that says why it stopped. This is the
    way back from every one of them: install the embedding pack after an
    ``unavailable``, raise the cap after a ``capped``, or simply re-run a
    ``failed``. Re-checking is cheap — the gateway serves a passage it has
    already seen from its recorded answer — and never re-opens a conflict an
    administrator has decided.
    """
    _require(session, document_id)
    background.add_task(check_document_conflicts, document_id)
    return {"status": "queued"}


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
    hits = retrieve(session, query=q, stage="review").chunks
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

_context_router = APIRouter(
    prefix="/llm-calls",
    tags=["admin", "kb"],
    dependencies=[Depends(require_module_admin(Module.IRB_REVIEW))],
)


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


# --- download ---------------------------------------------------------------
#
# Upload was one-way. An admin could add an SOP, browse its chunks, supersede
# it and delete it — but never get the file back. For a store whose purpose is
# institutional record-keeping that is a real gap: "which version of the SOP
# was loaded in May?" had no answer through the product, and on an S3 backend
# no answer at all short of console access.
#
# Two variants, because they answer different questions. `original` is what the
# institution handed us, byte for byte. `deidentified` is the text that was
# actually eligible to reach a model — served as .txt, because the redaction
# happens after parsing and there is no way back to a PDF. Returning the
# original under a "de-identified" label would misrepresent what was scrubbed,
# so that path serves text or nothing.

#: Extension → media type. Anything unlisted downloads as a binary blob, which
#: is correct rather than a guess.
_MEDIA_TYPES: dict[str, str] = {
    ".pdf": "application/pdf",
    ".docx": (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    ),
    ".doc": "application/msword",
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
    ".rtf": "application/rtf",
}


def _deidentified_text(raw: str) -> str:
    """Render the stored de-identification blob as readable text.

    ``kb.ingest`` writes ``{"sections": [{heading, page, redacted_text}], ...}``.
    Anything else is served as-is rather than dropped — a blob this function
    cannot parse is still the honest answer to "what did the model see".
    """
    try:
        blob = json.loads(raw)
    except ValueError:
        return raw
    sections = blob.get("sections")
    if not isinstance(sections, list):
        return raw
    parts: list[str] = []
    for section in sections:
        if not isinstance(section, dict):
            continue
        heading = section.get("heading")
        page = section.get("page")
        if heading:
            parts.append(f"## {heading}" + (f"  (p. {page})" if page else ""))
        text = section.get("redacted_text") or ""
        if text:
            parts.append(text)
    return "\n\n".join(parts) if parts else raw


@router.get("/documents/{document_id}/download")
def download_document(
    document_id: str,
    session: Annotated[Session, Depends(get_session)],
    user: Annotated[AuthUser, Depends(get_current_user)],
    variant: Literal["original", "deidentified"] = "original",
) -> Response:
    """Return a knowledge-base document as a file.

    Audit-logged like every other egress from the record: an SOP leaving the
    system is the same class of event as an audit-trail export.
    """
    doc = session.get(KBDocument, document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="document not found")

    if variant == "deidentified":
        if not doc.deidentified_path:
            raise HTTPException(
                status_code=404,
                detail=(
                    "this document has not been de-identified yet; "
                    "download the original instead"
                ),
            )
        body = _deidentified_text(read_text(doc.deidentified_path)).encode("utf-8")
        media_type = "text/plain; charset=utf-8"
        filename = f"{Path(doc.filename).stem}.deidentified.txt"
    else:
        body = read_bytes(doc.original_path)
        media_type = _MEDIA_TYPES.get(
            Path(doc.filename).suffix.lower(), "application/octet-stream"
        )
        filename = doc.filename

    record_event(
        event_type="kb.downloaded",
        user_id=user.email,
        user_id_fk=user.id,
        payload={
            "kb_document_id": doc.id,
            "variant": variant,
            "byte_count": len(body),
        },
        session=session,
    )
    session.commit()

    return Response(
        content=body,
        media_type=media_type,
        headers={"Content-Disposition": attachment_disposition(filename)},
    )


# --- ingest bundles: export the expensive part, import it for free -----------
#
# Ingesting a real policy manual is not cheap. Tulane's 374-page HRPP SOPs
# parse into 608 sections, and de-identification runs one LLM call per section
# (see kb/ingest.py for why there is no "SOPs aren't PHI" shortcut). That is
# ~600 calls and a couple of hours — repeated on every machine that needs the
# same byte-identical document.
#
# A bundle is that finished work, portable: de-identified chunks, their
# embeddings, and the original file. Import restores the document with no
# parse, no de-identification and no embedding.
#
# The two refusals are the interesting part.
#
# Vectors from two embedding models share a coordinate space only by accident,
# so a bundle built with a different model is rejected rather than imported —
# the failure it would otherwise cause is silent and awful: retrieval that
# still returns four passages, ranked by nothing.
#
# And every chunk carries the content_sha256 that llm_calls.kb_chunks_referenced
# pins. That hash is what lets a reviewer prove what the model saw. If imported
# text does not hash to its recorded value the provenance claim is already
# broken, so the import fails instead of accepting text it cannot vouch for.

#: Bundle format version. Bump when the on-disk shape changes incompatibly.
KB_BUNDLE_VERSION = 1


def _decode_bundle_bytes(value: object, *, label: str, limit: int) -> bytes:
    if not isinstance(value, str):
        raise HTTPException(status_code=422, detail=f"{label} must be base64 text")
    # Four encoded bytes represent at most three decoded bytes. Check before
    # decoding so an oversized field never gets a second large allocation.
    if len(value) > ((limit + 2) // 3) * 4 + 4:
        raise HTTPException(status_code=413, detail=f"{label} is too large")
    try:
        decoded = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status_code=422, detail=f"{label} is not valid base64") from exc
    if len(decoded) > limit:
        raise HTTPException(status_code=413, detail=f"{label} is too large")
    return decoded


def _expand_bundle(raw: bytes) -> bytes:
    if raw[:2] != b"\x1f\x8b":
        return raw
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as compressed:
            return read_capped(
                compressed,
                MAX_KB_BUNDLE_EXPANDED_BYTES,
                label="expanded knowledge-base bundle",
            )
    except UploadRejectedError as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    except (OSError, EOFError) as exc:
        raise HTTPException(
            status_code=422,
            detail=f"this file looks gzipped but could not be opened: {exc}",
        ) from exc


class KBBundleImported(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    title: str
    chunk_count: int
    embedded_count: int
    parse_status: str
    deid_status: str


@router.get("/documents/{document_id}/bundle")
def export_bundle(
    document_id: str,
    session: Annotated[Session, Depends(get_session)],
    user: Annotated[AuthUser, Depends(get_current_user)],
) -> Response:
    """Download a finished ingest as one gzipped JSON file."""
    doc = session.get(KBDocument, document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="document not found")

    chunks = (
        session.query(KBChunk)
        .filter_by(kb_document_id=doc.id)
        .order_by(KBChunk.seq)
        .all()
    )
    models = {c.embedding_model for c in chunks if c.embedding_model}
    if len(models) > 1:
        raise HTTPException(
            status_code=409,
            detail=(
                "this document's chunks were embedded by more than one model "
                f"({sorted(models)}); re-index it before exporting"
            ),
        )

    original_b64 = ""
    if doc.original_path:
        try:
            original_b64 = base64.b64encode(read_bytes(doc.original_path)).decode()
        except (OSError, ValueError):
            # A purged or missing blob must not block export of the expensive
            # part. The bundle simply imports without a downloadable original.
            log.warning("kb bundle: original unreadable for %s", doc.id)

    payload = {
        "bundle_version": KB_BUNDLE_VERSION,
        "embedding_model": next(iter(models), None),
        "exported_at": datetime.utcnow().isoformat(),
        "document": {
            "title": doc.title,
            "kind": doc.kind,
            "filename": doc.filename,
            "effective_date": (
                doc.effective_date.isoformat() if doc.effective_date else None
            ),
            "parse_status": doc.parse_status,
            "deid_status": doc.deid_status,
        },
        "original_b64": original_b64,
        "chunks": [
            {
                "seq": c.seq,
                "heading": c.heading,
                "page": c.page,
                "text": c.text,
                "content_sha256": c.content_sha256,
                "char_count": c.char_count,
                "embedding": (
                    base64.b64encode(c.embedding).decode() if c.embedding else None
                ),
                "embedding_dim": c.embedding_dim,
                "embedding_model": c.embedding_model,
                "embedding_model_version": c.embedding_model_version,
            }
            for c in chunks
        ],
    }
    body = gzip.compress(json.dumps(payload).encode("utf-8"))

    record_event(
        event_type="kb.bundle_exported",
        user_id=user.email,
        user_id_fk=user.id,
        payload={
            "kb_document_id": doc.id,
            "chunk_count": len(chunks),
            "byte_count": len(body),
        },
        session=session,
    )
    session.commit()

    filename = f"{Path(doc.filename).stem}.kbbundle.json.gz"
    return Response(
        content=body,
        media_type="application/gzip",
        headers={"Content-Disposition": attachment_disposition(filename)},
    )


@router.post("/documents/import", status_code=201, response_model=KBBundleImported)
def import_bundle(
    background: BackgroundTasks,
    session: Annotated[Session, Depends(get_session)],
    user: Annotated[AuthUser, Depends(get_current_user)],
    file: Annotated[UploadFile, File()],
) -> KBBundleImported:
    """Restore a bundle produced by ``GET .../bundle``. No re-ingest.

    No re-ingest is not no check. A bundle carries the parse, the
    de-identification and the vectors — the finished work that is expensive
    to redo — but whether this institution's policy contradicts the
    regulation is asked of every document that enters the knowledge base,
    and an import is one way in. The check is queued the way ingest is
    (functional test W3, 2026-09-15: it was never queued, and the document
    said ``pending`` for a check that was never going to run). With no
    embedding pack it lands on ``unavailable`` with the reason, and
    ``POST .../check-conflicts`` runs it once the pack is installed.
    """
    try:
        raw = read_capped(file.file, MAX_KB_BUNDLE_BYTES, label="knowledge-base bundle")
    except UploadRejectedError as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    if not raw:
        raise HTTPException(status_code=422, detail="empty upload")

    # Gzipped or not — take it either way.
    #
    # Requiring gzip looked free and was not. Safari decompresses .gz on
    # download, and several mail clients and transfer tools do the same, so the
    # file a colleague actually receives is often plain `…kbbundle.json`, which
    # the import then refused for no reason the user could act on. The
    # compression was never earning much either: 4.7 MB against 7.2 MB on the
    # Tulane manual, because the bulk of a bundle is base64 and base64 does not
    # compress.
    raw = _expand_bundle(raw)
    try:
        payload = json.loads(raw)
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail=(
                "This is not a knowledge-base bundle. A bundle is the finished "
                "work exported from another install, named like "
                "'<name>.kbbundle.json.gz' (or .json). To add a source "
                "document such as a PDF or Word file, use Upload above "
                f"instead. ({exc})"
            ),
        ) from exc

    if not isinstance(payload, dict):
        raise HTTPException(status_code=422, detail="bundle root must be a JSON object")
    if payload.get("bundle_version") != KB_BUNDLE_VERSION:
        raise HTTPException(
            status_code=422,
            detail=(
                f"bundle version {payload.get('bundle_version')!r} is not "
                f"supported (this build reads version {KB_BUNDLE_VERSION})"
            ),
        )

    bundle_model = payload.get("embedding_model")
    if bundle_model and bundle_model != EMBEDDING_MODEL_NAME:
        raise HTTPException(
            status_code=422,
            detail=(
                f"bundle was embedded with {bundle_model!r} but this install "
                f"uses {EMBEDDING_MODEL_NAME!r}. Vectors from different "
                "embedding models are not comparable; re-ingest the source "
                "document instead."
            ),
        )

    meta = payload.get("document") or {}
    if not isinstance(meta, dict):
        raise HTTPException(status_code=422, detail="bundle document must be an object")
    kind = meta.get("kind", KBDocumentKind.SOP.value)
    if not isinstance(kind, str) or kind not in INGESTIBLE_KB_KINDS:
        raise HTTPException(
            status_code=422, detail=f"kind {kind!r} may not be imported"
        )

    chunks = payload.get("chunks") or []
    if not isinstance(chunks, list):
        raise HTTPException(status_code=422, detail="bundle chunks must be a list")
    if len(chunks) > MAX_KB_BUNDLE_CHUNKS:
        raise HTTPException(
            status_code=413,
            detail=f"bundle contains more than {MAX_KB_BUNDLE_CHUNKS} chunks",
        )
    validated_chunks: list[tuple[dict, bytes | None]] = []
    seen_sequences: set[int] = set()
    for c in chunks:
        if not isinstance(c, dict):
            raise HTTPException(status_code=422, detail="each bundle chunk must be an object")
        seq = c.get("seq")
        if isinstance(seq, bool) or not isinstance(seq, int) or seq < 0:
            raise HTTPException(status_code=422, detail="chunk seq must be a non-negative integer")
        if seq in seen_sequences:
            raise HTTPException(status_code=422, detail=f"duplicate chunk seq {seq}")
        seen_sequences.add(seq)
        text = c.get("text", "")
        if not isinstance(text, str):
            raise HTTPException(status_code=422, detail=f"chunk {seq} text must be a string")
        expected = c.get("content_sha256")
        if not isinstance(expected, str) or _SHA256_RE.fullmatch(expected) is None:
            raise HTTPException(status_code=422, detail=f"chunk {seq} has an invalid content hash")
        if hashlib.sha256(text.encode("utf-8")).hexdigest() != expected:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"chunk {c.get('seq')} does not match its recorded content "
                    "hash; the bundle has been altered and its provenance "
                    "cannot be shown"
                ),
            )
        heading = c.get("heading")
        if heading is not None and (not isinstance(heading, str) or len(heading) > 512):
            raise HTTPException(
                status_code=422,
                detail=f"chunk {seq} heading must be at most 512 characters",
            )
        page = c.get("page")
        if page is not None and (
            isinstance(page, bool) or not isinstance(page, int) or page < 0
        ):
            raise HTTPException(
                status_code=422, detail=f"chunk {seq} page must be a non-negative integer"
            )
        model_version = c.get("embedding_model_version")
        if model_version is not None and (
            not isinstance(model_version, str) or len(model_version) > 32
        ):
            raise HTTPException(
                status_code=422,
                detail=f"chunk {seq} embedding model version is invalid",
            )
        blob = None
        if c.get("embedding") is not None:
            blob = _decode_bundle_bytes(
                c["embedding"], label=f"chunk {seq} embedding", limit=EMBEDDING_DIM * 4
            )
            if c.get("embedding_dim") != EMBEDDING_DIM or len(blob) != EMBEDDING_DIM * 4:
                raise HTTPException(
                    status_code=422,
                    detail=f"chunk {seq} embedding has the wrong dimension",
                )
            if c.get("embedding_model") != EMBEDDING_MODEL_NAME:
                raise HTTPException(
                    status_code=422,
                    detail=f"chunk {seq} embedding model does not match this install",
                )
        elif c.get("embedding_dim") is not None or c.get("embedding_model") is not None:
            raise HTTPException(
                status_code=422,
                detail=f"chunk {seq} has embedding metadata without an embedding",
            )
        validated_chunks.append((c, blob))

    original = b""
    if payload.get("original_b64"):
        original = _decode_bundle_bytes(
            payload["original_b64"], label="bundle original", limit=MAX_DOCUMENT_BYTES
        )

    title = meta.get("title") or "Imported document"
    if not isinstance(title, str) or not title.strip() or len(title.strip()) > 255:
        raise HTTPException(status_code=422, detail="bundle title must be 1 to 255 characters")
    parse_status = meta.get("parse_status") or ParseStatus.DONE.value
    deid_status = meta.get("deid_status") or DeidStatus.DONE.value
    if parse_status != ParseStatus.DONE.value:
        raise HTTPException(status_code=422, detail="bundle parse status must be done")
    if deid_status not in {
        DeidStatus.DONE.value,
        DeidStatus.NEEDS_HUMAN_REVIEW.value,
    }:
        raise HTTPException(status_code=422, detail="bundle de-identification is not finished")
    try:
        parsed_effective_date = (
            datetime.fromisoformat(meta["effective_date"])
            if meta.get("effective_date")
            else None
        )
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="bundle effective date is invalid") from exc

    doc = KBDocument(
        title=title.strip(),
        kind=kind,
        filename=safe_filename(meta.get("filename") if isinstance(meta.get("filename"), str) else None),
        original_path="",
        uploaded_by=user.id,
        uploaded_by_name=actor_display_name(session, user.id),
        effective_date=parsed_effective_date,
        parse_status=parse_status,
        deid_status=deid_status,
    )
    session.add(doc)
    session.flush()

    if original:
        doc.original_path = write_kb_original(doc.id, doc.filename, original)

    embedded = 0
    for c, blob in validated_chunks:
        if blob:
            embedded += 1
        session.add(
            KBChunk(
                kb_document_id=doc.id,
                seq=c["seq"],
                heading=c.get("heading"),
                page=c.get("page"),
                text=c.get("text") or "",
                content_sha256=c.get("content_sha256") or "",
                char_count=len(c.get("text") or ""),
                embedding=blob,
                embedding_dim=c.get("embedding_dim"),
                embedding_model=c.get("embedding_model"),
                embedding_model_version=c.get("embedding_model_version"),
            )
        )

    record_event(
        event_type="kb.bundle_imported",
        user_id=user.email,
        user_id_fk=user.id,
        payload={
            "kb_document_id": doc.id,
            "chunk_count": len(chunks),
            "embedded_count": embedded,
        },
        session=session,
    )
    session.commit()
    # New vectors are in play; the cached index would otherwise miss them.
    invalidate_index()
    session.refresh(doc)
    background.add_task(check_document_conflicts, doc.id)
    return KBBundleImported(
        id=doc.id,
        title=doc.title,
        chunk_count=len(chunks),
        embedded_count=embedded,
        parse_status=doc.parse_status,
        deid_status=doc.deid_status,
    )
