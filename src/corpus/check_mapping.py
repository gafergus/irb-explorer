"""Check-to-section mapping loader and validator.

Loads ``corpus/check_to_section.yaml`` and verifies every cited section ID
resolves to a real file in the corpus. Guards design.md §3.3 hard constraint:
no hallucinated regulatory citations.

Run as ``python -m corpus.check_mapping validate`` — exits non-zero on
unresolved citations.
"""

from __future__ import annotations

import sys
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel, Field

from corpus.loader import CORPUS_DIR, SectionNotFound, load_section

CHECK_MAPPING_FILE = CORPUS_DIR / "check_to_section.yaml"


class CheckMapping(BaseModel):
    check_id: str
    citations: list[str]
    description: str = ""


class ValidationResult(BaseModel):
    ok: bool
    missing: list[tuple[str, str]] = Field(default_factory=list)
    """List of (check_id, section_id) pairs that did not resolve."""

    checked_citations: int = 0


@lru_cache(maxsize=1)
def load_check_mapping() -> dict[str, CheckMapping]:
    if not CHECK_MAPPING_FILE.exists():
        raise FileNotFoundError(f"missing {CHECK_MAPPING_FILE}")
    raw = yaml.safe_load(CHECK_MAPPING_FILE.read_text()) or {}
    out: dict[str, CheckMapping] = {}
    for check_id, payload in raw.items():
        if not isinstance(payload, dict):
            raise ValueError(f"check {check_id!r}: expected mapping, got {type(payload)}")
        citations = payload.get("citations") or []
        if not isinstance(citations, list) or not citations:
            raise ValueError(f"check {check_id!r}: citations must be a non-empty list")
        out[check_id] = CheckMapping(
            check_id=check_id,
            citations=[str(c).strip() for c in citations],
            description=str(payload.get("description") or "").strip(),
        )
    return out


def validate_mapping() -> ValidationResult:
    mapping = load_check_mapping()
    missing: list[tuple[str, str]] = []
    checked = 0
    for check_id, entry in mapping.items():
        for citation in entry.citations:
            checked += 1
            try:
                load_section(citation)
            except (SectionNotFound, FileNotFoundError):
                missing.append((check_id, citation))
    return ValidationResult(ok=not missing, missing=missing, checked_citations=checked)


def clear_cache() -> None:
    load_check_mapping.cache_clear()


def _cli_validate() -> int:
    result = validate_mapping()
    if result.ok:
        print(
            f"OK — {result.checked_citations} citations across "
            f"{len(load_check_mapping())} checks all resolve."
        )
        return 0
    print(
        f"FAILED — {len(result.missing)} unresolved citations of "
        f"{result.checked_citations} checked:",
        file=sys.stderr,
    )
    for check_id, citation in result.missing:
        print(f"  {check_id} -> {citation}", file=sys.stderr)
    return 1


def main(argv: list[str]) -> int:
    if len(argv) < 1 or argv[0] != "validate":
        print("usage: python -m corpus.check_mapping validate", file=sys.stderr)
        return 2
    return _cli_validate()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
