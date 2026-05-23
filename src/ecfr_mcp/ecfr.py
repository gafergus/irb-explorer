"""Typed wrappers for eCFR MCP tools.

Three tools are actively wired (used by `scripts/refresh_corpus.py`):

- ``get_latest_date`` — pin date for the snapshot.
- ``get_cfr_structure`` — TOC walk to enumerate sections in a part.
- ``get_cfr_content`` — fetch authoritative section/part text.

Four additional eCFR-MCP tools (`compare_versions`, `search_cfr`,
`get_version_history`, `get_ancestry`) are intentionally NOT wired into
the runtime. Stubs are provided commented out below; uncomment only with
SME sign-off and a documented use case (per design.md §14, CLAUDE.md).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from mcp import ClientSession

from ecfr_mcp.client import call_tool


@dataclass(slots=True, frozen=True)
class LatestDate:
    title: int
    date: str  # ISO yyyy-mm-dd


@dataclass(slots=True, frozen=True)
class StructureNode:
    """One node in the CFR hierarchy (part, subpart, or section)."""

    type: str  # "part" | "subpart" | "section" | "subject_group"
    identifier: str
    label: str
    children: tuple["StructureNode", ...] = ()


@dataclass(slots=True, frozen=True)
class CFRContent:
    title: int
    part: str
    section: str | None
    heading: str
    paragraphs: tuple[str, ...]

    @property
    def text(self) -> str:
        """Body text joined with double-newlines (markdown-friendly)."""
        return "\n\n".join(self.paragraphs)


def _parse_json_block(payload: Any) -> Any:
    """eCFR-MCP returns JSON-as-text in many tools — parse it tolerantly."""
    if payload is None:
        return None
    if isinstance(payload, str):
        try:
            return json.loads(payload)
        except json.JSONDecodeError:
            return payload
    return payload


def _walk_structure(raw: Any) -> StructureNode:
    """Map eCFR-MCP structure JSON to a StructureNode tree."""
    if isinstance(raw, str):
        raw = _parse_json_block(raw)
    if not isinstance(raw, dict):
        raise ValueError(f"unexpected structure payload: {type(raw)}")

    children = tuple(_walk_structure(c) for c in (raw.get("children") or []))
    return StructureNode(
        type=str(raw.get("type", "")),
        identifier=str(raw.get("identifier", raw.get("id", ""))),
        label=str(raw.get("label", "")),
        children=children,
    )


async def get_latest_date(session: ClientSession, *, title: int = 45) -> LatestDate:
    """Latest available eCFR snapshot date for a title (default 45).

    The eCFR-MCP `get_latest_date` returns a payload like
    ``{"title": 45, "name": "Public Welfare", "up_to_date_as_of":
    "2026-04-28", "latest_amended_on": "2026-03-27", ...}``. We pin to
    ``up_to_date_as_of`` since that's the date subsequent calls accept.
    """
    raw = await call_tool(session, "get_latest_date", {"title_number": title})
    parsed = _parse_json_block(raw)
    if isinstance(parsed, dict):
        date = parsed.get("up_to_date_as_of") or parsed.get("latest_amended_on") or parsed.get("date")
        if not date:
            raise ValueError(f"get_latest_date payload missing date field: {parsed}")
        date = str(date)
    else:
        date = str(parsed).strip().strip('"')
    return LatestDate(title=title, date=date)


async def get_cfr_structure(
    session: ClientSession,
    *,
    title: int = 45,
    part: str = "46",
    date: str | None = None,
) -> StructureNode:
    """Hierarchical TOC for a CFR part. Used by the refresh walker."""
    args: dict[str, Any] = {"title_number": title, "part": part}
    if date:
        args["date"] = date
    raw = await call_tool(session, "get_cfr_structure", args)
    return _walk_structure(_parse_json_block(raw))


async def get_cfr_content(
    session: ClientSession,
    *,
    title: int = 45,
    part: str = "46",
    section: str | None = None,
    date: str | None = None,
) -> CFRContent:
    """Authoritative text of a section or part."""
    args: dict[str, Any] = {"title_number": title, "part": part}
    if section is not None:
        args["section"] = section
    if date:
        args["date"] = date
    raw = await call_tool(session, "get_cfr_content", args)
    parsed = _parse_json_block(raw)
    if isinstance(parsed, dict):
        heading = str(parsed.get("heading") or "")
        paragraphs = tuple(str(p) for p in (parsed.get("paragraphs") or []))
    else:
        heading = ""
        paragraphs = (str(parsed),) if parsed is not None else ()
    return CFRContent(
        title=title, part=part, section=section, heading=heading, paragraphs=paragraphs
    )


# -- Opt-in helpers (NOT wired) ------------------------------------------------
#
# The following wrappers exist for completeness but should remain commented out
# until an SME-approved use case is added. Wiring them silently expands the
# system's behavior without an audit-friendly reason.
#
# async def compare_versions(session, *, title, part, section, date_from, date_to):
#     raw = await call_tool(session, "compare_versions", {...})
#     return _parse_json_block(raw)
#
# async def search_cfr(session, *, query, title=None, part=None):
#     raw = await call_tool(session, "search_cfr", {...})
#     return _parse_json_block(raw)
#
# async def get_version_history(session, *, title, part, section=None):
#     raw = await call_tool(session, "get_version_history", {...})
#     return _parse_json_block(raw)
#
# async def get_ancestry(session, *, title, part, section):
#     raw = await call_tool(session, "get_ancestry", {...})
#     return _parse_json_block(raw)
