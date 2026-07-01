"""Shared constants for the src/review package.

Centralises the strings that must be consistent across runner.py and
decisions.py so they cannot drift apart silently.
"""

#: Suggestion-id prefix for per-check LLM-backed review suggestions.
#: Matches the ``review.check.*`` namespace in corpus/suggestion_catalog.yaml
#: and the ``_REVIEW_CHECK_PREFIX`` used by telemetry/catalog.py for
#: catalog-validation.  The telemetry module keeps its own copy to avoid an
#: import cycle (telemetry ← review is forbidden; review → telemetry is fine).
REVIEW_CHECK_SUGGESTION_PREFIX: str = "review.check."

#: The deterministic required-documents check's check_id.
#: This check always runs for every review type and uses a separate outcome
#: vocabulary (complete | missing_required | missing_conditional) rather than
#: the LLM-backed pass/fail ReviewOutcome enum — see the DUAL VOCABULARY note
#: in db/models.py and review/runner.py.
REQUIRED_DOCS_CHECK_ID: str = "required_docs"
