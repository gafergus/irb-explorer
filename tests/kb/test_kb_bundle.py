"""Export a finished ingest, import it somewhere else, skip the whole cost.

Ingesting a real policy manual is not cheap: Tulane's 374-page HRPP SOPs parse
into 608 sections, and de-identification runs **one LLM call per section**. That
is ~600 calls and a couple of hours, per machine, every time — for a document
whose content is byte-identical each time.

A bundle is the finished work: de-identified chunks, their embeddings, and the
original bytes, in one file. Import restores the document without parsing,
without de-identifying, and without embedding.

Two refusals matter more than the happy path:

* **A bundle embedded by a different model is refused.** Vectors from two
  models share a space only by coincidence; importing them would silently
  poison retrieval with results that look plausible and rank meaninglessly.
* **A tampered bundle is refused.** Each chunk carries the ``content_sha256``
  that ``llm_calls.kb_chunks_referenced`` pins. If the text no longer hashes to
  it, the audit claim "this is what the model saw" is void, so the import fails
  rather than quietly accepting text whose provenance cannot be shown.
"""

from __future__ import annotations

import gzip
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.admin import irb_router as admin_irb_router
from api.admin import router as admin_router
from auth.dependency import AuthUser, get_current_user
from auth.roles import Module, ModuleRole
from db.models import KBChunk, KBDocument, User, UserRole
from db.session import SessionLocal
from ingest.storage import write_kb_original
from kb.embed import to_bytes


@pytest.fixture(autouse=True)
def _admin_row() -> None:
    """A real users row for the injected admin.

    ``uploaded_by`` is a FK to users, so an AuthUser that exists only in the
    dependency override cannot be recorded as the uploader — which is exactly
    the constraint production relies on.
    """
    with SessionLocal() as s:
        s.add(
            User(
                id="admin-1",
                subject_id="local:admin",
                email="admin@example.edu",
                display_name="Admin",
                role=UserRole.ADMIN,
            )
        )
        s.commit()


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


def _seed_ingested(n_chunks: int = 3) -> str:
    """A document in the state a finished ingest leaves it in."""
    import hashlib

    with SessionLocal() as s:
        doc = KBDocument(
            title="Tulane HRPP Policies and SOPs",
            kind="sop",
            filename="TU HRPP Policies.pdf",
            original_path="",
            parse_status="done",
            deid_status="done",
        )
        s.add(doc)
        s.flush()
        doc.original_path = write_kb_original(doc.id, doc.filename, b"%PDF-1.4 original")
        for i in range(n_chunks):
            text = f"Section {i}: continuing review is required annually."
            s.add(
                KBChunk(
                    kb_document_id=doc.id,
                    seq=i,
                    heading=f"Policy {i}",
                    page=i + 1,
                    text=text,
                    content_sha256=hashlib.sha256(text.encode()).hexdigest(),
                    char_count=len(text),
                    embedding=to_bytes([0.1] * 384),
                    embedding_dim=384,
                    embedding_model="bge-small-en-v1.5",
                )
            )
        s.commit()
        return doc.id


def _export(client: TestClient, doc_id: str) -> bytes:
    r = client.get(f"/api/admin/kb/documents/{doc_id}/bundle")
    assert r.status_code == 200, r.text
    return r.content


def _payload(blob: bytes) -> dict:
    return json.loads(gzip.decompress(blob))


# --- export ------------------------------------------------------------------


def test_bundle_carries_chunks_embeddings_and_the_original(client: TestClient):
    doc_id = _seed_ingested()
    body = _payload(_export(client, doc_id))
    assert body["document"]["title"] == "Tulane HRPP Policies and SOPs"
    assert len(body["chunks"]) == 3
    assert body["chunks"][0]["embedding"], "embedding must round-trip"
    assert body["embedding_model"] == "bge-small-en-v1.5"
    assert body["original_b64"], "the source file rides along so a round-trip is lossless"


def test_bundle_downloads_as_a_named_gzip_attachment(client: TestClient):
    doc_id = _seed_ingested()
    r = client.get(f"/api/admin/kb/documents/{doc_id}/bundle")
    assert r.headers["content-type"].startswith("application/gzip")
    assert ".kbbundle.json.gz" in r.headers["content-disposition"]


def test_export_is_audit_logged(client: TestClient):
    from db.models import AuditEvent

    doc_id = _seed_ingested()
    _export(client, doc_id)
    with SessionLocal() as s:
        rows = [e for e in s.query(AuditEvent).all() if e.event_type == "kb.bundle_exported"]
    assert len(rows) == 1
    assert rows[0].payload["chunk_count"] == 3


