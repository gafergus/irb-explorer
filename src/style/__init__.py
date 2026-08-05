"""House voice — controlled vocabulary and register lint.

Two layers, one owner each:

- **Register** (how it sounds) is shaped by the prompt-side house style block in
  ``src/llm/prompts/house_style.py``. Generated prose should read as an IRB
  analyst wrote it, not a software engineer.
- **Vocabulary** (which words are allowed) is the hard floor beneath that, and
  it is enforced here. CLAUDE.md hard constraint #5.

This package **flags and never rewrites.** The rules are regular expressions
over natural-language prose; they will false-positive, and silently altering an
analyst's or an SME's words to satisfy a regex is worse than showing them a
suggestion they can decline. Every code path here is advisory.

Scope note: this covers register and vocabulary only. Stipulation *conventions*
(tone, specificity, deadline handling) are SME ask E2 and live in
``src/letters/stipulation_conventions.py``. Two style layers, two owners — do
not let this module quietly answer E2.
"""

from __future__ import annotations

from style.lint import (
    LintFlag,
    lint_markdown,
    lint_prose,
    summarize,
)
from style.vocabulary import RULES, VocabularyRule, rule_codes

__all__ = [
    "RULES",
    "LintFlag",
    "VocabularyRule",
    "lint_markdown",
    "lint_prose",
    "rule_codes",
    "summarize",
]
