"""Canonical serialization for the audit hash chain.

A chain that breaks for FORMATTING reasons is worse than no chain: the operator
learns to ignore the banner. These tests pin the two things that would cause
that — dict ordering and timestamp precision.
"""

from __future__ import annotations

from datetime import datetime, timezone

from audit.chain import GENESIS_HASH, canonical_payload, compute_row_hash

_TS = datetime(2026, 8, 2, 12, 30, 45, 123456)


def _hash(**overrides) -> str:
    kwargs = dict(
        prev_hash=GENESIS_HASH,
        event_id="evt-1",
        timestamp=_TS,
        user_id="analyst@example.org",
        user_id_fk=None,
        submission_id="sub-1",
        event_type="review.check_ran",
        payload={"check_id": "risks_minimized", "outcome": "pass"},
    )
    kwargs.update(overrides)
    return compute_row_hash(**kwargs)


def test_genesis_hash_is_64_zeros():
    assert GENESIS_HASH == "0" * 64


def test_hash_is_64_hex_chars():
    assert len(_hash()) == 64
    assert set(_hash()) <= set("0123456789abcdef")


def test_payload_key_order_does_not_change_the_hash():
    """Python dict order is not a stability guarantee across processes."""
    a = _hash(payload={"check_id": "x", "outcome": "pass"})
    b = _hash(payload={"outcome": "pass", "check_id": "x"})
    assert a == b


def test_nested_payload_key_order_does_not_change_the_hash():
    a = _hash(payload={"outer": {"a": 1, "b": 2}})
    b = _hash(payload={"outer": {"b": 2, "a": 1}})
    assert a == b


def test_timezone_aware_and_naive_timestamps_agree():
    """SQLite stores naive datetimes; callers may pass aware ones."""
    aware = _TS.replace(tzinfo=timezone.utc)
    assert _hash(timestamp=aware) == _hash(timestamp=_TS)


def test_changing_any_field_changes_the_hash():
    base = _hash()
    assert _hash(event_type="review.check_failed") != base
    assert _hash(submission_id="sub-2") != base
    assert _hash(user_id="other@example.org") != base
    assert _hash(payload={"check_id": "y"}) != base
    assert _hash(prev_hash="a" * 64) != base


def test_none_and_empty_payload_agree():
    assert _hash(payload=None) == _hash(payload={})


def test_canonical_payload_is_compact_and_sorted():
    assert canonical_payload({"b": 1, "a": 2}) == '{"a":2,"b":1}'


def test_canonical_payload_survives_non_json_types():
    """default=str keeps a stray datetime from raising mid-write."""
    out = canonical_payload({"when": _TS})
    assert "2026-08-02" in out
