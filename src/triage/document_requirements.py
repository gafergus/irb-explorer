"""Loader + gap evaluator for corpus/document_requirements.yaml.

The matrix is SME-owned content (same governance as
corpus/check_to_section.yaml). `evaluate_requirements` is the product
gap-computation consumed by the Stage 3 triage API (R4) and, in R5, the
Stage 4 required-documents check. The SME-reviewable eval harness in
`evals/document_requirements/` delegates to the same function so the two
can never drift.
"""
from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict

Requirement = Literal["Y", "M", "N"]

REVIEW_TYPES: tuple[str, ...] = (
    "exempt",
    "expedited_other",
    "expedited_drug",
    "expedited_device",
    "convened_other",
    "convened_drug",
    "convened_device",
)

DOCUMENT_KINDS: tuple[str, ...] = (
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
)

from resources import resource_root

_REPO_ROOT = resource_root()
_YAML_PATH = _REPO_ROOT / "corpus" / "document_requirements.yaml"


def load_requirements() -> dict[str, dict[str, Requirement]]:
    if not _YAML_PATH.exists():
        raise FileNotFoundError(
            f"document requirements file not found at {_YAML_PATH}"
        )
    with _YAML_PATH.open() as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict):
        raise ValueError(
            f"expected mapping at top level of {_YAML_PATH}, got {type(data).__name__}"
        )
    return data


class RequirementsGaps(BaseModel):
    """Document-requirements gap report for one review type.

    Partition of `DOCUMENT_KINDS` against the SME-owned matrix:
    - missing_required: matrix value Y, not attached (severity major)
    - missing_conditional: matrix value M, not attached (severity minor)
    - satisfied: attached with matrix value Y or M
    - not_applicable: matrix value N (always listed — informational)
    """

    model_config = ConfigDict(extra="forbid")

    review_type: str
    missing_required: list[str]
    missing_conditional: list[str]
    satisfied: list[str]
    not_applicable: list[str]


def evaluate_requirements(
    review_type: str, attached_kinds: list[str]
) -> RequirementsGaps:
    """Compute the document-requirements gaps for one review type.

    `attached_kinds` is the list of `documents.kind` values attached to the
    submission; the catch-all kind ``"other"`` is tolerated and ignored
    (it has no row in the matrix). An unknown `review_type` or any unknown
    document kind raises ``ValueError``.
    """
    if review_type not in REVIEW_TYPES:
        raise ValueError(
            f"unknown review_type {review_type!r}; "
            f"expected one of {REVIEW_TYPES}"
        )
    unknown_kinds = set(attached_kinds) - set(DOCUMENT_KINDS) - {"other"}
    if unknown_kinds:
        raise ValueError(f"unknown document kinds: {sorted(unknown_kinds)}")

    matrix = load_requirements()[review_type]
    attached_set = set(attached_kinds)

    missing_required: list[str] = []
    missing_conditional: list[str] = []
    satisfied: list[str] = []
    not_applicable: list[str] = []

    for kind in DOCUMENT_KINDS:
        requirement = matrix[kind]
        present = kind in attached_set
        if requirement == "Y":
            (satisfied if present else missing_required).append(kind)
        elif requirement == "M":
            (satisfied if present else missing_conditional).append(kind)
        else:  # N
            not_applicable.append(kind)

    return RequirementsGaps(
        review_type=review_type,
        missing_required=missing_required,
        missing_conditional=missing_conditional,
        satisfied=satisfied,
        not_applicable=not_applicable,
    )
