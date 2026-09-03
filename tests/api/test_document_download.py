"""Getting a submission document back out of the system.

Upload was one-way for study documents, exactly as it was for the knowledge
base. An analyst could attach a protocol, watch it parse and de-identify, read
findings that quote it — and never retrieve the file. On an S3 backend it was
unreachable entirely.

Three states need distinct answers, because conflating them is how a user ends
up believing a document is gone when it is merely hidden, or present when its
bytes have actually been purged:

* **removed** — off the study, still on disk, restorable by an admin. Downloads
  fine. Removal governs what the product *reads*, not whether the file exists.
* **retention-purged** — the blob is deliberately destroyed. 410, not 404: the
  record exists and the answer is "this is gone on purpose", which is a
  different fact from "no such document".
* **de-identified variant** — the scrubbed text that was eligible to reach a
  model, served as .txt. Never the original bytes under a redacted label.
"""

from __future__ import annotations

from datetime import datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.studies import router as studies_router
from api.submissions import router as submissions_router
from auth.dependency import AuthUser, get_current_user
from auth.roles import Module, ModuleRole
from db.models import Document, Study, Submission, SubmissionKind, UserRole
from db.session import SessionLocal
from ingest.storage import write_deidentified, write_original

PDF = b"%PDF-1.4 the original protocol"


@pytest.fixture
def app() -> FastAPI:
    a = FastAPI()
    a.include_router(studies_router)
    a.include_router(submissions_router)
    a.dependency_overrides[get_current_user] = lambda: AuthUser(
        id="analyst-1",
        subject_id="local:analyst",
        email="analyst@example.edu",
        display_name="Analyst",
        module_roles={Module.IRB_REVIEW: ModuleRole.ANALYST},
    )
    return a


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    return TestClient(app)


def _seed(*, filename: str = "protocol.pdf", deid: str | None = None,
          removed: bool = False, purged: bool = False) -> tuple[str, str]:
    with SessionLocal() as s:
        study = Study(title="A study", pi_name="Dr Who")
        s.add(study)
        s.flush()
        sub = Submission(study_id=study.id, kind=SubmissionKind.INITIAL)
        s.add(sub)
        s.flush()
        doc = Document(
            submission_id=sub.id, kind="protocol", filename=filename,
            original_path="", parse_status="done", deid_status="done",
        )
        s.add(doc)
        s.flush()
        doc.original_path = write_original(sub.id, filename, PDF)
        if deid is not None:
            doc.deidentified_path = write_deidentified(sub.id, doc.id, deid)
        if removed:
            doc.removed_at = datetime.utcnow()
        if purged:
            doc.retention_purged_at = datetime.utcnow()
        s.commit()
        return study.id, doc.id


def test_download_returns_the_original_bytes(client: TestClient):
    study_id, doc_id = _seed()
    r = client.get(f"/api/studies/{study_id}/documents/{doc_id}/download")
    assert r.status_code == 200
    assert r.content == PDF
    assert r.headers["content-type"].startswith("application/pdf")
    assert "protocol.pdf" in r.headers["content-disposition"]


def test_a_removed_document_can_still_be_downloaded(client: TestClient):
    """Removal hides it from review; it does not destroy it."""
    study_id, doc_id = _seed(removed=True)
    r = client.get(f"/api/studies/{study_id}/documents/{doc_id}/download")
    assert r.status_code == 200
    assert r.content == PDF


def test_a_purged_document_is_410_not_404(client: TestClient):
    study_id, doc_id = _seed(purged=True)
    r = client.get(f"/api/studies/{study_id}/documents/{doc_id}/download")
    assert r.status_code == 410
    assert "retention" in r.json()["detail"].lower()


def test_deidentified_variant_serves_the_scrubbed_text(client: TestClient):
    study_id, doc_id = _seed(
        deid='{"redacted_text": "Contact [REDACTED] at the clinic.",'
             ' "needs_human_review": false}'
    )
    r = client.get(
        f"/api/studies/{study_id}/documents/{doc_id}/download?variant=deidentified"
    )
    assert r.status_code == 200
    assert b"[REDACTED]" in r.content
    assert r.content != PDF
    assert r.headers["content-type"].startswith("text/plain")


def test_deidentified_variant_404s_before_deid_has_run(client: TestClient):
    study_id, doc_id = _seed()
    r = client.get(
        f"/api/studies/{study_id}/documents/{doc_id}/download?variant=deidentified"
    )
    assert r.status_code == 404


def test_a_document_from_another_study_is_404(client: TestClient):
    """The study id in the path is checked, not decorative."""
    other_study, _ = _seed()
    _, doc_id = _seed()
    r = client.get(f"/api/studies/{other_study}/documents/{doc_id}/download")
    assert r.status_code == 404


def test_download_is_audit_logged(client: TestClient):
    from db.models import AuditEvent

    study_id, doc_id = _seed()
    client.get(f"/api/studies/{study_id}/documents/{doc_id}/download")
    with SessionLocal() as s:
        rows = [e for e in s.query(AuditEvent).all()
                if e.event_type == "study.document_downloaded"]
    assert len(rows) == 1
    assert rows[0].payload["document_id"] == doc_id
    assert rows[0].payload["variant"] == "original"
