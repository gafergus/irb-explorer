"""Pydantic response models for the JSON API.

Kept separate from `db.models` so the wire format is decoupled from the
storage schema and we can omit sensitive fields (paths, hashes) at the
API boundary.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from style.api import LintFlagOut


class JurisdictionalCheckOut(BaseModel):
    """Wire shape of one gate's LLM result + analyst decision."""

    model_config = ConfigDict(from_attributes=True)

    #: Row id. The address a steer is filed against — `ReviewCheckOut` has
    #: carried one since R5; this omission is why the gate cards could not
    #: mount a feedback control at all.
    id: str
    #: The call behind this answer, so the analyst can inspect what the model
    #: was given — the same disclosure the Stage 4 check cards offer.
    llm_call_id: str | None = None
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
    #: True while a worker is actually running the gates. In-process state —
    #: see run_progress.py; a restart correctly reports "not running".
    running: bool = False
    #: The gate being evaluated right now, e.g. "is_research".
    current_step: str | None = None
    #: Gates that have produced a row / gates this run expects. From the
    #: database, so the count survives a restart and cannot drift.
    gates_done: int = 0
    gates_expected: int = 0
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


class ReviewCheckOut(BaseModel):
    """Wire shape of one LLM-backed Stage 4 review check (.111 / eligibility).

    ``outcome`` is the per-check :class:`ReviewOutcome` vocabulary. The
    deterministic ``required_docs`` check is NOT serialized here — it carries a
    different outcome vocabulary and is split out into
    :class:`RequiredDocsOut`. See the DUAL VOCABULARY note on
    ``ReviewCheck.outcome`` in db/models.py.
    """

    model_config = ConfigDict(from_attributes=True)

    # Exposed so element-level feedback can address this row. An internal
    # UUID, the same class as the finding id already on the wire.
    id: str
    check_id: str
    outcome: Literal["pass", "fail_major", "fail_minor", "not_applicable"]
    evidence_excerpt: str | None
    reasoning: str | None
    confidence: Literal["low", "medium", "high"] | None
    citation_section_id: str | None
    prompt_version: str | None
    # Exposed so an analyst can open the "what was this check given?"
    # view. Null for the deterministic required_docs row, which made no
    # LLM call.
    llm_call_id: str | None
    created_at: datetime


class RequiredDocsOut(BaseModel):
    """Wire shape of the deterministic ``required_docs`` check.

    Distinct from :class:`ReviewCheckOut` because its outcome vocabulary
    (complete | missing_required | missing_conditional) is NOT the per-check
    pass/fail enum — the DUAL VOCABULARY split (Task-5 contract). Built from
    the ``required_docs`` ReviewCheck row's attributes (from_attributes).
    """

    model_config = ConfigDict(from_attributes=True)

    outcome: Literal["complete", "missing_required", "missing_conditional"]
    reasoning: str | None


class FindingOut(BaseModel):
    """Wire shape of one Stage 4 finding + analyst disposition.

    ``finding_text`` is product content (the LLM's deficiency description) —
    permitted in the API response; it never enters the cross-institutional
    signal stream.
    """

    model_config = ConfigDict(from_attributes=True)

    id: str
    check_id: str
    severity: Literal["major", "minor"]
    status: Literal[
        "pending", "accepted", "modified", "rejected", "needs_pi_clarification"
    ]
    finding_text: str
    modified_text: str | None
    #: What the analyst is asking the investigator, when the disposition is
    #: `needs_pi_clarification`. Required for that action, so a finding can
    #: never sit waiting on a question nobody wrote down.
    clarification_request: str | None = None
    evidence_excerpt: str | None
    citation_section_id: str | None
    analyst_reason_code: str | None
    analyst_decided_at: datetime | None
    created_at: datetime

    # House-voice lint over the text the analyst actually reads: the analyst's
    # own replacement when one exists, otherwise the model's. Computed on read
    # (see style/api.py) — advisory, never blocking, never stored.
    # `evidence_excerpt` is deliberately NOT linted: it is a verbatim quote from
    # the submission, and the PI's words are not ours to correct.
    lint_flags: list[LintFlagOut] = Field(default_factory=list)


