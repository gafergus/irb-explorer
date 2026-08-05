"""The PHI gate — the single most important safety property in the loop.

An analyst's feedback is written about one submission, in a hurry, possibly
quoting the protocol verbatim. It is **not** de-identified: nothing in the
feedback path runs Presidio over it, deliberately, because that path is built
for uploaded documents and would mangle an analyst's shorthand.

That is fine while the text stays where it was written. It stops being fine the
moment the text is promoted, because a promoted example is injected into
**every future prompt for that check** — indefinitely, for every submission,
including ones from different studies and different investigators.

So promotion is a gate, not a copy:

1. Run the candidate text through the same Presidio + LLM verification pipeline
   uploaded documents go through.
2. Store the **redacted** text. What the analyst typed is not what gets
   promoted.
3. **Refuse** if the pipeline reports ``needs_human_review``. A maybe is a no.

``ExampleCandidate.phi_gate_passed`` records that this ran, and
``sets.publish_example_set`` refuses to build a set from any candidate where it
is False. Two independent checks, because this is the one that matters.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from deidentify.llm_verification import verify_with_llm
from deidentify.presidio_pass import deidentify_text

log = logging.getLogger(__name__)


class PHIGateBlocked(Exception):
    """The candidate text could not be cleared for promotion.

    Raised rather than returned, because every caller must stop. A promotion
    that silently proceeded with unverified text would defeat the whole gate.
    """


@dataclass(frozen=True, slots=True)
class PHIGateResult:
    """What the gate produced, when it passes."""

    situation: str
    correct_behavior: str
    presidio_span_count: int
    llm_added_span_count: int
    note: str


def _clear_one(text: str, label: str) -> tuple[str, int, int]:
    """De-identify one field, or raise. Returns (redacted, presidio_n, llm_n)."""
    presidio = deidentify_text(text)
    # submission_id=None is legal and correct: a candidate belongs to no single
    # submission by the time it is being promoted. Branding does the same.
    verification = verify_with_llm(presidio, submission_id=None)

    if verification.needs_human_review:
        raise PHIGateBlocked(
            f"{label}: de-identification could not be verified "
            f"({verification.error_message or 'flagged for human review'}). "
            "This text will not be promoted. Rewrite it without identifying "
            "detail and propose it again."
        )
    return (
        verification.redacted_text,
        len(verification.presidio_spans),
        len(verification.llm_added_spans),
    )


def run_phi_gate(*, situation: str, correct_behavior: str) -> PHIGateResult:
    """Clear candidate prose for injection into every future prompt.

    Raises :class:`PHIGateBlocked` if either field cannot be verified. The
    caller must not proceed — there is no partial pass.
    """
    situation = (situation or "").strip()
    correct_behavior = (correct_behavior or "").strip()
    if not situation or not correct_behavior:
        raise PHIGateBlocked(
            "a candidate needs both a situation and the correct behaviour; "
            "an example with only half of it teaches nothing"
        )

    redacted_situation, p1, l1 = _clear_one(situation, "situation")
    redacted_behavior, p2, l2 = _clear_one(correct_behavior, "correct_behavior")

    note = (
        f"de-identified at promotion: {p1 + p2} Presidio span(s), "
        f"{l1 + l2} LLM-added span(s)"
    )
    log.info("phi gate passed: %s", note)
    return PHIGateResult(
        situation=redacted_situation,
        correct_behavior=redacted_behavior,
        presidio_span_count=p1 + p2,
        llm_added_span_count=l1 + l2,
        note=note,
    )


__all__ = ["PHIGateBlocked", "PHIGateResult", "run_phi_gate"]
