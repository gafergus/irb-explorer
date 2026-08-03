"""Admin API for the audit trail — browse, aggregate, verify, export.

Admin-only: the parent router in api/admin/__init__.py applies
Depends(require_admin) to everything mounted here.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel
from sqlalchemy import String as SAString
from sqlalchemy import cast, distinct, func, select

from audit.chain import ChainReport, verify_chain
from audit.export import (
    PdfTooLarge,
    build_manifest,
    event_to_dict,
    render_pdf,
    stream_csv,
    stream_jsonl,
)
from audit.log import record_event
from audit.query import AuditFilter, build_query, count_events, fetch_page
from auth.dependency import AuthUser, require_admin
from db.models import AuditEvent
from db.session import SessionLocal

router = APIRouter(prefix="/audit")


def _filter(
    start: datetime | None = None,
    end: datetime | None = None,
    event_types: Annotated[list[str] | None, Query()] = None,
    submission_id: str | None = None,
    user: str | None = None,
    payload_contains: str | None = None,
) -> AuditFilter:
    """One dependency so all five routes bind the filter identically."""
    return AuditFilter(
        start=start,
        end=end,
        event_types=event_types or [],
        submission_id=submission_id,
        user=user,
        payload_contains=payload_contains,
    )


_Filter = Annotated[AuditFilter, Depends(_filter)]


def _is_failure(event_type: str) -> bool:
    """Failure event types use BOTH shapes across the codebase.

    Six are `foo_failed` (triage.run_failed, review.check_failed, …) but
    pipeline.py writes `parse.failed` and `deid.failed` with a dot. An
    `endswith("_failed")` test silently omits Stage-1 intake failures — the
    path every submission takes before anything else.
    """
    return event_type.endswith("_failed") or event_type.endswith(".failed")


class EventsPage(BaseModel):
    events: list[dict]
    next_cursor: str | None
    total: int


@router.get("/events", response_model=EventsPage)
def list_events(
    filt: _Filter, cursor: str | None = None, limit: int = 100
) -> EventsPage:
    with SessionLocal() as s:
        rows, next_cursor = fetch_page(s, filt, cursor=cursor, limit=min(limit, 500))
        return EventsPage(
            events=[event_to_dict(r) for r in rows],
            next_cursor=next_cursor,
            total=count_events(s, filt),
        )


class Summary(BaseModel):
    total: int
    failures: int
    by_type: list[dict]
    by_day: list[dict]
    distinct_submissions: int


@router.get("/summary", response_model=Summary)
def summary(filt: _Filter) -> Summary:
    """Region A aggregates. GROUP BY in SQL — never fetch-all-then-count."""
    with SessionLocal() as s:
        base = build_query(filt).subquery()

        by_type = [
            {"event_type": row.event_type, "count": row.n}
            for row in s.execute(
                select(base.c.event_type, func.count().label("n"))
                .group_by(base.c.event_type)
                .order_by(func.count().desc())
            )
        ]
        # Date bucket as a string prefix — portable across SQLite and Postgres
        # without either backend's date-truncation dialect.
        day = func.substr(cast(base.c.timestamp, SAString), 1, 10)
        by_day = [
            {"day": row[0], "count": row.n}
            for row in s.execute(
                select(day, func.count().label("n")).group_by(day).order_by(day)
            )
        ]
        distinct_subs = s.execute(
            select(func.count(distinct(base.c.submission_id)))
        ).scalar_one()

        return Summary(
            total=count_events(s, filt),
            failures=sum(
                t["count"] for t in by_type if _is_failure(t["event_type"])
            ),
            by_type=by_type,
            by_day=by_day,
            distinct_submissions=distinct_subs or 0,
        )


class Facets(BaseModel):
    event_types: list[str]
    users: list[str]


@router.get("/facets", response_model=Facets)
def facets() -> Facets:
    with SessionLocal() as s:
        types = sorted(
            r[0] for r in s.execute(select(distinct(AuditEvent.event_type))) if r[0]
        )
        users = sorted(
            r[0] for r in s.execute(select(distinct(AuditEvent.user_id))) if r[0]
        )
    return Facets(event_types=types, users=users)


@router.get("/verify", response_model=ChainReport)
def verify() -> ChainReport:
    with SessionLocal() as s:
        return verify_chain(s)


@router.get("/export")
def export(
    filt: _Filter,
    current_user: Annotated[AuthUser, Depends(require_admin)],
    format: Literal["csv", "jsonl", "pdf"] = "csv",
    redaction: Literal["full", "redacted"] = "full",
):
    """Stream the filtered record. Scope always follows the current filter."""
    with SessionLocal() as s:
        total = count_events(s, filt)
        # Build the manifest ONCE, here. The streaming body runs later in its
        # own session, by which point the audit.exported event below has landed
        # and moved the head — so a manifest built inside the stream would
        # disagree with the head recorded in the export's own audit event.
        manifest = build_manifest(s, filt, redaction=redaction, row_count=total)
        head = manifest["head_hash"]

        if format == "pdf":
            try:
                body = render_pdf(s, filt, redaction=redaction, manifest=manifest)
            except PdfTooLarge as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc

    # The audit trail records its own egress, including WHICH version of
    # history each copy witnessed.
    record_event(
        event_type="audit.exported",
        user_id=current_user.email,
        payload={
            "format": format,
            "redaction": redaction,
            "row_count": total,
            "head_hash": head,
            "filter": filt.model_dump(mode="json", exclude_defaults=True),
        },
    )

    stamp = datetime.utcnow().strftime("%Y%m%d-%H%M%S")
    name = f"audit-{stamp}.{format}"
    disposition = {"Content-Disposition": f'attachment; filename="{name}"'}

    if format == "pdf":
        return Response(body, media_type="application/pdf", headers=disposition)

    def _generate():
        with SessionLocal() as session:
            streamer = stream_csv if format == "csv" else stream_jsonl
            yield from streamer(
                session, filt, redaction=redaction, manifest=manifest
            )

    media = "text/csv" if format == "csv" else "application/x-ndjson"
    return StreamingResponse(_generate(), media_type=media, headers=disposition)
