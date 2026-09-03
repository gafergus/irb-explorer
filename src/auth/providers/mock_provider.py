"""Mock IdP provider -- placeholder pending Task 8.

Task 7 only needs `active_provider()` to resolve `provider="mock"` to
something carrying `name == "mock"`, so the parametrized provider-resolution
test in `tests/auth/test_provider_seam.py` covers all three configured
providers rather than silently skipping the one built next. The mock IdP's
actual login flow (a picker of canned identities used for demos and local
dev, with no real IdP round trip) is Task 8's job -- this class is filled in
there, not reimplemented.
"""

from __future__ import annotations

from fastapi import Request, Response

from auth.providers import ExternalIdentity


class MockProvider:
    name = "mock"

    def begin_login(self, request: Request) -> Response:
        raise NotImplementedError("MockProvider.begin_login lands in Task 8")

    def complete_login(self, request: Request) -> ExternalIdentity:
        raise NotImplementedError("MockProvider.complete_login lands in Task 8")
