"""The learning loop: analyst corrections become calibration examples.

    element_feedback (raw)  →  example_candidates (review queue)  →  example_sets
                                                                 →  kb_documents

**Off by default; a system administrator turns it on.** SME ask 4.2
(2026-08-15) declined the loop — "To start off, I think having the system
behave identically for everyone is best" — and it was hard-gated off in
source. On 2026-09-14 the SME reversed that through the product owner: "this
should affect the BEHAVIOR of the system. They need an easy way to see what
was done and how it will be integrated." The gate is now
``LearningSettings.enabled`` (see ``learning.policy``, which records both
decisions verbatim), and every write path here still calls
:func:`policy.assert_learning_enabled` first.

**Candidates arrive from analyst work; promotion never does.** With the loop
on, a ``modify`` disposition or an applied steer becomes a *pending* candidate
through ``learning.intake`` — the one writer for that path, which runs the
PHI gate on the way in so that only de-identified text is ever stored. A
hand-written candidate (the admin form) is still possible. What is NOT
automatic is the step that matters: a candidate becomes part of a prompt only
when an IRB Review admin approves it, having seen the exact text the check
will be given, and then publishes the set.

**The PHI gate is the point of this package.** Promotion is the ONE place where
prose written about a single submission crosses into every future prompt for a
check. Analyst feedback is not de-identified — the analyst typed or dictated
it, possibly quoting the protocol. So promotion runs it through the same
Presidio + LLM verification pipeline uploaded documents go through, stores only
the redacted text, and refuses outright on ``needs_human_review``. See
``promotion.run_phi_gate``.

**What this must not become.** ``docs/strategy/signal-and-moat.md`` §6: *"any
feature that nudges an analyst toward 'the cohort approves these' before their
own review crosses the line the whole product stands on."* Calibration examples
are inputs to the MODEL. They are never rendered to an analyst as a
recommendation, and no cohort or benchmark figure appears in a review surface.

**And what it did not replace.** SME ask D1 Q4 / 2.2 (false-positive guidance)
was a portable, layer-(b) answer that belonged in a ``PROMPT_VERSION`` bump so
every institution benefits. It was answered on 2026-08-15 and landed exactly
there — in ``DO_NOT_FLAG`` on each of the eight § 46.111 check prompts, not in
a local example set. The loop being switchable again does not move it: an
answer every institution needs belongs in the shipped prompt, and a local
example set is for what one office decides about its own calibration.
"""

from __future__ import annotations

from learning.candidates import (
    CandidateError,
    approve_candidate,
    create_candidate,
    create_candidate_from_feedback,
    reject_candidate,
)
from learning.intake import propose_from_correction
from learning.policy import (
    LEARNING_SWITCH_LOCATION,
    LearningLoopDisabled,
    assert_learning_enabled,
    learning_loop_enabled,
)
from learning.promotion import PHIGateBlocked, PHIGateResult, run_phi_gate
from learning.sets import (
    active_example_block,
    active_set_for,
    publish_example_set,
    render_examples,
)

__all__ = [
    "LEARNING_SWITCH_LOCATION",
    "CandidateError",
    "LearningLoopDisabled",
    "PHIGateBlocked",
    "PHIGateResult",
    "active_example_block",
    "active_set_for",
    "approve_candidate",
    "assert_learning_enabled",
    "create_candidate",
    "create_candidate_from_feedback",
    "learning_loop_enabled",
    "propose_from_correction",
    "publish_example_set",
    "reject_candidate",
    "render_examples",
    "run_phi_gate",
]
