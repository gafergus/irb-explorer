"""Schedule of Assessments / Schedule of Activities detection.

Phase 1 ships *detection only* — confirms whether a parsed document contains a
Schedule of Assessments table, with a heading match plus heuristic on table
proximity. Real extraction (per-visit columns, footnoted symbols, merged cells
spanning pages) is a Phase 4-ish concern once the LLM client lands.
"""

from __future__ import annotations

import re

from parsing.docling_parser import ParsedDocument, Table

_HEADING_PATTERNS = [
    re.compile(r"\bschedule\s+of\s+assessment(s)?\b", re.IGNORECASE),
    re.compile(r"\bschedule\s+of\s+activit(y|ies)\b", re.IGNORECASE),
    re.compile(r"\bschedule\s+of\s+events?\b", re.IGNORECASE),
    re.compile(r"\bstudy\s+schedule\b", re.IGNORECASE),
    re.compile(r"\bvisit\s+schedule\b", re.IGNORECASE),
]


def has_schedule_of_assessments(parsed: ParsedDocument) -> bool:
    """Return True if the parsed document appears to contain a SoA table."""
    return find_schedule_of_assessments(parsed) is not None


def find_schedule_of_assessments(parsed: ParsedDocument) -> Table | None:
    """Locate the table most likely to be the Schedule of Assessments.

    Heuristic: take the first table on or after a page whose enclosing section
    heading matches one of the SoA heading patterns. Falls back to a markdown
    keyword scan if no section/page metadata is available.
    """
    matching_pages = {
        s.page for s in parsed.sections if s.page is not None and _matches_heading(s.heading)
    }

    if matching_pages:
        for table in parsed.tables:
            if table.page is None:
                continue
            if any(table.page >= p for p in matching_pages):
                return table

    for table in parsed.tables:
        if table.caption and _matches_heading(table.caption):
            return table
        if table.markdown and _looks_like_visit_schedule(table.markdown):
            return table

    return None


def _matches_heading(text: str) -> bool:
    return any(p.search(text) for p in _HEADING_PATTERNS)


def _looks_like_visit_schedule(markdown: str) -> bool:
    head = markdown[:2000].lower()
    visit_terms = ("visit", "screening", "baseline", "day ", "week ", "follow-up")
    hits = sum(term in head for term in visit_terms)
    return hits >= 3
