"""One protocol, three implementations, a fourth slot reserved.

SAML is deliberately not written. Building it blind produces code that looks
finished and fails on first contact -- attribute names, NameID format, signing
and encryption choices and metadata exchange are all per-IdP. What makes SAML
cheap later is this seam, not a speculative implementation written against no
counterparty.
"""

from __future__ import annotations

from typing import Protocol

from fastapi import Request, Response
from pydantic import BaseModel, Field


class ExternalIdentity(BaseModel):
    """Everything the app learns from a provider, and nothing more."""

    subject_id: str
    email: str
    display_name: str | None = None
    groups: list[str] = Field(default_factory=list)


class AuthProvider(Protocol):
    name: str

    def begin_login(self, request: Request) -> Response: ...

    def complete_login(self, request: Request) -> ExternalIdentity: ...


def active_provider() -> AuthProvider:
    """The provider named in settings.

    The login page names it, so a demo cannot silently exercise a different
    code path from the one that ships.
    """
    from settings.store import SettingsGroup, get_group

    cfg = get_group(SettingsGroup.AUTH)
    name = cfg.provider
    if name == "mock":
        from auth.providers.mock_provider import MockProvider

        return MockProvider()
    if name == "oidc":
        from auth.providers.oidc_provider import OIDCProvider

        return OIDCProvider()
    if name == "local":
        from auth.providers.local_provider import LocalProvider

        return LocalProvider()
    raise ValueError(f"unknown auth provider: {name!r}")
