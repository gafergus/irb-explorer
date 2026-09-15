"""Recording analyst feedback, and re-running a check with an analyst steer.

Two write paths:

``record_feedback``
    Always available, on any element type. Stores reason codes plus optional
    prose, emits a content-free signal event when the element has an SME-
    ratified catalog id, and writes an audit event either way.

``rerun_with_steer``
    Only for element types with a repeatable LLM call behind them. Snapshots the
    current output as a revision, re-runs the same prompt module with the
    analyst's correction appended to the USER message, and updates the live
    stage row in place.

Why the live row is updated in place rather than versioned: every consumer
downstream (``review_completion_state``, ``_sync_finding``, ``suggest_outcome``,
and a long tail of ``one_or_none()`` queries) assumes exactly one row per
(submission, check). Making those tables multi-row would break three unique
constraints and every one of those queries. ``element_revisions`` carries the
history instead, and costs nothing downstream.

**The safety property.** Hard constraint #3 polices one direction: the machine
must not decide. Steer-rerun opens the inverse — an analyst who argues with the
model until it agrees, leaving an audit trail that credits the model with a
finding the analyst authored. Four mitigations, all required and all here:

1. a round cap (:data:`MAX_STEER_ROUNDS_CEILING`), which an institution may
   lift — see below;
2. ``element_revisions.revision`` and ``llm_calls.steer_round``, making the fact
   queryable rather than buried in a blob;
3. every version retained, including the original, so the sequence is
   reconstructable whatever the cap;
4. the prompt itself instructing the model to keep its outcome if it still
   believes it (``check_shared._STEER_FENCE``).

**The cap, and who sets it.** SME ask 4.1 Q3 (2026-08-15) asked whether two
re-runs was too few, about right, or too many, and the answer was "I don't see
a need to cap it at any number." The cap therefore moved from 2 to 5, and
``max_steer_rounds = 0`` now means unlimited and is settable from the admin
panel. Note what did NOT change: (2) and (3). An uncapped loop is only
defensible because every version is kept and the round count rides the record,
so an auditor can see exactly how many times a finding was sent back and read
each version. Remove either and the cap has to come back.

The UI obligation that completes it — labelling any revision > 0 as
"Revised after analyst review" wherever the finding appears — is enforced in
the frontend. That wording is the SME's (ask 4.1 Q1: "I like 'Revised after
analyst review' Better"), and ask 4.1 Q2 settled that the investigator never
sees it: internal only.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from attribution import actor_display_name
from audit.log import record_event
from corpus.loader import current_corpus_version
from db.models import (
    ElementFeedback,
    ElementRevision,
    ElementType,
    Finding,
    FindingStatus,
    InputMode,
    ReviewCheck,
)
from db.session import SessionLocal
from feedback import gate_steer
from feedback.errors import (
    ElementLockedError,
    FeedbackError,
    SteerNotSupportedError,
    SteerRoundsExhaustedError,
)
from feedback.registry import (
    ElementNotFound,
    ElementTypeUnsupported,
    is_rerunnable,
    resolve,
    submission_id_of,
    suggestion_id_for,
)
from learning import intake as learning_intake
from llm import client as llm_client
from llm.client import CallContext
from llm.parsing import try_parse_payload
from llm.prompts.check_shared import CHECK_PROMPTS
from llm.prompts.house_style import render_style_block, style_version
from llm.providers import Provider, ProviderName
from review.schemas import ReviewCheckPayload
from settings.models import FeedbackSettings, LLMSettings, StyleSettings
from settings.store import SettingsGroup, get_group
from submission_text import assemble_submission_text
from telemetry.catalog import load_catalog
from telemetry.emit import emit_element_feedback_recorded
from telemetry.models import ElementFeedbackRecorded

log = logging.getLogger(__name__)

#: Ceiling on steer re-runs when a cap is in force. Raised 3 → 5 on
#: 2026-08-15 (SME ask 4.1 Q3). An institution that wants no cap at all sets
#: ``max_steer_rounds = 0``; this ceiling then does not apply.
MAX_STEER_ROUNDS_CEILING = 5

#: ``max_steer_rounds = 0`` means unlimited, not "no re-runs allowed". Zero is
#: the natural "off" value for a LIMIT, and there is no coherent reading of
#: this feature in which an institution enables it and permits zero uses.
UNLIMITED_STEER_ROUNDS = 0

_STEER_MAX_TOKENS = 6000

#: Statuses that mean the analyst already made an immutable HITL decision on
#: this finding. Re-running it would silently unwind the contract
#: ``decide_finding`` enforces with ``FindingAlreadyDecidedError``.
_TERMINAL_FINDING_STATUSES: frozenset[str] = frozenset(
    {
        FindingStatus.ACCEPTED.value,
        FindingStatus.MODIFIED.value,
        FindingStatus.REJECTED.value,
    }
)


# Defined in `feedback.errors` and re-exported here: `gate_steer` raises them
# and this module imports `gate_steer`, so defining them here would be a cycle.
# Every existing `from feedback.service import ...` call site still works.


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _max_rounds() -> int:
    """Effective cap, clamped to the ceiling. 0 means unlimited.

    ``0`` is returned as-is rather than clamped: it is the institution's
    explicit choice to run uncapped, which SME ask 4.1 Q3 sanctioned.
    """
    settings = cast(FeedbackSettings, get_group(SettingsGroup.FEEDBACK))
    if settings.max_steer_rounds == UNLIMITED_STEER_ROUNDS:
        return UNLIMITED_STEER_ROUNDS
    return min(settings.max_steer_rounds, MAX_STEER_ROUNDS_CEILING)


def max_steer_rounds() -> int:
    """Public accessor for the effective cap, so the UI and server agree.

    Returns 0 for unlimited. Callers that render a cap must handle that —
    ``max_steer_rounds() or None`` reads naturally at a call site.
    """
    return _max_rounds()


def steer_rounds_are_unlimited() -> bool:
    return _max_rounds() == UNLIMITED_STEER_ROUNDS


def _next_round(session: Session, element_type: str, element_id: str, locator: str) -> int:
    rows = session.scalars(
        select(ElementFeedback.round).where(
            ElementFeedback.element_type == element_type,
            ElementFeedback.element_id == element_id,
            ElementFeedback.element_locator == locator,
        )
    ).all()
    return (max(rows) + 1) if rows else 0


def _validate_reason_codes(reason_codes: list[str]) -> None:
    """Reason codes come from the SME-owned catalog; nothing else is accepted.

    Free text is accepted separately, in ``feedback_text``, where it stays
    local. The coded vocabulary is what crosses the institutional boundary, and
    it stays closed — see the B3 posture in the disposition modules.
    """
    allowed = load_catalog().reason_codes
    unknown = [c for c in reason_codes if c not in allowed]
    if unknown:
        raise FeedbackError(
            f"unknown reason code(s) {sorted(unknown)}; allowed: {sorted(allowed)}"
        )


def record_feedback(
    session: Session,
    *,
    element_type: ElementType,
    element_id: str,
    element_locator: str = "",
    reason_codes: list[str] | None = None,
    feedback_text: str | None = None,
    input_mode: InputMode = InputMode.TYPED,
    submission_id: str | None = None,
    user_id: str | None = None,
    user_id_fk: str | None = None,
) -> ElementFeedback:
    """Store one piece of analyst feedback. Flushes; the caller commits.

    ``feedback_text`` is analyst prose and stays in this table. It is hashed
    alongside so a later steer can be correlated to the exact words that
    produced it without re-reading the column.
    """
    reason_codes = list(reason_codes or [])
    _validate_reason_codes(reason_codes)

    text = (feedback_text or "").strip() or None
    if text is None and not reason_codes:
        raise FeedbackError("feedback must carry at least a reason code or text")

    row = None
    resolved_submission = submission_id
    if element_type is not ElementType.LETTER_SECTION:
        row = resolve(session, element_type, element_id)
        resolved_submission = submission_id or submission_id_of(row)
    if not resolved_submission:
        raise FeedbackError(
            f"cannot determine submission for {element_type}/{element_id}"
        )

    feedback = ElementFeedback(
        submission_id=resolved_submission,
        element_type=element_type.value,
        element_id=element_id,
        element_locator=element_locator or "",
        round=_next_round(
            session, element_type.value, element_id, element_locator or ""
        ),
        reason_codes=reason_codes,
        feedback_text=text,
        feedback_text_sha256=_sha256(text) if text else None,
        input_mode=input_mode.value,
        analyst_user_id=user_id_fk,
        analyst_user_name=actor_display_name(session, user_id_fk),
    )
    session.add(feedback)
    session.flush()

    # Audit event: content-free. The prose is NOT in the payload — it lives in
    # the column above, and audit/redact.py has a negative test asserting
    # `feedback_text` is never a payload key anywhere.
    record_event(
        event_type="feedback.recorded",
        submission_id=resolved_submission,
        user_id=user_id,
        user_id_fk=user_id_fk,
        payload={
            "element_type": element_type.value,
            "element_id": element_id,
            "element_locator": element_locator or "",
            "round": feedback.round,
            "reason_codes": reason_codes,
            "input_mode": input_mode.value,
            "steer_given": False,
        },
        session=session,
    )

    _emit_signal(
        session,
        element_type=element_type,
        row=row,
        feedback=feedback,
        submission_id=resolved_submission,
        user_id=user_id,
        steer_given=False,
        llm_call_id=None,
    )
    return feedback


def _emit_signal(
    session: Session,
    *,
    element_type: ElementType,
    row: object | None,
    feedback: ElementFeedback,
    submission_id: str,
    user_id: str | None,
    steer_given: bool,
    llm_call_id: str | None,
) -> None:
    """Emit the content-free signal event, or skip when there is no catalog id.

    Skipping is correct, not a gap: Stage 5 and letters have no SME-ratified
    entry in ``corpus/suggestion_catalog.yaml``, and inventing one to make the
    emit succeed would put an unratified id into the cross-institutional signal
    stream. The feedback itself is still captured locally.
    """
    if row is None:
        return
    suggestion_id = suggestion_id_for(element_type, row)
    if suggestion_id is None:
        return
    emit_element_feedback_recorded(
        session,
        submission_id=submission_id,
        user_id=user_id,
        event=ElementFeedbackRecorded(
            suggestion_id=suggestion_id,
            suggestion_version=load_catalog().version,
            element_type=element_type,
            input_mode=InputMode(feedback.input_mode),
            reason_codes=list(feedback.reason_codes or []),
            steer_given=steer_given,
            steer_round=feedback.round,
            llm_call_id=llm_call_id,
        ),
    )


# ---------------------------------------------------------------------------
# Steer-and-rerun
# ---------------------------------------------------------------------------


def _current_revision(
    session: Session, element_type: str, element_id: str, locator: str
) -> int:
    rows = session.scalars(
        select(ElementRevision.revision).where(
            ElementRevision.element_type == element_type,
            ElementRevision.element_id == element_id,
            ElementRevision.element_locator == locator,
        )
    ).all()
    return max(rows) if rows else 0


def _review_check_payload(session: Session, row: ReviewCheck) -> dict[str, Any]:
    """Snapshot a ReviewCheck as the parsed payload shape it came from."""
    return {
        "outcome": row.outcome,
        "finding_text": _finding_text_for(session, row),
        "evidence_excerpt": row.evidence_excerpt,
        "reasoning": row.reasoning,
        "confidence": row.confidence,
    }


def _finding_text_for(session: Session, row: ReviewCheck) -> str:
    """The finding prose attached to a check, or "" when the check passed."""
    finding = session.scalars(
        select(Finding).where(
            Finding.submission_id == row.submission_id,
            Finding.check_id == row.check_id,
            # The element's own set: Stage 4 (NULL) or one re-review.
            Finding.revision_id == row.revision_id,
        )
    ).first()
    return (finding.finding_text if finding else "") or ""


def _assert_not_locked(session: Session, row: ReviewCheck) -> None:
    """Refuse a steer on an element whose finding is terminally dispositioned.

    Deliberately narrower than ``review.runner._preflight``, which refuses a
    whole-review re-run when ANY finding is terminal. Here only THIS element's
    own finding matters: an analyst who has dispositioned check A should still
    be able to steer check B.
    """
    finding = session.scalars(
        select(Finding).where(
            Finding.submission_id == row.submission_id,
            Finding.check_id == row.check_id,
            # The element's own set: Stage 4 (NULL) or one re-review.
            Finding.revision_id == row.revision_id,
        )
    ).first()
    if finding is not None and finding.status in _TERMINAL_FINDING_STATUSES:
        raise ElementLockedError(
            f"check {row.check_id!r} carries a terminal disposition "
            f"({finding.status}); re-opening it would unwind the analyst's "
            "recorded decision"
        )


@dataclass(frozen=True)
class _SteerAdapter:
    """What differs between one rerunnable element type and another.

    Everything else about a steer — the revision chain, the round cap, the
    audit event, the signal emission — is identical by design, so a steered
    gate is recorded exactly the way a steered check is and the two can be
    read from the same trail.
    """

    #: Attribute naming this element within its submission ("check_id"/"gate").
    key_attr: str
    #: Prefix for `element_revisions.prompt_id` ("check_"/"gate_").
    prompt_prefix: str
    #: Capture the row as the payload shape it came from (revision 0).
    snapshot: Callable[[Session, Any], dict[str, Any]]
    #: Refuse a steer that would unwind a recorded analyst decision.
    assert_not_locked: Callable[[Session, Any], None]
    #: Re-render this element's own prompt with the steer, and call.
    call: Callable[..., tuple[Any, str, str]]
    #: Write the revised answer onto the live row.
    apply: Callable[[Session, Any, Any, str, str], None]


def rerun_with_steer(
    *,
    feedback_id: str,
    user_id: str | None = None,
    user_id_fk: str | None = None,
    provider_factory: Callable[[ProviderName], Provider] | None = None,
) -> ElementRevision:
    """Re-run one element with the analyst's correction applied.

    **Owns its sessions**, like ``review.runner.run_review`` and for the same
    reason: ``llm.client.call`` opens its own session and commits, so a caller
    holding an open write transaction across the call deadlocks SQLite. The
    work is therefore three phases — validate + snapshot + commit, then the LLM
    call with no transaction held, then write the result + commit.

    Type-specific behaviour lives in ``_STEER_ADAPTERS``: snapshot, lock rule,
    LLM call, write-back. Everything else — the revision chain, the round cap,
    the audit event, the signal emission — is deliberately shared, so a steered
    gate and a steered check leave the same shape of trail.
    """
    # --- phase 1: validate, snapshot revision 0, release the transaction ----
    with SessionLocal() as session:
        feedback = session.get(ElementFeedback, feedback_id)
        if feedback is None:
            raise ElementNotFound(f"no feedback with id {feedback_id!r}")
        element_type = ElementType(feedback.element_type)

        if not is_rerunnable(element_type):
            raise SteerNotSupportedError(
                f"{element_type.value} has no repeatable LLM call behind it; "
                "feedback on it is capture-only"
            )
        adapter = _STEER_ADAPTERS.get(element_type)
        if adapter is None:
            raise SteerNotSupportedError(
                f"steer-rerun for {element_type.value} is not implemented yet"
            )
        if not (feedback.feedback_text or "").strip():
            raise FeedbackError(
                "a steer requires feedback text; reason codes alone do not "
                "tell the model what to reconsider"
            )

        row = resolve(session, element_type, feedback.element_id)
        adapter.assert_not_locked(session, row)

        locator = feedback.element_locator or ""
        current = _current_revision(session, element_type.value, row.id, locator)
        cap = _max_rounds()
        # cap == 0 is unlimited (SME ask 4.1 Q3). Every round is still stored
        # and counted, so an uncapped loop is visible rather than invisible.
        if cap != UNLIMITED_STEER_ROUNDS and current >= cap:
            raise SteerRoundsExhaustedError(
                f"steer round cap reached ({current}/{cap}). Further "
                "disagreement is an analyst decision to record, not a re-run."
            )

        if current == 0 and not _has_revision(
            session, element_type.value, row.id, locator, 0
        ):
            session.add(
                ElementRevision(
                    submission_id=row.submission_id,
                    element_type=element_type.value,
                    element_id=row.id,
                    element_locator=locator,
                    revision=0,
                    payload=adapter.snapshot(session, row),
                    llm_call_id=row.llm_call_id,
                    prompt_id=(
                        f"{adapter.prompt_prefix}"
                        f"{getattr(row, adapter.key_attr)}"
                    ),
                    prompt_version=row.prompt_version,
                    steer_hash=None,
                    feedback_id=None,
                    is_current=False,
                )
            )

        element_row_id = row.id
        element_key = getattr(row, adapter.key_attr)
        submission_id = row.submission_id
        prior_snapshot = adapter.snapshot(session, row)
        prior = json.dumps(prior_snapshot, indent=2, ensure_ascii=False)
        steer_text = _render_steer(feedback)
        steer_hash = feedback.feedback_text_sha256
        prior_llm_call_id = row.llm_call_id
        next_revision = current + 1
        session.commit()

    # --- phase 2: the LLM call, with no transaction held --------------------
    payload, llm_call_id, prompt_version = adapter.call(
        submission_id=submission_id,
        key=element_key,
        prior_output=prior,
        steer=steer_text,
        steer_hash=steer_hash,
        steer_round=next_revision,
        provider_factory=provider_factory,
    )

    # --- phase 3: persist the revision and update the live row --------------
    with SessionLocal() as session:
        feedback = session.get(ElementFeedback, feedback_id)
        row = resolve(session, element_type, element_row_id)
        revision = ElementRevision(
            submission_id=submission_id,
            element_type=element_type.value,
            element_id=element_row_id,
            element_locator=locator,
            revision=next_revision,
            payload=payload.model_dump(),
            llm_call_id=llm_call_id,
            prompt_id=f"{adapter.prompt_prefix}{element_key}",
            prompt_version=prompt_version,
            steer_hash=steer_hash,
            feedback_id=feedback_id,
            is_current=True,
        )
        session.add(revision)
        session.flush()
        _clear_other_current(
            session, element_type.value, element_row_id, locator, revision
        )

        adapter.apply(session, row, payload, llm_call_id, prompt_version)

        feedback.steer_applied = True
        feedback.supersedes_llm_call_id = prior_llm_call_id
        feedback.rerun_llm_call_id = llm_call_id
        session.flush()

        record_event(
            event_type="feedback.rerun_completed",
            submission_id=submission_id,
            user_id=user_id,
            payload={
                "element_type": element_type.value,
                "element_id": element_row_id,
                adapter.key_attr: element_key,
                "revision": next_revision,
                "steer_round": next_revision,
                "steer_hash": steer_hash,
                "feedback_id": feedback_id,
                "rerun_llm_call_id": llm_call_id,
                # A check reports an `outcome`, a gate reports a `result`.
                # Recording whichever this element has keeps one audit shape.
                "outcome": getattr(payload, "outcome", None)
                or getattr(payload, "result", None),
            },
            session=session,
        )
        _emit_signal(
            session,
            element_type=element_type,
            row=row,
            feedback=feedback,
            submission_id=submission_id,
            user_id=user_id,
            steer_given=True,
            llm_call_id=llm_call_id,
        )
        session.commit()
        session.refresh(revision)
        session.expunge(revision)

    # --- phase 4: the steer is a correction of the model --------------------
    # With the learning loop on, it is queued for an admin to consider as a
    # calibration example. Deliberately after the commit above and outside any
    # session, for the same reason phase 2 is: the intake's PHI gate calls the
    # gateway. `prior_snapshot` is what the model said BEFORE the steer — the
    # thing the analyst was correcting — never the steered answer. It never
    # raises; the revision is recorded and is what matters.
    learning_intake.propose_after_steer(
        feedback_id=feedback_id,
        prior_output=prior_snapshot,
        user_id=user_id,
        user_id_fk=user_id_fk,
    )
    return revision


def _has_revision(
    session: Session, element_type: str, element_id: str, locator: str, revision: int
) -> bool:
    return (
        session.scalars(
            select(ElementRevision.id).where(
                ElementRevision.element_type == element_type,
                ElementRevision.element_id == element_id,
                ElementRevision.element_locator == locator,
                ElementRevision.revision == revision,
            )
        ).first()
        is not None
    )


def _clear_other_current(
    session: Session,
    element_type: str,
    element_id: str,
    locator: str,
    keep: ElementRevision,
) -> None:
    for other in session.scalars(
        select(ElementRevision).where(
            ElementRevision.element_type == element_type,
            ElementRevision.element_id == element_id,
            ElementRevision.element_locator == locator,
            ElementRevision.is_current.is_(True),
        )
    ).all():
        if other is not keep:
            other.is_current = False


def _call_with_steer(
    *,
    submission_id: str,
    key: str,
    prior_output: str,
    steer: str,
    steer_hash: str | None,
    steer_round: int,
    provider_factory: Callable[[ProviderName], Provider] | None,
) -> tuple[ReviewCheckPayload, str, str]:
    """Re-render the same check prompt with the steer block, and call.

    The same prompt module, not a separate "revision" prompt: a distinct prompt
    would double the SME review surface and let the criterion drift silently
    between the original and the revision, which is a correctness bug rather
    than a style one.

    Opens its own short-lived read session for the submission text, then holds
    no transaction while the provider call is in flight.
    """
    from review.runner import _load_regulation_block  # local: avoids a cycle

    module = CHECK_PROMPTS[key]  # key is the check_id
    sections, regulation_text = _load_regulation_block(key)
    with SessionLocal() as read_session:
        submission_text = assemble_submission_text(read_session, submission_id)

    llm_settings = cast(LLMSettings, get_group(SettingsGroup.LLM))
    style_settings = cast(StyleSettings, get_group(SettingsGroup.STYLE))
    house_style = render_style_block(style_settings.institution_addendum)

    payload: ReviewCheckPayload | None = None
    llm_call_id = ""
    for strict in (False, True):
        rendered = module.render_user_prompt(  # type: ignore[attr-defined]
            submission_text=submission_text,
            regulation_text=regulation_text,
            corpus_version=current_corpus_version(),
            house_style=house_style,
            prior_output=prior_output,
            steer=steer,
            strict=strict,
        )
        result = llm_client.call(
            provider=llm_settings.review_provider,
            prompt_id=module.PROMPT_ID,  # type: ignore[attr-defined]
            prompt_version=module.PROMPT_VERSION,  # type: ignore[attr-defined]
            model=llm_settings.review_model,
            system=module.SYSTEM,  # type: ignore[attr-defined]
            messages=[{"role": "user", "content": rendered}],
            submission_id=submission_id,
            sections_referenced=sections,
            context=CallContext(
                steer_hash=steer_hash,
                steer_round=steer_round,
                house_style_version=style_version(style_settings.institution_addendum),
            ),
            max_tokens=_STEER_MAX_TOKENS,
            provider_factory=provider_factory,
        )
        llm_call_id = result.llm_call_id
        payload = try_parse_payload(result.text, ReviewCheckPayload)
        if payload is not None:
            break
        log.warning(
            "steer rerun for check %s: unparseable output (strict=%s)",
            key,
            strict,
        )

    if payload is None:
        raise FeedbackError(
            f"steer rerun for check {key!r} produced unparseable output "
            "twice; the original stands"
        )
    return payload, llm_call_id, module.PROMPT_VERSION  # type: ignore[attr-defined]


def _render_steer(feedback: ElementFeedback) -> str:
    codes = ", ".join(feedback.reason_codes or []) or "(none given)"
    return f"Reason codes: {codes}\nAnalyst statement:\n{feedback.feedback_text}"


def _apply_payload(
    session: Session,
    row: ReviewCheck,
    payload: ReviewCheckPayload,
    llm_call_id: str,
    prompt_version: str,
) -> None:
    """Update the live stage row in place, and its pending finding with it."""
    row.outcome = payload.outcome
    row.evidence_excerpt = payload.evidence_excerpt
    row.reasoning = payload.reasoning
    row.confidence = payload.confidence
    row.llm_call_id = llm_call_id
    row.prompt_version = prompt_version

    finding = session.scalars(
        select(Finding).where(
            Finding.submission_id == row.submission_id,
            Finding.check_id == row.check_id,
            # The element's own set: Stage 4 (NULL) or one re-review.
            Finding.revision_id == row.revision_id,
        )
    ).first()
    failing = payload.outcome in ("fail_major", "fail_minor")

    if finding is not None and finding.status == FindingStatus.PENDING.value:
        if failing:
            finding.finding_text = payload.finding_text or ""
            finding.severity = (
                "major" if payload.outcome == "fail_major" else "minor"
            )
            finding.evidence_excerpt = payload.evidence_excerpt
        else:
            # The steer resolved the deficiency — the pending finding no longer
            # describes anything. Removing it keeps completion state honest.
            session.delete(finding)
    elif finding is None and failing:
        session.add(
            Finding(
                submission_id=row.submission_id,
                check_id=row.check_id,
                severity="major" if payload.outcome == "fail_major" else "minor",
                status=FindingStatus.PENDING.value,
                finding_text=payload.finding_text or "",
                evidence_excerpt=payload.evidence_excerpt,
                citation_section_id=row.citation_section_id,
            )
        )
    session.flush()


# Built here rather than above `rerun_with_steer`, because the check helpers it
# points at are defined further down. The dataclass is declared up there with
# the function it serves; only the wiring waits for its callables to exist.
_STEER_ADAPTERS: dict[ElementType, _SteerAdapter] = {
    ElementType.REVIEW_CHECK: _SteerAdapter(
        key_attr="check_id",
        prompt_prefix="check_",
        snapshot=_review_check_payload,
        assert_not_locked=_assert_not_locked,
        call=_call_with_steer,
        apply=_apply_payload,
    ),
    ElementType.JURISDICTIONAL_CHECK: _SteerAdapter(
        key_attr="gate",
        prompt_prefix="gate_",
        snapshot=gate_steer.snapshot,
        assert_not_locked=gate_steer.assert_not_locked,
        call=gate_steer.call_with_steer,
        apply=gate_steer.apply_payload,
    ),
}


def revisions_for(
    session: Session,
    *,
    element_type: ElementType,
    element_id: str,
    element_locator: str = "",
) -> list[ElementRevision]:
    """Every revision of an element, oldest first."""
    return list(
        session.scalars(
            select(ElementRevision)
            .where(
                ElementRevision.element_type == element_type.value,
                ElementRevision.element_id == element_id,
                ElementRevision.element_locator == (element_locator or ""),
            )
            .order_by(ElementRevision.revision)
        ).all()
    )


def feedback_for(
    session: Session,
    *,
    element_type: ElementType,
    element_id: str,
    element_locator: str = "",
) -> list[ElementFeedback]:
    """Every feedback row for an element, oldest first."""
    return list(
        session.scalars(
            select(ElementFeedback)
            .where(
                ElementFeedback.element_type == element_type.value,
                ElementFeedback.element_id == element_id,
                ElementFeedback.element_locator == (element_locator or ""),
            )
            .order_by(ElementFeedback.round)
        ).all()
    )


__all__ = [
    "MAX_STEER_ROUNDS_CEILING",
    "ElementLockedError",
    "ElementNotFound",
    "ElementTypeUnsupported",
    "FeedbackError",
    "SteerNotSupportedError",
    "SteerRoundsExhaustedError",
    "feedback_for",
    "max_steer_rounds",
    "record_feedback",
    "rerun_with_steer",
    "revisions_for",
]
