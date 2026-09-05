"""OIDC-based authentication.

Layers:
- src/auth/oidc.py validates a bearer JWT against the issuer configured in
  AuthSettings (admin panel). JWKS are fetched once from
  `/.well-known/openid-configuration` and cached.
- src/auth/dependency.py exposes `Depends(get_current_user)` for any
  /api/* route, plus the scoped gate factories a router declares once:
  `require_module_member(m)`, `require_module_admin(m)`,
  `require_any_module_admin()`, `require_system_admin()` and
  `require_super_admin()` — the last of which is declared and gates no route
  yet (see its docstring; the vendor privilege is real, the surface it would
  guard is a product decision nobody has made). When
  `Settings.auth_enabled` is False (only `make dev`), the deps short-
  circuit to a stub dev user.
- src/auth/roles.py holds `Module` / `ModuleRole` and answers which roles a
  person holds in which module, whether they administer the whole install
  (`system_admins`), and whether a live vendor grant exists.
- src/auth/bootstrap.py grants the first matching `BOOTSTRAP_ADMIN_EMAIL`
  sign-in the admin role, once.

Production wiring: the server-side OIDC redirect/callback flow lives in
src/api/auth.py; clients in dev/test paths can also hand a Bearer token
directly in the Authorization header.
"""

from .dependency import (
    AuthUser,
    get_current_user,
    require_any_module_admin,
    require_module_admin,
    require_module_member,
    require_super_admin,
    require_system_admin,
)
from .roles import Module, ModuleRole
from .oidc import AuthError, validate_token

__all__ = [
    "AuthError",
    "AuthUser",
    "Module",
    "ModuleRole",
    "get_current_user",
    "require_any_module_admin",
    "require_module_admin",
    "require_module_member",
    "require_super_admin",
    "require_system_admin",
    "validate_token",
]
