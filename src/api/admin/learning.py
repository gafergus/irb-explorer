"""The calibration-example review queue.

    GET    /api/admin/learning/candidates            → the queue
    POST   /api/admin/learning/candidates            → propose one directly
    POST   /api/admin/learning/candidates/{id}/approve  → runs the PHI gate
    POST   /api/admin/learning/candidates/{id}/reject
    GET    /api/admin/learning/sets                  → published sets
    POST   /api/admin/learning/sets                  → freeze + publish
    GET    /api/admin/learning/sets/{check_id}/preview → the exact injected text

**Every write route here returns 409.** SME ask 4.2 (2026-08-15) declined
calibration examples for v1 — "having the system behave identically for
everyone is best" — and ``learning.policy`` enforces that below the settings
layer. The read routes still work: an institution that published a set before
the refusal landed can still see it. Nothing new can be created.

Gated on the `admin` role. SME ask 4.3 Q2 approved a distinct `reviewer` role
("Yes"), and `UserRole.REVIEWER` now exists — but the SME also declined this
feature, so there is nothing here for a reviewer to review. The reviewer role
gates the surfaces that ARE live: the institution knowledge base and the
house-voice addendum. If the learning loop is ever re-enabled, this router
moves to `CONTENT_REVIEWER_ROLES` with it.

Ask 4.3 Q3 answered the separation-of-duties question in advance: "Analyst can
approve it themselves." So when this does come back, do not build a
different-person rule.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from auth.dependency import AuthUser, get_current_user, require_module_admin
from auth.roles import Module
from db.models import (
    CandidateKind,
    CandidateStatus,
    ElementType,
    ExampleCandidate,
    ExampleSet,
)
from db.session import get_session
from learning import candidates as candidates_mod
from learning import sets as sets_mod
from learning.policy import LearningLoopDisabled, learning_loop_enabled
from learning.promotion import PHIGateBlocked

router = APIRouter(
    prefix="/learning",
    tags=["admin", "learning"],
    dependencies=[Depends(require_module_admin(Module.IRB_REVIEW))],
)


# --- schemas ----------------------------------------------------------------


class CandidateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    element_type: ElementType
    kind: CandidateKind
    situation: str
    correct_behavior: str
    check_id: str | None = None
    source_feedback_id: str | None = None


class CandidateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    check_id: str | None
    element_type: str
    kind: str
    situation: str
    correct_behavior: str
    status: str
    phi_gate_passed: bool
    phi_gate_note: str | None
    review_reason_code: str | None
    promoted_to: str | None
    source_feedback_id: str | None
    reviewed_at: datetime | None
    created_at: datetime


class RejectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason_code: str


class PublishIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    check_id: str
    candidate_ids: list[str] = Field(min_length=1)


class ExampleSetOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    check_id: str
    version: int
    content_sha256: str
    rendered_block: str
    example_count: int
    active: bool
    published_at: datetime | None
    created_at: datetime


class PreviewOut(BaseModel):
    """Exactly what a check would be given, and how it is identified."""

    check_id: str
    has_active_set: bool
    example_set_version: str | None
    example_set_hash: str | None
    rendered_block: str


# --- helpers ----------------------------------------------------------------


def _map_error(exc: Exception) -> HTTPException:
    if isinstance(exc, LearningLoopDisabled):
        # 409: the request is well-formed and refused on policy. Not 403 —
        # no role can perform it, so it is not an authorization problem.
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, PHIGateBlocked):
        # 422, not 500: the text is the problem and the reviewer can fix it.
        return HTTPException(status_code=422, detail=str(exc))
    if isinstance(exc, candidates_mod.CandidateAlreadyReviewedError):
        return HTTPException(status_code=409, detail=str(exc))
    return HTTPException(status_code=422, detail=str(exc))


# --- routes -----------------------------------------------------------------


class LearningStatusOut(BaseModel):
    """Whether the loop is available, so the console can say so up front.

    A UI that offers a button which always 409s is worse than one that
    explains. The reason travels with the flag.
    """

    model_config = ConfigDict(extra="forbid")

    enabled: bool
    reason: str


@router.get("/status", response_model=LearningStatusOut)
def status_() -> LearningStatusOut:
    enabled = learning_loop_enabled()
    return LearningStatusOut(
        enabled=enabled,
        reason=(
            ""
            if enabled
            else (
                "Calibration examples are switched off. The subject-matter "
                "reviewers decided the system should behave identically for "
                "every institution, so an analyst's correction stays with the "
                "submission it was written about."
            )
        ),
    )


@router.get("/candidates", response_model=list[CandidateOut])
def list_candidates(
    session: Annotated[Session, Depends(get_session)],
    status: str | None = None,
    check_id: str | None = None,
) -> list[ExampleCandidate]:
    stmt = select(ExampleCandidate).order_by(ExampleCandidate.created_at.desc())
    if status:
        stmt = stmt.where(ExampleCandidate.status == status)
    if check_id:
        stmt = stmt.where(ExampleCandidate.check_id == check_id)
    return list(session.scalars(stmt).all())


@router.post("/candidates", response_model=CandidateOut, status_code=201)
def post_candidate(
    body: CandidateIn,
    session: Annotated[Session, Depends(get_session)],
    user: Annotated[AuthUser, Depends(get_current_user)],
) -> ExampleCandidate:
    try:
        if body.source_feedback_id:
            candidate = candidates_mod.create_candidate_from_feedback(
                session,
                feedback_id=body.source_feedback_id,
                kind=body.kind,
                situation=body.situation,
                correct_behavior=body.correct_behavior,
                user_id=user.email,
                user_id_fk=user.id,
            )
        else:
            candidate = candidates_mod.create_candidate(
                session,
                element_type=body.element_type,
                kind=body.kind,
                situation=body.situation,
                correct_behavior=body.correct_behavior,
                check_id=body.check_id,
                user_id=user.email,
                user_id_fk=user.id,
            )
    except Exception as exc:
        session.rollback()
        raise _map_error(exc) from exc
    session.commit()
    session.refresh(candidate)
    return candidate


@router.post("/candidates/{candidate_id}/approve", response_model=CandidateOut)
def approve(
    candidate_id: str,
    session: Annotated[Session, Depends(get_session)],
    user: Annotated[AuthUser, Depends(get_current_user)],
) -> ExampleCandidate:
    """Approve a candidate. Runs the PHI gate and REPLACES the stored text
    with the de-identified version — what the analyst typed is not what gets
    promoted. A 422 means the text could not be cleared; rewrite and retry."""
    try:
        candidate = candidates_mod.approve_candidate(
            session, candidate_id=candidate_id, user_id=user.email, user_id_fk=user.id
        )
    except PHIGateBlocked as exc:
        # The refusal itself is recorded, so commit before surfacing it.
        session.commit()
        raise _map_error(exc) from exc
    except Exception as exc:
        session.rollback()
        raise _map_error(exc) from exc
    session.commit()
    session.refresh(candidate)
    return candidate


@router.post("/candidates/{candidate_id}/reject", response_model=CandidateOut)
def reject(
    candidate_id: str,
    body: RejectIn,
    session: Annotated[Session, Depends(get_session)],
    user: Annotated[AuthUser, Depends(get_current_user)],
) -> ExampleCandidate:
    try:
        candidate = candidates_mod.reject_candidate(
            session,
            candidate_id=candidate_id,
            reason_code=body.reason_code,
            user_id=user.email,
            user_id_fk=user.id,
        )
    except Exception as exc:
        session.rollback()
        raise _map_error(exc) from exc
    session.commit()
    session.refresh(candidate)
    return candidate


@router.get("/sets", response_model=list[ExampleSetOut])
def list_sets(
    session: Annotated[Session, Depends(get_session)],
    check_id: str | None = None,
    active_only: bool = False,
) -> list[ExampleSet]:
    stmt = select(ExampleSet).order_by(
        ExampleSet.check_id, ExampleSet.version.desc()
    )
    if check_id:
        stmt = stmt.where(ExampleSet.check_id == check_id)
    if active_only:
        stmt = stmt.where(ExampleSet.active.is_(True))
    return list(session.scalars(stmt).all())


@router.post("/sets", response_model=ExampleSetOut, status_code=201)
def publish(
    body: PublishIn,
    session: Annotated[Session, Depends(get_session)],
    user: Annotated[AuthUser, Depends(get_current_user)],
) -> ExampleSet:
    """Freeze approved candidates into the block injected at prompt time."""
    try:
        example_set = sets_mod.publish_example_set(
            session,
            check_id=body.check_id,
            candidate_ids=body.candidate_ids,
            user_id=user.email,
            user_id_fk=user.id,
        )
    except Exception as exc:
        session.rollback()
        raise _map_error(exc) from exc
    session.commit()
    session.refresh(example_set)
    return example_set


@router.get("/sets/{check_id}/preview", response_model=PreviewOut)
def preview(
    check_id: str,
    session: Annotated[Session, Depends(get_session)],
) -> PreviewOut:
    """The exact text this check is currently given, and its identifiers.

    Same purpose as the KB search preview: a reviewer can read what the model
    actually receives rather than trusting that publishing did the right thing.
    """
    block, version, digest = sets_mod.active_example_block(session, check_id)
    return PreviewOut(
        check_id=check_id,
        has_active_set=bool(block),
        example_set_version=version,
        example_set_hash=digest,
        rendered_block=block,
    )


__all__ = ["router"]
