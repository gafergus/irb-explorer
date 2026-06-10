"""Tests for telemetry.export — content-free signal bundle aggregation."""
from __future__ import annotations

import json
from datetime import date, timedelta

import pytest

from db.models import AuditEvent, Study, Submission
from db.session import SessionLocal
from telemetry.emit import emit_suggestion_dispositioned, emit_suggestion_surfaced
from telemetry.export import ExportBundle, SuggestionAggregate, build_export_bundle
from telemetry.models import (
    DispositionAction,
    SuggestionDispositioned,
    SuggestionSurfaced,
    annotation_contains_forbidden_str,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def db_submission() -> str:
    """Create a Study + Submission in the isolated test DB. Returns submission id."""
    with SessionLocal() as session:
        study = Study(title="Export Test Study", pi_name="Test PI")
        session.add(study)
        session.flush()
        sub = Submission(study_id=study.id, status="parsed")
        session.add(sub)
        session.commit()
        return sub.id


# ---------------------------------------------------------------------------
# Empty-stream cases
# ---------------------------------------------------------------------------


class TestEmptyStream:
    def test_empty_stream_returns_valid_bundle(self) -> None:
        with SessionLocal() as session:
            bundle = build_export_bundle(session)
        assert isinstance(bundle, ExportBundle)
        assert bundle.suggestions == []

    def test_empty_stream_period_is_current_month(self) -> None:
        today = date.today()
        with SessionLocal() as session:
            bundle = build_export_bundle(session)
        assert bundle.period_start.day == 1
        assert bundle.period_start.year == today.year
        assert bundle.period_start.month == today.month

    def test_empty_stream_period_end_is_last_day_of_month(self) -> None:
        with SessionLocal() as session:
            bundle = build_export_bundle(session)
        # period_end must be the last day of its own month.
        end = bundle.period_end
        next_month_start = (
            date(end.year + 1, 1, 1) if end.month == 12 else date(end.year, end.month + 1, 1)
        )
        assert end == next_month_start - timedelta(days=1)

    def test_empty_stream_has_corpus_and_catalog_versions(self) -> None:
        with SessionLocal() as session:
            bundle = build_export_bundle(session)
        assert bundle.corpus_version  # non-empty string
        assert bundle.catalog_version  # non-empty string

    def test_empty_stream_has_instance_id(self) -> None:
        import uuid

        with SessionLocal() as session:
            bundle = build_export_bundle(session)
        parsed = uuid.UUID(bundle.instance_id)
        assert parsed.version == 4


# ---------------------------------------------------------------------------
# Aggregation correctness
# ---------------------------------------------------------------------------


class TestAggregation:
    def test_surfaced_count(self, db_submission: str) -> None:
        event = SuggestionSurfaced(
            suggestion_id="juris.gate.is_research",
            suggestion_version="0.1.0",
            outcome_code="yes",
        )
        with SessionLocal() as session:
            emit_suggestion_surfaced(
                session, submission_id=db_submission, user_id=None, event=event
            )
            emit_suggestion_surfaced(
                session, submission_id=db_submission, user_id=None, event=event
            )
            session.commit()

        with SessionLocal() as session:
            bundle = build_export_bundle(session)

        agg = next(
            (a for a in bundle.suggestions if a.suggestion_id == "juris.gate.is_research"),
            None,
        )
        assert agg is not None
        assert agg.surfaced_count == 2

    def test_outcome_counts(self, db_submission: str) -> None:
        with SessionLocal() as session:
            for outcome in ["yes", "yes", "no"]:
                event = SuggestionSurfaced(
                    suggestion_id="juris.gate.is_research",
                    suggestion_version="0.1.0",
                    outcome_code=outcome,
                )
                emit_suggestion_surfaced(
                    session, submission_id=db_submission, user_id=None, event=event
                )
            session.commit()

        with SessionLocal() as session:
            bundle = build_export_bundle(session)

        agg = next(a for a in bundle.suggestions if a.suggestion_id == "juris.gate.is_research")
        assert agg.outcome_counts == {"yes": 2, "no": 1}

    def test_action_and_reason_counts(self, db_submission: str) -> None:
        with SessionLocal() as session:
            for action, reason in [
                (DispositionAction.ACCEPT, "analyst_judgment"),
                (DispositionAction.ACCEPT, "local_policy"),
                (DispositionAction.REJECT, "analyst_judgment"),
            ]:
                event = SuggestionDispositioned(
                    suggestion_id="juris.gate.human_subjects",
                    suggestion_version="0.1.0",
                    action=action,
                    reason_code=reason,
                )
                emit_suggestion_dispositioned(
                    session, submission_id=db_submission, user_id=None, event=event
                )
            session.commit()

        with SessionLocal() as session:
            bundle = build_export_bundle(session)

        agg = next(
            a for a in bundle.suggestions if a.suggestion_id == "juris.gate.human_subjects"
        )
        assert agg.action_counts == {"accept": 2, "reject": 1}
        assert agg.reason_code_counts == {"analyst_judgment": 2, "local_policy": 1}

    def test_multiple_suggestion_ids(self, db_submission: str) -> None:
        with SessionLocal() as session:
            for sid in ["juris.gate.is_research", "juris.gate.human_subjects"]:
                event = SuggestionSurfaced(
                    suggestion_id=sid,
                    suggestion_version="0.1.0",
                    outcome_code="yes",
                )
                emit_suggestion_surfaced(
                    session, submission_id=db_submission, user_id=None, event=event
                )
            session.commit()

        with SessionLocal() as session:
            bundle = build_export_bundle(session)

        sids = {a.suggestion_id for a in bundle.suggestions}
        assert "juris.gate.is_research" in sids
        assert "juris.gate.human_subjects" in sids

    def test_period_coarse_bucketing(self, db_submission: str) -> None:
        """period_start and period_end are month-coarse, not fine timestamps."""
        event = SuggestionSurfaced(
            suggestion_id="juris.gate.is_research",
            suggestion_version="0.1.0",
            outcome_code="yes",
        )
        with SessionLocal() as session:
            emit_suggestion_surfaced(
                session, submission_id=db_submission, user_id=None, event=event
            )
            session.commit()

        with SessionLocal() as session:
            bundle = build_export_bundle(session)

        # period_start must be the first of its month.
        assert bundle.period_start.day == 1
        # period_end must be the last day of its month.
        end = bundle.period_end
        if end.month == 12:
            next_start = date(end.year + 1, 1, 1)
        else:
            next_start = date(end.year, end.month + 1, 1)
        assert end == next_start - timedelta(days=1)

    def test_multi_month_period(self, db_submission: str) -> None:
        """Events spanning two months → period covers first-month start to last-month end."""
        from datetime import datetime, timezone

        from db.models import AuditEvent

        # Insert two audit rows with timestamps in different months by hand-
        # setting the timestamp column after the fact.
        event = SuggestionSurfaced(
            suggestion_id="juris.gate.is_research",
            suggestion_version="0.1.0",
            outcome_code="yes",
        )
        with SessionLocal() as session:
            emit_suggestion_surfaced(
                session, submission_id=db_submission, user_id=None, event=event
            )
            emit_suggestion_surfaced(
                session, submission_id=db_submission, user_id=None, event=event
            )
            session.flush()

            # Back-date the first event to January, keep the second in March.
            rows = (
                session.query(AuditEvent)
                .filter(AuditEvent.event_type == "signal.suggestion_surfaced")
                .order_by(AuditEvent.timestamp)
                .all()
            )
            assert len(rows) == 2
            rows[0].timestamp = datetime(2025, 1, 15, 12, 0, 0, tzinfo=timezone.utc)
            rows[1].timestamp = datetime(2025, 3, 10, 9, 0, 0, tzinfo=timezone.utc)
            session.commit()

        with SessionLocal() as session:
            bundle = build_export_bundle(session)

        # January 1 → March 31
        assert bundle.period_start == date(2025, 1, 1)
        assert bundle.period_end == date(2025, 3, 31)

    def test_defensive_aggregation_skips_bad_payloads(self, db_submission: str) -> None:
        """Rows with non-dict payload or non-str suggestion_id are silently skipped."""
        from db.models import AuditEvent

        with SessionLocal() as session:
            # (a) payload is a JSON list, not a dict
            session.add(
                AuditEvent(
                    event_type="signal.suggestion_surfaced",
                    submission_id=db_submission,
                    payload=["not", "a", "dict"],
                )
            )
            # (b) payload has an integer suggestion_id
            session.add(
                AuditEvent(
                    event_type="signal.suggestion_surfaced",
                    submission_id=db_submission,
                    payload={"suggestion_id": 42, "outcome_code": "yes"},
                )
            )
            session.commit()

        with SessionLocal() as session:
            bundle = build_export_bundle(session)

        # Both bad rows must be excluded; bundle is still valid with no suggestions.
        assert isinstance(bundle, ExportBundle)
        assert bundle.suggestions == []


# ---------------------------------------------------------------------------
# Content-free invariant
# ---------------------------------------------------------------------------


class TestContentFreeBundle:
    """Serialised bundle must not leak identifying IDs or fine timestamps."""

    def test_serialized_json_contains_no_forbidden_keys(self, db_submission: str) -> None:
        event = SuggestionSurfaced(
            suggestion_id="juris.gate.is_research",
            suggestion_version="0.1.0",
            outcome_code="yes",
            llm_call_id="3fa85f64-5717-4562-b3fc-2c963f66afa6",
        )
        with SessionLocal() as session:
            emit_suggestion_surfaced(
                session, submission_id=db_submission, user_id="u-abc", event=event
            )
            session.commit()

        with SessionLocal() as session:
            bundle = build_export_bundle(session)

        raw = bundle.model_dump_json()
        assert "submission_id" not in raw
        assert "user_id" not in raw
        assert "llm_call_id" not in raw

    def test_no_event_level_timestamps_in_serialized_json(self, db_submission: str) -> None:
        """Bundle has period_start/period_end (date) but no per-event timestamps."""
        event = SuggestionSurfaced(
            suggestion_id="juris.gate.is_research",
            suggestion_version="0.1.0",
            outcome_code="yes",
        )
        with SessionLocal() as session:
            emit_suggestion_surfaced(
                session, submission_id=db_submission, user_id=None, event=event
            )
            session.commit()

        with SessionLocal() as session:
            bundle = build_export_bundle(session)

        data = json.loads(bundle.model_dump_json())
        # The bundle may have period_start / period_end (date strings) but
        # should not have any field named "timestamp" or "created_at".
        assert "timestamp" not in data
        assert "created_at" not in data

    def test_export_bundle_model_fields_no_forbidden_str_fields(self) -> None:
        """ExportBundle and SuggestionAggregate carry only allowed str fields.

        Uses ``annotation_contains_forbidden_str`` from telemetry.models as the
        structural checker.  Export models live in telemetry.export (not
        telemetry.models), so they are NOT in the global ALLOWED_STR_FIELDS
        registry (which would cause the auto-discovery test in test_models.py
        to fail).  Instead we supply a test-local allowlist that mirrors the
        justification comments:

          ExportBundle.instance_id      — opaque UUID4 from get_instance_id()
          ExportBundle.corpus_version   — semver corpus pin (content-free)
          ExportBundle.catalog_version  — semver catalog version (content-free)
          SuggestionAggregate.suggestion_id — catalog ID (dot-delimited key)

        The walker must not flag ``dict[str, int]`` (outcome_counts, etc.) or
        ``date`` (period_start / period_end).  ``dict[str, int]`` resolves to
        origin=dict with args (str, int); the str arg is checked against the
        allowlist using the *containing* model as key — which works because
        dict-key str fields are the same field_name as the field itself and we
        include them in the allowlist.  ``date`` is an unknown leaf type that
        the walker would normally forbid, so we wrap it in a local checker that
        permits ``date`` before delegating to the structural walker.
        """
        from datetime import date as _date

        # Test-local allowlist for the two export models only.
        #
        # Justifications for SuggestionAggregate dict-keyed fields:
        #   outcome_counts     — keys are outcome_code strings (catalog enum codes)
        #   action_counts      — keys are DispositionAction strings (catalog enum codes)
        #   reason_code_counts — keys are reason_code strings (catalog enum codes)
        #
        # The walker recurses into dict[str, int] args and checks the str arg
        # against the allowlist using the containing field_name as the key, so
        # all three dict fields must be explicitly listed here.
        _EXPORT_ALLOWED: dict[type, frozenset[str]] = {
            ExportBundle: frozenset({"instance_id", "corpus_version", "catalog_version"}),
            SuggestionAggregate: frozenset(
                {
                    "suggestion_id",
                    "outcome_counts",
                    "action_counts",
                    "reason_code_counts",
                }
            ),
        }

        def _check(annotation: object, model_cls: type, field_name: str) -> bool:
            """Return True if annotation contains a forbidden str (or unknown type).

            Permits ``date`` as a leaf type (used for period_start / period_end)
            before delegating to the shared structural walker.  Also permits
            ``dict[str, int]`` dict-key str fields that are in the test-local
            allowlist; the walker already handles dict args by recursing into
            them, using ``field_name`` as the allowlist key — which is correct
            because the dict-value type (int) is permitted and the dict-key str
            is gated by the allowlist exactly as a plain str field would be.
            """
            if annotation is _date:
                return False
            return annotation_contains_forbidden_str(
                annotation, model_cls, field_name, _EXPORT_ALLOWED
            )

        for model_cls in (ExportBundle, SuggestionAggregate):
            for field_name, field_info in model_cls.model_fields.items():
                assert not _check(field_info.annotation, model_cls, field_name), (
                    f"{model_cls.__name__}.{field_name}: annotation "
                    f"{field_info.annotation!r} contains a forbidden str or "
                    "disallowed type. Add it to _EXPORT_ALLOWED with a "
                    "justification comment, or remove the field."
                )
