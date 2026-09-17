"""Content-addressed brand asset storage. Mirrors STORAGE_DIR/llm/ pattern."""
from __future__ import annotations

import hashlib
import mimetypes
from pathlib import Path
from urllib.parse import urljoin
from xml.etree import ElementTree

import httpx

from config import get_settings
from db.models import BrandAsset
from outbound_urls import UnsafeOutboundURLError, validate_public_http_url

_ALLOWED_IMAGE_TYPES = {
    "image/avif",
    "image/gif",
    "image/jpeg",
    "image/png",
    "image/svg+xml",
    "image/vnd.microsoft.icon",
    "image/webp",
    "image/x-icon",
}
_REDIRECT_CODES = {301, 302, 303, 307, 308}
_MAX_REDIRECTS = 5
_DANGEROUS_SVG_ELEMENTS = {
    "script",
    "foreignobject",
    "iframe",
    "object",
    "embed",
}


def _brand_blob_dir() -> Path:
    base = get_settings().storage_dir / "brand"
    base.mkdir(parents=True, exist_ok=True)
    return base


def _sanitize_svg(body: bytes) -> bytes | None:
    """Return a passive SVG, or reject active/external content.

    Brand assets are served from the application's own origin.  Keeping a
    remote SVG verbatim would therefore turn a logo upload into stored XSS.
    The deliberately small policy permits shapes and local fragment links but
    rejects scripts, event handlers, external references and CSS URL loading.
    """
    lowered = body.lower()
    if b"<!doctype" in lowered or b"<!entity" in lowered:
        return None
    try:
        root = ElementTree.fromstring(body)
    except ElementTree.ParseError:
        return None
    if root.tag.rsplit("}", 1)[-1].lower() != "svg":
        return None
    for element in root.iter():
        local_tag = element.tag.rsplit("}", 1)[-1].lower()
        if local_tag in _DANGEROUS_SVG_ELEMENTS:
            return None
        if local_tag == "style":
            css = (element.text or "").lower()
            if "url(" in css or "@import" in css or "expression(" in css:
                return None
        for attribute, value in element.attrib.items():
            local_attr = attribute.rsplit("}", 1)[-1].lower()
            value_lower = value.strip().lower()
            if local_attr.startswith("on") or local_attr == "base":
                return None
            if local_attr in {"href", "src"} and value_lower and not value_lower.startswith("#"):
                return None
            if local_attr == "style" and any(
                marker in value_lower for marker in ("url(", "@import", "expression(")
            ):
                return None
    return ElementTree.tostring(root, encoding="utf-8", xml_declaration=True)


def _fetch_asset(url: str, *, max_bytes: int) -> tuple[bytes, str, str] | None:
    current = url
    try:
        with httpx.Client(follow_redirects=False, timeout=10.0, trust_env=False) as client:
            for _ in range(_MAX_REDIRECTS + 1):
                current = validate_public_http_url(current)
                with client.stream("GET", current) as response:
                    if response.status_code in _REDIRECT_CODES:
                        location = response.headers.get("location")
                        if not location:
                            return None
                        current = urljoin(current, location)
                        continue
                    response.raise_for_status()
                    declared = response.headers.get("content-length")
                    if declared and int(declared) > max_bytes:
                        return None
                    mime = response.headers.get("content-type", "").split(";", 1)[0].lower()
                    mime = mime or mimetypes.guess_type(current)[0] or ""
                    if mime not in _ALLOWED_IMAGE_TYPES:
                        return None
                    chunks: list[bytes] = []
                    size = 0
                    for chunk in response.iter_bytes():
                        size += len(chunk)
                        if size > max_bytes:
                            return None
                        chunks.append(chunk)
                    body = b"".join(chunks)
                    if mime == "image/svg+xml":
                        body = _sanitize_svg(body)
                        if body is None:
                            return None
                    return body, mime, current
    except (httpx.HTTPError, UnsafeOutboundURLError, ValueError):
        return None
    return None


def fetch_and_store_asset(
    session, *, version_id: int, url: str, kind: str, max_bytes: int = 2_000_000
) -> BrandAsset | None:
    """Fetch a remote asset, persist to {STORAGE_DIR}/brand/{sha256}.{ext},
    write a BrandAsset row. Returns None if the fetch fails or exceeds max_bytes."""
    fetched = _fetch_asset(url, max_bytes=max_bytes)
    if fetched is None:
        return None
    body, mime, final_url = fetched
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
        metadata_json={"source_url": url, "final_url": final_url},
    )
    session.add(asset)
    session.flush()
    return asset
