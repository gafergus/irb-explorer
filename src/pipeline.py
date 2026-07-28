"""Background-task pipeline.

Phase 1: parse only. Phase 3: parse → de-identify (Presidio + LLM verification
+ audit log). Phase 10 swaps FastAPI BackgroundTasks for an Arq queue — this
module is the seam.
"""

from __future__ import annotations

import json
import logging

from api.stages import mark_intake_complete
from audit.log import record_event
from db.models import (
    DeidStatus,
    Document,
    ParseStatus,
    Submission,
    SubmissionStatus,
)
from db.session import SessionLocal
from deidentify.llm_verification import verify_with_llm
from deidentify.presidio_pass import deidentify_text
from ingest.storage import (
    open_local_copy,
    read_text,
    write_deidentified,
    write_parsed,
)
from parsing.docling_parser import ParsedDocument
from parsing.router import parse_document

log = logging.getLogger(__name__)


def parse_and_deidentify(document_id: str) -> None:
    """Full Phase 1+3 pipeline for one Document. Safe to call synchronously
    in tests; designed for FastAPI BackgroundTasks in the live web path."""
    parse_document_task(document_id)
    deidentify_document_task(document_id)


def parse_document_task(document_id: str) -> None:
    """Parse a Document by id."""
    with SessionLocal() as session:
        document = session.get(Document, document_id)
        if document is None:
            log.warning("parse_document_task: document %s not found", document_id)
            return
        submission = session.get(Submission, document.submission_id)

        document.parse_status = ParseStatus.PARSING
        if submission is not None:
            submission.status = SubmissionStatus.PARSING
        record_event(
            event_type="parse.start",
            submission_id=document.submission_id,
            payload={"document_id": document.id, "filename": document.filename},
            session=session,
        )
        session.commit()

        try:
            with open_local_copy(document.original_path) as local_pdf:
                parsed = parse_document(local_pdf)
            locator = write_parsed(
                document.submission_id,
                document.id,
                parsed.model_dump_json(indent=2),
            )

            document.parsed_path = locator
            document.parse_status = ParseStatus.DONE
            if submission is not None:
                submission.status = SubmissionStatus.PARSED
            record_event(
                event_type="parse.done",
                submission_id=document.submission_id,
                payload={
                    "document_id": document.id,
                    "section_count": len(parsed.sections),
                    "table_count": len(parsed.tables),
                    "backend": parsed.metadata.get("backend", "unknown"),
                },
                session=session,
            )
            session.commit()
        except Exception as exc:  # pragma: no cover — surfaced to UI
            log.exception("parse failed for document %s", document_id)
            document.parse_status = ParseStatus.FAILED
            document.parse_error = str(exc)[:1000]
            if submission is not None:
                submission.status = SubmissionStatus.FAILED
            record_event(
                event_type="parse.failed",
                submission_id=document.submission_id,
                payload={"document_id": document.id, "error": str(exc)[:500]},
                session=session,
            )
            session.commit()


def deidentify_document_task(document_id: str) -> None:
    """Run Presidio + LLM verification on a parsed Document."""
    with SessionLocal() as session:
        document = session.get(Document, document_id)
        if document is None:
            log.warning("deidentify_document_task: document %s not found", document_id)
            return
        if document.parse_status != ParseStatus.DONE or not document.parsed_path:
            log.info("deidentify skipped: parse not done for document %s", document_id)
            return

        submission = session.get(Submission, document.submission_id)
        document.deid_status = DeidStatus.RUNNING
        if submission is not None:
            submission.status = SubmissionStatus.DEIDENTIFYING
        record_event(
            event_type="deid.start",
            submission_id=document.submission_id,
            payload={"document_id": document.id},
            session=session,
        )
        session.commit()

    try:
        parsed = ParsedDocument.model_validate_json(read_text(document.parsed_path))
        text = parsed.full_text_markdown or "\n\n".join(s.text for s in parsed.sections)

        presidio_result = deidentify_text(text)
        verification = verify_with_llm(
            presidio_result, submission_id=document.submission_id
        )

        locator = write_deidentified(
            document.submission_id,
            document.id,
            json.dumps(
                {
                    "redacted_text": verification.redacted_text,
                    "presidio_spans": [s.model_dump() for s in verification.presidio_spans],
                    "llm_added_spans": [s.model_dump() for s in verification.llm_added_spans],
                    "needs_human_review": verification.needs_human_review,
                    "llm_call_ids": verification.llm_call_ids,
                    "error_message": verification.error_message,
                },
                indent=2,
            ),
        )

        with SessionLocal() as session:
            document = session.get(Document, document_id)
            submission = session.get(Submission, document.submission_id) if document else None
            if document is None:
                return
            document.deidentified_path = locator
            document.presidio_span_count = len(verification.presidio_spans)
            document.llm_added_span_count = len(verification.llm_added_spans)
            if verification.needs_human_review:
                document.deid_status = DeidStatus.NEEDS_HUMAN_REVIEW
                document.deid_error = verification.error_message
                event_type = "deid.needs_human_review"
            else:
                document.deid_status = DeidStatus.DONE
                document.deid_error = None
                event_type = "deid.done"
            if submission is not None:
                submission.status = SubmissionStatus.DEIDENTIFIED
            record_event(
                event_type=event_type,
                submission_id=document.submission_id,
                payload={
                    "document_id": document.id,
                    "presidio_span_count": len(verification.presidio_spans),
                    "llm_added_span_count": len(verification.llm_added_spans),
                    "needs_human_review": verification.needs_human_review,
                    "error_message": verification.error_message,
                },
                session=session,
            )
            # Intake stage closes when de-id finishes (whether done or needs
            # review). Downstream stages stay `pending` until R3 wires the
            # jurisdictional gates.
            mark_intake_complete(session, document.submission_id)
            session.commit()
    except Exception as exc:  # pragma: no cover — surfaced to UI
        log.exception("deidentify failed for document %s", document_id)
        with SessionLocal() as session:
            document = session.get(Document, document_id)
            if document is None:
                return
            document.deid_status = DeidStatus.FAILED
            document.deid_error = str(exc)[:1000]
            record_event(
                event_type="deid.failed",
                submission_id=document.submission_id,
                payload={"document_id": document.id, "error": str(exc)[:500]},
                session=session,
            )
            session.commit()
