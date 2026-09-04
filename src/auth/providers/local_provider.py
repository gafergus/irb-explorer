"""Wraps the existing local username/password auth behind the provider seam.

Local auth (`src/auth/local.py`) is the desktop-app, single-institution
path: `POST /api/auth/local/login` authenticates and creates the
`UserSession` in one step, setting the session cookie there.

**Neither leg of the federated round trip exists here**, and both say so.
There is no authorization redirect to begin, and there is correspondingly
nothing to complete: `/api/auth/login` and `/api/auth/callback` both answer
501 under this provider, naming `POST /api/auth/local/login` as the door that
does work.

`complete_login` used to read the `irb_session` cookie and resolve it back to
its owner. That made `GET /api/auth/callback` — an UNAUTHENTICATED route,
provider-agnostic by design — into a session-renewal endpoint for anyone who
already held a session: `api/auth.py`'s callback minted a *fresh* cookie from
the old one, so a signed-in local user could renew indefinitely and never
re-enter their password, which is exactly what `SESSION_TTL` exists to
prevent. It also re-ran `maybe_grant_bootstrap_admin` on every call. Removed
2026-09-04; `tests/auth/test_callback_providers.py` pins the 501 and pins
that the old cookie is neither renewed nor replaced.

`local` is the fail-closed fallback for an install that has configured
nothing (`auth.providers.active_provider`), so this is the provider a fresh
deployment is actually running — which is why an unauthenticated renewal
loop mattered here more than anywhere.

Local accounts carry no group directory, so `groups` would always be `[]`
anyway: `auth.mapping.map_groups` contributes nothing for a local install,
and whatever role `grant_module_role` assigned directly (e.g. at first-admin
creation, migration 0028) stands unchanged.
"""

from __future__ import annotations

from fastapi import Request, Response

from auth.providers import ExternalIdentity


class LocalProvider:
    name = "local"

    def begin_login(self, request: Request) -> Response:
        raise NotImplementedError(
            "Local auth authenticates and creates its session in one step "
            "via POST /api/auth/local/login; there is no separate "
            "authorization step to begin."
        )

    def complete_login(self, request: Request) -> ExternalIdentity:
        raise NotImplementedError(
            "Local auth authenticates and creates its session in one step "
            "via POST /api/auth/local/login; there is no authorization "
            "response to complete."
        )
