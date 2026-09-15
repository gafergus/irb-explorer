"""Which module an audit event belongs to.

`audit_events` is one table holding three different things: IRB Review's
protocol work, install-wide configuration, and — once Consent ships — a second
module's records. Before this module existed, reading the trail was
all-or-nothing, so the trail was gated on `require_module_admin(IRB_REVIEW)`
and a system administrator could change the LLM provider and then not read the
log of having done so (`OPEN-AUDIT-SCOPE`, closed 2026-09-04).

**Scope is a read concern only. The hash chain is untouched.** `scope` is not
in `compute_row_hash`'s material, so adding it did not invalidate a single row
written before migration 0030; and `audit/export.py::build_manifest` still
calls `verify_chain` over the WHOLE table regardless of the export filter, so
every export shows only permitted rows while carrying a witness asserting the
entire log is intact. Integrity and visibility were already separate here.

**Classification is per EVENT TYPE, not per prefix.** It was per prefix until
2026-09-04, and that was a hole rather than a simplification: `admin` was
mapped to `irb_review` on the strength of its one member at the time,
`admin.document_restored`, while `src/api/admin/` is also where settings,
vendor elevation, ML packs and system-admin grants live. The next `admin.*`
event written there would have inherited `irb_review` silently, because the
fail-closed fallback only protects a prefix nobody has classified — and that
prefix WAS classified, wrongly, for every event type it would ever hold. A
full event type is the smallest thing a new event can be, so classifying at
that granularity means a new event is always unclassified until somebody
classifies it, whatever its neighbours are called.

**Scope is derived at the one chokepoint that writes rows.**
`audit/log.py::record_event` stamps it; there is no `scope=` parameter,
because 100-odd call sites would be 100-odd chances to be wrong and the
failure mode — a row visible to people who should not see it — is silent.
`tests/audit/test_scope.py` fails if a single event type in `src/` has no
entry here, and fails again if an entry here describes an event type nothing
emits.

**This module imports nothing from `src/`, and must not.** `auth/roles.py`
imports `audit.log`, which imports this file; a `from auth.roles import Module`
here would close that loop and break on import order. The scope values are
therefore plain strings, and the structural test is what asserts each
non-`install` value is a real `Module`.
"""

from __future__ import annotations

from typing import Any

#: Events that belong to no module: configuration, identity, branding,
#: components, retention, the signal stream, and the audit trail's own egress.
#: Visible to a system administrator only. It is also the FAIL-CLOSED value —
#: see :func:`scope_for_event_type` — because an unclassified event over-
#: restricted is a complaint and an unclassified event over-exposed is a leak.
INSTALL_SCOPE = "install"

#: The IRB Review module's scope value. A literal rather than
#: `Module.IRB_REVIEW.value` for the import-cycle reason in the module
#: docstring; `test_every_scope_value_is_a_real_module_or_install` is what
#: keeps the spelling honest.
_IRB_REVIEW = "irb_review"

