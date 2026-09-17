"""Safe response-header helpers for user-supplied filenames."""

from __future__ import annotations

from urllib.parse import quote

from uploads import safe_filename


def attachment_disposition(filename: str) -> str:
    """RFC 6266 attachment value without control characters or path content."""
    safe = safe_filename(filename)
    ascii_fallback = safe.encode("ascii", "ignore").decode() or "download"
    ascii_fallback = ascii_fallback.replace("\\", "_").replace('"', "'")
    return (
        f'attachment; filename="{ascii_fallback}"; '
        f"filename*=UTF-8''{quote(safe, safe='')}"
    )
