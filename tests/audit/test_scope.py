"""Every audit event carries a scope, and a new one cannot ship without it.

Written in the shape of `tests/audit/test_redact.py`'s payload-key
classification, for the same reason: the failure mode is silent. An
unclassified payload key leaks identity into a redacted export; an
unclassified event type falls to `install` and disappears from the module
admin who should see it — or, if the fallback were ever flipped the other
way, appears to a module admin who should not. Neither shows up as a bug
report, so it has to show up as a red test.

The table is keyed by WHOLE event type since 2026-09-04, not by prefix. A
prefix is not the smallest thing a new event can be: `admin` was classified
`irb_review` on the strength of its one member, and every future `admin.*`
event written in `src/api/admin/` — settings, vendor, mlpacks, system admins
— would have inherited it silently, because the fail-closed fallback only
protects a prefix NOBODY has classified.
`test_a_new_event_type_under_a_classified_prefix_is_still_unclassified` is
that hole, asserted closed.

The scan is by AST, not by grep. `grep 'event_type="'` misses the 8 event
types built dynamically across 6 call sites, and under the old prefix table
every one of them landed on a prefix a sibling literal already covered — so
a grep-built table looked complete and was complete by luck.
"""

from __future__ import annotations

import ast
from pathlib import Path

from audit.scope import EVENT_SCOPES, INSTALL_SCOPE, scope_for_event_type

SRC = Path(__file__).resolve().parents[2] / "src"


def _string_constants(node: ast.AST) -> list[str]:
    """Every string literal anywhere under ``node``.

    Deliberately over-collecting: this resolves a NAME back to what could
    have been bound to it, and the cost of an extra candidate is one extra
    prefix that must be classified. The cost of a missed one is an event
    type nobody classified.
    """
    return [
        n.value
        for n in ast.walk(node)
        if isinstance(n, ast.Constant) and isinstance(n.value, str)
    ]


def _bindings_to(target: ast.AST, value: ast.AST, name: str) -> list[str]:
    """String literals bound to ``name`` by ``target = value``.

    Handles tuple unpacking (`event, detail = ("mlpack.installed", …)`),
    which is how `mlpack.install_failed` is written and why a name-only
    match would have missed it. A tuple target keeps the value at the SAME
    index, not every value — `_string_constants` on the whole right-hand
    side would sweep in the sibling's strings and classify prefixes that
    were never bound to this name.
    """
    found: list[str] = []
    if isinstance(target, ast.Name) and target.id == name:
        found += _string_constants(value)
    if isinstance(target, (ast.Tuple, ast.List)):
        for index, element in enumerate(target.elts):
            if not (isinstance(element, ast.Name) and element.id == name):
                continue
            for sub in ast.walk(value):
                if isinstance(sub, (ast.Tuple, ast.List)) and index < len(sub.elts):
                    found += _string_constants(sub.elts[index])
    return found


class _EventTypeVisitor(ast.NodeVisitor):
    """Collects the `event_type=` of every `record_event(...)` in one module.

    A string literal contributes itself. Anything else — a Name, an IfExp, an
    f-string — contributes every string literal it could evaluate to: for an
    IfExp that is both branches, and for a Name that is every string bound to
    it in the enclosing function or at module level.
    """

    def __init__(self, module_constants: dict[str, list[str]]) -> None:
        self.module_constants = module_constants
        self.scopes: list[ast.AST] = []
        self.found: set[str] = set()
        self.unresolved: list[str] = []

    def _visit_function(self, node: ast.AST) -> None:
        self.scopes.append(node)
        self.generic_visit(node)
        self.scopes.pop()

    visit_FunctionDef = _visit_function  # type: ignore[assignment]
    visit_AsyncFunctionDef = _visit_function  # type: ignore[assignment]

    def visit_Call(self, node: ast.Call) -> None:
        name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
        if name == "record_event":
            for keyword in node.keywords:
                if keyword.arg == "event_type":
                    self._collect(keyword.value)
        self.generic_visit(node)

    def _collect(self, value: ast.AST) -> None:
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            self.found.add(value.value)
            return
        if isinstance(value, ast.Name):
            resolved = self.module_constants.get(value.id, [])
            for scope in self.scopes:
                for node in ast.walk(scope):
                    if isinstance(node, ast.Assign):
                        for target in node.targets:
                            resolved += _bindings_to(target, node.value, value.id)
                    elif isinstance(node, ast.AnnAssign) and node.value is not None:
                        resolved += _bindings_to(node.target, node.value, value.id)
            if resolved:
                self.found.update(resolved)
                return
            self.unresolved.append(ast.unparse(value))
            return
        literals = _string_constants(value)
        if literals:
            self.found.update(literals)
        else:
            self.unresolved.append(ast.unparse(value))


