"""`audit_events.scope`: written at the chokepoint, and outside the chain.

Two claims that are easy to state and easy to break silently:

1. every row `record_event` writes carries the scope its event type says;
2. `scope` is not hashed, so migration 0030 did not invalidate history.

The second is the one nobody would notice going wrong in development — a
fresh database rehashes consistently either way. It only shows up on an
install that has rows predating the migration, where the chain would report a
break indistinguishable from tampering, which is precisely the statement the
chain exists to make.
"""

from __future__ import annotations

import inspect

import sqlalchemy as sa

from audit.chain import compute_row_hash, verify_chain
from audit.log import record_event
from audit.scope import INSTALL_SCOPE, scope_for_event_type
from db.models import AuditEvent
from db.session import SessionLocal


def test_record_event_stamps_the_scope_its_event_type_says():
    """Mutation: drop `scope=scope_for_event_type(event_type)` from
    `record_event`. Every row falls to the model default `install`, and the
    IRB Review half of this fails."""
    for event_type, expected in (
        ("study.created", "irb_review"),
        ("review.check_ran", "irb_review"),
        ("admin.document_restored", "irb_review"),
        ("settings.changed", INSTALL_SCOPE),
        ("auth.superadmin_granted", INSTALL_SCOPE),
        ("llm.call", INSTALL_SCOPE),
    ):
        row = record_event(event_type=event_type, payload={})
        assert row.scope == expected, event_type


def test_the_scope_of_a_stored_row_survives_the_round_trip():
    """The attribute on the returned object is not the same claim as the
    column on disk — a `default=` that never reached the INSERT would satisfy
    the test above and leave the table full of `install`."""
    written = record_event(event_type="triage.classified", payload={})
    with SessionLocal() as s:
        assert s.get(AuditEvent, written.id).scope == "irb_review"


def test_record_event_takes_no_scope_parameter():
    """Scope is a property of the event type, not of the caller.

    Over a hundred call sites would be over a hundred chances to pass the
    wrong one, and the failure mode — a row visible to people who should not
    see it — is not one anybody reports. Deriving it at the single sanctioned
    writer is what makes `tests/audit/test_scope.py`'s structural check
    total: a new event type is classified in one table or the suite is red.

    Mutation: add `scope: str | None = None` to `record_event`. This fails.
    """
    assert "scope" not in inspect.signature(record_event).parameters


def test_scope_is_not_part_of_the_hash_chain():
    """Rewriting `scope` must leave every `row_hash` valid.

    Asserted twice over, because the two say different things: the hash
    function ignores the value it is not given (so an unhashed column CANNOT
    change a digest), and a real table whose scopes have been rewritten still
    verifies end to end.

    Mutation: add `scope` to `compute_row_hash`'s signature and material.
    This fails, and so does every row an install wrote before 0030.
    """
    assert "scope" not in inspect.signature(compute_row_hash).parameters

    for event_type in ("study.created", "settings.changed", "kb.uploaded"):
        record_event(event_type=event_type, payload={})
    with SessionLocal() as s:
        assert verify_chain(s).ok
        s.execute(sa.update(AuditEvent).values(scope="rewritten-by-hand"))
        s.commit()
    with SessionLocal() as s:
        report = verify_chain(s)
    assert report.ok, "rewriting scope broke the chain — it must not be hashed"
    assert report.rows_checked > 0


def test_the_column_refuses_a_null():
    """NOT NULL, so there is no third state between "a module's" and "the
    install's". A nullable scope would make `scope IN (...)` silently drop
    rows on every read path, which reads as an empty trail rather than as a
    bug.

    Mutation: make the column nullable in the model and in migration 0030.
    """
    with SessionLocal() as s:
        columns = sa.inspect(s.get_bind()).get_columns("audit_events")
    scope = next(c for c in columns if c["name"] == "scope")
    assert scope["nullable"] is False


def test_the_scope_table_and_the_writer_agree_on_every_event_type_in_src():
    """End to end over the real event types, so the structural table and the
    code that consults it cannot drift apart.

    `tests/audit/test_scope.py` asserts the table is complete; this asserts
    the writer actually reads it. A `record_event` that hardcoded `install`
    would pass that file and fail this one.
    """
    from tests.audit.test_scope import scan_event_types  # noqa: PLC0415

    found, _ = scan_event_types()
    for event_type in sorted(found):
        row = record_event(event_type=event_type, payload={})
        assert row.scope == scope_for_event_type(event_type), event_type
