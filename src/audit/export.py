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
from xml.sax.saxutils import escape

from sqlalchemy.orm import Session

from audit.chain import verify_chain
from audit.query import AuditFilter, count_events, iter_events
from audit.redact import get_or_create_salt, redact_event, redact_filter
from db.models import AuditEvent

CSV_COLUMNS = [
    "timestamp",
    "event_type",
    "submission_id",
    "user_id",
    "user_id_fk",
    "user_name",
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
        # The attribution snapshot (migration 0031). An export read years
        # later must still name the actor, and a `users` table it can be
        # joined against is not part of the export.
        "user_name": event.user_name,
        "seq": event.seq,
        "prev_hash": event.prev_hash,
        "row_hash": event.row_hash,
        "payload": event.payload or {},
    }


def build_manifest(
    session: Session, filt: AuditFilter, *, redaction: str, row_count: int
) -> dict:
    """The witness block embedded in every export.

    The manifest is emitted IN the file — CSV comment header, JSONL
    ``_manifest`` line, PDF cover block — so in redacted mode its copy of the
    filter goes through the same classification as the event payload's does.
    See audit.redact.redact_filter for which fields are kept and why.
    """
    report = verify_chain(session)
    filter_dump = filt.model_dump(mode="json", exclude_defaults=True)
    return {
        "head_hash": report.head_hash,
        "head_seq": report.seq,
        "chain_ok": report.ok,
        "chain_rows_checked": report.rows_checked,
        "chain_first_divergent_id": report.first_divergent_id,
        "exported_at": datetime.now(tz=timezone.utc).isoformat(),
        "redaction": redaction,
        "row_count": row_count,
        "filter": redact_filter(filter_dump) if redaction == "redacted" else filter_dump,
    }


def _resolve_salt(redaction: str, salt: str | None) -> str:
    """The pseudonym salt for this export.

    The route passes one in, deliberately: ``get_or_create_salt`` WRITES a
    `settings.changed` audit event the first time it runs, and that write
    advances the chain head. Materialising it lazily here would fire that
    write from inside the response body, after a manifest claiming a
    particular head hash had already been streamed. Resolved here only when
    a caller uses these functions directly (tests).
    """
    if redaction != "redacted":
        return ""
    return salt if salt is not None else get_or_create_salt()


def _prepare(
    session: Session, filt: AuditFilter, redaction: str, salt: str
) -> Iterator[dict]:
    """Yield export-ready dicts lazily, redacting when asked."""
    for event in iter_events(session, filt):
        row = event_to_dict(event)
        yield redact_event(row, salt=salt) if redaction == "redacted" else row


def stream_jsonl(
    session: Session,
    filt: AuditFilter,
    *,
    redaction: str,
    manifest: dict | None = None,
    salt: str | None = None,
) -> Iterator[str]:
    """Lossless: one event per line, payload nested and intact.

    ``manifest`` is passed in by the route so the header and the
    ``audit.exported`` event agree on one head hash. Built here only when the
    function is used directly (tests).
    """
    resolved_salt = _resolve_salt(redaction, salt)
    if manifest is None:
        manifest = build_manifest(
            session, filt, redaction=redaction, row_count=count_events(session, filt)
        )
    yield json.dumps({"_manifest": manifest}, default=str) + "\n"
    for row in _prepare(session, filt, redaction, resolved_salt):
        yield json.dumps(row, default=str) + "\n"


#: Leading characters Excel (and LibreOffice) treat as the start of a formula.
_FORMULA_PREFIXES = ("=", "+", "-", "@")


def _csv_safe(value: object) -> object:
    """Neutralise a spreadsheet formula hiding in a cell value.

    CSV exists in this feature so a QA officer can open the record in Excel,
    which executes any cell beginning `=`, `+`, `-` or `@`. Prefixing a single
    quote DELIBERATELY ALTERS THE VALUE — the exported cell is no longer
    byte-identical to what is stored. That is the trade: JSONL remains the
    lossless format and is what to diff against the database; CSV is the
    convenience format and is made safe to open.
    """
    if isinstance(value, str) and value.startswith(_FORMULA_PREFIXES):
        return "'" + value
    return value


