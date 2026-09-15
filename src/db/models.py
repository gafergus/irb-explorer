"""ORM models.

**Attribution is a snapshot, not a join.** A column that names WHO did
something -- ``Finding.analyst_user_id``, ``Determination.decided_by``,
``KBDocument.uploaded_by``, ``AuditEvent.user_id_fk`` and their siblings --
stores the acting ``users.id`` AND, beside it in a ``*_name`` column, the
display name that id resolved to at the moment of the action (migration
0031; written via ``attribution.py``). Those id columns carry NO
foreign key: an FK is a standing claim that the referenced row still exists,
and every way of satisfying one when a user is deleted (block, cascade, set
null) destroys either the delete or the record of what that person did. The
snapshot is the record; a join to ``users`` is a convenience that may return
nothing.

The four FKs to ``users.id`` that remain are not attribution -- they ARE the
account: ``user_sessions``, ``user_module_roles.user_id``,
``system_admins.user_id`` and ``super_admin_grants.user_id`` each say "this
person currently has this access", and access must not outlive the person.
Deleting a user deletes those rows (see ``desktop/main.py::_reset_admin``).
"""

from datetime import datetime
from enum import StrEnum
from uuid import uuid4

import sqlalchemy as sa
from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

# `audit.scope` deliberately imports nothing from `src/` (see its docstring),
# so this direction is safe and there is one spelling of "install" in the
# codebase rather than a literal here and a constant there.
from audit.scope import INSTALL_SCOPE


class Base(DeclarativeBase):
    pass


def _uuid() -> str:
    return str(uuid4())


class DocumentKind(StrEnum):
    COMPLETE_APPLICATION = "complete_application"
    PROTOCOL = "protocol"
    CONSENT = "consent"
    HIPAA_AUTH = "hipaa_auth"
    IB_DRUG_LABEL = "ib_drug_label"
    IFU_USER_MANUAL = "ifu_user_manual"
    FDA_510K_PMA_ORDER = "fda_510k_pma_order"
    FDA_IND_IDE_LETTER = "fda_ind_ide_letter"
    PHARMACY_MANUAL = "pharmacy_manual"
    LAB_MANUAL = "lab_manual"
    SURVEY = "survey"
    RECRUITMENT_MATERIAL = "recruitment_material"
    OTHER = "other"


class StudyStatus(StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    CLOSED = "closed"


class SubmissionKind(StrEnum):
    INITIAL = "initial"
    MODIFICATION = "modification"
    CONTINUING_REVIEW = "continuing_review"
    RNI = "rni"


class ParseStatus(StrEnum):
    PENDING = "pending"
    PARSING = "parsing"
    DONE = "done"
    FAILED = "failed"


class DeidStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    NEEDS_HUMAN_REVIEW = "needs_human_review"
    FAILED = "failed"


class SubmissionStatus(StrEnum):
    UPLOADED = "uploaded"
    PARSING = "parsing"
    PARSED = "parsed"
    DEIDENTIFYING = "deidentifying"
    DEIDENTIFIED = "deidentified"
    FAILED = "failed"


class LLMCallStatus(StrEnum):
    OK = "ok"
    PARSE_ERROR = "parse_error"
    API_ERROR = "api_error"


class CacheStatus(StrEnum):
    """How an LLM call was answered (migration 0033).

    `HIT` means no provider request was made and no tokens were spent, so a
    reader totalling cost must not count it. `BYPASS` means an answer already
    existed for this exact input and a person deliberately asked for a fresh
    one -- the only thing that can move a recorded answer, and it is audited.
    """

    MISS = "miss"
    HIT = "hit"
    BYPASS = "bypass"


class UserRole(StrEnum):
    """Legacy column, retained only so migration 0028 can read it.

    Live authorization is `user_module_roles` (see `auth/roles.py`). `reviewer`
    was retired 2026-09-03 -- the reversal and its consequence are recorded in
    `tests/auth/test_reviewer_role_retired.py`.
    """

    USER = "user"
    ADMIN = "admin"


class ElementType(StrEnum):
    """Every surface an analyst can attach feedback to.

    Steer-and-rerun is available only where a ``(prompt_id, prompt_version,
    llm_call_id)`` triple exists — the four genuinely AI-produced surfaces
    (jurisdictional check, triage classification, review check, finding).
    ``DETERMINATION`` is a deterministic suggestion, ``STIPULATION`` is
    analyst-authored, and ``LETTER_SECTION`` is a Jinja render; those are
    capture-only. You cannot re-run a template with a steer, and a button that
    pretends otherwise lies.

    Defined here rather than in ``telemetry.models`` on purpose: the
    auto-discovery test there collects only ``BaseModel`` subclasses whose
    ``__module__`` is ``telemetry.models``, so importing this StrEnum into a
    signal event is safe and the structural walker admits it as a leaf.
    """

    JURISDICTIONAL_CHECK = "jurisdictional_check"
    TRIAGE_CLASSIFICATION = "triage_classification"
    REVIEW_CHECK = "review_check"
    FINDING = "finding"
    DETERMINATION = "determination"
    STIPULATION = "stipulation"
    LETTER_SECTION = "letter_section"


#: The subset of ``ElementType`` that can actually be steered and re-run today.
#:
#: Implemented, not merely meaningful. The UI reads this (via
#: ``feedback.registry``) to decide whether to offer the steer control at all,
#: so a type listed here without an adapter in
#: ``feedback.service._STEER_ADAPTERS`` gives the analyst a checkbox that
#: errors — which is how ``triage_classification`` and ``finding`` behaved
#: until 2026-08-16. A steer on a triage classification would be meaningful
#: and is not built; it belongs here on the day it is.
RERUNNABLE_ELEMENT_TYPES: frozenset[ElementType] = frozenset(
    {
        ElementType.JURISDICTIONAL_CHECK,
        ElementType.REVIEW_CHECK,
    }
)


class InputMode(StrEnum):
    """How the analyst entered feedback text.

    Recorded so the signal stream can report dictation uptake without carrying
    any of what was said. ``DICTATED_EDITED`` means the transcript was changed
    before submission — the analyst owns the final words either way.
    """

    TYPED = "typed"
    DICTATED = "dictated"
    DICTATED_EDITED = "dictated_edited"


class StageName(StrEnum):
    """The five stages of IRB Review.

    Five, not six, since 2026-09-14 (SME round two, decision D2). Stage 6
    (post-approval) was an enum value and a stage row with no package and no
    routes; a PI's response to a determination letter is reviewed inside
    Stage 5, which owns the contingent revision loop. The retired stage's
    rows still exist in ``submission_stages`` as history — set
    ``not_applicable`` by migration 0039, never deleted — and are simply not
    in ``STAGE_ORDER``, so no reader lists them. ``tests/test_five_stages.py``
    keeps the old name out of ``src/`` and ``frontend/src/``.
    """

    INTAKE = "intake"
    JURISDICTIONAL = "jurisdictional"
    TRIAGE = "triage"
    REVIEW = "review"
    DETERMINATION = "determination"


class StageApplicability(StrEnum):
    PENDING = "pending"
    APPLICABLE = "applicable"
    NOT_APPLICABLE = "not_applicable"
    SKIPPED = "skipped"


STAGE_ORDER: tuple[StageName, ...] = (
    StageName.INTAKE,
    StageName.JURISDICTIONAL,
    StageName.TRIAGE,
    StageName.REVIEW,
    StageName.DETERMINATION,
)


class Study(Base):
    __tablename__ = "studies"
    # Composite index for the retention sweeper: (status, closed_at) avoids
    # a full table scan when filtering closed studies past a cutoff date.
    __table_args__ = (
        Index("ix_studies_status_closed_at", "status", "closed_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    pi_name: Mapped[str] = mapped_column(String(255), nullable=False)
    #: The institution's own identifier — what IRB staff call the study and
    #: what the letters carry. Nullable: existing rows have none and nothing
    #: can invent one. Migration 0037.
    protocol_number: Mapped[str | None] = mapped_column(
        String(64), nullable=True, index=True
    )
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(16), default=StudyStatus.DRAFT, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    #: Archived = hidden from the studies list, and nothing else.
    #:
    #: DELIBERATELY NOT `closed_at`, and the distinction matters. Closing a
    #: study is a REGULATORY act: it anchors the retention clock (SME ask G4 —
    #: "retain 3 years after the study closes", 45 CFR 46.115(b)), after which
    #: the sweeper begins tombstoning documents. Archiving is housekeeping —
    #: an analyst tidying a long list. If the two shared a column, tidying up
    #: would silently start deleting evidence three years later.
    #:
    #: So archiving touches no stage, no determination, no retention clock. It
    #: is reversible with one click and leaves the record exactly as it was.
    archived_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    submissions: Mapped[list["Submission"]] = relationship(
        back_populates="study", cascade="all, delete-orphan"
    )


class Submission(Base):
    __tablename__ = "submissions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    study_id: Mapped[str] = mapped_column(
        ForeignKey("studies.id"), index=True, nullable=False
    )
    kind: Mapped[str] = mapped_column(
        String(24), default=SubmissionKind.INITIAL, nullable=False
    )
    parent_submission_id: Mapped[str | None] = mapped_column(
        ForeignKey("submissions.id"), nullable=True, index=True
    )
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    #: The assignee. These three columns are WHO is working this submission;
    #: `review/assignment.py` is their only writer (the same single-writer
    #: discipline `grant_module_role` has over `user_module_roles`), and a
    #: structural test holds that. `analyst_id` is the legacy string slot and
    #: mirrors `analyst_user_id_fk`; the `_fk` suffix is historical — there is
    #: no foreign key, see the module docstring.
    analyst_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    analyst_user_id_fk: Mapped[str | None] = mapped_column(String(36), nullable=True)
    #: Attribution snapshot for the id above — see the module docstring.
    analyst_user_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    #: When the assignment above was made (migration 0037). Null when
    #: unassigned; "how long has Dana had this" is unanswerable without it.
    assigned_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default=SubmissionStatus.UPLOADED)
    # Denormalized mirror of TriageClassification.analyst_review_type;
    # decide_triage() is the sole writer (set together with triage_confirmed_at,
    # which is the single immutability marker for a confirmed triage).
    triage_classification: Mapped[str | None] = mapped_column(String(32), nullable=True)
    triage_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    corpus_version: Mapped[str | None] = mapped_column(String(32), nullable=True)

    study: Mapped["Study"] = relationship(back_populates="submissions")
    documents: Mapped[list["Document"]] = relationship(
        back_populates="submission", cascade="all, delete-orphan"
    )


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    submission_id: Mapped[str] = mapped_column(ForeignKey("submissions.id"), index=True)
    kind: Mapped[str] = mapped_column(String(32))
    filename: Mapped[str] = mapped_column(String(255))
    original_path: Mapped[str] = mapped_column(Text)
    parsed_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    parse_status: Mapped[str] = mapped_column(String(16), default=ParseStatus.PENDING)
    parse_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    deidentified_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    deid_status: Mapped[str] = mapped_column(String(24), default=DeidStatus.PENDING)
    deid_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    presidio_span_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    llm_added_span_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    retention_purged_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )
    #: Set when an analyst removes the document from the study.
    #:
    #: Soft, not destructive. A document that was in front of the model when a
    #: finding was made is part of why that finding says what it says, so the
    #: bytes and the row both stay and an admin can restore them. What removal
    #: changes is what the product *reads*: a removed document is out of the
    #: submission text, out of the required-docs check, and out of the analyst
    #: view. It is not out of the retention sweeper — retention is about how
    #: long data is kept, not about who can see it.
    removed_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True, index=True
    )
    removed_by_user_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True
    )
    #: Attribution snapshot for the id above — see the module docstring.
    removed_by_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    removed_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: Set when the document arrived as part of a PI response to a contingent
    #: determination (migration 0039). It is a document of the submission
    #: like any other — parsed, de-identified, readable by the same rule —
    #: and this says which revision brought it. Plain column, no FK.
    revision_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True, index=True
    )

    submission: Mapped["Submission"] = relationship(back_populates="documents")