class ReviewCompletionOut(BaseModel):
    """Wire shape mirroring the ``review.decisions.ReviewCompletion`` dataclass.

    ``checks_missing`` > 0 means some expected checks produced no row (a
    partial/failed run); the review is not complete and the frontend should
    surface "N checks did not run — re-run required".
    """

    complete: bool
    total_checks: int
    checks_expected: int
    checks_missing: int
    findings_total: int
    findings_pending: int
    findings_terminal: int


class ReviewState(BaseModel):
    """Stage 4 view-model: LLM checks (ROUTING order) + required_docs split
    out + findings + stage state + completion snapshot.

    ``checks`` excludes the ``required_docs`` row (that lands in
    ``required_docs``, null until the run produces it). ``review_type`` is the
    confirmed triage classification, null until triage is confirmed.
    """

    submission_id: str
    review_type: str | None
    #: True while a worker is actually running this review.
    #:
    #: In-process state, deliberately — a row count cannot tell a live run
    #: from one that died halfway, and only the process doing the work knows.
    #: Lost on restart, which reads as "not running": the truthful answer for
    #: work that is no longer happening.
    running: bool = False
    #: The check being evaluated right now, e.g. "informed_consent".
    current_step: str | None = None
    #: How many of the expected checks have produced a row. Derived from the
    #: database, so it survives a restart and cannot drift from reality.
    checks_done: int = 0
    checks_expected: int = 0
    checks: list[ReviewCheckOut]
    required_docs: RequiredDocsOut | None
    findings: list[FindingOut]
    stage_applicability: str
    stage_entered_at: datetime | None
    stage_completed_at: datetime | None
    completion: ReviewCompletionOut


class StageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    stage_name: str
    applicability: str
    reason_text: str | None = None
    entered_at: datetime | None = None
    completed_at: datetime | None = None


class ClarificationLetterOut(BaseModel):
    """A drafted or issued PI clarification letter.

    `confirmed_at` null means draft. Nothing exports a draft.
    """

    id: str
    submission_id: str
    template_id: str
    rendered_markdown: str
    finding_ids: list[str]
    confirmed_at: datetime | None
    created_at: datetime


class ClarificationLetterState(BaseModel):
    """What the Stage 4 panel needs to offer the letter, or explain why not."""

    submission_id: str
    #: Findings currently awaiting a PI answer. Zero means there is nothing
    #: to ask, and the draft action says so rather than producing an empty
    #: letter.
    open_question_count: int
    letter: ClarificationLetterOut | None


class DocumentRemoveIn(BaseModel):
    """Why a document is being taken off the study.

    Optional, but asked for: an admin deciding whether to restore a removed
    document is otherwise reading a timestamp and guessing.
    """

    reason: str | None = None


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
    # Same pattern: always populated by the endpoint (checks empty pre-run).
    review: ReviewState | None = None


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
    #: The institution's own identifier (migration 0037). Editable on an open
    #: study at any status, unlike the fields above — see `patch_study`. An
    #: empty string clears it; absent leaves it alone.
    protocol_number: str | None = Field(default=None, max_length=64)


class StudySummary(BaseModel):
    id: str
    title: str
    pi_name: str
    protocol_number: str | None = None
    status: str
    document_count: int
    current_stage: str | None
    created_at: datetime
    updated_at: datetime
    #: Set when the study is archived (hidden from the list). Distinct from
    #: `closed_at`, which is the regulatory retention anchor — see
    #: db.models.Study.archived_at.
    archived_at: datetime | None = None


class SubmissionOut(BaseModel):
    id: str
    kind: str
    status: str
    submitted_at: datetime | None
    triage_classification: str | None
    corpus_version: str | None
    created_at: datetime
    #: Who is working this submission — the attribution snapshot, so it still
    #: names a person after the account is gone. Written only by
    #: `review/assignment.py`; read here for the study header.
    assignee_id: str | None = None
    assignee_name: str | None = None
    assigned_at: datetime | None = None
    documents: list[DocumentOut]
    stages: list[StageOut]

    model_config = ConfigDict(from_attributes=True)


class StudyDetail(BaseModel):
    id: str
    title: str
    pi_name: str
    protocol_number: str | None = None
    description: str | None
    status: str
    created_at: datetime
    updated_at: datetime
    submissions: list[SubmissionOut]

    model_config = ConfigDict(from_attributes=True)
