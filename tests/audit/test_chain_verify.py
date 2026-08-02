"""verify_chain detects modification and deletion."""

from __future__ import annotations

from sqlalchemy import select

from audit.chain import verify_chain
from audit.log import record_event
from db.models import AuditEvent
from db.session import SessionLocal


def _seed(n: int = 5) -> None:
    for i in range(n):
        record_event(event_type="llm.call", payload={"n": i})


def test_clean_chain_verifies():
    _seed()
    with SessionLocal() as s:
        report = verify_chain(s)
    assert report.ok
    assert report.rows_checked == 5
    assert report.first_divergent_id is None


def test_empty_chain_verifies():
    with SessionLocal() as s:
        report = verify_chain(s)
    assert report.ok
    assert report.rows_checked == 0


def test_mutated_payload_is_detected():
    _seed()
    with SessionLocal() as s:
        row = s.execute(
            select(AuditEvent).where(AuditEvent.seq == 3)
        ).scalar_one()
        row.payload = {"n": "tampered"}
        s.commit()

    with SessionLocal() as s:
        report = verify_chain(s)
    assert not report.ok
    assert report.first_divergent_at is not None


def test_deleted_row_is_detected():
    _seed()
    with SessionLocal() as s:
        row = s.execute(select(AuditEvent).where(AuditEvent.seq == 3)).scalar_one()
        s.delete(row)
        s.commit()

    with SessionLocal() as s:
        report = verify_chain(s)
    assert not report.ok


def test_report_carries_the_head():
    _seed(2)
    with SessionLocal() as s:
        report = verify_chain(s)
    assert len(report.head_hash) == 64
    assert report.seq == 2
