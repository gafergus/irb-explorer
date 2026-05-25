"""Single-pass retention sweep.

`run_retention_sweep()` is idempotent and safe to invoke repeatedly: rows
with `retention_purged_at IS NOT NULL` are skipped. Operators can trigger
it from the admin panel; a scheduled invocation lands alongside the Arq
swap in a later phase.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select

from audit.log import record_event
from db.models import Document, LLMCall
from db.session import SessionLocal
from ingest.storage import get_storage_backend
from settings.models import RetentionSettings
from settings.store import SettingsGroup, get_group

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class RetentionSweepReport:
    documents_purged: int
    llm_calls_purged: int
    blob_delete_failures: int
    ran_at: datetime


def _now() -> datetime:
    return datetime.utcnow()


def _document_blob_locators(row: Document) -> list[str]:
    locators: list[str] = []
    for attr in ("original_path", "parsed_path", "deidentified_path"):
        val = getattr(row, attr, None)
        if val:
            locators.append(val)
    return locators


def run_retention_sweep(
    *,
    now: datetime | None = None,
    user_id: str | None = None,
) -> RetentionSweepReport:
    """Walk past-window rows, delete blobs, tombstone rows.

    `user_id` (the operator triggering the sweep) is attached to each
    `retention.purged` audit row for traceability.
    """
    cfg = get_group(SettingsGroup.RETENTION)
    assert isinstance(cfg, RetentionSettings)
    backend = get_storage_backend()

    sweep_at = now or _now()
    doc_cutoff = sweep_at - timedelta(days=cfg.originals_days)
    llm_cutoff = sweep_at - timedelta(days=cfg.llm_blobs_days)

    documents_purged = 0
    llm_calls_purged = 0
    blob_delete_failures = 0

    with SessionLocal() as session:
        doc_rows = list(
            session.scalars(
                select(Document).where(
                    Document.created_at < doc_cutoff,
                    Document.retention_purged_at.is_(None),
                )
            )
        )
        for row in doc_rows:
            blobs_deleted: list[str] = []
            for locator in _document_blob_locators(row):
                try:
                    backend.delete(locator)
                    blobs_deleted.append(locator)
                except Exception as exc:
                    blob_delete_failures += 1
                    log.warning(
                        "retention.delete_failed locator=%s error=%s",
                        locator,
                        exc,
                    )
            row.retention_purged_at = sweep_at
            record_event(
                event_type="retention.purged",
                user_id=user_id,
                submission_id=row.submission_id,
                payload={
                    "kind": "document",
                    "document_id": row.id,
                    "blobs_deleted": len(blobs_deleted),
                    "created_at": row.created_at.isoformat(),
                },
                session=session,
            )
            documents_purged += 1

        llm_rows = list(
            session.scalars(
                select(LLMCall).where(
                    LLMCall.timestamp < llm_cutoff,
                    LLMCall.retention_purged_at.is_(None),
                )
            )
        )
        for row in llm_rows:
            # LLM blobs are content-deduped by hash. We tombstone the row
            # here but defer physical deletion to storage-side lifecycle
            # rules so a still-referenced hash isn't yanked out from under
            # another row.
            row.retention_purged_at = sweep_at
            record_event(
                event_type="retention.purged",
                user_id=user_id,
                submission_id=row.submission_id,
                payload={
                    "kind": "llm_call",
                    "llm_call_id": row.id,
                    "input_hash": row.input_hash,
                    "output_hash": row.output_hash,
                    "timestamp": row.timestamp.isoformat(),
                },
                session=session,
            )
            llm_calls_purged += 1

        session.commit()

    return RetentionSweepReport(
        documents_purged=documents_purged,
        llm_calls_purged=llm_calls_purged,
        blob_delete_failures=blob_delete_failures,
        ran_at=sweep_at,
    )
