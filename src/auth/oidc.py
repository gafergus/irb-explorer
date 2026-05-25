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

import time
from typing import Any

import requests
from authlib.jose import JoseError, jwt

from settings.models import AuthSettings
from settings.store import SettingsGroup, get_group


class AuthError(Exception):
    """OIDC validation failed; FastAPI dependency translates to 401/403."""


_JWKS_TTL_SECONDS = 3600
_jwks_cache: dict[str, tuple[dict[str, Any], float]] = {}


def _fetch_jwks(issuer: str) -> dict[str, Any]:
    cached = _jwks_cache.get(issuer)
    now = time.time()
    if cached is not None and now - cached[1] < _JWKS_TTL_SECONDS:
        return cached[0]
    base = issuer.rstrip("/")
    discovery_url = f"{base}/.well-known/openid-configuration"
    discovery = requests.get(discovery_url, timeout=5).json()
    jwks_uri = discovery.get("jwks_uri")
    if not jwks_uri:
        raise AuthError(f"OIDC discovery missing jwks_uri at {discovery_url}")
    jwks = requests.get(jwks_uri, timeout=5).json()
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

    try:
        jwks = _fetch_jwks(cfg.oidc_issuer)
    except requests.RequestException as exc:
        raise AuthError(f"OIDC discovery fetch failed: {exc}") from exc

    claims_options: dict[str, Any] = {
        "iss": {"essential": True, "values": [cfg.oidc_issuer, cfg.oidc_issuer + "/"]},
    }
    if cfg.oidc_client_id:
        claims_options["aud"] = {"essential": True, "value": cfg.oidc_client_id}

    try:
        claims = jwt.decode(token, key=jwks, claims_options=claims_options)
        claims.validate()
    except JoseError as exc:
        raise AuthError(f"Invalid token: {exc}") from exc

    sub = claims.get("sub")
    email = claims.get("email")
    if not sub:
        raise AuthError("Token is missing the `sub` claim")
    if not email:
        raise AuthError("Token is missing the `email` claim")

    return dict(claims)
