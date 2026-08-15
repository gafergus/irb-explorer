"""Operator-pull export bundle for the telemetry (signal) subsystem.

Aggregates ``audit_events`` rows whose ``event_type`` starts with
``signal.suggestion`` into a content-free bundle suitable for operator
review. The bundle contains NO submission_id, user_id, llm_call_id, free
text, or fine-grained timestamps — only aggregate counts and coarse
month-level date buckets.

``build_export_bundle`` is the single public entry point.

# OPEN: future emitters may add a review-type enum dimension to surfaced /
# dispositioned events, enabling per-review-type slices here. Current event
# payloads carry no review-type field so that dimension is not derivable
# content-free and is deliberately omitted.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from corpus.loader import current_corpus_version
from db.models import AuditEvent
from telemetry.catalog import load_catalog
from telemetry.instance import get_instance_id

_SIGNAL_SUGGESTION_PREFIX = "signal.suggestion"

#: All signal events are considered. `signal.element_feedback_recorded` does
#: NOT match the narrower `signal.suggestion` prefix, and `signal.
#: consent_recorded` carries no suggestion_id and is skipped by the loop below.
#: Widened deliberately rather than by adding a second prefix, so a future
#: signal.* event is included by default and has to be excluded on purpose.
_SIGNAL_PREFIX = "signal."


class SuggestionAggregate(BaseModel):
    """Content-free aggregate counts for one suggestion ID across the period."""

    model_config = ConfigDict(extra="forbid")

    suggestion_id: str
    surfaced_count: int
    # Keys are outcome_code strings; values are counts.
    outcome_counts: dict[str, int]
    # Keys are DispositionAction strings; values are counts.
    action_counts: dict[str, int]
    # Keys are reason_code strings; values are counts.
    reason_code_counts: dict[str, int]

    # --- element feedback (added 2026-08-04, clause version v2) -------------
    #
    # THE most valuable signal this product produces, and it is content-free by
    # construction: "on review.check.data_monitoring, 41% of surfaced findings
    # receive an analyst steer, versus a 6% cohort median" says a great deal
    # about the check and nothing whatsoever about any protocol.
    #
    # None of these carry prose. `feedback_count` and `steer_count` are
    # integers; the histograms are keyed by closed enum vocabularies
    # (db.models.InputMode, and integer round numbers rendered as strings for
    # JSON). The analyst's words have no field here and no path to one.
    feedback_count: int = 0
    steer_count: int = 0
    # Keys are steer round numbers as strings ("0", "1", "2"); values are counts.
    steer_round_counts: dict[str, int] = Field(default_factory=dict)

    # REMOVED 2026-08-15 — `input_mode_counts` (typed vs. dictated vs.
    # dictated-then-edited) used to ride here.
    #
    # It was a genuine quality measure: how often a transcript needed editing
    # is a direct read on speech-model accuracy. But the ask that put it up for
    # review said so itself — "The last one is a genuine quality measure but is
    # also, faintly, a measure of how analysts work. Acceptable to include?"
    # (ask 8.5 Q2). The SME did not answer: "1-4. I have no idea what these
    # questions are asking me."
    #
    # An unanswered question about whether it is acceptable to export a measure
    # of how staff work is not consent to export it. The field is dropped from
    # the bundle. `element_feedback.input_mode` is still recorded locally, so
    # an institution can measure its own dictation quality; it simply does not
    # travel.


class ExportBundle(BaseModel):
    """Content-free telemetry export bundle.

    Contains ONLY aggregate counts and opaque identifiers — no submission_id,
    user_id, llm_call_id, free text, or fine-grained timestamps.
    """

    model_config = ConfigDict(extra="forbid")

    instance_id: str
    corpus_version: str
    catalog_version: str
    # Coarse date bucketing: month start / month end of the signal event range.
    period_start: date
    period_end: date
    suggestions: list[SuggestionAggregate]

    #: Which consent clause the operator agreed to. Pinned INTO the bundle
    #: because the bundle's field set is what consent is about: adding a field
    #: changes what the customer said yes to. A test pins the two together, so
    #: a new field cannot ship without a clause bump. See SME ask G7.
    consent_clause_version: str | None = None


def _month_start(d: date) -> date:
    return d.replace(day=1)


def _month_end(d: date) -> date:
    """Return the last day of the month containing *d*."""
    # Advance to first day of the next month then step back one day.
    if d.month == 12:
        return date(d.year + 1, 1, 1) - timedelta(days=1)
    return date(d.year, d.month + 1, 1) - timedelta(days=1)


def build_export_bundle(session: Session) -> ExportBundle:
    """Aggregate signal events from ``audit_events`` into a content-free bundle.

    Queries only rows whose ``event_type`` starts with ``signal.suggestion``.
    Returns a valid bundle with an empty ``suggestions`` list when no signal
    events exist, using today's month as the period.
    """
    rows = session.scalars(
        select(AuditEvent).where(
            AuditEvent.event_type.startswith(_SIGNAL_PREFIX)
        )
    ).all()

    # Aggregate keyed by suggestion_id.
    surfaced_counts: dict[str, int] = defaultdict(int)
    outcome_counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    action_counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    reason_code_counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    feedback_counts: dict[str, int] = defaultdict(int)
    steer_counts: dict[str, int] = defaultdict(int)
    steer_round_counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))

    event_dates: list[date] = []

    for row in rows:
        payload = row.payload or {}
        if not isinstance(payload, dict):
            continue
        sid = payload.get("suggestion_id")
        if not isinstance(sid, str) or not sid:
            continue

        # Coerce row.timestamp to a date (may be a datetime or already a date).
        ts = row.timestamp
        if isinstance(ts, datetime):
            event_dates.append(ts.date())
        elif isinstance(ts, date):
            event_dates.append(ts)

        if row.event_type == "signal.suggestion_surfaced":
            surfaced_counts[sid] += 1
            outcome = payload.get("outcome_code")
            if outcome:
                outcome_counts[sid][outcome] += 1

        elif row.event_type == "signal.suggestion_dispositioned":
            action = payload.get("action")
            if action:
                action_counts[sid][action] += 1
            reason = payload.get("reason_code")
            if reason:
                reason_code_counts[sid][reason] += 1

        elif row.event_type == "signal.element_feedback_recorded":
            feedback_counts[sid] += 1
            if payload.get("steer_given"):
                steer_counts[sid] += 1
            steer_round_counts[sid][str(payload.get("steer_round", 0))] += 1
            # input_mode is deliberately NOT aggregated — see the note on
            # SuggestionAggregate. It stays local.
            for code in payload.get("reason_codes") or []:
                if isinstance(code, str):
                    reason_code_counts[sid][code] += 1

    # Determine period bounds.
    today = datetime.now(tz=timezone.utc).date()
    if event_dates:
        period_start = _month_start(min(event_dates))
        period_end = _month_end(max(event_dates))
    else:
        period_start = _month_start(today)
        period_end = _month_end(today)

    # Build aggregate list for all suggestion IDs seen in any event type.
    all_sids = (
        set(surfaced_counts)
        | set(outcome_counts)
        | set(action_counts)
        | set(reason_code_counts)
        | set(feedback_counts)
        | set(steer_counts)
        | set(steer_round_counts)
    )
    aggregates = [
        SuggestionAggregate(
            suggestion_id=sid,
            surfaced_count=surfaced_counts.get(sid, 0),
            outcome_counts=dict(outcome_counts.get(sid, {})),
            action_counts=dict(action_counts.get(sid, {})),
            reason_code_counts=dict(reason_code_counts.get(sid, {})),
            feedback_count=feedback_counts.get(sid, 0),
            steer_count=steer_counts.get(sid, 0),
            steer_round_counts=dict(steer_round_counts.get(sid, {})),
        )
        for sid in sorted(all_sids)
    ]

    return ExportBundle(
        instance_id=get_instance_id(),
        corpus_version=current_corpus_version(),
        catalog_version=load_catalog().version,
        period_start=period_start,
        period_end=period_end,
        suggestions=aggregates,
        consent_clause_version=_recorded_clause_version(),
    )


def _recorded_clause_version() -> str | None:
    """The clause the operator consented to, pinned into the bundle."""
    from settings.models import TelemetrySettings
    from settings.store import SettingsGroup, get_group

    settings = get_group(SettingsGroup.TELEMETRY)
    assert isinstance(settings, TelemetrySettings)
    return settings.consent_clause_version
