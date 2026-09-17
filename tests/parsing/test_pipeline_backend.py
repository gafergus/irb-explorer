"""parse_document_task routes through the backend router."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from db.models import AuditEvent, Document, ParseStatus
from db.session import SessionLocal
from ingest.storage import write_original
from parsing.docling_parser import ParsedDocument


@pytest.fixture()
def seeded_document_id(tmp_path) -> str:
    from db.models import DocumentKind, Study, Submission

    source = tmp_path / "protocol.pdf"
    source.write_bytes(b"%PDF-1.4\n%stub - the parser is monkeypatched in these tests\n")

    with SessionLocal() as session:
        # Submission.study_id is NOT NULL, so a Study must exist first.
        study = Study(title="Test Study", pi_name="Test PI")
        session.add(study)
        session.flush()
        submission = Submission(study_id=study.id, status="received")
        session.add(submission)
        session.flush()
        document = Document(
            submission_id=submission.id,
            kind=DocumentKind.PROTOCOL,
            filename="protocol.pdf",
            original_path="",
            parse_status=ParseStatus.PENDING,
        )
        session.add(document)
        session.flush()
        document.original_path = write_original(
            submission.id,
            document.id,
            document.filename,
            source.read_bytes(),
        )
        session.commit()
        return document.id


def _audit(session, event_type: str) -> AuditEvent | None:
    return session.scalars(
        select(AuditEvent).where(AuditEvent.event_type == event_type)
    ).first()


def test_parse_uses_the_router_and_records_the_backend(monkeypatch, seeded_document_id):
    import pipeline

    monkeypatch.setattr(
        pipeline,
        "parse_document",
        lambda path: ParsedDocument(
            full_text_markdown="text", metadata={"backend": "native"}
        ),
    )
    pipeline.parse_document_task(seeded_document_id)

    with SessionLocal() as session:
        document = session.get(Document, seeded_document_id)
        assert document.parse_status == ParseStatus.DONE
        event = _audit(session, "parse.done")
        assert event is not None
        assert event.payload["backend"] == "native"


def test_parse_failure_still_surfaces_to_the_ui(monkeypatch, seeded_document_id):
    import pipeline

    def boom(path):
        raise RuntimeError("no parser available")

    monkeypatch.setattr(pipeline, "parse_document", boom)
    pipeline.parse_document_task(seeded_document_id)

    with SessionLocal() as session:
        document = session.get(Document, seeded_document_id)
        assert document.parse_status == ParseStatus.FAILED
        assert "no parser available" in document.parse_error
