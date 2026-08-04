"""CSV and JSONL export, and the manifest that makes each one a witness."""

from __future__ import annotations

import csv
import io
import json
import re

from audit.export import build_manifest, stream_csv, stream_jsonl
from audit.log import record_event
from audit.query import AuditFilter
from audit.redact import MANIFEST_SAFE_FILTER_FIELDS
from db.session import SessionLocal
from conftest import ensure_submissions

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")


def _seed() -> None:
    ensure_submissions("sub-1")
    record_event(event_type="study.created", submission_id="sub-1", user_id="a@x.org")
    record_event(event_type="llm.call", payload={"model": "opus"})


def _leaky_filter() -> AuditFilter:
    """A filter carrying BOTH analyst-typed fields, matching the seeded row.

    Every earlier redaction test used a bare `AuditFilter()`, so the manifest's
    filter was always `{}` and the leak below was invisible for ten reviews.
    """
    return AuditFilter(
        submission_id="sub-9",
        event_types=["study.document_attached"],
        user="carol@example.edu",
        payload_contains="SmithJ_consent.pdf",
    )


def _seed_for_leaky_filter() -> None:
    ensure_submissions("sub-9")
    record_event(
        event_type="study.document_attached",
        submission_id="sub-9",
        user_id="carol@example.edu",
        payload={"filename": "SmithJ_consent.pdf", "kind": "consent"},
    )


def _text(gen) -> str:
    return "".join(gen)


def test_jsonl_first_line_is_the_manifest():
    _seed()
    with SessionLocal() as s:
        out = _text(stream_jsonl(s, AuditFilter(), redaction="full"))
    first = json.loads(out.splitlines()[0])
    assert first["_manifest"]["row_count"] == 2
    assert len(first["_manifest"]["head_hash"]) == 64


def test_jsonl_has_one_line_per_event_after_the_manifest():
    _seed()
    with SessionLocal() as s:
        out = _text(stream_jsonl(s, AuditFilter(), redaction="full"))
    assert len(out.strip().splitlines()) == 3


def test_csv_manifest_is_a_comment_header():
    _seed()
    with SessionLocal() as s:
        out = _text(stream_csv(s, AuditFilter(), redaction="full"))
    assert out.startswith("#")
    assert "head_hash" in out.splitlines()[0] or "head_hash" in out.splitlines()[1]


def test_csv_has_a_column_header_and_one_row_per_event():
    _seed()
    with SessionLocal() as s:
        out = _text(stream_csv(s, AuditFilter(), redaction="full"))
    body = [ln for ln in out.splitlines() if not ln.startswith("#")]
    assert body[0].startswith("timestamp,event_type")
    assert len(body) == 3


def test_redacted_export_contains_no_email():
    _seed()
    with SessionLocal() as s:
        out = _text(stream_jsonl(s, AuditFilter(), redaction="redacted"))
    assert not _EMAIL.search(out)


def test_full_export_keeps_the_email():
    """Full fidelity is the point of the compliance record."""
    _seed()
    with SessionLocal() as s:
        out = _text(stream_jsonl(s, AuditFilter(), redaction="full"))
    assert "a@x.org" in out


def test_export_respects_the_filter():
    _seed()
    with SessionLocal() as s:
        out = _text(
            stream_jsonl(s, AuditFilter(event_types=["llm.call"]), redaction="full")
        )
    assert len(out.strip().splitlines()) == 2  # manifest + 1


def test_two_exports_with_no_writes_between_share_a_head():
    _seed()
    with SessionLocal() as s:
        a = build_manifest(s, AuditFilter(), redaction="full", row_count=2)
        b = build_manifest(s, AuditFilter(), redaction="full", row_count=2)
    assert a["head_hash"] == b["head_hash"]


def test_manifest_records_the_verification_result():
    _seed()
    with SessionLocal() as s:
        manifest = build_manifest(s, AuditFilter(), redaction="full", row_count=2)
    assert manifest["chain_ok"] is True


def test_redacted_csv_drops_pii_payload_keys():
    """CSV redacts BEFORE flattening payload to a JSON string.

    If that order ever inverts, a PII key would be serialised into the payload
    column before redact_event could strip it — and the JSONL test would not
    notice, because it never flattens.
    """
    record_event(
        event_type="study.document_attached",
        user_id="analyst@example.org",
        payload={"filename": "SmithJ_consent_v2.pdf", "kind": "consent"},
    )
    with SessionLocal() as s:
        out = _text(stream_csv(s, AuditFilter(), redaction="redacted"))
    assert "SmithJ_consent_v2.pdf" not in out
    assert "analyst@example.org" not in out
    assert "consent" in out  # non-PII keys still present


