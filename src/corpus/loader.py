"""Section-keyed regulatory corpus loader.

Per design.md §3.3: every cited section ID must resolve to a real file in this
corpus. Subsection IDs like ``45_CFR_46.111(a)(1)`` resolve to the parent
section file (``46.111``) — the parent body contains all subsections.
``OHRP_GUIDANCE_*`` IDs resolve against the guidance documents under
``corpus/ohrp_guidance/`` by frontmatter ``section_id``.

Two CFR titles are pinned:

- ``45_CFR_<part>.<section>`` → ``corpus/cfr_45_46/`` (the Common Rule).
- ``21_CFR_<part>.<section>`` → ``corpus/cfr_21/`` (FDA). Added 2026-08-15
  under SME ask 2.3: "these checks need to be done in tandem with the HHS
  regulations. They will apply any time an FDA regulated product is under
  study." A whole-part reference (``21_CFR_312``) is legal for title 21 and
  resolves to that part's index file — FDA parts are cited as wholes far more
  often than Common Rule sections are.

Hard constraint: no vector retrieval, no LLM lookup. Plain on-disk files keyed
by section ID.
"""

from __future__ import annotations

import re
from functools import cache, lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel, Field

from resources import resource_root

REPO_ROOT = resource_root()
CORPUS_DIR = REPO_ROOT / "corpus"
CFR_DIR = CORPUS_DIR / "cfr_45_46"
FDA_DIR = CORPUS_DIR / "cfr_21"
OHRP_DIR = CORPUS_DIR / "ohrp_guidance"
VERSION_FILE = CORPUS_DIR / "VERSION"

#: ``"45_CFR_"`` → the directory its sections live in. Adding a title is a
#: one-line change here plus a fetch in ``scripts/refresh_corpus.py``.
CFR_TITLE_DIRS: dict[str, Path] = {
    "45_CFR_": CFR_DIR,
    "21_CFR_": FDA_DIR,
}

_FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n?(.*)", re.DOTALL)
#: A section reference (``45_CFR_46.111(a)(1)``) or, for title 21 only, a
#: whole-part reference (``21_CFR_312``). Trailing subsection parentheses are
#: stripped either way — the parent file carries every subsection.
_PARENT_ID_RE = re.compile(r"^((?:45|21)_CFR_\d+(?:\.\d+)?)(?:\([^)]+\))*$")

OHRP_ID_PREFIX = "OHRP_GUIDANCE_"


class SectionNotFound(KeyError):
    """Raised when a section ID does not resolve to a corpus file."""


class RegulationSection(BaseModel):
    section_id: str
    section_number: str | None = None
    citation: str
    subpart: str | None = None
    subpart_title: str | None = None
    version: str
    source_url: str
    retrieved: str | None = None
    body: str
    source_path: Path = Field(exclude=True)


def parent_section_id(section_id: str) -> str:
    """Return the parent section ID for a possibly-subsectioned reference.

    >>> parent_section_id("45_CFR_46.111(a)(1)")
    '45_CFR_46.111'
    >>> parent_section_id("45_CFR_46.111")
    '45_CFR_46.111'
    >>> parent_section_id("21_CFR_50.25(a)")
    '21_CFR_50.25'
    >>> parent_section_id("21_CFR_312")
    '21_CFR_312'
    """
    match = _PARENT_ID_RE.match(section_id)
    if not match:
        return section_id
    return match.group(1)


def section_dir_and_filename(section_id: str) -> tuple[Path, str]:
    """Map a canonical CFR ID to its directory and on-disk filename.

    ``45_CFR_46.111`` -> (corpus/cfr_45_46, ``46_111.md``)
    ``21_CFR_50.25``  -> (corpus/cfr_21,    ``50_25.md``)
    ``21_CFR_312``    -> (corpus/cfr_21,    ``312.md``) — a whole-part index.
    """
    parent = parent_section_id(section_id)
    for prefix, directory in CFR_TITLE_DIRS.items():
        if parent.startswith(prefix):
            number = parent[len(prefix):]
            return directory, number.replace(".", "_") + ".md"
    raise SectionNotFound(f"unrecognized section id format: {section_id}")


def section_id_to_filename(section_id: str) -> str:
    """Map a canonical ID to the on-disk filename (without its directory).

    ``45_CFR_46.111`` -> ``46_111.md``
    """
    return section_dir_and_filename(section_id)[1]