class LLMCall(Base):
    __tablename__ = "llm_calls"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    submission_id: Mapped[str | None] = mapped_column(
        ForeignKey("submissions.id"), nullable=True, index=True
    )
    timestamp: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    prompt_id: Mapped[str] = mapped_column(String(64))
    prompt_version: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(64))
    provider: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    input_hash: Mapped[str] = mapped_column(String(64), index=True)
    output_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sections_referenced: Mapped[list | None] = mapped_column(JSON, nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default=LLMCallStatus.OK)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    retention_purged_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )

    # --- per-call context provenance (migration 0019) ---
    # What else was in the prompt besides the pinned sections above. The full
    # text of each is already in the input blob; these columns exist so a
    # reviewer can correlate without reading blobs, and so purging the blob
    # does not destroy the linkage. NULL means "did not exist at call time".
    kb_chunks_referenced: Mapped[list | None] = mapped_column(JSON, nullable=True)
    steer_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    steer_round: Mapped[int | None] = mapped_column(Integer, nullable=True)
    example_set_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    example_set_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    house_style_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    #: Why this call got the institutional context it got (migration 0034) --
    #: a `kb.retrieve.RetrievalOutcome`. NULL means the call predates the
    #: column, which is not the same as `disabled` and must not be read as it.
    kb_retrieval_outcome: Mapped[str | None] = mapped_column(String(16), nullable=True)

    # --- determinism (migration 0033) ---
    # Whether a model was actually asked. A `hit` spent nothing and reached no
    # provider; a `bypass` overrode a recorded answer on purpose.
    cache_status: Mapped[str] = mapped_column(
        String(8), nullable=False, default=CacheStatus.MISS, server_default="miss"
    )
    #: The model was cut off and asked again with a larger budget
    #: (migration 0035). Visible so a badly tuned budget shows as something
    #: other than a slightly larger bill.
    max_tokens_escalated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=sa.false()
    )
    #: The call reused, or on a bypass the one overridden. Deliberately not a
    #: ForeignKey -- retention purges these rows, and an FK is a standing claim
    #: that the referenced row still exists.
    cache_source_call_id: Mapped[str | None] = mapped_column(String(36), nullable=True)


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    timestamp: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    user_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_id_fk: Mapped[str | None] = mapped_column(String(36), nullable=True)
    #: Attribution snapshot for the id above — see the module docstring.
    user_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    submission_id: Mapped[str | None] = mapped_column(
        ForeignKey("submissions.id"), nullable=True, index=True
    )
    event_type: Mapped[str] = mapped_column(String(64), index=True)
    payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    # --- module scope (migration 0030) ---
    # Which module's records this row belongs to — a `Module` value, or the
    # literal `install` for rows no module owns. A string rather than an FK or
    # an enum: `install` is not a module and has no row to point at, and the
    # set has to be able to grow with the modules without a migration per
    # module. Assigned at the one chokepoint that writes rows
    # (audit/log.py::record_event) from the event-type prefix; see
    # audit/scope.py for the table and why the fallback is `install`.
    #
    # NOT part of the hash chain. `compute_row_hash` does not read it, which
    # is what let 0030 add it without invalidating every row written before
    # it — pinned by tests/audit/test_scope_column.py.
    scope: Mapped[str] = mapped_column(
        String(32), nullable=False, default=INSTALL_SCOPE, index=True
    )

    # --- tamper-evidence chain (migration 0018) ---
    # seq gives the chain its total order; row_hash chains to prev_hash.
    # Nullable only so the migration can add them before backfilling.
    seq: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True, unique=True)
    prev_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    row_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)


