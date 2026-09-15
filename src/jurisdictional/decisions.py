"""Stage 2 analyst gate decisions + short-circuit logic (R3 Task 4).

`decide_gate` is the single HITL chokepoint for jurisdictional gates: the
analyst accepts the LLM result, overrides it, or punts to clarification.
Terminal decisions (yes/no) are immutable — a re-decision raises
`GateAlreadyDecidedError` (surfaced as a 409 at the API layer, R3 Task 5).
`needs_review` is explicitly non-terminal: the gate is re-decidable once
the analyst has obtained clarification and the runner has re-run the gate.

Semantics encoded here (design.md §5.13 + §21.9):

- **Action/decision coherence.** `accept` requires the decision to match
  the LLM result; `override` requires it to differ;
  `needs_clarification` ALWAYS stores `needs_review` regardless of the
  decision passed in (the analyst is deferring, not deciding).
- **Override emits two events, never merged.**
  `stage.applicability_override` records the workflow fact;
  `signal.suggestion_dispositioned` records the content-free suggestion
  disposition (design.md §21.9).
- **Short-circuit on "no".** Any analyst decision of `no` flips the
  downstream stages in `SHORT_CIRCUIT[gate].stages_na` to
  `not_applicable`, links each to the triggering `juris.gate_decided`
  audit event via `short_circuit_source_event_id`, and completes the
  jurisdictional stage. Stage 5 (determination) stays applicable — the
  outcome letter is drafted at R6. Re-short-circuiting (a second gate
  decided "no") is **last-writer-wins**: already-`not_applicable` stages
  are re-stamped with the newer gate's reason and source event, and a
  fresh `stage.applicability_short_circuit` event is recorded per stage
  — the audit trail keeps both flips, the row keeps the latest.
- **Completion rule.** The jurisdictional stage completes (and triage
  becomes applicable) only when all three gates carry an analyst
  decision of `yes`. A `needs_review` decision (from
  `needs_clarification`) leaves the stage **incomplete** pending a gate
  re-run / re-decision cycle — it is not a terminal yes. A `no` decision
  completes the stage via the short-circuit path instead.
- **Sessions.** The caller owns the commit (the API layer commits);
  this module only flushes so returned objects carry fresh state.
"""

from __future__ import annotations

from datetime import datetime
from typing import NamedTuple

from sqlalchemy.orm import Session

from attribution import actor_display_name
from audit.log import record_event
from db.models import (
    AnalystAction,
    GateName,
    GateResult,
    JurisdictionalCheck,
    StageApplicability,
    StageName,
    SubmissionStage,
)
from jurisdictional.runner import GATE_SUGGESTION_IDS
from telemetry.catalog import load_catalog
from telemetry.emit import emit_suggestion_dispositioned
from telemetry.models import DispositionAction, SuggestionDispositioned


class GateDecisionError(Exception):
    """Domain error for gate decisions (missing check, incoherent input)."""


class GateNotRunError(GateDecisionError):
    """The gate has no check row yet — run the gates before deciding
    (404 at the API layer)."""


class GateAlreadyDecidedError(GateDecisionError):
    """The gate already carries an analyst decision (409 at the API layer)."""


#: Default reason code for the dispositioned signal when the analyst accepts
#: without giving a reason (the check row itself stores NULL in that case).
_DEFAULT_ACCEPT_REASON = "analyst_judgment"


class _ShortCircuitSpec(NamedTuple):
    """Downstream stages to flip to not_applicable + the implied outcome code."""

    stages_na: tuple[StageName, ...]
    outcome: str


#: Downstream stages flipped to not_applicable when the analyst decides a
#: gate "no", plus the Stage 5 outcome the short-circuit implies
#: (design.md §5.13 — the outcome itself is drafted at R6). Stage 5 itself
#: stays pending: it is where the short-circuit outcome is recorded. There is
#: no Stage 6 to flip since 2026-09-14 (decision D2, migration 0039).
# OPEN: converge with the R6 determinations outcome enum when it lands
SHORT_CIRCUIT: dict[GateName, _ShortCircuitSpec] = {
    GateName.IS_RESEARCH: _ShortCircuitSpec(
        stages_na=(StageName.TRIAGE, StageName.REVIEW),
        outcome="not_research",
    ),
    GateName.HUMAN_SUBJECTS: _ShortCircuitSpec(
        stages_na=(StageName.TRIAGE, StageName.REVIEW),
        outcome="nhsr",
    ),
    GateName.INSTITUTION_ENGAGED: _ShortCircuitSpec(
        stages_na=(StageName.TRIAGE, StageName.REVIEW),
        outcome="not_engaged",
    ),
}