@cache
def _read_file(path: Path) -> RegulationSection:
    if not path.exists():
        raise SectionNotFound(f"corpus file missing: {path}")

    text = path.read_text()
    match = _FRONTMATTER_RE.match(text)
    if not match:
        raise ValueError(f"missing YAML frontmatter in {path}")
    frontmatter_yaml, body = match.group(1), match.group(2).strip()
    fm = yaml.safe_load(frontmatter_yaml) or {}

    required = ("section_id", "citation", "version", "source_url")
    missing = [k for k in required if not fm.get(k)]
    if missing:
        raise ValueError(f"{path}: frontmatter missing fields: {missing}")

    return RegulationSection(
        section_id=fm["section_id"],
        section_number=fm.get("section_number"),
        citation=fm["citation"],
        subpart=fm.get("subpart") or None,
        subpart_title=fm.get("subpart_title") or None,
        version=fm["version"],
        source_url=fm["source_url"],
        retrieved=str(fm.get("retrieved")) if fm.get("retrieved") else None,
        body=body,
        source_path=path,
    )


@cache
def _ohrp_index() -> dict[str, Path]:
    """Map ``OHRP_GUIDANCE_*`` section IDs to files under ``corpus/ohrp_guidance/``.

    Guidance filenames are document slugs (not derivable from the section ID),
    so resolution goes through each file's frontmatter ``section_id``.
    """
    index: dict[str, Path] = {}
    for path in sorted(OHRP_DIR.glob("*.md")):
        if path.name == "README.md":
            continue
        section = _read_file(path)
        if section.section_id in index:
            raise ValueError(
                f"duplicate section_id '{section.section_id}' in OHRP guidance: "
                f"first seen in '{index[section.section_id].name}', "
                f"also in '{path.name}'"
            )
        index[section.section_id] = path
    return index


def load_section(section_id: str) -> RegulationSection:
    """Load a regulation section or OHRP guidance document by canonical ID.

    Subsection references (``45_CFR_46.111(a)(1)``) resolve to the parent file.
    ``OHRP_GUIDANCE_*`` IDs resolve via frontmatter under ``corpus/ohrp_guidance/``.
    Raises ``SectionNotFound`` if no corpus file maps to ``section_id``.
    """
    if section_id.startswith(OHRP_ID_PREFIX):
        path = _ohrp_index().get(section_id)
        if path is None:
            raise SectionNotFound(
                f"no OHRP guidance file for {section_id} (looked in {OHRP_DIR})"
            )
        return _read_file(path)
    directory, filename = section_dir_and_filename(section_id)
    path = directory / filename
    if not path.exists():
        raise SectionNotFound(f"no corpus file for {section_id} (looked at {path})")
    return _read_file(path)


def citation_label(section_id: str) -> str:
    """Return the short human citation for ``section_id``.

    The corpus stores a full citation (``"45 CFR 46.116 — General requirements
    for informed consent"``); the part before the em dash is the form a reader
    expects in running prose or a parenthetical. OHRP guidance titles carry no
    em dash and are returned whole, because they have no shorter form.

    Use this anywhere a section ID would otherwise reach a human. The raw ID
    (``45_CFR_46.116``) is an internal key and must never appear in a letter,
    a finding, or anything else a PI reads.

    Raises ``SectionNotFound`` like :func:`load_section` — a citation that does
    not resolve is hard constraint #1's problem, not a formatting fallback.
    """
    citation = load_section(section_id).citation
    head, _, _ = citation.partition("—")
    return head.strip() or citation.strip()


def list_sections() -> list[str]:
    """Return all canonical section IDs present in the corpus, sorted."""
    ids: list[str] = []
    for directory in CFR_TITLE_DIRS.values():
        if not directory.exists():
            continue
        for path in sorted(directory.glob("*.md")):
            if path.name.startswith("_") or path.name == "README.md":
                continue
            ids.append(_read_file(path).section_id)
    ids.extend(sorted(_ohrp_index()))
    return ids


@lru_cache(maxsize=1)
def current_corpus_version() -> str:
    if not VERSION_FILE.exists():
        raise FileNotFoundError(f"corpus/VERSION not found at {VERSION_FILE}")
    return VERSION_FILE.read_text().strip()


def clear_cache() -> None:
    """Drop cached reads. Use in tests after mutating files on disk."""
    _read_file.cache_clear()
    _ohrp_index.cache_clear()
    current_corpus_version.cache_clear()
