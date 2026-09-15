import uuid

from sqlalchemy.orm import Session

from db.models import Document, DocumentKind, ParseStatus, Submission
from ingest.storage import write_original


def attach_document(
    session: Session,
    submission: Submission,
    *,
    kind: DocumentKind,
    filename: str,
    data: bytes,
    revision_id: str | None = None,
) -> Document:
    """Store the bytes and add the row. ``revision_id`` marks a document the
    PI sent in response to a contingent determination (migration 0039); it
    is otherwise a document of the submission like any other."""
    # The id is minted here rather than by the column default, because the
    # bytes are keyed on it and they land before the row does.
    document_id = str(uuid.uuid4())
    path = write_original(submission.id, document_id, filename, data)
    document = Document(
        id=document_id,
        submission_id=submission.id,
        kind=kind.value,
        filename=filename,
        original_path=str(path),
        parse_status=ParseStatus.PENDING,
        revision_id=revision_id,
    )
    session.add(document)
    session.flush()
    return document
