"""Turning a parsed document into retrievable chunks.

**The section is the chunk.** An SOP is written in sections with headings;
that is the unit a human would quote, so it is the unit retrieval should
return. Splitting only happens when a section exceeds the size budget, and
merging only when one is too small to stand alone. This degrades to a
generic splitter only when forced, rather than starting there.

``ParsedDocument.sections[]`` already carries heading and page, and the
existing submission pipeline throws that structure away when it flattens to
``full_text_markdown``. The KB path keeps it.

Note on scope: ``submission_text.assemble_submission_text`` has an open TODO
for exactly this problem on the submission side. **Do not change it here.**
Stage 2/3/4 input behaviour must not shift underneath a knowledge-base
feature; that is a separate change with its own eval consequences.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

#: A section longer than this is split at paragraph boundaries. ~500 tokens.
DEFAULT_MAX_CHUNK_CHARS = 2000

#: A section shorter than this is merged into the next one. A heading with two
#: lines under it retrieves badly on its own.
DEFAULT_MIN_CHUNK_CHARS = 200

_PARAGRAPH_BREAK = re.compile(r"\n\s*\n")


@dataclass(frozen=True, slots=True)
class Chunk:
    """One retrievable passage, with the provenance a citation-free block needs."""

    seq: int
    heading: str | None
    page: int | None
    text: str

    @property
    def content_sha256(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()

    @property
    def char_count(self) -> int:
        return len(self.text)


@dataclass(frozen=True, slots=True)
class SourceSection:
    """The subset of ``parsing.docling_parser.Section`` chunking needs.

    A local shape rather than the parser's, so this module has no import
    dependency on the parsing backend and can be tested without it.
    """

    heading: str
    text: str
    page: int | None = None


def _split_oversize(text: str, max_chars: int) -> list[str]:
    """Split at paragraph boundaries, never mid-sentence if avoidable."""
    paragraphs = [p.strip() for p in _PARAGRAPH_BREAK.split(text) if p.strip()]
    if not paragraphs:
        return []

    out: list[str] = []
    current = ""
    for para in paragraphs:
        candidate = f"{current}\n\n{para}" if current else para
        if len(candidate) <= max_chars:
            current = candidate
            continue
        if current:
            out.append(current)
        # A single paragraph over budget still has to be broken somewhere;
        # a hard slice is the honest last resort.
        while len(para) > max_chars:
            out.append(para[:max_chars])
            para = para[max_chars:]
        current = para
    if current:
        out.append(current)
    return out


def chunk_sections(
    sections: list[SourceSection],
    *,
    max_chunk_chars: int = DEFAULT_MAX_CHUNK_CHARS,
    min_chunk_chars: int = DEFAULT_MIN_CHUNK_CHARS,
) -> list[Chunk]:
    """One chunk per section, split when too long and merged when too short.

    The heading is prefixed into the chunk text as well as stored separately:
    it is real context for the embedding ("Expedited review — continuing
    review" means something the body alone may not), and it is what the
    injected prompt block shows the model.
    """
    merged: list[SourceSection] = []
    pending: SourceSection | None = None

    for section in sections:
        body = (section.text or "").strip()
        if not body:
            continue
        if pending is not None:
            body = f"{pending.text}\n\n{body}"
            section = SourceSection(
                heading=pending.heading or section.heading,
                text=body,
                page=pending.page if pending.page is not None else section.page,
            )
            pending = None
        else:
            section = SourceSection(
                heading=section.heading, text=body, page=section.page
            )

        if len(section.text) < min_chunk_chars:
            pending = section
            continue
        merged.append(section)

    # A trailing too-small section has nothing to merge into; keep it rather
    # than silently dropping content.
    if pending is not None:
        merged.append(pending)

    chunks: list[Chunk] = []
    seq = 0
    for section in merged:
        heading = (section.heading or "").strip() or None
        pieces = (
            [section.text]
            if len(section.text) <= max_chunk_chars
            else _split_oversize(section.text, max_chunk_chars)
        )
        for piece in pieces:
            body = piece.strip()
            if not body:
                continue
            text = f"{heading}\n\n{body}" if heading else body
            chunks.append(
                Chunk(seq=seq, heading=heading, page=section.page, text=text)
            )
            seq += 1
    return chunks


__all__ = [
    "DEFAULT_MAX_CHUNK_CHARS",
    "DEFAULT_MIN_CHUNK_CHARS",
    "Chunk",
    "SourceSection",
    "chunk_sections",
]
