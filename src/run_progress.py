"""Whether a long-running stage is working right now, and how far it has got.

Nothing told an analyst anything was happening. A run endpoint returns
``{"status": "queued"}`` and the work happens in a BackgroundTask: eight to
eleven LLM calls for a review, three for the jurisdictional gates. For minutes
the screen looked identical to a screen where nothing had been clicked.

Both run endpoints carry the same note — "Real fix: an in-progress marker
(Redis / DB flag) at the R8 Arq move" — which is right for a multi-worker
deployment and is not a reason to leave the desktop app silent until then.

**Two sources, deliberately.**

*Position* comes from the database. Each check writes its row as it finishes,
so "6 of 11" is derived from what actually completed rather than from a
counter this module maintains. It survives a restart and it cannot drift from
reality, because it IS reality.

*Liveness* — "a worker is on this right now" — is in-process state, because
that is what the fact is. A row count cannot distinguish a run still working
from a run that died halfway; only the process doing the work knows. Being
in-process means it is lost on restart, which reads as "not running" — the
truthful answer for work that is no longer happening.

That split is also why this doubles as the fix for the double-POST race the
run endpoints documented: two rapid clicks both passed their checks and queued
two runs, burning duplicate LLM spend. :func:`begin` refuses the second.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass

#: (stage, submission_id) → what that worker is currently doing.
#: Guarded by a lock: BackgroundTasks run on a threadpool, so two runs for
#: different submissions genuinely touch this concurrently.
_LOCK = threading.Lock()
_RUNNING: dict[tuple[str, str], str | None] = {}


class AlreadyRunning(Exception):
    """A run for this submission and stage is already in flight."""


@dataclass(frozen=True, slots=True)
class RunState:
    """What the UI needs to stop looking frozen."""

    running: bool
    #: The step in progress, e.g. "informed_consent". None when between steps.
    current_step: str | None = None


def begin(stage: str, submission_id: str) -> None:
    """Claim the run. Raises :class:`AlreadyRunning` if one is in flight.

    Claiming BEFORE queueing the background task is what makes this a race
    fix rather than a display: the check and the claim happen under one lock,
    so the second of two simultaneous clicks cannot get past it.
    """
    key = (stage, submission_id)
    with _LOCK:
        if key in _RUNNING:
            raise AlreadyRunning(
                f"a {stage} run is already in progress for this submission"
            )
        _RUNNING[key] = None


def step(stage: str, submission_id: str, name: str | None) -> None:
    """Record which step the worker is on. Safe to call for an unclaimed run."""
    with _LOCK:
        if (stage, submission_id) in _RUNNING:
            _RUNNING[(stage, submission_id)] = name


def end(stage: str, submission_id: str) -> None:
    """Release the claim. Must run in a ``finally`` — a run that raised is a
    run that is no longer happening, and leaving the flag set would lock the
    submission out of ever being re-run."""
    with _LOCK:
        _RUNNING.pop((stage, submission_id), None)


def state(stage: str, submission_id: str) -> RunState:
    with _LOCK:
        key = (stage, submission_id)
        if key not in _RUNNING:
            return RunState(running=False)
        return RunState(running=True, current_step=_RUNNING[key])


def is_running(stage: str, submission_id: str) -> bool:
    return state(stage, submission_id).running


def any_running(submission_id: str) -> bool:
    """Whether ANY stage has a worker on this submission right now.

    The queue's question (SME round two, item 4): a row that says "review,
    3 days" reads very differently when a run is live on it. Which stage is
    the submission's own state to say; this only says somebody is working.
    """
    with _LOCK:
        return any(sub == submission_id for _stage, sub in _RUNNING)


def reset() -> None:
    """Clear all claims. Tests only — never call this from product code."""
    with _LOCK:
        _RUNNING.clear()


__all__ = [
    "AlreadyRunning",
    "RunState",
    "any_running",
    "begin",
    "end",
    "is_running",
    "reset",
    "state",
    "step",
]
