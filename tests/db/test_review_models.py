"""Schema + model tests for ReviewCheck and Finding (R5 Task 1)."""
from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime

import pytest
from sqlalchemy import create_engine, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from db.models import (
    Base,
    Document,
    Finding,
    FindingAction,
    FindingStatus,
    ReviewCheck,
    ReviewOutcome,
    Severity,
    Study,
    Submission,
)

# ---------------------------------------------------------------------------
# Enum constant tests
# ---------------------------------------------------------------------------


def test_review_outcome_values() -> None:
    assert {o.value for o in ReviewOutcome} == {
        "pass",
        "fail_major",
        "fail_minor",
        "not_applicable",
    }


def test_finding_status_values() -> None:
    assert {s.value for s in FindingStatus} == {
        "pending",
        "accepted",
        "modified",
        "rejected",
        "needs_pi_clarification",
    }


def test_severity_values() -> None:
    assert {s.value for s in Severity} == {"major", "minor"}


def test_finding_action_values() -> None:
    assert {a.value for a in FindingAction} == {
        "accept",
        "modify",
        "reject",
        "needs_clarification",
    }


# ---------------------------------------------------------------------------
# Migration schema tests (uses isolated_database autouse fixture)
# ---------------------------------------------------------------------------


def test_review_checks_table_exists(isolated_database) -> None:
    """After migrations, review_checks and all expected columns must be present."""
    from db.session import get_engine

    engine = get_engine()
    insp = inspect(engine)
    assert "review_checks" in insp.get_table_names()

    col_names = {c["name"] for c in insp.get_columns("review_checks")}
    expected = {
        "id",
        "submission_id",
        "check_id",
        "outcome",
        "evidence_excerpt",
        "reasoning",
        "confidence",
        "citation_section_id",
        "llm_call_id",
        "prompt_version",
        "created_at",
    }
    assert expected.issubset(col_names), f"Missing columns: {expected - col_names}"


def test_findings_table_exists(isolated_database) -> None:
    """After migrations, findings and all expected columns must be present."""
    from db.session import get_engine

    engine = get_engine()
    insp = inspect(engine)
    assert "findings" in insp.get_table_names()

    col_names = {c["name"] for c in insp.get_columns("findings")}
    expected = {
        "id",
        "submission_id",
        "check_id",
        "review_check_id",
        "severity",
        "status",
        "finding_text",
        "evidence_excerpt",
        "evidence_doc_id",
        "citation_section_id",
        "llm_call_id",
        "modified_text",
        "analyst_reason_code",
        "analyst_user_id",
        "analyst_decided_at",
        "created_at",
    }
    assert expected.issubset(col_names), f"Missing columns: {expected - col_names}"
    # design.md §7 deviation: analyst_notes deliberately omitted (B3 content-free)
    assert "analyst_notes" not in col_names


# ---------------------------------------------------------------------------
# Model round-trip tests (in-memory SQLite, no migrations needed)
# ---------------------------------------------------------------------------


@contextmanager
def _fresh_session() -> Generator[Session, None, None]:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    sess = Session(engine)
    try:
        yield sess
    finally:
        sess.close()


def test_review_check_and_finding_round_trip() -> None:
    """Study → Submission → ReviewCheck → Finding, with doc + review_check FKs."""
    with _fresh_session() as sess:
        study = Study(title="Round-Trip Study", pi_name="Dr. Test")
        sess.add(study)
        sess.flush()

        sub = Submission(study_id=study.id)
        sess.add(sub)
        sess.flush()

        doc = Document(
            submission_id=sub.id,
            kind="protocol",
            filename="protocol.pdf",
            original_path="/tmp/protocol.pdf",
        )
        sess.add(doc)
        sess.flush()

        rc = ReviewCheck(
            submission_id=sub.id,
            check_id="risks_minimized",
            outcome=ReviewOutcome.FAIL_MAJOR,
            evidence_excerpt="No data safety monitoring plan described.",
            reasoning="Required under 45 CFR 46.111(a)(1).",
            confidence="high",
            citation_section_id="45_CFR_46.111(a)(1)",
            prompt_version="review_check_v1",
        )
        sess.add(rc)
        sess.flush()

        finding = Finding(
            submission_id=sub.id,
            check_id="risks_minimized",
            review_check_id=rc.id,
            severity="major",
            status=FindingStatus.PENDING,
            finding_text="The protocol lacks a data safety monitoring plan.",
            evidence_excerpt="No data safety monitoring plan described.",
            evidence_doc_id=doc.id,
            citation_section_id="45_CFR_46.111(a)(1)",
        )
        sess.add(finding)
        sess.commit()

        loaded_rc = sess.query(ReviewCheck).one()
        assert loaded_rc.submission_id == sub.id
        assert loaded_rc.check_id == "risks_minimized"
        assert loaded_rc.outcome == "fail_major"
        assert loaded_rc.citation_section_id == "45_CFR_46.111(a)(1)"
        assert loaded_rc.llm_call_id is None
        assert loaded_rc.prompt_version == "review_check_v1"
        assert loaded_rc.id
        assert isinstance(loaded_rc.created_at, datetime)

        loaded_f = sess.query(Finding).one()
        assert loaded_f.submission_id == sub.id
        assert loaded_f.review_check_id == rc.id
        assert loaded_f.evidence_doc_id == doc.id
        assert loaded_f.severity == "major"
        assert loaded_f.status == "pending"
        assert loaded_f.finding_text == "The protocol lacks a data safety monitoring plan."
        assert loaded_f.id
        assert isinstance(loaded_f.created_at, datetime)
        # analyst fields default to None
        assert loaded_f.modified_text is None
        assert loaded_f.analyst_reason_code is None
        assert loaded_f.analyst_user_id is None
        assert loaded_f.analyst_decided_at is None


