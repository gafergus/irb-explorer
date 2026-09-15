"""Analyst corrections become pending candidates, de-identified on the way in.

The SME's 2026-09-14 ask (see ``learning.policy``): administrators should be
able to integrate *some* analyst corrections, and "see what was done and how
it will be integrated". This module is the first half — what was done. Two
kinds of analyst act are a correction of the model:

- a finding disposition of ``modify`` — the analyst rewrote what the model
  said (``review.decisions.decide_finding``);
- an applied steer — the analyst told the model what to reconsider and it
  re-ran (``feedback.service.rerun_with_steer``).

Each becomes ONE pending ``example_candidate`` whose ``situation`` is what the
model said and whose ``correct_behavior`` is what the analyst changed it to,
verbatim. Nothing here approves anything: the candidate waits for an IRB
Review admin, who sees the exact prompt text approving it would produce
(``api/admin/learning.py::candidate_effect``) before deciding.

**This is the only writer for that path.** :func:`propose_from_correction` is
the one function that turns an analyst act into a candidate row; the two
``propose_after_*`` entry points build the correction and hand it over. A
second writer would be a second place to forget the gate below.

**The PHI gate runs at intake, not only at approval.** ``candidates.py``
stores a hand-written candidate as typed and de-identifies it when approved,
because a reviewer needs to read what the analyst meant. That is defensible
for prose an admin wrote into an admin form. It is not defensible for prose
lifted automatically off a finding — a rewritten finding may quote the
protocol, and an intake that stored it as-is would put un-redacted text in a
table every candidate list renders. So the same Presidio + LLM verification
gate promotion uses runs here first, only the redacted text is stored, and a
correction the gate cannot clear is recorded as a **refused** candidate:
status ``rejected``, ``phi_gate_passed = False``, the text replaced by a
placeholder, and ``phi_gate_note`` saying why. The row exists so the admin can
see a correction was made and could not be taken; the words are not in it.

**Sessions.** The gate makes an LLM call through the gateway, which opens and
commits its own session. Running it inside a caller's open write transaction
would deadlock SQLite (``feedback.service`` documents the same constraint), so
:func:`propose_from_correction` owns its sessions and the callers invoke it
**after** their own commit. Both callers also treat a failure here as a log
line, never as a failure of the analyst's action: the disposition or steer is
already recorded and is the thing that matters.

Only review checks have an examples slot (``check_shared.render_user_prompt``),
so a steer on a jurisdictional gate or a triage classification produces no
candidate — there is nothing to inject it into, and a queue entry that could
never be published would be noise.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from sqlalchemy import select

from attribution import actor_display_name
from audit.log import record_event
from db.models import (
    CandidateKind,
    CandidateStatus,
    ElementFeedback,
    ElementType,
    ExampleCandidate,
    Finding,
    FindingStatus,
    ReviewCheck,
    ReviewOutcome,
)
from db.session import SessionLocal
from learning.candidates import create_candidate
from learning.policy import learning_loop_enabled
from learning.promotion import PHIGateBlocked, run_phi_gate

log = logging.getLogger(__name__)

CorrectionSource = Literal["disposition", "steer"]

#: What a refused candidate stores in place of the analyst's words. The row
#: says a correction happened and could not be taken; it does not say what
#: the correction was.
WITHHELD_TEXT = "[withheld: de-identification could not be verified]"

#: Reason code → the kind of miscalibration it names. ``analyst_judgment`` and
#: ``evidence_insufficient`` say nothing about the direction of the error, so
#: they fall through to the default.
_REASON_TO_KIND: dict[str, CandidateKind] = {
    "false_positive": CandidateKind.FALSE_POSITIVE,
    "local_policy": CandidateKind.KB_GAP,
}

_SEVERITY_OF_OUTCOME: dict[str, str] = {
    ReviewOutcome.FAIL_MAJOR.value: "major",
    ReviewOutcome.FAIL_MINOR.value: "minor",
}


@dataclass(frozen=True, slots=True)
class AnalystCorrection:
    """One analyst act, reduced to what the model said and what the analyst
    said instead. Both texts are still as written — the gate has not run."""

    source: CorrectionSource
    check_id: str
    element_type: ElementType
    kind: CandidateKind
    model_said: str
    analyst_said: str
    submission_id: str
    source_feedback_id: str | None = None


# --- building a correction ---------------------------------------------------


def _check_label(check_id: str) -> str:
    from llm.prompts.check_shared import CHECK_PROMPTS

    module = CHECK_PROMPTS.get(check_id)
    return str(getattr(module, "CHECK_LABEL", check_id)) if module else check_id


def describe_model_output(
    *,
    check_id: str,
    outcome: str | None,
    finding_text: str | None,
    evidence_excerpt: str | None,
    reasoning: str | None = None,
) -> str:
    """The model's answer as one paragraph, quoting it rather than summarising.

    One paragraph because ``sets.render_examples`` indents the situation under
    a label; a multi-line situation would break that shape in the prompt.
    """
    label = _check_label(check_id)
    parts: list[str] = [f'On "{label}" the model returned {outcome or "no outcome"}']
    text = " ".join((finding_text or reasoning or "").split())
    if text:
        parts[0] += f": {text}"
    evidence = " ".join((evidence_excerpt or "").split())
    if evidence:
        parts.append(f'Evidence quoted: "{evidence}"')
    return " ".join(p.rstrip(".") + "." for p in parts)


def _kind_for(reason_code: str | None, *, severity_changed: bool) -> CandidateKind:
    if reason_code in _REASON_TO_KIND:
        return _REASON_TO_KIND[reason_code]
    if severity_changed:
        return CandidateKind.SEVERITY
    return CandidateKind.STYLE


def correction_from_finding(session: Any, finding: Finding) -> AnalystCorrection | None:
    """A ``modified`` finding as a correction, or None if it is not one."""
    if finding.status != FindingStatus.MODIFIED.value:
        return None
    analyst_said = (finding.modified_text or "").strip()
    if not analyst_said:
        return None

    check = session.scalars(
        select(ReviewCheck).where(
            ReviewCheck.submission_id == finding.submission_id,
            ReviewCheck.check_id == finding.check_id,
        )
    ).first()
    outcome = check.outcome if check else None
    original_severity = _SEVERITY_OF_OUTCOME.get(outcome or "", finding.severity)
    return AnalystCorrection(
        source="disposition",
        check_id=finding.check_id,
        element_type=ElementType.FINDING,
        kind=_kind_for(
            finding.analyst_reason_code,
            severity_changed=finding.severity != original_severity,
        ),
        model_said=describe_model_output(
            check_id=finding.check_id,
            outcome=outcome or f"a {original_severity} finding",
            finding_text=finding.finding_text,
            evidence_excerpt=finding.evidence_excerpt,
        ),
        analyst_said=analyst_said,
        submission_id=finding.submission_id,
    )


def correction_from_steer(
    session: Any, feedback: ElementFeedback, prior_output: dict[str, Any]
) -> AnalystCorrection | None:
    """An applied steer as a correction, or None when there is nothing to
    inject it into (only review checks carry an examples slot)."""
    element_type = ElementType(feedback.element_type)
    if element_type not in (ElementType.REVIEW_CHECK, ElementType.FINDING):
        return None
    analyst_said = (feedback.feedback_text or "").strip()
    if not analyst_said:
        return None

    from feedback.registry import resolve

    row = resolve(session, element_type, feedback.element_id)
    check_id = getattr(row, "check_id", None)
    if not check_id:
        return None

    codes = list(feedback.reason_codes or [])
    kind = next(
        (_REASON_TO_KIND[c] for c in codes if c in _REASON_TO_KIND),
        CandidateKind.STYLE,
    )
    return AnalystCorrection(
        source="steer",
        check_id=check_id,
        element_type=element_type,
        kind=kind,
        model_said=describe_model_output(
            check_id=check_id,
            outcome=prior_output.get("outcome"),
            finding_text=prior_output.get("finding_text"),
            evidence_excerpt=prior_output.get("evidence_excerpt"),
            reasoning=prior_output.get("reasoning"),
        ),
        analyst_said=analyst_said,
        submission_id=feedback.submission_id,
        source_feedback_id=feedback.id,
    )


# --- the writer ---------------------------------------------------------------


def _existing_duplicate(
    session: Any, correction: AnalystCorrection, situation: str, behavior: str
) -> ExampleCandidate | None:
    """The same correction already queued or approved. A reopened finding
    re-modified to the same words is one correction, not two."""
    return session.scalars(
        select(ExampleCandidate).where(
            ExampleCandidate.check_id == correction.check_id,
            ExampleCandidate.situation == situation,
            ExampleCandidate.correct_behavior == behavior,
            ExampleCandidate.status.in_(
                [CandidateStatus.PENDING.value, CandidateStatus.APPROVED.value]
            ),
        )
    ).first()


def _record_refusal(
    correction: AnalystCorrection,
    reason: str,
    *,
    user_id: str | None,
    user_id_fk: str | None,
) -> ExampleCandidate:
    """A correction the gate would not clear. The row records that it
    happened and why; the analyst's words are not in it."""
    with SessionLocal() as session:
        candidate = ExampleCandidate(
            source_feedback_id=correction.source_feedback_id,
            check_id=correction.check_id,
            element_type=correction.element_type.value,
            kind=correction.kind.value,
            situation=WITHHELD_TEXT,
            correct_behavior=WITHHELD_TEXT,
            status=CandidateStatus.REJECTED.value,
            phi_gate_passed=False,
            phi_gate_note=(
                f"refused at intake ({correction.source}): {reason}"
            )[:500],
            reviewed_at=datetime.utcnow(),
            created_by=user_id_fk,
            created_by_name=actor_display_name(session, user_id_fk),
        )
        session.add(candidate)
        session.flush()
        record_event(
            event_type="learning.candidate_phi_blocked",
            submission_id=correction.submission_id,
            user_id=user_id,
            user_id_fk=user_id_fk,
            payload={
                "candidate_id": candidate.id,
                "check_id": correction.check_id,
                "source": correction.source,
            },
            session=session,
        )
        session.commit()
        session.refresh(candidate)
        session.expunge(candidate)
        return candidate


