"""The PI clarification letter — the other half of a clarification request.

An analyst can mark a finding `needs_pi_clarification` and write the question
(migration 0025). Until this module there was no way to *ask* it: the question
sat in a database column and the submission sat with it.

Two ways to send it, analyst's choice, because they are different situations.
A quick question to a PI you already have on the phone wants the text box —
copy it, paste it into your own email, done. A submission with five open
questions across four checks wants a letter: one document, numbered, in the
IRB's register, that the PI can answer item by item and that the record shows
was issued.

Both draw on the same `clarification_request` text, so neither is a second
place to write the question down.

Draft-then-confirm is not relaxed here (CLAUDE.md). `draft_letter` writes
`confirmed_at = null`; `confirm_letter` is the only thing that stamps it, and
only that stamp makes the letter exportable.
"""

from __future__ import annotations

import hashlib
from datetime import datetime

from jinja2 import Environment, StrictUndefined
from sqlalchemy import select
from sqlalchemy.orm import Session

from attribution import actor_display_name
from config import get_settings
from db.models import (
    ClarificationLetter,
    Finding,
    FindingStatus,
    Study,
    Submission,
    User,
)
from letters.generator import LetterError, _load_template, irb_number

TEMPLATE_ID = "pi_clarification"

#: StrictUndefined so a token the template needs and the builder forgot is a
#: render error, not a silently blank line in a letter that goes to a PI.
_env = Environment(undefined=StrictUndefined, trim_blocks=True, lstrip_blocks=True)


class NoOpenQuestions(LetterError):
    """There is nothing to ask.

    Not an internal error — the analyst clicked "draft the letter" before
    marking any finding `needs_pi_clarification`. Surfaced as a 409 so the UI
    can say which step is missing.
    """


def open_questions(session: Session, submission_id: str) -> list[Finding]:
    """Findings awaiting a PI answer, in check order.

    `needs_pi_clarification` is the one non-terminal disposition: it means the
    analyst has stopped and is waiting on the investigator. That is exactly
    the set a clarification letter asks about.
    """
    return list(
        session.scalars(
            select(Finding)
            .where(
                Finding.submission_id == submission_id,
                Finding.status == FindingStatus.NEEDS_PI_CLARIFICATION.value,
            )
            .order_by(Finding.created_at, Finding.id)
        ).all()
    )


def _render_questions(findings: list[Finding]) -> str:
    """The numbered question list, as markdown.

    Each item is the analyst's own words. The finding text is NOT included:
    it is the internal statement of a possible deficiency, written for the
    Board, and a submission under review has not been found deficient. What
    the investigator gets is the question.
    """
    lines: list[str] = []
    for i, f in enumerate(findings, start=1):
        question = (f.clarification_request or "").strip()
        lines.append(f"{i}. {question}")
    return "\n\n".join(lines)


def _analyst_name(session: Session, user_id: str | None) -> str:
    if user_id:
        user = session.get(User, user_id)
        if user:
            return user.display_name or user.email
    return "IRB Analyst"


def build_tokens(
    session: Session,
    submission_id: str,
    findings: list[Finding],
    *,
    user_id: str | None = None,
    now: datetime | None = None,
) -> dict:
    """Assemble the template tokens.

    ``now`` is injectable so a render is reproducible; the values are
    persisted on the row, so what the PI received stays readable later even if
    the study record changes underneath it.
    """
    sub = session.get(Submission, submission_id)
    study = session.get(Study, sub.study_id) if sub else None
    today = now or datetime.utcnow()
    return {
        "submission_id": submission_id,
        # The same function `letters.generator` uses, so the two letters a
        # PI receives on one submission carry the same number.
        "irb_number": irb_number(study, submission_id),
        "pi_name": (study.pi_name if study else None) or "Principal Investigator",
        "pi_address": None,
        "study_title": (study.title if study else None) or "(untitled study)",
        "request_date": today.strftime("%B %-d, %Y"),
        "analyst_name": _analyst_name(session, user_id),
        "questions": _render_questions(findings),
        "question_count": len(findings),
    }


def render_markdown(
    session: Session,
    submission_id: str,
    *,
    user_id: str | None = None,
    now: datetime | None = None,
) -> tuple[str, dict, list[Finding]]:
    findings = open_questions(session, submission_id)
    if not findings:
        raise NoOpenQuestions(
            f"submission {submission_id} has no findings awaiting PI "
            "clarification; there is nothing to ask"
        )
    _, body = _load_template(TEMPLATE_ID)
    tokens = build_tokens(session, submission_id, findings, user_id=user_id, now=now)
    return _env.from_string(body).render(**tokens), tokens, findings


def draft_letter(
    session: Session,
    submission_id: str,
    *,
    user_id: str | None = None,
    now: datetime | None = None,
) -> ClarificationLetter:
    """Render and persist a DRAFT (``confirmed_at`` null).

    Re-drafting replaces any existing draft for the submission. A draft is a
    snapshot of the open questions at a moment; once the analyst adds a
    question, the old draft describes a set that no longer exists, and keeping
    it would mean two drafts and a choice nobody should have to make.
    Confirmed letters are never touched — those were issued.
    """
    markdown, tokens, findings = render_markdown(
        session, submission_id, user_id=user_id, now=now
    )
    for old in session.scalars(
        select(ClarificationLetter).where(
            ClarificationLetter.submission_id == submission_id,
            ClarificationLetter.confirmed_at.is_(None),
        )
    ).all():
        session.delete(old)

    letter = ClarificationLetter(
        submission_id=submission_id,
        template_id=TEMPLATE_ID,
        rendered_markdown=markdown,
        token_values=tokens,
        finding_ids=[f.id for f in findings],
        confirmed_at=None,
    )
    session.add(letter)
    session.flush()
    return letter


def confirm_letter(
    session: Session, letter: ClarificationLetter, *, user_id: str | None = None
) -> ClarificationLetter:
    """Issue the letter: persist the blob and stamp ``confirmed_at``.

    The caller owns the commit and the audit event. Re-confirming is refused
    — a letter is issued once, and a second stamp would move the date on a
    document the PI already has.
    """
    if letter.confirmed_at is not None:
        raise LetterError("letter is already confirmed; it was issued once")

    storage = get_settings().storage_dir / "letters"
    storage.mkdir(parents=True, exist_ok=True)
    sha = hashlib.sha256(letter.rendered_markdown.encode("utf-8")).hexdigest()
    (storage / f"{sha}.md").write_text(letter.rendered_markdown)
    letter.blob_ref = f"letters/{sha}.md"
    letter.confirmed_at = datetime.utcnow()
    letter.confirmed_by = user_id
    letter.confirmed_by_name = actor_display_name(session, user_id)
    session.flush()
    return letter