def decide_gate(
    session: Session,
    *,
    submission_id: str,
    gate: GateName,
    action: AnalystAction,
    decision: GateResult,
    reason_code: str | None,
    user_id: str | None,
    user_id_fk: str | None = None,
) -> JurisdictionalCheck:
    """Record the analyst's HITL decision on one jurisdictional gate.

    Validates (in order): the gate has been run; the gate does not carry a
    terminal decision; action/decision coherence; reason_code presence +
    catalog membership. Then updates the check's `analyst_*` fields,
    records the audit events, emits the `signal.suggestion_dispositioned`
    event, and applies the short-circuit / stage-completion logic (see
    module docstring).

    Terminal decisions (yes/no) are immutable — re-deciding raises
    `GateAlreadyDecidedError`. `needs_review` is explicitly non-terminal:
    the gate may be re-decided after a re-run. On re-decision of a
    `needs_review` gate the `analyst_*` fields are overwritten in place
    and fresh audit/signal events are emitted.

    `user_id` rides the audit events (free-form actor string);
    `user_id_fk` is the `users.id` stored on the check row, beside the
    display-name snapshot taken here (see attribution.py).

    The caller owns the commit — this function only flushes, so the
    returned `JurisdictionalCheck` carries fresh state but nothing is
    durable until the caller commits.
    """
    check = (
        session.query(JurisdictionalCheck)
        .filter_by(submission_id=submission_id, gate=gate)
        .one_or_none()
    )
    if check is None:
        raise GateNotRunError(
            f"gate {gate} has not been run for submission {submission_id}; "
            "run the jurisdictional gates before deciding"
        )
    # Only terminal decisions (yes/no) are immutable.  needs_review is
    # explicitly non-terminal and the gate is re-decidable after a re-run.
    if (
        check.analyst_decision is not None
        and check.analyst_decision != GateResult.NEEDS_REVIEW.value
    ):
        raise GateAlreadyDecidedError(
            f"gate {gate} for submission {submission_id} was already decided "
            f"({check.analyst_action!r} -> {check.analyst_decision!r} at "
            f"{check.analyst_decided_at}); terminal decisions are immutable"
        )
    decision = _coherent_decision(check, action=action, decision=decision)
    _validate_reason_code(gate=gate, action=action, reason_code=reason_code)

    now = datetime.utcnow()
    check.analyst_decision = decision.value
    check.analyst_action = action.value
    check.analyst_reason_code = reason_code
    check.analyst_user_id = user_id_fk
    check.analyst_user_name = actor_display_name(session, user_id_fk)
    check.analyst_decided_at = now

    decided_event = record_event(
        event_type="juris.gate_decided",
        submission_id=submission_id,
        user_id=user_id,
        user_id_fk=user_id_fk,
        payload={
            "gate": gate.value,
            "action": action.value,
            "decision": decision.value,
            "reason_code": reason_code,
        },
        session=session,
    )

    if action is AnalystAction.OVERRIDE:
        # The workflow fact, recorded SEPARATELY from the signal event —
        # design.md §21.9: both events, never merged.
        record_event(
            event_type="stage.applicability_override",
            submission_id=submission_id,
            user_id=user_id,
            user_id_fk=user_id_fk,
            payload={
                "gate": gate.value,
                "llm_result": check.result,
                "analyst_decision": decision.value,
            },
            session=session,
        )

    latency_ms: int | None = None
    if check.created_at is not None:
        latency_ms = max(0, int((now - check.created_at).total_seconds() * 1000))
    emit_suggestion_dispositioned(
        session,
        submission_id=submission_id,
        user_id=user_id,
        event=SuggestionDispositioned(
            suggestion_id=GATE_SUGGESTION_IDS[gate],
            suggestion_version=load_catalog().version,
            action=DispositionAction(action.value),
            reason_code=reason_code or _DEFAULT_ACCEPT_REASON,
            latency_to_action_ms=latency_ms,
        ),
    )

    if decision is GateResult.NO:
        _apply_short_circuit(
            session,
            submission_id=submission_id,
            gate=gate,
            source_event_id=decided_event.id,
            user_id=user_id,
            now=now,
        )
    else:
        _maybe_complete_jurisdictional(session, submission_id=submission_id, now=now)

    session.flush()
    return check


def _coherent_decision(
    check: JurisdictionalCheck,
    *,
    action: AnalystAction,
    decision: GateResult,
) -> GateResult:
    """Enforce action/decision coherence; return the decision to store.

    `needs_clarification` always stores `needs_review` regardless of the
    decision passed in — the analyst is deferring, not deciding.
    """
    if action is AnalystAction.ACCEPT:
        if decision.value != check.result:
            raise GateDecisionError(
                f"accept requires the decision to match the LLM result "
                f"{check.result!r} for gate {check.gate}; got {decision.value!r} "
                "— use action 'override' to disagree"
            )
        return decision
    if action is AnalystAction.OVERRIDE:
        if decision.value == check.result:
            raise GateDecisionError(
                f"override requires a decision different from the LLM result "
                f"{check.result!r} for gate {check.gate}; got {decision.value!r} "
                "— use action 'accept' to agree"
            )
        return decision
    return GateResult.NEEDS_REVIEW


