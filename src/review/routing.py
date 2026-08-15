"""Stage 4 review-check routing — the single source of truth for which
LLM-backed checks each review type walks.

Lives in its own module (not runner.py) so BOTH the runner (which executes
the route) and decisions.py (which needs the *expected* check set to decide
completion) can import it without an import cycle: ``routing`` imports only
``review.constants`` and stdlib, so ``runner → routing`` and
``decisions → routing`` are both acyclic. ``runner`` re-exports ``ROUTING``
and ``checks_for`` for backwards compatibility with existing importers.

CHANGED 2026-08-15 — SME final answer packet (MR edits 08.15.26), ask 1.1.
The prior routing sent exempt submissions to ``exempt_eligibility`` alone and
expedited submissions to ``expedited_eligibility`` alone, on the reading of
design.md §5.9/§5.13 that only the convened pathway walks § 46.111. The SME
reports that as a defect, in terms that leave no room:

    "the tool did not evaluate the test protocol for ANY of the .111
    criteria. It also did not generate any draft stipulations. In order to
    craft stipulations that are based on regulatory findings, the tool
    should be evaluating every single submission against the IRB criteria
    for approval at 45 CFR 46.111."

So EVERY review type now walks the eight § 46.111 checks, and each pathway
additionally walks its own eligibility check. design.md §5.9/§5.13 is
superseded on this point; the packet is the authority.

Routing:
  - exempt       → the 8 § 46.111 checks + `exempt_eligibility`
                   + `limited_irb_review`
  - expedited_*  → the 8 § 46.111 checks + `expedited_eligibility`
  - convened_*   → the 8 § 46.111 checks
ALL review types additionally run the deterministic ``required_docs`` check
(NOT in this map — it always runs).

``limited_irb_review`` runs for `exempt` and ONLY for `exempt`. That is the
SME's rule verbatim (ask 1.1 Q3):

    "the only time our tool needs to evaluate for whether limited IRB review
    is required is when the study meets one of the exempt categories
    outlined in the FAQ. If the study is non-exempt, it should never be
    considered."

Because ``review_type == "exempt"`` *is* the confirmed finding that the study
meets an exempt category, the rule needs no predicate beyond this map.
"""

from __future__ import annotations

# The 8 §46.111 checks, in (a)(1)–(7) + (b) order (design.md §5.9 / §5.13
# line 240). The vulnerable-populations check carries the §46.111(b)
# additional-safeguards criterion.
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

#: Exported so callers that need the § 46.111 set (stipulation drafting orders
#: its drafts by it) do not re-declare the order and drift from the route.
CHECKS_111: tuple[str, ...] = _CHECKS_111

# review_type → ordered LLM-backed check_ids. Source: SME final answer packet
# 2026-08-15, ask 1.1. The deterministic ``required_docs`` check (NOT in this
# map) always runs for every type.
ROUTING: dict[str, tuple[str, ...]] = {
    "exempt": _CHECKS_111 + ("exempt_eligibility", "limited_irb_review"),
    "expedited_other": _CHECKS_111 + ("expedited_eligibility",),
    "expedited_drug": _CHECKS_111 + ("expedited_eligibility",),
    "expedited_device": _CHECKS_111 + ("expedited_eligibility",),
    "convened_other": _CHECKS_111,
    "convened_drug": _CHECKS_111,
    "convened_device": _CHECKS_111,
}

#: Review types whose submissions involve an FDA-regulated article under study.
#: SME ask 2.3: FDA regulation applies "any time an FDA regulated product is
#: under study", and the checks run "in tandem with the HHS regulations" — so
#: this drives an ADDITIONAL citation set, never a replacement one.
FDA_DRUG_REVIEW_TYPES: frozenset[str] = frozenset(
    {"expedited_drug", "convened_drug"}
)
FDA_DEVICE_REVIEW_TYPES: frozenset[str] = frozenset(
    {"expedited_device", "convened_device"}
)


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


def fda_framework_for(review_type: str) -> str | None:
    """Return ``"drug"`` / ``"device"`` / ``None`` for a review type.

    Names which FDA framework's citations ride alongside 45 CFR 46 for this
    submission (SME ask 2.3). ``None`` means 45 CFR 46 alone.
    """
    if review_type in FDA_DRUG_REVIEW_TYPES:
        return "drug"
    if review_type in FDA_DEVICE_REVIEW_TYPES:
        return "device"
    return None