# --- import ------------------------------------------------------------------


def test_import_restores_without_reingesting(client: TestClient):
    blob = _export(client, _seed_ingested())
    with SessionLocal() as s:
        s.query(KBChunk).delete()
        s.query(KBDocument).delete()
        s.commit()

    r = client.post(
        "/api/admin/kb/documents/import",
        files={"file": ("sop.kbbundle.json.gz", blob, "application/gzip")},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["chunk_count"] == 3
    assert body["embedded_count"] == 3
    # Restored as finished work — not queued for parse or de-identification.
    assert body["parse_status"] == "done"
    assert body["deid_status"] == "done"


def test_imported_document_downloads_its_original(client: TestClient):
    blob = _export(client, _seed_ingested())
    with SessionLocal() as s:
        s.query(KBChunk).delete()
        s.query(KBDocument).delete()
        s.commit()
    new_id = client.post(
        "/api/admin/kb/documents/import",
        files={"file": ("sop.kbbundle.json.gz", blob, "application/gzip")},
    ).json()["id"]
    r = client.get(f"/api/admin/kb/documents/{new_id}/download")
    assert r.status_code == 200
    assert r.content == b"%PDF-1.4 original"


def test_import_refuses_a_different_embedding_model(client: TestClient):
    body = _payload(_export(client, _seed_ingested()))
    body["embedding_model"] = "some-other-model"
    blob = gzip.compress(json.dumps(body).encode())
    r = client.post(
        "/api/admin/kb/documents/import",
        files={"file": ("x.kbbundle.json.gz", blob, "application/gzip")},
    )
    assert r.status_code == 422
    assert "embedding" in r.json()["detail"].lower()


def test_import_refuses_text_that_does_not_match_its_hash(client: TestClient):
    body = _payload(_export(client, _seed_ingested()))
    body["chunks"][1]["text"] = "quietly altered institutional policy"
    blob = gzip.compress(json.dumps(body).encode())
    r = client.post(
        "/api/admin/kb/documents/import",
        files={"file": ("x.kbbundle.json.gz", blob, "application/gzip")},
    )
    assert r.status_code == 422
    assert "hash" in r.json()["detail"].lower()


def test_import_is_audit_logged(client: TestClient):
    from db.models import AuditEvent

    blob = _export(client, _seed_ingested())
    with SessionLocal() as s:
        s.query(KBChunk).delete()
        s.query(KBDocument).delete()
        s.commit()
    client.post(
        "/api/admin/kb/documents/import",
        files={"file": ("sop.kbbundle.json.gz", blob, "application/gzip")},
    )
    with SessionLocal() as s:
        rows = [e for e in s.query(AuditEvent).all() if e.event_type == "kb.bundle_imported"]
    assert len(rows) == 1
    assert rows[0].payload["chunk_count"] == 3


def test_bundle_for_an_unknown_document_is_404(client: TestClient):
    assert client.get("/api/admin/kb/documents/nope/bundle").status_code == 404


# --- accepting the file however it arrived -----------------------------------


def test_import_accepts_a_plain_uncompressed_bundle(client: TestClient):
    """A bundle that lost its gzip wrapper in transit must still load.

    Requiring gzip looked free and is not. Safari decompresses .gz on download,
    and several mail clients and file-transfer tools do the same, so the file a
    colleague actually receives is often `…kbbundle.json` — plain JSON that the
    import then refused. The compression was never buying much either: 4.7 MB
    against 7.2 MB on the Tulane manual, because the bulk is base64 and base64
    does not compress.
    """
    blob = _export(client, _seed_ingested())
    plain = gzip.decompress(blob)
    with SessionLocal() as s:
        s.query(KBChunk).delete()
        s.query(KBDocument).delete()
        s.commit()

    r = client.post(
        "/api/admin/kb/documents/import",
        files={"file": ("sop.kbbundle.json", plain, "application/json")},
    )
    assert r.status_code == 201, r.text
    assert r.json()["chunk_count"] == 3


def test_a_file_that_is_neither_says_so_usefully(client: TestClient):
    """The error has to name what was wrong, not just fail."""
    r = client.post(
        "/api/admin/kb/documents/import",
        files={"file": ("policies.pdf", b"%PDF-1.4 a policy manual", "application/pdf")},
    )
    assert r.status_code == 422
    detail = r.json()["detail"].lower()
    # Points at the actual mistake: this is a source document, not a bundle.
    assert "bundle" in detail
    assert "upload" in detail
