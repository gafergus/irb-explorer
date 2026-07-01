"""Stage 4 review-check routing — the single source of truth for which
LLM-backed checks each review type walks.

Lives in its own module (not runner.py) so BOTH the runner (which executes
the route) and decisions.py (which needs the *expected* check set to decide
completion) can import it without an import cycle: ``routing`` imports only
``review.constants`` and stdlib, so ``runner → routing`` and
``decisions → routing`` are both acyclic. ``runner`` re-exports ``ROUTING``
and ``checks_for`` for backwards compatibility with existing importers.

Routing (design.md §5.9 "Checklist Runner" + §5.13 lines 419–422):
  - exempt    → `exempt_eligibility` only
  - expedited → `expedited_eligibility` only (NOT the 8 §46.111 checks)
  - convened  → walks §46.111(a)(1)–(7)+(b) → the 8 §46.111 checks
ALL review types additionally run the deterministic ``required_docs`` check
(NOT in this map — it always runs).
"""

from __future__ import annotations

# The 8 §46.111 checks the convened pathway walks, in (a)(1)–(7) + (b)
# order (design.md §5.9 / §5.13 line 240). The vulnerable-populations check
# carries the §46.111(b) additional-safeguards criterion.
_CHECKS_111: tuple[str, ...] = (
    "risks_minimized",
    "risks_reasonable_to_benefits",
    "equitable_selection",
    "informed_consent",
    "documentation_of_consent",
    "data_monitoring",
    "privacy_confidentiality",
    "vulnerable_populations_protections",
)

# review_type → ordered LLM-backed check_ids. Source: design.md §5.9
# ("Checklist Runner") + §5.13 lines 419–422. The deterministic
# ``required_docs`` check (NOT in this map) always runs for every type.
ROUTING: dict[str, tuple[str, ...]] = {
    "exempt": ("exempt_eligibility",),
    "expedited_other": ("expedited_eligibility",),
    "expedited_drug": ("expedited_eligibility",),
    "expedited_device": ("expedited_eligibility",),
    "convened_other": _CHECKS_111,
    "convened_drug": _CHECKS_111,
    "convened_device": _CHECKS_111,
}


class ReviewRunnerError(Exception):
    """Raised when the review runner cannot (or must not) proceed.

    Defined here (not runner.py) so ``checks_for`` can raise it without a
    routing→runner import edge; ``runner`` re-exports it so existing
    ``from review.runner import ReviewRunnerError`` importers keep working.
    """


def checks_for(review_type: str) -> tuple[str, ...]:
    """Return the ordered LLM-backed check route for a review type.

    Raises ``ReviewRunnerError`` on an unknown review type (the deterministic
    required-docs check is not part of this route — it always runs).
    """
    try:
        return ROUTING[review_type]
    except KeyError as exc:
        raise ReviewRunnerError(
            f"no Stage 4 review route for review_type {review_type!r}"
        ) from exc
