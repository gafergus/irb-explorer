"""The admin-only area removed documents go to.

Analysts remove documents from a study; nothing is destroyed. This is where
those documents remain visible, and where an admin can put one back.

Why an admin area rather than a delete: a document that was in front of the
model when a finding was made is part of why that finding says what it says.
An audit trail whose evidence can be made to disappear is not an audit trail,
and "removed by mistake" is a routine event that must not be a permanent one.

Retention is a separate matter and stays separate. The sweeper still purges a
removed document's blobs on schedule, because retention governs how long data
is kept, not who can see it. A removed document that has since been purged
shows here with its bytes gone — which is the honest state, and the reason
`retention_purged_at` is on the wire.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from audit.log import record_event
from auth.dependency import AuthUser, get_current_user, require_module_admin
from auth.roles import Module
from db.models import Document, Study, Submission
from db.session import get_session

router = APIRouter(
    prefix="/documents",
    dependencies=[Depends(require_module_admin(Module.IRB_REVIEW))],
)


class RemovedDocumentOut(BaseModel):
    """A removed document, with enough context to decide about it."""

    id: str
    submission_id: str
    study_id: str
    study_title: str
    kind: str
    filename: str
    created_at: datetime
    removed_at: datetime
    removed_by_user_id: str | None
    #: The attribution snapshot taken when the document was removed. The
    #: screen shows this; the id is kept beside it because it is what the
    #: audit trail joins on, and because a name is not unique.
    removed_by_name: str | None
    removed_reason: str | None
    #: Set once the retention sweeper has purged the blobs. Restoring such a
    #: document restores the record, not the file — say so rather than
    #: implying the bytes come back.
    retention_purged_at: datetime | None


def _rows(session: Session):
    return session.execute(
        select(Document, Study)
        .join(Submission, Document.submission_id == Submission.id)
        .join(Study, Submission.study_id == Study.id)
        .where(Document.removed_at.is_not(None))
        .order_by(Document.removed_at.desc())
    ).all()


@router.get("/removed", response_model=list[RemovedDocumentOut])
def list_removed(
    session: Session = Depends(get_session),
) -> list[RemovedDocumentOut]:
    """Every removed document, newest removal first."""
    return [
        RemovedDocumentOut(
            id=doc.id,
            submission_id=doc.submission_id,
            study_id=study.id,
            study_title=study.title,
            kind=doc.kind,
            filename=doc.filename,
            created_at=doc.created_at,
            removed_at=doc.removed_at,
            removed_by_user_id=doc.removed_by_user_id,
            removed_by_name=doc.removed_by_name,
            removed_reason=doc.removed_reason,
            retention_purged_at=doc.retention_purged_at,
        )
        for doc, study in _rows(session)
    ]


@router.post("/{document_id}/restore", response_model=RemovedDocumentOut)
def restore(
    document_id: str,
    user: Annotated[AuthUser, Depends(get_current_user)],
    session: Session = Depends(get_session),
) -> RemovedDocumentOut:
    """Put a removed document back on its study.

    The restored document re-enters the submission text and the required-docs
    check. It does NOT re-run anything: a review that ran without this
    document still ran without it, and silently changing the inputs under a
    completed review would make the record say something that never happened.
    Re-running is the analyst's decision, taken in the open.
    """
    doc = session.get(Document, document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="document not found")
    if doc.removed_at is None:
        raise HTTPException(status_code=409, detail="document is not removed")

    was_removed_at = doc.removed_at
    doc.removed_at = None
    doc.removed_by_user_id = None
    doc.removed_by_name = None
    doc.removed_reason = None
    record_event(
        event_type="admin.document_restored",
        user_id=user.id,
        user_id_fk=user.id,
        submission_id=doc.submission_id,
        payload={
            "document_id": doc.id,
            "kind": doc.kind,
            "filename": doc.filename,
            "was_removed_at": was_removed_at.isoformat(),
            # A restore whose blobs are already gone restores the record only.
            "blobs_purged": doc.retention_purged_at is not None,
        },
        session=session,
    )
    session.commit()
    session.refresh(doc)

    study = session.get(Study, session.get(Submission, doc.submission_id).study_id)
    return RemovedDocumentOut(
        id=doc.id,
        submission_id=doc.submission_id,
        study_id=study.id,
        study_title=study.title,
        kind=doc.kind,
        filename=doc.filename,
        created_at=doc.created_at,
        removed_at=was_removed_at,
        removed_by_user_id=None,
        removed_by_name=None,
        removed_reason=None,
        retention_purged_at=doc.retention_purged_at,
    )
