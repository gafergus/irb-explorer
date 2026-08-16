"""Feedback write failures.

Moved out of `service.py` when the jurisdictional gates gained steer-and-rerun:
`gate_steer` raises these, and `service` imports `gate_steer`, so leaving them
in `service` made the import circular. `service` re-exports every name, so
existing `from feedback.service import ElementLockedError` call sites are
unchanged.
"""

from __future__ import annotations


class FeedbackError(Exception):
    """Base class for feedback write failures."""


class SteerNotSupportedError(FeedbackError):
    """This element type has no repeatable LLM call behind it."""


class SteerRoundsExhaustedError(FeedbackError):
    """The configured/ceiling round cap is reached for this element."""


class ElementLockedError(FeedbackError):
    """The element carries a terminal analyst disposition (409 at the API)."""
