"""Hash chaining for the audit trail — tamper-evidence.

Each row hashes its predecessor, so altering or deleting any row breaks every
hash after it. See docs/superpowers/specs/2026-08-02-audit-admin-screen-design.md §6.

WHAT THIS DOES AND DOES NOT BUY: chaining detects modification and deletion.
It does NOT stop tampering — anyone with database write access can rewrite rows
AND recompute the chain, and it verifies clean. The witness that makes this
evidence is the chain head embedded in every export (see audit/export.py): an
auditor holding an older export can show the head no longer matches.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime

GENESIS_HASH = "0" * 64


def canonical_payload(payload: dict | None) -> str:
    """Deterministic JSON for hashing.

    ``sort_keys`` because Python dict ordering is an implementation detail, not
    a stability guarantee across processes; fixed separators because whitespace
    would otherwise differ between json versions. ``default=str`` so a stray
    datetime in a payload cannot raise inside a write path.
    """
    return json.dumps(
        payload or {}, sort_keys=True, separators=(",", ":"), default=str
    )


def compute_row_hash(
    *,
    prev_hash: str,
    event_id: str,
    timestamp: datetime,
    user_id: str | None,
    user_id_fk: str | None,
    submission_id: str | None,
    event_type: str,
    payload: dict | None,
) -> str:
    """SHA-256 over the row's canonical serialization, chained to ``prev_hash``.

    The timestamp is normalised to naive microsecond ISO-8601: SQLite stores
    naive datetimes, callers sometimes pass aware ones, and the two must agree
    or the chain breaks on a round-trip.
    """
    stamp = timestamp.replace(tzinfo=None).isoformat(timespec="microseconds")
    material = "\n".join(
        [
            prev_hash,
            event_id,
            stamp,
            user_id or "",
            user_id_fk or "",
            submission_id or "",
            event_type,
            canonical_payload(payload),
        ]
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()
