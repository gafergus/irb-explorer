"""Audit export — CSV, JSONL, PDF, each carrying the chain manifest.

The manifest is what turns a download into a WITNESS: an auditor holding last
quarter's export can show the head hash no longer matches, which is the only
protection the chain has against someone who can rewrite rows and recompute it.
"""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Iterator
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from audit.chain import verify_chain
from audit.query import AuditFilter, count_events, iter_events
from audit.redact import get_or_create_salt, redact_event
from db.models import AuditEvent

CSV_COLUMNS = [
    "timestamp",
    "event_type",
    "submission_id",
    "user_id",
    "user_id_fk",
    "seq",
    "row_hash",
    "payload",
]


def event_to_dict(event: AuditEvent) -> dict:
    return {
        "id": event.id,
        "timestamp": event.timestamp.isoformat() if event.timestamp else None,
        "event_type": event.event_type,
        "submission_id": event.submission_id,
        "user_id": event.user_id,
        "user_id_fk": event.user_id_fk,
        "seq": event.seq,
        "prev_hash": event.prev_hash,
        "row_hash": event.row_hash,
        "payload": event.payload or {},
    }


def build_manifest(
    session: Session, filt: AuditFilter, *, redaction: str, row_count: int
) -> dict:
    """The witness block embedded in every export."""
    report = verify_chain(session)
    return {
        "head_hash": report.head_hash,
        "head_seq": report.seq,
        "chain_ok": report.ok,
        "chain_rows_checked": report.rows_checked,
        "chain_first_divergent_id": report.first_divergent_id,
        "exported_at": datetime.now(tz=timezone.utc).isoformat(),
        "redaction": redaction,
        "row_count": row_count,
        "filter": filt.model_dump(mode="json", exclude_defaults=True),
    }


def _prepare(session: Session, filt: AuditFilter, redaction: str) -> Iterator[dict]:
    """Yield export-ready dicts lazily, redacting when asked."""
    salt = get_or_create_salt() if redaction == "redacted" else ""
    for event in iter_events(session, filt):
        row = event_to_dict(event)
        yield redact_event(row, salt=salt) if redaction == "redacted" else row


def stream_jsonl(
    session: Session, filt: AuditFilter, *, redaction: str, manifest: dict | None = None
) -> Iterator[str]:
    """Lossless: one event per line, payload nested and intact.

    ``manifest`` is passed in by the route so the header and the
    ``audit.exported`` event agree on one head hash. Built here only when the
    function is used directly (tests).
    """
    if manifest is None:
        manifest = build_manifest(
            session, filt, redaction=redaction, row_count=count_events(session, filt)
        )
    yield json.dumps({"_manifest": manifest}, default=str) + "\n"
    for row in _prepare(session, filt, redaction):
        yield json.dumps(row, default=str) + "\n"


def stream_csv(
    session: Session, filt: AuditFilter, *, redaction: str, manifest: dict | None = None
) -> Iterator[str]:
    """Flat columns for Excel; payload as a JSON string in the last column."""
    if manifest is None:
        manifest = build_manifest(
            session, filt, redaction=redaction, row_count=count_events(session, filt)
        )
    for key, value in manifest.items():
        yield f"# {key}: {json.dumps(value, default=str)}\n"

    buffer = io.StringIO()
    writer = csv.DictWriter(
        buffer, fieldnames=CSV_COLUMNS, extrasaction="ignore", lineterminator="\n"
    )
    writer.writeheader()
    yield buffer.getvalue()

    for row in _prepare(session, filt, redaction):
        buffer.seek(0)
        buffer.truncate(0)
        flat = dict(row)
        flat["payload"] = json.dumps(flat.get("payload") or {}, default=str)
        writer.writerow(flat)
        yield buffer.getvalue()
