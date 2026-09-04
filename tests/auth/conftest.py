"""The OIDC signing harness, shared by every test in `tests/auth/`.

A per-test RSA key pair via authlib: the private half signs tokens, the
public half is served as JWKS by a patched `_fetch_jwks`, so the validator
runs end-to-end without network.

It lives here rather than in one test module because two files need it —
`test_dependency.py` (the validator and the bearer path) and
`test_callback_providers.py` (`/api/auth/callback` under `oidc`). One
definition of "a valid token for this install" is the point: two copies would
eventually disagree about what one is, and a change to the validator would
leave the disagreement invisible.
"""

from __future__ import annotations

import time
from typing import Any

import pytest
from authlib.jose import JsonWebKey, jwt

from auth.oidc import reset_jwks_cache
from settings.models import AuthSettings
from settings.store import SettingsGroup, set_group

ISSUER = "https://idp.test.example/realm"
CLIENT_ID = "irb-test-client"
KID = "test-key-1"


@pytest.fixture
def signing_key() -> JsonWebKey:
    """Per-test RSA key pair. The private half signs; the public half is
    served as JWKS by the patched `_fetch_jwks`."""
    return JsonWebKey.generate_key("RSA", 2048, options={"kid": KID}, is_private=True)


@pytest.fixture(autouse=True)
def _reset_jwks_each_test() -> None:
    reset_jwks_cache()


@pytest.fixture
def patch_jwks(monkeypatch: pytest.MonkeyPatch, signing_key: JsonWebKey) -> None:
    """Make `_fetch_jwks` return our public JWK set instead of hitting HTTP."""
    jwks = {"keys": [signing_key.as_dict(is_private=False)]}
    monkeypatch.setattr("auth.oidc._fetch_jwks", lambda _issuer: jwks)


@pytest.fixture
def configured_oidc() -> None:
    """The issuer and client id `validate_token` checks a token against."""
    set_group(
        SettingsGroup.AUTH,
        AuthSettings(
            mode="direct_oidc",
            oidc_issuer=ISSUER,
            oidc_client_id=CLIENT_ID,
        ),
    )


def make_token(
    signing_key: JsonWebKey,
    *,
    sub: str = "user-1",
    email: str = "alice@example.edu",
    name: str | None = "Alice",
    institution: str | None = None,
    aud: str | None = CLIENT_ID,
    iss: str = ISSUER,
    expired: bool = False,
    groups: list[str] | None = None,
) -> str:
    """A signed token, valid unless a keyword says otherwise.

    A plain function rather than a fixture so a single test can mint several
    tokens that differ — which is how a directory group change is expressed:
    the same `sub` presenting different `groups` on two requests.
    """
    now = int(time.time())
    payload: dict[str, Any] = {
        "iss": iss,
        "sub": sub,
        "email": email,
        "iat": now,
        "exp": now - 60 if expired else now + 600,
    }
    if aud is not None:
        payload["aud"] = aud
    if name is not None:
        payload["name"] = name
    if institution is not None:
        payload["institution"] = institution
    # Omitted rather than sent empty when None: an IdP that sends no `groups`
    # claim and one that sends an empty list are different states, and the
    # bearer path has to behave the same for both (see
    # test_callback_providers.py::test_a_bearer_login_with_no_groups_revokes_nothing).
    if groups is not None:
        payload["groups"] = groups
    return jwt.encode({"alg": "RS256", "kid": KID}, payload, signing_key).decode("ascii")