#: Event type -> scope. Keyed by the WHOLE event type, deliberately: see the
#: module docstring on why the prefix was not small enough to be safe.
#:
#: Enumerated from `src/` by AST rather than by grep, because 6 call sites
#: build their event type dynamically — an if/else into a variable, an inline
#: IfExp, tuple unpacking inside an `except`, and a module-level constant
#: passed by name — producing 8 event types that `grep 'event_type="'` cannot
#: see: `deid.done`, `deid.needs_human_review`, `kb.deid_done`,
#: `kb.deid_needs_human_review`, `mlpack.installed`, `mlpack.install_failed`,
#: `auth.module_role_granted` and `auth.module_role_changed`. Under the old
#: prefix table every one of them landed on a prefix a sibling literal already
#: covered, which is exactly why a scan that missed them looked complete;
#: keyed by event type they each need their own line, and
#: `test_the_scan_finds_the_event_types_a_grep_would_miss` names them.
#:
#: Both directions are asserted in `tests/audit/test_scope.py`: an event type
#: emitted in `src/` with no entry here fails, and an entry here for an event
#: type nothing emits fails too. The second half matters because a stale entry
#: is how a table stops describing the code it claims to describe.
EVENT_SCOPES: dict[str, str] = {
    # --- IRB Review's own records ------------------------------------------
    # `admin.document_restored` (src/api/admin/documents.py) is IRB Review's
    # despite living under `src/api/admin/`, and the prefix name is NOT the
    # test — the call site is. It rides a `submission_id` and a payload naming
    # a filename and document kind, it is served by a router mounted on
    # `irb_router`, and an IRB Review admin who cannot see that somebody put a
    # document back on their own study is missing part of why a finding says
    # what it says. Its neighbours in that package are install-scoped, one
    # line each, which is the whole argument for keying this table by event
    # type.
    "admin.document_restored": _IRB_REVIEW,
    "deid.done": _IRB_REVIEW,
    "deid.failed": _IRB_REVIEW,
    "deid.needs_human_review": _IRB_REVIEW,
    "deid.start": _IRB_REVIEW,
    "determination.finalized": _IRB_REVIEW,
    "determination.letter_confirmed": _IRB_REVIEW,
    "determination.letter_drafted": _IRB_REVIEW,
    "determination.outcome_chosen": _IRB_REVIEW,
    "determination.outcome_suggested": _IRB_REVIEW,
    "determination.revision_received": _IRB_REVIEW,
    "determination.stipulation_adequacy": _IRB_REVIEW,
    "determination.stipulations_set": _IRB_REVIEW,
    "feedback.recorded": _IRB_REVIEW,
    "feedback.rerun_completed": _IRB_REVIEW,
    "feedback.transcribed": _IRB_REVIEW,
    "juris.gate_decided": _IRB_REVIEW,
    "juris.gate_failed": _IRB_REVIEW,
    "juris.gate_ran": _IRB_REVIEW,
    "juris.run_failed": _IRB_REVIEW,
    "kb.bundle_exported": _IRB_REVIEW,
    "kb.bundle_imported": _IRB_REVIEW,
    "kb.chunked": _IRB_REVIEW,
    # The regulation-conflict check (SME round two, item 2, 2026-09-14) is
    # IRB Review's own content being judged against IRB Review's own corpus:
    # the module admin who curates the knowledge base is who acts on it.
    "kb.conflict_checked": _IRB_REVIEW,
    "kb.conflict_confirmed": _IRB_REVIEW,
    "kb.conflict_detected": _IRB_REVIEW,
    "kb.conflict_dismissed": _IRB_REVIEW,
    "kb.deid_done": _IRB_REVIEW,
    "kb.deid_failed": _IRB_REVIEW,
    "kb.deid_needs_human_review": _IRB_REVIEW,
    "kb.deleted": _IRB_REVIEW,
    "kb.downloaded": _IRB_REVIEW,
    "kb.embedded": _IRB_REVIEW,
    "kb.parse_failed": _IRB_REVIEW,
    "kb.parsed": _IRB_REVIEW,
    "kb.superseded": _IRB_REVIEW,
    "kb.uploaded": _IRB_REVIEW,
    "learning.candidate_approved": _IRB_REVIEW,
    "learning.candidate_phi_blocked": _IRB_REVIEW,
    "learning.candidate_proposed": _IRB_REVIEW,
    "learning.candidate_rejected": _IRB_REVIEW,
    "learning.example_set_published": _IRB_REVIEW,
    "parse.done": _IRB_REVIEW,
    "parse.failed": _IRB_REVIEW,
    "parse.start": _IRB_REVIEW,
    # Who is working a submission (`review/assignment.py`, the only writer;
    # SME round two item 4, 2026-09-14). A handover is part of a submission's
    # record, and the module admin who made it is the one who reads it back.
    "review.assigned": _IRB_REVIEW,
    # The re-review of a PI response inside Stage 5 (`review/revision_runner.py`;
    # SME round two item 3, 2026-09-14). The model's proposal per stipulation
    # is part of the submission's record, like the check it came from.
    "review.adequacy_proposed": _IRB_REVIEW,
    "review.check_failed": _IRB_REVIEW,
    "review.check_ran": _IRB_REVIEW,
    "review.clarification_letter_confirmed": _IRB_REVIEW,
    "review.clarification_letter_drafted": _IRB_REVIEW,
    "review.finding_dispositioned": _IRB_REVIEW,
    "review.finding_reopened": _IRB_REVIEW,
    "review.reassigned": _IRB_REVIEW,
    "review.required_docs_checked": _IRB_REVIEW,
    "review.revision_reviewed": _IRB_REVIEW,
    "review.run_failed": _IRB_REVIEW,
    "review.unassigned": _IRB_REVIEW,
    "stage.applicability_activated": _IRB_REVIEW,
    "stage.applicability_override": _IRB_REVIEW,
    "stage.applicability_short_circuit": _IRB_REVIEW,
    "stage.intake_completed": _IRB_REVIEW,
    "stage.juris_entered": _IRB_REVIEW,
    "study.archived": _IRB_REVIEW,
    "study.closed": _IRB_REVIEW,
    "study.created": _IRB_REVIEW,
    "study.details_updated": _IRB_REVIEW,
    "study.document_attached": _IRB_REVIEW,
    "study.document_downloaded": _IRB_REVIEW,
    "study.document_removed": _IRB_REVIEW,
    "study.submitted_for_review": _IRB_REVIEW,
    "study.unarchived": _IRB_REVIEW,
    "triage.classified": _IRB_REVIEW,
    "triage.proposed": _IRB_REVIEW,
    "triage.run_failed": _IRB_REVIEW,
    # --- the install --------------------------------------------------------
    "audit.exported": INSTALL_SCOPE,
    "auth.bootstrap_admin_granted": INSTALL_SCOPE,
    "auth.local_admin_created": INSTALL_SCOPE,
    "auth.session_renewed": INSTALL_SCOPE,
    "auth.setup_admin_created": INSTALL_SCOPE,
    "auth.superadmin_granted": INSTALL_SCOPE,
    "auth.superadmin_revoked": INSTALL_SCOPE,
    "auth.superadmin_used": INSTALL_SCOPE,
    "auth.system_admin_granted": INSTALL_SCOPE,
    "auth.system_admin_lockout_refused": INSTALL_SCOPE,
    "auth.system_admin_revoked": INSTALL_SCOPE,
    "auth.user_created": INSTALL_SCOPE,
    # The four module-role events below are listed here for the structural
    # test's benefit and for the case their payload names no module; their
    # real scope comes from that payload. See :data:`MODULE_FROM_PAYLOAD`.
    "auth.module_role_changed": INSTALL_SCOPE,
    "auth.module_role_granted": INSTALL_SCOPE,
    "auth.module_role_lockout_refused": INSTALL_SCOPE,
    "auth.module_role_revoked": INSTALL_SCOPE,
    "brand.browser_install": INSTALL_SCOPE,
    "brand.contrast_override": INSTALL_SCOPE,
    "brand.extract_completed": INSTALL_SCOPE,
    "brand.extract_started": INSTALL_SCOPE,
    "brand.extract_vision_failed": INSTALL_SCOPE,
    "brand.kit_confirmed": INSTALL_SCOPE,
    "brand.kit_deactivated": INSTALL_SCOPE,
    "brand.kit_rolled_back": INSTALL_SCOPE,
    "brand.primary_rectified": INSTALL_SCOPE,
    "brand.token_chosen": INSTALL_SCOPE,
    # `llm` is the accepted cost the product owner named on 2026-09-04, and
    # it bites harder than the settings example they gave: `llm.call` carries
    # a `submission_id`, so an IRB Review admin cannot see the record of the
    # calls their own module's reviews made. It stays install-scoped because
    # the same gateway serves branding vision calls and one event type covers
    # both. If it becomes a real complaint the fix is a third scope
    # (install-config vs install-identity), or a per-row rule for this event
    # in the shape of MODULE_FROM_PAYLOAD, not a widening of `install`.
    "llm.call": INSTALL_SCOPE,
    # Same scope as `llm.call`, and for the same reason recorded above: the
    # gateway serves every module, so who overrode a recorded answer is an
    # install-wide fact.
    "llm.cache_bypassed": INSTALL_SCOPE,
    "mlpack.install_failed": INSTALL_SCOPE,
    "mlpack.install_started": INSTALL_SCOPE,
    "mlpack.installed": INSTALL_SCOPE,
    "mlpack.removed": INSTALL_SCOPE,
    # `module.*` (src/modules/activation.py) is install-wide despite naming a
    # module in its payload, and it is deliberately NOT in MODULE_FROM_PAYLOAD.
    # Which products an institution has switched on is a fact about the
    # install, and the act is a system administrator's; scoping these to the
    # module would show Consent's own admin the record of Consent being enabled
    # while hiding from the system administrator who enabled it the record of
    # having done so — the same blind spot OPEN-AUDIT-SCOPE was closed to fix,
    # pointing the other way. It would not survive its own edge case either: a
    # `module.migration_failed` scoped to a module nobody can enter yet is a
    # row nobody but a system admin could read regardless.
    "module.catalog_refreshed": INSTALL_SCOPE,
    "module.disabled": INSTALL_SCOPE,
    "module.enabled": INSTALL_SCOPE,
    "module.install_failed": INSTALL_SCOPE,
    "module.installed": INSTALL_SCOPE,
    "module.migration_failed": INSTALL_SCOPE,
    "module.uninstalled": INSTALL_SCOPE,
    "mockidp.user_added": INSTALL_SCOPE,
    "mockidp.user_removed": INSTALL_SCOPE,
    "retention.purged": INSTALL_SCOPE,
    "settings.changed": INSTALL_SCOPE,
    "signal.consent_recorded": INSTALL_SCOPE,
    "signal.element_feedback_recorded": INSTALL_SCOPE,
    "signal.suggestion_dispositioned": INSTALL_SCOPE,
    "signal.suggestion_surfaced": INSTALL_SCOPE,
}

