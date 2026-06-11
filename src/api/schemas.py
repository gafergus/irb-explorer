"""Pydantic response models for the JSON API.

Kept separate from `db.models` so the wire format is decoupled from the
storage schema and we can omit sensitive fields (paths, hashes) at the
API boundary.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class JurisdictionalCheckOut(BaseModel):
    """Wire shape of one gate's LLM result + analyst decision."""

    model_config = ConfigDict(from_attributes=True)

    gate: Literal["is_research", "human_subjects", "institution_engaged"]
    result: Literal["yes", "no", "needs_review"]
    evidence_excerpt: str | None
    reasoning: str | None
    confidence: Literal["low", "medium", "high"] | None
    citation_section_id: str | None
    prompt_version: str | None
    created_at: datetime
    analyst_decision: Literal["yes", "no", "needs_review"] | None
    analyst_action: Literal["accept", "override", "needs_clarification"] | None
    analyst_reason_code: str | None
    analyst_decided_at: datetime | None


class JurisdictionalState(BaseModel):
    """Stage 2 view-model: checks in GATE_ORDER + stage/short-circuit state."""

    submission_id: str
    checks: list[JurisdictionalCheckOut]
    stage_applicability: str
    stage_entered_at: datetime | None
    stage_completed_at: datetime | None
    short_circuited: bool
    outcome_preview: str | None


#: The seven review-type pathways — pinned to
#: `triage.document_requirements.REVIEW_TYPES` by a test; never drift.
ReviewType = Literal[
    "exempt",
    "expedited_other",
    "expedited_drug",
    "expedited_device",
    "convened_other",
    "convened_drug",
    "convened_device",
]


class TriageClassificationOut(BaseModel):
    """Wire shape of the LLM-proposed triage classification + analyst decision."""

    model_config = ConfigDict(from_attributes=True)

    proposed_review_type: ReviewType
    subpart_b: bool | None
    subpart_c: bool | None
    subpart_d: bool | None
    evidence_excerpt: str | None
    reasoning: str | None
    confidence: Literal["low", "medium", "high"] | None
    prompt_version: str | None
    created_at: datetime
    analyst_review_type: ReviewType | None
    analyst_action: Literal["accept", "modify"] | None
    analyst_reason_code: str | None
    analyst_decided_at: datetime | None


class RequirementsGapsOut(BaseModel):
    """Wire shape of the document-requirements gap report (Y/M/N partition)."""

    review_type: ReviewType
    missing_required: list[str]
    missing_conditional: list[str]
    satisfied: list[str]
    not_applicable: list[str]


class TriageState(BaseModel):
    """Stage 3 view-model: classification + requirements gaps + stage state.

    `requirements` is computed against the analyst-decided review type when
    one exists, else the LLM-proposed type; it is null until a
    classification exists.
    """

    submission_id: str
    classification: TriageClassificationOut | None
    requirements: RequirementsGapsOut | None
    stage_applicability: str
    stage_entered_at: datetime | None
    stage_completed_at: datetime | None
    confirmed: bool


class StageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    stage_name: str
    applicability: str
    reason_text: str | None = None
    entered_at: datetime | None = None
    completed_at: datetime | None = None


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    kind: str
    filename: str
    parse_status: str
    parse_error: str | None = None
    deid_status: str
    deid_error: str | None = None
    presidio_span_count: int | None = None
    llm_added_span_count: int | None = None
    created_at: datetime


class SubmissionDetail(BaseModel):
    """Full state for the SubmissionPage."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    status: str
    current_stage: str | None = None
    created_at: datetime
    documents: list[DocumentOut] = []
    stages: list[StageOut] = []
    corpus_version: str | None = None
    # Always populated by the endpoint (empty checks pre-run); optional so
    # the model stays constructible from bare attributes elsewhere.
    jurisdictional: JurisdictionalState | None = None
    # Same pattern as jurisdictional: always populated by the endpoint
    # (classification null pre-run).
    triage: TriageState | None = None


class StudyCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=255)
    pi_name: str = Field(..., min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=2000)


class StudyCreated(BaseModel):
    id: str
    title: str
    pi_name: str
    description: str | None
    status: str
    created_at: datetime
    updated_at: datetime
    initial_submission_id: str

    model_config = ConfigDict(from_attributes=True)


class StudyClosed(BaseModel):
    """Response for POST /api/studies/{id}/close — closure starts the
    OHRP retention clock (`closed_at` anchors the sweeper windows)."""

    id: str
    status: str
    closed_at: datetime

    model_config = ConfigDict(from_attributes=True)


class StudyPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    pi_name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=2000)


class StudySummary(BaseModel):
    id: str
    title: str
    pi_name: str
    status: str
    document_count: int
    current_stage: str | None
    created_at: datetime
    updated_at: datetime


class SubmissionOut(BaseModel):
    id: str
    kind: str
    status: str
    submitted_at: datetime | None
    triage_classification: str | None
    corpus_version: str | None
    created_at: datetime
    documents: list[DocumentOut]
    stages: list[StageOut]

    model_config = ConfigDict(from_attributes=True)


class StudyDetail(BaseModel):
    id: str
    title: str
    pi_name: str
    description: str | None
    status: str
    created_at: datetime
    updated_at: datetime
    submissions: list[SubmissionOut]

    model_config = ConfigDict(from_attributes=True)
