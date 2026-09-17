"""Element-level feedback, steer-and-rerun, and dictation endpoints.

    POST   /api/submissions/{sid}/feedback                     → 201 FeedbackOut
    POST   /api/submissions/{sid}/feedback/{fid}/rerun         → 200 RevisionOut
    GET    /api/submissions/{sid}/elements/{type}/{id}/history → 200 ElementHistory
    POST   /api/submissions/{sid}/feedback/transcribe          → 200 TranscriptOut
    GET    /api/feedback/capabilities                          → 200 CapabilitiesOut

The service layer only flushes; this router owns the commit — the same split the
review and determination routers use.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from auth.dependency import AuthUser, get_current_user
from db.models import ElementFeedback, ElementRevision, ElementType, InputMode, Submission
from db.session import get_session
from feedback import service
from feedback.registry import (
    ElementNotFound,
    ElementTypeUnsupported,
    is_rerunnable,
)
from feedback.transcribe import (
    TranscriptionError,
    TranscriptionUnavailable,
    dictation_capability,
    transcribe_audio,
)
from upload_limits import MAX_AUDIO_BYTES
from uploads import UploadRejectedError, read_capped, safe_filename

router = APIRouter(prefix="/api", tags=["feedback"], dependencies=[Depends(get_current_user)])


# --- schemas ----------------------------------------------------------------


class FeedbackIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    element_type: ElementType
    element_id: str
    element_locator: str = ""
    reason_codes: list[str] = Field(default_factory=list)
    # Analyst prose. Product content, local only — it never enters the signal
    # stream, and there is no field on the signal event that could hold it.
    feedback_text: str | None = None
    input_mode: InputMode = InputMode.TYPED
    request_rerun: bool = False


class FeedbackOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    element_type: str
    element_id: str
    element_locator: str
    round: int
    reason_codes: list[str]
    feedback_text: str | None
    input_mode: str
    steer_applied: bool
    rerun_llm_call_id: str | None
    created_at: object


class ElementRevisionOut(BaseModel):
    """One version of an element's output.

    Named ElementRevisionOut, not RevisionOut: the determination router already
    exposes a RevisionOut (a PI revision cycle), and two schemas sharing a name
    make OpenAPI mint `api__feedback__RevisionOut`, which is then what the
    frontend has to import.
    """

    model_config = ConfigDict(from_attributes=True)

    id: str
    revision: int
    payload: dict
    llm_call_id: str | None
    prompt_version: str | None
    steer_hash: str | None
    feedback_id: str | None
    is_current: bool
    created_at: object


class ElementHistory(BaseModel):
    """Everything an analyst needs to compare v1 against vN.

    ``rerunnable`` tells the UI whether to offer the steer control at all, so
    the button state and the server's behaviour cannot drift apart.
    """

    element_type: str
    element_id: str
    element_locator: str
    rerunnable: bool
    max_steer_rounds: int
    current_revision: int
    revisions: list[ElementRevisionOut]
    feedback: list[FeedbackOut]


class TranscriptOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str
    duration_ms: int
    model: str
    pack_version: str


class CapabilitiesOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dictation_available: bool
    reason: str
    model: str | None = None


# --- helpers ----------------------------------------------------------------


def _require_submission(session: Session, submission_id: str) -> Submission:
    sub = session.get(Submission, submission_id)
    if sub is None:
        raise HTTPException(status_code=404, detail=f"submission {submission_id} not found")
    return sub


def _map_error(exc: Exception) -> HTTPException:
    if isinstance(exc, ElementNotFound):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, service.ElementLockedError):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, service.SteerRoundsExhaustedError):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, (service.SteerNotSupportedError, ElementTypeUnsupported)):
        return HTTPException(status_code=422, detail=str(exc))
    return HTTPException(status_code=422, detail=str(exc))


# --- routes -----------------------------------------------------------------


@router.post(
    "/submissions/{submission_id}/feedback",
    response_model=FeedbackOut,
    status_code=201,
)
def post_feedback(
    submission_id: str,
    body: FeedbackIn,
    session: Annotated[Session, Depends(get_session)],
    user: Annotated[AuthUser, Depends(get_current_user)],
) -> ElementFeedback:
    """Record feedback. Optionally re-run the element with it as a steer."""
    _require_submission(session, submission_id)
    try:
        feedback = service.record_feedback(
            session,
            element_type=body.element_type,
            element_id=body.element_id,
            element_locator=body.element_locator,
            reason_codes=body.reason_codes,
            feedback_text=body.feedback_text,
            input_mode=body.input_mode,
            submission_id=submission_id,
            user_id=user.email,
            user_id_fk=user.id,
        )
    except Exception as exc:
        session.rollback()
        raise _map_error(exc) from exc
    # Commit the feedback BEFORE any re-run: rerun_with_steer owns its own
    # sessions (llm.client.call commits inside), so holding this transaction
    # across it would deadlock SQLite. It also means a failed re-run leaves the
    # feedback recorded, which is the right outcome — the analyst said
    # something and it should not be lost because a provider call failed.
    session.commit()
    feedback_id = feedback.id
    if body.request_rerun:
        try:
            service.rerun_with_steer(
                feedback_id=feedback_id, user_id=user.email, user_id_fk=user.id
            )
        except Exception as exc:
            raise _map_error(exc) from exc
    session.expire_all()
    return session.get(ElementFeedback, feedback_id)


@router.post(
    "/submissions/{submission_id}/feedback/{feedback_id}/rerun",
    response_model=ElementRevisionOut,
)
def post_rerun(
    submission_id: str,
    feedback_id: str,
    session: Annotated[Session, Depends(get_session)],
    user: Annotated[AuthUser, Depends(get_current_user)],
) -> ElementRevision:
    """Re-run an element with previously-recorded feedback as the steer."""
    _require_submission(session, submission_id)
    try:
        return service.rerun_with_steer(
            feedback_id=feedback_id, user_id=user.email, user_id_fk=user.id
        )
    except Exception as exc:
        raise _map_error(exc) from exc


@router.get(
    "/submissions/{submission_id}/elements/{element_type}/{element_id}/history",
    response_model=ElementHistory,
)
def get_history(
    submission_id: str,
    element_type: ElementType,
    element_id: str,
    session: Annotated[Session, Depends(get_session)],
    element_locator: str = "",
) -> ElementHistory:
    _require_submission(session, submission_id)
    revisions = service.revisions_for(
        session,
        element_type=element_type,
        element_id=element_id,
        element_locator=element_locator,
    )
    feedback = service.feedback_for(
        session,
        element_type=element_type,
        element_id=element_id,
        element_locator=element_locator,
    )
    return ElementHistory(
        element_type=element_type.value,
        element_id=element_id,
        element_locator=element_locator,
        rerunnable=is_rerunnable(element_type),
        max_steer_rounds=service.max_steer_rounds(),
        current_revision=max((r.revision for r in revisions), default=0),
        revisions=[ElementRevisionOut.model_validate(r) for r in revisions],
        feedback=[FeedbackOut.model_validate(f) for f in feedback],
    )


@router.get("/feedback/capabilities", response_model=CapabilitiesOut)
def get_capabilities() -> CapabilitiesOut:
    """Whether dictation can actually run right now.

    The mic button reads this rather than guessing, so a disabled button and a
    422 from the transcribe endpoint can never disagree — the same pattern as
    the audit export-capability probe.
    """
    cap = dictation_capability()
    return CapabilitiesOut(
        dictation_available=cap.available, reason=cap.reason, model=cap.model
    )


@router.post(
    "/submissions/{submission_id}/feedback/transcribe",
    response_model=TranscriptOut,
)
def post_transcribe(
    submission_id: str,
    session: Annotated[Session, Depends(get_session)],
    user: Annotated[AuthUser, Depends(get_current_user)],
    audio: Annotated[UploadFile, File()],
) -> TranscriptOut:
    """Transcribe dictated audio locally. The audio is never persisted.

    Returns the transcript for the analyst to edit before submitting — they own
    the final words either way, which is why ``InputMode`` distinguishes
    ``dictated`` from ``dictated_edited``.
    """
    _require_submission(session, submission_id)
    try:
        data = read_capped(audio.file, MAX_AUDIO_BYTES, label="audio upload")
        result = transcribe_audio(
            data,
            filename=safe_filename(audio.filename, fallback="audio.webm"),
            submission_id=submission_id,
            user_id=user.email,
            session=session,
        )
    except UploadRejectedError as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    except TranscriptionUnavailable as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except TranscriptionError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    session.commit()
    return TranscriptOut(
        text=result.text,
        duration_ms=result.duration_ms,
        model=result.model,
        pack_version=result.pack_version,
    )


__all__ = ["router"]
