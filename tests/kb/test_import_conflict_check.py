"""An imported bundle gets its conflict check, and says so when it cannot.

Functional test W3 (2026-09-15): ``POST .../documents/import`` restored a
bundle with every chunk embedded and never ran
``kb.conflicts.check_document_conflicts`` — only ``ingest_kb_document``
did — so ``conflict_check_status`` read ``pending`` for the rest of the
session. On that machine the honest answer was ``unavailable`` (no embedding
pack); ``pending`` promised a check that was never going to happen.

Three things pinned here:

* import queues the check, the same way upload queues ingest;
* with no embedding pack the document lands on ``unavailable`` with the
  reason, never ``pending``;
* ``POST .../documents/{id}/check-conflicts`` lets an administrator run it
  by hand — after installing the pack, or after a failure.
"""

from __future__ import annotations

import gzip
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from llm_stub import _SeqProvider, make_factory
from sqlalchemy import select

from api.admin import irb_router as admin_irb_router
from api.admin import router as admin_router
from auth.dependency import AuthUser, get_current_user
from auth.roles import Module, ModuleRole
from db.models import AuditEvent, KBChunk, KBDocument, User
from db.session import SessionLocal
from kb import conflicts as conflicts_module
from kb.embed import to_bytes
from llm import client as llm_client

_NO_CONFLICT = json.dumps({"conflicts": []})


class _Ready:
    available = True
    reason = "Ready."


class _Gone:
    available = False
    reason = "Embedding model is not installed."


class _FakeSectionIndex:
    def search(self, _vector, *, top_k: int) -> list[str]:
        return ["45_CFR_46.110", "45_CFR_46.116"][:top_k]


@pytest.fixture(autouse=True)
def _admin_row() -> None:
    with SessionLocal() as s:
        s.add(
            User(
                id="admin-1",
                subject_id="local:admin",
                email="admin@example.edu",
                display_name="Admin",
            )
        )
        s.commit()


@pytest.fixture
def client() -> TestClient:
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
    return TestClient(a)


@pytest.fixture
def stub_llm(monkeypatch: pytest.MonkeyPatch) -> _SeqProvider:
    """The pack is present, the section index is canned, the model says
    "no conflicts". Every gateway call in the process goes to the stub."""
    stub = _SeqProvider(default=_NO_CONFLICT)
    monkeypatch.setattr(conflicts_module, "embedding_capability", lambda: _Ready())
    monkeypatch.setattr(conflicts_module, "get_section_index", lambda: _FakeSectionIndex())
    monkeypatch.setattr(llm_client, "_default_provider_factory", make_factory(stub))
    return stub