def propose_from_correction(
    correction: AnalystCorrection,
    *,
    user_id: str | None = None,
    user_id_fk: str | None = None,
) -> ExampleCandidate | None:
    """Turn one analyst correction into a pending candidate. Owns its sessions.

    Returns None when the loop is off — an analyst's disposition is not an
    error because learning is disabled. Returns the existing row when the same
    correction is already queued. Otherwise runs the PHI gate on both texts,
    stores only what it cleared, and returns the new pending candidate; a
    correction the gate refuses comes back as a ``rejected`` row whose
    ``phi_gate_note`` says why (see the module docstring).
    """
    if not learning_loop_enabled():
        return None

    try:
        cleared = run_phi_gate(
            situation=correction.model_said,
            correct_behavior=correction.analyst_said,
        )
    except PHIGateBlocked as exc:
        log.warning(
            "learning intake: %s correction on %s refused by the PHI gate",
            correction.source,
            correction.check_id,
        )
        return _record_refusal(
            correction, str(exc), user_id=user_id, user_id_fk=user_id_fk
        )

    with SessionLocal() as session:
        duplicate = _existing_duplicate(
            session, correction, cleared.situation, cleared.correct_behavior
        )
        if duplicate is not None:
            session.expunge(duplicate)
            return duplicate

        candidate = create_candidate(
            session,
            element_type=correction.element_type,
            kind=correction.kind,
            situation=cleared.situation,
            correct_behavior=cleared.correct_behavior,
            check_id=correction.check_id,
            source_feedback_id=correction.source_feedback_id,
            user_id=user_id,
            user_id_fk=user_id_fk,
            source=correction.source,
        )
        candidate.phi_gate_passed = True
        candidate.phi_gate_note = f"{cleared.note} (at intake)"
        session.commit()
        session.refresh(candidate)
        session.expunge(candidate)
        return candidate


