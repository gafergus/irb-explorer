"""Full vs redacted audit export.

Full is the compliance record — a redacted audit trail is not evidence. The
redacted variant exists for records that travel beyond the IRB office, and it
preserves CORRELATION (the same actor hashes the same) while removing identity.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets

from settings.models import AuditSettings
from settings.store import SettingsGroup, get_group, set_group

#: Payload keys that carry identity. Sourced from the record_event call sites
#: in src/ — see the structural test in tests/audit/test_redact.py, which is
#: written so a NEW event type with a new PII key fails rather than leaks.
#: `target_user_id` (src/api/admin/users.py) is the raw primary-key UUID of
#: the user a role change targets — GET /users returns the same id verbatim,
#: so it maps a "redacted" event straight back to a named person just like an
#: email would. `recorded_by` (src/api/admin/signal.py) is free-text — an
#: operator-entered person's name — so the email-regex backstop test would
#: not have caught it.
#:
#: `error` / `error_message` / `reason` are here, not in REVIEWED_SAFE_KEYS,
#: because they are freeform exception/failure text captured before
#: de-identification runs (e.g. src/pipeline.py:98 `parse.failed`, a broad
#: `except Exception` around raw document parsing — parser exceptions
#: routinely echo fragments of the offending content, malformed-encoding and
#: XML errors being the classic case). Their contents cannot be vouched for,
#: so the redacted variant drops them; the full export still keeps them —
#: it keeps everything, and diagnostics belong there.
#:
#: `filter` (src/api/admin/audit.py, `audit.exported`) is the serialized
#: `AuditFilter` an analyst ran before exporting — `filt.user` is a free-text
#: field an analyst can type a raw email or user id into to scope the query,
#: so the nested payload can carry identity that `redact_event` (which only
#: inspects TOP-LEVEL payload keys) cannot selectively scrub. Dropped whole,
#: same posture as `error`/`error_message`/`reason` above.
PII_KEYS = frozenset(
    {
        "email",
        "target_email",
        "username",
        "subject_id",
        "filename",
        "pi_name",
        "target_user_id",
        "recorded_by",
        "error",
        "error_message",
        "reason",
        "filter",
    }
)

#: Payload keys reviewed and found NOT to identify a person. Every key used in
#: src/ must appear here or in PII_KEYS; the structural test
#: (test_every_payload_key_in_src_is_classified) enforces it, so a new key
#: cannot ship unclassified. Enumerated by walking every `record_event(...,
#: payload={...})` call site in src/ as of 2026-08-02.
#:
#: `institution` (src/auth/dependency.py, auth.user_created) is deliberately
#: here, not in PII_KEYS: the recipient of a redacted export already knows
#: which institution produced it (it's the unit of "an export"), so the field
#: doesn't narrow who a pseudonymised actor is — it's already fully known.
REVIEWED_SAFE_KEYS = frozenset(
    {
        "action",
        "activated_by",
        "adequacy",
        "all_pass",
        "analyst_decision",
        "anchor",
        "applicability",
        "backend",
        "blob_ref",
        "blobs_deleted",
        "check_id",
        "chosen_primary",
        "clause_version",
        "closed_at",
        "completed_at",
        "count",
        "created_at",
        "cycle",
        "decision",
        "decisions",
        "document_id",
        "entered_at",
        "fields_changed",
        "format",
        "from_role",
        "gate",
        "group",
        "head_hash",
        "initial_submission_id",
        "input_hash",
        "input_tokens",
        "institution",
        "kind",
        "latency_ms",
        "letter_id",
        "llm_added_span_count",
        "llm_call_id",
        "llm_result",
        "missing_conditional",
        "missing_required",
        "model",
        "model_primary",
        "needs_human_review",
        "outcome",
        "output_hash",
        "output_tokens",
        "pack",
        "presidio_span_count",
        "previous_applicability",
        "prompt_id",
        "prompt_version",
        "proposed_review_type",
        "provider",
        "reason_code",
        "redaction",
        "result",
        "review_type",
        "row_count",
        "section_count",
        "severity",
        "source",
        "source_event_id",
        "stage",
        "status",
        "stipulation_seq",
        "study_id",
        "submission_id",
        "subpart_b",
        "subpart_c",
        "subpart_d",
        "suggested_outcome",
        "table_count",
        "timestamp",
        "to_role",
        "url",
        "version_id",
    }
)

#: `record_event(..., payload=<non-literal>)` call sites, keyed by
#: "path/relative/to/src.py:enclosing_function_name". The AST-based
#: structural test in tests/audit/test_redact.py can only classify keys of a
#: dict LITERAL passed as `payload=`; a variable is opaque to it. A new
#: indirect call site therefore fails the test until a human traces what the
#: variable can actually carry and adds it here with a comment recording
#: that review — the same discipline PII_KEYS/REVIEWED_SAFE_KEYS enforce for
#: literal keys, applied to the sites the literal-key scan cannot see.
REVIEWED_INDIRECT_PAYLOAD_SITES = frozenset(
    {
        # payload built inline at each call site as {"error": ..., possibly
        # "llm_call_id": ...}; `error` is in PII_KEYS (see above),
        # `llm_call_id` is in REVIEWED_SAFE_KEYS.
        "triage/runner.py:_record_run_failed",
        "review/runner.py:_record_run_failed",
        # payload is one of {"pack": pack_id} or {"pack": pack_id, "error":
        # str(exc)[:200]}; `pack` is in REVIEWED_SAFE_KEYS, `error` in
        # PII_KEYS.
        "api/admin/mlpacks.py:_bg_install",
        # payload is event.model_dump(mode="json") where `event` is a
        # telemetry.models.SuggestionSurfaced / SuggestionDispositioned —
        # pydantic models with extra="forbid" and pattern-constrained fields
        # that structurally forbid free text (CLAUDE.md hard constraint #9,
        # enforced independently by tests/telemetry/test_models.py). Content
        # is vouched for by that invariant, not by this review.
        "telemetry/emit.py:emit_suggestion_surfaced",
        "telemetry/emit.py:emit_suggestion_dispositioned",
    }
)

#: Row-level columns that identify a person.
_IDENTITY_COLUMNS = ("user_id", "user_id_fk")


def get_or_create_salt() -> str:
    """The per-instance HMAC salt, generated on first use.

    Re-reads immediately before writing: a rotating salt is not merely a
    race, it is a correctness bug. It would silently break correlation
    across exports — the same actor no longer hashing the same — which is
    the entire point of the redacted variant. If a concurrent first caller
    already persisted a salt between our first read and now, keep theirs
    instead of overwriting it with a fresh one.
    """
    cfg = get_group(SettingsGroup.AUDIT)
    assert isinstance(cfg, AuditSettings)
    if cfg.hmac_salt:
        return cfg.hmac_salt
    salt = secrets.token_hex(32)
    cfg = get_group(SettingsGroup.AUDIT)
    assert isinstance(cfg, AuditSettings)
    if cfg.hmac_salt:
        return cfg.hmac_salt
    set_group(SettingsGroup.AUDIT, AuditSettings(hmac_salt=salt))
    return salt


def _pseudonym(value: str, salt: str) -> str:
    """Stable 16-char pseudonym. Truncated because a full digest is unreadable
    in a spreadsheet and 64 bits is ample against a handful of analysts."""
    return hmac.new(salt.encode(), value.encode(), hashlib.sha256).hexdigest()[:16]


def redact_event(event_dict: dict, *, salt: str) -> dict:
    """Return a copy with identity pseudonymised and PII payload keys dropped."""
    out = dict(event_dict)
    for column in _IDENTITY_COLUMNS:
        if out.get(column):
            out[column] = _pseudonym(str(out[column]), salt)

    payload = out.get("payload") or {}
    out["payload"] = {k: v for k, v in payload.items() if k not in PII_KEYS}
    return out
