"""Admin API for the audit trail — browse, aggregate, verify, export.

**Any admin may reach this surface; the ROWS decide what they see.** The
router asks for `require_any_module_admin` — deliberately the weakest admin
claim in the system — and `_filter` sets `AuditFilter.scopes` from
`visible_scopes(current_user)`, read off the authenticated user and never off
the query string. The door is not the answer here; the filter is.

That is a return, not a widening. Before the scope column this router sat on
`require_module_admin(Module.IRB_REVIEW)`, because with every event in one
untagged table "IRB Review's trail" was a statement about the only module with
a surface rather than a filter a database could apply — and admin of *any*
module was otherwise enough to export every study the institution had ever
reviewed. That was fail-closed and right, and it left `OPEN-AUDIT-SCOPE`: a
system administrator could change the LLM provider and then not read the log
of having done so. Migration 0030 tagged the rows, so the question moved from
"who may open this screen" to "which rows are theirs", which is where it
belonged.

**Why the weak gate cannot escalate.** `visible_scopes` returns a list of
`Module` values the caller ADMINISTERS, and never `install`; only
`is_system_admin` short-circuits to `None` (unrestricted). So a Consent-only
admin reaching `/events` gets `scope IN ('consent')` — no IRB Review row is
reachable through any parameter they control — and an admin of BOTH modules
still gets no install-wide row, which is the property the system tier exists
to protect. Because the bound rides the shared `AuditFilter`, browse,
summary, facets and all three export formats inherit it by construction;
gating only `/export` would have moved the hole rather than closed it, since
browse returns the same payloads one page at a time.

**The manifest still witnesses the whole chain.** `build_manifest` calls
`verify_chain(session)` over the entire table for every caller, whatever the
filter. An export therefore shows only permitted rows while carrying a
witness asserting the whole log is intact — integrity and visibility were
already separate here, and scope is a read concern only. `scopes` is in
`MANIFEST_SAFE_FILTER_FIELDS`, so a scoped export says on its face that it is
scoped; otherwise the gap between `row_count` and `chain_rows_checked` reads
as missing data.

**The accepted cost, stated so nobody rediscovers it as a bug** (product
owner, 2026-09-04): a module admin cannot see install-wide events — including
`llm.*`, so not even the record of the calls their own module's reviews made.
If that becomes a real complaint the fix is a third scope, not a widening of
this one. See `audit/scope.py`.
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
    PDF_MAX_EVENTS,
    PdfTooLarge,
    build_manifest,
    event_to_dict,
    render_pdf,
    stream_csv,
    stream_jsonl,
)
from audit.log import record_event
from audit.query import AuditFilter, build_query, count_events, fetch_page
from audit.redact import get_or_create_salt
from auth.dependency import (
    AuthUser,
    get_current_user,
    require_any_module_admin,
    visible_scopes,
)
from db.session import SessionLocal
from settings.store import encryption_key_available

router = APIRouter(
    prefix="/audit",
    dependencies=[Depends(require_any_module_admin())],
)

# One copy of the operator-facing explanation, quoted by both the pre-flight
# capability endpoint and the export route's 503.
_REDACTION_KEY_REASON = (
    "Redacted export requires SETTINGS_ENCRYPTION_KEY to be set (it stores "
    "the per-instance HMAC pseudonymisation salt in the encrypted settings "
    "table). Generate one with: python -c \"from cryptography.fernet import "
    'Fernet; print(Fernet.generate_key().decode())" and set it in the '
    "environment before retrying. Full-mode export does not need this key "
    "and is unaffected."
)


def _redaction_unavailable_reason() -> str | None:
    """``None`` when a redacted export can be served; the reason when not.

    THE one place the missing-key condition is evaluated. The export route
    and ``/export-capability`` both call it, so the pre-flight the UI trusts
    and the error the server raises are the same test on the same state —
    a second, independently-written condition would eventually disagree and
    the UI would offer a button that 503s (or hide one that works).

    Narrow on purpose: only the missing-key case is reported as a
    configuration problem. A wrong-key decryption failure is a plain
    RuntimeError and must still surface as an uncaught 500 rather than being
    mislabelled "just configure the key".
    """
    if not encryption_key_available():
        return _REDACTION_KEY_REASON
    return None


def _filter(
    current_user: Annotated[AuthUser, Depends(get_current_user)],
    start: datetime | None = None,
    end: datetime | None = None,
    event_types: Annotated[list[str] | None, Query()] = None,
    submission_id: str | None = None,
    user: str | None = None,
    payload_contains: str | None = None,
) -> AuditFilter:
    """One dependency so every filtered route binds the filter identically.

    **`scopes` is the access rule and is the one field not read from the
    request.** It comes from `visible_scopes(current_user)`, so no query
    parameter can widen it; there is no `scopes=` in the signature above, and
    adding one would be adding a way to ask for somebody else's module.

    Every filtered route binds THIS dependency, which is what makes browse,
    summary, facets and export agree — the same reason `audit/query.py` has
    one builder. A route that built its own filter would be outside the rule.
    """
    return AuditFilter(
        start=start,
        end=end,
        event_types=event_types or [],
        submission_id=submission_id,
        user=user,
        payload_contains=payload_contains,
        scopes=visible_scopes(current_user),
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


class AuditEventOut(BaseModel):
    """One audit row as the API returns it — mirrors ``event_to_dict``.

    Typed rather than a bare dict so `openapi-typescript` emits a real
    interface for the timeline to build on; a `Record<string, unknown>[]`
    would put the one screen that reads the audit trail outside the
    compiler's reach (CLAUDE.md: vocabulary is enforced at the component
    layer). ``payload`` stays a dict because it genuinely is free-form —
    56 event types, each with its own shape.
    """

    id: str
    timestamp: str | None
    event_type: str
    submission_id: str | None
    user_id: str | None
    user_id_fk: str | None
    #: Attribution snapshot: who acted, named, as of the event. Survives the
    #: deletion of the account `user_id_fk` points at.
    user_name: str | None
    seq: int | None
    prev_hash: str | None
    row_hash: str | None
    payload: dict


class EventsPage(BaseModel):
    events: list[AuditEventOut]
    next_cursor: str | None
    total: int


@router.get("/events", response_model=EventsPage)
def list_events(
    filt: _Filter,
    # Constrained HERE so FastAPI rejects bad input with a 422 before any of
    # this runs. The spec wants filter state URL-synced and pasteable, which
    # makes a stale bookmark ordinary traffic: `?cursor=abc` used to reach a
    # bare int() and 500, `?limit=-1` indexed backwards into the page and
    # raised IndexError, and `?limit=0` returned zero rows WITH a non-null
    # cursor — a "load more" loop that never terminates.
    #
    # The pattern bounds the cursor to the REAL domain of `audit_events.seq`
    # rather than to a digit count. History, because the bound moved twice for
    # the same reason:
    #   - a bare `\d+` let a 21-digit cursor through; `int()` parsed it and
    #     SQLite's signed-64-bit column raised OverflowError — a 500 from a
    #     pasted URL.
    #   - `{0,18}` fixed that on SQLite and was still wrong: `seq` is
    #     `sa.Integer()`, which is INT4 on Postgres, so a 10-digit cursor above
    #     2147483647 raised NumericValueOutOfRange — the same 500, one backend
    #     over. Found the first time the suite ran against Postgres.
    # The alternation below admits 0-9 digits, or exactly 10 digits up to
    # 2147483647, so an out-of-range cursor is a 422 on BOTH backends.
    # `parse_cursor` re-checks the range, since it is also called directly.
    #
    # The empty alternative also admits `""`, so a URL-synced control that
    # renders `?cursor=` round-trips the same as omitting the param — an
    # earlier `\d+` rejected that before `parse_cursor` (which treats "" as
    # "no cursor") ever ran.
    cursor: Annotated[
        str | None,
        Query(pattern=r"^(\d{0,9}|1\d{9}|20\d{8}|21[0-3]\d{7}|214[0-6]\d{6}"
                      r"|2147[0-3]\d{5}|21474[0-7]\d{4}|214748[0-2]\d{3}"
                      r"|2147483[0-5]\d{2}|21474836[0-3]\d|214748364[0-7])$"),
    ] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> EventsPage:
    with SessionLocal() as s:
        rows, next_cursor = fetch_page(s, filt, cursor=cursor, limit=limit)
        return EventsPage(
            events=[AuditEventOut(**event_to_dict(r)) for r in rows],
            next_cursor=next_cursor,
            total=count_events(s, filt),
        )


class TypeCount(BaseModel):
    """One bar of the top-event-types chart."""

    event_type: str
    count: int


class DayCount(BaseModel):
    """One bar of the volume-over-time chart. ``day`` is an ISO date prefix."""

    day: str
    count: int


class Summary(BaseModel):
    total: int
    failures: int
    by_type: list[TypeCount]
    by_day: list[DayCount]
    distinct_submissions: int


@router.get("/summary", response_model=Summary)
def summary(filt: _Filter) -> Summary:
    """Region A aggregates. GROUP BY in SQL — never fetch-all-then-count."""
    with SessionLocal() as s:
        base = build_query(filt).subquery()

        by_type = [
            TypeCount(event_type=row.event_type, count=row.n)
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
            DayCount(day=row[0], count=row.n)
            for row in s.execute(
                select(day, func.count().label("n")).group_by(day).order_by(day)
            )
        ]
        distinct_subs = s.execute(
            select(func.count(distinct(base.c.submission_id)))
        ).scalar_one()

        return Summary(
            total=count_events(s, filt),
            failures=sum(t.count for t in by_type if _is_failure(t.event_type)),
            by_type=by_type,
            by_day=by_day,
            distinct_submissions=distinct_subs or 0,
        )


class Facets(BaseModel):
    event_types: list[str]
    users: list[str]


@router.get("/facets", response_model=Facets)
def facets(filt: _Filter) -> Facets:
    """The filter dropdowns — read off the SAME query the rows come from.

    This used to select `distinct(event_type)` and `distinct(user_id)` from
    the whole table, and scoping the rows while leaving these global would
    have been a leak with the payloads removed: a Consent-only admin would be
    handed every event type IRB Review emits and the email address of every
    analyst working there. The facts about who does what, minus the content.

    Taking `_Filter` also means the dropdowns narrow with the current filter,
    which is what an analyst expects of a facet list anyway.
    """
    with SessionLocal() as s:
        base = build_query(filt).subquery()
        types = sorted(
            r[0] for r in s.execute(select(distinct(base.c.event_type))) if r[0]
        )
        users = sorted(
            r[0] for r in s.execute(select(distinct(base.c.user_id))) if r[0]
        )
    return Facets(event_types=types, users=users)


class ModeCapability(BaseModel):
    """Whether one redaction mode can be served, and why not if it cannot."""

    available: bool
    reason: str | None = None


class ExportCapability(BaseModel):
    """Pre-flight for the export controls.

    The export controls are plain navigation links (`<a download>`) because
    the response is a streamed file, so a non-200 cannot be caught in JS —
    the browser simply navigates and the operator sees a raw error page, or
    on the packaged desktop app, nothing at all. Everything that could make
    an export fail must therefore be knowable *before* the click.

    ``pdf_max_events`` is served rather than duplicated in the frontend so
    the cap the UI quotes is the cap the renderer enforces.
    """

    full: ModeCapability
    redacted: ModeCapability
    pdf_max_events: int


@router.get("/export-capability", response_model=ExportCapability)
def export_capability() -> ExportCapability:
    reason = _redaction_unavailable_reason()
    return ExportCapability(
        # Full mode reads nothing but audit_events; it has no configuration
        # dependency that can be missing.
        full=ModeCapability(available=True, reason=None),
        redacted=ModeCapability(available=reason is None, reason=reason),
        pdf_max_events=PDF_MAX_EVENTS,
    )


@router.get("/verify", response_model=ChainReport)
def verify() -> ChainReport:
    with SessionLocal() as s:
        return verify_chain(s)


@router.get("/export")
def export(
    filt: _Filter,
    current_user: Annotated[AuthUser, Depends(get_current_user)],
    format: Literal["csv", "jsonl", "pdf"] = "csv",
    redaction: Literal["full", "redacted"] = "full",
):
    """Stream the filtered record. Scope always follows the current filter."""
    # Materialise the pseudonym salt HERE, before anything is written or
    # streamed. On a first-ever redacted export get_or_create_salt() persists
    # the salt, which emits `settings.changed` and advances the chain head;
    # resolving it lazily inside the streaming generator would fire that write
    # after a manifest claiming a particular head hash had already gone out.
    #
    # get_or_create_salt() reads/writes the Fernet-encrypted settings store,
    # which needs SETTINGS_ENCRYPTION_KEY — a var `make dev` does not set.
    # Full-mode export needs no salt and is unaffected. The check is the
    # shared one (_redaction_unavailable_reason), so this 503 and the
    # pre-flight that disables the UI control can never disagree.
    if redaction == "redacted":
        reason = _redaction_unavailable_reason()
        if reason is not None:
            raise HTTPException(status_code=503, detail=reason)
        salt = get_or_create_salt()
    else:
        salt = ""

    with SessionLocal() as s:
        # Build the manifest ONCE, here. The streaming body runs later in its
        # own session, by which point the audit.exported event below has landed
        # and moved the head — so a manifest built inside the stream would
        # disagree with the head recorded in the export's own audit event.
        manifest = build_manifest(
            s, filt, redaction=redaction, row_count=count_events(s, filt)
        )
        head = manifest["head_hash"]

        # Bound the export at the head the manifest NAMES. Without this the
        # body — queried later, in a new session — also returns the
        # audit.exported event written below: one row more than row_count
        # claims, and a last row that no longer hashes to head_hash, so the
        # obvious auditor check ("does the tail hash to the head this file
        # claims?") fails on every export. Pinning also makes an export
        # deterministic under concurrent writes: two readers of the same
        # manifest see the same rows however busy the instance is.
        filt = filt.model_copy(update={"max_seq": manifest["head_seq"]})
        # Re-count under the bound so row_count describes exactly the rows the
        # body will carry, even if a write landed while the chain was verified.
        manifest["row_count"] = total = count_events(s, filt)

        if format == "pdf":
            try:
                body = render_pdf(
                    s, filt, redaction=redaction, manifest=manifest, salt=salt
                )
            except PdfTooLarge as exc:
                # 413, not 422: at 422 this would share a status with FastAPI's
                # validation errors, whose `detail` is a LIST — forcing a client
                # to discriminate two shapes at one status to show a message.
                raise HTTPException(status_code=413, detail=str(exc)) from exc

    # The audit trail records its own egress, including WHICH version of
    # history each copy witnessed.
    record_event(
        event_type="audit.exported",
        user_id=current_user.email,
        # The joinable FK, populated because this route actually holds an
        # authenticated User. Chain-safe: compute_row_hash has always hashed
        # user_id_fk, so rows written before this (which hashed "") still
        # recompute to their stored digest — populating the column does not
        # invalidate history. Redaction-safe: `user_id_fk` is in
        # audit/redact.py's _IDENTITY_COLUMNS, so a redacted export
        # pseudonymises it rather than shipping the raw user id. The actor's
        # NAME rides along too, resolved inside record_event and hashed with
        # the row (see compute_row_hash) — also in _IDENTITY_COLUMNS.
        user_id_fk=current_user.id,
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
                session, filt, redaction=redaction, manifest=manifest, salt=salt
            )

    media = "text/csv" if format == "csv" else "application/x-ndjson"
    return StreamingResponse(_generate(), media_type=media, headers=disposition)