def stream_csv(
    session: Session,
    filt: AuditFilter,
    *,
    redaction: str,
    manifest: dict | None = None,
    salt: str | None = None,
) -> Iterator[str]:
    """Flat columns for Excel; payload as a JSON string in the last column."""
    resolved_salt = _resolve_salt(redaction, salt)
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

    for row in _prepare(session, filt, redaction, resolved_salt):
        buffer.seek(0)
        buffer.truncate(0)
        flat = dict(row)
        flat["payload"] = json.dumps(flat.get("payload") or {}, default=str)
        writer.writerow({k: _csv_safe(v) for k, v in flat.items()})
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


def _para(text: object, style) -> Paragraph:
    """A Paragraph carrying ``text`` LITERALLY.

    reportlab's Paragraph parses a mini-XML dialect, so unescaped content is
    both a crash and a fidelity bug. `<b>x` raises (`parse ended with 1
    unclosed tags`) — reachable from ordinary data, since `parse.failed` /
    `deid.failed` store `str(exc)[:500]` from a broad except around raw
    document parsing and parser exceptions routinely contain `<`. And where
    it does NOT crash, `<b>bold</b>` in a payload renders as bold rather than
    printing: a compliance chronology silently reformatting its own evidence
    is wrong even when it succeeds.
    """
    return Paragraph(escape(str(text)), style)


def _actor(row: dict, style) -> Paragraph:
    """The User cell: who acted, by name, over the id it resolved from.

    The PDF is the format handed to an auditor, and it used to print
    `user_id` alone — a uuid on every row a real user wrote, and a uuid names
    nobody. The attribution snapshot (`user_name`, migration 0031) is exactly
    what makes that row readable years later without a `users` table to join
    against, and CSV and JSONL have carried it since; the formatted
    chronology dropped it.

    `<br/>` is the only markup: both halves go through `escape` separately,
    for the reason in :func:`_para`. In a redacted export both arrive already
    pseudonymised (`redact.py::_IDENTITY_COLUMNS`), so this prints whatever
    redaction decided rather than deciding anything itself.
    """
    name = str(row.get("user_name") or "").strip()
    actor = str(row.get("user_id") or "").strip()
    if not name and not actor:
        return Paragraph("—", style)
    if not name:
        return Paragraph(escape(actor), style)
    if not actor or actor == name:
        return Paragraph(f"<b>{escape(name)}</b>", style)
    return Paragraph(f"<b>{escape(name)}</b><br/>{escape(actor)}", style)


def render_pdf(
    session: Session,
    filt: AuditFilter,
    *,
    redaction: str,
    manifest: dict | None = None,
    salt: str | None = None,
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

    rows = list(_prepare(session, filt, redaction, _resolve_salt(redaction, salt)))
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

    # Only the <b> and <br/> here are markup; the manifest's own keys and
    # values are escaped, because `filter` interpolates analyst-typed text
    # (a payload_contains containing `<` would otherwise kill every PDF).
    #
    # `filter` is always kept, even when empty (`k == "filter"` short-circuits
    # the emptiness check below) — CSV and JSONL print every manifest key
    # unconditionally, so an unfiltered export's `filter: {}` line would
    # otherwise appear in two formats and silently vanish from the third,
    # which reads as a discrepancy to anyone diffing two copies of the same
    # export. Every other manifest key keeps the drop-if-empty behaviour
    # (e.g. a null `chain_first_divergent_id` on a clean chain).
    cover = "<br/>".join(
        f"<b>{escape(str(k))}</b>: {escape(str(v))}"
        for k, v in manifest.items()
        if k == "filter" or v not in (None, {}, [])
    )
    story += [Paragraph(cover, styles["BodyText"]), Spacer(1, 0.25 * inch)]

    data = [["Timestamp", "Event", "Submission", "User", "Payload"]]
    for row in rows:
        data.append(
            [
                _para(row.get("timestamp") or "", styles["BodyText"]),
                _para(row.get("event_type") or "", styles["BodyText"]),
                _para(row.get("submission_id") or "—", styles["BodyText"]),
                _actor(row, styles["BodyText"]),
                _para(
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
