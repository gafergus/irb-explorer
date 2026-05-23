#!/usr/bin/env python3
"""Refresh `corpus/cfr_45_46/` from the eCFR via the MCP server.

Operator-driven (`make refresh-corpus`). Replaces `scripts/fetch_corpus.py`,
which talked directly to the eCFR HTTP API.

Per design.md §14, this is the **only** path that mutates the local pinned
corpus. The system at runtime never calls the MCP — it reads the markdown
files this script writes.

Behavior:
- Walks 45 CFR 46 via `get_cfr_structure` to enumerate sections.
- Fetches each section's text via `get_cfr_content`.
- Writes per-section markdown files with frontmatter (section_id,
  citation, version, source_url, retrieved). Idempotent — only rewrites
  files when body SHA-256 changes.
- Updates `corpus/cfr_45_46/_meta.yaml` with the new pin date from
  `get_latest_date`.
- Bumps `corpus/VERSION` if any file changed.
- Writes a refresh report to `corpus/REFRESH_LOG.md`.
- Runs the citation validator at the end and exits non-zero on failure.

Run:  python scripts/refresh_corpus.py [--date YYYY-MM-DD]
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
CFR_DIR = CORPUS_DIR / "cfr_45_46"
META_FILE = CFR_DIR / "_meta.yaml"
VERSION_FILE = CORPUS_DIR / "VERSION"
REFRESH_LOG = CORPUS_DIR / "REFRESH_LOG.md"

_HEAD_PREFIX_RE = re.compile(r"^§\s*\d+\.\d+\s*")


@dataclass(slots=True, frozen=True)
class WriteResult:
    section_id: str
    filename: str
    status: str  # "new" | "changed" | "unchanged"
    sha256: str


def _section_filename(section_n: str) -> str:
    return section_n.replace(".", "_").replace("-", "_to_") + ".md"


def _section_id(section_n: str) -> str:
    return f"45_CFR_{section_n}"


def _section_url(section_n: str) -> str:
    if "-" in section_n:
        return "https://www.ecfr.gov/current/title-45/subtitle-A/subchapter-A/part-46"
    return (
        f"https://www.ecfr.gov/current/title-45/subtitle-A/subchapter-A/"
        f"part-46/section-{section_n}"
    )


def _enumerate_sections(node: StructureNode) -> list[tuple[str, StructureNode | None]]:
    """Walk the structure tree and return (section_id, subpart_node) pairs."""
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


def _format_markdown(
    *,
    section_n: str,
    content: CFRContent,
    subpart: StructureNode | None,
    pin_date: str,
) -> str:
    section_id = _section_id(section_n)
    heading = _HEAD_PREFIX_RE.sub("", content.heading or "").rstrip(".").strip()
    citation = f"45 CFR {section_n}" + (f" — {heading}" if heading else "")

    subpart_letter = subpart.identifier if subpart else ""
    subpart_label = subpart.label.strip() if subpart else ""

    frontmatter_lines = [
        "---",
        f'section_id: "{section_id}"',
        f'section_number: "{section_n}"',
        f'citation: "{_yaml_escape(citation)}"',
        f'subpart: "{subpart_letter}"',
        f'subpart_title: "{_yaml_escape(subpart_label)}"',
        f'version: "ecfr-{pin_date}"',
        f'source_url: "{_section_url(section_n)}"',
        f'retrieved: "{pin_date}"',
        "---",
        "",
        f"# § {section_n} {heading}".rstrip(),
        "",
    ]
    body = "\n\n".join(content.paragraphs).strip()
    return "\n".join(frontmatter_lines) + body + "\n"


def _yaml_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _write_if_changed(path: Path, body: str) -> WriteResult:
    digest = _sha256(body)
    if path.exists():
        existing = path.read_text()
        if _sha256(existing) == digest:
            return WriteResult(
                section_id=path.stem, filename=path.name, status="unchanged", sha256=digest
            )
        status = "changed"
    else:
        status = "new"
    path.write_text(body)
    return WriteResult(section_id=path.stem, filename=path.name, status=status, sha256=digest)


def _bump_version(any_changed: bool) -> str:
    if not VERSION_FILE.exists():
        VERSION_FILE.write_text("0.1.0\n")
        return "0.1.0"
    current = VERSION_FILE.read_text().strip()
    if not any_changed:
        return current
    parts = current.split(".")
    if len(parts) != 3 or not all(p.isdigit() for p in parts):
        new = "0.2.0"
    else:
        major, minor, patch = (int(p) for p in parts)
        new = f"{major}.{minor + 1}.0"
    VERSION_FILE.write_text(new + "\n")
    return new


def _write_meta(pin_date: str) -> None:
    payload = {
        "pin_date": pin_date,
        "title": 45,
        "part": "46",
        "source": "eCFR via ecfr-mcp",
        "refreshed_at": _date.today().isoformat(),
    }
    META_FILE.write_text(yaml.safe_dump(payload, sort_keys=False))


def _write_refresh_log(
    pin_date: str, version: str, results: list[WriteResult]
) -> None:
    new = [r for r in results if r.status == "new"]
    changed = [r for r in results if r.status == "changed"]
    unchanged = [r for r in results if r.status == "unchanged"]

    lines = [
        f"# Corpus refresh — {_date.today().isoformat()}",
        "",
        f"- Pin date: **{pin_date}**",
        f"- Corpus version: **{version}**",
        f"- New: {len(new)}",
        f"- Changed: {len(changed)}",
        f"- Unchanged: {len(unchanged)}",
        "",
    ]
    if new:
        lines += ["## New", *(f"- `{r.filename}`" for r in new), ""]
    if changed:
        lines += ["## Changed", *(f"- `{r.filename}`" for r in changed), ""]
    REFRESH_LOG.write_text("\n".join(lines))


async def _fetch_all(pin_date: str | None) -> tuple[str, list[WriteResult]]:
    async with open_ecfr_session() as session:
        latest = await get_latest_date(session, title=45)
        actual_pin = pin_date or latest.date
        print(f"  pin date: {actual_pin} (eCFR latest: {latest.date})")

        structure = await get_cfr_structure(session, title=45, part="46", date=actual_pin)
        section_pairs = _enumerate_sections(structure)
        print(f"  enumerated {len(section_pairs)} sections")

        CFR_DIR.mkdir(parents=True, exist_ok=True)
        results: list[WriteResult] = []
        skipped: list[str] = []

        for section_n, subpart in section_pairs:
            if "-" in section_n:
                # Reserved/grouped ranges (e.g. "46.105-46.106") have no fetchable body.
                skipped.append(section_n)
                continue
            content = await get_cfr_content(
                session, title=45, part="46", section=section_n, date=actual_pin
            )
            md = _format_markdown(
                section_n=section_n,
                content=content,
                subpart=subpart,
                pin_date=actual_pin,
            )
            target = CFR_DIR / _section_filename(section_n)
            result = _write_if_changed(target, md)
            results.append(result)
            print(f"  [{result.status:<9}] {section_n}")

        if skipped:
            print(f"  skipped reserved/grouped: {', '.join(skipped)}")

        return actual_pin, results


def _run_validator() -> int:
    """Re-import and run the corpus validator from in-process."""
    sys.path.insert(0, str(REPO_ROOT / "src"))
    # Drop cached corpus loader entries so the validator sees the rewrite.
    from corpus.check_mapping import _cli_validate, clear_cache as cm_clear
    from corpus.loader import clear_cache as loader_clear

    loader_clear()
    cm_clear()
    return _cli_validate()


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", default=None, help="Override pin date (YYYY-MM-DD)")
    args = parser.parse_args(argv)

    print("Refreshing corpus from eCFR MCP …")
    pin_date, results = asyncio.run(_fetch_all(args.date))

    any_changed = any(r.status in {"new", "changed"} for r in results)
    new_version = _bump_version(any_changed)
    _write_meta(pin_date)
    _write_refresh_log(pin_date, new_version, results)

    print()
    print(
        f"Done. Pin date {pin_date}; corpus version {new_version}. "
        f"Wrote {sum(1 for r in results if r.status != 'unchanged')} files; "
        f"{sum(1 for r in results if r.status == 'unchanged')} unchanged."
    )

    print("Running citation validator…")
    rc = _run_validator()
    if rc != 0:
        print("VALIDATOR FAILED — corpus refresh introduced unresolved citations.", file=sys.stderr)
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
