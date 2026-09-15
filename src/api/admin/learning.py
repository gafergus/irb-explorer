"""The calibration-example review queue.

    GET    /api/admin/learning/status                → is the loop on, and if not, where the switch is
    GET    /api/admin/learning/candidates            → the queue
    POST   /api/admin/learning/candidates            → propose one by hand
    GET    /api/admin/learning/candidates/{id}/effect → what approving THIS one does
    POST   /api/admin/learning/candidates/{id}/approve  → runs the PHI gate
    POST   /api/admin/learning/candidates/{id}/reject
    GET    /api/admin/learning/publishable           → per check: approvals not yet live
    POST   /api/admin/learning/sets/{check_id}/publish-approved → make them live
    GET    /api/admin/learning/sets                  → published sets
    POST   /api/admin/learning/sets                  → freeze + publish an explicit list
    GET    /api/admin/learning/sets/{check_id}/preview → the exact injected text

**Every write route returns 409 while the loop is off.** SME ask 4.2
(2026-08-15) declined calibration examples; the SME reversed that on
2026-09-14 through the product owner, and ``learning.policy`` now reads a
system-administrator setting rather than a source constant. Off is still the
default. The read routes work in both states: an institution that published a
set keeps seeing it.

**The screen is "what was done and how it will be integrated."** Those are the
SME's words, and ``candidate_effect`` is the second half of them: for one
pending candidate it returns the calibration example it will become, rendered
by the same function that freezes a set, and the whole examples slot the check
would receive if it were approved and published — fence and guardrail
included, from the same renderer the runner uses. A description of what
approval does is not enough; the admin reads the text.

Gated on admin of IRB Review, alongside the knowledge base — what this loop
teaches is IRB Review's content, not the install's configuration. SME ask
4.3 Q2 (2026-08-15) approved a distinct `reviewer` role for exactly these
content surfaces; the product owner retired that role on 2026-09-03 in favour
of roles held per module, which is what `require_module_admin` now reads.

Ask 4.3 Q3 answered the separation-of-duties question in advance: "Analyst can
approve it themselves." So there is no different-person rule here.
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
from learning.policy import (
    LEARNING_SWITCH_LOCATION,
    LearningLoopDisabled,
    learning_loop_enabled,
)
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
    created_by_name: str | None
    reviewed_by_name: str | None
    reviewed_at: datetime | None
    created_at: datetime


class CandidateEffectOut(BaseModel):
    """What approving (and publishing) one candidate does to one check.

    ``rendered_example`` is this candidate alone, as ``sets.render_examples``
    writes it. ``prompt_slot`` is the whole examples slot the check would be
    given afterwards — the active set's members plus this one, inside the
    fence — from ``check_shared.render_examples_slot``, the same function the
    runner's prompt goes through. ``de_identified`` says whether the text
    shown is already what would be published (cleared at intake) or would
    first pass the PHI gate at approval, which can change it.
    """

    model_config = ConfigDict(extra="forbid")

    candidate_id: str
    check_id: str
    check_label: str
    prompt_id: str | None
    example_number: int
    rendered_example: str
    prompt_slot: str
    active_example_count: int
    active_version: str | None
    de_identified: bool


class PublishableOut(BaseModel):
    """One check's standing: how many approvals are waiting to go live."""

    model_config = ConfigDict(extra="forbid")

    check_id: str
    check_label: str
    unpublished_approved: int
    active_version: str | None
    active_example_count: int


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


def _check_label(check_id: str | None) -> str:
    from llm.prompts.check_shared import CHECK_PROMPTS

    module = CHECK_PROMPTS.get(check_id or "")
    return str(getattr(module, "CHECK_LABEL", check_id or "")) if module else (check_id or "")


def _prompt_id(check_id: str | None) -> str | None:
    from llm.prompts.check_shared import CHECK_PROMPTS

    module = CHECK_PROMPTS.get(check_id or "")
    return str(getattr(module, "PROMPT_ID", "")) or None if module else None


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
                "Calibration examples are switched off, so an analyst's "
                "correction stays with the submission it was written about. "
                "A system administrator can turn the loop on under "
                f"{LEARNING_SWITCH_LOCATION}; corrections then arrive here "
                "for approval."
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


@router.get("/candidates/{candidate_id}/effect", response_model=CandidateEffectOut)
def candidate_effect(
    candidate_id: str,
    session: Annotated[Session, Depends(get_session)],
) -> CandidateEffectOut:
    """How this candidate will be integrated, as the text the check receives.

    Rendered with the same two functions the product uses — ``render_examples``
    at publish and ``render_examples_slot`` at prompt time — so the screen
    cannot show something other than what the model would be given.
    """
    candidate = session.get(ExampleCandidate, candidate_id)
    if candidate is None:
        raise HTTPException(status_code=404, detail=f"no candidate {candidate_id!r}")
    if not candidate.check_id:
        raise HTTPException(
            status_code=422,
            detail="this candidate names no check, so there is nothing to inject it into",
        )
    from llm.prompts.check_shared import render_examples_slot

    live = sets_mod.active_members(session, candidate.check_id)
    already_live = any(m.id == candidate.id for m in live)
    after = live if already_live else [*live, candidate]
    active = sets_mod.active_set_for(session, candidate.check_id)
    return CandidateEffectOut(
        candidate_id=candidate.id,
        check_id=candidate.check_id,
        check_label=_check_label(candidate.check_id),
        prompt_id=_prompt_id(candidate.check_id),
        example_number=next(i for i, m in enumerate(after) if m.id == candidate.id) + 1,
        rendered_example=sets_mod.render_examples([candidate]),
        prompt_slot=render_examples_slot(sets_mod.render_examples(after)),
        active_example_count=len(live),
        active_version=str(active.version) if active else None,
        de_identified=bool(candidate.phi_gate_passed),
    )


@router.get("/publishable", response_model=list[PublishableOut])
def publishable(
    session: Annotated[Session, Depends(get_session)],
) -> list[PublishableOut]:
    """Per check: approvals waiting to go live. Empty when nothing waits.

    Approval alone changes nothing the model is given; publishing does. This
    is what lets the screen say so with a number rather than a paragraph.
    """
    out: list[PublishableOut] = []
    for check_id in sets_mod.checks_with_unpublished_approvals(session):
        active = sets_mod.active_set_for(session, check_id)
        out.append(
            PublishableOut(
                check_id=check_id,
                check_label=_check_label(check_id),
                unpublished_approved=len(sets_mod.unpublished_approved(session, check_id)),
                active_version=str(active.version) if active else None,
                active_example_count=active.example_count if active else 0,
            )
        )
    return out


@router.post(
    "/sets/{check_id}/publish-approved", response_model=ExampleSetOut, status_code=201
)
def publish_approved(
    check_id: str,
    session: Annotated[Session, Depends(get_session)],
    user: Annotated[AuthUser, Depends(get_current_user)],
) -> ExampleSet:
    """Make every approved, unpublished candidate for a check live, keeping
    what the active set already carries. The step an approval implies."""
    try:
        example_set = sets_mod.publish_approved(
            session, check_id=check_id, user_id=user.email, user_id_fk=user.id
        )
    except Exception as exc:
        session.rollback()
        raise _map_error(exc) from exc
    session.commit()
    session.refresh(example_set)
    return example_set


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
