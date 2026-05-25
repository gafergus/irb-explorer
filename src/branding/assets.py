"""Content-addressed brand asset storage. Mirrors STORAGE_DIR/llm/ pattern."""
from __future__ import annotations

import hashlib
import mimetypes
from pathlib import Path

import httpx

from config import get_settings
from db.models import BrandAsset


def _brand_blob_dir() -> Path:
    base = get_settings().storage_dir / "brand"
    base.mkdir(parents=True, exist_ok=True)
    return base


def fetch_and_store_asset(
    session, *, version_id: int, url: str, kind: str, max_bytes: int = 2_000_000
) -> BrandAsset | None:
    """Fetch a remote asset, persist to {STORAGE_DIR}/brand/{sha256}.{ext},
    write a BrandAsset row. Returns None if the fetch fails or exceeds max_bytes."""
    try:
        r = httpx.get(url, timeout=10.0, follow_redirects=True)
        r.raise_for_status()
    except (httpx.HTTPError, ValueError):
        return None
    body = r.content
    if len(body) > max_bytes:
        return None
    mime = r.headers.get("content-type", "").split(";")[0] or mimetypes.guess_type(url)[0] or "application/octet-stream"
    sha = hashlib.sha256(body).hexdigest()
    ext = mimetypes.guess_extension(mime) or ""
    target = _brand_blob_dir() / f"{sha}{ext}"
    if not target.exists():
        target.write_bytes(body)
    asset = BrandAsset(
        version_id=version_id,
        kind=kind,
        sha256=sha,
        mime_type=mime,
        byte_size=len(body),
        metadata_json={"source_url": url},
    )
    session.add(asset)
    session.flush()
    return asset