def _module_level_strings(tree: ast.Module) -> dict[str, list[str]]:
    """`NAME = "some.event"` at module level, so a call site that passes the
    constant by name (`auth/roles.py`'s two lockout events) resolves."""
    out: dict[str, list[str]] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and isinstance(
                    node.value, ast.Constant
                ):
                    if isinstance(node.value.value, str):
                        out.setdefault(target.id, []).append(node.value.value)
    return out


def scan_event_types() -> tuple[set[str], list[str]]:
    """`(every event type record_event can write, unresolved call sites)`."""
    found: set[str] = set()
    unresolved: list[str] = []
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text())
        visitor = _EventTypeVisitor(_module_level_strings(tree))
        visitor.visit(tree)
        found |= visitor.found
        unresolved += [
            f"{path.relative_to(SRC)}: {expr}" for expr in visitor.unresolved
        ]
    return found, unresolved


def test_every_event_type_in_src_has_a_scope():
    """A new event type must be CLASSIFIED before it can ship.

    Mutation: add `record_event(event_type="consent.form_signed", ...)`
    anywhere in `src/` without adding it to `EVENT_SCOPES`. This fails naming
    the event type. (That is also the sequencing note for whoever ships the
    Consent shell: the first `consent.*` event and its `EVENT_SCOPES` entry
    belong in the same commit. The failure is the guard working, not a merge
    problem.)
    """
    found, _ = scan_event_types()
    assert found, "the scan found no event types at all — it is broken"
    unclassified = sorted(found - set(EVENT_SCOPES))
    assert not unclassified, (
        "Audit event types with no scope. Decide whether each belongs to a "
        "module or to the install, then add it to EVENT_SCOPES in "
        f"src/audit/scope.py: {unclassified}"
    )


def test_no_scope_entry_outlives_the_events_it_describes():
    """The other direction, so the table cannot quietly stop describing `src/`.

    An event type that no longer exists is a claim nobody checks, and the
    next person reads it as evidence that some code somewhere emits it.

    Mutation: add `"consent.form_signed": "consent"` to `EVENT_SCOPES` before
    any `consent.*` event exists. This fails naming it.
    """
    found, _ = scan_event_types()
    stale = sorted(set(EVENT_SCOPES) - found)
    assert not stale, (
        "EVENT_SCOPES classifies event types nothing in src/ emits any more. "
        f"Remove them, or the table describes code that is gone: {stale}"
    )


def test_every_record_event_call_site_resolves_to_a_literal():
    """No `record_event(event_type=<opaque>)` may exist unclassified.

    The two tests above are only as good as the scan, and the scan can only
    classify an event type it can see. A call site whose `event_type` is an
    argument, an attribute lookup or a computed string is invisible to both —
    it would sail through them and land on the `install` fallback, silently.

    Mutation: add `record_event(event_type=some_argument, ...)` in `src/`.
    This fails naming the file and the expression; the two tests above stay
    green, which is the whole reason this one exists.
    """
    _, unresolved = scan_event_types()
    assert not unresolved, (
        "record_event(event_type=<non-literal>) that the scope scan cannot "
        "resolve. Bind the event type to a string literal so it can be "
        f"classified, or the scan silently stops covering it: {unresolved}"
    )


def test_the_scan_finds_the_event_types_a_grep_would_miss():
    """The two dynamic sites, named.

    Every other test in this file passes without them — both land on a prefix
    a sibling literal already covers — so nothing else would notice if the
    resolver quietly stopped working. This is what makes the AST scan's
    advantage over `grep 'event_type="'` an asserted property rather than a
    claim in a docstring.

    Mutation: make `_bindings_to` return `[]` for tuple targets, or drop the
    IfExp branch of `_collect`. This fails; nothing else does.
    """
    found, _ = scan_event_types()
    for dynamic in (
        "deid.needs_human_review",  # src/pipeline.py, if/else into a variable
        "deid.done",
        "mlpack.install_failed",  # src/api/admin/mlpacks.py, tuple unpacking
        "kb.deid_needs_human_review",  # src/kb/ingest.py, IfExp inline
        "auth.module_role_granted",  # src/auth/roles.py, IfExp inline
        "auth.module_role_lockout_refused",  # module-level constant, by name
        "auth.system_admin_lockout_refused",
    ):
        assert dynamic in found, f"the scan no longer resolves {dynamic}"


