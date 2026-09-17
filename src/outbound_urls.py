"""Validation for user-influenced outbound HTTP requests.

Brand extraction renders an administrator-supplied site and then downloads URLs
found in its HTML. Without a network boundary, either step is an SSRF primitive
against localhost, cloud metadata services and private hospital infrastructure.
"""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Callable
from urllib.parse import urlsplit, urlunsplit


class UnsafeOutboundURLError(ValueError):
    """A URL is not safe for an internet-only fetch."""


Resolver = Callable[..., list[tuple]]


def validate_public_http_url(url: str, *, resolver: Resolver = socket.getaddrinfo) -> str:
    """Validate an HTTP(S) URL and require every resolved address to be global.

    All answers are checked, not merely the first: an attacker-controlled DNS
    name can otherwise put a harmless public address first and a private target
    second. Call this again after every redirect and for every browser request.
    """
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError as exc:
        raise UnsafeOutboundURLError("invalid outbound URL") from exc
    if parsed.scheme.lower() not in {"http", "https"}:
        raise UnsafeOutboundURLError("only http and https URLs are allowed")
    if not parsed.hostname:
        raise UnsafeOutboundURLError("outbound URL must include a hostname")
    if parsed.username is not None or parsed.password is not None:
        raise UnsafeOutboundURLError("credentials are not allowed in outbound URLs")
    host = parsed.hostname.rstrip(".").lower()
    if host == "localhost" or host.endswith(".localhost"):
        raise UnsafeOutboundURLError("local addresses are not allowed")

    service_port = port or (443 if parsed.scheme.lower() == "https" else 80)
    try:
        answers = resolver(host, service_port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise UnsafeOutboundURLError(f"hostname could not be resolved: {host}") from exc
    if not answers:
        raise UnsafeOutboundURLError(f"hostname could not be resolved: {host}")
    for answer in answers:
        address = answer[4][0].split("%", 1)[0]
        try:
            ip = ipaddress.ip_address(address)
        except ValueError as exc:
            raise UnsafeOutboundURLError("resolver returned an invalid address") from exc
        if not ip.is_global:
            raise UnsafeOutboundURLError(
                f"outbound URL resolves to a non-public address ({ip.compressed})"
            )

    # Strip a fragment: it is not sent over HTTP and should not become part of
    # redirect comparisons or stored source metadata.
    return urlunsplit((parsed.scheme.lower(), parsed.netloc, parsed.path or "/", parsed.query, ""))
