#!/usr/bin/env python3
"""Smoke-test the eCFR MCP server.

Verifies the server is reachable, returns a usable pin date, and serves
content for one well-known section. Useful when preparing a corpus
refresh PR. Not a per-CI gate.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from ecfr_mcp.client import open_ecfr_session  # noqa: E402
from ecfr_mcp.ecfr import get_cfr_content, get_latest_date  # noqa: E402


async def _smoke() -> int:
    async with open_ecfr_session() as session:
        latest = await get_latest_date(session, title=45)
        if not latest.date:
            print("FAIL: get_latest_date returned no date", file=sys.stderr)
            return 1
        content = await get_cfr_content(
            session, title=45, part="46", section="46.111", date=latest.date
        )
        if not content.heading or not content.paragraphs:
            print(
                f"FAIL: 46.111 fetch returned heading={content.heading!r} "
                f"paragraphs={len(content.paragraphs)}",
                file=sys.stderr,
            )
            return 1
        print(
            f"OK — pin={latest.date}, 46.111 heading {content.heading!r}, "
            f"{len(content.paragraphs)} paragraphs."
        )
        return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(_smoke()))
