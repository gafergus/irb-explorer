#!/usr/bin/env python3
"""Refresh `corpus/cfr_21/` (FDA) from the eCFR via the MCP server.

Operator-driven (`make refresh-fda-corpus`), sibling to
`scripts/refresh_corpus.py`. Per design.md §13/§14 this is the **only** path
that mutates the pinned FDA corpus; the system at runtime never calls the MCP
— it reads the markdown files this script writes.

Scope, from the SME's final answer packet (MR edits 08.15.26), ask 2.3:

    "Yes, but these checks need to be done in tandem with the HHS
    regulations. They will apply any time an FDA regulated product is under
    study. The tool should be able to distinguish between drug-specific
    regulations (21 CFR 312) and device-specific regulations (21 CFR 812). It
    should know that the HHS approval criteria are mirrored at 21 CFR 56, and
    that 21 CFR 50 include the FDA's informed consent requirements."

So four parts: 50 (informed consent), 56 (IRBs — the mirrored approval
criteria), 312 (IND / drug), 812 (IDE / device).

Behavior:
- Walks each part via `get_cfr_structure` and fetches every section's text.
- Writes per-section markdown with the same frontmatter convention as
  `corpus/cfr_45_46/`, so `src/corpus/loader.py` reads both identically.
  Idempotent — only rewrites when the body SHA-256 changes.
- Additionally writes ONE part-index file per part (`312.md`, `812.md`, …)
  so a whole-part citation (`21_CFR_312`) resolves. FDA parts are cited as
  wholes far more often than Common Rule sections are, and the SME's answer
  names them that way. The index is a derived table of contents, clearly
  labelled as such — it is NOT regulation text and carries no body a check
  could quote as a citation.
- Writes `corpus/cfr_21/_meta.yaml` with the pin date, and bumps
  `corpus/VERSION` if anything changed.
- Runs the citation validator at the end and exits non-zero on failure.

Run:  python scripts/fetch_fda_corpus.py [--date YYYY-MM-DD]
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import re
import sys
from dataclasses import dataclass
from datetime import date as _date
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from ecfr_mcp.client import open_ecfr_session  # noqa: E402
from ecfr_mcp.ecfr import (  # noqa: E402
    CFRContent,
    StructureNode,
    get_cfr_content,
    get_cfr_structure,
    get_latest_date,
)

CORPUS_DIR = REPO_ROOT / "corpus"
FDA_DIR = CORPUS_DIR / "cfr_21"
META_FILE = FDA_DIR / "_meta.yaml"
VERSION_FILE = CORPUS_DIR / "VERSION"

TITLE = 21

#: part number → what the part is, for the index file's heading.
PARTS: dict[str, str] = {
    "50": "Protection of Human Subjects",
    "56": "Institutional Review Boards",
    "312": "Investigational New Drug Application",
    "812": "Investigational Device Exemptions",
}

_HEAD_PREFIX_RE = re.compile(r"^§\s*\d+\.\d+\s*")


@dataclass(slots=True, frozen=True)
class WriteResult:
    section_id: str
    filename: str
    status: str  # "new" | "changed" | "unchanged"


def _section_filename(section_n: str) -> str:
    return section_n.replace(".", "_").replace("-", "_to_") + ".md"


def _section_id(section_n: str) -> str:
    return f"21_CFR_{section_n}"


def _section_url(part: str, section_n: str) -> str:
    if "-" in section_n:
        return f"https://www.ecfr.gov/current/title-21/chapter-I/subchapter-A/part-{part}"
    return (
        f"https://www.ecfr.gov/current/title-21/chapter-I/subchapter-A/"
        f"part-{part}/section-{section_n}"
    )


def _part_url(part: str) -> str:
    return f"https://www.ecfr.gov/current/title-21/chapter-I/subchapter-A/part-{part}"


def _enumerate_sections(node: StructureNode) -> list[tuple[str, StructureNode | None]]:
    out: list[tuple[str, StructureNode | None]] = []
    _visit(node, current_subpart=None, accumulator=out)
    return out


def _visit(
    node: StructureNode,
    current_subpart: StructureNode | None,
    accumulator: list[tuple[str, StructureNode | None]],
) -> None:
    if node.type == "subpart":
        current_subpart = node
    if node.type == "section":
        accumulator.append((node.identifier, current_subpart))
        return
    for child in node.children:
        _visit(child, current_subpart, accumulator)


def _yaml_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _format_section(
    *,
    part: str,
    section_n: str,
    content: CFRContent,
    subpart: StructureNode | None,
    pin_date: str,
) -> str:
    heading = _HEAD_PREFIX_RE.sub("", content.heading or "").rstrip(".").strip()
    citation = f"21 CFR {section_n}" + (f" — {heading}" if heading else "")
    lines = [
        "---",
        f'section_id: "{_section_id(section_n)}"',
        f'section_number: "{section_n}"',
        f'citation: "{_yaml_escape(citation)}"',
        f'subpart: "{subpart.identifier if subpart else ""}"',
        f'subpart_title: "{_yaml_escape(subpart.label.strip() if subpart else "")}"',
        f'version: "ecfr-{pin_date}"',
        f'source_url: "{_section_url(part, section_n)}"',
        f'retrieved: "{pin_date}"',
        "---",
        "",
        f"# § {section_n} {heading}".rstrip(),
        "",
    ]
    body = "\n\n".join(content.paragraphs).strip()
    return "\n".join(lines) + body + "\n"


def _format_part_index(
    *, part: str, headings: list[tuple[str, str]], pin_date: str
) -> str:
    """A part-level table of contents, so `21_CFR_<part>` resolves.

    Deliberately NOT regulation text: a check that cites the part as a whole
    gets the part's scope and its section list, and must cite a specific
    section for anything it asserts. Keeping the body an index rather than a
    concatenation of 60 sections is also what stops a whole-part citation
    from flooding a prompt.
    """
    title = PARTS[part]
    lines = [
        "---",
        f'section_id: "21_CFR_{part}"',
        f'section_number: "{part}"',
        f'citation: "21 CFR Part {part} — {_yaml_escape(title)}"',
        'subpart: ""',
        'subpart_title: ""',
        f'version: "ecfr-{pin_date}"',
        f'source_url: "{_part_url(part)}"',
        f'retrieved: "{pin_date}"',
        "---",
        "",
        f"# 21 CFR Part {part} — {title}",
        "",
        "**This file is a part index, not regulation text.** It lists the "
        "sections this part contains so that a citation to the part as a "
        "whole resolves. Anything asserted about this part must cite one of "
        "the sections below, each of which is pinned in full in this same "
        "directory.",
        "",
        "## Sections",
        "",
    ]
    lines += [f"- **§ {num}** — {head}" if head else f"- **§ {num}**" for num, head in headings]
    return "\n".join(lines) + "\n"


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _write_if_changed(path: Path, body: str, section_id: str) -> WriteResult:
    if path.exists() and _sha256(path.read_text()) == _sha256(body):
        return WriteResult(section_id, path.name, "unchanged")
    status = "changed" if path.exists() else "new"
    path.write_text(body)
    return WriteResult(section_id, path.name, status)


def _bump_version(any_changed: bool) -> str:
    current = VERSION_FILE.read_text().strip() if VERSION_FILE.exists() else "0.1.0"
    if not any_changed:
        return current
    parts = current.split(".")
    if len(parts) != 3 or not all(p.isdigit() for p in parts):
        new = "0.2.0"
    else:
        major, minor, _ = (int(p) for p in parts)
        new = f"{major}.{minor + 1}.0"
    VERSION_FILE.write_text(new + "\n")
    return new


def _write_meta(pin_date: str) -> None:
    META_FILE.write_text(
        yaml.safe_dump(
            {
                "pin_date": pin_date,
                "title": TITLE,
                "parts": sorted(PARTS, key=int),
                "source": "eCFR via ecfr-mcp",
                "scope_authority": "SME final answer packet 2026-08-15, ask 2.3",
                "refreshed_at": _date.today().isoformat(),
            },
            sort_keys=False,
        )
    )


async def _fetch_all(pin_date: str | None) -> tuple[str, list[WriteResult]]:
    async with open_ecfr_session() as session:
        latest = await get_latest_date(session, title=TITLE)
        actual_pin = pin_date or latest.date
        print(f"  pin date: {actual_pin} (eCFR latest: {latest.date})")

        FDA_DIR.mkdir(parents=True, exist_ok=True)
        results: list[WriteResult] = []

        for part in sorted(PARTS, key=int):
            structure = await get_cfr_structure(
                session, title=TITLE, part=part, date=actual_pin
            )
            pairs = _enumerate_sections(structure)
            print(f"  part {part}: {len(pairs)} sections")
            headings: list[tuple[str, str]] = []

            for section_n, subpart in pairs:
                if "-" in section_n:
                    continue  # reserved/grouped ranges have no fetchable body
                content = await get_cfr_content(
                    session, title=TITLE, part=part, section=section_n, date=actual_pin
                )
                heading = _HEAD_PREFIX_RE.sub("", content.heading or "")
                headings.append((section_n, heading.rstrip(".").strip()))
                md = _format_section(
                    part=part,
                    section_n=section_n,
                    content=content,
                    subpart=subpart,
                    pin_date=actual_pin,
                )
                result = _write_if_changed(
                    FDA_DIR / _section_filename(section_n), md, _section_id(section_n)
                )
                results.append(result)
                print(f"    [{result.status:<9}] {section_n}")

            index_md = _format_part_index(
                part=part, headings=headings, pin_date=actual_pin
            )
            results.append(
                _write_if_changed(FDA_DIR / f"{part}.md", index_md, f"21_CFR_{part}")
            )

        return actual_pin, results


def _run_validator() -> int:
    from corpus.check_mapping import _cli_validate
    from corpus.check_mapping import clear_cache as cm_clear
    from corpus.loader import clear_cache as loader_clear

    loader_clear()
    cm_clear()
    return _cli_validate()


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", default=None, help="Override pin date (YYYY-MM-DD)")
    args = parser.parse_args(argv)

    print(f"Refreshing corpus/cfr_21/ (parts {', '.join(sorted(PARTS, key=int))}) …")
    pin_date, results = asyncio.run(_fetch_all(args.date))

    any_changed = any(r.status in {"new", "changed"} for r in results)
    new_version = _bump_version(any_changed)
    _write_meta(pin_date)

    written = sum(1 for r in results if r.status != "unchanged")
    print(
        f"\nDone. Pin date {pin_date}; corpus version {new_version}. "
        f"Wrote {written} files; {len(results) - written} unchanged."
    )

    print("Running citation validator…")
    rc = _run_validator()
    if rc != 0:
        print(
            "VALIDATOR FAILED — FDA corpus refresh introduced unresolved citations.",
            file=sys.stderr,
        )
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
