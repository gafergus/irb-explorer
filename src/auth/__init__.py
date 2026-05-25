"""OIDC-based authentication.

Layers:
- src/auth/oidc.py validates a bearer JWT against the issuer configured in
  AuthSettings (admin panel). JWKS are fetched once from
  `/.well-known/openid-configuration` and cached.
- src/auth/dependency.py exposes `Depends(get_current_user)` for any
  /api/* route, and `Depends(require_admin)` for admin-only routes. When
  `Settings.auth_enabled` is False (only `make dev`), both deps short-
  circuit to a stub dev user.
- src/auth/bootstrap.py grants the first matching `BOOTSTRAP_ADMIN_EMAIL`
  sign-in the admin role, once.

Production wiring: the server-side OIDC redirect/callback flow lives in
src/api/auth.py; clients in dev/test paths can also hand a Bearer token
directly in the Authorization header.
"""

from .dependency import AuthUser, get_current_user, require_admin
from .oidc import AuthError, validate_token

__all__ = [
    "AuthError",
    "AuthUser",
    "get_current_user",
    "require_admin",
    "validate_token",
]
