"""The learning loop: analyst corrections become calibration examples.

    element_feedback (raw)  →  example_candidates (review queue)  →  example_sets
                                                                 →  kb_documents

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

**And what it must not quietly replace.** SME ask D1 Q4 (false-positive
guidance) is a portable, layer-(b) answer that belongs in a ``PROMPT_VERSION``
bump so every institution benefits. This mechanism is layer (a) — local only.
It is a *supplement* to D1 Q4, never a substitute. If every institution
independently reinvents false-positive guidance here, the shipped product never
improves.
"""

from __future__ import annotations

from learning.candidates import (
    CandidateError,
    approve_candidate,
    create_candidate,
    create_candidate_from_feedback,
    reject_candidate,
)
from learning.promotion import PHIGateBlocked, PHIGateResult, run_phi_gate
from learning.sets import (
    active_example_block,
    active_set_for,
    publish_example_set,
    render_examples,
)

__all__ = [
    "CandidateError",
    "PHIGateBlocked",
    "PHIGateResult",
    "active_example_block",
    "active_set_for",
    "approve_candidate",
    "create_candidate",
    "create_candidate_from_feedback",
    "publish_example_set",
    "reject_candidate",
    "render_examples",
    "run_phi_gate",
]