def test_every_scope_value_is_a_real_module_or_install():
    """`scope.py` cannot import `Module` (see its docstring), so this does.

    A typo'd module value — `"irb-review"`, `"irbreview"` — would be written
    to every row of that module and matched by nothing on read: the module's
    admin would open an empty trail, which looks exactly like a quiet month.

    Mutation: change `_IRB_REVIEW` to any spelling no `Module` member has.
    """
    from auth.roles import Module

    allowed = {m.value for m in Module} | {INSTALL_SCOPE}
    assert set(EVENT_SCOPES.values()) <= allowed, (
        f"EVENT_SCOPES values must each be a Module value or {INSTALL_SCOPE!r}: "
        f"{sorted(set(EVENT_SCOPES.values()) - allowed)}"
    )


def test_an_unknown_prefix_falls_closed_to_install():
    """The fallback direction. Over-restricted is a complaint; over-exposed
    is a leak, and only one of the two is reported by the person harmed.

    Mutation: return `_IRB_REVIEW` from `scope_for_event_type`'s `.get`
    default. This fails, and so does nothing else — which is why it is worth
    one test of its own.
    """
    assert scope_for_event_type("nobody.classified_this") == INSTALL_SCOPE
    assert scope_for_event_type("nodots") == INSTALL_SCOPE


def test_the_lookup_is_the_whole_event_type_not_a_prefix():
    """`study.created` must not classify `study.invented_tomorrow`.

    Mutation: restore `EVENT_SCOPES.get(event_type.split(".", 1)[0], ...)` in
    `scope_for_event_type`. The last two assertions fail.
    """
    assert scope_for_event_type("study.created") == "irb_review"
    assert scope_for_event_type("review.finding_dispositioned") == "irb_review"
    assert scope_for_event_type("settings.changed") == INSTALL_SCOPE
    assert scope_for_event_type("studywide.created") == INSTALL_SCOPE
    assert scope_for_event_type("study.invented_tomorrow") == INSTALL_SCOPE
    assert scope_for_event_type("study") == INSTALL_SCOPE


def test_a_new_event_type_under_a_classified_prefix_is_still_unclassified():
    """The hole a prefix table could not close, named.

    `admin.document_restored` is IRB Review's; `src/api/admin/` is also where
    settings, vendor elevation, ML packs and system-admin grants live. Under
    a prefix table the next `admin.*` event written there inherited
    `irb_review` with no failing test, because fail-closed only protects a
    prefix nobody classified — and `admin` WAS classified.

    Mutation: key `EVENT_SCOPES` by prefix again. This fails, and so does
    nothing else.
    """
    assert scope_for_event_type("admin.document_restored") == "irb_review"
    assert scope_for_event_type("admin.vendor_grant_created") == INSTALL_SCOPE
    assert scope_for_event_type("auth.system_admin_granted") == INSTALL_SCOPE


def test_a_module_role_event_is_scoped_to_the_module_its_payload_names():
    """The three staffing events a MODULE admin performs are readable by them.

    Scoped to `install` these were unreadable by the only people who write
    them, and a fixed module value would, the day Consent ships, show
    Consent's staffing to IRB Review and hide it from Consent. The module is
    a property of the row.

    Mutation: drop `MODULE_FROM_PAYLOAD` from `scope_for_event`, or have it
    read a key other than `module`. This fails; `scope_for_event_type` is
    unchanged either way, so nothing else does.
    """
    from audit.scope import scope_for_event

    for event_type in (
        "auth.module_role_granted",
        "auth.module_role_changed",
        "auth.module_role_revoked",
        "auth.module_role_lockout_refused",
    ):
        assert scope_for_event(event_type, {"module": "irb_review"}) == "irb_review"
        assert scope_for_event(event_type, {"module": "consent"}) == "consent"
        # Fail closed: no module named, none nameable.
        assert scope_for_event(event_type, {}) == INSTALL_SCOPE
        assert scope_for_event(event_type, None) == INSTALL_SCOPE
        assert scope_for_event(event_type, {"module": ""}) == INSTALL_SCOPE
        assert scope_for_event(event_type, {"module": 7}) == INSTALL_SCOPE


def test_no_other_event_type_reads_its_scope_out_of_a_payload():
    """`MODULE_FROM_PAYLOAD` is an exception list, and it must stay short.

    Every other event type must answer the same for any payload, or the
    structural table above stops describing what is written.

    Mutation: add an event type to `MODULE_FROM_PAYLOAD` without a reason.
    This fails naming it.
    """
    from audit.scope import MODULE_FROM_PAYLOAD, scope_for_event

    assert MODULE_FROM_PAYLOAD <= set(EVENT_SCOPES)
    for event_type in set(EVENT_SCOPES) - MODULE_FROM_PAYLOAD:
        assert scope_for_event(event_type, {"module": "consent"}) == (
            EVENT_SCOPES[event_type]
        ), event_type
