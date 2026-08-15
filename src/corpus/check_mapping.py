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

import yaml
from pydantic import BaseModel, Field

from corpus.loader import CORPUS_DIR, SectionNotFound, load_section

CHECK_MAPPING_FILE = CORPUS_DIR / "check_to_section.yaml"

#: The FDA frameworks a check may carry extra citations for. Kept as a literal
#: set (not an import from ``review.routing``) because ``corpus`` must not
#: depend on ``review`` — the citation gateway sits below the review runner.
#: ``tests/corpus`` pins the two in agreement.
_FDA_FRAMEWORKS: frozenset[str] = frozenset({"drug", "device"})


class CheckMapping(BaseModel):
    check_id: str
    citations: list[str]
    description: str = ""

    #: FDA citations that ride ALONGSIDE ``citations`` when the submission's
    #: review type puts an FDA-regulated article under study (SME ask 2.3:
    #: "these checks need to be done in tandem with the HHS regulations").
    #: Keyed by framework — ``"drug"`` / ``"device"`` — matching
    #: ``review.routing.fda_framework_for``. Never a replacement for the
    #: 45 CFR 46 citations, always an addition.
    fda_citations: dict[str, list[str]] = Field(default_factory=dict)

    def citations_for(self, fda_framework: str | None) -> list[str]:
        """Citations for one run of this check, in injection order.

        ``fda_framework`` is None for non-drug/device review types, in which
        case this is exactly ``citations``.
        """
        if not fda_framework:
            return list(self.citations)
        extra = self.fda_citations.get(fda_framework, [])
        return list(self.citations) + [c for c in extra if c not in self.citations]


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
        fda_raw = payload.get("fda_citations") or {}
        if not isinstance(fda_raw, dict):
            raise ValueError(
                f"check {check_id!r}: fda_citations must be a mapping of "
                f"framework -> list, got {type(fda_raw)}"
            )
        fda: dict[str, list[str]] = {}
        for framework, cites in fda_raw.items():
            if framework not in _FDA_FRAMEWORKS:
                raise ValueError(
                    f"check {check_id!r}: unknown FDA framework {framework!r}; "
                    f"expected one of {sorted(_FDA_FRAMEWORKS)}"
                )
            if not isinstance(cites, list) or not cites:
                raise ValueError(
                    f"check {check_id!r}: fda_citations[{framework!r}] must be "
                    "a non-empty list"
                )
            fda[framework] = [str(c).strip() for c in cites]
        out[check_id] = CheckMapping(
            check_id=check_id,
            citations=[str(c).strip() for c in citations],
            description=str(payload.get("description") or "").strip(),
            fda_citations=fda,
        )
    return out


def validate_mapping() -> ValidationResult:
    """Resolve every citation in the registry — 45 CFR AND 21 CFR alike.

    The FDA citations are validated on exactly the same terms as the Common
    Rule ones. Hard constraint #1 does not soften because a citation belongs
    to a second title.
    """
    mapping = load_check_mapping()
    missing: list[tuple[str, str]] = []
    checked = 0
    for check_id, entry in mapping.items():
        all_citations = list(entry.citations)
        for cites in entry.fda_citations.values():
            all_citations.extend(cites)
        for citation in all_citations:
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