def test_redacted_jsonl_manifest_drops_the_analyst_typed_filter_fields():
    """The manifest is scoped BY the filter, so leaking it de-anonymises.

    A reader of a redacted export sees one distinct actor hash and, in the
    header above it, the email that hash stands for — the pseudonyms become
    a lookup table with one entry. And `payload_contains` is unconstrained
    free text: an analyst who searched a subject's name would otherwise put
    that name in the header of a file labelled "redacted".
    """
    _seed_for_leaky_filter()
    with SessionLocal() as s:
        out = _text(stream_jsonl(s, _leaky_filter(), redaction="redacted"))

    assert "carol@example.edu" not in out
    assert "SmithJ_consent.pdf" not in out
    assert not _EMAIL.search(out)

    manifest = json.loads(out.splitlines()[0])["_manifest"]
    assert "user" not in manifest["filter"]
    assert "payload_contains" not in manifest["filter"]
    # ...while the scope is still legible: a date-less, id-only description.
    assert manifest["filter"]["submission_id"] == "sub-9"
    assert manifest["filter"]["event_types"] == ["study.document_attached"]


def test_redacted_csv_manifest_drops_the_analyst_typed_filter_fields():
    """Same leak, second surface: CSV emits the manifest as `#` comments."""
    _seed_for_leaky_filter()
    with SessionLocal() as s:
        out = _text(stream_csv(s, _leaky_filter(), redaction="redacted"))

    header = [ln for ln in out.splitlines() if ln.startswith("#")]
    assert any(ln.startswith("# filter:") for ln in header)
    assert "carol@example.edu" not in out
    assert "SmithJ_consent.pdf" not in out


def test_full_manifest_keeps_the_whole_filter():
    """Full is the compliance record: the exact query is part of the evidence."""
    _seed_for_leaky_filter()
    with SessionLocal() as s:
        out = _text(stream_jsonl(s, _leaky_filter(), redaction="full"))

    manifest = json.loads(out.splitlines()[0])["_manifest"]
    assert manifest["filter"]["user"] == "carol@example.edu"
    assert manifest["filter"]["payload_contains"] == "SmithJ_consent.pdf"


def test_redacted_manifest_filter_keys_are_a_reviewed_set():
    """A new AuditFilter field must be CLASSIFIED before it can reach a
    redacted manifest.

    Companion to test_every_audit_filter_field_is_classified in
    test_redact.py: that one gates the classification lists, this one gates
    what actually comes out of build_manifest, so the two cannot drift.
    """
    _seed_for_leaky_filter()
    with SessionLocal() as s:
        manifest = build_manifest(
            s, _leaky_filter(), redaction="redacted", row_count=1
        )
    assert set(manifest["filter"]) <= MANIFEST_SAFE_FILTER_FIELDS


def test_csv_cell_starting_with_a_formula_character_is_neutralised():
    """CSV exists so a QA officer can open the record in Excel, which runs
    any cell beginning `=`, `+`, `-` or `@` as a formula."""
    record_event(event_type="llm.call", user_id="=1+1", payload={"note": "@SUM(A1)"})
    with SessionLocal() as s:
        out = _text(stream_csv(s, AuditFilter(event_types=["llm.call"]), redaction="full"))

    body = [ln for ln in out.splitlines() if not ln.startswith("#")]
    rows = list(csv.DictReader(io.StringIO("\n".join(body))))
    assert rows[0]["user_id"] == "'=1+1"
    # The payload column is a JSON object, so it starts with `{` and is
    # untouched — a formula nested INSIDE it is not in cell position.
    assert json.loads(rows[0]["payload"])["note"] == "@SUM(A1)"


def test_csv_survives_payload_content_that_would_break_naive_csv():
    """Content must not be able to corrupt the CSV structure."""
    nasty = 'has, comma and "quote" and\nnewline'
    record_event(event_type="llm.call", payload={"note": nasty})
    with SessionLocal() as s:
        out = _text(stream_csv(s, AuditFilter(), redaction="full"))

    body = [ln for ln in out.splitlines() if not ln.startswith("#")]
    rows = list(csv.DictReader(io.StringIO("\n".join(body))))
    assert len(rows) == 1
    assert json.loads(rows[0]["payload"])["note"] == nasty