# --- entry points for the two callers ----------------------------------------
#
# Both are "never raise": the analyst's act is already committed and must not
# be reported as failed because a candidate could not be queued. Both are
# also cheap when the loop is off — one settings read, no query — so the
# callers need no guard of their own.


def propose_after_disposition(
    *,
    finding_id: str,
    user_id: str | None = None,
    user_id_fk: str | None = None,
) -> ExampleCandidate | None:
    """Called by the disposition route after its commit."""
    try:
        if not learning_loop_enabled():
            return None
        with SessionLocal() as session:
            finding = session.get(Finding, finding_id)
            if finding is None:
                return None
            correction = correction_from_finding(session, finding)
        if correction is None:
            return None
        return propose_from_correction(
            correction, user_id=user_id, user_id_fk=user_id_fk
        )
    except Exception:  # noqa: BLE001 — see the section comment
        log.exception("learning intake failed for finding %s", finding_id)
        return None


def propose_after_steer(
    *,
    feedback_id: str,
    prior_output: dict[str, Any],
    user_id: str | None = None,
    user_id_fk: str | None = None,
) -> ExampleCandidate | None:
    """Called by ``rerun_with_steer`` after its final commit. ``prior_output``
    is the snapshot the steer was written against — what the model said
    BEFORE the analyst corrected it."""
    try:
        if not learning_loop_enabled():
            return None
        with SessionLocal() as session:
            feedback = session.get(ElementFeedback, feedback_id)
            if feedback is None:
                return None
            correction = correction_from_steer(session, feedback, prior_output)
        if correction is None:
            return None
        return propose_from_correction(
            correction, user_id=user_id, user_id_fk=user_id_fk
        )
    except Exception:  # noqa: BLE001 — see the section comment
        log.exception("learning intake failed for feedback %s", feedback_id)
        return None


__all__ = [
    "WITHHELD_TEXT",
    "AnalystCorrection",
    "correction_from_finding",
    "correction_from_steer",
    "describe_model_output",
    "propose_after_disposition",
    "propose_after_steer",
    "propose_from_correction",
]