class AuditChainHead(Base):
    """Singleton (id=1) tail pointer for the audit hash chain.

    Exists to SERIALIZE writers, not merely to cache the tail: every
    record_event contends on this one row, and that contention is what gives
    the chain a total order. See src/audit/chain.py.
    """

    __tablename__ = "audit_chain_head"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    head_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class SubmissionStage(Base):
    """Per-stage applicability record for a submission.

    Drives the flexibility/conditional-flow model (design.md §5.13). Every
    submission has exactly one row per stage in `STAGE_ORDER`. Short-circuit
    decisions auto-flip downstream stages to `not_applicable` and link the
    triggering audit event for traceability; analyst overrides reverse the
    auto-decision and create a fresh `audit_events` row.
    """

    __tablename__ = "submission_stages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    submission_id: Mapped[str] = mapped_column(
        ForeignKey("submissions.id"), index=True, nullable=False
    )
    stage_name: Mapped[str] = mapped_column(String(24), nullable=False)
    applicability: Mapped[str] = mapped_column(
        String(24), default=StageApplicability.PENDING, nullable=False
    )
    reason_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    entered_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    short_circuit_source_event_id: Mapped[str | None] = mapped_column(
        ForeignKey("audit_events.id"), nullable=True
    )


class GateName(StrEnum):
    IS_RESEARCH = "is_research"
    HUMAN_SUBJECTS = "human_subjects"
    INSTITUTION_ENGAGED = "institution_engaged"


class GateResult(StrEnum):
    YES = "yes"
    NO = "no"
    NEEDS_REVIEW = "needs_review"


class AnalystAction(StrEnum):
    """Purposeful subset of the catalog's ``disposition_actions``.

    ``modify`` and ``reject`` belong to Stage 4 finding disposition, not to
    ternary gate decisions (yes / no / needs_review).  Gate decisions only
    admit accept, override, and needs_clarification.
    """

    ACCEPT = "accept"
    OVERRIDE = "override"
    NEEDS_CLARIFICATION = "needs_clarification"


class JurisdictionalCheck(Base):
    """Per-gate LLM result + analyst decision for Stage 2 jurisdictional checks.

    One row per gate per submission. The LLM populates `result`, `evidence_excerpt`,
    `reasoning`, `confidence`, and `citation_section_id`; the analyst's HITL
    decision is recorded in the `analyst_*` fields. Until an analyst acts, all
    analyst fields are null — see design.md §3.3 constraint 3.
    """

    __tablename__ = "jurisdictional_checks"
    __table_args__ = (
        UniqueConstraint(
            "submission_id",
            "gate",
            name="uq_jurisdictional_checks_submission_gate",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    submission_id: Mapped[str] = mapped_column(
        ForeignKey("submissions.id"), index=True, nullable=False
    )
    gate: Mapped[str] = mapped_column(
        String(24), nullable=False
    )  # is_research | human_subjects | institution_engaged
    result: Mapped[str] = mapped_column(
        String(16), nullable=False
    )  # yes | no | needs_review
    evidence_excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)
    reasoning: Mapped[str | None] = mapped_column(Text, nullable=True)
    confidence: Mapped[str | None] = mapped_column(
        String(8), nullable=True
    )  # low | medium | high
    citation_section_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    llm_call_id: Mapped[str | None] = mapped_column(
        ForeignKey("llm_calls.id"), nullable=True
    )
    prompt_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    # Analyst HITL decision — null until analyst acts
    analyst_decision: Mapped[str | None] = mapped_column(
        String(16), nullable=True
    )  # analyst's final yes | no | needs_review
    analyst_action: Mapped[str | None] = mapped_column(
        String(24), nullable=True
    )  # accept | override | needs_clarification
    analyst_reason_code: Mapped[str | None] = mapped_column(
        String(32), nullable=True
    )
    analyst_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    #: Attribution snapshot for the id above — see the module docstring.
    analyst_user_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    analyst_decided_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )


class TriageAction(StrEnum):
    """Purposeful subset of the catalog's ``disposition_actions``.

    ``override`` and ``needs_clarification`` are gate-decision semantics that
    belong to Stage 2 jurisdictional checks, not to a mandatory triage
    classification. ``reject`` does not apply because every submission must
    receive *some* classification. Only ``accept`` and ``modify`` are
    meaningful analyst actions on a proposed triage outcome.
    """

    ACCEPT = "accept"
    MODIFY = "modify"


class TriageClassification(Base):
    """LLM-proposed review-type classification + analyst HITL decision for Stage 3.

    Exactly one row per submission (enforced by unique constraint). The LLM
    populates ``proposed_review_type``, ``subpart_b/c/d``, ``evidence_excerpt``,
    ``reasoning``, ``confidence``, ``llm_call_id``, and ``prompt_version``;
    the analyst's HITL decision lands in the ``analyst_*`` fields. Until an
    analyst acts, all analyst fields are null — see design.md §3.3 constraint 3.
    """

    __tablename__ = "triage_classifications"
    __table_args__ = (
        UniqueConstraint(
            "submission_id",
            name="uq_triage_classifications_submission",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    submission_id: Mapped[str] = mapped_column(
        ForeignKey("submissions.id"), index=True, nullable=False
    )
    proposed_review_type: Mapped[str] = mapped_column(String(32), nullable=False)
    subpart_b: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    subpart_c: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    subpart_d: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    evidence_excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)
    reasoning: Mapped[str | None] = mapped_column(Text, nullable=True)
    confidence: Mapped[str | None] = mapped_column(
        String(8), nullable=True
    )  # low | medium | high
    llm_call_id: Mapped[str | None] = mapped_column(
        ForeignKey("llm_calls.id"), nullable=True
    )
    prompt_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    # Analyst HITL decision — null until analyst acts
    analyst_review_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    analyst_action: Mapped[str | None] = mapped_column(
        String(24), nullable=True
    )  # accept | modify
    analyst_reason_code: Mapped[str | None] = mapped_column(
        String(32), nullable=True
    )
    analyst_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    #: Attribution snapshot for the id above — see the module docstring.
    analyst_user_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    analyst_decided_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )


class ReviewOutcome(StrEnum):
    """Per-check outcome codes for Stage 4 review checks.

    Mirrors the ``review.check.*`` ``outcome_codes`` in
    ``corpus/suggestion_catalog.yaml`` (the SME-resolved 2-tier severity
    rubric: major / minor only).
    """

    PASS = "pass"
    FAIL_MAJOR = "fail_major"
    FAIL_MINOR = "fail_minor"
    NOT_APPLICABLE = "not_applicable"


