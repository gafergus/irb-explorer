"""Schema + model tests for TriageClassification (R4 Task 1)."""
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
    Study,
    Submission,
    TriageAction,
    TriageClassification,
)
from triage.document_requirements import REVIEW_TYPES

# ---------------------------------------------------------------------------
# Enum constant tests
# ---------------------------------------------------------------------------


def test_triage_action_values() -> None:
    assert {a.value for a in TriageAction} == {"accept", "modify"}


# ---------------------------------------------------------------------------
# Migration schema tests (uses isolated_database autouse fixture)
# ---------------------------------------------------------------------------


def test_triage_classifications_table_exists(isolated_database) -> None:
    """After migrations, triage_classifications and all expected columns must be present."""
    from db.session import get_engine

    engine = get_engine()
    insp = inspect(engine)
    assert "triage_classifications" in insp.get_table_names()

    col_names = {c["name"] for c in insp.get_columns("triage_classifications")}
    expected = {
        "id",
        "submission_id",
        "proposed_review_type",
        "subpart_b",
        "subpart_c",
        "subpart_d",
        "evidence_excerpt",
        "reasoning",
        "confidence",
        "llm_call_id",
        "prompt_version",
        "created_at",
        "analyst_review_type",
        "analyst_action",
        "analyst_reason_code",
        "analyst_user_id",
        "analyst_decided_at",
    }
    assert expected.issubset(col_names), f"Missing columns: {expected - col_names}"


def test_studies_closed_at_column_exists(isolated_database) -> None:
    """After migrations, studies.closed_at must be present and nullable."""
    from db.session import get_engine

    engine = get_engine()
    insp = inspect(engine)
    studies_cols = {c["name"]: c for c in insp.get_columns("studies")}
    assert "closed_at" in studies_cols, "studies.closed_at column missing"
    assert studies_cols["closed_at"]["nullable"], "studies.closed_at must be nullable"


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


def test_triage_classification_round_trip() -> None:
    """Create Study → Submission → TriageClassification, read back."""
    with _fresh_session() as sess:
        study = Study(title="Round-Trip Study", pi_name="Dr. Test")
        sess.add(study)
        sess.flush()

        sub = Submission(study_id=study.id)
        sess.add(sub)
        sess.flush()

        tc = TriageClassification(
            submission_id=sub.id,
            proposed_review_type="expedited_other",
            subpart_b=False,
            subpart_c=None,
            subpart_d=True,
            evidence_excerpt="Study involves minimal risk procedures.",
            reasoning="Qualifies under expedited category 6.",
            confidence="high",
            prompt_version="triage_classify_v1",
        )
        sess.add(tc)
        sess.commit()

        loaded = sess.query(TriageClassification).one()
        assert loaded.submission_id == sub.id
        assert loaded.proposed_review_type == "expedited_other"
        assert loaded.subpart_b is False
        assert loaded.subpart_c is None
        assert loaded.subpart_d is True
        assert loaded.evidence_excerpt == "Study involves minimal risk procedures."
        assert loaded.reasoning == "Qualifies under expedited category 6."
        assert loaded.confidence == "high"
        assert loaded.prompt_version == "triage_classify_v1"
        assert loaded.id  # uuid populated
        assert isinstance(loaded.created_at, datetime)
        # analyst fields default to None
        assert loaded.analyst_review_type is None
        assert loaded.analyst_action is None
        assert loaded.analyst_reason_code is None
        assert loaded.analyst_user_id is None
        assert loaded.analyst_decided_at is None


def test_triage_classification_analyst_modify() -> None:
    """Analyst modify action fields persist correctly."""
    with _fresh_session() as sess:
        study = Study(title="Modify Study", pi_name="Dr. Modify")
        sess.add(study)
        sess.flush()

        sub = Submission(study_id=study.id)
        sess.add(sub)
        sess.flush()

        tc = TriageClassification(
            submission_id=sub.id,
            proposed_review_type="exempt",
            analyst_review_type="expedited_other",
            analyst_action=TriageAction.MODIFY,
            analyst_reason_code="analyst_judgment",
            analyst_decided_at=datetime(2026, 6, 11, 9, 0, 0),
        )
        sess.add(tc)
        sess.commit()

        loaded = sess.query(TriageClassification).one()
        assert loaded.analyst_review_type == "expedited_other"
        assert loaded.analyst_action == "modify"
        assert loaded.analyst_reason_code == "analyst_judgment"
        assert loaded.analyst_decided_at == datetime(2026, 6, 11, 9, 0, 0)


def test_triage_classification_unique_constraint() -> None:
    """Inserting a second TriageClassification for the same submission must raise IntegrityError."""
    with _fresh_session() as sess:
        study = Study(title="Dup Study", pi_name="Dr. Dup")
        sess.add(study)
        sess.flush()

        sub = Submission(study_id=study.id)
        sess.add(sub)
        sess.flush()

        sess.add(
            TriageClassification(
                submission_id=sub.id,
                proposed_review_type="exempt",
            )
        )
        sess.commit()

        sess.add(
            TriageClassification(
                submission_id=sub.id,
                proposed_review_type="expedited_other",
            )
        )
        with pytest.raises(IntegrityError):
            sess.commit()


def test_triage_classification_fk_integrity() -> None:
    """Submission FK is enforced — inserting an orphaned classification fails."""
    with _fresh_session() as sess:
        # SQLite enforces FK constraints only when PRAGMA foreign_keys = ON
        conn = sess.connection().connection
        conn.execute("PRAGMA foreign_keys = ON")

        tc = TriageClassification(
            submission_id="does-not-exist",
            proposed_review_type="exempt",
        )
        sess.add(tc)
        with pytest.raises(IntegrityError):
            sess.commit()


def test_study_closed_at_round_trip() -> None:
    """Study.closed_at persists correctly — defaults None, can be set."""
    with _fresh_session() as sess:
        study = Study(title="Closure Study", pi_name="Dr. Close")
        sess.add(study)
        sess.commit()

        loaded = sess.query(Study).one()
        assert loaded.closed_at is None

        closed_ts = datetime(2026, 6, 11, 10, 30, 0)
        loaded.closed_at = closed_ts
        sess.commit()

        reloaded = sess.query(Study).one()
        assert reloaded.closed_at == closed_ts


# ---------------------------------------------------------------------------
# Catalog-pinning tests — enum values stay in sync with suggestion_catalog.yaml
# ---------------------------------------------------------------------------


def test_review_types_match_catalog_triage_outcome_codes() -> None:
    """REVIEW_TYPES must equal the outcome_codes of triage.classification in the catalog.

    If a new review type is added to the model it must also appear in the
    catalog (and vice versa) — this test makes a rename or addition visible in CI.
    """
    from telemetry.catalog import load_catalog

    catalog = load_catalog()
    entry = catalog.suggestions["triage.classification"]
    assert set(REVIEW_TYPES) == set(entry.outcome_codes)


def test_triage_action_is_subset_of_catalog_disposition_actions() -> None:
    """TriageAction is a purposeful subset of catalog.disposition_actions.

    override and needs_clarification are gate-decision semantics (Stage 2);
    reject doesn't apply to a mandatory classification. Only accept and modify
    are intentionally included.
    """
    from telemetry.catalog import load_catalog

    catalog = load_catalog()
    assert {a.value for a in TriageAction} <= set(catalog.disposition_actions)
