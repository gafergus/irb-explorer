from sqlalchemy.orm import Session

from db.models import Document, DocumentKind, ParseStatus, Submission, SubmissionStatus
from ingest.storage import write_original


def create_submission(session: Session, analyst_id: str | None = None) -> Submission:
    submission = Submission(analyst_id=analyst_id, status=SubmissionStatus.UPLOADED)
    session.add(submission)
    session.flush()
    return submission


def attach_document(
    session: Session,
    submission: Submission,
    *,
    kind: DocumentKind,
    filename: str,
    data: bytes,
) -> Document:
    path = write_original(submission.id, filename, data)
    document = Document(
        submission_id=submission.id,
        kind=kind.value,
        filename=filename,
        original_path=str(path),
        parse_status=ParseStatus.PENDING,
    )
    session.add(document)
    session.flush()
    return document
