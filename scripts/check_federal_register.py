#!/usr/bin/env python3
"""Comparison-only check: has the Federal Register published anything citing
45 CFR 46, 21 CFR 50, or 21 CFR 56 since the corpus was pinned?

Companion to `verify_corpus_current.py` (eCFR = "what the regulation says";
Federal Register = "what is changing"). Per design.md §14, this is
**informational, never failing** — it reports; it never writes to
`corpus/`, and it always exits 0. 21 CFR / OHRP guidance are not in the
pinned corpus, so hits there are advisory-only.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from federal_register_mcp.client import open_federal_register_session  # noqa: E402
from federal_register_mcp.federal_register import search_watched_terms  # noqa: E402

META_FILE = REPO_ROOT / "corpus" / "cfr_45_46" / "_meta.yaml"


async def _check(pub_date_gte: str | None) -> dict:
    async with open_federal_register_session() as session:
        return await search_watched_terms(session, pub_date_gte=pub_date_gte)


def main() -> int:
    pinned = None
    if META_FILE.exists():
        meta = yaml.safe_load(META_FILE.read_text()) or {}
        pinned = meta.get("pin_date")

    if pinned:
        print(f"watching for Federal Register activity since: {pinned}")
    else:
        print(
            "corpus/cfr_45_46/_meta.yaml missing or has no pin_date — "
            "searching without a date floor.",
            file=sys.stderr,
        )

    try:
        results = asyncio.run(_check(pinned))
    except Exception as exc:  # noqa: BLE001 — informational check, never fails CI
        print(f"federal-register-mcp check skipped: {exc}", file=sys.stderr)
        return 0

    any_hits = False
    for term, docs in results.items():
        if not docs:
            print(f"{term}: no proposed/final rules since {pinned or 'unbounded'}")
            continue
        any_hits = True
        print(f"{term}: {len(docs)} document(s) —")
        for doc in docs:
            print(f"  [{doc.document_type}] {doc.publication_date}  {doc.title}")
            print(f"    {doc.html_url}")

    if any_hits:
        print(
            "\nadvisory only: review manually. 21 CFR is not in the pinned "
            "corpus, so there is nothing to diff against."
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
