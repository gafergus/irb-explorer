"""OIDC bearer-token validation.

Validates a JWT against the configured issuer's published JWKS:
- AuthSettings.oidc_issuer is the base URL (no trailing slash).
- `/.well-known/openid-configuration` yields the `jwks_uri`.
- JWKS is fetched lazily and cached per-issuer for 1 hour.
- Token issuer (`iss`) and audience (`aud`, if configured) are verified;
  expiry (`exp`) and not-before (`nbf`) are enforced by authlib.

Callers normally go through src/auth/dependency.get_current_user — this
module is the validation primitive.
"""

from __future__ import annotations

import base64
import json
import time
from typing import Any
from urllib.parse import urljoin, urlsplit

import requests
from authlib.jose import JoseError, jwt

from settings.models import AuthSettings
from settings.store import SettingsGroup, get_group


class AuthError(Exception):
    """OIDC validation failed; FastAPI dependency translates to 401/403."""


_JWKS_TTL_SECONDS = 3600
_MAX_OIDC_DOCUMENT_BYTES = 1024 * 1024
_MAX_OIDC_REDIRECTS = 5
_ALLOWED_JWT_ALGORITHMS = {
    "RS256",
    "RS384",
    "RS512",
    "PS256",
    "PS384",
    "PS512",
    "ES256",
    "ES384",
    "ES512",
    "EdDSA",
}
_jwks_cache: dict[str, tuple[dict[str, Any], float]] = {}


def _validate_oidc_url(url: str, *, allow_http: bool) -> str:
    try:
        parsed = urlsplit(url)
        _ = parsed.port
    except ValueError as exc:
        raise AuthError("OIDC metadata contains an invalid URL") from exc
    if parsed.scheme not in ({"http", "https"} if allow_http else {"https"}):
        raise AuthError("OIDC metadata URL must use HTTPS")
    if not parsed.hostname or parsed.username is not None or parsed.password is not None:
        raise AuthError("OIDC metadata URL must have a host and no credentials")
    return url


def _fetch_json(url: str, *, allow_http: bool) -> dict[str, Any]:
    current = url
    try:
        with requests.Session() as session:
            for _ in range(_MAX_OIDC_REDIRECTS + 1):
                current = _validate_oidc_url(current, allow_http=allow_http)
                response = session.get(
                    current,
                    timeout=(5, 10),
                    stream=True,
                    allow_redirects=False,
                )
                if response.status_code in {301, 302, 303, 307, 308}:
                    location = response.headers.get("location")
                    if not location:
                        raise AuthError("OIDC metadata redirect has no location")
                    current = urljoin(current, location)
                    response.close()
                    continue
                response.raise_for_status()
                declared = response.headers.get("content-length")
                if declared and int(declared) > _MAX_OIDC_DOCUMENT_BYTES:
                    raise AuthError("OIDC metadata response is too large")
                chunks: list[bytes] = []
                size = 0
                for chunk in response.iter_content(64 * 1024):
                    size += len(chunk)
                    if size > _MAX_OIDC_DOCUMENT_BYTES:
                        raise AuthError("OIDC metadata response is too large")
                    chunks.append(chunk)
                value = json.loads(b"".join(chunks))
                if not isinstance(value, dict):
                    raise AuthError("OIDC metadata response must be a JSON object")
                return value
    except AuthError:
        raise
    except (requests.RequestException, UnicodeError, ValueError) as exc:
        raise AuthError("OIDC metadata fetch or parsing failed") from exc
    raise AuthError("OIDC metadata redirected too many times")


def _fetch_jwks(issuer: str) -> dict[str, Any]:
    cached = _jwks_cache.get(issuer)
    now = time.time()
    if cached is not None and now - cached[1] < _JWKS_TTL_SECONDS:
        return cached[0]
    base = issuer.rstrip("/")
    discovery_url = f"{base}/.well-known/openid-configuration"
    allow_http = urlsplit(base).scheme == "http"
    discovery = _fetch_json(discovery_url, allow_http=allow_http)
    advertised_issuer = str(discovery.get("issuer") or "").rstrip("/")
    if advertised_issuer and advertised_issuer != base:
        raise AuthError("OIDC discovery issuer does not match the configured issuer")
    jwks_uri = discovery.get("jwks_uri")
    if not isinstance(jwks_uri, str) or not jwks_uri:
        raise AuthError(f"OIDC discovery missing jwks_uri at {discovery_url}")
    jwks = _fetch_json(jwks_uri, allow_http=allow_http)
    keys = jwks.get("keys")
    if not isinstance(keys, list) or not keys or len(keys) > 100:
        raise AuthError("OIDC JWKS must contain between 1 and 100 keys")
    _jwks_cache[issuer] = (jwks, now)
    return jwks


def reset_jwks_cache() -> None:
    """Test hook: drop the in-process JWKS cache."""
    _jwks_cache.clear()


def _get_auth_settings() -> AuthSettings:
    cfg = get_group(SettingsGroup.AUTH)
    assert isinstance(cfg, AuthSettings)
    return cfg


def validate_token(token: str) -> dict[str, Any]:
    """Validate `token` against the issuer in AuthSettings and return the
    claims dict. Raises AuthError on any failure."""
    cfg = _get_auth_settings()
    if not cfg.oidc_issuer:
        raise AuthError(
            "OIDC not configured (AuthSettings.oidc_issuer is unset). "
            "Configure SSO in the admin panel before requiring auth."
        )

    if len(token) > 64 * 1024:
        raise AuthError("Token is too large")
    try:
        encoded_header = token.split(".", 1)[0]
        padding = "=" * (-len(encoded_header) % 4)
        header = json.loads(base64.urlsafe_b64decode(encoded_header + padding))
        algorithm = header.get("alg") if isinstance(header, dict) else None
    except (TypeError, UnicodeError, ValueError) as exc:
        raise AuthError("Invalid token header") from exc
    if algorithm not in _ALLOWED_JWT_ALGORITHMS:
        raise AuthError("Token uses a disallowed signing algorithm")

    jwks = _fetch_jwks(cfg.oidc_issuer)

    claims_options: dict[str, Any] = {
        "iss": {"essential": True, "values": [cfg.oidc_issuer, cfg.oidc_issuer + "/"]},
    }
    if cfg.oidc_client_id:
        claims_options["aud"] = {"essential": True, "value": cfg.oidc_client_id}

    try:
        claims = jwt.decode(token, key=jwks, claims_options=claims_options)
        claims.validate()
    except (JoseError, TypeError, ValueError) as exc:
        raise AuthError(f"Invalid token: {exc}") from exc

    sub = claims.get("sub")
    email = claims.get("email")
    if not sub:
        raise AuthError("Token is missing the `sub` claim")
    if not email:
        raise AuthError("Token is missing the `email` claim")

    return dict(claims)