class ReviewCheck(Base):
    """Per-check LLM (or deterministic) result for Stage 4 review checks.

    One row per (submission, check) pair (enforced by unique constraint). The
    LLM populates ``outcome``, ``evidence_excerpt``, ``reasoning``,
    ``confidence``, ``citation_section_id``, ``llm_call_id``, and
    ``prompt_version``. The deterministic ``required_docs`` check writes a row
    with ``llm_call_id`` null. A failing check (``fail_major`` / ``fail_minor``)
    spawns one or more :class:`Finding` rows.
    """

    __tablename__ = "review_checks"
    __table_args__ = (
        # One row per (submission, check) for Stage 4 ...
        Index(
            "uq_review_checks_original_check",
            "submission_id",
            "check_id",
            unique=True,
            sqlite_where=text("revision_id IS NULL"),
            postgresql_where=text("revision_id IS NULL"),
        ),
        # ... and one per (revision, check) for each re-review of a PI
        # response. NULL revision_ids never collide in either database, so
        # this index says nothing about the Stage 4 rows. Migration 0039.
        Index(
            "uq_review_checks_revision_check",
            "revision_id",
            "check_id",
            unique=True,
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    submission_id: Mapped[str] = mapped_column(
        ForeignKey("submissions.id"), index=True, nullable=False
    )
    check_id: Mapped[str] = mapped_column(
        String(64), nullable=False
    )  # e.g. risks_minimized | required_docs | expedited_eligibility
    # DUAL VOCABULARY (Task-5 API/frontend contract): this column holds
    # ReviewOutcome enum values (pass | fail_major | fail_minor |
    # not_applicable) for LLM-backed checks, BUT the review.required_docs
    # vocabulary (complete | missing_required | missing_conditional) for the
    # single check_id == "required_docs" row. Consumers MUST branch on
    # check_id — never parse `outcome` as a single enum across all rows.
    # 32, not 16: this column holds BOTH vocabularies (see the DUAL VOCABULARY
    # note above) and the longest value is "missing_conditional" at 19 chars.
    # SQLite does not enforce VARCHAR lengths so the old String(16) looked fine
    # for months; Postgres rejects it, which would have failed every review of
    # a submission missing a conditional document. Migration 0022.
    outcome: Mapped[str] = mapped_column(
        String(32), nullable=False
    )  # see DUAL VOCABULARY note above
    evidence_excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)
    reasoning: Mapped[str | None] = mapped_column(Text, nullable=True)
    confidence: Mapped[str | None] = mapped_column(
        String(8), nullable=True
    )  # low | medium | high
    citation_section_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    # null for the deterministic required_docs check
    llm_call_id: Mapped[str | None] = mapped_column(
        ForeignKey("llm_calls.id"), nullable=True
    )
    prompt_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    #: NULL for the Stage 4 review. Set when this row is the re-review of a
    #: check against a PI response (migration 0039) — a second set beside the
    #: original, never a replacement of it. Every Stage 4 reader filters on
    #: ``revision_id IS NULL``; every Stage 5 reader on the revision it holds.
    revision_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Severity(StrEnum):
    """Finding severity, derived from the failing :class:`ReviewOutcome`.

    ``fail_major`` → :attr:`MAJOR`, ``fail_minor`` → :attr:`MINOR`. The
    runner builds ``Finding.severity`` from this enum; the column stays a
    plain ``String(8)``.
    """

    MAJOR = "major"
    MINOR = "minor"


class FindingStatus(StrEnum):
    """Disposition status of a Stage 4 finding (analyst HITL)."""

    PENDING = "pending"
    ACCEPTED = "accepted"
    MODIFIED = "modified"
    REJECTED = "rejected"
    NEEDS_PI_CLARIFICATION = "needs_pi_clarification"


class FindingAction(StrEnum):
    """Purposeful subset of the catalog's ``disposition_actions``.

    ``override`` is a Stage 2 gate-decision semantic only; it does not apply to
    finding disposition. Only ``accept``, ``modify``, ``reject``, and
    ``needs_clarification`` are meaningful analyst actions on a finding.
    """

    ACCEPT = "accept"
    MODIFY = "modify"
    REJECT = "reject"
    NEEDS_CLARIFICATION = "needs_clarification"


class Finding(Base):
    """A deficiency raised by a failing Stage 4 review check + analyst HITL.

    Produced when a :class:`ReviewCheck` returns ``fail_major`` / ``fail_minor``.
    At MVP the runner creates at most one PENDING finding per (submission,
    check); the partial unique index ``uq_findings_pending_per_check`` enforces
    this. The schema permits multiple terminal (dispositioned) findings per
    check for future multi-finding support.
    ``finding_text`` is the LLM's deficiency description (product content; it
    never enters the cross-institutional signal stream). The analyst's
    disposition lands in ``status`` / ``modified_text`` / ``analyst_*``. Until
    an analyst acts, ``status`` is ``pending`` and analyst fields are null —
    see design.md §3.3 constraint 3.

    DELIBERATE DEVIATION FROM design.md §7: the §7 sketch lists an
    ``analyst_notes`` free-text column. We intentionally omit it — the
    content-free (B3) posture forbids free-text analyst notes; ``modified_text``
    (the analyst's replacement finding text) covers the edit need and stays
    local.
    """

    __tablename__ = "findings"
    __table_args__ = (
        # At most one PENDING finding per (submission, check) — enforces the
        # runner's one-pending-finding-per-check invariant at the DB layer.
        # Partial/filtered index leaves room for multiple TERMINAL findings
        # per check (future multi-finding support). Both SQLite and Postgres
        # support filtered indexes via the *_where dialect kwargs.
        Index(
            "uq_findings_pending_per_check",
            "submission_id",
            "check_id",
            unique=True,
            sqlite_where=text("status = 'pending' AND revision_id IS NULL"),
            postgresql_where=text("status = 'pending' AND revision_id IS NULL"),
        ),
        # The same invariant per re-review of a PI response (migration 0039).
        Index(
            "uq_findings_pending_per_revision_check",
            "revision_id",
            "check_id",
            unique=True,
            sqlite_where=text("status = 'pending'"),
            postgresql_where=text("status = 'pending'"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    submission_id: Mapped[str] = mapped_column(
        ForeignKey("submissions.id"), index=True, nullable=False
    )
    check_id: Mapped[str] = mapped_column(String(64), nullable=False)
    review_check_id: Mapped[str] = mapped_column(
        ForeignKey("review_checks.id"), nullable=False
    )
    severity: Mapped[str] = mapped_column(String(8), nullable=False)  # major | minor
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=FindingStatus.PENDING
    )  # pending | accepted | modified | rejected | needs_pi_clarification
    finding_text: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence_doc_id: Mapped[str | None] = mapped_column(
        ForeignKey("documents.id"), nullable=True
    )
    citation_section_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    llm_call_id: Mapped[str | None] = mapped_column(
        ForeignKey("llm_calls.id"), nullable=True
    )
    # analyst's replacement finding text (product content, local only)
    modified_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: What the analyst wants to ask the investigator, when the disposition is
    #: `needs_pi_clarification`.
    #:
    #: Without this the status was a dead end: it left the check unresolved —
    #: so the review never completed and the determination never opened — while
    #: offering nowhere to write the question and no way to send it. The only
    #: escape was to re-disposition as though clarification had never been
    #: needed.
    clarification_request: Mapped[str | None] = mapped_column(Text, nullable=True)
    analyst_reason_code: Mapped[str | None] = mapped_column(
        String(32), nullable=True
    )
    analyst_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    #: Attribution snapshot for the id above — see the module docstring.
    analyst_user_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    analyst_decided_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )
    #: NULL for a Stage 4 finding. Set when the finding came from the
    #: re-review of a PI response (migration 0039); see ReviewCheck.
    revision_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class AppSetting(Base):
    """One row per settings group (auth, storage, llm, retention).

    `value_encrypted` is the Fernet-encrypted JSON of the group's Pydantic
    model. Reads/writes go through src/settings/store.py; nothing else in the
    codebase should touch this table directly.
    """

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(32), primary_key=True)
    value_encrypted: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )


