"""Schema + model tests for the v0.3 Study layer."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from db.models import Base, DocumentKind, Study, StudyStatus, Submission, SubmissionKind


def test_document_kind_has_thirteen_values() -> None:
    expected = {
        "complete_application",
        "protocol",
        "consent",
        "hipaa_auth",
        "ib_drug_label",
        "ifu_user_manual",
        "fda_510k_pma_order",
        "fda_ind_ide_letter",
        "pharmacy_manual",
        "lab_manual",
        "survey",
        "recruitment_material",
        "other",
    }
    assert {k.value for k in DocumentKind} == expected


def test_study_status_values() -> None:
    assert {s.value for s in StudyStatus} == {"draft", "active", "closed"}


def test_submission_kind_values() -> None:
    assert {s.value for s in SubmissionKind} == {
        "initial",
        "modification",
        "continuing_review",
        "rni",
    }


def _session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return Session(engine)


def test_study_persists_and_reloads() -> None:
    s = _session()
    study = Study(title="My Trial", pi_name="Dr. Smith", description="Phase II")
    s.add(study)
    s.commit()

    loaded = s.query(Study).one()
    assert loaded.title == "My Trial"
    assert loaded.pi_name == "Dr. Smith"
    assert loaded.description == "Phase II"
    assert loaded.status == "draft"
    assert isinstance(loaded.created_at, datetime)
    assert isinstance(loaded.updated_at, datetime)
    assert loaded.id  # uuid populated


def test_study_status_defaults_to_draft() -> None:
    s = _session()
    study = Study(title="t", pi_name="p")
    s.add(study)
    s.commit()
    assert s.query(Study).one().status == "draft"


def test_submission_links_to_study() -> None:
    s = _session()
    study = Study(title="t", pi_name="p")
    s.add(study)
    s.flush()
    sub = Submission(study_id=study.id, kind="initial")
    s.add(sub)
    s.commit()

    loaded_sub = s.query(Submission).one()
    assert loaded_sub.study_id == study.id
    assert loaded_sub.kind == "initial"
    assert loaded_sub.parent_submission_id is None
    assert loaded_sub.submitted_at is None
    # back-ref
    assert loaded_sub.study.id == study.id
    assert study.submissions[0].id == loaded_sub.id


def test_submission_kind_defaults_to_initial() -> None:
    s = _session()
    study = Study(title="t", pi_name="p")
    s.add(study)
    s.flush()
    sub = Submission(study_id=study.id)
    s.add(sub)
    s.commit()
    assert s.query(Submission).one().kind == "initial"
