"""The Conflicts panel's API: list, confirm, dismiss — and who may.

The knowledge base is IRB Review's own content, so its conflicts ride the
same `require_module_admin(Module.IRB_REVIEW)` router the rest of the KB
does: an analyst in the module gets 403, someone with no role in it 404.
"""

from __future__ import annotations

from datetime import datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from api.admin import irb_router as admin_irb_router
from api.admin import router as admin_router
from auth.dependency import AuthUser, get_current_user
from auth.roles import Module, ModuleRole
from db.models import AuditEvent, KBChunk, KBDocument, KBPolicyConflict, User
from db.session import SessionLocal


def _app(roles: dict) -> FastAPI:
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
    return a


@pytest.fixture
def client() -> TestClient:
    with SessionLocal() as s:
        s.add(
            User(
                id="admin-1",
                subject_id="local:admin",
                email="admin@example.edu",
                display_name="Dana Admin",
            )
        )
        s.commit()
    return TestClient(_app({Module.IRB_REVIEW: ModuleRole.ADMIN}))


def _seed(dispositions: list[str] | None = None) -> tuple[str, list[str]]:
    with SessionLocal() as s:
        doc = KBDocument(
            title="IRB SOP 7", kind="sop", filename="sop7.pdf", original_path="/tmp/x"
        )
        s.add(doc)
        s.flush()
        chunk = KBChunk(
            kb_document_id=doc.id,
            seq=0,
            heading="Expedited review",
            text="Expedited review is available for greater than minimal risk studies.",
            content_sha256="b" * 64,
            char_count=70,
        )
        s.add(chunk)
        s.flush()
        ids = []
        for i, disposition in enumerate(dispositions or ["open"]):
            row = KBPolicyConflict(
                kb_chunk_id=chunk.id,
                kb_document_id=doc.id,
                section_id="45_CFR_46.110",
                kind="permits_forbidden" if i == 0 else "misstates",
                policy_quote="greater than minimal risk",
                regulation_quote="no more than minimal risk",
                rationale="The policy permits what § 46.110 forbids.",
                detected_at=datetime(2026, 9, 14, 12, 0),
                corpus_version="test",
                disposition=disposition,
            )
            s.add(row)
            s.flush()
            ids.append(row.id)
        s.commit()
        return doc.id, ids


def _events(event_type: str) -> list[AuditEvent]:
    with SessionLocal() as s:
        rows = list(
            s.scalars(select(AuditEvent).where(AuditEvent.event_type == event_type))
        )
        for r in rows:
            s.expunge(r)
        return rows


# --- list -----------------------------------------------------------------


def test_list_shows_both_quotes_the_section_and_the_rationale(client) -> None:
    doc_id, (cid,) = _seed()
    resp = client.get(f"/api/admin/kb/documents/{doc_id}/conflicts")
    assert resp.status_code == 200
    body = resp.json()
    assert len(body) == 1
    row = body[0]
    assert row["id"] == cid
    assert row["section_id"] == "45_CFR_46.110"
    assert row["citation"] == "45 CFR 46.110"
    assert row["kind"] == "permits_forbidden"
    assert row["policy_quote"] == "greater than minimal risk"
    assert row["regulation_quote"] == "no more than minimal risk"
    assert row["rationale"].startswith("The policy permits")
    assert row["disposition"] == "open"
    assert row["chunk_heading"] == "Expedited review"
    assert row["dispositioned_by_name"] is None


def test_list_on_an_unknown_document_is_404(client) -> None:
    assert client.get("/api/admin/kb/documents/nope/conflicts").status_code == 404


def test_document_rows_carry_conflict_counts_and_the_check_status(client) -> None:
    doc_id, _ = _seed(["open", "confirmed", "dismissed"])
    with SessionLocal() as s:
        doc = s.get(KBDocument, doc_id)
        doc.conflict_check_status = "capped"
        doc.conflict_check_detail = "Checked 1 of 3 passages."
        s.commit()
    body = client.get("/api/admin/kb/documents").json()
    row = next(d for d in body if d["id"] == doc_id)
    assert row["open_conflict_count"] == 1
    assert row["confirmed_conflict_count"] == 1
    assert row["dismissed_conflict_count"] == 1
    assert row["conflict_check_status"] == "capped"
    assert row["conflict_check_detail"] == "Checked 1 of 3 passages."