def _validate_reason_code(
    *,
    gate: GateName,
    action: AnalystAction,
    reason_code: str | None,
) -> None:
    """reason_code is required for override / needs_clarification, optional
    for accept; when provided it must be a catalog reason code.

    # OPEN: SME asks B3 — free-text note deliberately not accepted; the
    # reason vocabulary is the SME-owned catalog list, nothing else.
    """
    if reason_code is None:
        if action is not AnalystAction.ACCEPT:
            raise GateDecisionError(
                f"reason_code is required for action {action.value!r} "
                f"on gate {gate}"
            )
        return
    catalog_codes = load_catalog().reason_codes
    if reason_code not in catalog_codes:
        raise GateDecisionError(
            f"reason_code {reason_code!r} is not in the suggestion catalog; "
            f"allowed codes: {sorted(catalog_codes)}"
        )


def _stages_by_name(
    session: Session, submission_id: str
) -> dict[str, SubmissionStage]:
    rows = (
        session.query(SubmissionStage)
        .filter_by(submission_id=submission_id)
        .all()
    )
    return {row.stage_name: row for row in rows}


def _apply_short_circuit(
    session: Session,
    *,
    submission_id: str,
    gate: GateName,
    source_event_id: str,
    user_id: str | None,
    now: datetime,
) -> None:
    """Flip downstream stages to not_applicable and complete jurisdictional.

    Last-writer-wins on re-short-circuit: an already-not_applicable stage
    is re-stamped with this gate's reason + source event (the audit trail
    keeps every flip; the row keeps the latest). The jurisdictional stage's
    `completed_at` is set once and never moved.
    """
    spec = SHORT_CIRCUIT[gate]
    outcome: str = spec.outcome
    stages = _stages_by_name(session, submission_id)
    for stage_name in spec.stages_na:
        stage = stages.get(stage_name.value)
        if stage is None:
            continue  # stage rows are created at intake; tolerate absence
        stage.applicability = StageApplicability.NOT_APPLICABLE.value
        stage.reason_text = (
            f"short-circuited by jurisdictional gate '{gate}' decision 'no' "
            f"→ outcome '{outcome}'"
        )
        stage.short_circuit_source_event_id = source_event_id
        record_event(
            event_type="stage.applicability_short_circuit",
            submission_id=submission_id,
            user_id=user_id,
            payload={
                "stage": stage_name.value,
                "gate": gate.value,
                "outcome": outcome,
                "source_event_id": source_event_id,
            },
            session=session,
        )
    juris = stages.get(StageName.JURISDICTIONAL.value)
    if juris is not None and juris.completed_at is None:
        juris.completed_at = now
    session.flush()


def _maybe_complete_jurisdictional(
    session: Session, *, submission_id: str, now: datetime
) -> None:
    """Complete the jurisdictional stage + activate triage when (and only
    when) all three gates carry an analyst decision of 'yes'.

    A `needs_review` decision leaves the stage incomplete — it is not a
    terminal yes; the gate awaits a re-run / re-decision cycle. A 'no'
    decision never reaches here (handled by `_apply_short_circuit`).
    Triage activation sets applicability only; `entered_at` is the triage
    runner's job (R4). A `stage.applicability_activated` audit event is
    recorded when triage flips to applicable — CLAUDE.md convention:
    every applicability flip must be audit-logged.
    """
    checks = (
        session.query(JurisdictionalCheck)
        .filter_by(submission_id=submission_id)
        .all()
    )
    decisions = {c.gate: c.analyst_decision for c in checks}
    all_yes = all(
        decisions.get(g.value) == GateResult.YES.value for g in GateName
    )
    if not all_yes:
        return
    stages = _stages_by_name(session, submission_id)
    juris = stages.get(StageName.JURISDICTIONAL.value)
    if juris is not None and juris.completed_at is None:
        juris.completed_at = now
    triage = stages.get(StageName.TRIAGE.value)
    if triage is not None:
        triage.applicability = StageApplicability.APPLICABLE.value
        record_event(
            event_type="stage.applicability_activated",
            submission_id=submission_id,
            payload={
                "stage": StageName.TRIAGE.value,
                "activated_by": "jurisdictional_complete",
            },
            session=session,
        )
    session.flush()