class ModuleEntitlement(Base):
    """Whether a module is switched on. One row per module, or no row at all.

    Separate from identity on purpose: `user_module_roles` says what a person
    may do *in* a module, and this says whether that module exists on this
    install at all. A role may be granted for a module nobody has enabled, and
    simply does nothing until somebody does.

    **Absence means off, and no migration seeds a row.** A seed row with
    `enabled=False` would make "enabled" mean "nobody has turned it off yet",
    which is a much weaker fact than "somebody bought this and switched it
    on" — and it is the fact a licence check would otherwise have to carry.
    There is no licence key and no phone-home here; this row IS the
    commercial control, which is why what created it matters.

    `enabled_by` carries no foreign key and travels with an
    `enabled_by_name` snapshot, per migration 0031: the record of who
    switched a product on must outlive that person's account.
    """

    __tablename__ = "module_entitlements"

    #: A :class:`~auth.roles.Module` value. Stored as a plain string rather
    #: than an enum column so a row written by a newer release naming a module
    #: this one has never heard of is data to be ignored, not a read that
    #: raises.
    module: Mapped[str] = mapped_column(String(32), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    #: The installed pack's version; null for a bundled module, which never
    #: installs and so has no version of its own to record. Survives a
    #: disable — turning a module off is not an uninstall, and the schema it
    #: left behind is still at this version.
    version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    #: Who last switched it ON, and when. Deliberately not touched by a
    #: disable: the column says `enabled_by`, and overwriting it on the way
    #: off would make it name somebody who did the opposite. The record of a
    #: disable is `module.disabled` in the audit trail.
    enabled_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    #: Attribution snapshot for the id above — see the module docstring.
    enabled_by_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    enabled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )


class User(Base):
    """OIDC- or local-password-backed user record.

    OIDC users are created/updated on every successful sign-in, keyed by
    `subject_id` (the OIDC `sub` claim). Local users (desktop `AUTH_MODE=local`)
    are created once via the setup-admin flow, keyed by `username`; their
    `subject_id` is synthesized as `local:<username>` so audit_events joins
    stay uniform across both auth modes.

    The audit trail still uses the string `audit_events.user_id` field
    (User.id) for grep-friendly continuity with pre-auth rows; new code
    populates `audit_events.user_id_fk` for joinable queries.
    """

    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    subject_id: Mapped[str] = mapped_column(
        String(255), unique=True, index=True, nullable=False
    )
    email: Mapped[str] = mapped_column(String(255), index=True, nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    institution: Mapped[str | None] = mapped_column(String(255), nullable=True)
    role: Mapped[str] = mapped_column(
        String(16), default=UserRole.USER, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Local-auth only (AUTH_MODE=local — the desktop app). Null for OIDC users.
    username: Mapped[str | None] = mapped_column(
        String(64), unique=True, index=True, nullable=True
    )
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)


class UserModuleRole(Base):
    """What a person may do *in one module*.

    Replaces `users.role`. The unique constraint is the interesting part: one
    role per person per module, so "is this analyst also an admin here?" has
    exactly one answer and no precedence rule to get wrong.
    """

    __tablename__ = "user_module_roles"
    __table_args__ = (UniqueConstraint("user_id", "module", name="uq_user_module"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), index=True, nullable=False
    )
    module: Mapped[str] = mapped_column(String(32), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    granted_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    #: Attribution snapshot for the id above — see the module docstring.
    granted_by_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    granted_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class SystemAdmin(Base):
    """Administrator of the whole install. The row IS the tier.

    Deliberately not a value in :class:`~auth.roles.ModuleRole`, and
    deliberately not a boolean on `users`. Not a module role because the tier
    is install-scoped — the same reason vendor super-admin is not one — and a
    schema in which "system admin" cannot be written down as a role in one
    module is a stronger guarantee than a convention that nobody does.
    Not a boolean because a boolean can drift from the thing it describes;
    presence of a row cannot.

    `granted_by` is nullable because the first one has no granter: first-run
    setup, the desktop's local-admin creation, and the bootstrap-email
    recovery path each mint system admin #1 with nobody above them.

    No `revoked_at`, unlike `super_admin_grants`. That table keeps revoked
    rows because a vendor grant's *history* is the point — access existed for
    a window, and the window is the record. Here the row is a standing
    privilege with no window: a revocation deletes it, exactly as
    `revoke_module_role` deletes a module grant, and `auth.system_admin_revoked`
    in the audit trail is what keeps the fact that it once existed.
    """

    __tablename__ = "system_admins"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    #: Unique: the tier is held or it is not. Two rows for one person would
    #: make "revoke" ambiguous and could leave a deleted-but-still-a-system-
    #: admin state behind.
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), unique=True, index=True, nullable=False
    )
    granted_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    #: Attribution snapshot for the id above — see the module docstring.
    granted_by_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    granted_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class SuperAdminGrant(Base):
    """Time-limited vendor elevation. The row IS the privilege.

    `expires_at` is NOT NULL because there is no permanent grant: a vendor with
    standing access to a system holding human-subjects data is the thing this
    design exists to prevent. Revocation sets `revoked_at` rather than deleting,
    so the audit trail keeps the fact that access once existed.
    """

    __tablename__ = "super_admin_grants"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), index=True, nullable=False
    )
    granted_by: Mapped[str] = mapped_column(String(36), nullable=False)
    #: Attribution snapshot for the id above — see the module docstring.
    granted_by_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    granted_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class UserSession(Base):
    """Server-side session for local-password auth (AUTH_MODE=local).

    The cookie carries only the raw token; `token_hash` (sha256 of the raw
    token) is what's stored, so a DB read alone can't be replayed as a
    session. Real revocation (`revoked_at`) is why this is a table and not a
    signed cookie — logout actually invalidates the session.
    """

    __tablename__ = "user_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False, index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class InstitutionBrand(Base):
    __tablename__ = "institution_brand"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    active_version_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("brand_kit_versions.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    active_version: Mapped["BrandKitVersion | None"] = relationship(
        "BrandKitVersion", foreign_keys=[active_version_id]
    )


class BrandKitVersion(Base):
    __tablename__ = "brand_kit_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    source_guidelines_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    extracted_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    extracted_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    raw_kit: Mapped[dict] = mapped_column(JSON, nullable=False)
    applied_kit: Mapped[dict] = mapped_column(JSON, nullable=False)
    contrast_report: Mapped[dict] = mapped_column(JSON, nullable=False)
    llm_call_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("llm_calls.id"), nullable=True
    )
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    confirmed_by: Mapped[str | None] = mapped_column(String(128), nullable=True)

    assets: Mapped[list["BrandAsset"]] = relationship(
        back_populates="version", cascade="all, delete-orphan"
    )


class BrandAsset(Base):
    __tablename__ = "brand_assets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    version_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("brand_kit_versions.id"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # "logo"|"favicon"|"font_woff2"
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(64), nullable=False)
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False)
    metadata_json: Mapped[dict] = mapped_column("metadata", JSON, nullable=False, default=dict)

    version: Mapped["BrandKitVersion"] = relationship(back_populates="assets")


# --- R6 Stage 5 — Determination + letters -----------------------------------


class DeterminationOutcome(StrEnum):
    """Stage 5 determination outcomes (design.md §5.15).

    ``approved`` / ``contingent`` / ``deferred`` / ``disapproved`` are the
    review-path outcomes the analyst selects. ``not_research`` / ``nhsr`` /
    ``not_engaged`` arrive from the Stage 2 short-circuit and are recorded, not
    chosen, at Stage 5.
    """

    APPROVED = "approved"
    CONTINGENT = "contingent"
    DEFERRED = "deferred"
    DISAPPROVED = "disapproved"
    NOT_RESEARCH = "not_research"
    NHSR = "nhsr"
    NOT_ENGAGED = "not_engaged"


