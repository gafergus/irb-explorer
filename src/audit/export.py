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


from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

#: A 50k-event PDF helps nobody. The cap is surfaced, never silently applied.
PDF_MAX_EVENTS = 5000


class PdfTooLarge(Exception):
    """The filter selects more events than the PDF renderer will format."""


def render_pdf(
    session: Session,
    filt: AuditFilter,
    *,
    redaction: str,
    manifest: dict | None = None,
) -> bytes:
    """Formatted chronology with the manifest as a cover block.

    Unlike CSV/JSONL this legitimately materialises — reportlab needs the whole
    table in memory to paginate it. That is exactly why the cap exists.
    """
    total = count_events(session, filt)
    if total > PDF_MAX_EVENTS:
        raise PdfTooLarge(
            f"This filter selects {total:,} events; the PDF report is "
            f"limited to {PDF_MAX_EVENTS:,}. Narrow the date range, or export "
            "as CSV or JSONL — both are unlimited."
        )

    rows = list(_prepare(session, filt, redaction))
    if manifest is None:
        manifest = build_manifest(
            session, filt, redaction=redaction, row_count=total
        )
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=letter, title="IRB Explorer — Audit Trail"
    )
    styles = getSampleStyleSheet()
    story = [Paragraph("IRB Explorer — Audit Trail", styles["Title"])]

    cover = "<br/>".join(
        f"<b>{k}</b>: {v}" for k, v in manifest.items() if v not in (None, {}, [])
    )
    story += [Paragraph(cover, styles["BodyText"]), Spacer(1, 0.25 * inch)]

    data = [["Timestamp", "Event", "Submission", "User", "Payload"]]
    for row in rows:
        data.append(
            [
                Paragraph(str(row.get("timestamp") or ""), styles["BodyText"]),
                Paragraph(row.get("event_type") or "", styles["BodyText"]),
                Paragraph(row.get("submission_id") or "—", styles["BodyText"]),
                Paragraph(row.get("user_id") or "—", styles["BodyText"]),
                Paragraph(
                    json.dumps(row.get("payload") or {}, default=str)[:300],
                    styles["BodyText"],
                ),
            ]
        )

    table = Table(
        data,
        repeatRows=1,
        colWidths=[1.2 * inch, 1.3 * inch, 1.0 * inch, 1.2 * inch, 2.3 * inch],
    )
    table.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
                ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("FONTSIZE", (0, 0), (-1, -1), 7),
            ]
        )
    )
    story.append(table)
    doc.build(story)
    return buffer.getvalue()
