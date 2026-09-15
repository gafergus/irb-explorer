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
        # `granted_to` (src/api/admin/vendor.py, `auth.superadmin_*`) is the
        # same thing as `target_user_id` above wearing a different name: the
        # raw `users.id` of the person a vendor grant was made to, and
        # GET /users returns that id verbatim. A redacted export that kept it
        # would name whoever held vendor access. The full export keeps it, and
        # "vendor access was used, and on what" still survives redaction via
        # `auth.superadmin_used` — which carries no identifier at all.
        "granted_to",
        # `revoked_by` (src/auth/roles.py, `auth.module_role_revoked` /
        # `auth.module_role_lockout_refused`) is the same class again: the
        # raw `users.id` of the admin who took (or tried to take) another
        # person's module role away. It also rides `user_id_fk` on the same
        # event — a real FK, not a payload key, so it isn't listed here —
        # but the payload copy exists because the row that used to be the
        # only place a revocation's actor survived (`UserModuleRole.
        # granted_by`) is deleted the instant the revoke happens.
        "revoked_by",
        # `granted_by` (src/auth/roles.py, `auth.system_admin_granted`) is
        # the same class one more time: the raw `users.id` of the system
        # administrator who made another one. It rides `user_id_fk` on the
        # same event as well, and the payload copy exists because deleting
        # the `system_admins` row on revocation deletes the only other place
        # the granter was recorded.
        "granted_by",
        # `assignee_id` / `previous_assignee_id` (src/review/assignment.py,
        # `review.assigned` / `review.reassigned` / `review.unassigned`) are
        # raw `users.id`s naming who holds — and who held — a submission.
        # Same class as `target_user_id`: a redacted export that kept them
        # would say which analyst worked which protocol, which is exactly
        # the join redaction exists to break. "A handover happened, on this
        # submission, from this door (`source`)" survives.
        "assignee_id",
        "previous_assignee_id",
        "recorded_by",
        # `mockidp.user_added` (src/api/admin/mockidp.py). The optional
        # display name an admin types when adding someone to the mock IdP's
        # directory -- a person name, same class as `pi_name` above.
        "display_name",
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
#:
#: --- element-feedback + dictation keys (2026-08-04) -------------------------
#: `element_id` / `feedback_id` / `rerun_llm_call_id` are internal UUIDs, the
#: same class as `submission_id` and `llm_call_id` already here — opaque
#: outside the instance that minted them.
#: `element_type` / `input_mode` / `reason_codes` / `lint_codes` are closed enum
#: vocabularies (db.models.ElementType / InputMode, the SME-owned catalog
#: reason_codes, style.vocabulary rule codes). An enum cannot carry prose.
#: `round` / `revision` / `steer_round` / `duration_ms` / `lint_flag_count` are
#: integers; `steer_given` / `audio_persisted` / `dictation_available` are bools.
#: `steer_hash` is a SHA-256 of analyst prose — irreversible, and deliberately
#: excluded from the signal EXPORT bundle even though it is safe to keep in the
#: local audit trail (a hash of prose is prose-derived).
#: `element_locator` is a letter-section heading slug from an SME-authored
#: template ("investigator-responsibilities"), never analyst or PI text.
#: `char_count` is the LENGTH of a transcript, never its content — how much
#: was dictated, not what was said.
#:
#: --- learning-loop keys (2026-08-04) ----------------------------------------
#: `example_set_version` is an integer rendered as a string; `example_set_hash`
#: is a SHA-256 over the frozen prompt block — irreversible, and the thing that
#: makes "which examples did this call see" answerable. `from_feedback` is a
#: bool recording whether a candidate was derived from analyst feedback or
#: hand-written, which says nothing about either. Since 2026-09-14
#: `learning.candidate_proposed` and `learning.candidate_phi_blocked` also
#: carry `source` — `manual` | `disposition` | `steer`, the provenance of a
#: candidate (`learning/intake.py`); already classified above for the
#: `auth.module_role_*` and `review.assigned` events, and a closed vocabulary
#: here too.
#:
#: NOT payload keys anywhere, and asserted so by the negative test below:
#: `situation` and `correct_behavior`. Candidate prose lives in
#: example_candidates and reaches an audit payload never — the same posture as
#: feedback_text and chunk_text.
#:
#: --- knowledge-base keys (2026-08-04) ---------------------------------------
#: `kb_document_id` / `superseded_by_id` are internal UUIDs for INSTITUTION
#: documents — SOPs and past decisions the institution itself uploaded. Same
#: class as `document_id`, already here. Note what is deliberately NOT a
#: payload key anywhere: `chunk_text`. Retrieved passage text stays in
#: kb_chunks and is reachable only through the admin context endpoint, which
#: is not an export surface.
#: `pack_version` / `candidate_id` are release identifiers.
#:
#: NOT here and NEVER a payload key anywhere: `feedback_text`, `transcript`,
#: `chunk_text`. Prose does not go in an audit payload and then get classified
#: PII to be dropped from redacted exports — the FULL export keeps everything,
#: so it would still land there. It stays in its domain table.
#: tests/audit/test_redact.py asserts these three names appear in neither set.
REVIEWED_SAFE_KEYS = frozenset(
    {
        "action",
        # The four determinism keys (src/llm/client.py, `llm.call` and
        # `llm.cache_bypassed`). None of them names a person: `cache_status`
        # is one of three literals, `answer_changed` is a boolean,
        # `superseded_call_id` is an `llm_calls` row id, and
        # `superseded_output_hash` is a SHA-256 of a transcript. The
        # transcript BEHIND that hash may contain anything the model was
        # shown, but the hash does not, and an export carrying it is how an
        # auditor asks whether a recorded answer was overridden -- which is
        # exactly the question a redacted export should still be able to
        # answer. Who did the overriding rides `user_id_fk`/`user_name`,
        # which redaction already handles.
        "answer_changed",
        "cache_status",
        # `kb_retrieval_outcome` (src/llm/client.py, `llm.call`) is one of four
        # literals saying WHY this call got the institutional context it got --
        # disabled, unavailable, no_matches, hits. It names no document and no
        # person. It survives redaction deliberately: "the knowledge base could
        # not run" is exactly the kind of thing a redacted export still has to
        # be able to show, because otherwise a review that silently ran without
        # institutional context looks identical to one that had nothing to add.
        "kb_retrieval_outcome",
        # `max_tokens_escalated` (src/llm/client.py, `llm.call`) is a boolean
        # saying the model was cut off and asked again with more room. It
        # describes the call, not its content, and names nobody.
        "max_tokens_escalated",
        # `extraction_status` (src/branding/pipeline.py, `brand.extract_*`) is
        # one of three literals -- ok / fallback_scraped / fallback_default --
        # saying whether the brand kit is a real extraction or a fallback.
        # Names no person, no document. The URL that WAS extracted rides
        # `url`, which is already handled.
        "extraction_status",
        "superseded_call_id",
        "superseded_output_hash",
        "activated_by",
        "adequacy",
        "all_pass",
        "analyst_decision",
        # `admin.document_restored`. A timestamp and a boolean — neither
        # identifies anyone. The document's `filename` and the analyst's
        # `reason` are PII above and are redacted from the same events.
        "blobs_purged",
        # `review.clarification_letter_*`. A template name and a count of
        # questions — neither says anything about who. The questions
        # themselves are never in the payload.
        "question_count",
        "template_id",
        "anchor",
        "applicability",
        "backend",
        "blob_ref",
        "blobs_deleted",
        "check_id",
        # brand.contrast_override (2026-08-15, SME ask 8.2 Q4). Colour token
        # names, their measured WCAG ratios, and a boolean. The `reason` an
        # admin types alongside them is free text and is classified as PII
        # above, so a redacted export keeps the fact and the numbers and drops
        # the prose — which is the right split: "a kit shipped at 2.1:1
        # against a 4.5:1 threshold" is the auditable claim.
        # brand.browser_install (2026-08-16). `ok` is a boolean; `detail` is a
        # fixed message from branding/browser_install.py describing the
        # download outcome — never a URL, a path the operator typed, or
        # anything derived from a submission.
        "ok",
        "detail",
        # review.finding_reopened (2026-08-16). Both are closed enum
        # vocabularies — a FindingStatus and a catalog reason code. The free
        # text an analyst may add explaining the undo is `reason`, which is
        # classified as PII above, so a redacted export keeps what changed and
        # drops the prose.
        "previous_status",
        "previous_reason_code",
        "contrast_overridden",
        "failing_tokens",
        "ratios",
        "chosen_primary",
        "clause_version",
        "closed_at",
        "completed_at",
        "count",
        # `module.uninstalled` (src/modules/activation.py). A boolean saying
        # whether a pack directory was actually deleted, or whether the code
        # was bundled and the removal is the discovery marker instead. It
        # describes our release engineering, not any person — and it is the
        # fact that tells a later reader whether a reinstall means re-
        # downloading a pack or just switching the module back on.
        "code_removed",
        "created_at",
        "cycle",
        "decision",
        "decisions",
        "document_id",
        "entered_at",
        "fields_changed",
        "example_set_hash",
        "example_set_version",
        "format",
        "from_feedback",
        "from_role",
        "gate",
        "group",
        "head_hash",
        "initial_submission_id",
        "input_hash",
        "input_tokens",
        "institution",
        "kb_document_id",
        # `kb.downloaded`, `kb.bundle_exported`, `kb.bundle_imported` — the
        # egress and restore events on knowledge-base documents. All four are
        # sizes, counts, or a two-value enum ("original" / "deidentified"):
        # none names a person, and none carries document text. The document's
        # `filename` is deliberately NOT in these payloads — it is PII above,
        # and `kb_document_id` already identifies the row.
        "byte_count",
        "chunk_count",
        "embedded_count",
        "variant",
        "kind",
        # `kb.conflict_detected` / `_confirmed` / `_dismissed` / `_checked`
        # (src/kb/conflicts.py, src/api/admin/kb.py) -- the regulation-conflict
        # check, SME round two item 2. `conflict_id` and `kb_chunk_id` are
        # internal UUIDs, the same class as `kb_document_id` above.
        # `section_id` is a corpus key (`45_CFR_46.110`) that resolved through
        # the citation gateway before it was written -- a regulation, not a
        # person. `chunks_checked` / `chunks_total` / `conflict_count` are
        # integers. What is deliberately NOT here: `policy_quote`,
        # `regulation_quote` and `rationale`. Prose stays in
        # `kb_policy_conflicts`; the dismissal `reason` is free text and is in
        # PII_KEYS with the other `reason`.
        "conflict_id",
        "kb_chunk_id",
        "section_id",
        "chunks_checked",
        "chunks_total",
        "conflict_count",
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
        # `auth.superadmin_used` (src/auth/dependency.py). The request path
        # and HTTP method on which a vendor's elevated privilege was actually
        # exercised. Neither is analyst or PI text: the method is one of a
        # handful of verbs, and the path is a route the application itself
        # defines. Path segments can carry internal UUIDs (a submission id,
        # a user id) — the same class as `submission_id` and `document_id`
        # already here, opaque outside the instance that minted them. Keeping
        # both in a redacted export is the point: "vendor access was used,
        # and on what" is the claim a security reviewer needs, and it names
        # nobody.
        "method",
        "path",
        # `auth.superadmin_granted` / `_revoked` (src/api/admin/vendor.py).
        # `grant_id` is the internal UUID of a `super_admin_grants` row — the
        # same class as `document_id` and `llm_call_id` already here, opaque
        # outside the instance that minted it. `duration` is one of exactly
        # three tokens ("1h" / "8h" / "7d"); a closed vocabulary cannot carry
        # prose. Keeping both is the point: a redacted export can still show
        # that vendor access was granted for a week and revoked after an hour,
        # without saying to whom. The operator-typed `reason` alongside them
        # is classified PII above, on the same footing as `recorded_by`.
        "grant_id",
        "duration",
        # `auth.session_renewed` (src/api/auth.py). `session_id` is the
        # internal UUID of a `user_sessions` row — the same class as
        # `grant_id` just above, opaque outside the instance that minted it,
        # and never returned by any listing endpoint (unlike `target_user_id`
        # and `granted_to`, which GET /users hands back verbatim and which are
        # PII above for exactly that reason). `expires_at` is a timestamp. A
        # redacted export keeps "a session was extended to this date", which
        # names nobody; who held it is the pseudonymised actor.
        "session_id",
        "expires_at",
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
        "audio_persisted",
        "candidate_id",
        "char_count",
        "dictation_available",
        "duration_ms",
        "element_id",
        "element_locator",
        "element_type",
        "feedback_id",
        "input_mode",
        "lint_codes",
        "lint_flag_count",
        # auth.module_role_granted / auth.module_role_changed /
        # auth.module_role_revoked / auth.module_role_lockout_refused
        # (src/auth/roles.py). `module` and `role` / `previous_role` are the
        # Module and ModuleRole enums — closed vocabularies that cannot carry
        # prose — and `source` (further down) is one of a fixed set naming
        # WHERE the grant came from: "idp", "bootstrap", "setup", "admin".
        # None of the four narrows who the pseudonymised actor is; what a
        # redacted export keeps is "somebody became an admin of irb_review,
        # and the IdP decided it", which is the auditable claim.
        # `attempted` (module_role_lockout_refused only) is a closed
        # two-value vocabulary, "grant" or "revoke" — which shape of change
        # was refused, never who requested it (that's `revoked_by`/
        # `user_id_fk`, both PII above).
        "attempted",
        "module",
        "pack_version",
        "previous_role",  # see the auth.module_role_* note above
        "reason_codes",
        "rerun_llm_call_id",
        "revision",
        # The re-review of a PI response (src/review/revision_runner.py and
        # determination/workflow.py, 2026-09-15). `revision_id` is an
        # internal UUID, same class as `document_id`; `checks_rerun` is a list
        # of check ids from the closed CHECK_PROMPTS vocabulary;
        # `findings_produced` and `document_count` are integers;
        # `proposed_adequacy` is a StipulationAdequacy enum and
        # `check_outcome` a ReviewOutcome / required-docs enum. None of them
        # can carry a word of the PI's response.
        "revision_id",
        "checks_rerun",
        "findings_produced",
        "document_count",
        "proposed_adequacy",
        "check_outcome",
        "role",  # see the auth.module_role_* note above
        "round",
        "steer_given",
        "steer_hash",
        "steer_round",
        "severity",
        "source",
        "source_event_id",
        "stage",
        "status",
        "stipulation_seq",
        "study_id",
        "submission_id",
        "superseded_by_id",
        "subpart_b",
        "subpart_c",
        "subpart_d",
        "suggested_outcome",
        "table_count",
        "timestamp",
        "to_role",
        "url",
        # `version` (src/modules/activation.py, `module.enabled`) is the
        # version string of the module pack that was switched on — "0.1.0",
        # the same class as `pack_version` above and `clause_version` /
        # `prompt_version` elsewhere in this set. A release identifier, chosen
        # by whoever built the pack, never typed by an analyst and never
        # derived from a submission. The exception text from a failed module
        # migration is deliberately NOT here: it rides `error`, classified as
        # PII above, because an alembic traceback cannot be vouched for.
        "version",
        "version_id",
        "was_removed_at",
        # `mockidp.user_added` / `mockidp.user_removed` (src/api/admin/
        # mockidp.py). `groups` is the directory-group list an admin assigns
        # at the mock's `/mock-idp/users` endpoint -- the claim `group_map`
        # later turns into a module role. Like `role`/`module` above, it
        # describes what access was granted, never who: the email and any
        # display name on the same event are already PII above.
        "groups",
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
        # payload is {"error": str(exc)[:500], "revision_id": ...}; `error`
        # is in PII_KEYS, `revision_id` in REVIEWED_SAFE_KEYS.
        "review/revision_runner.py:_record_run_failed",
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
        # payload is event.model_dump(mode="json") where `event` is a
        # telemetry.models.ElementFeedbackRecorded — same posture as the two
        # above. It has no field that could hold the analyst's prose: the
        # model is extra="forbid" with pattern-constrained ids, two StrEnums,
        # a list of catalog reason codes, a bool and two ints. Content is
        # vouched for by the content-free invariant, not by this review.
        "telemetry/emit.py:emit_element_feedback_recorded",
    }
)

