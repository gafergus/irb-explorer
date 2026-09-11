"""A document the model cannot read counts as missing, like a removed one.

The same rule `tests/api/test_document_removal.py` pins for removal, applied
to the other way a document can be attached but unreadable: de-identification
did not finish. `submission_text.assemble_submission_text` reads only
`deid_status == done` documents -- correctly, since anything else may still
carry PHI -- so a failed or pending document is not in front of the model.

Found 2026-09-10, when a 1,118,934-character protocol exceeded spaCy's limit
and was excluded from the review text while the required-docs check went on
counting it as attached. Chunking (`deidentify.presidio_pass`) removes that
particular cause; this is the half that says what happens when a document is
unreadable for any of the other reasons.
"""

from __future__ import annotations

import pytest
from llm_stub import seed_submission

from db.models import DeidStatus, Document, DocumentKind
from db.session import SessionLocal
from submission_text import readable_document_kinds
from triage.document_requirements import evaluate_requirements


@pytest.fixture
def study_with_documents() -> tuple[str, dict[str, str]]:
    submission_id = seed_submission(
        [
            (DocumentKind.PROTOCOL, "protocol.pdf", "The protocol text."),
            (DocumentKind.CONSENT, "icf.pdf", "The consent text."),
        ]
    )
    with SessionLocal() as session:
        docs = {
            kind: doc_id
            for doc_id, kind in session.query(Document.id, Document.kind)
            .filter(Document.submission_id == submission_id)
            .all()
        }
    return submission_id, docs


def _kinds_the_review_counts(submission_id: str) -> list[str]:
    with SessionLocal() as session:
        return readable_document_kinds(session, submission_id)


def test_a_document_whose_deidentification_failed_is_not_counted_as_present(
    study_with_documents,
) -> None:
    submission_id, docs = study_with_documents
    assert "protocol" in _kinds_the_review_counts(submission_id)

    with SessionLocal() as session:
        doc = session.get(Document, docs["protocol"])
        doc.deid_status = DeidStatus.FAILED.value
        session.commit()

    assert "protocol" not in _kinds_the_review_counts(submission_id), (
        "a document the model never saw must not make the review look covered"
    )


def test_a_document_still_being_processed_is_not_counted_either(
    study_with_documents,
) -> None:
    """Pending is not present. It may become present later; it is not now."""
    submission_id, docs = study_with_documents
    with SessionLocal() as session:
        doc = session.get(Document, docs["protocol"])
        doc.deid_status = DeidStatus.RUNNING.value
        session.commit()
    assert "protocol" not in _kinds_the_review_counts(submission_id)


def test_a_document_held_for_human_review_is_not_counted(study_with_documents) -> None:
    """`needs_human_review` means de-identification is not trusted yet, so the
    text is withheld from the model. Counting the document as present would
    claim coverage from exactly the text we declined to send."""
    submission_id, docs = study_with_documents
    with SessionLocal() as session:
        doc = session.get(Document, docs["protocol"])
        doc.deid_status = DeidStatus.NEEDS_HUMAN_REVIEW.value
        session.commit()
    assert "protocol" not in _kinds_the_review_counts(submission_id)


def test_the_requirements_gaps_see_the_same_thing(study_with_documents) -> None:
    """The three read paths move together or the product contradicts itself."""
    submission_id, docs = study_with_documents
    before = evaluate_requirements("convened_other", _kinds_the_review_counts(submission_id))

    with SessionLocal() as session:
        doc = session.get(Document, docs["protocol"])
        doc.deid_status = DeidStatus.FAILED.value
        session.commit()

    after = evaluate_requirements("convened_other", _kinds_the_review_counts(submission_id))
    assert after != before, "a gap the analyst can act on must appear"
