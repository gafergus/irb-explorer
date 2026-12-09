"""In-app documentation viewer API.

Serves a **whitelist** of usage-facing markdown docs (never arbitrary paths,
and deliberately not the dev-internal CLAUDE.md). Read from ``resource_root()``
so it works unpackaged and inside the frozen desktop bundle.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from auth.dependency import get_current_user
from resources import resource_root

router = APIRouter(
    prefix="/api/docs", tags=["docs"], dependencies=[Depends(get_current_user)]
)

# slug → (title, repo-relative filename). Order defines the sidebar order.
#
# The three SME documents (review packet, roadmap, open asks) were removed on
# 2026-08-15: the subject-matter review cycle closed with the final answer
# packet, so a list of open questions and a plan for getting them answered no
# longer describe anything. What the answers changed is recorded where the
# change lives — in the prompts, the routing, the citation registry, and
# design.md.
#
# `list_docs` skips any entry whose file is absent, so a stale slug here is
# harmless; they are removed anyway, because a sidebar that quietly omits
# things is harder to reason about than one that lists what exists.
#
# DEMO.md and design.md were removed on 2026-12-09. Both carry SME material,
# are kept locally only (gitignored), and must not ship in the bundle.
_DOCS: list[tuple[str, str, str]] = [
    ("overview", "Overview & Usage", "README.md"),
    ("dictation", "Turning on dictation", "DICTATION.md"),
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
