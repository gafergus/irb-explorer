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
        # Reading the auth group — issuer, client id, provider, AND the
        # group map — is install-wide on purpose. Seeing which directory
        # groups mean what grants nobody anything, and an admin who cannot
        # read the group cannot round-trip the form to edit the issuer.
        # WRITING the `group_map` field is the part that is module-gated;
        # that is the block below, not this one.
        "/api/admin/settings/auth",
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


# --- /settings/auth: install-wide EXCEPT the field that grants roles ---------
#
# The leg the first pass at this file missed. Moving the audit trail to
# `irb_router` closed one write-that-confers-module-admin; `PUT
# /settings/auth` was another, and it appeared in neither this file's tables
# nor the `OPEN-AUDIT-SCOPE` note. `AuthSettings.group_map` is the table
# `auth.mapping.apply_group_map` obeys, so writing it grants module roles
# wholesale — and since the bearer path applies the map, the writer holds the
# role they just granted themselves on their NEXT REQUEST, not their next
# login.
#
# Mutation that must break this block: delete the
# `_authorize_group_map_change(...)` call from `put_auth_settings` in
# `api/admin/settings.py`. Every test below then answers 200. Verified
# 2026-09-04.

IRB_ADMIN_GROUP = {"irb-directors": "irb_review:admin"}


def _auth_body(**overrides) -> dict:
    body = {"mode": "authentik_bundled", "provider": "mock", "group_map": {}}
    body.update(overrides)
    return body


def test_a_consent_only_admin_cannot_map_a_group_to_irb_review_admin(
    consent_admin,
):
    """The escalation itself: self-promotion by settings write.

    403 rather than 409/422 — the same answer `_must_administer` gives the
    same person for the much smaller act of naming one IRB Review analyst.
    """
    resp = consent_admin.put(
        "/api/admin/settings/auth", json=_auth_body(group_map=IRB_ADMIN_GROUP)
    )
    assert resp.status_code == 403
    assert "irb_review" in resp.json()["detail"]


def test_a_consent_only_admin_cannot_map_a_group_to_irb_review_analyst(
    consent_admin,
):
    """Admin is not the only privilege worth stealing.

    `irb_review:analyst` reaches submissions, findings and determinations.
    `_must_administer` refuses a Consent admin ANY role in IRB Review, not
    only the admin one, and this gate matches it. Without this test the
    check could be narrowed to `role == "admin"` and still pass everything
    else here.
    """
    resp = consent_admin.put(
        "/api/admin/settings/auth",
        json=_auth_body(group_map={"analysts": "irb_review:analyst"}),
    )
    assert resp.status_code == 403


def test_a_consent_only_admin_cannot_delete_irb_reviews_group_mapping(
    consent_admin, settings_store
):
    """Revocation is a role change too, and the symmetric half.

    A check that read only the INCOMING map would let a Consent-only admin
    wipe every IRB Review mapping — locking an institution out of the module
    it bought — while passing both tests above.

    Mutation: drop `_module_of(before)` from `_modules_touched_by`.
    """
    settings_store.put_auth_group_map(IRB_ADMIN_GROUP)
    resp = consent_admin.put("/api/admin/settings/auth", json=_auth_body())
    assert resp.status_code == 403
    from settings.store import SettingsGroup, get_group

    assert get_group(SettingsGroup.AUTH).group_map == IRB_ADMIN_GROUP, (
        "a refused write must change nothing"
    )


def test_a_consent_only_admin_still_configures_the_idp_beside_an_untouched_map(
    consent_admin, settings_store
):
    """The other direction, and the reason this is a field gate and not a
    router move: an institution that bought only Consent still has to point
    this install at its own IdP, and the admin screen GETs the whole group and
    PUTs it back. An entry that is identical on both sides is not a change.

    Without this test, `_authorize_group_map_change` could be tightened to
    "refuse any write while the map mentions a module you do not administer"
    and every other test here would still pass — while a Consent-only
    institution could no longer set its issuer.
    """
    settings_store.put_auth_group_map(IRB_ADMIN_GROUP)
    resp = consent_admin.put(
        "/api/admin/settings/auth",
        json=_auth_body(
            oidc_issuer="https://idp.consent-only.edu", group_map=IRB_ADMIN_GROUP
        ),
    )
    assert resp.status_code == 200
    from settings.store import SettingsGroup, get_group

    cfg = get_group(SettingsGroup.AUTH)
    assert cfg.oidc_issuer == "https://idp.consent-only.edu"
    assert cfg.group_map == IRB_ADMIN_GROUP


def test_a_consent_only_admin_may_map_a_group_to_consent(consent_admin):
    """Per-module, not "hands off the map". Administering Consent is exactly
    what buys the right to say which directory groups staff it."""
    resp = consent_admin.put(
        "/api/admin/settings/auth",
        json=_auth_body(group_map={"consent-leads": "consent:admin"}),
    )
    assert resp.status_code == 200


def test_an_irb_review_admin_may_map_a_group_to_irb_review(irb_admin):
    """And the person the module belongs to is not locked out by the fix.

    Without this, refusing every group-map write unconditionally would pass
    every other test in this block.
    """
    resp = irb_admin.put(
        "/api/admin/settings/auth", json=_auth_body(group_map=IRB_ADMIN_GROUP)
    )
    assert resp.status_code == 200
    from settings.store import SettingsGroup, get_group

    assert get_group(SettingsGroup.AUTH).group_map == IRB_ADMIN_GROUP


def test_a_map_entry_that_names_no_real_module_needs_no_module_admin(
    consent_admin,
):
    """`map_groups` skips a target with no colon or an unknown module/role, so
    such an entry confers nothing and gating it would be theatre. Pinned so
    the two parsers cannot drift: if `map_groups` ever starts acting on a
    target shaped like this, the gate has to start guarding it, and this test
    is where that argument gets had."""
    resp = consent_admin.put(
        "/api/admin/settings/auth",
        json=_auth_body(group_map={"misc": "not-a-module:admin", "x": "nonsense"}),
    )
    assert resp.status_code == 200