class Determination(Base):
    """One analyst determination per submission (unique).

    ``suggested_outcome`` is the deterministic proposal from the confirmed
    Stage 4 findings; ``outcome`` is null until the analyst decides (HITL gate
    — design.md §3.3 constraint 3). ``rationale`` is the analyst-authored prose
    that fills the letter's ``{{ rationale }}`` slot.
    """

    __tablename__ = "determinations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    submission_id: Mapped[str] = mapped_column(
        ForeignKey("submissions.id"), unique=True, index=True, nullable=False
    )
    suggested_outcome: Mapped[str | None] = mapped_column(String(20), nullable=True)
    outcome: Mapped[str | None] = mapped_column(String(20), nullable=True)
    rationale: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    #: Attribution snapshot for the id above — see the module docstring.
    decided_by_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Bumps each time the PI resubmits in response to a Contingent determination.
    revision_cycle: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    stipulations: Mapped[list["Stipulation"]] = relationship(
        back_populates="determination", cascade="all, delete-orphan"
    )
    letters: Mapped[list["DeterminationLetter"]] = relationship(
        back_populates="determination", cascade="all, delete-orphan"
    )
    revisions: Mapped[list["Revision"]] = relationship(
        back_populates="determination", cascade="all, delete-orphan"
    )


class StipulationAdequacy(StrEnum):
    ADEQUATE = "adequate"
    INADEQUATE = "inadequate"


class Stipulation(Base):
    """A numbered Contingent-approval stipulation, as the analyst confirmed it.

    Every row here is analyst-confirmed. The system proposes drafts from the
    kept Stage 4 findings (``determination/stipulation_drafting.py``), but a
    draft is not a row — it becomes one only when the analyst POSTs it back.

    ``citation_section_id`` resolves against the corpus loader; the letter
    generator refuses to render an unresolved one. Wording conventions are
    SME-owned and were answered in ask 2.1 (2026-08-15) — see
    ``src/letters/stipulation_conventions.py``.

    No deadline column, deliberately. SME ask 2.1 Q4: "No deadlines are needed
    for this tool. If the user(s) want to add deadlines on their own, they
    can" — so a deadline is text an analyst types, not state this system
    tracks.
    """

    __tablename__ = "stipulations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    determination_id: Mapped[str] = mapped_column(
        ForeignKey("determinations.id"), index=True, nullable=False
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    citation_section_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Analyst's adequacy call on the PI's revision response (null until judged;
    # reset to null when a new revision cycle opens).
    adequacy: Mapped[str | None] = mapped_column(String(16), nullable=True)
    adequacy_decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Plain column (no DB-level FK: added via SQLite ALTER); holds users.id.
    adequacy_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    #: Attribution snapshot for the id above — see the module docstring.
    adequacy_by_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    #: Which Stage 4 check and finding this stipulation came from (migration
    #: 0039). The drafts always carried it; the stored row did not, so nothing
    #: could walk stipulation → finding → check to decide what to re-run when
    #: the PI responds. Null for a stipulation the analyst typed from nothing.
    source_check_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_finding_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    #: What the re-review of the latest PI response proposes. A PROPOSAL: the
    #: analyst confirms it through `mark_stipulation_adequacy`, which is the
    #: only writer of `adequacy`. Reset with `adequacy` when a new cycle opens.
    proposed_adequacy: Mapped[str | None] = mapped_column(String(16), nullable=True)
    proposed_from_check_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    proposed_check_outcome: Mapped[str | None] = mapped_column(
        String(32), nullable=True
    )
    proposed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    determination: Mapped["Determination"] = relationship(back_populates="stipulations")


class RevisionKind(StrEnum):
    """How a PI's response reached the product.

    ``RESUBMISSION`` — the analyst summarised it in text (the original R6
    loop). ``PI_RESPONSE`` — the PI's own documents were uploaded against the
    revision, so the model can re-review them (SME round two, item 3).
    """

    RESUBMISSION = "resubmission"
    PI_RESPONSE = "pi_response"


class Revision(Base):
    """One PI resubmission in response to a Contingent determination.

    E3 (resolved): the PI submits a single response document; per-stipulation
    mapping is institution-dependent, so the response is captured as one text
    summary here. ``cycle`` increments per resubmission.

    A ``pi_response`` revision also carries documents (``Document.revision_id``)
    and, once re-reviewed, a set of ``ReviewCheck`` / ``Finding`` rows linked
    by ``revision_id`` — beside the Stage 4 set, never in place of it.
    """

    __tablename__ = "revisions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    determination_id: Mapped[str] = mapped_column(
        ForeignKey("determinations.id"), index=True, nullable=False
    )
    cycle: Mapped[int] = mapped_column(Integer, nullable=False)
    pi_response: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=RevisionKind.RESUBMISSION.value,
        server_default="resubmission",
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    determination: Mapped["Determination"] = relationship(back_populates="revisions")


class ClarificationLetter(Base):
    """A letter to the PI carrying the review's open questions.

    ``confirmed_at`` null ⇒ **draft**, the same rule as every other letter
    here: no code path exports one before an analyst confirms it.

    Its own table rather than a ``determination_letters`` row, because that
    table's ``determination_id`` is NOT NULL and this letter has no
    determination behind it — which is the point. Nothing has been determined;
    the analyst is asking a question so that something can be. A letter that
    implied the Board had concluded something it has not is the one thing this
    letter must never do.
    """

    __tablename__ = "clarification_letters"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    submission_id: Mapped[str] = mapped_column(
        ForeignKey("submissions.id"), index=True, nullable=False
    )
    template_id: Mapped[str] = mapped_column(String(64), nullable=False)
    rendered_markdown: Mapped[str] = mapped_column(Text, nullable=False)
    token_values: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    #: The findings this letter asks about, so each question ties back to the
    #: check it came from without re-deriving it later.
    finding_ids: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    confirmed_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    #: Attribution snapshot for the id above — see the module docstring.
    confirmed_by_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    blob_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class DeterminationLetter(Base):
    """A rendered determination letter. ``confirmed_at`` null ⇒ **draft**.

    No code path exports/issues a letter with ``confirmed_at`` null
    (CLAUDE.md — letters are drafts until confirmed).
    """

    __tablename__ = "determination_letters"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    determination_id: Mapped[str] = mapped_column(
        ForeignKey("determinations.id"), index=True, nullable=False
    )
    template_id: Mapped[str] = mapped_column(String(64), nullable=False)
    rendered_markdown: Mapped[str] = mapped_column(Text, nullable=False)
    token_values: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    blob_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    determination: Mapped["Determination"] = relationship(back_populates="letters")


class ElementFeedback(Base):
    """One piece of analyst feedback on one AI-produced element.

    Append-only and multi-row per element: ``round`` 0 is feedback on the
    original output, 1..N on successive steer-reruns.

    Polymorphic on ``(element_type, element_id)`` — see the 0020 migration for
    why this is one table rather than a column set per stage. The cost is that
    there is no DB-level FK on the target; ``feedback.registry`` carries the
    ``ElementType -> (model, id attr)`` map and a test asserts every enum member
    has an entry.

    ``feedback_text`` is ANALYST PROSE, and it is product content that stays
    local — the same posture as ``findings.modified_text`` and
    ``determinations.rationale``. It never enters the cross-institutional signal
    stream; ``telemetry.models`` structurally forbids a field that could hold it
    (CLAUDE.md hard constraint #9). What crosses is the reason codes and an
    integer round count.

    ``element_locator`` is "" rather than NULL for rows with no sub-locator, so
    the uniqueness constraint actually bites (SQL treats NULLs as distinct).
    """

    __tablename__ = "element_feedback"
    __table_args__ = (
        UniqueConstraint(
            "element_type",
            "element_id",
            "element_locator",
            "round",
            name="uq_element_feedback_round",
        ),
        Index("ix_element_feedback_element", "element_type", "element_id"),
        Index("ix_element_feedback_submission", "submission_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    submission_id: Mapped[str] = mapped_column(
        ForeignKey("submissions.id"), nullable=False
    )
    element_type: Mapped[str] = mapped_column(String(32), nullable=False)
    element_id: Mapped[str] = mapped_column(String(36), nullable=False)
    element_locator: Mapped[str] = mapped_column(
        String(128), nullable=False, default=""
    )
    round: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reason_codes: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    feedback_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    feedback_text_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    input_mode: Mapped[str] = mapped_column(
        String(16), nullable=False, default=InputMode.TYPED
    )
    steer_applied: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    supersedes_llm_call_id: Mapped[str | None] = mapped_column(
        ForeignKey("llm_calls.id"), nullable=True
    )
    rerun_llm_call_id: Mapped[str | None] = mapped_column(
        ForeignKey("llm_calls.id"), nullable=True
    )
    analyst_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    #: Attribution snapshot for the id above — see the module docstring.
    analyst_user_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    retention_purged_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )


