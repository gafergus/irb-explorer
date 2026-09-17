"""JSON API for studies — v0.3 top-level intake.

A Study owns one or more Submissions (initial / modification /
continuing_review / rni). Each Submission owns one or more Documents.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Response, UploadFile
from sqlalchemy.orm import Session

from api.downloads import attachment_disposition
from api.schemas import (
    DocumentOut,
    DocumentRemoveIn,
    StageOut,
    StudyClosed,
    StudyCreate,
    StudyCreated,
    StudyDetail,
    StudyPatch,
    StudySummary,
    SubmissionOut,
)
from api.stages import derive_current_stage, get_stages, initialize_stages
from attribution import actor_display_name, attributed_name
from audit.log import record_event
from auth.dependency import AuthUser, get_current_user
from db.models import (
    Document,
    DocumentKind,
    StageApplicability,
    StageName,
    Study,
    StudyStatus,
    Submission,
    SubmissionKind,
    SubmissionStage,
)
from db.session import get_session
from ingest.storage import read_bytes, read_text
from ingest.upload import attach_document
from pipeline import parse_and_deidentify
from upload_limits import MAX_DOCUMENT_BYTES
from uploads import UploadRejectedError, read_capped, safe_filename

router = APIRouter(
    prefix="/api/studies",
    tags=["studies"],
    dependencies=[Depends(get_current_user)],
)


@router.post("", response_model=StudyCreated, status_code=201)
def create_study(
    body: StudyCreate, session: Session = Depends(get_session)
) -> StudyCreated:
    study = Study(
        title=body.title,
        pi_name=body.pi_name,
        description=body.description,
        status=StudyStatus.DRAFT,
    )
    session.add(study)
    session.flush()

    initial = Submission(study_id=study.id, kind=SubmissionKind.INITIAL)
    session.add(initial)
    session.flush()

    initialize_stages(session, initial.id)

    record_event(
        event_type="study.created",
        payload={"study_id": study.id, "initial_submission_id": initial.id},
        session=session,
    )
    session.commit()
    session.refresh(study)

    return StudyCreated(
        id=study.id,
        title=study.title,
        pi_name=study.pi_name,
        description=study.description,
        status=study.status,
        created_at=study.created_at,
        updated_at=study.updated_at,
        initial_submission_id=initial.id,
    )


@router.get("", response_model=list[StudySummary])
def list_studies(
    session: Session = Depends(get_session),
    archived: bool = False,
) -> list[StudySummary]:
    """The studies list. ``archived=true`` returns the archive instead.

    The two sets are disjoint, deliberately: an archived study is out of the
    way, and a list that showed both would defeat the point of archiving it.
    """
    query = session.query(Study)
    query = (
        query.filter(Study.archived_at.is_not(None))
        if archived
        else query.filter(Study.archived_at.is_(None))
    )
    studies = query.order_by(Study.created_at.desc()).all()
    out: list[StudySummary] = []
    for s in studies:
        # current stage is derived from the latest open submission's stages
        latest_sub = max(s.submissions, key=lambda x: x.created_at, default=None)
        current_stage = None
        doc_count = 0
        if latest_sub is not None:
            stages = get_stages(session, latest_sub.id)
            current_stage = derive_current_stage(stages)
            # Removed documents are not counted: the list badge must agree
            # with what the study page shows when it is opened.
            doc_count = sum(
                1
                for sub in s.submissions
                for d in sub.documents
                if d.removed_at is None
            )
        out.append(
            StudySummary(
                id=s.id,
                title=s.title,
                pi_name=s.pi_name,
                protocol_number=s.protocol_number,
                status=s.status,
                document_count=doc_count,
                current_stage=current_stage,
                created_at=s.created_at,
                updated_at=s.updated_at,
                archived_at=s.archived_at,
            )
        )
    return out


@router.post("/{study_id}/archive", response_model=StudyDetail)
def archive_study(
    study_id: str,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(get_current_user),
) -> StudyDetail:
    """Hide a study from the list. Reversible; changes nothing else.

    NOT the same as closing it. Closing anchors the retention clock (SME ask
    G4) and eventually purges documents; archiving is housekeeping and touches
    no stage, determination or clock. Idempotent — archiving an archived study
    is a no-op rather than an error, because the button may be clicked twice.
    """
    study = session.get(Study, study_id)
    if study is None:
        raise HTTPException(status_code=404, detail="study not found")
    if study.archived_at is None:
        study.archived_at = datetime.utcnow()
        record_event(
            event_type="study.archived",
            user_id=user.email,
            user_id_fk=user.id,
            payload={"study_id": study.id},
            session=session,
        )
        session.commit()
        session.refresh(study)
    return get_study(study_id, session)


@router.post("/{study_id}/unarchive", response_model=StudyDetail)
def unarchive_study(
    study_id: str,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(get_current_user),
) -> StudyDetail:
    """Return an archived study to the list. Idempotent."""
    study = session.get(Study, study_id)
    if study is None:
        raise HTTPException(status_code=404, detail="study not found")
    if study.archived_at is not None:
        study.archived_at = None
        record_event(
            event_type="study.unarchived",
            user_id=user.email,
            user_id_fk=user.id,
            payload={"study_id": study.id},
            session=session,
        )
        session.commit()
        session.refresh(study)
    return get_study(study_id, session)


@router.get("/{study_id}", response_model=StudyDetail)
def get_study(
    study_id: str, session: Session = Depends(get_session)
) -> StudyDetail:
    study = session.get(Study, study_id)
    if study is None:
        raise HTTPException(status_code=404, detail="study not found")

    subs_out: list[SubmissionOut] = []
    for sub in sorted(study.submissions, key=lambda x: x.created_at):
        stages = get_stages(session, sub.id)
        subs_out.append(
            SubmissionOut(
                id=sub.id,
                kind=sub.kind,
                status=sub.status,
                submitted_at=sub.submitted_at,
                triage_classification=sub.triage_classification,
                corpus_version=sub.corpus_version,
                created_at=sub.created_at,
                assignee_id=sub.analyst_user_id_fk,
                assignee_name=attributed_name(
                    sub.analyst_user_name, session, sub.analyst_user_id_fk
                ),
                assigned_at=sub.assigned_at,
                documents=[
                    DocumentOut.model_validate(d)
                    for d in sub.documents
                    if d.removed_at is None
                ],
                stages=[StageOut.model_validate(s) for s in stages],
            )
        )

    return StudyDetail(
        id=study.id,
        title=study.title,
        pi_name=study.pi_name,
        protocol_number=study.protocol_number,
        description=study.description,
        status=study.status,
        created_at=study.created_at,
        updated_at=study.updated_at,
        submissions=subs_out,
    )


@router.patch("/{study_id}", response_model=StudyDetail)
def patch_study(
    study_id: str,
    body: StudyPatch,
    session: Session = Depends(get_session),
) -> StudyDetail:
    study = session.get(Study, study_id)
    if study is None:
        raise HTTPException(status_code=404, detail="study not found")

    # The protocol number is the office's own label for the study, not part
    # of what was reviewed — so it is editable while the study is open, at
    # any status. Title, PI and description are what the review was OF, and
    # stay draft-only. A closed study is closed: nothing changes on it. Both
    # refusals come before any write, so a mixed body is refused whole.
    reviewed_fields = (body.title, body.pi_name, body.description)
    if any(f is not None for f in reviewed_fields) and study.status != StudyStatus.DRAFT:
        raise HTTPException(
            status_code=409, detail="study is not draft; edits are blocked"
        )
    if body.protocol_number is not None and study.status == StudyStatus.CLOSED:
        raise HTTPException(status_code=409, detail="study is closed")

    changed: list[str] = []
    if body.protocol_number is not None:
        study.protocol_number = body.protocol_number.strip() or None
        changed.append("protocol_number")
    if body.title is not None:
        study.title = body.title
        changed.append("title")
    if body.pi_name is not None:
        study.pi_name = body.pi_name
        changed.append("pi_name")
    if body.description is not None:
        study.description = body.description
        changed.append("description")

    if changed:
        record_event(
            event_type="study.details_updated",
            payload={"study_id": study.id, "fields_changed": changed},
            session=session,
        )
    session.commit()
    session.refresh(study)
    return get_study(study.id, session)


@router.post(
    "/{study_id}/documents", response_model=DocumentOut, status_code=201
)
async def attach_document_to_study(
    study_id: str,
    background: BackgroundTasks,
    file: UploadFile = File(...),
    kind: str = Form(...),
    session: Session = Depends(get_session),
) -> DocumentOut:
    study = session.get(Study, study_id)
    if study is None:
        raise HTTPException(status_code=404, detail="study not found")
    if study.status != StudyStatus.DRAFT:
        raise HTTPException(
            status_code=409, detail="study is not draft; documents are locked"
        )
    if file.filename is None:
        raise HTTPException(status_code=400, detail="filename required")
    try:
        kind_enum = DocumentKind(kind)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"invalid kind: {kind}") from exc

    try:
        data = read_capped(file.file, MAX_DOCUMENT_BYTES, label="document")
    except UploadRejectedError as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    if not data:
        raise HTTPException(status_code=400, detail="empty upload")
    filename = safe_filename(file.filename)

    # Pick the open submission — initial while drafting.
    submission = next(
        (sub for sub in study.submissions if sub.submitted_at is None), None
    )
    if submission is None:
        raise HTTPException(
            status_code=409, detail="no open submission to attach document to"
        )

    document = attach_document(
        session, submission, kind=kind_enum, filename=filename, data=data
    )
    record_event(
        event_type="study.document_attached",
        payload={
            "study_id": study.id,
            "submission_id": submission.id,
            "document_id": document.id,
            "kind": kind,
        },
        session=session,
    )
    session.commit()
    session.refresh(document)

    background.add_task(parse_and_deidentify, document.id)
    return DocumentOut.model_validate(document)


@router.post(
    "/{study_id}/documents/{document_id}/remove", response_model=DocumentOut
)
def remove_document(
    study_id: str,
    document_id: str,
    body: DocumentRemoveIn,
    user: Annotated[AuthUser, Depends(get_current_user)],
    session: Session = Depends(get_session),
) -> DocumentOut:
    """Take a document off the study without destroying it.

    There was no way to remove a misfiled upload, a superseded consent form,
    or a document attached to the wrong study — it stayed, and stayed in front
    of the model.

    Deletion is not the answer. A document that was in front of the model when
    a finding was made is part of why that finding says what it says, and an
    audit trail whose evidence can be made to disappear is not an audit trail.
    So the row and the bytes both stay, an admin keeps seeing them, and an
    admin can put the document back.

    What removal changes is what the product reads: the document leaves the
    submission text, the required-docs check, and the analyst's view. Those
    have to move together — a document that still counted as present while
    the model could no longer read it would let a review claim coverage from
    something nobody can see.

    Unlike upload, this is not restricted to DRAFT studies: the reason to
    remove a document usually surfaces *during* review, which is exactly when
    the study is no longer draft.
    """
    study = session.get(Study, study_id)
    if study is None:
        raise HTTPException(status_code=404, detail="study not found")

    document = session.get(Document, document_id)
    if document is None or document.submission.study_id != study_id:
        raise HTTPException(
            status_code=404, detail="document not found on this study"
        )
    if document.removed_at is not None:
        raise HTTPException(status_code=409, detail="document already removed")

    document.removed_at = datetime.utcnow()
    document.removed_by_user_id = user.id
    document.removed_by_name = actor_display_name(session, user.id)
    document.removed_reason = (body.reason or "").strip() or None
    record_event(
        event_type="study.document_removed",
        user_id=user.id,
        user_id_fk=user.id,
        submission_id=document.submission_id,
        payload={
            "study_id": study_id,
            "submission_id": document.submission_id,
            "document_id": document.id,
            "kind": document.kind,
            "filename": document.filename,
            "reason": document.removed_reason,
        },
        session=session,
    )
    session.commit()
    session.refresh(document)
    return DocumentOut.model_validate(document)


@router.post("/{study_id}/close", response_model=StudyClosed)
def close_study(
    study_id: str,
    user: Annotated[AuthUser, Depends(get_current_user)],
    session: Session = Depends(get_session),
) -> StudyClosed:
    """Close a study — this starts the OHRP retention clock.

    Per SME answer G4 (2026-06-08), IRB records are retained for 3 years
    after the study closes (45 CFR 46.115(b)); `closed_at` is the anchor
    the retention sweeper measures its post-closure windows from.

    DRAFT studies are closable by design — a study may be abandoned before
    any submission; closure starts its retention clock.  Only CLOSED is
    rejected (409); DRAFT and ACTIVE both transition to CLOSED.

    Reopening a closed study is deliberately out of scope: closure starts
    the retention clock, and reopening would need policy decisions about
    whether the clock restarts, pauses, or voids.
    """
    # OPEN: study reopen semantics
    study = session.get(Study, study_id)
    if study is None:
        raise HTTPException(status_code=404, detail="study not found")
    if study.status == StudyStatus.CLOSED:
        raise HTTPException(status_code=409, detail="study is already closed")

    now = datetime.now(UTC)
    study.status = StudyStatus.CLOSED
    study.closed_at = now
    record_event(
        event_type="study.closed",
        submission_id=None,
        user_id=user.email,
        user_id_fk=user.id,
        payload={"study_id": study.id, "closed_at": now.isoformat()},
        session=session,
    )
    session.commit()
    session.refresh(study)
    return StudyClosed(id=study.id, status=study.status, closed_at=study.closed_at)


@router.post("/{study_id}/submit", response_model=StudyDetail)
def submit_for_review(
    study_id: str, session: Session = Depends(get_session)
) -> StudyDetail:
    study = session.get(Study, study_id)
    if study is None:
        raise HTTPException(status_code=404, detail="study not found")
    if study.status != StudyStatus.DRAFT:
        raise HTTPException(status_code=409, detail="study already submitted")

    submission = next(
        (sub for sub in study.submissions if sub.submitted_at is None), None
    )
    if submission is None or len(submission.documents) == 0:
        raise HTTPException(
            status_code=422, detail="cannot submit: no documents attached"
        )

    now = datetime.utcnow()
    submission.submitted_at = now
    study.status = StudyStatus.ACTIVE

    intake = (
        session.query(SubmissionStage)
        .filter_by(submission_id=submission.id, stage_name=StageName.INTAKE)
        .one()
    )
    intake.applicability = StageApplicability.APPLICABLE
    intake.completed_at = now
    record_event(
        submission_id=submission.id,
        event_type="stage.intake_completed",
        payload={
            "study_id": study.id,
            "submission_id": submission.id,
            "previous_applicability": "applicable",
            "completed_at": now.isoformat(),
        },
        session=session,
    )

    juris = (
        session.query(SubmissionStage)
        .filter_by(submission_id=submission.id, stage_name=StageName.JURISDICTIONAL)
        .one()
    )
    juris.applicability = StageApplicability.APPLICABLE
    juris.entered_at = now
    record_event(
        submission_id=submission.id,
        event_type="stage.juris_entered",
        payload={
            "study_id": study.id,
            "submission_id": submission.id,
            "applicability": "applicable",
            "entered_at": now.isoformat(),
        },
        session=session,
    )

    record_event(
        event_type="study.submitted_for_review",
        payload={"study_id": study.id, "submission_id": submission.id},
        session=session,
    )
    session.commit()
    return get_study(study.id, session)


# --- pulling a document back out ---------------------------------------------
#
# Upload was one-way, the same gap the knowledge base had. An analyst could
# attach a protocol, watch it parse and de-identify, read findings that quote
# it — and never get the file back. On an S3 backend it was unreachable without
# console access.
#
# Three states get three answers, because conflating them is how someone comes
# to believe a document is destroyed when it is merely hidden, or intact when
# its bytes are actually gone:
#
#   * removed      — off the study, still on disk, restorable by an admin.
#                    Downloads normally. Removal governs what the product
#                    READS (see submission_text.py), not whether the file is.
#   * purged       — 410 Gone, not 404. The record exists and the honest answer
#                    is "destroyed on schedule", which is a different fact from
#                    "no such document" and a different conversation with an
#                    auditor.
#   * deidentified — the scrubbed text that was eligible to reach a model, as
#                    .txt. Redaction happens after parsing, so there is no way
#                    back to a PDF; returning the original under a redacted
#                    label would misstate what was scrubbed.

_DOC_MEDIA_TYPES: dict[str, str] = {
    ".pdf": "application/pdf",
    ".docx": (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    ),
    ".doc": "application/msword",
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
    ".rtf": "application/rtf",
}


@router.get("/{study_id}/documents/{document_id}/download")
def download_study_document(
    study_id: str,
    document_id: str,
    user: Annotated[AuthUser, Depends(get_current_user)],
    variant: Literal["original", "deidentified"] = "original",
    session: Session = Depends(get_session),
) -> Response:
    """Return one of a study's documents as a file."""
    document = session.get(Document, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="document not found")
    submission = session.get(Submission, document.submission_id)
    # The study id in the path is checked, not decorative: without this a
    # document id alone would read across studies.
    if submission is None or submission.study_id != study_id:
        raise HTTPException(status_code=404, detail="document not found")

    if document.retention_purged_at is not None:
        raise HTTPException(
            status_code=410,
            detail=(
                "this document's file was destroyed under the retention policy "
                f"on {document.retention_purged_at:%Y-%m-%d}; the record of it "
                "remains in the audit trail"
            ),
        )

    if variant == "deidentified":
        if not document.deidentified_path:
            raise HTTPException(
                status_code=404,
                detail=(
                    "this document has not been de-identified yet; download "
                    "the original instead"
                ),
            )
        raw = read_text(document.deidentified_path)
        try:
            body = (json.loads(raw).get("redacted_text") or raw).encode("utf-8")
        except ValueError:
            # An unparseable blob is still the honest answer to "what did the
            # model see" — serve it rather than dropping it.
            body = raw.encode("utf-8")
        media_type = "text/plain; charset=utf-8"
        filename = f"{Path(document.filename).stem}.deidentified.txt"
    else:
        body = read_bytes(document.original_path)
        media_type = _DOC_MEDIA_TYPES.get(
            Path(document.filename).suffix.lower(), "application/octet-stream"
        )
        filename = document.filename

    record_event(
        event_type="study.document_downloaded",
        user_id=user.email,
        user_id_fk=user.id,
        payload={
            "study_id": study_id,
            "document_id": document.id,
            "kind": document.kind,
            "variant": variant,
            "byte_count": len(body),
        },
        session=session,
    )
    session.commit()

    return Response(
        content=body,
        media_type=media_type,
        headers={
            "Content-Disposition": attachment_disposition(filename)
        },
    )
