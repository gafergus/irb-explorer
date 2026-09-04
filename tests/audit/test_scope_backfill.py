"""Migration 0030's backfill: what an upgraded install's existing rows say.

The suite migrates an EMPTY database, so this loop never runs anywhere in CI
and would ship untested by default. On a live install it is the difference
between an upgrade and every module admin opening a blank audit trail — which
looks like a quiet month, not like a bug, so nobody would report it either.

The migration's own function is imported by path (0029's precedent) rather
than reimplemented, so a change to the migration is a change to what this
asserts.
"""

from __future__ import annotations

import importlib.util
import pathlib

import sqlalchemy as sa

from audit.log import record_event
from audit.scope import EVENT_SCOPES, INSTALL_SCOPE
from db.models import AuditEvent
from db.session import SessionLocal

MIGRATION = (
    pathlib.Path(__file__).resolve().parents[2]
    / "alembic"
    / "versions"
    / "0030_audit_event_scope.py"
)


def _migration():
    spec = importlib.util.spec_from_file_location("_m0030", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _rows_predating_the_migration(*event_types: str) -> None:
    """Write rows, then reset every scope to the column's `server_default`.

    That is the state an upgraded install is in the instant after `ADD COLUMN
    ... NOT NULL DEFAULT 'install'` and before the backfill runs: real
    history, every row claiming `install`. Reproducing it is the only way to
    exercise the loop, since `record_event` now classifies on the way in.
    """
    for event_type in event_types:
        record_event(event_type=event_type, payload={})
    with SessionLocal() as s:
        s.execute(sa.update(AuditEvent).values(scope=INSTALL_SCOPE))
        s.commit()


def _scopes() -> dict[str, str]:
    with SessionLocal() as s:
        return {
            row.event_type: row.scope
            for row in s.execute(sa.select(AuditEvent)).scalars()
        }


def _run_backfill() -> int:
    with SessionLocal() as s:
        moved = _migration().backfill_scopes(s.connection())
        s.commit()
        return moved


def test_the_backfill_moves_a_modules_rows_off_the_install_default():
    """The reason the loop exists.

    Mutation: delete the `backfill_scopes(op.get_bind())` call from
    `upgrade()`, or drop `"review"` from `_IRB_REVIEW_PREFIXES`. The IRB
    Review rows stay `install` and this fails.
    """
    _rows_predating_the_migration(
        "review.check_ran", "study.created", "determination.finalized"
    )
    assert _run_backfill() == 3
    assert set(_scopes().values()) == {"irb_review"}


def test_the_backfill_leaves_install_wide_rows_alone():
    """The other direction. A backfill that classified everything as
    `irb_review` would pass the test above and hand the institution's
    settings, identity and vendor history to every module admin.

    Mutation: add `"settings"` or `"auth"` to `_IRB_REVIEW_PREFIXES`.
    """
    _rows_predating_the_migration(
        "settings.changed", "auth.superadmin_granted", "retention.purged"
    )
    assert _run_backfill() == 0
    assert set(_scopes().values()) == {INSTALL_SCOPE}


def test_a_mixed_trail_is_split_the_way_the_live_table_would_split_it():
    """The realistic case, and the one that catches a prefix list that is
    right about the examples somebody thought of."""
    _rows_predating_the_migration(
        "review.check_ran", "settings.changed", "kb.uploaded", "llm.call"
    )
    _run_backfill()
    assert _scopes() == {
        "review.check_ran": "irb_review",
        "kb.uploaded": "irb_review",
        "settings.changed": INSTALL_SCOPE,
        "llm.call": INSTALL_SCOPE,
    }


def test_the_backfill_matches_on_the_first_segment_not_a_substring():
    """`LIKE 'study.%'`, not `LIKE 'study%'`. The second would claim a
    `studywide.*` event type for IRB Review on the strength of a shared
    spelling — the same first-segment rule `scope_for_event_type` applies at
    write time, and the two must not disagree about the same row.

    Mutation: change the pattern to `f"{prefix}%"`.
    """
    _rows_predating_the_migration("study.created", "studywide.rollup")
    _run_backfill()
    assert _scopes() == {
        "study.created": "irb_review",
        "studywide.rollup": INSTALL_SCOPE,
    }


def test_the_backfill_is_idempotent():
    """A migration re-run, or a partially-applied one resumed, must not
    change the answer."""
    _rows_predating_the_migration("review.check_ran", "settings.changed")
    first = _run_backfill()
    before = _scopes()
    _run_backfill()
    assert _scopes() == before
    assert first == 1


def test_the_backfill_does_not_touch_the_hash_chain():
    """It rewrites `scope` on every IRB Review row, and the chain must still
    verify — the same property that let 0030 add the column at all.

    Mutation: have `backfill_scopes` also normalise `event_type` (a plausible
    tidy-up). The chain breaks, and on a real install that break is
    indistinguishable from tampering.
    """
    from audit.chain import verify_chain

    _rows_predating_the_migration("review.check_ran", "settings.changed")
    _run_backfill()
    with SessionLocal() as s:
        report = verify_chain(s)
    assert report.ok and report.rows_checked >= 2


def test_the_migration_and_the_live_table_do_not_contradict_each_other():
    """One direction only, deliberately.

    A prefix the migration calls `irb_review` that `EVENT_SCOPES` calls
    `install` is a bug: the same event type would mean one thing for rows
    written before the upgrade and another for rows written after, in one
    table, with nothing to distinguish them.

    The reverse is NOT a bug and is not asserted. `EVENT_SCOPES` will grow
    prefixes — Consent's, first — and a migration is a record of what was
    done on the day it ran, not a live view. Requiring the two to stay equal
    would force every future module to edit a shipped migration, which is how
    history gets rewritten.

    Compared per EVENT TYPE since `EVENT_SCOPES` stopped being keyed by
    prefix (2026-09-04): every classified event type under a prefix the
    migration backfills as `irb_review` must still be `irb_review`. That is
    the same claim as before, expressed against the finer table — and it is
    now able to catch a per-event-type entry that disagrees with the
    migration's coarser sweep, which the prefix comparison could not see.
    """
    module = _migration()
    prefixes = set(module._IRB_REVIEW_PREFIXES)
    for event_type, scope in EVENT_SCOPES.items():
        if event_type.split(".", 1)[0] not in prefixes:
            continue
        assert scope == "irb_review", (
            f"migration 0030 backfills {event_type!r} as irb_review, but "
            f"src/audit/scope.py now calls it {scope!r} — the same event "
            "type would mean two different things in one table"
        )
