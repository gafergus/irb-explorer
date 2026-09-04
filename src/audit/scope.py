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

**Scope is derived from the event-type prefix, at the one chokepoint that
writes rows.** `audit/log.py::record_event` stamps it; there is no `scope=`
parameter, because 100-odd call sites would be 100-odd chances to be wrong and
the failure mode — a row visible to people who should not see it — is silent.
A prefix is coarse, and deliberately so: it is the granularity a structural
test can hold, and `tests/audit/test_scope.py` fails if a single event type in
`src/` has no entry here.

**This module imports nothing from `src/`, and must not.** `auth/roles.py`
imports `audit.log`, which imports this file; a `from auth.roles import Module`
here would close that loop and break on import order. The scope values are
therefore plain strings, and the structural test is what asserts each
non-`install` value is a real `Module`.
"""

from __future__ import annotations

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

#: Event-type prefix -> scope. The prefix is everything before the first dot.
#:
#: Enumerated from `src/` by AST rather than by grep, because two event types
#: are built dynamically and `grep 'event_type="'` cannot see them:
#: `deid.needs_human_review` (bound to a variable in one branch of an if/else
#: in `src/pipeline.py`) and `mlpack.install_failed` (bound by tuple unpacking
#: inside an `except` in `src/api/admin/mlpacks.py`). Both land on prefixes
#: their siblings already cover, so they did not change this table — which is
#: exactly why a scan that missed them would have looked correct.
#:
#: Both directions are asserted in `tests/audit/test_scope.py`: a prefix
#: emitted in `src/` with no entry here fails, and an entry here for a prefix
#: nothing emits fails too. The second half matters because a stale entry is
#: how a table stops describing the code it claims to describe.
EVENT_SCOPES: dict[str, str] = {
    # --- IRB Review's own records ------------------------------------------
    # `admin` has exactly one member, `admin.document_restored`
    # (src/api/admin/documents.py), and the prefix name is NOT the test — the
    # call site is. It rides a `submission_id` and a payload naming a
    # filename and document kind, it is served by a router mounted on
    # `irb_router`, and an IRB Review admin who cannot see that somebody put
    # a document back on their own study is missing part of why a finding
    # says what it says. The brief listed it under `install` on the strength
    # of its name; this is the one correction to that table.
    "admin": _IRB_REVIEW,
    "deid": _IRB_REVIEW,
    "determination": _IRB_REVIEW,
    "feedback": _IRB_REVIEW,
    "juris": _IRB_REVIEW,
    "kb": _IRB_REVIEW,
    "learning": _IRB_REVIEW,
    "parse": _IRB_REVIEW,
    "review": _IRB_REVIEW,
    "stage": _IRB_REVIEW,
    "study": _IRB_REVIEW,
    "triage": _IRB_REVIEW,
    # --- the install --------------------------------------------------------
    "audit": INSTALL_SCOPE,
    "auth": INSTALL_SCOPE,
    "brand": INSTALL_SCOPE,
    # `llm` is the accepted cost the product owner named on 2026-09-04, and
    # it bites harder than the settings example they gave: `llm.call` carries
    # a `submission_id`, so an IRB Review admin cannot see the record of the
    # calls their own module's reviews made. It stays install-scoped because
    # the same gateway serves branding vision calls and the prefix cannot be
    # split without abandoning "scope is the prefix" — the one rule a
    # structural test can hold. If it becomes a real complaint the fix is a
    # third scope (install-config vs install-identity), or a per-row rule for
    # this prefix alone, not a widening of `install`.
    "llm": INSTALL_SCOPE,
    "mlpack": INSTALL_SCOPE,
    "mockidp": INSTALL_SCOPE,
    "retention": INSTALL_SCOPE,
    "settings": INSTALL_SCOPE,
    "signal": INSTALL_SCOPE,
}


def scope_for_event_type(event_type: str) -> str:
    """The scope one event type is written with.

    Unknown prefixes fall back to :data:`INSTALL_SCOPE`, which is the
    fail-closed answer rather than a shrug: an install-scoped row is readable
    by the system administrator only, so a classification somebody forgot
    hides a row from a module admin instead of showing a module's row to
    whoever asks. The structural test is what turns "somebody forgot" into a
    failing suite rather than a quiet over-restriction nobody notices either.
    """
    return EVENT_SCOPES.get(event_type.split(".", 1)[0], INSTALL_SCOPE)
