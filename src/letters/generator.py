"""R6 — determination letter generator.

Assembles a determination letter from a Markdown+frontmatter template
(``src/letters/templates/``) plus deterministic tokens (study/submission facts,
corpus-resolved stipulation citations) and the analyst-authored ``rationale``.
Letters are written with ``confirmed_at = null`` (drafts); nothing issues a
letter until :func:`confirm_letter` (CLAUDE.md — letters are drafts until
confirmed). Every stipulation citation must resolve against the corpus loader
(hard constraint #1).
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta

import yaml
from jinja2 import Environment
from sqlalchemy.orm import Session

from attribution import attributed_name
from config import get_settings
from corpus.loader import SectionNotFound, citation_label, load_section
from db.models import (
    Determination,
    DeterminationLetter,
    Study,
    Submission,
)
from letters.stipulation_conventions import Stipulation as StipView
from letters.stipulation_conventions import render_stipulations
from resources import resource_root

TEMPLATE_DIR = resource_root() / "src" / "letters" / "templates"

OUTCOME_TEMPLATE = {
    "approved": "approved",
    "contingent": "contingent",
    "deferred": "deferred_disapproved",
    "disapproved": "deferred_disapproved",
}

_PATHWAY_LABEL = {
    "exempt": "Exempt",
    "expedited_other": "Expedited",
    "expedited_drug": "Expedited",
    "expedited_device": "Expedited",
    "convened_other": "Full Board (Convened)",
    "convened_drug": "Full Board (Convened)",
    "convened_device": "Full Board (Convened)",
}

_env = Environment(autoescape=False, trim_blocks=False, lstrip_blocks=False)


class LetterError(Exception):
    """Raised on an unknown outcome/template or an unresolved citation."""


def _load_template(template_id: str) -> tuple[dict, str]:
    path = TEMPLATE_DIR / f"{template_id}.md"
    if not path.exists():
        raise LetterError(f"letter template not found: {template_id}")
    raw = path.read_text()
    if raw.startswith("---"):
        _, front_raw, body = raw.split("---", 2)
        front = yaml.safe_load(front_raw) or {}
    else:
        front, body = {}, raw
    return front, body.lstrip("\n")


def _fmt_date(dt: datetime) -> str:
    return dt.strftime("%B %-d, %Y")


def _validate_citations(det: Determination) -> None:
    for stip in det.stipulations:
        if stip.citation_section_id:
            try:
                load_section(stip.citation_section_id)
            except SectionNotFound as exc:
                raise LetterError(
                    f"stipulation #{stip.seq} cites an unresolved section "
                    f"{stip.citation_section_id!r}"
                ) from exc


def _analyst_name(session: Session, det: Determination) -> str:
    """Who signs the letter.

    The snapshot written when the outcome was chosen comes first, and the
    live ``users`` row is only the fallback: a determination letter must
    still name the analyst who made the determination after that person has
    left the institution and their account is gone. "IRB Analyst" is the last
    resort, for a determination recorded before there were user accounts.
    """
    return attributed_name(det.decided_by_name, session, det.decided_by) or "IRB Analyst"


def irb_number(study: Study | None, submission_id: str) -> str:
    """The number the letter files the study under.

    The institution's own ``studies.protocol_number`` when it has one --
    that is what IRB staff call the study and what the queue shows, and a PI
    matching a letter to their records needs the same string (functional
    test W5, 2026-09-15: the letters carried the submission uuid instead).
    Otherwise the derived form the letters always used, so a study that
    predates the column, or was created without one, renders exactly as it
    did. Every letter derives it here, so the two a PI receives on one
    submission cannot disagree.
    """
    number = (study.protocol_number or "").strip() if study else ""
    return number or f"IRB-{submission_id[:8]}"


def build_tokens(
    session: Session, det: Determination, *, now: datetime | None = None
) -> dict:
    """Assemble the template token dict.

    ``now`` is injectable so a render is reproducible: every date token here is
    derived from it, and ``token_values`` is persisted on the letter row. The
    golden-file eval (``evals/letters/``) pins it; production passes nothing and
    gets ``utcnow()``.
    """
    sub = session.get(Submission, det.submission_id)
    study = session.get(Study, sub.study_id) if sub else None
    outcome = det.outcome or ""
    today = now or datetime.utcnow()
    review_type = (sub.triage_classification if sub else None) or ""

    tokens: dict = {
        "submission_id": (sub.id[:8] if sub else ""),
        "pi_name": (study.pi_name if study else ""),
        "study_title": (study.title if study else ""),
        "determination_date": _fmt_date(today),
        "analyst_name": _analyst_name(session, det),
        "pathway": _PATHWAY_LABEL.get(review_type, review_type or "—"),
        "rationale": det.rationale or "",
        "irb_number": irb_number(study, sub.id) if sub else "",
        "approved_documents": "the submitted study materials",
    }
    if outcome == "approved":
        tokens["approval_period_end"] = _fmt_date(today + timedelta(days=365))
    if outcome == "contingent":
        # Resolve the internal section ID to its human citation before it
        # reaches the PI. `_validate_citations` has already proven every one of
        # these loads, so this cannot fail here.
        stips = [
            StipView(
                seq=s.seq,
                text=s.text,
                citation=(
                    citation_label(s.citation_section_id)
                    if s.citation_section_id
                    else "—"
                ),
            )
            for s in sorted(det.stipulations, key=lambda x: x.seq)
        ]
        tokens["stipulations"] = render_stipulations(stips)
        tokens["stipulation_count"] = len(stips)
        tokens["response_due_date"] = _fmt_date(today + timedelta(days=30))
    if outcome in ("deferred", "disapproved"):
        tokens["outcome"] = outcome
        tokens["resubmission_due_date"] = _fmt_date(today + timedelta(days=60))
        tokens["reconsideration_window_days"] = 30
    return tokens


def render_letter_markdown(
    session: Session, det: Determination, *, now: datetime | None = None
) -> tuple[str, str, dict]:
    if det.outcome not in OUTCOME_TEMPLATE:
        raise LetterError(
            f"outcome {det.outcome!r} has no letter template (jurisdictional "
            "outcomes are issued at Stage 2)"
        )
    _validate_citations(det)
    template_id = OUTCOME_TEMPLATE[det.outcome]
    _, body = _load_template(template_id)
    tokens = build_tokens(session, det, now=now)
    markdown = _env.from_string(body).render(**tokens)
    return template_id, markdown, tokens


def generate_letter(session: Session, det: Determination) -> DeterminationLetter:
    """Render + persist a DRAFT letter (``confirmed_at`` null)."""
    template_id, markdown, tokens = render_letter_markdown(session, det)
    letter = DeterminationLetter(
        determination_id=det.id,
        template_id=template_id,
        rendered_markdown=markdown,
        token_values=tokens,
        confirmed_at=None,
    )
    session.add(letter)
    session.flush()
    return letter


def confirm_letter(session: Session, letter: DeterminationLetter) -> DeterminationLetter:
    """Confirm/issue a letter: re-validate citations, persist the blob, stamp
    ``confirmed_at``. The caller owns the commit + the audit event."""
    det = session.get(Determination, letter.determination_id)
    _validate_citations(det)
    storage = get_settings().storage_dir / "letters"
    storage.mkdir(parents=True, exist_ok=True)
    sha = hashlib.sha256(letter.rendered_markdown.encode("utf-8")).hexdigest()
    (storage / f"{sha}.md").write_text(letter.rendered_markdown)
    letter.blob_ref = f"letters/{sha}.md"
    letter.confirmed_at = datetime.utcnow()
    session.flush()
    return letter
