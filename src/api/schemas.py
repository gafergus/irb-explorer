"""Pydantic response models for the JSON API.

Kept separate from `db.models` so the wire format is decoupled from the
storage schema and we can omit sensitive fields (paths, hashes) at the
API boundary.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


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


class SubmissionSummary(BaseModel):
    """Minimal summary for the dashboard list."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    status: str
    current_stage: str | None = None
    created_at: datetime
    document_count: int = 0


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


class SubmissionCreated(BaseModel):
    id: str
    status: str
    current_stage: str | None = None
    created_at: datetime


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
