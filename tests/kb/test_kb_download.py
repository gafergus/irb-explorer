"""Getting a knowledge-base document back out.

Upload was one-way: an admin could add an SOP, see its chunks, supersede it and
delete it, but never retrieve the file. That matters for a document store whose
whole job is institutional record-keeping — "which version of the SOP did we
load in May?" was unanswerable without going to the filesystem, and on an S3
backend it was unanswerable at all.

Two variants, because they answer different questions:

* ``original`` — the bytes as uploaded. What the institution gave us.
* ``deidentified`` — the text actually eligible to reach a model, served as
  ``.txt``. There is no way to render that back into a PDF, and pretending
  otherwise by returning the original under a "de-identified" label would be
  a lie about what was scrubbed.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.admin import irb_router as admin_irb_router
from api.admin import router as admin_router
from auth.dependency import AuthUser, get_current_user
from auth.roles import Module, ModuleRole
from db.models import KBDocument, UserRole
from db.session import SessionLocal
from ingest.storage import write_kb_deidentified, write_kb_original


@pytest.fixture
def app() -> FastAPI:
    a = FastAPI()
    a.include_router(admin_router)
    a.include_router(admin_irb_router)
    a.dependency_overrides[get_current_user] = lambda: AuthUser(
        id="admin-1",
        subject_id="local:admin",
        email="admin@example.edu",
        display_name="Admin",
        module_roles={Module.IRB_REVIEW: ModuleRole.ADMIN},
    )
    return a


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    return TestClient(app)


def _seed(filename: str = "sop.pdf", *, deid: str | None = None) -> tuple[str, bytes]:
    payload = b"%PDF-1.4 fake sop bytes"
    with SessionLocal() as s:
        doc = KBDocument(
            title="IRB SOP 14", kind="sop", filename=filename, original_path=""
        )
        s.add(doc)
        s.flush()
        doc.original_path = write_kb_original(doc.id, filename, payload)
        if deid is not None:
            doc.deidentified_path = write_kb_deidentified(doc.id, deid)
        s.commit()
        return doc.id, payload


def test_download_returns_the_original_bytes(client: TestClient) -> None:
    doc_id, payload = _seed()
    r = client.get(f"/api/admin/kb/documents/{doc_id}/download")
    assert r.status_code == 200
    assert r.content == payload


def test_pdf_is_served_as_a_pdf_attachment(client: TestClient) -> None:
    doc_id, _ = _seed("Tulane HRPP Policies.pdf")
    r = client.get(f"/api/admin/kb/documents/{doc_id}/download")
    assert r.headers["content-type"].startswith("application/pdf")
    # Named, so the browser does not save it as the opaque document id.
    assert "Tulane HRPP Policies.pdf" in r.headers["content-disposition"]
    assert r.headers["content-disposition"].startswith("attachment")


def test_docx_keeps_its_own_media_type(client: TestClient) -> None:
    doc_id, _ = _seed("board_conventions.docx")
    r = client.get(f"/api/admin/kb/documents/{doc_id}/download")
    assert "wordprocessingml" in r.headers["content-type"]


def test_deidentified_variant_serves_the_scrubbed_text(client: TestClient) -> None:
    # The real shape written by kb.ingest: sections carrying redacted_text.
    doc_id, payload = _seed(
        deid=(
            '{"sections": [{"heading": "Consent", "page": 3,'
            ' "redacted_text": "Contact [REDACTED]."}],'
            ' "needs_human_review": false}'
        )
    )
    r = client.get(f"/api/admin/kb/documents/{doc_id}/download?variant=deidentified")
    assert r.status_code == 200
    assert b"[REDACTED]" in r.content
    # Never the original bytes under a de-identified label.
    assert r.content != payload
    assert r.headers["content-type"].startswith("text/plain")


def test_deidentified_variant_404s_before_deid_has_run(client: TestClient) -> None:
    doc_id, _ = _seed()  # no deidentified_path
    r = client.get(f"/api/admin/kb/documents/{doc_id}/download?variant=deidentified")
    assert r.status_code == 404


def test_unknown_document_is_404(client: TestClient) -> None:
    r = client.get("/api/admin/kb/documents/nope/download")
    assert r.status_code == 404


def test_download_is_audit_logged(client: TestClient) -> None:
    """Egress from the institutional record leaves a trace, like audit exports."""
    from db.models import AuditEvent

    doc_id, _ = _seed()
    client.get(f"/api/admin/kb/documents/{doc_id}/download")
    with SessionLocal() as s:
        rows = [
            e
            for e in s.query(AuditEvent).all()
            if e.event_type == "kb.downloaded"
        ]
    assert len(rows) == 1
    assert rows[0].payload["kb_document_id"] == doc_id
    assert rows[0].payload["variant"] == "original"
