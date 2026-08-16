"""A long-running stage must say it is running.

Nothing told an analyst anything was happening. The run endpoint returns
``{"status": "queued"}`` and the work happens in a BackgroundTask — eight to
eleven LLM calls for a review. For minutes the screen looked identical to one
where nothing had been clicked.

Both run endpoints carried the same note: "Real fix: an in-progress marker
(Redis / DB flag) at the R8 Arq move." Right for a multi-worker deployment,
and not a reason to leave the desktop app silent until then.

The claim also closes the race those notes described: two rapid POSTs both
passed their checks and queued two runs, burning duplicate LLM spend.
"""

from __future__ import annotations

import pytest

import run_progress as progress

STAGE = "review"
SUB = "submission-1"


@pytest.fixture(autouse=True)
def _clean() -> None:
    progress.reset()
    yield
    progress.reset()


def test_nothing_is_running_by_default() -> None:
    assert progress.is_running(STAGE, SUB) is False
    assert progress.state(STAGE, SUB).current_step is None


def test_begin_marks_it_running() -> None:
    progress.begin(STAGE, SUB)
    state = progress.state(STAGE, SUB)
    assert state.running is True
    assert state.current_step is None  # claimed, no step yet


def test_step_reports_the_current_check() -> None:
    progress.begin(STAGE, SUB)
    progress.step(STAGE, SUB, "informed_consent")
    assert progress.state(STAGE, SUB).current_step == "informed_consent"


def test_end_releases_it() -> None:
    progress.begin(STAGE, SUB)
    progress.end(STAGE, SUB)
    assert progress.is_running(STAGE, SUB) is False


def test_a_second_begin_is_refused() -> None:
    """The race fix: two rapid clicks must not queue two runs."""
    progress.begin(STAGE, SUB)
    with pytest.raises(progress.AlreadyRunning):
        progress.begin(STAGE, SUB)


def test_it_can_be_rerun_after_ending() -> None:
    progress.begin(STAGE, SUB)
    progress.end(STAGE, SUB)
    progress.begin(STAGE, SUB)  # must not raise


def test_runs_are_isolated_per_submission() -> None:
    progress.begin(STAGE, "a")
    progress.begin(STAGE, "b")
    progress.step(STAGE, "a", "risks_minimized")
    assert progress.state(STAGE, "a").current_step == "risks_minimized"
    assert progress.state(STAGE, "b").current_step is None


def test_runs_are_isolated_per_stage() -> None:
    progress.begin("review", SUB)
    assert progress.is_running("jurisdictional", SUB) is False


def test_end_is_safe_on_an_unclaimed_run() -> None:
    progress.end(STAGE, "never-started")  # must not raise


def test_step_on_an_unclaimed_run_is_ignored() -> None:
    """A stray step must not resurrect a finished run as 'running'."""
    progress.step(STAGE, "never-started", "informed_consent")
    assert progress.is_running(STAGE, "never-started") is False


def test_the_runner_releases_the_claim_even_when_it_raises() -> None:
    """A run that raised is a run that is no longer happening.

    Leaving the flag set would lock the submission out of ever being re-run —
    turning a transient LLM failure into a permanent block.
    """
    import inspect

    from review import runner

    source = inspect.getsource(runner.run_review_and_finalize)
    assert "finally:" in source
    finally_block = source.split("finally:", 1)[1]
    assert "progress.end(" in finally_block, (
        "the claim must be released in a finally, or a failed run blocks "
        "every future attempt"
    )
