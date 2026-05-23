"""Schema + model tests for the v0.3 Study layer."""
from __future__ import annotations

import pytest

from db.models import DocumentKind, StudyStatus, SubmissionKind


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
