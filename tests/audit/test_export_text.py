"""CSV and JSONL export, and the manifest that makes each one a witness."""

from __future__ import annotations

import csv
import io
import json
import re

from audit.export import build_manifest, stream_csv, stream_jsonl
from audit.log import record_event
from audit.query import AuditFilter
from db.session import SessionLocal

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")


def _seed() -> None:
    record_event(event_type="study.created", submission_id="sub-1", user_id="a@x.org")
    record_event(event_type="llm.call", payload={"model": "opus"})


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