# --- confirm / dismiss ------------------------------------------------------


def test_confirm_records_who_and_when_and_audits(client) -> None:
    doc_id, (cid,) = _seed()
    resp = client.post(f"/api/admin/kb/documents/{doc_id}/conflicts/{cid}/confirm")
    assert resp.status_code == 200
    body = resp.json()
    assert body["disposition"] == "confirmed"
    assert body["dispositioned_by_name"] == "Dana Admin"
    assert body["dispositioned_at"] is not None

    with SessionLocal() as s:
        row = s.get(KBPolicyConflict, cid)
        assert row.dispositioned_by == "admin-1"
        assert row.dispositioned_by_name == "Dana Admin"
    events = _events("kb.conflict_confirmed")
    assert len(events) == 1
    assert events[0].payload["conflict_id"] == cid
    assert events[0].payload["section_id"] == "45_CFR_46.110"
    assert events[0].user_id_fk == "admin-1"


def test_dismiss_needs_a_reason_and_audits_it(client) -> None:
    doc_id, (cid,) = _seed()
    refused = client.post(
        f"/api/admin/kb/documents/{doc_id}/conflicts/{cid}/dismiss",
        json={"reason": "   "},
    )
    assert refused.status_code == 422

    resp = client.post(
        f"/api/admin/kb/documents/{doc_id}/conflicts/{cid}/dismiss",
        json={"reason": "The SOP is stricter than § 46.110, not in conflict with it."},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["disposition"] == "dismissed"
    assert body["dismissal_reason"].startswith("The SOP is stricter")
    events = _events("kb.conflict_dismissed")
    assert len(events) == 1
    assert events[0].payload["reason"].startswith("The SOP is stricter")


def test_a_decision_can_be_changed_but_not_repeated(client) -> None:
    """Confirmed → dismissed is allowed (a mistaken confirmation must be
    recoverable); confirming what is already confirmed is a 409."""
    doc_id, (cid,) = _seed()
    base = f"/api/admin/kb/documents/{doc_id}/conflicts/{cid}"
    assert client.post(f"{base}/confirm").status_code == 200
    assert client.post(f"{base}/confirm").status_code == 409
    assert client.post(f"{base}/dismiss", json={"reason": "on reflection"}).status_code == 200
    assert client.post(f"{base}/dismiss", json={"reason": "again"}).status_code == 409
    assert client.post(f"{base}/confirm").status_code == 200


def test_a_conflict_must_belong_to_the_document_in_the_path(client) -> None:
    doc_a, (cid,) = _seed()
    doc_b, _ = _seed()
    assert (
        client.post(f"/api/admin/kb/documents/{doc_b}/conflicts/{cid}/confirm").status_code
        == 404
    )


# --- gates -------------------------------------------------------------------


def test_an_analyst_is_refused(client) -> None:
    doc_id, (cid,) = _seed()
    analyst = TestClient(_app({Module.IRB_REVIEW: ModuleRole.ANALYST}))
    assert analyst.get(f"/api/admin/kb/documents/{doc_id}/conflicts").status_code == 403
    assert (
        analyst.post(f"/api/admin/kb/documents/{doc_id}/conflicts/{cid}/confirm").status_code
        == 403
    )


def test_no_role_in_the_module_is_404(client) -> None:
    doc_id, (cid,) = _seed()
    outsider = TestClient(_app({}))
    assert outsider.get(f"/api/admin/kb/documents/{doc_id}/conflicts").status_code == 404
    assert (
        outsider.post(
            f"/api/admin/kb/documents/{doc_id}/conflicts/{cid}/dismiss",
            json={"reason": "x"},
        ).status_code
        == 404
    )
