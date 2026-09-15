"""Whether the learning loop may run at all.

Two decisions live here, in order, and the second reverses the first. Both
are recorded with the date, who made them and their words, so that the gate
being where it is can be traced to a person rather than to a diff — the same
way ``tests/auth/test_reviewer_role_retired.py`` records the reviewer role.

**Declined — SME ask 4.2 (LL1), answered 2026-08-15:**

    "To start off, I think having the system behave identically for everyone
    is best."

The question asked was exactly this one — do you want the system to learn
your office's calibration at all, or would you rather corrections stayed with
the individual case and the system behaved identically for everyone. The SME
chose the second and did not engage with the follow-ups ("2-5. I don't
understand what these questions are getting at"), which is consistent with
declining the feature rather than shaping it. So the gate was a source
constant, ``LEARNING_LOOP_ENABLED = False``, deliberately below the settings
layer: "defaults to off" and "we do not want this" are different statements,
and a value an operator can flip is not a decision an SME made.

**Reversed — the SME, through the product owner, 2026-09-14:**

    "this should affect the BEHAVIOR of the system. They need an easy way to
    see what was done and how it will be integrated."

The ask is for administrators to integrate *some* analyst corrections, and to
see — before approving — what each one will change. That is the learning loop
with a human in the gate, and it is decision D1 of
``docs/superpowers/plans/2026-09-14-sme-round-two.md``. Three things follow:

- The switch is now ``LearningSettings.enabled`` — a runtime setting, **off
  by default**, a system administrator's to change from the admin panel
  (Setup → Analyst feedback). :func:`assert_learning_enabled` reads it on
  every write.
- Candidates arrive from analyst work: a ``modify`` disposition or an applied
  steer becomes a pending candidate (``learning.intake``), de-identified on
  the way in. Nothing about that is automatic *promotion*: every candidate
  waits for an IRB Review admin, and the screen shows the exact text a check
  will be given if they approve.
- What was not loosened: the PHI gate runs at intake and again at approval,
  the rendered block is frozen at publish, and switching the loop off again
  refuses every write while leaving a published set in place.

Reading is unaffected in both states: an institution that published a set
keeps seeing it, and ``sets.active_example_block`` still resolves.
"""

from __future__ import annotations

from settings.models import LearningSettings
from settings.store import SettingsGroup, get_group

#: Where an administrator turns the loop on. Named here because the refusal
#: message and the status endpoint both point at it, and two spellings of the
#: same path would drift.
LEARNING_SWITCH_LOCATION = "Admin → Setup → Analyst feedback → Learn from analyst corrections"


class LearningLoopDisabled(Exception):
    """The learning loop is switched off.

    Raised — never returned — because every caller must stop. The API layer
    maps this to 409: the request was well-formed and is refused on policy,
    not malformed and not unauthorized.
    """


def learning_loop_enabled() -> bool:
    """Read the switch. Public, so the UI and the server agree on what is
    offered; read on every call rather than cached, so a change takes effect
    on the next request the way a role revocation does."""
    settings = get_group(SettingsGroup.LEARNING)
    assert isinstance(settings, LearningSettings)
    return settings.enabled


def assert_learning_enabled() -> None:
    """Refuse unless the learning loop is enabled. Call before any write."""
    if not learning_loop_enabled():
        raise LearningLoopDisabled(
            "The learning loop is switched off. The SMEs declined calibration "
            "examples on 2026-08-15 (ask 4.2: \"having the system behave "
            "identically for everyone is best\") and reversed that on "
            "2026-09-14, asking for admin-curated corrections. Turning it on "
            f"is a system administrator's setting: {LEARNING_SWITCH_LOCATION}."
        )


__all__ = [
    "LEARNING_SWITCH_LOCATION",
    "LearningLoopDisabled",
    "assert_learning_enabled",
    "learning_loop_enabled",
]
