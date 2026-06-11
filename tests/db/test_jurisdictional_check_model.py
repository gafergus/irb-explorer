"""Schema + model tests for JurisdictionalCheck (R3 Task 1)."""
from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime

import pytest
from sqlalchemy import create_engine, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from db.models import (
    AnalystAction,
    Base,
    GateName,
    GateResult,
    JurisdictionalCheck,
    Study,
    Submission,
)

# ---------------------------------------------------------------------------
# Enum constant tests
# ---------------------------------------------------------------------------


def test_gate_name_values() -> None:
    assert {g.value for g in GateName} == {
        "is_research",
        "human_subjects",
        "institution_engaged",
    }


def test_gate_result_values() -> None:
    assert {r.value for r in GateResult} == {"yes", "no", "needs_review"}


def test_analyst_action_values() -> None:
    assert {a.value for a in AnalystAction} == {
        "accept",
        "override",
        "needs_clarification",
    }


# ---------------------------------------------------------------------------
# Migration schema test (uses isolated_database autouse fixture)
# ---------------------------------------------------------------------------


def test_jurisdictional_checks_table_exists(isolated_database) -> None:
    """After migrations, the table and all expected columns must be present."""
    from db.session import get_engine

    engine = get_engine()
    insp = inspect(engine)
    assert "jurisdictional_checks" in insp.get_table_names()

    col_names = {c["name"] for c in insp.get_columns("jurisdictional_checks")}
    expected = {
        "id",
        "submission_id",
        "gate",
        "result",
        "evidence_excerpt",
        "reasoning",
        "confidence",
        "citation_section_id",
        "llm_call_id",
        "prompt_version",
        "created_at",
        "analyst_decision",
        "analyst_action",
        "analyst_reason_code",
        "analyst_user_id",
        "analyst_decided_at",
    }
    assert expected.issubset(col_names), f"Missing columns: {expected - col_names}"


# ---------------------------------------------------------------------------
# Model round-trip test (in-memory SQLite, no migrations needed)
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


def test_jurisdictional_check_round_trip() -> None:
    """Create Study → Submission → JurisdictionalCheck, read back."""
    with _fresh_session() as sess:
        study = Study(title="Round-Trip Study", pi_name="Dr. Test")
        sess.add(study)
        sess.flush()

        sub = Submission(study_id=study.id)
        sess.add(sub)
        sess.flush()

        check = JurisdictionalCheck(
            submission_id=sub.id,
            gate=GateName.IS_RESEARCH,
            result=GateResult.YES,
            evidence_excerpt="The study involves systematic collection of data.",
            reasoning="Meets the 45 CFR 46.102(l) definition of research.",
            confidence="high",
            citation_section_id="46.102.l",
            prompt_version="juris_is_research_v1",
        )
        sess.add(check)
        sess.commit()

        loaded = sess.query(JurisdictionalCheck).one()
        assert loaded.submission_id == sub.id
        assert loaded.gate == "is_research"
        assert loaded.result == "yes"
        assert loaded.evidence_excerpt == "The study involves systematic collection of data."
        assert loaded.reasoning == "Meets the 45 CFR 46.102(l) definition of research."
        assert loaded.confidence == "high"
        assert loaded.citation_section_id == "46.102.l"
        assert loaded.prompt_version == "juris_is_research_v1"
        assert loaded.id  # uuid populated
        assert isinstance(loaded.created_at, datetime)
        # analyst fields default to None
        assert loaded.analyst_decision is None
        assert loaded.analyst_action is None
        assert loaded.analyst_reason_code is None
        assert loaded.analyst_user_id is None
        assert loaded.analyst_decided_at is None


def test_jurisdictional_check_analyst_override() -> None:
    """Analyst override fields persist correctly."""
    with _fresh_session() as sess:
        study = Study(title="Override Study", pi_name="Dr. Override")
        sess.add(study)
        sess.flush()

        sub = Submission(study_id=study.id)
        sess.add(sub)
        sess.flush()

        check = JurisdictionalCheck(
            submission_id=sub.id,
            gate=GateName.HUMAN_SUBJECTS,
            result=GateResult.NEEDS_REVIEW,
            analyst_decision=GateResult.YES,
            analyst_action=AnalystAction.OVERRIDE,
            analyst_reason_code="confirmed_human_subjects",
            analyst_decided_at=datetime(2026, 6, 10, 12, 0, 0),
        )
        sess.add(check)
        sess.commit()

        loaded = sess.query(JurisdictionalCheck).one()
        assert loaded.analyst_decision == "yes"
        assert loaded.analyst_action == "override"
        assert loaded.analyst_reason_code == "confirmed_human_subjects"
        assert loaded.analyst_decided_at == datetime(2026, 6, 10, 12, 0, 0)


