"""Suggestion catalog loader and validator.

Loads ``corpus/suggestion_catalog.yaml`` and provides typed, frozen access to
every suggestion ID the system can emit plus every legal reason/disposition
code. Validates that every ``review.check.*`` and ``juris.gate.*`` ID resolves
to a real key in ``corpus/check_to_section.yaml`` and that every entry has at
least one outcome code.

Run as ``python -m telemetry.check_catalog validate`` — exits non-zero on
validation problems.
"""

from __future__ import annotations

from functools import lru_cache

import yaml
from pydantic import BaseModel, Field

from corpus.check_mapping import load_check_mapping
from corpus.loader import CORPUS_DIR

CATALOG_FILE = CORPUS_DIR / "suggestion_catalog.yaml"

_JURIS_GATE_PREFIX = "juris.gate."
_REVIEW_CHECK_PREFIX = "review.check."


class SuggestionNotFound(KeyError):
    """Raised when a suggestion ID is not present in the catalog."""


class SuggestionEntry(BaseModel, frozen=True):
    suggestion_id: str
    outcome_codes: tuple[str, ...]
    description: str = ""


class SuggestionCatalog(BaseModel, frozen=True):
    version: str
    suggestions: dict[str, SuggestionEntry]
    reason_codes: tuple[str, ...] = Field(default=())
    disposition_actions: tuple[str, ...] = Field(default=())


def _parse_suggestions(raw: dict) -> dict[str, SuggestionEntry]:
    out: dict[str, SuggestionEntry] = {}
    for sid, payload in raw.items():
        if not isinstance(payload, dict):
            raise ValueError(f"suggestion {sid!r}: expected mapping, got {type(payload)}")
        outcome_codes = payload.get("outcome_codes") or []
        if not isinstance(outcome_codes, list):
            raise ValueError(f"suggestion {sid!r}: outcome_codes must be a list")
        out[sid] = SuggestionEntry(
            suggestion_id=sid,
            outcome_codes=tuple(str(c) for c in outcome_codes),
            description=str(payload.get("description") or "").strip(),
        )
    return out


@lru_cache(maxsize=1)
def load_catalog() -> SuggestionCatalog:
    """Load and return the suggestion catalog. Result is cached."""
    if not CATALOG_FILE.exists():
        raise FileNotFoundError(f"missing {CATALOG_FILE}")
    raw = yaml.safe_load(CATALOG_FILE.read_text()) or {}

    if "version" not in raw:
        raise ValueError("suggestion_catalog.yaml: missing top-level 'version' field")
    if "suggestions" not in raw:
        raise ValueError("suggestion_catalog.yaml: missing top-level 'suggestions' section")

    suggestions = _parse_suggestions(raw["suggestions"])
    reason_codes = tuple(str(c) for c in (raw.get("reason_codes") or []))
    disposition_actions = tuple(str(a) for a in (raw.get("disposition_actions") or []))

    return SuggestionCatalog(
        version=str(raw["version"]),
        suggestions=suggestions,
        reason_codes=reason_codes,
        disposition_actions=disposition_actions,
    )


def get_suggestion(suggestion_id: str) -> SuggestionEntry:
    """Return a SuggestionEntry by ID. Raises SuggestionNotFound if unknown."""
    catalog = load_catalog()
    try:
        return catalog.suggestions[suggestion_id]
    except KeyError:
        raise SuggestionNotFound(
            f"unknown suggestion ID: {suggestion_id!r}"
        ) from None


def _validate_suggestions(raw_suggestions: dict) -> list[str]:
    """Validate a dict of raw suggestion entries (as loaded from YAML).

    Returns a list of problem strings; empty means valid. Used internally
    by validate_catalog() and exposed for unit testing with synthetic data.

    Validation rules:
    - every entry must be a mapping (dict);
    - every entry must have at least one outcome code;
    - every ``review.check.*`` and ``juris.gate.*`` ID must resolve to a real
      key in ``corpus/check_to_section.yaml``.

    Note: the ``juris.gate.*`` keys (is_research, human_subjects,
    institution_engaged) entered check_to_section.yaml with the R3 gate
    citations (SME answer packet A1; OHRP guidance ingestion approved in A2,
    2026-06-10), so they are cross-referenced there exactly like
    ``review.check.*`` IDs.
    """
    check_mapping = load_check_mapping()
    problems: list[str] = []

    for sid, payload in raw_suggestions.items():
        # Rule: every entry must be a mapping
        if not isinstance(payload, dict):
            problems.append(f"{sid!r}: entry is not a mapping")
            continue

        outcome_codes = payload.get("outcome_codes") or []

        # Rule: every entry must have at least one outcome code
        if not outcome_codes:
            problems.append(f"{sid!r}: must have at least one outcome code")

        # Rule: review.check.* and juris.gate.* IDs must resolve to a real
        # check_to_section key
        for prefix in (_REVIEW_CHECK_PREFIX, _JURIS_GATE_PREFIX):
            if sid.startswith(prefix):
                check_id = sid[len(prefix):]
                if check_id not in check_mapping:
                    problems.append(
                        f"{sid!r}: check_id {check_id!r} not found in check_to_section.yaml"
                    )

    return problems


def validate_catalog() -> list[str]:
    """Validate the loaded catalog against corpus/check_to_section.yaml.

    Returns a list of problem strings; empty means valid.
    Validation rules:
    - every entry must be a mapping;
    - every ``review.check.*`` and ``juris.gate.*`` ID resolves to a real
      check_to_section.yaml key;
    - every entry has at least one outcome code.

    Note: yaml.safe_load silently keeps the *last* value for duplicate keys,
    so duplicate suggestion IDs are NOT detected here.
    """
    if not CATALOG_FILE.exists():
        return [f"catalog file missing: {CATALOG_FILE}"]

    raw = yaml.safe_load(CATALOG_FILE.read_text()) or {}
    raw_suggestions = raw.get("suggestions") or {}
    return _validate_suggestions(raw_suggestions)


def clear_cache() -> None:
    """Drop the cached catalog. Use in tests after mutating files on disk."""
    load_catalog.cache_clear()
