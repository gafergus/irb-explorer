import uuid

from sqlalchemy.orm import Session

from db.models import Document, DocumentKind, ParseStatus, Submission
from ingest.storage import write_original
from upload_limits import MAX_DOCUMENT_BYTES
from uploads import UploadRejectedError, safe_filename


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
    if not data:
        raise UploadRejectedError("document is empty")
    if len(data) > MAX_DOCUMENT_BYTES:
        raise UploadRejectedError(f"document is larger than {MAX_DOCUMENT_BYTES} bytes")
    filename = safe_filename(filename)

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
