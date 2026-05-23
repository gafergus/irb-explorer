"""Vision fallback for parsing regions Docling reports as low confidence.

Phase 1: stubbed. Implementation lands in Phase 4 once the LLM client and
ParsedDocument.region_confidence routing are exercised end to end.
"""

from __future__ import annotations

from pathlib import Path

from parsing.docling_parser import ParsedDocument


def reparse_low_confidence_regions(
    parsed: ParsedDocument,
    source_path: Path,
    *,
    confidence_threshold: float = 0.6,
) -> ParsedDocument:
    """Re-parse low-confidence regions of a Docling output via a vision-capable LLM.

    Stub. See design.md §5.2 for the routing approach (per-region, not per-doc).
    """
    raise NotImplementedError(
        "vision fallback is wired in Phase 4 once src/llm/client.py is available"
    )
