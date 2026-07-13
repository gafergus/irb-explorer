"""Typed wrapper for the one federal-register-mcp tool this codebase uses.

`search_documents` is the only tool wired — used by
`scripts/check_federal_register.py` to watch for proposed/final rules citing
45 CFR 46, 21 CFR 50, or 21 CFR 56 published since the corpus's pin date.
This is a **comparison-only** signal (design.md §13/§14, CLAUDE.md): it
reports; it never writes to `corpus/`, and it is never exposed as an LLM
tool. 21 CFR / OHRP guidance are not in the pinned corpus, so hits there are
advisory-only ("something changed") with nothing to diff against.

federal-register-mcp's other 7 tools (get_document, get_documents_batch,
get_facet_counts, get_public_inspection, list_agencies,
open_comment_periods, far_case_history) are intentionally NOT wired — same
posture as the unwired eCFR-MCP tools in src/ecfr_mcp/ecfr.py. Wire only
with a documented use case.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from mcp import ClientSession

from federal_register_mcp.client import call_tool

# The 45 CFR 46 corpus's companion citations. 45 CFR 46 is what's pinned
# locally; 21 CFR 50/56 (FDA human-subjects rules) are watched but not
# pinned — see the module docstring.
WATCHED_TERMS: tuple[str, ...] = ("45 CFR 46", "21 CFR 50", "21 CFR 56")


@dataclass(slots=True, frozen=True)
class RegisterDocument:
    document_number: str
    title: str
    document_type: str  # "PRORULE" | "RULE" | "NOTICE" | "PRESDOCU"
    publication_date: str
    html_url: str


def _parse_json_block(payload: Any) -> Any:
    if payload is None:
        return None
    if isinstance(payload, str):
        try:
            return json.loads(payload)
        except json.JSONDecodeError:
            return payload
    return payload


async def search_documents(
    session: ClientSession,
    *,
    term: str,
    pub_date_gte: str | None = None,
    doc_types: tuple[str, ...] = ("PRORULE", "RULE"),
    per_page: int = 20,
) -> list[RegisterDocument]:
    """Full-text search for Federal Register documents mentioning `term`."""
    args: dict[str, Any] = {
        "term": term,
        "doc_types": list(doc_types),
        "per_page": per_page,
        "order": "newest",
    }
    if pub_date_gte:
        args["pub_date_gte"] = pub_date_gte
    raw = await call_tool(session, "search_documents", args)
    parsed = _parse_json_block(raw)
    results = (parsed or {}).get("results", []) if isinstance(parsed, dict) else []
    return [
        RegisterDocument(
            document_number=str(r.get("document_number", "")),
            title=str(r.get("title", "")),
            document_type=str(r.get("type", "")),
            publication_date=str(r.get("publication_date", "")),
            html_url=str(r.get("html_url", "")),
        )
        for r in results
    ]


async def search_watched_terms(
    session: ClientSession, *, pub_date_gte: str | None = None
) -> dict[str, list[RegisterDocument]]:
    """Search all of WATCHED_TERMS, returning results keyed by term."""
    return {
        term: await search_documents(session, term=term, pub_date_gte=pub_date_gte)
        for term in WATCHED_TERMS
    }