#: Event types whose scope is the module their own payload names.
#:
#: These four record staffing decisions, and a module admin is allowed to make
#: them: `require_any_module_admin` opens the Users screen and
#: `api/admin/users.py::_must_administer` decides per module which rows they
#: may touch. Scoped to `install` they were unreadable by the very people who
#: perform them — an IRB Review admin could grant somebody the analyst role in
#: IRB Review and then neither see the record of having done it nor see who
#: else had staffed the module. That is not an accepted cost like `llm.call`;
#: it is the audit trail failing to answer a question about the module whose
#: administrator is asking it.
#:
#: A fixed scope cannot be right for them either, and that is the interesting
#: part: the module is a property of the ROW, not of the event type. Pinning
#: them to `irb_review` would, the day Consent ships, show Consent's staffing
#: to IRB Review's admins and hide it from Consent's — the leak and the blind
#: spot at once. So the payload's `module` key decides, and it is the same key
#: `audit/redact.py` already classifies as safe and `AuditFilter` already
#: exposes.
#:
#: A payload that names no module, or names something that is not a string,
#: falls back to this table's entry — `install` — which is the fail-closed
#: direction. A payload naming a module that does not exist produces a scope
#: no reader matches, which is also fail-closed: nobody but a system admin
#: sees the row. `scope.py` cannot import `Module` to validate it (see the
#: module docstring), and `tests/auth/test_module_role_audit.py` is what
#: asserts the value written is a real one.
MODULE_FROM_PAYLOAD = frozenset(
    {
        "auth.module_role_changed",
        "auth.module_role_granted",
        "auth.module_role_lockout_refused",
        "auth.module_role_revoked",
    }
)


