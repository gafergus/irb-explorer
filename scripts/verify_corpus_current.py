#!/usr/bin/env python3
"""Drift check: compare the locally pinned corpus date against the latest
eCFR snapshot.

Per design.md §14, drift is **informational, never failing.** The system
runs normally on drifted-but-still-valid corpus until a maintainer runs
`make refresh-corpus`. This script always exits 0; it just reports.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from ecfr_mcp.client import open_ecfr_session  # noqa: E402
from ecfr_mcp.ecfr import get_latest_date  # noqa: E402

META_FILE = REPO_ROOT / "corpus" / "cfr_45_46" / "_meta.yaml"


async def _check() -> str:
    async with open_ecfr_session() as session:
        latest = await get_latest_date(session, title=45)
        return latest.date


def main() -> int:
    if not META_FILE.exists():
        print(
            f"corpus/cfr_45_46/_meta.yaml missing — run `make refresh-corpus` first.",
            file=sys.stderr,
        )
        return 0  # informational: don't fail CI

    meta = yaml.safe_load(META_FILE.read_text()) or {}
    pinned = meta.get("pin_date")
    if not pinned:
        print("_meta.yaml has no pin_date", file=sys.stderr)
        return 0

    latest = asyncio.run(_check())
    print(f"pinned: {pinned}")
    print(f"latest: {latest}")
    if pinned == latest:
        print("drift:  none")
    else:
        print(f"drift:  {pinned} -> {latest} (consider running `make refresh-corpus`)")

    print("\n--- Federal Register (comparison only; informational) ---")
    try:
        from check_federal_register import main as _check_federal_register

        _check_federal_register()
    except Exception as exc:  # noqa: BLE001 — informational, never fails this check
        print(f"Federal Register check skipped: {exc}", file=sys.stderr)

    return 0


if __name__ == "__main__":
    sys.exit(main())
