"""Controlled-vocabulary and register rules for generated IRB prose.

Rule severities:

``error``
    Vocabulary CLAUDE.md bans outright ("no risk", "high risk", "Adverse
    Event"). These are terms of art with a specific regulatory meaning the
    product deliberately does not use.

``warning``
    Register nits — words that make prose read as though a software engineer
    wrote it rather than an IRB analyst, plus LLM tells. Advisory only.

Adding a rule is a content change to the product's voice. Bump
``VOCABULARY_VERSION`` and expect the letter-template baseline test to need
regeneration (see ``tests/style/test_templates_conform.py``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

#: Bump on any change to RULES. Recorded alongside ``house_style_version``.
VOCABULARY_VERSION = "v1"

Severity = Literal["error", "warning"]


@dataclass(frozen=True, slots=True)
class VocabularyRule:
    """One lint rule: a pattern, what to say instead, and why."""

    code: str
    pattern: re.Pattern[str]
    suggestion: str
    rationale: str
    severity: Severity


def _rule(
    code: str,
    regex: str,
    suggestion: str,
    rationale: str,
    severity: Severity,
) -> VocabularyRule:
    return VocabularyRule(
        code=code,
        pattern=re.compile(regex, re.IGNORECASE),
        suggestion=suggestion,
        rationale=rationale,
        severity=severity,
    )


# --- Banned vocabulary (CLAUDE.md hard constraint #5) ------------------------

_BANNED: tuple[VocabularyRule, ...] = (
    _rule(
        "vocab.no_risk",
        r"\bno\s+risks?\b",
        "minimal risk",
        'The regulatory risk vocabulary is "minimal risk" and "greater than '
        'minimal risk". "No risk" is not a category under 45 CFR 46 and '
        "overstates what a review can conclude.",
        "error",
    ),
    _rule(
        "vocab.high_risk",
        r"\bhigh\s+risk\b",
        "greater than minimal risk",
        '"High risk" is not a regulatory category. 45 CFR 46 recognizes '
        '"minimal risk" and "greater than minimal risk".',
        "error",
    ),
    _rule(
        "vocab.low_risk",
        r"\blow\s+risk\b",
        "minimal risk",
        '"Low risk" is not a regulatory category; the term of art is '
        '"minimal risk".',
        "error",
    ),
    _rule(
        # Negative lookahead so "adverse event reporting requirements imposed by
        # the sponsor" style references to someone else's framework still flag,
        # but the possessive/quoted forms an analyst is quoting do not compound.
        "vocab.adverse_event",
        r"\badverse\s+events?\b",
        "reportable new information (RNI)",
        "This product uses RNI (Reportable New Information) as the reporting "
        'category. "Adverse event" is FDA/ICH safety-reporting vocabulary and '
        "means something narrower.",
        "error",
    ),
)


# --- Register: tech vocabulary in an IRB office ------------------------------

_REGISTER: tuple[VocabularyRule, ...] = (
    _rule(
        "register.user",
        r"\b(?:end[-\s]?)?users?\b",
        "subject (or participant)",
        '45 CFR 46 says "subject". An IRB letter that calls a research '
        'subject a "user" reads as software documentation.',
        "warning",
    ),
    _rule(
        "register.leverage",
        r"\bleverag(?:e|es|ed|ing)\b",
        "use",
        "Business-consulting register. IRB correspondence uses plain verbs.",
        "warning",
    ),
    _rule(
        "register.utilize",
        r"\butiliz(?:e|es|ed|ing|ation)\b",
        "use",
        'Inflated variant of "use" with no added meaning.',
        "warning",
    ),
    _rule(
        "register.stakeholder",
        r"\bstakeholders?\b",
        "the investigator, the sponsor, the IRB (name them)",
        "Name the party. IRB correspondence is addressed to specific people "
        "with specific obligations.",
        "warning",
    ),
    _rule(
        "register.actionable",
        r"\bactionable\b",
        "specific (say what to do)",
        "Product-management register. A stipulation should state the action, "
        "not describe itself as actionable.",
        "warning",
    ),
    _rule(
        "register.best_practice",
        r"\bbest[-\s]practices?\b",
        "the requirement at <citation>, or accepted practice",
        "An IRB determination rests on regulation, not on best practice. If "
        "the point is regulatory, cite it; if it is advisory, say so.",
        "warning",
    ),
    _rule(
        "register.reach_out",
        r"\breach(?:es|ed|ing)?\s+out\b",
        "contact",
        "Correspondence register.",
        "warning",
    ),
    _rule(
        "register.robust",
        r"\brobust\b",
        "adequate, or state the specific sufficiency criterion",
        "Vague approval word. Say what makes it adequate.",
        "warning",
    ),
    _rule(
        "register.onboard",
        r"\bon[-\s]?board(?:s|ed|ing)?\b",
        "enroll",
        'Subjects are enrolled, not "onboarded".',
        "warning",
    ),
    _rule(
        "register.the_system",
        r"\bthe\s+(?:system|model|tool|algorithm|AI)\s+"
        r"(?:determin\w+|conclud\w+|decid\w+|found|assess\w+)\b",
        "the IRB determined",
        "A determination is made by the IRB, never by the software. Hard "
        "constraint #3: no automated determination.",
        "error",
    ),
    _rule(
        "register.going_forward",
        r"\bgoing\s+forward\b",
        "after this determination, or from <date>",
        "Filler. Name the point in time.",
        "warning",
    ),
)


# --- Register: LLM tells -----------------------------------------------------

_LLM_TELLS: tuple[VocabularyRule, ...] = (
    _rule(
        "llm.it_is_important",
        r"\bit\s+is\s+important\s+to\s+(?:note|remember|understand)\b",
        "state the point directly",
        "Throat-clearing. If it is important, the sentence itself carries it.",
        "warning",
    ),
    _rule(
        "llm.it_should_be_noted",
        r"\bit\s+should\s+be\s+noted\s+that\b",
        "state the point directly",
        "Throat-clearing.",
        "warning",
    ),
    _rule(
        "llm.delve",
        r"\bdelv(?:e|es|ed|ing)\b",
        "examine, review",
        "Characteristic model vocabulary; not how IRB correspondence reads.",
        "warning",
    ),
    _rule(
        "llm.crucial",
        r"\b(?:crucial|pivotal)\b",
        "required, or necessary",
        "Overstated register. In a determination, say whether it is required.",
        "warning",
    ),
    _rule(
        "llm.comprehensive_overview",
        r"\bcomprehensive\s+(?:overview|understanding|analysis)\b",
        "review, assessment",
        "Characteristic model phrasing.",
        "warning",
    ),
)


RULES: tuple[VocabularyRule, ...] = _BANNED + _REGISTER + _LLM_TELLS


#: Patterns whose match must be *excluded* from a rule's own hits, keyed by rule
#: code. These are the legitimate longer phrases that contain a banned string.
#: "greater than minimal risk" must not trip a bare-"minimal risk" rule; the
#: risk rules are written narrowly enough that only these two are needed today.
EXEMPTIONS: dict[str, tuple[re.Pattern[str], ...]] = {
    "vocab.no_risk": (
        # "there is no risk-of-bias assessment" — methodological, not regulatory.
        re.compile(r"\bno\s+risk[-\s]of[-\s]bias\b", re.IGNORECASE),
    ),
    "register.user": (
        # "user manual" is a document kind in this product (ifu_user_manual).
        re.compile(r"\buser\s+manual\b", re.IGNORECASE),
        re.compile(r"\bend[-\s]user\s+licen[cs]e\b", re.IGNORECASE),
    ),
}


def rule_codes() -> frozenset[str]:
    """Every rule code, for catalog cross-checks and payload validation."""
    return frozenset(rule.code for rule in RULES)


def get_rule(code: str) -> VocabularyRule:
    for rule in RULES:
        if rule.code == code:
            return rule
    raise KeyError(code)
