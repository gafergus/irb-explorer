"""The learning loop: analyst corrections become calibration examples.

    element_feedback (raw)  →  example_candidates (review queue)  →  example_sets
                                                                 →  kb_documents

**SWITCHED OFF AT THE PRODUCT LEVEL.** SME ask 4.2 (2026-08-15): "To start off,
I think having the system behave identically for everyone is best." Every write
path here refuses — see ``learning.policy``, which explains why that is a
refusal rather than a default and what it would take to reverse. Everything
below describes how the loop works when it is on, and remains accurate; nothing
has been deleted.

**Nothing here is automatic.** A candidate is created by an explicit analyst or
reviewer act, reviewed by a second person, and only then injected into prompts.
Auto-drafting a candidate from every piece of feedback would create a queue
nobody reads, and a queue nobody reads is where a PHI-bearing steer eventually
gets promoted.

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
a local example set. That this loop is now switched off makes the point moot,
and it landing in the right place is why.
"""

from __future__ import annotations

from learning.candidates import (
    CandidateError,
    approve_candidate,
    create_candidate,
    create_candidate_from_feedback,
    reject_candidate,
)
from learning.policy import (
    LEARNING_LOOP_ENABLED,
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
    "LEARNING_LOOP_ENABLED",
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
    "publish_example_set",
    "reject_candidate",
    "render_examples",
    "run_phi_gate",
]
