"""Draft stipulations from the confirmed Stage 4 findings.

Built 2026-08-15 to close the second half of the SME's regression report
(final answer packet, ask 1.1):

    "the tool did not evaluate the test protocol for ANY of the .111
    criteria. It also did not generate any draft stipulations. In order to
    craft stipulations that are based on regulatory findings, the tool should
    be evaluating every single submission against the IRB criteria for
    approval at 45 CFR 46.111."

The first half is `review/routing.py`. This is the second: a stipulation is
what a finding becomes when it is addressed to the investigator, so every kept
finding produces one draft.

**These are drafts.** Nothing here writes a `Stipulation` row and nothing here
reaches a letter. The analyst reviews, edits and confirms each one, and the
confirmed text is what `determination/workflow.py` persists — the
draft-then-confirm rule in CLAUDE.md is not relaxed by making the first draft
cheaper to produce. A draft the analyst never confirms simply never exists.

**No LLM call.** Drafting is a deterministic transform of the finding the
analyst already dispositioned. Sending the finding back to a model to be
reworded would put a second, unreviewed generation between the evidence and
the investigator, and would need its own audit row to say so. The register
comes from the SME's four exemplars in `letters/stipulation_conventions.py`;
the substance comes from the finding.

Ordering follows `review.routing.CHECKS_111` — the (a)(1)–(7)+(b) order of the
regulation — then the pathway checks, then anything else. A letter that walks
the criteria in the regulation's own order is easier to check against it.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from corpus.loader import SectionNotFound, citation_label
from db.models import Finding, FindingStatus, ReviewCheck
from review.constants import REQUIRED_DOCS_CHECK_ID
from review.routing import CHECKS_111

#: A finding earns a stipulation unless the analyst rejected it. Matches
#: ``determination.workflow._KEPT_STATUSES`` — the same findings that drive the
#: suggested outcome are the ones that become stipulations, so the letter can
#: never disagree with the determination that produced it.
_KEPT_STATUSES: frozenset[str] = frozenset(
    {
        FindingStatus.ACCEPTED.value,
        FindingStatus.MODIFIED.value,
        FindingStatus.NEEDS_PI_CLARIFICATION.value,
    }
)

#: Check order for the drafted list: the § 46.111 criteria in regulation
#: order, then pathway eligibility, then anything unrecognised (sorted, so the
#: output is stable).
_CHECK_ORDER: tuple[str, ...] = CHECKS_111 + (
    "exempt_eligibility",
    "limited_irb_review",
    "expedited_eligibility",
    REQUIRED_DOCS_CHECK_ID,
)


@dataclass(frozen=True)
class DraftStipulation:
    """One proposed stipulation, before any analyst has seen it.

    ``text`` is a starting point, not an output. ``source_check_id`` and
    ``source_finding_id`` are what let the console show the analyst which
    finding a draft came from, so editing it is an informed act.
    """

    seq: int
    text: str
    citation_section_id: str | None
    citation: str
    source_check_id: str
    source_finding_id: str | None
    severity: str


def _order_key(check_id: str) -> tuple[int, str]:
    try:
        return (_CHECK_ORDER.index(check_id), "")
    except ValueError:
        return (len(_CHECK_ORDER), check_id)


def _resolve_citation(section_id: str | None) -> str:
    """Human citation, or "—" when the finding carries none.

    A section that does not resolve is hard constraint #1's problem, but this
    is draft-time: swallowing it here and letting the analyst see "—" is
    better than refusing to draft. The letter generator refuses to RENDER an
    unresolved citation (`letters/generator.py::_validate_citations`), which is
    the gate that matters.
    """
    if not section_id:
        return "—"
    try:
        return citation_label(section_id)
    except (SectionNotFound, FileNotFoundError):
        return "—"


def _finding_text(finding: Finding) -> str:
    """What the finding says — the analyst's edit where there is one.

    A modified finding is the analyst's own words about this deficiency and is
    strictly better input than the model's original.
    """
    text = (finding.modified_text or finding.finding_text or "").strip()
    return text


def _draft_text(finding: Finding) -> str:
    """Turn a finding into investigator-facing stipulation prose.

    The transform is deliberately light. Every one of the SME's four exemplars
    is "state the deficiency, then say what to do about it", so that is the
    shape: the finding supplies the deficiency and this adds the request. What
    it does NOT do is paraphrase the finding — an analyst who edits the draft
    should be editing their own words, not arguing with a rewrite.
    """
    body = _finding_text(finding)
    if not body:
        # A finding with no text is a data problem, not a stipulation. Say so
        # plainly rather than emitting an empty numbered line into a letter.
        return "Please address the deficiency recorded for this criterion."
    if not body.endswith((".", "?", "!")):
        body += "."
    # A finding that already asks for something (the analyst wrote it that
    # way, or it ends in a question) needs nothing appended.
    lowered = body.lower()
    if "please " in lowered or body.endswith("?"):
        return body
    return f"{body} Please revise the submission to address this and resubmit."


def draft_stipulations(
    session: Session, submission_id: str
) -> list[DraftStipulation]:
    """Propose one stipulation per kept Stage 4 finding.

    Returns an empty list when nothing was found or everything was rejected —
    which is the correct outcome for a submission heading to plain approval.

    The deterministic `required_docs` check contributes too: a missing
    required document is advisory at Stage 4 (SME ask 1.3: "Surface, not
    block") but it is exactly the kind of thing exemplar 4 is — *"The IFU for
    the device was not included in your submission. Please attach it for
    review."*
    """
    # Stage 4 findings only: a re-review of a PI response writes its own set
    # (`revision_id` set) and those are answers to stipulations, not sources.
    findings = (
        session.query(Finding)
        .filter_by(submission_id=submission_id, revision_id=None)
        .all()
    )
    kept = [f for f in findings if f.status in _KEPT_STATUSES]
    kept.sort(key=lambda f: (_order_key(f.check_id), f.created_at or ""))

    drafts: list[DraftStipulation] = []
    for finding in kept:
        drafts.append(
            DraftStipulation(
                seq=len(drafts) + 1,
                text=_draft_text(finding),
                citation_section_id=finding.citation_section_id,
                citation=_resolve_citation(finding.citation_section_id),
                source_check_id=finding.check_id,
                source_finding_id=finding.id,
                severity=finding.severity,
            )
        )

    missing_docs = _missing_documents_draft(session, submission_id, len(drafts) + 1)
    if missing_docs is not None:
        drafts.append(missing_docs)
    return drafts


def _missing_documents_draft(
    session: Session, submission_id: str, seq: int
) -> DraftStipulation | None:
    """A stipulation for missing required documents, or None.

    Reads the deterministic required-docs check rather than re-deriving the
    gap, so the draft and the screen agree.
    """
    check = (
        session.query(ReviewCheck)
        .filter_by(
            submission_id=submission_id,
            check_id=REQUIRED_DOCS_CHECK_ID,
            revision_id=None,
        )
        .one_or_none()
    )
    if check is None or check.outcome != "missing_required":
        return None
    # `reasoning` is the analyst-facing gap sentence the runner wrote; the
    # required_docs row has no finding_text (it never creates a Finding).
    detail = (check.reasoning or "").strip()
    text = detail or "Required documents were not included in your submission."
    if not text.endswith((".", "?", "!")):
        text += "."
    return DraftStipulation(
        seq=seq,
        text=f"{text} Please attach them for review.",
        citation_section_id=None,
        citation="—",
        source_check_id=REQUIRED_DOCS_CHECK_ID,
        source_finding_id=None,
        severity="major",
    )


__all__ = ["DraftStipulation", "draft_stipulations"]
