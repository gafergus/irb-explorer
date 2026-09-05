"""The actor's NAME in the audit trail: hashed, exported, and redacted.

Migration 0031 added `audit_events.user_name` — the display name the acting
`user_id_fk` resolved to when the event was written, so a trail read years
later still names a person after the account is deleted. Three properties
have to hold, and each is a test here:

1. The name is covered by the chain, so editing it is detected.
2. Rows written before the column existed still verify — a tamper-evidence
   scheme that invalidates its own history is worse than none.
3. The redacted export pseudonymises the name. A display name identifies a
   person more directly than the uuid beside it, so leaving it raw would have
   made "redacted" a label rather than a fact.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import text

from audit.chain import GENESIS_HASH, compute_row_hash, verify_chain
from audit.export import CSV_COLUMNS, event_to_dict, stream_csv
from audit.log import record_event
from audit.query import AuditFilter
from audit.redact import redact_event
from db.models import AuditEvent, User
from db.session import SessionLocal

_CASE = dict(
    prev_hash=GENESIS_HASH,
    event_id="evt-1",
    timestamp=datetime(2026, 1, 1, 10, 0, 0, 123456),
    user_id="dana@example.edu",
    user_id_fk="user-uuid",
    submission_id=None,
    event_type="study.created",
    payload={"n": 1},
)


def _analyst() -> User:
    with SessionLocal() as s:
        user = User(
            subject_id="idp:dana",
            email="dana@example.edu",
            display_name="Dana Reyes",
            institution="Test University",
        )
        s.add(user)
        s.commit()
        s.refresh(user)
        s.expunge(user)
    return user


def test_a_row_without_a_name_hashes_exactly_as_it_always_did():
    """The compatibility guarantee, stated as an equality.

    Mutation: append `user_name or ""` unconditionally in `compute_row_hash`
    — every row written before migration 0031 would then fail verification,
    and the whole table would report tampering that never happened.
    """
    assert compute_row_hash(**_CASE) == compute_row_hash(**_CASE, user_name=None)
    assert compute_row_hash(**_CASE) == compute_row_hash(**_CASE, user_name="")


def test_a_row_with_a_name_hashes_differently():
    """Mutation: drop `user_name` from `compute_row_hash` entirely — the
    column would then be outside the chain, and anyone with write access
    could rewrite who did what and still verify clean."""
    assert compute_row_hash(**_CASE) != compute_row_hash(**_CASE, user_name="Dana Reyes")


def test_editing_the_name_in_place_breaks_the_chain():
    """Tamper-evidence, end to end, on the new column.

    Mutation: remove `user_name=event.user_name` from `append_to_chain` (or
    from `verify_chain`'s recomputation) — the edit below goes undetected and
    this test reports `ok`.
    """
    user = _analyst()
    with SessionLocal() as s:
        record_event(
            event_type="review.finding_dispositioned",
            user_id=user.email,
            user_id_fk=user.id,
            session=s,
        )
        s.commit()
        assert verify_chain(s).ok

    with SessionLocal() as s:
        s.execute(text("UPDATE audit_events SET user_name = 'Someone Else'"))
        s.commit()

    with SessionLocal() as s:
        report = verify_chain(s)
        assert not report.ok
        assert report.first_divergent_id is not None


def test_the_name_is_in_the_export_row_and_the_csv_header():
    """An export is read where the database is not, so it has to carry the
    name rather than a joinable id.

    Mutation: drop `user_name` from `event_to_dict` or `CSV_COLUMNS` — the
    CSV would name the actor by uuid only, which is the situation this work
    exists to end.
    """
    user = _analyst()
    with SessionLocal() as s:
        event = record_event(
            event_type="audit.exported", user_id=user.email, user_id_fk=user.id, session=s
        )
        s.commit()
        assert event_to_dict(event)["user_name"] == "Dana Reyes"

    assert "user_name" in CSV_COLUMNS
    with SessionLocal() as s:
        out = "".join(stream_csv(s, AuditFilter(), redaction="full"))
    body = [line for line in out.splitlines() if not line.startswith("#")]
    assert "user_name" in body[0].split(",")
    assert "Dana Reyes" in out


def test_a_redacted_export_pseudonymises_the_name():
    """Mutation: leave `user_name` out of `_IDENTITY_COLUMNS` in
    audit/redact.py — the redacted export then ships every actor's real name
    beside their pseudonymised id, which is worse than not redacting at all
    because the file says it was redacted.
    """
    row = {
        "id": "evt-1",
        "timestamp": "2026-08-02T12:00:00",
        "user_id": "dana@example.edu",
        "user_id_fk": "user-uuid",
        "user_name": "Dana Reyes",
        "submission_id": "sub-1",
        "event_type": "review.finding_dispositioned",
        "payload": {},
    }
    out = redact_event(row, salt="salt-a")

    assert out["user_name"] != "Dana Reyes"
    assert len(out["user_name"]) == 16
    # Correlation survives, which is the reason it is hashed rather than
    # dropped: the same actor reads the same across the file.
    assert redact_event(row, salt="salt-a")["user_name"] == out["user_name"]


def test_a_row_with_no_actor_is_unchanged_by_redaction():
    """A null name must not become the pseudonym of the empty string."""
    row = {"user_id": None, "user_id_fk": None, "user_name": None, "payload": {}}
    assert redact_event(row, salt="salt-a")["user_name"] is None


def test_the_column_survives_the_actor_being_deleted():
    """The whole point, at the audit layer.

    Mutation: any of the FK restorations covered in tests/attribution — the
    delete below raises instead.
    """
    from sqlalchemy import delete

    user = _analyst()
    with SessionLocal() as s:
        record_event(
            event_type="auth.local_admin_created",
            user_id=user.email,
            user_id_fk=user.id,
            session=s,
        )
        s.commit()

    with SessionLocal() as s:
        s.execute(delete(User).where(User.id == user.id))
        s.commit()

    with SessionLocal() as s:
        event = s.query(AuditEvent).one()
        assert (event.user_id_fk, event.user_name) == (user.id, "Dana Reyes")
        assert verify_chain(s).ok
