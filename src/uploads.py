"""Small, shared guards for files supplied by an HTTP client."""

from __future__ import annotations

import re
from pathlib import Path
from typing import BinaryIO

_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


class UploadRejectedError(ValueError):
    """The client-supplied file is not safe to accept."""


def _truncate_utf8(value: str, max_bytes: int) -> str:
    encoded = value.encode("utf-8")
    if len(encoded) <= max_bytes:
        return value
    return encoded[:max_bytes].decode("utf-8", "ignore")


def safe_filename(value: str | None, *, fallback: str = "document") -> str:
    """Return a display/storage leaf, never a path or response-header payload."""
    raw = (value or "").replace("\\", "/")
    leaf = raw.rsplit("/", 1)[-1].strip()
    leaf = _CONTROL_CHARS.sub("", leaf).replace('"', "'")
    if leaf in {"", ".", ".."}:
        leaf = fallback
    # Filesystems commonly cap one component at 255 bytes. Keeping the suffix
    # helps the parser choose a backend after a long browser-supplied name.
    if len(leaf.encode("utf-8")) > 240:
        suffix = _truncate_utf8(Path(leaf).suffix, 40)
        stem_budget = max(1, 240 - len(suffix.encode("utf-8")))
        leaf = f"{_truncate_utf8(Path(leaf).stem, stem_budget)}{suffix}"
    return leaf


def read_capped(source: BinaryIO, limit: int, *, label: str = "upload") -> bytes:
    """Read at most ``limit`` bytes, rejecting before an unbounded allocation."""
    chunks: list[bytes] = []
    total = 0
    while chunk := source.read(min(1 << 20, limit - total + 1)):
        total += len(chunk)
        if total > limit:
            raise UploadRejectedError(f"{label} is larger than {limit} bytes")
        chunks.append(chunk)
    return b"".join(chunks)


def copy_capped(
    source: BinaryIO, destination: BinaryIO, limit: int, *, label: str = "upload"
) -> int:
    """Stream to disk with a hard byte ceiling. Returns bytes copied."""
    total = 0
    while chunk := source.read(1 << 20):
        total += len(chunk)
        if total > limit:
            raise UploadRejectedError(f"{label} is larger than {limit} bytes")
        destination.write(chunk)
    return total
