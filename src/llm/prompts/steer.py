"""The analyst-steer block, shared by every prompt that can be re-run.

Extracted from ``check_shared`` when the jurisdictional gates gained
steer-and-rerun. The wording is the load-bearing part: it tells the model that
the analyst's statement is a *correction to its own prior answer*, not a new
fact about the protocol, and therefore may not be quoted as evidence. Two
copies of that instruction would drift, and the drift would be invisible —
the failure mode is a model citing the analyst's words back as protocol text.

Rendering is byte-identical to what ``check_shared`` produced before the
extraction; a test pins that, so the ten check prompts keep their versions.
"""

from __future__ import annotations

PRIOR_OUTPUT_FENCE = (
    "----- YOUR PRIOR OUTPUT -----",
    "----- END YOUR PRIOR OUTPUT -----",
)


def steer_fence(subject: str = "criterion") -> tuple[str, str]:
    """Open/close fence for the steer block.

    ``subject`` names what is being re-evaluated — "criterion" for a §46.111
    check, "gate" for a jurisdictional gate. Only that noun varies; the
    substance of the instruction is identical everywhere by design.
    """
    return (
        """----- ANALYST STEER -----
An IRB analyst reviewed your prior output and reported the following.""",
        f"""----- END ANALYST STEER -----

Re-evaluate the {subject}. The analyst's statement is a CORRECTION TO YOUR
PRIOR OUTPUT, not a new fact about the protocol: it may not be used as
evidence. evidence_excerpt must still be quoted verbatim from the SUBMISSION
block. If after re-reading you still believe the prior outcome is correct,
keep it and say why — do not change the outcome merely because the analyst
disagrees.""",
    )


def block(body: str, opening: str = "", closing: str = "") -> str:
    """Wrap ``body`` in a labelled block, or return "" when there is no body.

    An empty *labelled* block would be worse than no block: it teaches the
    model that "no institutional context" / "no examples" is a meaningful
    signal about this submission, which it is not. Absent means absent.

    An empty fence inserts the body with newline padding only, for content that
    already carries its own delimiters.
    """
    body = (body or "").strip()
    if not body:
        return ""
    parts = [p for p in (opening, body, closing) if p]
    return "\n" + "\n".join(parts) + "\n"


def render_suffix(
    *, prior_output: str = "", steer: str = "", subject: str = "criterion"
) -> str:
    """The prior-output + steer blocks, appended to a prompt that has no slots.

    ``check_shared``'s template carries ``{{prior_output}}`` / ``{{steer}}``
    placeholders in the right place. The gate prompts do not, so they append
    this instead — which lands in the same position for the same reason: a
    steer is a correction to a prior answer, so it belongs last, immediately
    before the ask, not among the facts.

    Returns "" when there is no steer, so a normal first-pass call renders
    exactly what it always did.
    """
    return block(prior_output, *PRIOR_OUTPUT_FENCE) + block(
        steer, *steer_fence(subject)
    )
