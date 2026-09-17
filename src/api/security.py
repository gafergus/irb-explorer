"""Transport-level browser protections shared by API and SPA responses."""

from __future__ import annotations

import json
from urllib.parse import urlsplit

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from auth.local import SESSION_COOKIE_NAME

_UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

CONTENT_SECURITY_POLICY = "; ".join(
    (
        "default-src 'self'",
        "base-uri 'none'",
        "object-src 'none'",
        "frame-ancestors 'none'",
        "form-action 'self'",
        "script-src 'self'",
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
        "font-src 'self' data: https://fonts.gstatic.com",
        "img-src 'self' data: blob: https:",
        "media-src 'self' blob:",
        "connect-src 'self'",
        "worker-src 'self' blob:",
    )
)


def _headers(scope: Scope) -> dict[bytes, bytes]:
    return {name.lower(): value for name, value in scope.get("headers", ())}


def _cookie_present(headers: dict[bytes, bytes], name: str) -> bool:
    cookie = headers.get(b"cookie", b"").decode("latin-1", "ignore")
    return any(part.strip().partition("=")[0] == name for part in cookie.split(";"))


def _origin_matches_host(scope: Scope, headers: dict[bytes, bytes]) -> bool:
    origin = headers.get(b"origin")
    if not origin:
        # Browser form/fetch POSTs send Origin. Non-browser clients and some
        # same-origin navigation paths do not, so absence is not authentication.
        return headers.get(b"sec-fetch-site", b"").lower() not in {
            b"cross-site",
            b"same-site",
        }
    try:
        parsed = urlsplit(origin.decode("ascii"))
    except (UnicodeDecodeError, ValueError):
        return False
    host = headers.get(b"host", b"").decode("ascii", "ignore").lower()
    return (
        parsed.scheme in {"http", "https"}
        and parsed.scheme == scope.get("scheme")
        and parsed.netloc.lower() == host
    )


async def _forbid_cross_origin(send: Send) -> None:
    body = json.dumps({"detail": "cross-origin cookie-authenticated request refused"}).encode()
    await send(
        {
            "type": "http.response.start",
            "status": 403,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


class SecurityMiddleware:
    """Block cross-origin session writes and attach browser security headers."""

    def __init__(self, app: ASGIApp, *, hsts: bool = False) -> None:
        self.app = app
        self.hsts = hsts

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = _headers(scope)
        if (
            scope.get("method", "GET").upper() in _UNSAFE_METHODS
            and _cookie_present(headers, SESSION_COOKIE_NAME)
            and not _origin_matches_host(scope, headers)
        ):
            await _forbid_cross_origin(send)
            return

        async def secured_send(message: Message) -> None:
            if message.get("type") == "http.response.start":
                response_headers = list(message.get("headers", ()))
                existing = {name.lower() for name, _ in response_headers}

                def add(name: bytes, value: str) -> None:
                    if name not in existing:
                        response_headers.append((name, value.encode("ascii")))

                add(b"content-security-policy", CONTENT_SECURITY_POLICY)
                add(b"x-content-type-options", "nosniff")
                add(b"x-frame-options", "DENY")
                add(b"referrer-policy", "no-referrer")
                add(
                    b"permissions-policy",
                    "camera=(), geolocation=(), microphone=(self), payment=(), usb=()",
                )
                if self.hsts:
                    add(b"strict-transport-security", "max-age=31536000; includeSubDomains")
                if scope.get("path", "").startswith("/api/"):
                    add(b"cache-control", "no-store")
                message["headers"] = response_headers
            await send(message)

        await self.app(scope, receive, secured_send)