def test_jurisdictional_check_fk_integrity() -> None:
    """Submission FK is enforced — inserting an orphaned check fails."""
    with _fresh_session() as sess:
        # SQLite enforces FK constraints only when PRAGMA foreign_keys = ON
        conn = sess.connection().connection
        conn.execute("PRAGMA foreign_keys = ON")

        check = JurisdictionalCheck(
            submission_id="does-not-exist",
            gate=GateName.INSTITUTION_ENGAGED,
            result=GateResult.NO,
        )
        sess.add(check)
        with pytest.raises(IntegrityError):
            sess.commit()


def test_multiple_checks_per_submission() -> None:
    """A submission can have one check per gate (three gates total)."""
    with _fresh_session() as sess:
        study = Study(title="Multi-gate Study", pi_name="Dr. Multi")
        sess.add(study)
        sess.flush()

        sub = Submission(study_id=study.id)
        sess.add(sub)
        sess.flush()

        for gate in GateName:
            sess.add(
                JurisdictionalCheck(
                    submission_id=sub.id,
                    gate=gate,
                    result=GateResult.YES,
                )
            )
        sess.commit()

        checks = sess.query(JurisdictionalCheck).all()
        assert len(checks) == 3
        gates_found = {c.gate for c in checks}
        assert gates_found == {g.value for g in GateName}


def test_duplicate_gate_raises_integrity_error() -> None:
    """Inserting a second is_research row for the same submission must raise IntegrityError."""
    with _fresh_session() as sess:
        study = Study(title="Dup-gate Study", pi_name="Dr. Dup")
        sess.add(study)
        sess.flush()

        sub = Submission(study_id=study.id)
        sess.add(sub)
        sess.flush()

        sess.add(
            JurisdictionalCheck(
                submission_id=sub.id,
                gate=GateName.IS_RESEARCH,
                result=GateResult.YES,
            )
        )
        sess.commit()

        sess.add(
            JurisdictionalCheck(
                submission_id=sub.id,
                gate=GateName.IS_RESEARCH,
                result=GateResult.NO,
            )
        )
        with pytest.raises(IntegrityError):
            sess.commit()


# ---------------------------------------------------------------------------
# Catalog-pinning tests — enum values stay in sync with suggestion_catalog.yaml
# ---------------------------------------------------------------------------


def test_gate_name_values_match_catalog_suffixes() -> None:
    """GateName values must equal the juris.gate.* suffixes in suggestion_catalog.yaml.

    If a gate is added to the model it must also appear in the catalog (and
    vice versa) — this test makes a rename or addition visible in CI.
    """
    from telemetry.catalog import load_catalog

    catalog = load_catalog()
    catalog_gate_suffixes = {
        sid[len("juris.gate."):]
        for sid in catalog.suggestions
        if sid.startswith("juris.gate.")
    }
    assert {g.value for g in GateName} == catalog_gate_suffixes


def test_gate_result_values_match_is_research_outcome_codes() -> None:
    """GateResult values must equal the outcome_codes of juris.gate.is_research.

    All three gates share the same ternary outcome set; is_research is the
    canonical reference entry.
    """
    from telemetry.catalog import load_catalog

    catalog = load_catalog()
    entry = catalog.suggestions["juris.gate.is_research"]
    assert {r.value for r in GateResult} == set(entry.outcome_codes)


def test_analyst_action_is_subset_of_catalog_disposition_actions() -> None:
    """AnalystAction is a purposeful subset of catalog.disposition_actions.

    modify and reject belong to Stage 4 finding disposition, not gate
    decisions, so they are intentionally absent from AnalystAction.
    """
    from telemetry.catalog import load_catalog

    catalog = load_catalog()
    assert {a.value for a in AnalystAction} <= set(catalog.disposition_actions)
