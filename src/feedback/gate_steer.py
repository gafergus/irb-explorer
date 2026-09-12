"""Steer-and-rerun for the three jurisdictional gates.

The gates had no way to talk back to the model. An analyst who could see that
Gate A had misread "is this research?" could record feedback on it and nothing
would happen — `rerun_with_steer` refused every element type except
`REVIEW_CHECK` with "not implemented yet". The Stage 4 checks had the whole
correction loop; Stage 2, where a wrong answer short-circuits three later
stages, had none.

This module is the gate half of the adapter pair in `service.py`. It supplies
the four things that differ between an element type — snapshot, lock rule, LLM
call, write-back — and reuses the revision bookkeeping, the round cap, the
audit event and the signal emission unchanged, so a steered gate is recorded
exactly the way a steered check is.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any, cast

from sqlalchemy.orm import Session

from corpus.check_mapping import load_check_mapping
from corpus.loader import current_corpus_version, load_section
from db.models import GateResult, JurisdictionalCheck
from db.session import SessionLocal
from feedback.errors import ElementLockedError, FeedbackError
from jurisdictional.schemas import GateResultPayload
from llm import client as llm_client
from llm.client import CallContext
from llm.parsing import try_parse_payload
from llm.providers import Provider, ProviderName
from settings.models import LLMSettings
from settings.store import SettingsGroup, get_group
from submission_text import assemble_submission_text

log = logging.getLogger(__name__)

#: Above the runner's 1024 for a first pass: a steered answer has to restate
#: its reasoning against the analyst's correction, and truncation there reads
#: as the model conceding when it was actually cut off.
_STEER_MAX_TOKENS = 6000

#: A gate whose analyst decision is `yes` or `no` is settled. `needs_review`
#: is explicitly NOT terminal — that is the state an analyst parks a gate in
#: precisely because they want another look at it, which is what a steer is.
_TERMINAL_DECISIONS = frozenset(
    {GateResult.YES.value, GateResult.NO.value}
)


def snapshot(session: Session, row: JurisdictionalCheck) -> dict[str, Any]:
    """Capture the gate as the parsed payload shape it came from.

    Revision 0 has to be recorded before the first steer, or the record shows
    a revised answer with nothing to compare it against.
    """
    return {
        "result": row.result,
        "evidence_excerpt": row.evidence_excerpt,
        "reasoning": row.reasoning,
        "confidence": row.confidence,
    }


def assert_not_locked(session: Session, row: JurisdictionalCheck) -> None:
    """Refuse a steer on a gate the analyst has terminally decided.

    Mirrors `jurisdictional.runner._refuse_decided_gates`, narrowed to this one
    gate: an analyst who has decided Gate A should still be able to steer
    Gate B. Re-running a decided gate would unwind a recorded human decision —
    and at Stage 2 a confirmed "no" has already short-circuited Stages 3, 4
    and 6, so the unwind would reach much further than the gate itself.
    """
    if row.analyst_decision in _TERMINAL_DECISIONS:
        raise ElementLockedError(
            f"gate {row.gate!r} carries a terminal analyst decision "
            f"({row.analyst_decision}); re-running it would unwind the "
            "analyst's recorded decision and the stages it short-circuited"
        )


def call_with_steer(
    *,
    submission_id: str,
    key: str,
    prior_output: str,
    steer: str,
    steer_hash: str | None,
    steer_round: int,
    provider_factory: Callable[[ProviderName], Provider] | None,
) -> tuple[GateResultPayload, str, str]:
    """Re-render this gate's own prompt with the steer block, and call.

    The same prompt module as the first pass, not a separate "revision"
    prompt: a distinct prompt would double the SME review surface and let the
    gate question drift silently between the original and the revision, which
    is a correctness bug rather than a style one.

    Holds no transaction while the provider call is in flight — `llm.client`
    opens its own session and commits.
    """
    # Local import: jurisdictional.runner imports feedback indirectly.
    from db.models import GateName
    from jurisdictional.runner import _GATE_PROMPT_MODULES

    gate = GateName(key)
    module = _GATE_PROMPT_MODULES[gate]
    # Resolved exactly the way the first pass resolved it — same mapping, same
    # loader, same corpus version. A steer that quietly changed which text the
    # gate was reading would make the two answers incomparable.
    section_ids = load_check_mapping()[gate].citations
    regulation_text = "\n\n".join(load_section(c).body for c in section_ids)
    with SessionLocal() as read_session:
        submission_text = assemble_submission_text(read_session, submission_id)

    llm_settings = cast(LLMSettings, get_group(SettingsGroup.LLM))

    payload: GateResultPayload | None = None
    llm_call_id = ""
    for strict in (False, True):
        rendered = module.render_user_prompt(
            submission_text=submission_text,
            regulation_text=regulation_text,
            corpus_version=current_corpus_version(),
            prior_output=prior_output,
            steer=steer,
            strict=strict,
        )
        result = llm_client.call(
            provider=llm_settings.jurisdictional_provider,
            prompt_id=module.PROMPT_ID,
            prompt_version=module.PROMPT_VERSION,
            model=llm_settings.jurisdictional_model,
            system=module.SYSTEM,
            messages=[{"role": "user", "content": rendered}],
            submission_id=submission_id,
            sections_referenced=list(section_ids),
            context=CallContext(steer_hash=steer_hash, steer_round=steer_round),
            max_tokens=_STEER_MAX_TOKENS,
            provider_factory=provider_factory,
        )
        llm_call_id = result.llm_call_id
        payload = try_parse_payload(result.text, GateResultPayload)
        if payload is not None:
            break
        log.warning(
            "steer rerun for gate %s: unparseable output (strict=%s)",
            key,
            strict,
        )

    if payload is None:
        raise FeedbackError(
            f"steer rerun for gate {key!r} produced unparseable output twice; "
            "the original stands"
        )
    return payload, llm_call_id, module.PROMPT_VERSION


def apply_payload(
    session: Session,
    row: JurisdictionalCheck,
    payload: GateResultPayload,
    llm_call_id: str,
    prompt_version: str,
) -> None:
    """Write the revised answer onto the live gate row.

    `analyst_decision` is deliberately untouched. A steer revises the model's
    advisory answer; it does not decide the gate. `assert_not_locked` has
    already refused the terminal cases, so anything reaching here is either
    undecided or parked at `needs_review` — and a gate parked for another look
    stays parked until a human moves it. Hard constraint #3: no automated
    determination.
    """
    row.result = payload.result
    row.evidence_excerpt = payload.evidence_excerpt
    row.reasoning = payload.reasoning
    row.confidence = payload.confidence
    row.llm_call_id = llm_call_id
    row.prompt_version = prompt_version
    session.flush()

