"""In-app documentation viewer API.

Serves a **whitelist** of usage-facing markdown docs (never arbitrary paths,
and deliberately not the dev-internal CLAUDE.md). Read from ``resource_root()``
so it works unpackaged and inside the frozen desktop bundle.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from resources import resource_root

router = APIRouter(prefix="/api/docs", tags=["docs"])

# slug → (title, repo-relative filename). Order defines the sidebar order.
_DOCS: list[tuple[str, str, str]] = [
    ("overview", "Overview & Usage", "README.md"),
    ("walkthrough", "Walkthrough & Demo", "DEMO.md"),
    ("sme-review", "SME Review Packet", "SME_REVIEW.md"),
    ("roadmap", "Roadmap", "SME_ROADMAP.md"),
    ("asks", "Open Questions (SME Asks)", "SME_ASKS.md"),
    ("architecture", "Architecture (design.md)", "design.md"),
]
_BY_SLUG = {slug: (title, fname) for slug, title, fname in _DOCS}


class DocSummary(BaseModel):
    slug: str
    title: str


class DocContent(BaseModel):
    slug: str
    title: str
    markdown: str


@router.get("", response_model=list[DocSummary])
def list_docs() -> list[DocSummary]:
    out: list[DocSummary] = []
    for slug, title, fname in _DOCS:
        if (resource_root() / fname).exists():
            out.append(DocSummary(slug=slug, title=title))
    return out


@router.get("/{slug}", response_model=DocContent)
def get_doc(slug: str) -> DocContent:
    entry = _BY_SLUG.get(slug)
    if entry is None:
        raise HTTPException(status_code=404, detail="unknown doc")
    title, fname = entry
    path = resource_root() / fname
    if not path.exists():
        raise HTTPException(status_code=404, detail="doc not found")
    return DocContent(slug=slug, title=title, markdown=path.read_text(encoding="utf-8"))