@pytest.fixture
def no_pack(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(conflicts_module, "embedding_capability", lambda: _Gone())


def _bundle(n_chunks: int = 2) -> bytes:
    """A bundle as ``GET .../bundle`` would write it, built without the route
    so the test does not depend on export."""
    import hashlib

    chunks = []
    for i in range(n_chunks):
        text = f"Section {i}: expedited review is available for minimal risk studies."
        chunks.append(
            {
                "seq": i,
                "heading": f"Policy {i}",
                "page": i + 1,
                "text": text,
                "content_sha256": hashlib.sha256(text.encode()).hexdigest(),
                "char_count": len(text),
                "embedding": __import__("base64").b64encode(to_bytes([0.1] * 384)).decode(),
                "embedding_dim": 384,
                "embedding_model": "bge-small-en-v1.5",
                "embedding_model_version": None,
            }
        )
    payload = {
        "bundle_version": 1,
        "embedding_model": "bge-small-en-v1.5",
        "document": {
            "title": "Imported SOP",
            "kind": "sop",
            "filename": "sop.pdf",
            "parse_status": "done",
            "deid_status": "done",
        },
        "chunks": chunks,
    }
    return gzip.compress(json.dumps(payload).encode())


def _import(client: TestClient) -> str:
    r = client.post(
        "/api/admin/kb/documents/import",
        files={"file": ("sop.kbbundle.json.gz", _bundle(), "application/gzip")},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _status(client: TestClient, doc_id: str) -> tuple[str, str | None]:
    body = client.get(f"/api/admin/kb/documents/{doc_id}").json()
    return body["conflict_check_status"], body["conflict_check_detail"]


def _checked_events() -> list[AuditEvent]:
    with SessionLocal() as s:
        rows = list(
            s.scalars(select(AuditEvent).where(AuditEvent.event_type == "kb.conflict_checked"))
        )
        for r in rows:
            s.expunge(r)
        return rows


# --- import runs the check --------------------------------------------------


def test_import_runs_the_conflict_check(client: TestClient, stub_llm: _SeqProvider) -> None:
    doc_id = _import(client)
    # TestClient runs BackgroundTasks before returning, so the check has run.
    status, detail = _status(client, doc_id)
    assert status == "done", detail
    assert len(stub_llm.calls) == 2, "one gateway call per embedded passage"
    (event,) = _checked_events()
    assert event.payload["kb_document_id"] == doc_id
    assert event.payload["chunks_checked"] == 2


def test_import_response_is_written_before_the_check_runs(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The check is queued, not awaited: the 201 must not wait on N model
    calls, the same way upload does not wait on ingest."""
    from api.admin import kb as kb_api

    seen: list[str] = []

    def _spy(doc_id: str) -> None:
        with SessionLocal() as s:
            assert s.get(KBDocument, doc_id) is not None, "row committed before the task"
        seen.append(doc_id)

    monkeypatch.setattr(kb_api, "check_document_conflicts", _spy)
    doc_id = _import(client)
    assert seen == [doc_id]


def test_import_without_the_embedding_pack_is_unavailable_not_pending(
    client: TestClient, no_pack: None
) -> None:
    doc_id = _import(client)
    status, detail = _status(client, doc_id)
    assert status == "unavailable"
    assert detail and "not installed" in detail


# --- the manual trigger -----------------------------------------------------


def _seed_pending() -> str:
    """A document in the state W3 left it in: embedded, never checked."""
    import hashlib

    with SessionLocal() as s:
        doc = KBDocument(
            title="Stuck SOP",
            kind="sop",
            filename="sop.pdf",
            original_path="",
            parse_status="done",
            deid_status="done",
        )
        s.add(doc)
        s.flush()
        text = "Continuing review is required annually."
        s.add(
            KBChunk(
                kb_document_id=doc.id,
                seq=0,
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


def test_check_conflicts_endpoint_runs_the_check(
    client: TestClient, stub_llm: _SeqProvider
) -> None:
    doc_id = _seed_pending()
    assert _status(client, doc_id)[0] == "pending"

    r = client.post(f"/api/admin/kb/documents/{doc_id}/check-conflicts")
    assert r.status_code == 202, r.text
    assert r.json() == {"status": "queued"}
    assert _status(client, doc_id)[0] == "done"
    assert len(stub_llm.calls) == 1


def test_check_conflicts_endpoint_after_installing_the_pack(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The route the endpoint exists for: import with no pack, install it,
    click. The document moves from `unavailable` to `done`."""
    monkeypatch.setattr(conflicts_module, "embedding_capability", lambda: _Gone())
    doc_id = _import(client)
    assert _status(client, doc_id)[0] == "unavailable"

    stub = _SeqProvider(default=_NO_CONFLICT)
    monkeypatch.setattr(conflicts_module, "embedding_capability", lambda: _Ready())
    monkeypatch.setattr(conflicts_module, "get_section_index", lambda: _FakeSectionIndex())
    monkeypatch.setattr(llm_client, "_default_provider_factory", make_factory(stub))
    assert client.post(f"/api/admin/kb/documents/{doc_id}/check-conflicts").status_code == 202
    assert _status(client, doc_id)[0] == "done"


def test_check_conflicts_endpoint_404s_an_unknown_document(
    client: TestClient, stub_llm: _SeqProvider
) -> None:
    assert client.post("/api/admin/kb/documents/nope/check-conflicts").status_code == 404
    assert stub_llm.calls == []


def test_check_conflicts_endpoint_needs_a_module_admin() -> None:
    """Same router as the rest of the KB: an analyst in the module is 403,
    someone with no role in it 404."""
    doc_id = _seed_pending()

    def _client(roles: dict) -> TestClient:
        a = FastAPI()
        a.include_router(admin_router)
        a.include_router(admin_irb_router)
        a.dependency_overrides[get_current_user] = lambda: AuthUser(
            id="admin-1",
            subject_id="local:admin",
            email="admin@example.edu",
            display_name="Admin",
            module_roles=roles,
        )
        return TestClient(a)

    url = f"/api/admin/kb/documents/{doc_id}/check-conflicts"
    assert _client({Module.IRB_REVIEW: ModuleRole.ANALYST}).post(url).status_code == 403
    assert _client({}).post(url).status_code == 404