class ElementRevision(Base):
    """One version of an AI-produced element's output.

    Revision 0 is the original proposal; 1..N are post-steer re-runs. The live
    stage row (``ReviewCheck`` / ``Finding`` / ``TriageClassification`` /
    ``JurisdictionalCheck``) stays SINGLE and current — it is updated in place —
    so ``review_completion_state``, ``_sync_finding``, ``suggest_outcome`` and
    every ``one_or_none()`` downstream are untouched. This table is the history
    that would otherwise be destroyed by that in-place update.

    ``revision > 0`` is the queryable fact behind the required UI labelling
    ("Revised after analyst review" — the SME's wording, ask 4.1 Q1). Without
    it the audit trail would show an AI-proposed finding that an analyst
    actually argued into existence — hard constraint #3 failing in the inverse
    direction.

    This table carries more weight since 2026-08-15 than it did when it was
    written. SME ask 4.1 Q3 removed the requirement for a hard round cap, so
    the retained history IS the safeguard: however many rounds a finding went
    through, every one of them is here.
    """

    __tablename__ = "element_revisions"
    __table_args__ = (
        UniqueConstraint(
            "element_type",
            "element_id",
            "element_locator",
            "revision",
            name="uq_element_revisions_revision",
        ),
        Index(
            "ix_element_revisions_current", "element_type", "element_id", "is_current"
        ),
        Index("ix_element_revisions_submission", "submission_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    submission_id: Mapped[str] = mapped_column(
        ForeignKey("submissions.id"), nullable=False
    )
    element_type: Mapped[str] = mapped_column(String(32), nullable=False)
    element_id: Mapped[str] = mapped_column(String(36), nullable=False)
    element_locator: Mapped[str] = mapped_column(
        String(128), nullable=False, default=""
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    llm_call_id: Mapped[str | None] = mapped_column(
        ForeignKey("llm_calls.id"), nullable=True
    )
    prompt_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    steer_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    feedback_id: Mapped[str | None] = mapped_column(
        ForeignKey("element_feedback.id"), nullable=True
    )
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class KBDocumentKind(StrEnum):
    """What an institution knowledge-base document is.

    The kind is descriptive, not a permission: everything here goes through
    the same parse + de-identification pipeline regardless. See
    ``kb.ingest`` for why there is no "SOPs aren't PHI" carve-out.

    ``PAST_DETERMINATION`` is the exception, and it is a REFUSAL rather than a
    permission. SME ask 6.2 largely went unanswered — the questions were not
    understood — but one sentence in it was unambiguous: "The system will have
    no knowledge of prior determinations." Past determinations were also the
    most identity-bearing category on offer, so this is the right way for that
    ask to have landed. ``kb.ingest`` refuses this kind outright.

    The value is retained rather than deleted so an installation that ingested
    one before 2026-08-15 still reads back coherently; ``INGESTIBLE_KINDS`` is
    what may be created.
    """

    SOP = "sop"
    PAST_DETERMINATION = "past_determination"
    PRECEDENT = "precedent"
    BOARD_CONVENTION = "board_convention"
    OTHER = "other"


#: KB document kinds an institution may actually upload. Excludes
#: ``PAST_DETERMINATION`` per SME ask 6.2 — see :class:`KBDocumentKind`.
INGESTIBLE_KB_KINDS: frozenset[str] = frozenset(
    {
        KBDocumentKind.SOP.value,
        KBDocumentKind.PRECEDENT.value,
        KBDocumentKind.BOARD_CONVENTION.value,
        KBDocumentKind.OTHER.value,
    }
)


class KBDocument(Base):
    """One institution-supplied document: an SOP, a past determination, a
    precedent decision, a board convention.

    Deliberately NOT a ``Document``: that table's ``submission_id`` is NOT
    NULL and every storage helper keys on it. A KB document belongs to the
    institution, not to any one submission.

    ``superseded_by_id`` + ``active`` model the real lifecycle — an SOP is
    replaced, not deleted, and a determination made under the old one is still
    correctly explained by it. Retrieval reads only ``active`` documents;
    ``llm_calls.kb_chunks_referenced`` pins content hashes, so a reviewer can
    still prove what the model saw after a supersession.
    """

    __tablename__ = "kb_documents"
    __table_args__ = (Index("ix_kb_documents_active_kind", "active", "kind"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    original_path: Mapped[str] = mapped_column(Text, nullable=False)
    parsed_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    deidentified_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    parse_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=ParseStatus.PENDING
    )
    parse_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    deid_status: Mapped[str] = mapped_column(
        String(24), nullable=False, default=DeidStatus.PENDING
    )
    deid_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    effective_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    superseded_by_id: Mapped[str | None] = mapped_column(
        ForeignKey("kb_documents.id"), nullable=True
    )
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    uploaded_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    #: Attribution snapshot for the id above — see the module docstring.
    uploaded_by_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    #: Whether the regulation-conflict check has run over this document, and
    #: if not, why — see :class:`ConflictCheckStatus`. Separate from parse and
    #: de-identification because it fails independently of both.
    conflict_check_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending"
    )
    conflict_check_detail: Mapped[str | None] = mapped_column(Text, nullable=True)

    chunks: Mapped[list["KBChunk"]] = relationship(
        back_populates="document", cascade="all, delete-orphan"
    )
    conflicts: Mapped[list["KBPolicyConflict"]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class KBChunk(Base):
    """One retrievable passage of a KB document.

    The chunk unit is a parsed ``Section`` — heading plus body — because that
    is the unit an SOP is actually written in. Splitting only happens when a
    section exceeds the size budget.

    ``text`` is the DE-IDENTIFIED text; the original is never chunked or
    embedded, the same rule ``assemble_submission_text`` follows.

    ``content_sha256`` is what makes the audit claim work: a reviewer can prove
    exactly what the model saw even after the source document is superseded or
    deleted, because ``llm_calls.kb_chunks_referenced`` pins the hash.

    ``embedding`` is float32 bytes (``np.asarray(v, np.float32).tobytes()``),
    NULL until an embedding pack is installed. NULL means "not yet indexed",
    not "not retrievable" — see ``kb.index``.
    """

    __tablename__ = "kb_chunks"
    __table_args__ = (
        UniqueConstraint("kb_document_id", "seq", name="uq_kb_chunks_seq"),
        Index("ix_kb_chunks_document", "kb_document_id"),
        Index("ix_kb_chunks_content_sha256", "content_sha256"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    kb_document_id: Mapped[str] = mapped_column(
        ForeignKey("kb_documents.id"), nullable=False
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    heading: Mapped[str | None] = mapped_column(String(512), nullable=True)
    page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    char_count: Mapped[int] = mapped_column(Integer, nullable=False)
    embedding: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    embedding_dim: Mapped[int | None] = mapped_column(Integer, nullable=True)
    embedding_model: Mapped[str | None] = mapped_column(String(64), nullable=True)
    embedding_model_version: Mapped[str | None] = mapped_column(
        String(32), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    document: Mapped["KBDocument"] = relationship(back_populates="chunks")
    conflicts: Mapped[list["KBPolicyConflict"]] = relationship(
        back_populates="chunk",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class ConflictCheckStatus(StrEnum):
    """Where the regulation-conflict check stands for one KB document.

    ``PENDING`` — nothing has checked it. ``RUNNING`` — a worker is on it.
    ``DONE`` — every chunk was checked. ``CAPPED`` — the per-ingest spend cap
    stopped it short, and ``conflict_check_detail`` says how many were left.
    ``UNAVAILABLE`` — it could not run at all (no embedding pack, so no way to
    pick the sections a chunk resembles). ``FAILED`` — a provider or parse
    failure, with the error in ``conflict_check_detail``.

    Every value except ``DONE`` is a reason the count on screen may be
    incomplete, which is why none of them collapses to "0 conflicts".
    """

    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    CAPPED = "capped"
    UNAVAILABLE = "unavailable"
    FAILED = "failed"


class ConflictKind(StrEnum):
    """How an institutional passage contradicts a regulatory provision.

    Narrow on purpose: an institution that is STRICTER than the regulation is
    not in conflict with it, and the prompt says so. Only these three are.
    """

    PERMITS_FORBIDDEN = "permits_forbidden"
    FORBIDS_REQUIRED = "forbids_required"
    MISSTATES = "misstates"


class ConflictDisposition(StrEnum):
    """An administrator's answer to a proposed conflict."""

    OPEN = "open"
    CONFIRMED = "confirmed"
    DISMISSED = "dismissed"


class KBPolicyConflict(Base):
    """One place an institution's own policy contradicts the regulation.

    Proposed by the ingest-time check (``kb.conflicts``) from one chunk and
    the pinned sections it most resembles; SME round two item 2, 2026-09-14.
    ``section_id`` resolved through ``corpus.loader`` before this row was
    written — an unresolvable citation is dropped, the same rule findings
    follow — and ``corpus_version`` pins which text ``regulation_quote`` was
    taken from.

    A row never hides the passage it points at. Retrieval still returns the
    chunk; what changes is that the rendered KB block carries a one-line
    notice naming the section and the date, while the row is ``open`` or
    ``confirmed``. ``dismissed`` renders nothing.

    ``dispositioned_by`` is an attribution snapshot with no FK (0031).
    """

    __tablename__ = "kb_policy_conflicts"
    __table_args__ = (
        Index("ix_kb_policy_conflicts_chunk", "kb_chunk_id"),
        Index(
            "ix_kb_policy_conflicts_document_disposition",
            "kb_document_id",
            "disposition",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    kb_chunk_id: Mapped[str] = mapped_column(
        ForeignKey("kb_chunks.id", ondelete="CASCADE"), nullable=False
    )
    kb_document_id: Mapped[str] = mapped_column(
        ForeignKey("kb_documents.id", ondelete="CASCADE"), nullable=False
    )
    section_id: Mapped[str] = mapped_column(String(64), nullable=False)
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    policy_quote: Mapped[str] = mapped_column(Text, nullable=False)
    regulation_quote: Mapped[str] = mapped_column(Text, nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    llm_call_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    detected_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.utcnow
    )
    corpus_version: Mapped[str] = mapped_column(String(64), nullable=False)
    disposition: Mapped[str] = mapped_column(
        String(16), nullable=False, default=ConflictDisposition.OPEN.value
    )
    dispositioned_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    dispositioned_by_name: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    dispositioned_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    dismissal_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    chunk: Mapped["KBChunk"] = relationship(back_populates="conflicts")
    document: Mapped["KBDocument"] = relationship(back_populates="conflicts")


class CandidateStatus(StrEnum):
    """Lifecycle of a proposed calibration example."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    SUPERSEDED = "superseded"


class CandidateKind(StrEnum):
    """What an analyst was correcting when this candidate was proposed.

    ``KB_GAP`` is the odd one out: it means the model lacked institutional
    context rather than reasoned badly, so the right remedy is a knowledge-base
    document, not a prompt example.
    """

    FALSE_POSITIVE = "false_positive"
    FALSE_NEGATIVE = "false_negative"
    SEVERITY = "severity"
    STYLE = "style"
    KB_GAP = "kb_gap"


class ExampleCandidate(Base):
    """A proposed calibration example, awaiting review.

    ``situation`` and ``correct_behavior`` are prose that — IF promoted — is
    injected into every future prompt for this check. That makes this table the
    only place where one submission's local record can cross into all future
    ones, and it is why:

    - nothing lands here automatically (the analyst opts in explicitly, and the
      checkbox defaults off);
    - ``phi_gate_passed`` must be True before a set can be published from it;
    - the text stored after promotion is the DE-IDENTIFIED text, not what the
      analyst typed.

    Layer (a) in ``docs/strategy/signal-and-moat.md`` terms: institution-
    specific, never crosses the boundary. Only the promotion COUNT per check is
    (c)-eligible.
    """

    __tablename__ = "example_candidates"
    __table_args__ = (
        Index("ix_example_candidates_status", "status", "check_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    source_feedback_id: Mapped[str | None] = mapped_column(
        ForeignKey("element_feedback.id"), nullable=True
    )
    check_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    element_type: Mapped[str] = mapped_column(String(32), nullable=False)
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    situation: Mapped[str] = mapped_column(Text, nullable=False)
    correct_behavior: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=CandidateStatus.PENDING
    )
    phi_gate_passed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    phi_gate_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    #: Attribution snapshot for the id above — see the module docstring.
    reviewed_by_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    review_reason_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    promoted_to: Mapped[str | None] = mapped_column(String(16), nullable=True)
    promoted_ref_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    #: Attribution snapshot for the id above — see the module docstring.
    created_by_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ExampleSet(Base):
    """A published, versioned set of calibration examples for one check.

    ``rendered_block`` is the exact text injected into the prompt, FROZEN at
    publish. If the renderer changed later, an old
    ``llm_calls.example_set_hash`` would stop corresponding to reproducible
    text and the audit claim would quietly become false — the same reasoning
    that froze the hashing in migration 0018. ``content_sha256`` is over this
    frozen text, not over the candidate rows.

    Exactly one set per check may be ``active``.
    """

    __tablename__ = "example_sets"
    __table_args__ = (
        UniqueConstraint("check_id", "version", name="uq_example_sets_version"),
        Index("ix_example_sets_active", "check_id", "active"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    check_id: Mapped[str] = mapped_column(String(64), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    rendered_block: Mapped[str] = mapped_column(Text, nullable=False)
    example_count: Mapped[int] = mapped_column(Integer, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    published_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    #: Attribution snapshot for the id above — see the module docstring.
    published_by_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    members: Mapped[list["ExampleSetMember"]] = relationship(
        back_populates="example_set", cascade="all, delete-orphan"
    )


class ExampleSetMember(Base):
    """Which candidates a published set was built from, and in what order."""

    __tablename__ = "example_set_members"
    __table_args__ = (
        UniqueConstraint("example_set_id", "seq", name="uq_example_set_members_seq"),
        Index("ix_example_set_members_set", "example_set_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    example_set_id: Mapped[str] = mapped_column(
        ForeignKey("example_sets.id"), nullable=False
    )
    candidate_id: Mapped[str] = mapped_column(
        ForeignKey("example_candidates.id"), nullable=False
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)

    example_set: Mapped["ExampleSet"] = relationship(back_populates="members")
