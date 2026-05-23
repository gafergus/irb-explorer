#!/usr/bin/env python3
"""Download fixture binaries listed in each fixture directory's README and verify
SHA-256 checksums against CHECKSUMS.txt. Idempotent: skips downloads when the
local file already matches the recorded checksum.

Run as `make fixtures` or directly: `python scripts/fetch_fixtures.py`.
"""

from __future__ import annotations

import hashlib
import sys
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURES = REPO_ROOT / "tests" / "fixtures"

# (relative_dir, filename, url) — single source of truth for downloads.
TARGETS: list[tuple[str, str, str]] = [
    (
        "protocols",
        "NCT04650555_BIO300.pdf",
        "https://cdn.clinicaltrials.gov/large-docs/55/NCT04650555/Prot_SAP_000.pdf",
    ),
    (
        "protocols",
        "NCT04965181_iQuitMindfully.pdf",
        "https://cdn.clinicaltrials.gov/large-docs/81/NCT04965181/Prot_SAP_000.pdf",
    ),
    (
        "protocols",
        "NCT02561156_TAK653.pdf",
        "https://cdn.clinicaltrials.gov/large-docs/56/NCT02561156/Prot_000.pdf",
    ),
    (
        "applications",
        "irb-mentor-sample-application.pdf",
        "https://www.sjsu.edu/research/docs/irb-mentor-sample-application.pdf",
    ),
    (
        "applications",
        "irb-mentor-blank-application.pdf",
        "https://www.sjsu.edu/research/docs/irb-mentor-blank-application.pdf",
    ),
]


def load_checksums(directory: Path) -> dict[str, str]:
    checksums_file = directory / "CHECKSUMS.txt"
    if not checksums_file.exists():
        return {}
    out: dict[str, str] = {}
    for line in checksums_file.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(maxsplit=1)
        if len(parts) != 2:
            continue
        digest, name = parts[0], parts[1].lstrip("*").strip()
        out[name] = digest
    return out


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch(url: str, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    print(f"  downloading {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "irb_explorer-fixtures/0.1"})
    with urllib.request.urlopen(req) as resp, target.open("wb") as out:
        while chunk := resp.read(1 << 16):
            out.write(chunk)


def main() -> int:
    failures: list[str] = []

    for rel, filename, url in TARGETS:
        directory = FIXTURES / rel
        target = directory / filename
        expected = load_checksums(directory).get(filename)

        if target.exists() and expected and sha256(target) == expected:
            print(f"[ok]   {rel}/{filename}")
            continue

        if target.exists():
            print(f"[stale] {rel}/{filename} — re-downloading")
        else:
            print(f"[miss]  {rel}/{filename}")

        try:
            fetch(url, target)
        except Exception as exc:
            failures.append(f"{rel}/{filename}: {exc}")
            continue

        actual = sha256(target)
        if expected and actual != expected:
            failures.append(
                f"{rel}/{filename}: checksum mismatch (expected {expected[:12]}…, got {actual[:12]}…)"
            )
            continue

        if not expected:
            print(f"[warn] {rel}/{filename}: no recorded checksum (got {actual[:12]}…)")
        else:
            print(f"[ok]   {rel}/{filename}")

    if failures:
        print("\nFAILED:", file=sys.stderr)
        for f in failures:
            print(f"  - {f}", file=sys.stderr)
        return 1

    print("\nAll fixtures present and verified.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
