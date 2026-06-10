"""End-to-end tests for telemetry.emit — the single signal-event chokepoint.

Exercises:
- Happy path: emit writes correct audit_events rows with matching payload.
- Catalog validation failures: ValueError before any DB write.
"""
from __future__ import annotations

import re

import pytest

from db.models import AuditEvent, Study, Submission
from db.session import SessionLocal
from telemetry.models import DispositionAction, SuggestionDispositioned, SuggestionSurfaced
from telemetry.emit import emit_suggestion_surfaced, emit_suggestion_dispositioned


@pytest.fixture()
def db_submission():
    """Create a Study + Submission in the isolated test DB. Returns the submission id."""
    with SessionLocal() as session:
        study = Study(title="Signal Test Study", pi_name="Test PI")
        session.add(study)
        session.flush()
        submission = Submission(study_id=study.id, status="parsed")
        session.add(submission)
        session.commit()
        return submission.id


class TestEmitSuggestionSurfaced:
    def test_happy_path_writes_audit_event(self, db_submission: str) -> None:
        event = SuggestionSurfaced(
            suggestion_id="juris.gate.is_research",
            suggestion_version="0.1.0",
            outcome_code="yes",
            llm_call_id="3fa85f64-5717-4562-b3fc-2c963f66afa6",
            model="claude-sonnet-4-5",
        )
        with SessionLocal() as session:
            emit_suggestion_surfaced(
                session,
                submission_id=db_submission,
                user_id="user-xyz",
                event=event,
            )
            session.commit()

        with SessionLocal() as session:
            rows = (
                session.query(AuditEvent)
                .filter_by(
                    submission_id=db_submission,
                    event_type="signal.suggestion_surfaced",
                )
                .all()
            )
        assert len(rows) == 1
        row = rows[0]
        assert row.user_id == "user-xyz"
        assert row.submission_id == db_submission
        assert row.payload == event.model_dump(mode="json")

    def test_payload_round_trips_exactly(self, db_submission: str) -> None:
        event = SuggestionSurfaced(
            suggestion_id="triage.classification",
            suggestion_version="0.1.0",
            outcome_code="exempt",
        )
        with SessionLocal() as session:
            emit_suggestion_surfaced(
                session,
                submission_id=db_submission,
                user_id=None,
                event=event,
            )
            session.commit()

        with SessionLocal() as session:
            row = (
                session.query(AuditEvent)
                .filter_by(event_type="signal.suggestion_surfaced")
                .one()
            )
        assert row.payload == event.model_dump(mode="json")


class TestEmitSuggestionDispositioned:
    def test_happy_path_writes_audit_event(self, db_submission: str) -> None:
        event = SuggestionDispositioned(
            suggestion_id="juris.gate.human_subjects",
            suggestion_version="0.1.0",
            action=DispositionAction.ACCEPT,
            reason_code="analyst_judgment",
            latency_to_action_ms=1500,
        )
        with SessionLocal() as session:
            emit_suggestion_dispositioned(
                session,
                submission_id=db_submission,
                user_id="analyst-001",
                event=event,
            )
            session.commit()

        with SessionLocal() as session:
            rows = (
                session.query(AuditEvent)
                .filter_by(
                    submission_id=db_submission,
                    event_type="signal.suggestion_dispositioned",
                )
                .all()
            )
        assert len(rows) == 1
        row = rows[0]
        assert row.user_id == "analyst-001"
        assert row.submission_id == db_submission
        assert row.payload == event.model_dump(mode="json")

    def test_payload_round_trips_action_as_string(self, db_submission: str) -> None:
        event = SuggestionDispositioned(
            suggestion_id="triage.classification",
            suggestion_version="0.1.0",
            action=DispositionAction.OVERRIDE,
            reason_code="local_policy",
        )
        with SessionLocal() as session:
            emit_suggestion_dispositioned(
                session,
                submission_id=db_submission,
                user_id=None,
                event=event,
            )
            session.commit()

        with SessionLocal() as session:
            row = (
                session.query(AuditEvent)
                .filter_by(event_type="signal.suggestion_dispositioned")
                .one()
            )
        dumped = event.model_dump(mode="json")
        assert row.payload == dumped
        # Confirm the action value is a plain str in the JSON-serialised payload,
        # not a DispositionAction enum object (item #5).
        assert type(row.payload["action"]) is str
        assert row.payload["action"] == DispositionAction.OVERRIDE.value


class TestCatalogValidationFailures:
    """Validation must fail before any DB write."""

    def test_unknown_suggestion_id_raises(self, db_submission: str) -> None:
        event = SuggestionSurfaced(
            suggestion_id="does.not.exist",
            suggestion_version="0.1.0",
            outcome_code="yes",
        )
        with SessionLocal() as session:
            with pytest.raises(ValueError, match=re.escape("does.not.exist")):
                emit_suggestion_surfaced(
                    session,
                    submission_id=db_submission,
                    user_id=None,
                    event=event,
                )
            # Strengthen: assert nothing written within the same session (item #8).
            count = (
                session.query(AuditEvent)
                .filter_by(event_type="signal.suggestion_surfaced")
                .count()
            )
        assert count == 0

    def test_outcome_code_not_in_entry_raises(self, db_submission: str) -> None:
        event = SuggestionSurfaced(
            suggestion_id="juris.gate.is_research",
            suggestion_version="0.1.0",
            outcome_code="not_a_valid_code",
        )
        with SessionLocal() as session:
            with pytest.raises(ValueError, match="outcome_code"):
                emit_suggestion_surfaced(
                    session,
                    submission_id=db_submission,
                    user_id=None,
                    event=event,
                )
            # Strengthen: confirm nothing written within the same session (item #8).
            count = (
                session.query(AuditEvent)
                .filter_by(event_type="signal.suggestion_surfaced")
                .count()
            )
        assert count == 0

    def test_reason_code_not_in_catalog_raises(self, db_submission: str) -> None:
        event = SuggestionDispositioned(
            suggestion_id="juris.gate.is_research",
            suggestion_version="0.1.0",
            action=DispositionAction.ACCEPT,
            reason_code="not_a_real_reason",
        )
        with SessionLocal() as session:
            with pytest.raises(ValueError, match="reason_code"):
                emit_suggestion_dispositioned(
                    session,
                    submission_id=db_submission,
                    user_id=None,
                    event=event,
                )
            # Strengthen: confirm nothing written within the same session (item #8).
            count = (
                session.query(AuditEvent)
                .filter_by(event_type="signal.suggestion_dispositioned")
                .count()
            )
        assert count == 0

    def test_unknown_suggestion_id_dispositioned_raises(self, db_submission: str) -> None:
        event = SuggestionDispositioned(
            suggestion_id="phantom.suggestion",
            suggestion_version="0.1.0",
            action=DispositionAction.REJECT,
            reason_code="analyst_judgment",
        )
        with SessionLocal() as session:
            with pytest.raises(ValueError, match=re.escape("phantom.suggestion")):
                emit_suggestion_dispositioned(
                    session,
                    submission_id=db_submission,
                    user_id=None,
                    event=event,
                )
            # Strengthen: confirm nothing written within the same session (item #8).
            count = (
                session.query(AuditEvent)
                .filter_by(event_type="signal.suggestion_dispositioned")
                .count()
            )
        assert count == 0
