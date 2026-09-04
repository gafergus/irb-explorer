"""What "admin of *something*" does and does not buy you.

`AuthUser.is_install_admin` is `ADMIN in module_roles.values()` — admin of
ANY module. That is deliberate for configuration surfaces and wrong for
surfaces holding one module's records, and the difference is invisible from
either half on its own: `tests/auth/test_module_role_api.py` proves a
Consent-only admin cannot staff IRB Review and stops there, which reads as
"the module boundary holds" while a much larger privilege sat open beside it.

So this file asserts BOTH directions for the same caller — a person holding
`consent:admin` and nothing else — and it is the file to change if the
`OPEN-AUDIT-SCOPE` question in `api/admin/audit.py` is ever answered.

Only one witness route is used per router. The gate is declared once on the
router (`api/admin/__init__.py`), so every route in it shares the answer;
enumerating routes here would test FastAPI's router semantics rather than
this project's access rules, which `tests/auth/test_router_scoping.py`
already holds structurally.
"""

from __future__ import annotations

import pytest

from auth.roles import Module, ModuleRole

CONSENT_ONLY = {Module.CONSENT: ModuleRole.ADMIN}
IRB_ONLY = {Module.IRB_REVIEW: ModuleRole.ADMIN}


@pytest.fixture
def consent_admin(client_factory, seeded_users):
    """Admin of Consent, and of nothing else. A real `users` row behind them,
    because the routes under test write `audit_events.user_id_fk`."""
    return client_factory(module_roles=CONSENT_ONLY, user_id=seeded_users["admin"])


@pytest.fixture
def irb_admin(client_factory, seeded_users):
    return client_factory(module_roles=IRB_ONLY, user_id=seeded_users["admin"])


# --- what a Consent-only admin can NO LONGER reach ---------------------------
#
# Mutation that must break every test in this block: revert BOTH halves of
# the change — move `audit_router` back onto the install-wide `router` in
# `api/admin/__init__.py` AND put `require_install_admin()` back on
# `api/admin/audit.py`'s own router. Each path then answers 200 instead of
# 404. Reverting either half alone leaves the block passing, which is the
# point of declaring the gate in both places: the router's own dependency
# holds even if someone re-mounts it in the wrong list, and the parent's
# holds even if someone loosens the child. Verified 2026-09-04 by running
# all three mutations.


@pytest.mark.parametrize(
    "path",
    [
        "/api/admin/audit/events",
        "/api/admin/audit/summary",
        "/api/admin/audit/verify",
        "/api/admin/audit/export-capability",
        "/api/admin/audit/export?format=csv&redaction=full",
    ],
)
def test_a_consent_only_admin_cannot_read_or_export_the_audit_trail(
    consent_admin, path
):
    """The whole audit surface, not just `/export`.

    Browse returns the same payloads the export does, one page at a time, so
    a gate on `/export` alone would move the hole rather than close it — and
    `/verify` and `/summary` still leak the shape of the trail. 404, not 403,
    because `require_module_admin` refuses someone with no role in the module
    at all without confirming the surface is there to be found.
    """
    assert consent_admin.get(path).status_code == 404


def test_an_irb_review_admin_still_reaches_the_audit_trail(irb_admin):
    """The other side of the same gate: the change must not have locked out
    the person the trail belongs to. Without this, deleting the audit router
    entirely would pass the block above."""
    assert irb_admin.get("/api/admin/audit/events").status_code == 200
    assert irb_admin.get("/api/admin/audit/export-capability").status_code == 200


def test_a_consent_only_admin_cannot_reach_irb_reviews_other_content(
    consent_admin,
):
    """The audit trail joined surfaces that were already module-owned. If it
    had been gated correctly and then mounted on the install-wide router by
    mistake, this test would still pass and the block above would fail —
    which is why both exist."""
    assert consent_admin.get("/api/admin/kb/documents").status_code == 404
    assert consent_admin.get("/api/admin/documents/removed").status_code == 404


# --- what a Consent-only admin CAN still reach, on purpose -------------------
#
# These are not leftovers. An institution that bought only Consent still has
# to configure the install it runs on, and a gate that refused them here would
# leave that install unconfigurable. Pinned so the boundary cannot drift
# quietly in EITHER direction: a later change that "tightens" these to
# `require_module_admin(Module.IRB_REVIEW)` breaks them, and has to argue why
# a Consent-only institution should not be able to set its own LLM key.
#
# Mutation that must break this block: move any of these routers onto
# `irb_router` in `api/admin/__init__.py`.


@pytest.mark.parametrize(
    "path",
    [
        "/api/admin/settings/llm",
        "/api/admin/settings/storage",
        "/api/admin/users",
        "/api/admin/signal/consent/clause",
        "/api/admin/mlpacks",
        "/api/admin/environment",
        "/api/admin/vendor/grants",
    ],
)
def test_a_consent_only_admin_still_configures_the_install(consent_admin, path):
    assert consent_admin.get(path).status_code == 200


def test_a_consent_only_admin_still_cannot_staff_irb_review(
    consent_admin, seeded_users
):
    """The half `test_module_role_api.py` already had, restated here so the
    two directions sit side by side rather than a file apart."""
    resp = consent_admin.put(
        f"/api/admin/users/{seeded_users['vendor']}/modules/irb_review",
        json={"role": "admin"},
    )
    assert resp.status_code == 403


def test_the_mock_idp_directory_is_unreachable_under_a_real_provider(
    consent_admin,
):
    """The self-escalation leg of the reported path, and why it is not live.

    Minting a directory user in an `irb_review:admin` group would let an
    admin of any module promote themselves past `_must_administer`. It is
    404 here — not because of the module gate, but because
    `_require_mock_provider` refuses whenever `active_provider()` is not the
    mock, and an install without `MOCK_IDP_ENABLED` falls back to `local`.
    That gate is the one holding this leg shut; this records that fact next
    to the others so the escalation path is documented where it was found.
    """
    assert consent_admin.get("/api/admin/mock-idp/users").status_code == 404
