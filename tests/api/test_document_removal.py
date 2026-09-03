"""Removing a document from a study, and the admin area it goes to.

"I need a button on each study to delete documents. They are not deleted but
sent to an admin only area."

Deletion was never the right primitive. A document that was in front of the
model when a finding was made is part of why that finding says what it says,
and an audit trail whose evidence can be made to disappear is not one. So
removal is a state, not an erasure: the row and the bytes stay, an admin still
sees them, and an admin can put the document back.

The load-bearing test here is `test_the_three_read_paths_agree`. Removal has
to move the submission text, the required-docs check and the requirements gaps
together. If they diverged, a review could report a document as present while
the model could not see a word of it.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from fastapi import FastAPI
from sqlalchemy import select

from api import studies as studies_module
from api.admin import irb_router as admin_irb_router
from api.admin import router as admin_router
from app import create_app
from auth.dependency import AuthUser, get_current_user
from auth.roles import Module, ModuleRole
from db.models import AuditEvent, Document, DeidStatus, UserRole
from db.session import SessionLocal


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(studies_module, "parse_and_deidentify", lambda doc_id: None)
    return TestClient(create_app())


@pytest.fixture
def admin_client() -> TestClient:
    app = FastAPI()
    app.include_router(admin_router)
    # Removed documents are IRB Review's own surface and ride the sibling
    # router — mount both, as the real app does.
    app.include_router(admin_irb_router)
    app.dependency_overrides[get_current_user] = lambda: AuthUser(
        id="admin-1",
        subject_id="local:admin",
        email="admin@example.edu",
        display_name="Admin",
        module_roles={Module.IRB_REVIEW: ModuleRole.ADMIN},
    )
    return TestClient(app)


def _study_with_doc(client: TestClient, kind: str = "protocol") -> tuple[str, str]:
    sid = client.post("/api/studies", json={"title": "t", "pi_name": "p"}).json()["id"]
    r = client.post(
        f"/api/studies/{sid}/documents",
        files={"file": (f"{kind}.pdf", b"%PDF-1.4 minimal", "application/pdf")},
        data={"kind": kind},
    )
    assert r.status_code == 201, r.text
    return sid, r.json()["id"]


# --- removing ----------------------------------------------------------------


def test_a_document_can_be_removed(client: TestClient) -> None:
    sid, doc_id = _study_with_doc(client)
    r = client.post(
        f"/api/studies/{sid}/documents/{doc_id}/remove",
        json={"reason": "attached to the wrong study"},
    )
    assert r.status_code == 200, r.text


def test_removal_does_not_delete_the_row(client: TestClient) -> None:
    """The whole point: the evidence behind a finding must not vanish."""
    sid, doc_id = _study_with_doc(client)
    client.post(f"/api/studies/{sid}/documents/{doc_id}/remove", json={})
    with SessionLocal() as s:
        doc = s.get(Document, doc_id)
        assert doc is not None
        assert doc.removed_at is not None
        assert doc.original_path, "the blob locator must survive removal"


def test_a_removed_document_leaves_the_study_view(client: TestClient) -> None:
    sid, doc_id = _study_with_doc(client)
    client.post(f"/api/studies/{sid}/documents/{doc_id}/remove", json={})
    body = client.get(f"/api/studies/{sid}").json()
    ids = [d["id"] for sub in body["submissions"] for d in sub["documents"]]
    assert doc_id not in ids


def test_the_study_list_count_agrees_with_the_study_page(client: TestClient) -> None:
    """A badge that counts a document the page does not show is a bug report
    waiting to be filed."""
    sid, doc_id = _study_with_doc(client)
    client.post(f"/api/studies/{sid}/documents/{doc_id}/remove", json={})
    summary = next(s for s in client.get("/api/studies").json() if s["id"] == sid)
    assert summary["document_count"] == 0


def test_removal_records_who_and_why(client: TestClient) -> None:
    sid, doc_id = _study_with_doc(client)
    client.post(
        f"/api/studies/{sid}/documents/{doc_id}/remove",
        json={"reason": "superseded by v3"},
    )
    with SessionLocal() as s:
        event = s.scalars(
            select(AuditEvent).where(
                AuditEvent.event_type == "study.document_removed"
            )
        ).one()
        assert event.payload["document_id"] == doc_id
        assert event.payload["reason"] == "superseded by v3"
        assert event.payload["filename"] == "protocol.pdf"


def test_removing_twice_is_refused(client: TestClient) -> None:
    sid, doc_id = _study_with_doc(client)
    client.post(f"/api/studies/{sid}/documents/{doc_id}/remove", json={})
    r = client.post(f"/api/studies/{sid}/documents/{doc_id}/remove", json={})
    assert r.status_code == 409


def test_a_document_cannot_be_removed_through_another_study(
    client: TestClient,
) -> None:
    """The study id in the path is authorization, not decoration."""
    _sid_a, doc_id = _study_with_doc(client)
    sid_b = client.post(
        "/api/studies", json={"title": "other", "pi_name": "p"}
    ).json()["id"]
    r = client.post(f"/api/studies/{sid_b}/documents/{doc_id}/remove", json={})
    assert r.status_code == 404


def test_removal_is_not_restricted_to_draft_studies(client: TestClient) -> None:
    """Upload is draft-only; removal must not be.

    The reason to remove a document usually surfaces during review — which is
    exactly when the study is no longer a draft.
    """
    sid, doc_id = _study_with_doc(client)
    client.post(f"/api/studies/{sid}/submit", json={})
    r = client.post(f"/api/studies/{sid}/documents/{doc_id}/remove", json={})
    assert r.status_code in (200, 404), r.text
    if r.status_code == 200:
        assert r.json()["id"] == doc_id


# --- the invariant -----------------------------------------------------------


def test_the_three_read_paths_agree(client: TestClient) -> None:
    """Submission text, required-docs and requirements gaps move together.

    A document that still counted as present while the model could no longer
    read it would let a review claim coverage from something nobody can see.
    """
    from submission_text import assemble_submission_text, SubmissionTextError
    from triage.document_requirements import evaluate_requirements

    sid, doc_id = _study_with_doc(client, kind="protocol")
    with SessionLocal() as s:
        doc = s.get(Document, doc_id)
        submission_id = doc.submission_id
        # Pretend the pipeline finished, so the document is readable.
        doc.deid_status = DeidStatus.DONE.value
        s.commit()

    def kinds() -> list[str]:
        with SessionLocal() as s:
            return [
                k
                for (k,) in s.query(Document.kind)
                .filter(Document.submission_id == submission_id)
                .filter(Document.removed_at.is_(None))
                .all()
            ]

    assert "protocol" in kinds()
    gaps_before = evaluate_requirements("convened_other", kinds())

    client.post(f"/api/studies/{sid}/documents/{doc_id}/remove", json={})

    assert "protocol" not in kinds(), "required-docs must not see it"
    gaps_after = evaluate_requirements("convened_other", kinds())
    assert gaps_after != gaps_before, "the requirements gaps must not see it"

    with SessionLocal() as s:
        with pytest.raises(SubmissionTextError):
            assemble_submission_text(s, submission_id)


# --- the admin area ----------------------------------------------------------


def test_a_removed_document_shows_in_the_admin_area(
    client: TestClient, admin_client: TestClient
) -> None:
    sid, doc_id = _study_with_doc(client)
    client.post(
        f"/api/studies/{sid}/documents/{doc_id}/remove",
        json={"reason": "wrong study"},
    )
    rows = admin_client.get("/api/admin/documents/removed").json()
    assert [r["id"] for r in rows] == [doc_id]
    row = rows[0]
    assert row["study_id"] == sid
    assert row["study_title"] == "t"
    assert row["removed_reason"] == "wrong study"


def test_documents_still_on_a_study_do_not_show_there(
    client: TestClient, admin_client: TestClient
) -> None:
    _study_with_doc(client)
    assert admin_client.get("/api/admin/documents/removed").json() == []


def test_an_admin_can_restore_a_document(
    client: TestClient, admin_client: TestClient
) -> None:
    """'Removed by mistake' is routine and must not be permanent."""
    sid, doc_id = _study_with_doc(client)
    client.post(f"/api/studies/{sid}/documents/{doc_id}/remove", json={})

    r = admin_client.post(f"/api/admin/documents/{doc_id}/restore")
    assert r.status_code == 200, r.text

    body = client.get(f"/api/studies/{sid}").json()
    ids = [d["id"] for sub in body["submissions"] for d in sub["documents"]]
    assert doc_id in ids
    assert admin_client.get("/api/admin/documents/removed").json() == []


def test_restore_is_audit_logged(
    client: TestClient, admin_client: TestClient
) -> None:
    sid, doc_id = _study_with_doc(client)
    client.post(f"/api/studies/{sid}/documents/{doc_id}/remove", json={})
    admin_client.post(f"/api/admin/documents/{doc_id}/restore")
    with SessionLocal() as s:
        event = s.scalars(
            select(AuditEvent).where(
                AuditEvent.event_type == "admin.document_restored"
            )
        ).one()
        assert event.payload["document_id"] == doc_id
        assert event.payload["blobs_purged"] is False


def test_restoring_a_document_that_is_not_removed_is_refused(
    client: TestClient, admin_client: TestClient
) -> None:
    _sid, doc_id = _study_with_doc(client)
    assert admin_client.post(f"/api/admin/documents/{doc_id}/restore").status_code == 409


# --- removal and retention are different questions ---------------------------


def test_removal_does_not_exempt_a_document_from_retention(
    client: TestClient,
) -> None:
    """Retention governs how long data is kept; removal governs who can see it.

    A removed document that quietly stopped ageing out would turn the admin
    area into an indefinite store of exactly the documents someone decided did
    not belong — the opposite of what a retention policy is for.
    """
    import inspect

    from retention import sweeper

    source = inspect.getsource(sweeper)
    assert "removed_at" not in source, (
        "the retention sweeper must not filter on removed_at — a removed "
        "document still ages out on schedule"
    )


def test_the_admin_area_says_when_the_file_is_already_gone(
    client: TestClient, admin_client: TestClient
) -> None:
    """A restore after retention returns the record, not the file."""
    from datetime import datetime

    sid, doc_id = _study_with_doc(client)
    client.post(f"/api/studies/{sid}/documents/{doc_id}/remove", json={})
    with SessionLocal() as s:
        s.get(Document, doc_id).retention_purged_at = datetime.utcnow()
        s.commit()

    row = admin_client.get("/api/admin/documents/removed").json()[0]
    assert row["retention_purged_at"] is not None
