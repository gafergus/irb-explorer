from __future__ import annotations

import gzip
import socket
import zipfile

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from api.admin import kb as kb_api
from api.security import SecurityMiddleware
from archives import ArchiveError, ArchiveLimits, extract
from branding.assets import _sanitize_svg
from outbound_urls import UnsafeOutboundURLError, validate_public_http_url
from uploads import safe_filename


def _answers(*addresses: str) -> list[tuple]:
    return [
        (socket.AF_INET6 if ":" in address else socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 443))
        for address in addresses
    ]


def test_outbound_url_rejects_any_private_dns_answer() -> None:
    def resolver(*args, **kwargs):
        return _answers("93.184.216.34", "127.0.0.1")

    with pytest.raises(UnsafeOutboundURLError, match="non-public"):
        validate_public_http_url("https://example.org/logo.png", resolver=resolver)


def test_outbound_url_accepts_public_https_and_strips_fragment() -> None:
    def resolver(*args, **kwargs):
        return _answers("93.184.216.34")

    assert (
        validate_public_http_url(
            "https://example.org/logo.png?size=2#ignored", resolver=resolver
        )
        == "https://example.org/logo.png?size=2"
    )


@pytest.mark.parametrize(
    "value",
    [
        "http://127.0.0.1/admin",
        "http://[::1]/admin",
        "file:///etc/passwd",
        "https://user:password@example.org/",
    ],
)
def test_outbound_url_rejects_local_or_non_http_targets(value: str) -> None:
    with pytest.raises(UnsafeOutboundURLError):
        validate_public_http_url(value)


def test_svg_sanitizer_rejects_script_and_external_references() -> None:
    assert _sanitize_svg(b'<svg xmlns="http://www.w3.org/2000/svg"><script/></svg>') is None
    assert (
        _sanitize_svg(
            b'<svg xmlns="http://www.w3.org/2000/svg"><image href="https://evil.invalid/x"/></svg>'
        )
        is None
    )
    assert _sanitize_svg(b'<svg xmlns="http://www.w3.org/2000/svg"><path d="M0 0"/></svg>')


def test_zip_expansion_ratio_is_bounded_before_extraction(tmp_path) -> None:
    archive = tmp_path / "bomb.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("large.txt", b"A" * 100_000)

    destination = tmp_path / "out"
    destination.mkdir()
    with pytest.raises(ArchiveError, match="ratio"):
        extract(
            archive,
            destination,
            limits=ArchiveLimits(
                max_members=10,
                max_uncompressed_bytes=200_000,
                max_compression_ratio=2,
            ),
        )
    assert list(destination.iterdir()) == []


def test_gzip_bundle_expansion_is_bounded(monkeypatch) -> None:
    monkeypatch.setattr(kb_api, "MAX_KB_BUNDLE_EXPANDED_BYTES", 128)
    with pytest.raises(HTTPException) as excinfo:
        kb_api._expand_bundle(gzip.compress(b"A" * 10_000))
    assert excinfo.value.status_code == 413


def test_user_filename_cannot_be_a_path_or_header_injection() -> None:
    assert safe_filename('../../secret\r\nX-Evil: yes.pdf') == "secretX-Evil: yes.pdf"
    assert safe_filename(r"C:\Users\name\policy.docx") == "policy.docx"


def test_security_headers_and_cross_origin_cookie_write_protection() -> None:
    app = FastAPI()
    app.add_middleware(SecurityMiddleware)

    @app.get("/api/read")
    def read() -> dict:
        return {"ok": True}

    @app.post("/api/write")
    def write() -> dict:
        return {"ok": True}

    client = TestClient(app)
    response = client.get("/api/read")
    assert response.headers["content-security-policy"].startswith("default-src")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "no-store"

    client.cookies.set("irb_session", "present")
    refused = client.post(
        "/api/write",
        headers={"Origin": "https://evil.example", "Sec-Fetch-Site": "cross-site"},
    )
    assert refused.status_code == 403


def test_the_theme_script_is_not_inline() -> None:
    """The Content-Security-Policy is `script-src 'self'` with no nonce, so an
    inline script in index.html is blocked by the browser -- silently, since
    the theme boot is wrapped in try/except -- and every route flashes the
    wrong theme on first paint. Security review 2026-09-16. The script lives
    in `frontend/public/theme-boot.js` and is referenced by src."""
    from pathlib import Path

    html = (Path(__file__).resolve().parents[1] / "frontend" / "index.html").read_text()
    head = html.split("</head>", 1)[0]
    assert "<script>" not in head and "<script\n" not in head, (
        "an inline <script> in <head> is blocked by the CSP"
    )
    assert 'src="/theme-boot.js"' in head
    assert (Path(__file__).resolve().parents[1] / "frontend" / "public" / "theme-boot.js").exists()


def test_the_container_trusts_the_proxys_forwarded_scheme() -> None:
    """Caddy terminates TLS. uvicorn only honours X-Forwarded-Proto from
    addresses in FORWARDED_ALLOW_IPS (default loopback), and the CSRF check
    compares the browser's Origin scheme with the one uvicorn believes it is
    serving. Without this, every cookie-authenticated write behind Caddy is a
    403. Security review 2026-09-16."""
    from pathlib import Path

    compose = (Path(__file__).resolve().parents[1] / "docker-compose.yml").read_text()
    app_block = compose.split("  app:", 1)[1].split("\n  db:", 1)[0] if "\n  db:" in compose else compose.split("  app:", 1)[1]
    assert "FORWARDED_ALLOW_IPS" in app_block
