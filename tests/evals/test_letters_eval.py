"""CI gate for the letter golden-file eval.

Auto-parametrized from ``evals/letters/cases.yaml``, mirroring
``test_document_requirements_eval.py``. No LLM: letters are Jinja renders over
deterministic tokens, so a wording change shows up as a golden diff a human
must approve.

Regenerate goldens with::

    PYTHONPATH=src .venv/bin/python -m evals.letters.run --update-golden
"""

from __future__ import annotations

import difflib
import re

import pytest
from sqlalchemy.orm import Session

from db.session import SessionLocal
from evals.letters.evaluator import (
    CaseResult,
    LetterCase,
    golden_path,
    load_cases,
    run_case,
)

AS_OF, CASES = load_cases()


@pytest.fixture
def session() -> Session:
    with SessionLocal() as s:
        yield s
        s.rollback()


def _result(session: Session, case: LetterCase) -> CaseResult:
    return run_case(session, case, AS_OF)


@pytest.mark.parametrize("case", CASES, ids=[c.id for c in CASES])
def test_letter_matches_golden(session: Session, case: LetterCase) -> None:
    result = _result(session, case)

    if not result.golden_exists:
        pytest.fail(
            f"No golden file for {case.id!r} at "
            f"{golden_path(case.id).relative_to(golden_path(case.id).parents[3])}. "
            "Run: python -m evals.letters.run --update-golden"
        )

    if not result.matches:
        diff = "".join(
            difflib.unified_diff(
                (result.golden or "").splitlines(keepends=True),
                result.rendered.splitlines(keepends=True),
                fromfile="golden",
                tofile="rendered",
            )
        )
        pytest.fail(
            f"Letter {case.id!r} no longer renders as recorded. This is what a PI "
            f"would receive:\n\n{diff}\n"
            "If the change is intended, regenerate with "
            "`python -m evals.letters.run --update-golden` and commit the diff."
        )


@pytest.mark.parametrize("case", CASES, ids=[c.id for c in CASES])
def test_letter_has_no_unexpected_banned_vocabulary(
    session: Session, case: LetterCase
) -> None:
    """Hard constraint #5 at the point a letter reaches a PI."""
    result = _result(session, case)
    assert not result.unexpected_lint_errors, (
        f"{case.id}: rendered letter contains banned vocabulary "
        f"{sorted(result.unexpected_lint_errors)}. Letter copy is SME-owned — "
        "either revise the template or record the exception in "
        "cases.yaml:expected_lint_errors with a reason."
    )


@pytest.mark.parametrize("case", CASES, ids=[c.id for c in CASES])
def test_lint_expectations_are_not_stale(session: Session, case: LetterCase) -> None:
    result = _result(session, case)
    assert not result.stale_lint_expectations, (
        f"{case.id}: expected_lint_errors lists "
        f"{sorted(result.stale_lint_expectations)}, which no longer occurs. "
        "Remove it — the exception list must shrink."
    )


@pytest.mark.parametrize("case", CASES, ids=[c.id for c in CASES])
def test_letter_never_leaks_an_internal_section_id(
    session: Session, case: LetterCase
) -> None:
    """A PI reads "45 CFR 46.116", never "45_CFR_46.116".

    The underscore form is a corpus lookup key. It shipped in stipulation
    lines until the golden files made it visible.
    """
    rendered = _result(session, case).rendered
    leaked = re.findall(r"\b(?:45|21)_CFR_[0-9.]+|OHRP_GUIDANCE_\w+", rendered)
    assert not leaked, (
        f"{case.id}: letter contains internal section ID(s) {sorted(set(leaked))}. "
        "Resolve them with corpus.loader.citation_label before rendering."
    )


@pytest.mark.parametrize("case", CASES, ids=[c.id for c in CASES])
def test_letter_has_no_blank_slot_artifacts(
    session: Session, case: LetterCase
) -> None:
    """An unset optional token must leave no trace.

    Two symptoms, both of which shipped: a stray empty paragraph where an
    address would go, and a doubled space where an inline token was dropped.
    """
    rendered = _result(session, case).rendered
    assert "\n\n\n" not in rendered, (
        f"{case.id}: letter contains an empty paragraph, which is how an unset "
        "optional token renders. Guard the slot with `{% if token %}`."
    )
    for line in rendered.splitlines():
        assert "  " not in line.strip(), (
            f"{case.id}: doubled space in {line!r} — a dropped inline token."
        )


@pytest.mark.parametrize("case", CASES, ids=[c.id for c in CASES])
def test_render_is_deterministic(session: Session, case: LetterCase) -> None:
    """Two renders of the same case must be byte-identical.

    Guards the ``now`` injection and the derived ids — without both, the golden
    files would diff on every run and the suite would be worthless.
    """
    first = _result(session, case).rendered
    session.rollback()
    second = _result(session, case).rendered
    assert first == second


def test_every_letter_outcome_has_a_case() -> None:
    """Coverage guard: each template branch must be exercised by some case."""
    from letters.generator import OUTCOME_TEMPLATE

    covered = {c.outcome for c in CASES}
    assert covered == set(OUTCOME_TEMPLATE), (
        "Letter outcomes without an eval case: "
        f"{sorted(set(OUTCOME_TEMPLATE) - covered)}"
    )


def test_cases_are_uniquely_identified() -> None:
    ids = [c.id for c in CASES]
    assert len(ids) == len(set(ids))


def test_every_case_is_described_for_the_sme() -> None:
    """cases.yaml is an SME-reviewable artifact; an undescribed case is not."""
    for case in CASES:
        assert len(case.description) > 20, f"{case.id} needs a description"
