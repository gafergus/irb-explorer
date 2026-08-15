"""Prose linter over the controlled-vocabulary rules.

Flags, never rewrites — see the package docstring for why.

Offsets in every :class:`LintFlag` are valid against the **original** input
string, including for :func:`lint_markdown`, which masks non-prose regions with
spaces rather than deleting them. The frontend can therefore highlight a span
without re-deriving anything.

**The lint never reads quoted text.** Nobody may be flagged for words they are
reporting rather than choosing. SME ask 3.4 Q6 put it plainly — asked which
legitimate IRB phrases contain the banned words, the answer was: "I am not
sure what this is getting at – investigators need to be able to describe the
risks of their study." Exactly so. An investigator writing "low risk" in a
protocol is describing their study; an analyst quoting that sentence back as
evidence is doing their job. Neither is a vocabulary violation, and a linter
that says otherwise is one an analyst learns to ignore — which costs more than
the rule was ever worth. See :func:`lint_quotable` and ``_QUOTED``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from style.vocabulary import EXEMPTIONS, RULES, Severity, VocabularyRule

# Regions of a markdown document that are not the author's prose and must never
# be linted: quoted regulation (you cannot edit the CFR), code, Jinja slots, and
# the template's own frontmatter.
_FRONTMATTER = re.compile(r"\A---\n.*?\n---\n", re.DOTALL)
_FENCED_CODE = re.compile(r"^```.*?^```", re.DOTALL | re.MULTILINE)
_INLINE_CODE = re.compile(r"`[^`\n]*`")
_BLOCKQUOTE = re.compile(r"^[ \t]*>.*$", re.MULTILINE)
_JINJA = re.compile(r"\{\{.*?\}\}|\{%.*?%\}", re.DOTALL)

# Quoted spans inside otherwise-lintable prose: straight and curly double
# quotes. Bounded to a single paragraph (no blank line inside) so one unpaired
# quote cannot swallow the rest of a document and silence the whole lint.
_QUOTED = re.compile(r'"[^"\n]{0,600}"|“[^”\n]{0,600}”')

_MASK_PATTERNS = (_FRONTMATTER, _FENCED_CODE, _INLINE_CODE, _BLOCKQUOTE, _JINJA)


@dataclass(frozen=True, slots=True)
class LintFlag:
    """One rule hit, anchored to a span of the input."""

    code: str
    span: tuple[int, int]
    matched: str
    suggestion: str
    rationale: str
    severity: Severity

    @property
    def start(self) -> int:
        return self.span[0]

    @property
    def end(self) -> int:
        return self.span[1]


def _is_exempt(rule: VocabularyRule, text: str, start: int, end: int) -> bool:
    """True when this hit falls inside a longer, legitimate phrase."""
    for exemption in EXEMPTIONS.get(rule.code, ()):
        for match in exemption.finditer(text):
            if match.start() <= start and end <= match.end():
                return True
    return False


def lint_prose(text: str, *, rules: tuple[VocabularyRule, ...] = RULES) -> list[LintFlag]:
    """Return every rule hit in ``text``, ordered by position then rule code."""
    if not text:
        return []
    flags: list[LintFlag] = []
    for rule in rules:
        for match in rule.pattern.finditer(text):
            start, end = match.span()
            if _is_exempt(rule, text, start, end):
                continue
            flags.append(
                LintFlag(
                    code=rule.code,
                    span=(start, end),
                    matched=match.group(0),
                    suggestion=rule.suggestion,
                    rationale=rule.rationale,
                    severity=rule.severity,
                )
            )
    flags.sort(key=lambda f: (f.start, f.code))
    return flags


def _mask(text: str, patterns: tuple[re.Pattern[str], ...]) -> str:
    """Blank out every match, preserving offsets.

    Masked characters become spaces; newlines survive so line numbers in any
    downstream report still line up with the original file.
    """
    chars = list(text)
    for pattern in patterns:
        for match in pattern.finditer(text):
            for i in range(match.start(), match.end()):
                if chars[i] != "\n":
                    chars[i] = " "
    return "".join(chars)


def mask_non_prose(text: str) -> str:
    """Blank out frontmatter, code, blockquotes, and Jinja, preserving offsets."""
    return _mask(text, _MASK_PATTERNS)


def mask_quoted(text: str) -> str:
    """Blank out double-quoted spans, preserving offsets.

    Quoted text is someone else's words — an investigator's protocol, a
    sponsor's report, a passage of regulation. The author being linted did not
    choose those words and cannot change them.
    """
    return _mask(text, (_QUOTED,))


def lint_markdown(text: str) -> list[LintFlag]:
    """Lint a markdown document, skipping quoted regulation, code, and Jinja."""
    return lint_prose(mask_non_prose(text))


def lint_quotable(text: str) -> list[LintFlag]:
    """Lint prose that may quote a protocol — findings, stipulations, notes.

    Same rules as :func:`lint_prose`, minus anything inside quotation marks.
    This is the entry point for analyst-authored fields; :func:`lint_prose`
    stays available for text that quotes nothing.

    SME ask 3.4 Q6 is the authority. It also answers ask 3.4 Q3: "low risk" is
    wrong as a determination and fine as a description of what a protocol
    says, and the difference between the two is exactly whether it is quoted.
    """
    return lint_prose(mask_quoted(text))


def lint_evidence_excerpt(text: str) -> list[LintFlag]:
    """No flags, ever. An evidence excerpt is a verbatim protocol quotation.

    Present as a function rather than as "just don't call the linter" so the
    rule is visible at the call site and testable: flagging an analyst for the
    investigator's vocabulary is the single fastest way to make the whole
    feature ignored.
    """
    return []


def line_number(text: str, offset: int) -> int:
    """1-indexed line containing ``offset``."""
    return text.count("\n", 0, offset) + 1


def summarize(flags: list[LintFlag]) -> dict[str, int]:
    """Content-free counts for audit payloads: per-code plus per-severity.

    Deliberately returns codes and integers only — never the matched text. The
    audit payload for ``style.lint_flagged`` is built from this.
    """
    out: dict[str, int] = {}
    for flag in flags:
        out[flag.code] = out.get(flag.code, 0) + 1
    out["_errors"] = sum(1 for f in flags if f.severity == "error")
    out["_warnings"] = sum(1 for f in flags if f.severity == "warning")
    return out


def has_errors(flags: list[LintFlag]) -> bool:
    return any(f.severity == "error" for f in flags)
