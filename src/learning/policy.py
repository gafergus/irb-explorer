"""Whether the learning loop may run at all.

**It may not.** SME ask 4.2 (LL1), answered 2026-08-15:

    "To start off, I think having the system behave identically for everyone
    is best."

The question asked was exactly this one — do you want the system to learn your
office's calibration at all, or would you rather corrections stayed with the
individual case and the system behaved identically for everyone. The SME chose
the second, and did not engage with the follow-ups about expiry, per-check
limits, second reviewers or the de-identification bar ("2-5. I don't understand
what these questions are getting at"), which is consistent with declining the
feature rather than shaping it.

**This is a refusal, not a default.** The feature already shipped switched off
via ``LearningSettings``; leaving it there would have answered a different
question. "Defaults to off" and "we do not want this" are not the same
statement, and a setting an operator can flip is not a decision an SME made.
So the gate lives here, below the settings layer, and every entry point that
creates a candidate or publishes a set calls :func:`assert_learning_enabled`
first.

**The code stays.** Nothing is deleted: the tables (migration 0023), the PHI
gate, the review queue and the admin surface are all intact and tested. The SME
said "to start off", which is a door left open, and re-opening it should be a
flag flip plus an SME conversation — not a rebuild. What an operator cannot do
is flip it alone.

Turning this on requires editing :data:`LEARNING_LOOP_ENABLED` in this file,
which means a code change, a review, and a diff that says what it is. That is
the intended friction.

Reading, not writing, is unaffected: an institution that had already published
a set before this landed keeps seeing it, and
``sets.active_example_block`` still resolves. Nothing new can be created.
"""

from __future__ import annotations

#: The kill switch. False per SME ask 4.2 (2026-08-15). See the module
#: docstring before changing it.
LEARNING_LOOP_ENABLED = False


class LearningLoopDisabled(Exception):
    """The learning loop is switched off at the product level.

    Raised — never returned — because every caller must stop. The API layer
    maps this to 409: the request was well-formed and is refused on policy,
    not malformed and not unauthorized.
    """


def assert_learning_enabled() -> None:
    """Refuse unless the learning loop is enabled. Call before any write."""
    if not LEARNING_LOOP_ENABLED:
        raise LearningLoopDisabled(
            "The learning loop is disabled. The SMEs declined calibration "
            "examples for v1 (ask 4.2, 2026-08-15: \"having the system behave "
            "identically for everyone is best\"), so an analyst's correction "
            "stays with the case it was written about. Enabling this is a "
            "code change in src/learning/policy.py, not a setting."
        )


def learning_loop_enabled() -> bool:
    """Public accessor, so the UI and the server agree on what is offered."""
    return LEARNING_LOOP_ENABLED


__all__ = [
    "LEARNING_LOOP_ENABLED",
    "LearningLoopDisabled",
    "assert_learning_enabled",
    "learning_loop_enabled",
]
