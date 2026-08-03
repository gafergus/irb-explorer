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
        tampered_id = row.id
        row.payload = {"n": "tampered"}
        s.commit()

    with SessionLocal() as s:
        report = verify_chain(s)
    assert not report.ok
    assert report.first_divergent_id == tampered_id
    assert report.first_divergent_at is not None


def test_deleted_row_is_detected():
    _seed()
    with SessionLocal() as s:
        row = s.execute(select(AuditEvent).where(AuditEvent.seq == 3)).scalar_one()
        after_hole = s.execute(
            select(AuditEvent).where(AuditEvent.seq == 4)
        ).scalar_one().id
        s.delete(row)
        s.commit()

    with SessionLocal() as s:
        report = verify_chain(s)
    assert not report.ok
    # The walk first notices at the row AFTER the hole: its prev_hash no
    # longer matches the row_hash of what is now its predecessor.
    assert report.first_divergent_id == after_hole


def test_report_carries_the_head():
    _seed(2)
    with SessionLocal() as s:
        report = verify_chain(s)
    assert len(report.head_hash) == 64
    assert report.seq == 2


def test_verify_chain_streams_instead_of_materialising_the_table():
    """build_manifest calls verify_chain before EVERY export.

    A buffered walk here would materialise the whole audit table (~110 MB at
    the 50k rows the spec sizes against) immediately before a CSV/JSONL body
    whose entire point — spec §4 — is that it never does. iter_events already
    streams; without this assertion a refactor can drop yield_per here and
    defeat that two lines earlier, silently.
    """
    _seed(3)
    statements = []
    with SessionLocal() as s:
        real_execute = s.execute

        def spy(statement, *args, **kwargs):
            statements.append(statement)
            return real_execute(statement, *args, **kwargs)

        s.execute = spy  # type: ignore[method-assign]
        report = verify_chain(s)

    assert report.ok
    assert any(
        st.get_execution_options().get("yield_per") for st in statements
    ), "verify_chain's row walk must set yield_per"


def test_divergence_is_reported_from_a_partially_consumed_stream():
    """Early return happens MID-STREAM once the walk is chunked.

    chunk=1 forces the divergence to be found with the result set still open,
    which is the case that would break if the result were not closed before
    the head lookup runs another statement on the same connection.
    """
    _seed(5)
    with SessionLocal() as s:
        row = s.execute(select(AuditEvent).where(AuditEvent.seq == 2)).scalar_one()
        tampered_id = row.id
        row.payload = {"n": "tampered"}
        s.commit()

    with SessionLocal() as s:
        report = verify_chain(s, chunk=1)
    assert not report.ok
    assert report.first_divergent_id == tampered_id
    assert len(report.head_hash) == 64


def test_deleted_tail_row_is_detected():
    """Deleting the LAST row leaves every survivor self-consistent.

    The in-loop hash check cannot see it — each remaining row still chains
    correctly to its predecessor. The only evidence is that the stored head
    points somewhere the table no longer reaches, which is exactly what the
    post-loop check exists for. Without this test that whole branch is
    unverified: hardcoding `ok = True` there leaves the rest of this file green.
    """
    _seed(5)
    with SessionLocal() as s:
        row = s.execute(
            select(AuditEvent).order_by(AuditEvent.seq.desc()).limit(1)
        ).scalar_one()
        s.delete(row)
        s.commit()

    with SessionLocal() as s:
        report = verify_chain(s)
    assert not report.ok
    assert report.first_divergent_id == "tail"
    assert report.rows_checked == 4