def test_review_check_required_docs_no_llm_call() -> None:
    """The deterministic required_docs check writes a row with llm_call_id null."""
    with _fresh_session() as sess:
        study = Study(title="Docs Study", pi_name="Dr. Docs")
        sess.add(study)
        sess.flush()

        sub = Submission(study_id=study.id)
        sess.add(sub)
        sess.flush()

        rc = ReviewCheck(
            submission_id=sub.id,
            check_id="required_docs",
            outcome=ReviewOutcome.PASS,
        )
        sess.add(rc)
        sess.commit()

        loaded = sess.query(ReviewCheck).one()
        assert loaded.check_id == "required_docs"
        assert loaded.outcome == "pass"
        assert loaded.llm_call_id is None


def test_finding_analyst_modify() -> None:
    """Analyst modify disposition fields persist correctly."""
    with _fresh_session() as sess:
        study = Study(title="Modify Study", pi_name="Dr. Modify")
        sess.add(study)
        sess.flush()

        sub = Submission(study_id=study.id)
        sess.add(sub)
        sess.flush()

        rc = ReviewCheck(
            submission_id=sub.id,
            check_id="informed_consent",
            outcome=ReviewOutcome.FAIL_MINOR,
        )
        sess.add(rc)
        sess.flush()

        finding = Finding(
            submission_id=sub.id,
            check_id="informed_consent",
            review_check_id=rc.id,
            severity="minor",
            status=FindingStatus.MODIFIED,
            finding_text="Consent form missing risk language.",
            modified_text="Consent form should describe foreseeable risks.",
            analyst_reason_code="analyst_judgment",
            analyst_decided_at=datetime(2026, 6, 13, 9, 0, 0),
        )
        sess.add(finding)
        sess.commit()

        loaded = sess.query(Finding).one()
        assert loaded.status == "modified"
        assert loaded.modified_text == "Consent form should describe foreseeable risks."
        assert loaded.analyst_reason_code == "analyst_judgment"
        assert loaded.analyst_decided_at == datetime(2026, 6, 13, 9, 0, 0)


def test_review_check_unique_constraint() -> None:
    """A second ReviewCheck for the same (submission, check_id) must raise IntegrityError."""
    with _fresh_session() as sess:
        study = Study(title="Dup Study", pi_name="Dr. Dup")
        sess.add(study)
        sess.flush()

        sub = Submission(study_id=study.id)
        sess.add(sub)
        sess.flush()

        sess.add(
            ReviewCheck(
                submission_id=sub.id,
                check_id="risks_minimized",
                outcome=ReviewOutcome.PASS,
            )
        )
        sess.commit()

        sess.add(
            ReviewCheck(
                submission_id=sub.id,
                check_id="risks_minimized",
                outcome=ReviewOutcome.FAIL_MAJOR,
            )
        )
        with pytest.raises(IntegrityError):
            sess.commit()


def test_review_check_same_submission_different_check_ok() -> None:
    """Different check_id on the same submission is allowed (constraint is composite)."""
    with _fresh_session() as sess:
        study = Study(title="Multi Study", pi_name="Dr. Multi")
        sess.add(study)
        sess.flush()

        sub = Submission(study_id=study.id)
        sess.add(sub)
        sess.flush()

        sess.add(
            ReviewCheck(
                submission_id=sub.id,
                check_id="risks_minimized",
                outcome=ReviewOutcome.PASS,
            )
        )
        sess.add(
            ReviewCheck(
                submission_id=sub.id,
                check_id="informed_consent",
                outcome=ReviewOutcome.PASS,
            )
        )
        sess.commit()
        assert sess.query(ReviewCheck).count() == 2


def test_finding_fk_integrity() -> None:
    """Finding FKs are enforced — an orphaned finding (bad review_check_id) fails."""
    with _fresh_session() as sess:
        conn = sess.connection().connection
        conn.execute("PRAGMA foreign_keys = ON")

        study = Study(title="FK Study", pi_name="Dr. FK")
        sess.add(study)
        sess.flush()

        sub = Submission(study_id=study.id)
        sess.add(sub)
        sess.flush()

        finding = Finding(
            submission_id=sub.id,
            check_id="risks_minimized",
            review_check_id="does-not-exist",
            severity="major",
            status=FindingStatus.PENDING,
            finding_text="Orphan finding.",
        )
        sess.add(finding)
        with pytest.raises(IntegrityError):
            sess.commit()


# ---------------------------------------------------------------------------
# Catalog-pinning tests — enum values stay in sync with suggestion_catalog.yaml
# ---------------------------------------------------------------------------


def test_review_outcome_matches_catalog_check_outcome_codes() -> None:
    """ReviewOutcome must equal the outcome_codes of review.check.risks_minimized.

    A rename or addition to either the enum or the catalog becomes visible in CI.
    """
    from telemetry.catalog import load_catalog

    catalog = load_catalog()
    entry = catalog.suggestions["review.check.risks_minimized"]
    assert {o.value for o in ReviewOutcome} == set(entry.outcome_codes)


def test_finding_action_is_subset_of_catalog_disposition_actions() -> None:
    """FindingAction is a purposeful subset of catalog.disposition_actions.

    override is a Stage 2 gate-decision semantic only; it is intentionally
    excluded from finding disposition.
    """
    from telemetry.catalog import load_catalog

    catalog = load_catalog()
    assert {a.value for a in FindingAction} <= set(catalog.disposition_actions)
