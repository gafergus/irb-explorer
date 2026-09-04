"""Consent's only endpoint. It exists to be mounted and unmounted.

The gate is declared once, on the router, per the rule in CLAUDE.md — access is
a property of the router, not of each route, so a second endpoint added here
inherits it without anybody remembering to decorate it. The plan for this task
declared `require_module_member` twice, once on the router and again as a route
parameter; the second one is the per-route decoration the identity work spent a
commit deleting, so it is not here.

`require_module_member` answers **404** for a caller with no role in Consent,
which is most of why a second module exists in the product at all: an
institution that did not buy Consent must not learn it exists from an error
code. An analyst who IS in Consent gets 200; a shell has no admin-only surface
to divide.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from auth.dependency import require_module_member
from auth.roles import Module

router = APIRouter(
    prefix="/api/consent",
    tags=["consent"],
    dependencies=[Depends(require_module_member(Module.CONSENT))],
)


@router.get("/status")
def status() -> dict[str, str]:
    """What the module is, and how finished it is. Deliberately not a feature.

    `state` reports `shell` rather than anything about consent documents,
    because no product decision about them has been taken: drafting,
    contactability auditing and non-compliance all wait for documents that have
    not arrived, and anything asserted here would later read as a requirement
    somebody has to honour.
    """
    return {"module": Module.CONSENT.value, "state": "shell"}
