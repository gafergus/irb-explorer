"""What a new install still needs, read from live state.

"No one is sure how to use the app" — reported 2026-08-19. The desktop
first-run page (`/setup`) covers the admin account and the Anthropic key and
then stops, so everything after that was folklore: nobody knew a document
parser existed, or that the knowledge base returns nothing until an embedding
pack is installed.

This is deliberately NOT a wizard. A wizard runs once, in a fixed order, and a
step skipped at first launch is never offered again — which is exactly how the
ML packs became invisible. Every item here is derived from current state each
time it is asked for, so it stays honest: install a pack in six months and the
item ticks itself; delete one and it comes back.

Every incomplete item names the screen that fixes it. A checklist that tells
you something is missing without saying where to go is a complaint, not help.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from auth.dependency import AuthUser, get_current_user
from config import get_settings
from db.models import Study
from db.session import get_session

router = APIRouter(prefix="/api/onboarding", tags=["onboarding"])

#: Packs whose absence changes what the product can do, and the sentence that
#: says what is lost. Keyed by catalog id.
_PACK_CONSEQUENCE = {
    "docling-parser": (
        "Document parsing",
        "PDFs are read with the built-in parser. Installing this improves "
        "tables and scanned documents.",
    ),
    "embed-bge-small": (
        "Knowledge-base search",
        "Institution documents can be uploaded but searches return nothing "
        "until this is installed.",
    ),
    "whisper-small-en": (
        "Dictation",
        "Optional. Needed only if analysts want to dictate feedback.",
    ),
}


class OnboardingStep(BaseModel):
    """One thing that is either done or not, and where to go if not."""

    key: str
    title: str
    detail: str
    done: bool
    #: Frontend route that resolves it. Empty when nothing to link to.
    action_href: str = ""
    action_label: str = ""
    #: False for steps the product works without. Surfaced, not nagged about.
    required: bool = True


class OnboardingStatus(BaseModel):
    steps: list[OnboardingStep]
    complete: bool
    required_remaining: int


def _llm_step() -> OnboardingStep:
    """Whether the model can be called at all.

    Desktop keeps the key in a file outside the database (`desktop/
    config_store.py`) and also allows an explicit offline choice, which is a
    finished state rather than a missing one. A server deploy reads the
    environment instead.
    """
    settings = get_settings()
    if settings.resolved_auth_mode == "local":
        from desktop import config_store

        if config_store.is_offline():
            return OnboardingStep(
                key="llm",
                title="Language model",
                detail="Running offline — reviews that need the model are unavailable.",
                done=True,
                action_href="/admin",
                action_label="Add a key",
            )
        has_key = config_store.load_api_key() is not None
    else:
        has_key = bool(getattr(settings, "anthropic_api_key", "") or "")

    return OnboardingStep(
        key="llm",
        title="Language model",
        detail=(
            "An Anthropic API key is set."
            if has_key
            else "No API key. Reviews cannot run without one."
        ),
        done=has_key,
        action_href="/admin",
        action_label="Set the key",
    )


def _pack_steps() -> list[OnboardingStep]:
    from mlpacks.catalog import load_catalog
    from mlpacks.store import is_installed

    steps: list[OnboardingStep] = []
    for spec in load_catalog():
        title, detail = _PACK_CONSEQUENCE.get(
            spec.id, (spec.id, "Optional component.")
        )
        installed = is_installed(spec)
        steps.append(
            OnboardingStep(
                key=f"pack:{spec.id}",
                title=title,
                detail=("Installed." if installed else detail),
                done=installed,
                action_href="/admin",
                action_label="Install from file",
                # No pack is required to review a submission — the product
                # degrades rather than stopping. Saying otherwise would make
                # the checklist cry wolf.
                required=False,
            )
        )
    return steps


@router.get("/status", response_model=OnboardingStatus)
def status(
    _user: Annotated[AuthUser, Depends(get_current_user)],
    session: Session = Depends(get_session),
) -> OnboardingStatus:
    """The checklist, derived fresh. Never cached, never stored."""
    study_count = int(session.scalar(select(func.count(Study.id))) or 0)

    steps: list[OnboardingStep] = [
        OnboardingStep(
            key="account",
            title="Administrator account",
            detail="You are signed in.",
            done=True,
        ),
        _llm_step(),
        *_pack_steps(),
        OnboardingStep(
            key="first_study",
            title="First study",
            detail=(
                f"{study_count} stud{'y' if study_count == 1 else 'ies'} created."
                if study_count
                else "Create a study and attach its documents to begin a review."
            ),
            done=study_count > 0,
            action_href="/studies/new",
            action_label="New study",
        ),
    ]
    remaining = sum(1 for s in steps if s.required and not s.done)
    return OnboardingStatus(
        steps=steps,
        complete=all(s.done for s in steps),
        required_remaining=remaining,
    )
