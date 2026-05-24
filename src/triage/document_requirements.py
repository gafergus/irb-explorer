"""Loader for corpus/document_requirements.yaml.

The matrix is SME-owned content (same governance as
corpus/check_to_section.yaml). Stage 4 will consume this in R5.
"""
from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml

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

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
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