def scope_for_event_type(event_type: str) -> str:
    """The scope one event type is written with, ignoring any payload.

    Unknown event types fall back to :data:`INSTALL_SCOPE`, which is the
    fail-closed answer rather than a shrug: an install-scoped row is readable
    by the system administrator only, so a classification somebody forgot
    hides a row from a module admin instead of showing a module's row to
    whoever asks. The structural test is what turns "somebody forgot" into a
    failing suite rather than a quiet over-restriction nobody notices either.

    For the four event types in :data:`MODULE_FROM_PAYLOAD` this returns their
    fallback, not their usual answer; :func:`scope_for_event` is what
    `record_event` calls.
    """
    return EVENT_SCOPES.get(event_type, INSTALL_SCOPE)


def scope_for_event(event_type: str, payload: dict[str, Any] | None = None) -> str:
    """The scope a row with this event type and payload is written with.

    The one entry point `audit/log.py::record_event` uses. Identical to
    :func:`scope_for_event_type` except for :data:`MODULE_FROM_PAYLOAD`, where
    the payload's `module` key is the answer and this table's entry is only
    the fallback.
    """
    if event_type in MODULE_FROM_PAYLOAD:
        module = (payload or {}).get("module")
        if isinstance(module, str) and module.strip():
            return module.strip()
    return scope_for_event_type(event_type)
