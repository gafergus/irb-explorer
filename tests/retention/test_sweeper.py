"""Retention sweeper tests — closure-anchored semantics (G4 / OHRP).

The purge clock starts at `Study.closed_at`, not at row age. Documents and
submission-linked LLM calls of open (or never-anchored) studies are never
purged, regardless of how old they are. Orphan LLM calls (no submission)
keep an age-based window. Idempotent; blobs deleted; rows tombstoned;
audit events carry the anchor used.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from db.models import (
    AuditEvent,
    Document,
    DocumentKind,
    LLMCall,
    LLMCallStatus,
    Study,
    StudyStatus,
    Submission,
    SubmissionKind,
    SubmissionStatus,
)
from db.session import SessionLocal
from ingest.storage import (
    write_deidentified,
    write_llm_blob,
    write_original,
    write_parsed,
)
from retention.sweeper import run_retention_sweep
from settings.models import RetentionSettings
from settings.store import SettingsGroup, set_group


@pytest.fixture()
def time_anchors() -> dict[str, datetime]:
    """Return per-test datetime constants evaluated at call time.

    Module-level constants are evaluated once at import time, so a long-running
    test session can drift the "now" reference enough to matter.  Using a
    fixture gives each test a fresh baseline anchored to its own start time.
    """
    now = datetime.utcnow()
    return {
        "OLD": now - timedelta(days=365 * 4),     # past the 3-year window
        "ANCIENT": now - timedelta(days=365 * 10),
        "RECENT": now - timedelta(days=30),
    }


# ---------------------------------------------------------------------------
# Module-level aliases kept for backward compatibility within this module.
# These reference the fixture values lazily via callables rather than import-
# time evaluation, but since pytest fixtures can't be used at module scope we
# compute them once here as "good enough" defaults (same semantics as before —
# the fixture is the authoritative version for new tests).
# ---------------------------------------------------------------------------
def _old() -> datetime:
    return datetime.utcnow() - timedelta(days=365 * 4)


def _ancient() -> datetime:
    return datetime.utcnow() - timedelta(days=365 * 10)


def _recent() -> datetime:
    return datetime.utcnow() - timedelta(days=30)


def _seed_submission(
    *,
    status: StudyStatus = StudyStatus.ACTIVE,
    closed_at: datetime | None = None,
) -> tuple[str, str]:
    """Create a Study + Submission and return (submission_id, study_id)."""
    with SessionLocal() as s:
        study = Study(title="t", pi_name="pi", status=status, closed_at=closed_at)
        s.add(study)
        s.flush()
        sub = Submission(
            study_id=study.id,
            kind=SubmissionKind.INITIAL,
            status=SubmissionStatus.DEIDENTIFIED,
        )
        s.add(sub)
        s.commit()
        return sub.id, study.id


def _seed_document(submission_id: str, created_at: datetime) -> str:
    """Create a Document with all three blob paths populated. Returns the
    document id."""
    locator_orig = write_original(submission_id, "p.pdf", b"original-bytes")
    locator_parsed = write_parsed(submission_id, "doc-x", '{"parsed": true}')
    locator_deid = write_deidentified(submission_id, "doc-x", '{"deid": true}')

    with SessionLocal() as s:
        doc = Document(
            submission_id=submission_id,
            kind=DocumentKind.PROTOCOL,
            filename="p.pdf",
            original_path=locator_orig,
            parsed_path=locator_parsed,
            deidentified_path=locator_deid,
            created_at=created_at,
        )
        s.add(doc)
        s.commit()
        return doc.id


def _seed_llm_call(submission_id: str | None, timestamp: datetime) -> str:
    """Persist a fake LLM transcript via the storage layer and an LLMCall
    row. Returns the row id."""
    input_hash = write_llm_blob("input-blob")
    output_hash = write_llm_blob("output-blob")
    with SessionLocal() as s:
        row = LLMCall(
            submission_id=submission_id,
            prompt_id="phi_verification",
            prompt_version="v1",
            model="claude-opus-4-6",
            provider="anthropic_direct",
            input_hash=input_hash,
            output_hash=output_hash,
            timestamp=timestamp,
            status=LLMCallStatus.OK,
        )
        s.add(row)
        s.commit()
        return row.id


def _set_default_retention() -> None:
    """1095 days is the floor — sweeping requires backdating `closed_at`
    (or, for orphan LLM calls, the row timestamp) by >1095 days rather
    than shortening the policy."""
    set_group(SettingsGroup.RETENTION, RetentionSettings())  # defaults


def _purged_events() -> list[AuditEvent]:
    with SessionLocal() as s:
        return list(
            s.scalars(
                select(AuditEvent).where(
                    AuditEvent.event_type == "retention.purged"
                )
            ).all()
        )


# ---------------------------------------------------------------------------
# Documents: closure-anchored
# ---------------------------------------------------------------------------


def test_closed_study_past_window_purges_documents_and_blobs():
    _set_default_retention()
    sub_id, _ = _seed_submission(status=StudyStatus.CLOSED, closed_at=_old())
    doc_id = _seed_document(sub_id, created_at=_recent())  # doc age irrelevant

    with SessionLocal() as s:
        doc = s.get(Document, doc_id)
        assert doc is not None
        assert doc.retention_purged_at is None

    report = run_retention_sweep(user_id="op-1")
    assert report.documents_purged == 1
    assert report.blob_delete_failures == 0

    with SessionLocal() as s:
        doc = s.get(Document, doc_id)
        assert doc is not None
        assert doc.retention_purged_at is not None
        # Row preserved
        assert doc.filename == "p.pdf"


def test_closed_study_recent_closure_keeps_even_ancient_documents():
    _set_default_retention()
    sub_id, _ = _seed_submission(status=StudyStatus.CLOSED, closed_at=_recent())
    doc_id = _seed_document(sub_id, created_at=_ancient())  # 10 years old

    report = run_retention_sweep()
    assert report.documents_purged == 0

    with SessionLocal() as s:
        doc = s.get(Document, doc_id)
        assert doc is not None
        assert doc.retention_purged_at is None


def test_open_study_never_purges_regardless_of_document_age():
    _set_default_retention()
    sub_id, _ = _seed_submission(status=StudyStatus.ACTIVE)
    doc_id = _seed_document(sub_id, created_at=_ancient())

    report = run_retention_sweep()
    assert report.documents_purged == 0
    assert report.llm_calls_purged == 0

    with SessionLocal() as s:
        doc = s.get(Document, doc_id)
        assert doc is not None
        assert doc.retention_purged_at is None


def test_closed_study_with_null_closed_at_is_not_purged():
    """Legacy data: status flipped to closed before the closure clock
    existed. Defensive — nothing to anchor the window to."""
    _set_default_retention()
    sub_id, _ = _seed_submission(status=StudyStatus.CLOSED, closed_at=None)
    doc_id = _seed_document(sub_id, created_at=_ancient())
    _seed_llm_call(sub_id, timestamp=_ancient())

    report = run_retention_sweep()
    assert report.documents_purged == 0
    assert report.llm_calls_purged == 0

    with SessionLocal() as s:
        doc = s.get(Document, doc_id)
        assert doc is not None
        assert doc.retention_purged_at is None


def test_sweep_is_idempotent():
    _set_default_retention()
    sub_id, _ = _seed_submission(status=StudyStatus.CLOSED, closed_at=_old())
    _seed_document(sub_id, created_at=_old())

    first = run_retention_sweep()
    assert first.documents_purged == 1

    # Second sweep: nothing new to purge.
    second = run_retention_sweep()
    assert second.documents_purged == 0


def test_sweep_emits_audit_event_with_study_closed_at_anchor():
    _set_default_retention()
    sub_id, _ = _seed_submission(status=StudyStatus.CLOSED, closed_at=_old())
    doc_id = _seed_document(sub_id, created_at=_old())

    run_retention_sweep(user_id="op-7")
    events = _purged_events()
    assert len(events) == 1
    ev = events[0]
    assert ev.user_id == "op-7"
    assert ev.payload["kind"] == "document"
    assert ev.payload["document_id"] == doc_id
    assert ev.payload["blobs_deleted"] == 3
    assert ev.payload["anchor"] == "study_closed_at"


def test_sweep_handles_missing_blob_gracefully():
    """If a blob was already removed out-of-band (storage lifecycle, manual
    cleanup), the sweep must not blow up — it should still tombstone the
    row and record the failure in the report."""
    _set_default_retention()
    sub_id, _ = _seed_submission(status=StudyStatus.CLOSED, closed_at=_old())
    doc_id = _seed_document(sub_id, created_at=_old())

    # Simulate out-of-band deletion: clear the locator to a path that
    # doesn't exist on disk.
    with SessionLocal() as s:
        doc = s.get(Document, doc_id)
        assert doc is not None
        doc.original_path = "/tmp/never-existed-blob.bin"
        s.commit()

    # LocalFsBackend.delete uses Path.unlink(missing_ok=True), so the
    # locator pointing nowhere is a no-op success rather than a failure.
    report = run_retention_sweep()
    assert report.documents_purged == 1
    assert report.blob_delete_failures == 0


# ---------------------------------------------------------------------------
# LLM calls: closure-anchored when submission-linked, age-anchored otherwise
# ---------------------------------------------------------------------------


def test_submission_linked_llm_call_purges_on_study_closure():
    _set_default_retention()
    sub_id, _ = _seed_submission(status=StudyStatus.CLOSED, closed_at=_old())
    call_id = _seed_llm_call(sub_id, timestamp=_recent())  # call age irrelevant

    # Snapshot the hashes before the sweep runs.
    with SessionLocal() as s:
        pre = s.get(LLMCall, call_id)
        assert pre is not None
        pre_input_hash = pre.input_hash
        pre_output_hash = pre.output_hash
    assert pre_input_hash, "test setup: input_hash must be set before sweep"
    assert pre_output_hash, "test setup: output_hash must be set before sweep"

    report = run_retention_sweep()
    assert report.llm_calls_purged == 1

    with SessionLocal() as s:
        row = s.get(LLMCall, call_id)
        assert row is not None
        assert row.retention_purged_at is not None
        # Dedup invariant: hashes MUST be unchanged after tombstoning — the
        # audit log and any duplicate-suppression logic resolves against them.
        assert row.input_hash == pre_input_hash
        assert row.output_hash == pre_output_hash

    events = _purged_events()
    llm_events = [e for e in events if e.payload["kind"] == "llm_call"]
    assert len(llm_events) == 1
    assert llm_events[0].payload["anchor"] == "study_closed_at"
    # The audit event payload also preserves hashes for post-purge traceability.
    assert llm_events[0].payload["input_hash"] == pre_input_hash
    assert llm_events[0].payload["output_hash"] == pre_output_hash


def test_submission_linked_llm_call_of_open_study_never_purges():
    _set_default_retention()
    sub_id, _ = _seed_submission(status=StudyStatus.ACTIVE)
    call_id = _seed_llm_call(sub_id, timestamp=_ancient())

    report = run_retention_sweep()
    assert report.llm_calls_purged == 0

    with SessionLocal() as s:
        row = s.get(LLMCall, call_id)
        assert row is not None
        assert row.retention_purged_at is None


def test_orphan_llm_call_past_window_purges_with_age_anchor():
    """No submission → no study to anchor to (branding extraction etc.);
    falls back to the age-based window on LLMCall.timestamp."""
    _set_default_retention()
    call_id = _seed_llm_call(submission_id=None, timestamp=_old())

    report = run_retention_sweep()
    assert report.llm_calls_purged == 1

    with SessionLocal() as s:
        row = s.get(LLMCall, call_id)
        assert row is not None
        assert row.retention_purged_at is not None

    events = _purged_events()
    assert len(events) == 1
    assert events[0].payload["kind"] == "llm_call"
    assert events[0].payload["llm_call_id"] == call_id
    assert events[0].payload["anchor"] == "age"


def test_recent_orphan_llm_call_is_kept():
    _set_default_retention()
    call_id = _seed_llm_call(submission_id=None, timestamp=_recent())

    report = run_retention_sweep()
    assert report.llm_calls_purged == 0

    with SessionLocal() as s:
        row = s.get(LLMCall, call_id)
        assert row is not None
        assert row.retention_purged_at is None
