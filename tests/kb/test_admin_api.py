"""KB admin API and the call-context endpoint."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.admin import reviewer_router as admin_reviewer_router
from api.admin import router as admin_router
from auth.dependency import AuthUser, get_current_user
from db.models import UserRole
from db.models import KBChunk, KBDocument, LLMCall
from db.session import SessionLocal
from kb.embed import to_bytes


@pytest.fixture
def app() -> FastAPI:
    """Admin + reviewer routers with an admin user injected.

    The KB routes moved behind `require_content_reviewer` on 2026-08-15 (SME
    ask 4.3 Q2), which admin also satisfies. Both routers are mounted because
    the real app mounts both — a test app with only one would exercise a URL
    space that does not exist.
    """
    a = FastAPI()
    a.include_router(admin_router)
    a.include_router(admin_reviewer_router)
    a.dependency_overrides[get_current_user] = lambda: AuthUser(
        id="admin-1",
        subject_id="local:admin",
        email="admin@example.edu",
        display_name="Admin",
        role=UserRole.ADMIN,
    )
    return a


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    return TestClient(app)


def _seed_doc(title: str = "IRB SOP 14", *, active: bool = True) -> str:
    with SessionLocal() as s:
        doc = KBDocument(
            title=title,
            kind="sop",
            filename="sop.pdf",
            original_path="/tmp/sop.pdf",
            active=active,
        )
        s.add(doc)
        s.flush()
        s.add(
            KBChunk(
                kb_document_id=doc.id,
                seq=0,
                heading="Continuing review",
                text="This office requires continuing review annually.",
                content_sha256="a" * 64,
                char_count=48,
            )
        )
        s.commit()
        return doc.id


# --- documents ---------------------------------------------------------------


def test_upload_rejects_an_empty_file(client: TestClient) -> None:
    resp = client.post(
        "/api/admin/kb/documents",
        files={"file": ("empty.pdf", b"", "application/pdf")},
        data={"title": "Empty", "kind": "sop"},
    )
    assert resp.status_code == 422


def test_list_documents_reports_chunk_and_embedding_counts(
    client: TestClient,
) -> None:
    _seed_doc()
    body = client.get("/api/admin/kb/documents").json()
    assert len(body) == 1
    assert body[0]["chunk_count"] == 1
    assert body[0]["embedded_count"] == 0, "no pack installed in CI"


def test_list_excludes_inactive_by_default(client: TestClient) -> None:
    _seed_doc("Active")
    _seed_doc("Retired", active=False)
    assert len(client.get("/api/admin/kb/documents").json()) == 1
    assert (
        len(
            client.get("/api/admin/kb/documents?include_inactive=true").json()
        )
        == 2
    )


def test_document_detail_previews_chunks(client: TestClient) -> None:
    doc_id = _seed_doc()
    body = client.get(f"/api/admin/kb/documents/{doc_id}").json()
    assert len(body["chunks"]) == 1
    assert body["chunks"][0]["heading"] == "Continuing review"
    assert body["chunks"][0]["embedded"] is False


def test_unknown_document_is_404(client: TestClient) -> None:
    assert client.get("/api/admin/kb/documents/nope").status_code == 404


def test_supersede_deactivates_and_links(client: TestClient) -> None:
    """Supersede, don't delete: a past determination is still explained by the
    SOP in force when it was made."""
    old = _seed_doc("SOP v1")
    new = _seed_doc("SOP v2")
    resp = client.post(
        f"/api/admin/kb/documents/{old}/supersede",
        json={"superseded_by_id": new},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["active"] is False
    assert body["superseded_by_id"] == new


def test_a_document_cannot_supersede_itself(client: TestClient) -> None:
    doc_id = _seed_doc()
    resp = client.post(
        f"/api/admin/kb/documents/{doc_id}/supersede",
        json={"superseded_by_id": doc_id},
    )
    assert resp.status_code == 422


def test_delete_removes_the_document_and_its_chunks(client: TestClient) -> None:
    doc_id = _seed_doc()
    assert client.delete(f"/api/admin/kb/documents/{doc_id}").status_code == 204
    with SessionLocal() as s:
        assert s.get(KBDocument, doc_id) is None
        assert s.query(KBChunk).filter_by(kb_document_id=doc_id).count() == 0


# --- capability --------------------------------------------------------------


def test_capability_reports_awaiting_embedding_without_the_pack(
    client: TestClient,
) -> None:
    """The honest state for most installs: content stored, not yet searchable.

    The counts hold on every platform. The *reason* does not: the embedding
    pack is published for macOS only, so a Linux host is told the pack does not
    support this platform rather than being pointed at Admin → Components. This
    test asserted the macOS wording unconditionally and so passed only on a Mac.
    See `docs/postgres.md` — the Docker deployment is Linux, and today it cannot
    embed at all.
    """
    _seed_doc()
    body = client.get("/api/admin/kb/capability").json()
    assert body["retrieval_available"] is False
    assert body["total_chunks"] == 1
    assert body["embedded_chunks"] == 0
    assert body["awaiting_embedding"] == 1

    # Whatever the platform, the operator must be told why — never a blank.
    assert body["reason"].strip()
    if embedding_capability_has_pack_for_this_platform():
        assert "Components" in body["reason"]
    else:
        assert "platform" in body["reason"].lower()


def embedding_capability_has_pack_for_this_platform() -> bool:
    """Whether a publishable embedding pack exists for the running platform."""
    from kb.embed import EMBED_PACK_ID
    from mlpacks.catalog import get_spec, platform_matches

    spec = get_spec(EMBED_PACK_ID)
    return spec is not None and platform_matches(spec)


def test_search_returns_nothing_without_an_embedding_pack(
    client: TestClient,
) -> None:
    """No pack means no block at all — never a degraded one."""
    _seed_doc()
    body = client.get("/api/admin/kb/search?q=continuing review").json()
    assert body["hits"] == []
    assert body["injected_block"] == ""


# --- prove what the model saw -----------------------------------------------


def _seed_call(**kwargs) -> str:
    with SessionLocal() as s:
        call = LLMCall(
            prompt_id="check_data_monitoring",
            prompt_version="v2",
            model="m",
            provider="anthropic_direct",
            input_hash="i" * 64,
            **kwargs,
        )
        s.add(call)
        s.commit()
        return call.id


def test_context_resolves_pinned_sections(client: TestClient) -> None:
    call_id = _seed_call(sections_referenced=["45_CFR_46.111"])
    body = client.get(f"/api/admin/llm-calls/{call_id}/context").json()
    assert len(body["sections"]) == 1
    assert body["sections"][0]["section_id"] == "45_CFR_46.111"
    assert body["sections"][0]["body"]


def test_context_resolves_kb_chunks_and_confirms_the_hash(
    client: TestClient,
) -> None:
    doc_id = _seed_doc()
    with SessionLocal() as s:
        chunk = s.query(KBChunk).filter_by(kb_document_id=doc_id).one()
        ref = {
            "chunk_id": chunk.id,
            "kb_document_id": doc_id,
            "content_sha256": chunk.content_sha256,
            "score": 0.82,
        }
    call_id = _seed_call(kb_chunks_referenced=[ref])
    body = client.get(f"/api/admin/llm-calls/{call_id}/context").json()
    assert len(body["kb_chunks"]) == 1
    got = body["kb_chunks"][0]
    assert got["verifiable"] is True
    assert got["text"] == "This office requires continuing review annually."
    assert got["doc_title"] == "IRB SOP 14"
    assert got["score"] == 0.82


def test_context_refuses_to_show_text_that_has_since_changed(
    client: TestClient,
) -> None:
    """An honest 'we cannot show you this' beats current text implying it is
    what the model saw."""
    doc_id = _seed_doc()
    with SessionLocal() as s:
        chunk = s.query(KBChunk).filter_by(kb_document_id=doc_id).one()
        chunk_id = chunk.id
        ref = {
            "chunk_id": chunk_id,
            "kb_document_id": doc_id,
            "content_sha256": "f" * 64,  # what was actually sent
            "score": 0.9,
        }
    call_id = _seed_call(kb_chunks_referenced=[ref])
    got = client.get(f"/api/admin/llm-calls/{call_id}/context").json()["kb_chunks"][0]
    assert got["verifiable"] is False
    assert got["text"] is None
    assert "changed" in got["note"]


def test_context_survives_a_deleted_chunk(client: TestClient) -> None:
    """The recorded hash still identifies what was sent."""
    ref = {
        "chunk_id": "gone",
        "kb_document_id": "gone",
        "content_sha256": "e" * 64,
        "score": 0.5,
    }
    call_id = _seed_call(kb_chunks_referenced=[ref])
    got = client.get(f"/api/admin/llm-calls/{call_id}/context").json()["kb_chunks"][0]
    assert got["verifiable"] is False
    assert "deleted" in got["note"]
    assert got["content_sha256"] == "e" * 64


def test_context_reports_the_other_provenance_columns(client: TestClient) -> None:
    call_id = _seed_call(house_style_version="v1+abcd1234", steer_round=2,
                         steer_hash="s" * 64)
    body = client.get(f"/api/admin/llm-calls/{call_id}/context").json()
    assert body["house_style_version"] == "v1+abcd1234"
    assert body["steer_round"] == 2
    assert body["steer_hash"] == "s" * 64


def test_context_404_for_an_unknown_call(client: TestClient) -> None:
    assert client.get("/api/admin/llm-calls/nope/context").status_code == 404
