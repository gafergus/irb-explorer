"""Blob retention sweeper.

Walks `documents` and `llm_calls` rows past the configured window and
deletes the linked blob storage objects, tombstoning the row with
`retention_purged_at` so the audit trail still resolves.

Default window is 3 years per regulatory agreement (2026-05-24); the
admin panel can extend but the `RetentionSettings` model enforces the
1095-day floor.

LLM-blob handling: blobs are content-deduped by SHA-256 hash, so multiple
llm_calls rows may reference the same blob. The sweeper tombstones the
row but does NOT delete the shared blob — physical purge of content
should be driven by storage-side lifecycle rules (e.g. S3 lifecycle
expiration on the `llm/` prefix). Document blobs are 1:1 with rows and
are deleted directly.
"""

from .sweeper import RetentionSweepReport, run_retention_sweep

__all__ = ["RetentionSweepReport", "run_retention_sweep"]
