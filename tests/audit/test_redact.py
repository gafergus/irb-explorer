"""Redacted export: correlation without identity.

The structural test is written so a NEW event type carrying a new PII key
fails here rather than slipping into an export unnoticed.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from audit.query import AuditFilter
from audit.redact import (
    MANIFEST_DROPPED_FILTER_FIELDS,
    MANIFEST_SAFE_FILTER_FIELDS,
    PII_KEYS,
    REVIEWED_INDIRECT_PAYLOAD_SITES,
    REVIEWED_SAFE_KEYS,
    get_or_create_salt,
    redact_event,
    redact_filter,
)

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")

_SALT = "test-salt"


class _RecordEventVisitor(ast.NodeVisitor):
    """Walks one module's AST, collecting `record_event(payload=...)` sites.

    Dict-literal payloads contribute their string-literal keys to `found`
    (key -> relative file path). A non-literal payload (a variable, a
    `.model_dump(...)` call, etc.) is opaque to static analysis, so its call
    site is recorded as "path:enclosing_function" in `indirect_sites`
    instead — those must be reviewed by hand and listed in
    REVIEWED_INDIRECT_PAYLOAD_SITES.
    """

    def __init__(self, rel_path: str) -> None:
        self.rel_path = rel_path
        self.func_stack: list[str] = []
        self.found: dict[str, str] = {}
        self.indirect_sites: list[str] = []

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self.func_stack.append(node.name)
        self.generic_visit(node)
        self.func_stack.pop()

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self.func_stack.append(node.name)
        self.generic_visit(node)
        self.func_stack.pop()

    def visit_Call(self, node: ast.Call) -> None:
        name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
        if name == "record_event":
            for kw in node.keywords:
                if kw.arg != "payload":
                    continue
                if isinstance(kw.value, ast.Dict):
                    for key in kw.value.keys:
                        if isinstance(key, ast.Constant) and isinstance(key.value, str):
                            self.found.setdefault(key.value, self.rel_path)
                else:
                    func_name = self.func_stack[-1] if self.func_stack else "<module>"
                    self.indirect_sites.append(f"{self.rel_path}:{func_name}")
        self.generic_visit(node)


def _scan_record_event_payloads(src: Path) -> tuple[dict[str, str], list[str]]:
    """Return (literal payload keys -> file, indirect call sites) across src/."""
    found: dict[str, str] = {}
    indirect_sites: list[str] = []
    for path in src.rglob("*.py"):
        rel_path = str(path.relative_to(src))
        visitor = _RecordEventVisitor(rel_path)
        visitor.visit(ast.parse(path.read_text()))
        for key, where in visitor.found.items():
            found.setdefault(key, where)
        indirect_sites.extend(visitor.indirect_sites)
    return found, indirect_sites


def _row(**payload) -> dict:
    return {
        "id": "evt-1",
        "timestamp": "2026-08-02T12:00:00",
        "user_id": "analyst@example.org",
        "user_id_fk": "user-uuid",
        "submission_id": "sub-1",
        "event_type": "study.document_attached",
        "payload": payload,
    }


def test_email_is_replaced_by_a_hash():
    out = redact_event(_row(), salt=_SALT)
    assert out["user_id"] != "analyst@example.org"
    assert len(out["user_id"]) == 16


def test_same_user_hashes_the_same_within_an_export():
    """Correlation is usually the analytical point; identity rarely is."""
    a = redact_event(_row(), salt=_SALT)["user_id"]
    b = redact_event(_row(), salt=_SALT)["user_id"]
    assert a == b


def test_different_salt_gives_a_different_hash():
    a = redact_event(_row(), salt="salt-a")["user_id"]
    b = redact_event(_row(), salt="salt-b")["user_id"]
    assert a != b


def test_filename_is_dropped_entirely():
    """A filename is free text and can carry a subject name."""
    out = redact_event(_row(filename="SmithJ_consent_v2.pdf"), salt=_SALT)
    assert "filename" not in out["payload"]


def test_non_pii_payload_keys_pass_through():
    out = redact_event(_row(check_id="risks_minimized", count=3), salt=_SALT)
    assert out["payload"]["check_id"] == "risks_minimized"
    assert out["payload"]["count"] == 3


def test_no_email_survives_anywhere_in_the_output():
    row = _row(email="pi@example.org", target_email="other@example.org")
    out = redact_event(row, salt=_SALT)
    assert not _EMAIL.search(str(out))


def test_pii_key_set_covers_the_known_payload_keys():
    """Guards the real leak paths in src/ as of 2026-08-02."""
    for key in (
        "email",
        "target_email",
        "username",
        "subject_id",
        "filename",
        "target_user_id",
        "recorded_by",
        "error",
        "error_message",
        "reason",
    ):
        assert key in PII_KEYS


def test_every_payload_key_in_src_is_classified():
    """A new payload key must be CLASSIFIED before it can ship.

    PII_KEYS is hand-maintained. Without this check an identity-bearing key
    passes straight through the redacted export unless its value happens to
    look like an email — exactly how `target_user_id` and `recorded_by` were
    missed. Adding a key is now a deliberate act: decide whether it identifies
    a person, then put it in PII_KEYS or REVIEWED_SAFE_KEYS.

    This only sees dict-LITERAL payloads — see
    test_every_indirect_payload_site_is_reviewed for the variable-payload
    case, which this scan cannot classify by key.
    """
    src = Path(__file__).resolve().parents[2] / "src"
    found, _ = _scan_record_event_payloads(src)

    unclassified = {
        k: v for k, v in found.items() if k not in PII_KEYS and k not in REVIEWED_SAFE_KEYS
    }
    assert not unclassified, (
        "Unclassified audit payload keys. Decide whether each identifies a "
        f"person, then add it to PII_KEYS or REVIEWED_SAFE_KEYS: {unclassified}"
    )


def test_every_indirect_payload_site_is_reviewed():
    """A `record_event(payload=<non-literal>)` call site must be REVIEWED
    before it can ship.

    `redact_event` is blocklist-based — it only strips PII_KEYS members at
    runtime and never consults REVIEWED_SAFE_KEYS. That makes the key-name
    scan above the only thing standing between a new payload key and a live
    leak, and that scan is blind to any payload built from a variable rather
    than a dict literal (`payload=payload`, `payload=event.model_dump(...)`,
    etc.) — exactly the shape record_event(event_type="probe.leak",
    payload=payload) exploited during review, undetected, before this test
    existed. A new indirect call site must be traced by hand and added to
    REVIEWED_INDIRECT_PAYLOAD_SITES in src/audit/redact.py with a comment on
    what it can carry, or this test fails naming it.
    """
    src = Path(__file__).resolve().parents[2] / "src"
    _, indirect_sites = _scan_record_event_payloads(src)

    unreviewed = sorted(set(indirect_sites) - REVIEWED_INDIRECT_PAYLOAD_SITES)
    assert not unreviewed, (
        "record_event(payload=<non-literal>) at unreviewed call sites — a "
        "variable payload is invisible to the key-classification scan above, "
        "so it must be traced by hand and added to "
        "REVIEWED_INDIRECT_PAYLOAD_SITES in src/audit/redact.py with a "
        f"comment on what keys it can carry: {unreviewed}"
    )


def test_parse_failed_style_error_does_not_survive_redaction():
    """A `parse.failed`-shaped event's `error` can carry raw document text.

    src/pipeline.py wraps document parsing in a broad `except Exception` and
    records `str(exc)[:500]` as `error` — before de-identification has run.
    Parser exceptions routinely echo fragments of the offending content
    (malformed-encoding and XML errors are the classic case), so this field
    cannot be vouched for and must not survive into the redacted variant.
    """
    row = _row(error="XMLSyntaxError near 'Jane Doe, DOB 1990-01-01, MRN 12345'")
    out = redact_event(row, salt=_SALT)
    assert "error" not in out["payload"]


def test_every_audit_filter_field_is_classified():
    """A new AuditFilter field must be CLASSIFIED before it can ship.

    Same discipline as test_every_payload_key_in_src_is_classified, applied
    to the OTHER copy of the filter — the one embedded in the export file's
    manifest. `filter` sits in PII_KEYS for the `audit.exported` event
    payload, but that reasoning was never carried across to the manifest,
    and every redaction test used an empty AuditFilter() so the manifest was
    always `{}`. Whoever adds a field decides which side it belongs on.
    """
    unclassified = (
        set(AuditFilter.model_fields)
        - MANIFEST_SAFE_FILTER_FIELDS
        - MANIFEST_DROPPED_FILTER_FIELDS
    )
    assert not unclassified, (
        "Unclassified AuditFilter fields. Decide whether each can identify a "
        "person in the header of a REDACTED export — remembering the export "
        "is scoped by the filter, so a leaked identifier de-anonymises every "
        "pseudonym in the file — then add it to MANIFEST_SAFE_FILTER_FIELDS "
        f"or MANIFEST_DROPPED_FILTER_FIELDS in src/audit/redact.py: {unclassified}"
    )
    assert not (MANIFEST_SAFE_FILTER_FIELDS & MANIFEST_DROPPED_FILTER_FIELDS)


def test_redact_filter_keeps_scope_and_drops_free_text():
    kept = redact_filter(
        {
            "start": "2026-01-01T00:00:00",
            "end": "2026-02-01T00:00:00",
            "event_types": ["study.*"],
            "submission_id": "sub-1",
            "max_seq": 42,
            "user": "carol@example.edu",
            "payload_contains": "SmithJ",
        }
    )
    assert kept == {
        "start": "2026-01-01T00:00:00",
        "end": "2026-02-01T00:00:00",
        "event_types": ["study.*"],
        "submission_id": "sub-1",
        "max_seq": 42,
    }


def test_redact_filter_is_an_allowlist_not_a_blocklist():
    """An unclassified field must be DROPPED, not passed through — so the
    cost of forgetting is a missing header line, not a leak."""
    assert redact_filter({"some_future_field": "carol@example.edu"}) == {}


def test_salt_is_generated_once_and_reused():
    first = get_or_create_salt()
    assert get_or_create_salt() == first
    assert len(first) >= 32


# ---------------------------------------------------------------------------
# Prose must never be a payload key at all
# ---------------------------------------------------------------------------

PROSE_KEY_NAMES = (
    "feedback_text",
    "transcript",
    "chunk_text",
    "steer_text",
    "situation",
    "correct_behavior",
)


@pytest.mark.parametrize("name", PROSE_KEY_NAMES)
def test_prose_keys_are_in_neither_classification(name: str) -> None:
    """Classifying prose as PII is the WRONG remedy, not a partial one.

    A redacted export drops PII_KEYS, but the FULL export keeps everything —
    so prose in a payload still leaves the instance in the full bundle. The
    only correct answer is that it is never a payload key. It lives in its
    domain table (element_feedback.feedback_text, kb_chunks.text) and stays
    there.
    """
    assert name not in PII_KEYS
    assert name not in REVIEWED_SAFE_KEYS


@pytest.mark.parametrize("name", PROSE_KEY_NAMES)
def test_prose_keys_appear_in_no_record_event_payload_literal(name: str) -> None:
    """Scan every record_event(payload={...}) literal in src/ for prose keys."""
    offenders: list[str] = []
    repo_root = Path(__file__).resolve().parents[2]
    for path in (repo_root / "src").rglob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            fname = getattr(func, "attr", None) or getattr(func, "id", None)
            if fname != "record_event":
                continue
            for kw in node.keywords:
                if kw.arg == "payload" and isinstance(kw.value, ast.Dict):
                    for key in kw.value.keys:
                        if isinstance(key, ast.Constant) and key.value == name:
                            offenders.append(
                                f"{path.relative_to(repo_root)}:{node.lineno}"
                            )
    assert not offenders, (
        f"{name!r} is used as an audit payload key at: {offenders}. "
        "Analyst/document prose does not go in the audit trail."
    )