#: Row-level columns that identify a person.
#:
#: `user_name` (migration 0031's attribution snapshot) is here because a
#: display name identifies a person more directly than the uuid beside it
#: does: leaving it out would have made the redacted export name every actor
#: it was pseudonymising. Pseudonymised rather than dropped, like the other
#: two, so correlation survives — the same actor still hashes the same.
_IDENTITY_COLUMNS = ("user_id", "user_id_fk", "user_name")

#: --- The export MANIFEST's copy of the filter -------------------------------
#:
#: `filter` is in PII_KEYS above, which covers the `audit.exported` EVENT
#: payload. The manifest embedded in the export FILE (CSV comment header,
#: JSONL `_manifest` line, PDF cover block) is a second, independent copy of
#: the same filter, and it needs the same judgement applied field by field.
#:
#: It matters more there than in the event payload. The export is SCOPED BY
#: the filter, so a `user` in the header of a redacted file de-anonymises
#: every pseudonym in it: the reader sees one distinct actor hash and a
#: header naming the person it belongs to. Pseudonymising the rows and then
#: printing the query above them is worse than not redacting at all, because
#: the file is labelled "redacted".
#:
#: Classification is an ALLOWLIST — a field not named here is dropped from a
#: redacted manifest rather than passed through, so the failure mode of
#: forgetting to classify a new field is a missing header line, not a leak.
#: `test_every_audit_filter_field_is_classified` fails until someone does
#: classify it.
#:
#: SAFE (kept in a redacted manifest), with why each one is on this side:
#:   - `start` / `end`   — datetimes the analyst picked; a date range says
#:                         nothing about who anyone is, and the reader needs
#:                         it to know what period the file covers.
#:   - `event_types`     — drawn from the code's own event-type vocabulary
#:                         (the /facets endpoint offers exactly the values
#:                         present); not analyst-authored free text.
#:   - `submission_id`   — an internal UUID. Meaningless outside the
#:                         instance, and the redacted rows carry it anyway
#:                         (it is in REVIEWED_SAFE_KEYS as a payload key),
#:                         so withholding it from the header would hide the
#:                         file's scope while changing nothing.
#:   - `max_seq`         — an integer chain position set by the SERVER, not
#:                         by the analyst, so it cannot identify anyone.
#:                         Classified here DEFENSIVELY: as of this writing it
#:                         never actually reaches a manifest — the export
#:                         route (api/admin/audit.py) pins `filt.max_seq`
#:                         to the head only AFTER calling `build_manifest`,
#:                         so the filter `build_manifest` sees never has it
#:                         set (`model_dump(exclude_defaults=True)` omits
#:                         it). It is classified anyway so a future or
#:                         direct caller that DOES build a manifest from a
#:                         max_seq-bearing filter (this module's own
#:                         `redact_filter` is exercised that way in
#:                         `test_redact_filter_keeps_scope_and_drops_free_text`)
#:                         gets the already-reviewed answer instead of a
#:                         silently-dropped field.
#: KEPT in a redacted manifest. `scopes` is here rather than dropped: it is a
#: closed vocabulary (a `Module` value or `install`), it is set by the server
#: from the caller's roles and can never carry prose an analyst typed, and
#: leaving it out would be actively misleading — a scoped export's `row_count`
#: is smaller than its `chain_rows_checked`, and a header that does not say
#: the file is scoped reads as missing data rather than as a filtered view.
MANIFEST_SAFE_FILTER_FIELDS = frozenset(
    {"start", "end", "event_types", "submission_id", "max_seq", "scopes"}
)

#: DROPPED from a redacted manifest, with why each one is on this side:
#:   - `user`             — free text an analyst types to scope the query. A
#:                          raw email or user id, i.e. exactly the identity
#:                          the row-level pseudonyms exist to remove — and
#:                          because it scopes the file, it labels them.
#:   - `payload_contains` — unconstrained free text searched against the
#:                          whole serialized payload. An analyst who searched
#:                          a subject's name or a filename would otherwise
#:                          put it in the header of a "redacted" export.
MANIFEST_DROPPED_FILTER_FIELDS = frozenset({"user", "payload_contains"})


def redact_filter(filter_dump: dict) -> dict:
    """Keep only the non-identifying fields of a serialized ``AuditFilter``.

    For the manifest of a REDACTED export. The full export keeps the filter
    whole — it keeps everything, that is what makes it the compliance record.
    """
    return {k: v for k, v in filter_dump.items() if k in MANIFEST_SAFE_FILTER_FIELDS}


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
