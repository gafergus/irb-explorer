"""Controlled-vocabulary gate over the SME-owned letter templates.

`src/letters/templates/*.md` is SME-owned prose (CLAUDE.md: "letter copy is
SME-owned"). Engineering does not silently rewrite it to satisfy a linter — so
this is a **baseline** gate rather than a zero-violations gate:

- Any violation **not** in ``BASELINE`` fails. An SME edit that introduces
  "high risk" is caught at PR time rather than at render time.
- A baselined violation that disappears **also** fails, forcing the baseline to
  shrink when prose is fixed instead of quietly rotting.

The baseline is the artifact to hand the SME: it is the exact list of places
where approved letter copy and CLAUDE.md's vocabulary rules disagree today.

Note this is stricter than the running app, where the lint is advisory
(``StyleSettings.lint_blocking`` defaults False). The SME's own file is the one
place we can afford to be strict, because it changes rarely and deliberately.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from style.lint import line_number, lint_markdown

REPO_ROOT = Path(__file__).resolve().parents[2]
TEMPLATES_DIR = REPO_ROOT / "src" / "letters" / "templates"

_FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n?", re.DOTALL)


# SANCTIONED exceptions: SME-approved letter copy that trips a vocabulary rule
# and stays as written. Each entry is (filename, rule code, matched text).
#
#   approved.md — "serious adverse events" in the investigator responsibilities
#   list. This was raised as a live contradiction (ask 3.3 / HV3) and the SME
#   ruled on 2026-08-15. Both halves of the answer matter:
#
#     Q1, is RNI the umbrella with "adverse event" retired — "Yes."
#     Q4, keep the approval-letter sentence or replace it — "Keep as written."
#
#   So the rule is right AND the sentence stays. That is not a contradiction:
#   RNI is the reporting category this office uses, and the approval letter
#   still names the specific things a PI must report, in the words a PI will
#   recognise. The SME's Q2 note explains the boundary — sponsor safety
#   reports and IND annual reports are "not wrong, just the IRB doesn't need
#   to see documents like that".
#
#   This entry is now PERMANENT, not pending. Removing it means editing
#   SME-owned letter copy, which needs an SME.
BASELINE: frozenset[tuple[str, str, str]] = frozenset(
    {
        ("approved.md", "vocab.adverse_event", "adverse events"),
    }
)


def _template_files() -> list[Path]:
    """Every real template — files carrying a ``template_id`` in frontmatter.

    Excludes ``README.md``, which documents the vocabulary rules and therefore
    quotes the banned terms on purpose.
    """
    out: list[Path] = []
    for path in sorted(TEMPLATES_DIR.glob("*.md")):
        match = _FRONTMATTER_RE.match(path.read_text())
        if match and "template_id" in (yaml.safe_load(match.group(1)) or {}):
            out.append(path)
    return out


@pytest.fixture(scope="module")
def observed() -> set[tuple[str, str, str]]:
    found: set[tuple[str, str, str]] = set()
    for path in _template_files():
        for flag in lint_markdown(path.read_text()):
            found.add((path.name, flag.code, flag.matched.lower()))
    return found


def test_template_discovery_finds_every_template() -> None:
    """Guard the discovery filter itself — a broken regex would vacuously pass.

    Pinned by name rather than by count, so adding a template is a deliberate
    edit here: every letter this system can send has to pass the vocabulary
    lint below, and a template that slipped past discovery would be the one
    letter nobody checked.
    """
    assert {p.name for p in _template_files()} == {
        # Stage 5 determinations.
        "approved.md",
        "contingent.md",
        "deferred_disapproved.md",
        "nhsr.md",
        "not_engaged.md",
        "not_research.md",
        # Stage 4 — asks the PI a question; carries no determination.
        "pi_clarification.md",
    }


def test_no_new_vocabulary_violations(observed: set[tuple[str, str, str]]) -> None:
    new = observed - BASELINE
    if new:
        detail = "\n".join(
            f"  {name}: [{code}] {matched!r}" for name, code, matched in sorted(new)
        )
        pytest.fail(
            "Letter templates introduced controlled-vocabulary violations:\n"
            f"{detail}\n\n"
            "Letter copy is SME-owned. Either revise the prose, or — if the SME "
            "confirms the wording is correct — add the entry to BASELINE in this "
            "file with the reason it stands."
        )


def test_baseline_has_no_stale_entries(observed: set[tuple[str, str, str]]) -> None:
    stale = BASELINE - observed
    if stale:
        detail = "\n".join(f"  {name}: [{code}] {matched!r}" for name, code, matched in sorted(stale))
        pytest.fail(
            "BASELINE lists violations that no longer occur:\n"
            f"{detail}\n\nRemove them so the baseline keeps shrinking."
        )


def test_baseline_is_documented_and_small() -> None:
    """A growing baseline means the gate is being routed around."""
    assert len(BASELINE) <= 3, (
        "The letter-template vocabulary baseline has grown. Each entry is a place "
        "where approved copy contradicts CLAUDE.md hard constraint #5 — resolve "
        "them with the SME rather than accumulating exceptions."
    )


def test_reportable_new_information_is_the_preferred_term() -> None:
    """RNI should appear where reporting obligations are described.

    This is the positive half of the adverse-event rule: banning a term only
    helps if the replacement is actually in use somewhere.
    """
    corpus = "\n".join(p.read_text().lower() for p in _template_files())
    assert "unanticipated problems" in corpus, (
        "No template describes PI reporting obligations; the vocabulary rule has "
        "nothing to protect."
    )


def test_flags_report_a_usable_location() -> None:
    """Whatever the baseline holds, each hit must be locatable for the SME."""
    for path in _template_files():
        text = path.read_text()
        for flag in lint_markdown(text):
            line = line_number(text, flag.start)
            assert 1 <= line <= text.count("\n") + 1
            assert text[flag.start : flag.end].lower() == flag.matched.lower()
